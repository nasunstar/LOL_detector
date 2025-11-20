import os
import discord
from discord.ext import commands
from dotenv import load_dotenv
from riotwatcher import LolWatcher, ApiError
from openai import OpenAI
import json

# 환경 변수 로드
load_dotenv()

# Discord 봇 설정
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix='!', intents=intents)

# API 클라이언트 초기화
RIOT_API_KEY = os.getenv('RIOT_API_KEY')
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
DISCORD_TOKEN = os.getenv('DISCORD_TOKEN')

if not all([RIOT_API_KEY, OPENAI_API_KEY, DISCORD_TOKEN]):
    raise ValueError("환경 변수가 모두 설정되어야 합니다. .env 파일을 확인하세요.")

lol_watcher = LolWatcher(RIOT_API_KEY)
openai_client = OpenAI(api_key=OPENAI_API_KEY)

# 한국 서버 설정
REGION = 'kr'  # 한국 서버
MATCH_REGION = 'asia'  # 매치 데이터는 아시아 리전 사용

# 챔피언 데이터베이스 로드
def load_champion_database():
    """챔피언 데이터베이스를 로드합니다."""
    try:
        with open('champions.json', 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data.get('champions', {})
    except FileNotFoundError:
        print("⚠️ champions.json 파일을 찾을 수 없습니다. 챔피언 정보 없이 진행합니다.")
        return {}
    except json.JSONDecodeError:
        print("⚠️ champions.json 파일 형식이 올바르지 않습니다.")
        return {}

# 챔피언 데이터베이스 로드 (봇 시작 시 한 번만)
CHAMPION_DB = load_champion_database()

def get_champion_info(champion_name):
    """챔피언 이름으로 챔피언 정보를 가져옵니다."""
    return CHAMPION_DB.get(champion_name, {
        "role": "Unknown",
        "isTank": False,
        "isSupport": False,
        "isCarry": False,
        "damageType": "Unknown",
        "description": "정보 없음"
    })


@bot.event
async def on_ready():
    print(f'{bot.user}가 로그인했습니다!')


@bot.command(name='상세분석')
async def detailed_analysis(ctx, summoner_info: str):
    """
    !상세분석 [소환사명]#[태그] 명령어
    최근 솔로 랭크 경기를 분석하여 MVP와 범인을 선정합니다.
    """
    try:
        # 소환사명과 태그 분리
        if '#' not in summoner_info:
            await ctx.send("❌ 올바른 형식으로 입력해주세요: `!상세분석 소환사명#태그`")
            return
        
        summoner_name, tag = summoner_info.rsplit('#', 1)
        
        await ctx.send(f"🔍 {summoner_name}#{tag}님의 경기 데이터를 수집 중...")
        
        # 1. PUUID 조회 (Riot Account API)
        try:
            account_info = lol_watcher.account.by_riot_id(REGION, summoner_name, tag)
            puuid = account_info['puuid']
        except ApiError as e:
            if e.response.status_code == 404:
                await ctx.send(f"❌ 소환사를 찾을 수 없습니다: {summoner_name}#{tag}")
            else:
                await ctx.send(f"❌ Riot API 오류: {e}")
            return
        
        # 2. 최근 솔로 랭크 매치 ID 조회
        try:
            match_list = lol_watcher.match.matchlist_by_puuid(
                MATCH_REGION, 
                puuid, 
                queue=420,  # 솔로 랭크 큐 ID
                count=1
            )
            
            if not match_list:
                await ctx.send("❌ 최근 솔로 랭크 경기를 찾을 수 없습니다.")
                return
            
            match_id = match_list[0]
        except ApiError as e:
            await ctx.send(f"❌ 매치 리스트 조회 오류: {e}")
            return
        
        # 3. 매치 상세 정보 조회
        try:
            match_detail = lol_watcher.match.by_id(MATCH_REGION, match_id)
        except ApiError as e:
            await ctx.send(f"❌ 매치 상세 정보 조회 오류: {e}")
            return
        
        # 4. 참가자 데이터 추출
        participants_data = []
        target_participant = None
        
        # 팀별 총 킬 수 계산 (킬 관여율 계산용)
        team_kills = {}
        for participant in match_detail['info']['participants']:
            team_id = participant['teamId']
            if team_id not in team_kills:
                team_kills[team_id] = 0
            team_kills[team_id] += participant['kills']
        
        for participant in match_detail['info']['participants']:
            team_id = participant['teamId']
            kills = participant['kills']
            assists = participant['assists']
            total_kills = team_kills[team_id]
            
            # 킬 관여율 계산 (팀 총 킬이 0이면 0)
            kill_participation = ((kills + assists) / total_kills * 100) if total_kills > 0 else 0
            
            # 챔피언 정보 가져오기
            champion_name = participant['championName']
            champion_info = get_champion_info(champion_name)
            
            participant_data = {
                'summonerName': participant.get('riotIdGameName') or participant.get('summonerName', 'Unknown'),
                'championName': champion_name,
                'teamPosition': participant.get('teamPosition', 'UNKNOWN'),  # 포지션 정보
                'championRole': champion_info.get('role', 'Unknown'),  # 챔피언 역할
                'isTank': champion_info.get('isTank', False),  # 탱커 여부
                'isSupport': champion_info.get('isSupport', False),  # 서포터 여부
                'isCarry': champion_info.get('isCarry', False),  # 캐리형 여부
                'damageType': champion_info.get('damageType', 'Unknown'),  # 데미지 타입
                'championDescription': champion_info.get('description', ''),  # 챔피언 설명
                'kills': kills,
                'deaths': participant['deaths'],
                'assists': assists,
                'totalDamageDealt': participant['totalDamageDealtToChampions'],
                'totalDamageTaken': participant['totalDamageTaken'],
                'visionScore': participant['visionScore'],
                'goldEarned': participant['goldEarned'],
                'totalHeal': participant.get('totalHeal', 0) + participant.get('totalHealsOnTeammates', 0),  # 힐/쉴드량
                'killParticipation': round(kill_participation, 1),  # 킬 관여율 (%)
                'win': participant['win'],
                'teamId': team_id
            }
            participants_data.append(participant_data)
            
            # 명령어를 친 소환사 찾기
            if participant['puuid'] == puuid:
                target_participant = participant_data
        
        if not target_participant:
            await ctx.send("❌ 참가자 정보를 찾을 수 없습니다.")
            return
        
        # 같은 팀 멤버 필터링 (5명)
        target_team_id = target_participant['teamId']
        same_team = [p for p in participants_data if p['teamId'] == target_team_id]
        
        # 5. OpenAI API로 분석 요청
        await ctx.send("🤖 AI가 경기를 분석 중...")
        
        system_prompt = """너는 리그오브레전드 데이터 분석 전문 코치야. 
주어진 **같은 팀 5명**의 경기 데이터를 정밀 분석해서 MVP와 범인(Troll)을 선정하고, 그 이유를 데이터를 바탕으로 논리적으로 설명해.

**[중요: 각 참가자 데이터에는 챔피언 정보가 포함되어 있음]**
- `championRole`: 챔피언의 역할 (Tank, Fighter, Mage, Assassin, Marksman, Support)
- `isTank`: 탱커 여부 (true/false)
- `isSupport`: 서포터 여부 (true/false)
- `isCarry`: 캐리형 여부 (true/false)
- `damageType`: 데미지 타입 (AD/AP/Hybrid)
- `championDescription`: 챔피언 설명

**[분석 절대 원칙 - 챔피언 특성 기반 평가]**
1. **캐리형 챔피언 (isCarry: true):** 딜량이 핵심 지표. 킬은 많은데 딜량이 낮으면 '킬딸'로 간주.
2. **탱커 챔피언 (isTank: true):** 딜량보다 받은 피해량과 킬 관여율이 중요. 데스가 많아도 받은 피해량이 압도적이면 '탱킹하느라 희생함'으로 참작.
3. **서포터 챔피언 (isSupport: true):** 절대 딜량으로 평가하지 말 것.
   - 시야 점수, 킬 관여율, 힐/쉴드량이 높다면 MVP 강력 후보.
   - 시야 점수가 판당 시간 대비 터무니없이 낮으면(예: 20분 게임에 10점 미만) 태업으로 간주.
4. **챔피언 역할과 실제 포지션(teamPosition)을 함께 고려할 것.**

**[출력 형식 및 요구사항]**
다음 두 가지 항목을 반드시 포함하여 출력하되, 이모지를 사용하여 가독성을 높일 것.

**👑 이 판의 주인공 (MVP): [소환사명 (챔피언)]**
- **선정 이유:** (구체적인 수치와 챔피언 특성을 언급할 것. 예: "탱커 챔피언임에도 팀 내 딜량 1등(30k)을 기록했으며...")
- **한 줄 코멘트:** (칭찬 멘트)

**🚨 검거된 범인 (Troll): [소환사명 (챔피언)]**
- **선정 이유:** (구체적인 수치와 챔피언 특성을 언급할 것. 예: "캐리형 챔피언임에도 불구하고 서포터보다 딜량이 낮으며...")
- **한 줄 코멘트:** (신랄한 비판 또는 조언)

**[추가 지침]**
- 만약 모두가 잘했다면 범인 항목에 "범인 없음 (팀워크 승리)"라고 적을 것.
- 만약 모두가 못했다면 MVP 항목에 "고통받은 가장(그나마 정상인)"을 적을 것.
- 챔피언의 특성(isTank, isSupport, isCarry)을 반드시 고려하여 평가할 것."""

        user_prompt = f"다음은 같은 팀 5명의 경기 데이터입니다:\n\n{json.dumps(same_team, ensure_ascii=False, indent=2)}"
        
        try:
            response = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.7
            )
            
            analysis_result = response.choices[0].message.content
        except Exception as e:
            await ctx.send(f"❌ OpenAI API 오류: {e}")
            return
        
        # 6. Discord Embed로 결과 출력
        embed_color = discord.Color.blue() if target_participant['win'] else discord.Color.red()
        win_text = "승리" if target_participant['win'] else "패배"
        
        embed = discord.Embed(
            title=f"🔎 {summoner_name}님의 최근 경기 심층 분석",
            description=f"**결과**: {win_text}",
            color=embed_color
        )
        
        # 분석 결과를 필드로 추가
        embed.add_field(
            name="📊 AI 분석 결과",
            value=analysis_result,
            inline=False
        )
        
        # 추가 정보 (자신의 통계)
        kda = f"{target_participant['kills']}/{target_participant['deaths']}/{target_participant['assists']}"
        embed.add_field(
            name="📈 당신의 통계",
            value=f"**챔피언**: {target_participant['championName']}\n"
                  f"**K/D/A**: {kda}\n"
                  f"**딜량**: {target_participant['totalDamageDealt']:,}\n"
                  f"**받은 피해**: {target_participant['totalDamageTaken']:,}\n"
                  f"**시야 점수**: {target_participant['visionScore']}\n"
                  f"**골드**: {target_participant['goldEarned']:,}",
            inline=False
        )
        
        await ctx.send(embed=embed)
        
    except Exception as e:
        await ctx.send(f"❌ 오류가 발생했습니다: {str(e)}")
        print(f"Error: {e}")


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingRequiredArgument):
        await ctx.send("❌ 올바른 형식으로 입력해주세요: `!상세분석 소환사명#태그`")
    else:
        await ctx.send(f"❌ 명령어 실행 중 오류가 발생했습니다: {str(error)}")


if __name__ == '__main__':
    bot.run(DISCORD_TOKEN)

