import os
import discord
from discord.ext import commands
from dotenv import load_dotenv
from riotwatcher import LolWatcher, ApiError
from openai import OpenAI
import json
import asyncio
import time
import requests
from game_summary import extract_game_summary, format_game_summary_for_ai
from metrics_calculator import calculate_all_metrics
from ward_analyzer import extract_key_wards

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

# Rate Limit 관리
# Riot API: 20 requests/1초, 100 requests/2분
# 안전을 위해 더 넉넉하게 설정: 0.06초 간격, 80개/2분
MIN_REQUEST_INTERVAL = 0.06  # 최소 요청 간격 (초)
MAX_REQUESTS_PER_WINDOW = 80  # 2분 윈도우당 최대 요청 수
WINDOW_DURATION = 120  # 윈도우 기간 (초)

LAST_REQUEST_TIME = 0
REQUEST_COUNT = 0
REQUEST_WINDOW_START = time.time()

async def rate_limit_delay():
    """
    Riot API Rate Limit을 준수하기 위한 딜레이 함수
    - 넉넉한 여유를 두고 설정: 0.06초 간격, 80개/2분
    """
    global LAST_REQUEST_TIME, REQUEST_COUNT, REQUEST_WINDOW_START
    
    current_time = time.time()
    
    # 2분 윈도우 체크 및 리셋
    if current_time - REQUEST_WINDOW_START >= WINDOW_DURATION:
        REQUEST_COUNT = 0
        REQUEST_WINDOW_START = current_time
    
    # 2분 윈도우 내 80개 초과 시 대기
    if REQUEST_COUNT >= MAX_REQUESTS_PER_WINDOW:
        wait_time = WINDOW_DURATION - (current_time - REQUEST_WINDOW_START)
        if wait_time > 0:
            await asyncio.sleep(wait_time)
            REQUEST_COUNT = 0
            REQUEST_WINDOW_START = time.time()
    
    # 최소 간격 유지 (0.06초)
    time_since_last = current_time - LAST_REQUEST_TIME
    if time_since_last < MIN_REQUEST_INTERVAL:
        await asyncio.sleep(MIN_REQUEST_INTERVAL - time_since_last)
    
    LAST_REQUEST_TIME = time.time()
    REQUEST_COUNT += 1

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
        
        # 1. PUUID 조회 (Riot Account API 직접 호출) - Rate Limit 처리 포함
        try:
            await rate_limit_delay()
            # Riot Account API는 글로벌 엔드포인트 사용 (americas, asia, europe)
            # 한국 서버는 asia 리전 사용
            account_url = f"https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{summoner_name}/{tag}"
            headers = {"X-Riot-Token": RIOT_API_KEY}
            response = requests.get(account_url, headers=headers, timeout=10)
            
            if response.status_code == 404:
                await ctx.send(f"❌ 소환사를 찾을 수 없습니다: {summoner_name}#{tag}")
                return
            elif response.status_code == 429:
                retry_after = int(response.headers.get('Retry-After', 2))
                await ctx.send(f"⏳ Rate Limit에 걸렸습니다. {retry_after}초 후 다시 시도해주세요.")
                return
            elif response.status_code != 200:
                await ctx.send(f"❌ Riot API 오류: {response.status_code}")
                return
            
            account_info = response.json()
            puuid = account_info['puuid']
        except Exception as e:
            await ctx.send(f"❌ 오류 발생: {e}")
            return
        
        # 2. 최근 경기 조회 (솔로 랭크 또는 자유랭크 포함) - Rate Limit 처리 포함
        try:
            await rate_limit_delay()
            # queue 파라미터 없이 모든 큐 타입의 경기 조회
            # 420 = 솔로 랭크, 400 = 일반 draft, 440 = 자유랭크 등
            match_list = lol_watcher.match.matchlist_by_puuid(
                MATCH_REGION, 
                puuid, 
                count=1  # queue 파라미터 제거하여 모든 큐 타입 포함
            )
            
            if not match_list:
                await ctx.send("❌ 최근 경기를 찾을 수 없습니다.")
                return
            
            match_id = match_list[0]
        except ApiError as e:
            if e.response.status_code == 429:
                retry_after = int(e.response.headers.get('Retry-After', 2))
                await ctx.send(f"⏳ Rate Limit에 걸렸습니다. {retry_after}초 후 다시 시도해주세요.")
            else:
                await ctx.send(f"❌ 매치 리스트 조회 오류: {e}")
            return
        
        # 3. 매치 상세 정보 조회 - Rate Limit 처리 포함
        try:
            await rate_limit_delay()
            match_detail = lol_watcher.match.by_id(MATCH_REGION, match_id)
        except ApiError as e:
            if e.response.status_code == 429:
                retry_after = int(e.response.headers.get('Retry-After', 2))
                await ctx.send(f"⏳ Rate Limit에 걸렸습니다. {retry_after}초 후 다시 시도해주세요.")
            else:
                await ctx.send(f"❌ 매치 상세 정보 조회 오류: {e}")
            return
        
        # 3-1. 타임라인 데이터 조회 (사망 위치, 오브젝트 교환 분석용)
        timeline_data = None
        try:
            await rate_limit_delay()
            timeline_data = lol_watcher.match.timeline_by_match(MATCH_REGION, match_id)
        except ApiError as e:
            # 타임라인 데이터가 없어도 기본 분석은 가능
            pass
        except Exception as e:
            # 타임라인 데이터 조회 실패해도 계속 진행
            pass
        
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
            
            # 지표 계산 (metrics_calculator 모듈 사용)
            participant_id = participant['participantId']
            calculated_metrics = calculate_all_metrics(participant, match_detail, timeline_data)
            
            # 핵심 와드 추출
            key_wards = extract_key_wards(timeline_data, participant_id, team_id)
            
            # 타임라인 데이터 분석 (사망 위치 및 오브젝트 교환)
            deaths_in_enemy_territory = 0  # 적 진영에서 죽은 횟수
            deaths_after_objective = 0  # 오브젝트 처치 후 죽은 횟수
            deaths_before_objective_lost = 0  # 오브젝트 손실 전에 죽은 횟수
            
            if timeline_data and 'info' in timeline_data and 'frames' in timeline_data['info']:
                frames = timeline_data['info']['frames']
                for frame in frames:
                    if 'events' in frame:
                        for event in frame['events']:
                            event_type = event.get('type', '')
                            
                            # 사망 이벤트 분석
                            if event_type == 'CHAMPION_KILL' and event.get('victimId') == participant_id:
                                # 사망 위치 확인 (적 진영인지 판단)
                                x = event.get('position', {}).get('x', 7400)
                                y = event.get('position', {}).get('y', 7400)
                                
                                # 팀이 100이면 적 진영은 x < 7400, 팀이 200이면 적 진영은 x > 7400
                                if team_id == 100 and x < 6000:  # 적 진영 (대략적)
                                    deaths_in_enemy_territory += 1
                                elif team_id == 200 and x > 8800:  # 적 진영 (대략적)
                                    deaths_in_enemy_territory += 1
                            
                            # 오브젝트 처치 이벤트
                            if event_type in ['DRAGON_KILL', 'BARON_KILL', 'HERALD_KILL']:
                                killer_id = event.get('killerId', 0)
                                timestamp = event.get('timestamp', 0)
                                
                                # 오브젝트 처치 후 30초 이내에 죽었는지 확인
                                if killer_id == participant_id:
                                    for later_frame in frames:
                                        if later_frame.get('timestamp', 0) > timestamp:
                                            if 'events' in later_frame:
                                                for later_event in later_frame['events']:
                                                    if (later_event.get('type') == 'CHAMPION_KILL' and 
                                                        later_event.get('victimId') == participant_id and
                                                        later_event.get('timestamp', 0) - timestamp < 30000):
                                                        deaths_after_objective += 1
                                                        break
                            
                            # 오브젝트 손실 이벤트
                            if event_type in ['DRAGON_KILL', 'BARON_KILL', 'HERALD_KILL']:
                                killer_team = event.get('teamId', 0)
                                timestamp = event.get('timestamp', 0)
                                
                                # 우리 팀 오브젝트를 적이 가져갔고, 그 전에 죽었는지 확인
                                if killer_team != team_id:
                                    for prev_frame in frames:
                                        if prev_frame.get('timestamp', 0) < timestamp:
                                            if 'events' in prev_frame:
                                                for prev_event in prev_frame['events']:
                                                    if (prev_event.get('type') == 'CHAMPION_KILL' and 
                                                        prev_event.get('victimId') == participant_id and
                                                        timestamp - prev_event.get('timestamp', 0) < 30000):
                                                        deaths_before_objective_lost += 1
                                                        break
            
            participant_data = {
                'participantId': participant_id,  # 타임라인 이벤트 매칭용
                'summonerName': participant.get('riotIdGameName') or participant.get('summonerName', 'Unknown'),
                'championName': champion_name,
                'teamPosition': participant.get('teamPosition', 'UNKNOWN'),  # 포지션 정보
                'championRole': champion_info.get('role', 'Unknown'),  # 챔피언 역할
                'isTank': champion_info.get('isTank', False),  # 탱커 여부
                'isSupport': champion_info.get('isSupport', False),  # 서포터 여부
                'isCarry': champion_info.get('isCarry', False),  # 캐리형 여부
                'damageType': champion_info.get('damageType', 'Unknown'),  # 데미지 타입
                'championDescription': champion_info.get('description', ''),  # 챔피언 설명
                # 기본 KDA
                'kills': kills,
                'deaths': participant['deaths'],
                'assists': assists,
                'killParticipation': round(kill_participation, 1),  # 킬 관여율 (%)
                # 솔킬 및 특수 킬 지표
                'firstBloodKill': participant.get('firstBloodKill', False),
                'firstBloodAssist': participant.get('firstBloodAssist', False),
                'soloKills': participant.get('soloKills', 0),
                'doubleKills': participant.get('doubleKills', 0),
                'tripleKills': participant.get('tripleKills', 0),
                'quadraKills': participant.get('quadraKills', 0),
                'pentaKills': participant.get('pentaKills', 0),
                # 딜량 및 피해
                'totalDamageDealt': participant['totalDamageDealtToChampions'],
                'totalDamageTaken': participant['totalDamageTaken'],
                'damageDealtToObjectives': participant.get('damageDealtToObjectives', 0),
                'damageDealtToTurrets': participant.get('damageDealtToTurrets', 0),
                'trueDamageDealt': participant.get('trueDamageDealt', 0),
                # 시야 관련
                'visionScore': participant['visionScore'],
                'wardsPlaced': participant.get('wardsPlaced', 0),
                'wardsKilled': participant.get('wardsKilled', 0),
                'visionWardsBoughtInGame': participant.get('visionWardsBoughtInGame', 0),
                # 핵심 와드 (전략적 위치)
                'keyWards': key_wards,  # 최대 15개
                # 골드 및 CS
                'goldEarned': participant['goldEarned'],
                'totalMinionsKilled': participant.get('totalMinionsKilled', 0),
                'neutralMinionsKilled': participant.get('neutralMinionsKilled', 0),
                'totalCS': calculated_metrics['cs_total'],
                'csPerMinute': calculated_metrics['cs_per_min'],
                'goldPerMinute': calculated_metrics['gold_per_min'],
                # 타임라인 기반 지표 (10분 시점)
                'csAt10': calculated_metrics['csAt10'],
                'goldAt10': calculated_metrics['goldAt10'],
                'levelAt10': calculated_metrics['levelAt10'],
                'xpAt10': calculated_metrics['xpAt10'],
                # 효율성 지표
                'dpm': calculated_metrics['dpm'],  # 분당 딜량
                'damagePerGold': calculated_metrics['damagePerGold'],  # 딜/골드 비율
                'damagePerDeath': calculated_metrics['damagePerDeath'],  # 데스당 딜량
                'kdaRatio': calculated_metrics['kdaRatio'],  # KDA 비율
                'damagePerKill': calculated_metrics['damagePerKill'],  # 킬당 딜량
                'visionPerMinute': calculated_metrics['visionPerMinute'],  # 분당 시야 점수
                # 오브젝트 관련
                'turretKills': participant.get('turretKills', 0),
                'inhibitorKills': participant.get('inhibitorKills', 0),
                'dragonKills': participant.get('dragonKills', 0),
                'baronKills': participant.get('baronKills', 0),
                'firstTowerKill': participant.get('firstTowerKill', False),
                'firstTowerAssist': participant.get('firstTowerAssist', False),
                'firstInhibitorKill': participant.get('firstInhibitorKill', False),
                'firstInhibitorAssist': participant.get('firstInhibitorAssist', False),
                # 기타
                'totalHeal': participant.get('totalHeal', 0) + participant.get('totalHealsOnTeammates', 0),
                'totalShieldedOnTeammates': participant.get('totalShieldedOnTeammates', 0),
                'timeCCingOthers': participant.get('timeCCingOthers', 0),
                'totalTimeSpentDead': participant.get('totalTimeSpentDead', 0),
                'longestTimeSpentLiving': participant.get('longestTimeSpentLiving', 0),
                # 사망 위치 및 오브젝트 교환 분석
                'deathsInEnemyTerritory': deaths_in_enemy_territory,  # 적 진영에서 죽은 횟수
                'deathsAfterObjective': deaths_after_objective,  # 오브젝트 처치 후 죽은 횟수 (교환)
                'deathsBeforeObjectiveLost': deaths_before_objective_lost,  # 오브젝트 손실 전에 죽은 횟수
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
        
        # 4-1. 게임 주요 이벤트 및 요약 추출 (game_summary 모듈 사용)
        game_summary = extract_game_summary(timeline_data, match_detail, participants_data, target_team_id)
        
        # 5. OpenAI API로 분석 요청
        await ctx.send("🤖 AI가 경기를 분석 중...")
        
        system_prompt = """너는 리그오브레전드 데이터 분석 전문 코치야. 
주어진 **같은 팀 5명**의 경기 데이터를 정밀 분석해서 MVP와 범인(Troll)을 선정하고, 그 이유를 데이터를 바탕으로 논리적으로 설명해.

**[중요: 각 참가자 데이터에는 챔피언 정보와 상세 지표가 포함되어 있음]**

**챔피언 정보:**
- `championRole`: 챔피언의 역할 (Tank, Fighter, Mage, Assassin, Marksman, Support)
- `isTank`, `isSupport`, `isCarry`: 챔피언 특성
- `damageType`: 데미지 타입 (AD/AP/Hybrid)
- `championDescription`: 챔피언 설명

**주요 지표:**
- **KDA**: `kills`, `deaths`, `assists`, `killParticipation` (킬 관여율)
- **솔킬/특수 킬**: `soloKills` (솔로 킬), `firstBloodKill`, `doubleKills`, `tripleKills`, `quadraKills`, `pentaKills`
- **딜량**: `totalDamageDealt` (챔피언 딜), `damageDealtToObjectives` (오브젝트 딜), `damageDealtToTurrets` (타워 딜)
- **시야**: `visionScore`, `wardsPlaced` (와드 설치), `wardsKilled` (와드 제거), `visionWardsBoughtInGame` (제어 와드)
- **CS/골드**: `totalCS`, `csPerMinute`, `goldEarned`, `goldPerMinute`
- **10분 시점 지표**: `csAt10`, `goldAt10`, `levelAt10`, `xpAt10` (라인전 평가용)
- **효율성 지표**: `dpm` (분당 딜량), `damagePerGold` (딜/골드 비율), `damagePerDeath` (데스당 딜량), `kdaRatio` (KDA 비율), `damagePerKill` (킬당 딜량), `visionPerMinute` (분당 시야 점수)
- **오브젝트**: `turretKills`, `inhibitorKills`, `dragonKills`, `baronKills`, `firstTowerKill`
- **사망 위치 및 교환**: `deathsInEnemyTerritory` (적 진영에서 죽은 횟수), `deathsAfterObjective` (오브젝트 처치 후 죽은 횟수 - 교환), `deathsBeforeObjectiveLost` (오브젝트 손실 전에 죽은 횟수)
- **기타**: `totalHeal`, `timeCCingOthers` (CC 시간), `totalTimeSpentDead` (죽어있던 시간)

**[분석 절대 원칙 - 챔피언 특성 기반 평가]**
1. **캐리형 챔피언 (isCarry: true):** 딜량이 핵심 지표. 킬은 많은데 딜량이 낮으면 '킬딸'로 간주.
2. **탱커 챔피언 (isTank: true):** 딜량보다 받은 피해량과 킬 관여율이 중요. 데스가 많아도 받은 피해량이 압도적이면 '탱킹하느라 희생함'으로 참작.
3. **서포터 챔피언 (isSupport: true):**
   - **순수 서포터 (isCarry: false):** 절대 딜량과 킬 수로 평가하지 말 것.
     - **킬이 0이어도 정상**: 순수 힐 서포터(예: Milio, Soraka, Yuumi)는 킬이 0이어도 전혀 문제없음. 오히려 킬을 안 먹고 어시스트에 집중하는 것이 올바른 플레이.
     - **평가 기준**: 시야 점수, 어시스트 수, 킬 관여율, 힐/쉴드량이 핵심 지표. 이 지표들이 높다면 MVP 강력 후보.
     - **범인 선정 기준**: 시야 점수가 판당 시간 대비 터무니없이 낮으면(예: 20분 게임에 10점 미만) 태업으로 간주. 어시스트가 너무 적고(킬 관여율 낮음) 데스가 과도하게 많으면 문제.
   - **딜러 서포터 (isSupport: true AND isCarry: true):** 예: Zyra, Brand, Vel'Koz 등. 서포터 포지션이지만 딜량도 중요함. 시야 점수와 딜량을 모두 고려할 것. 딜량이 서포터치고 높으면 좋은 평가, 시야 점수가 낮으면 감점.
4. **챔피언 역할과 실제 포지션(teamPosition)을 함께 고려할 것.**

**[추가 평가 기준 - 상세 지표 활용]**
- **솔킬(`soloKills`)**: 개인 기량의 지표. 솔킬이 많으면 라인전이나 1:1 전투에서 우수함.
- **오브젝트 딜량(`damageDealtToObjectives`, `damageDealtToTurrets`)**: 용, 바론, 타워 딜량이 높으면 승리에 직접 기여한 것으로 평가.
- **오브젝트 처치(`turretKills`, `dragonKills`, `baronKills`)**: 오브젝트를 많이 처치했으면 전략적 기여도가 높음.
- **시야 지표**: `wardsPlaced`, `wardsKilled`, `visionWardsBoughtInGame`이 높으면 맵 컨트롤에 기여. `keyWards`는 전략적으로 중요한 위치(용/바론 앞, 적 정글 등)에 설치한 와드 목록. 핵심 와드가 많으면 전략적 판단력이 뛰어난 것으로 평가.
- **CS 효율(`csPerMinute`, `csAt10`)**: 포지션에 맞는 CS 수치인지 확인. 10분 CS가 낮으면 라인전 패배.
- **골드 효율(`goldPerMinute`, `goldAt10`)**: 골드 획득 효율이 높으면 좋은 평가. 10분 골드로 초반 우위 판단.
- **효율성 지표**: `dpm` (분당 딜량)이 높으면 좋음. `damagePerGold`가 높으면 골드 효율이 좋음. `damagePerDeath`가 높으면 죽어도 딜을 넣은 것.
- **CC 시간(`timeCCingOthers`)**: CC 챔피언의 경우 이 수치가 높으면 팀에 기여한 것으로 평가.
- **사망 위치(`deathsInEnemyTerritory`)**: 적 진영에서 죽은 횟수가 많으면 위험한 플레이를 했다는 의미. 하지만 오브젝트 교환(`deathsAfterObjective`)이면 정당화될 수 있음.
- **오브젝트 교환(`deathsAfterObjective`)**: 오브젝트를 처치한 후 죽은 경우, 교환이 성공한 것으로 평가. 용/바론을 먹고 죽었으면 긍정적 평가.
- **오브젝트 손실 전 사망(`deathsBeforeObjectiveLost`)**: 오브젝트를 잃기 전에 죽어서 팀이 오브젝트를 못 먹게 된 경우, 부정적 평가.

**[출력 형식 및 요구사항]**
다음 세 가지 항목을 반드시 포함하여 출력하되, 이모지를 사용하여 가독성을 높일 것.

**📖 게임 줄거리**
경기의 주요 흐름을 시간순으로 생생하게 요약해줘. (5-7줄 정도)
- 제공된 게임 단계별 요약(초반/중반/후반)과 골드 추이를 활용할 것
- 주요 이벤트(첫 킬, 용/바론/전령, 타워 파괴 등)를 자연스럽게 엮어서 스토리텔링
- 게임의 전환점과 승부의 갈림길이 된 순간들을 강조
- 재미있고 몰입감 있게 작성 (예: "초반 우위를 잡았지만 중반에 역전당했고...")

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

        # 게임 요약을 AI 프롬프트 형식으로 변환
        game_summary_text = format_game_summary_for_ai(game_summary)
        
        # JSON 데이터를 UTF-8로 인코딩하여 문자열로 변환
        participant_json = json.dumps(same_team, ensure_ascii=False, indent=2)
        
        user_prompt = f"""{game_summary_text}

같은 팀 5명의 경기 데이터:
{participant_json}"""
        
        try:
            # OpenAI API 호출 (UTF-8 인코딩 보장)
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

