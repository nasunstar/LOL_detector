"""
롤 경기 분석 테스트 스크립트

디스코드 봇 없이 직접 경기 분석을 테스트할 수 있는 스크립트입니다.
"""

import os
import json
import requests
import sys
import httpx  # httpx를 먼저 import

# httpx 헤더 인코딩 문제 해결
# httpx._models 모듈의 _normalize_header_value 함수를 직접 수정
_httpx_original_normalize = httpx._models._normalize_header_value

def patched_httpx_normalize(value, encoding=None):
    """UTF-8을 사용하는 헤더 값 정규화"""
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        try:
            # ASCII로 인코딩 가능하면 원본 함수 사용
            value.encode("ascii")
            return _httpx_original_normalize(value, encoding or "ascii")
        except UnicodeEncodeError:
            # 한글이 포함된 경우 UTF-8로 인코딩
            return value.encode("utf-8")
    return _httpx_original_normalize(value, encoding or "utf-8")

# 패치 적용 - httpx._models 모듈에 직접 적용
httpx._models._normalize_header_value = patched_httpx_normalize

# httpx.Headers 클래스를 직접 monkey patch
_original_headers_init = httpx.Headers.__init__

def patched_headers_init(self, headers=None, encoding=None):
    """httpx.Headers 초기화 시 UTF-8 인코딩 사용"""
    # encoding이 None이면 UTF-8로 설정
    if encoding is None:
        encoding = "utf-8"
    # 원본 함수 호출
    return _original_headers_init(self, headers, encoding)

httpx.Headers.__init__ = patched_headers_init

from dotenv import load_dotenv
from riotwatcher import LolWatcher, ApiError
from openai import OpenAI
import openai
import asyncio
import time
from game_summary import extract_game_summary, format_game_summary_for_ai
from metrics_calculator import calculate_all_metrics
from ward_analyzer import extract_key_wards

# Windows에서 UTF-8 인코딩 설정
if sys.platform == 'win32':
    import locale
    # 환경 변수 설정
    os.environ['PYTHONIOENCODING'] = 'utf-8'
    # 표준 출력 인코딩 설정
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except:
        pass
    # 로케일 설정 시도
    try:
        locale.setlocale(locale.LC_ALL, 'en_US.UTF-8')
    except:
        try:
            locale.setlocale(locale.LC_ALL, 'C.UTF-8')
        except:
            pass

# 환경 변수 로드
load_dotenv()

# API 클라이언트 초기화
RIOT_API_KEY = os.getenv('RIOT_API_KEY')
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')

# OpenAI API 키 인코딩 문제 해결
if OPENAI_API_KEY:
    # API 키에서 잘못된 문자 제거 (인코딩 문제로 인한 손상 방지)
    OPENAI_API_KEY = OPENAI_API_KEY.strip()
    # ASCII가 아닌 문자 제거 (API 키는 ASCII만 사용)
    OPENAI_API_KEY = ''.join(char for char in OPENAI_API_KEY if ord(char) < 128)
    # API 키 형식 검증 (sk-로 시작해야 함)
    if not OPENAI_API_KEY.startswith('sk-'):
        print("[경고] OpenAI API 키 형식이 올바르지 않습니다.")
        OPENAI_API_KEY = None

# OpenAI 클라이언트 초기화
# httpx 패치는 위에서 이미 적용됨
openai_client = OpenAI(api_key=OPENAI_API_KEY)

# 디버깅: 환경 변수 확인
if not RIOT_API_KEY:
    print("[경고] RIOT_API_KEY를 찾을 수 없습니다.")
    print(f"현재 디렉토리: {os.getcwd()}")
    print(f".env 파일 존재 여부: {os.path.exists('.env')}")
    if os.path.exists('.env'):
        with open('.env', 'r', encoding='utf-8') as f:
            content = f.read()
            print(f".env 파일 내용 (처음 200자): {content[:200]}")
    
if not OPENAI_API_KEY:
    print("[경고] OPENAI_API_KEY를 찾을 수 없습니다.")

if not RIOT_API_KEY or not OPENAI_API_KEY:
    raise ValueError("RIOT_API_KEY와 OPENAI_API_KEY가 .env 파일에 설정되어야 합니다.")

lol_watcher = LolWatcher(RIOT_API_KEY)
# openai_client는 위에서 이미 초기화됨

# 한국 서버 설정
REGION = 'kr'
MATCH_REGION = 'asia'

# Rate Limit 관리
MIN_REQUEST_INTERVAL = 0.06
MAX_REQUESTS_PER_WINDOW = 80
WINDOW_DURATION = 120

LAST_REQUEST_TIME = 0
REQUEST_COUNT = 0
REQUEST_WINDOW_START = time.time()

def rate_limit_delay():
    """Rate Limit을 준수하기 위한 딜레이 함수"""
    global LAST_REQUEST_TIME, REQUEST_COUNT, REQUEST_WINDOW_START
    
    current_time = time.time()
    
    if current_time - REQUEST_WINDOW_START >= WINDOW_DURATION:
        REQUEST_COUNT = 0
        REQUEST_WINDOW_START = current_time
    
    if REQUEST_COUNT >= MAX_REQUESTS_PER_WINDOW:
        wait_time = WINDOW_DURATION - (current_time - REQUEST_WINDOW_START)
        if wait_time > 0:
            print(f"⏳ Rate Limit 대기 중... {wait_time:.1f}초")
            time.sleep(wait_time)
            REQUEST_COUNT = 0
            REQUEST_WINDOW_START = time.time()
    
    time_since_last = current_time - LAST_REQUEST_TIME
    if time_since_last < MIN_REQUEST_INTERVAL:
        time.sleep(MIN_REQUEST_INTERVAL - time_since_last)
    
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
        print("⚠️ champions.json 파일을 찾을 수 없습니다.")
        return {}
    except json.JSONDecodeError:
        print("⚠️ champions.json 파일 형식이 올바르지 않습니다.")
        return {}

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

def analyze_match(summoner_name, tag):
    """소환사명과 태그로 최근 경기를 분석합니다."""
    print(f"\n{'='*60}")
    print(f"🔍 {summoner_name}#{tag}님의 경기 분석 시작")
    print(f"{'='*60}\n")
    
    try:
        # 1. PUUID 조회 (Account API 직접 호출)
        print("1️⃣ PUUID 조회 중...")
        rate_limit_delay()
        try:
            # Riot Account API는 글로벌 엔드포인트 사용 (americas, asia, europe)
            # 한국 서버는 asia 리전 사용
            account_url = f"https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{summoner_name}/{tag}"
            headers = {"X-Riot-Token": RIOT_API_KEY}
            response = requests.get(account_url, headers=headers, timeout=10)
            
            if response.status_code == 404:
                print(f"   ❌ 소환사를 찾을 수 없습니다: {summoner_name}#{tag}")
                return
            elif response.status_code == 429:
                retry_after = int(response.headers.get('Retry-After', 2))
                print(f"   ⏳ Rate Limit에 걸렸습니다. {retry_after}초 후 다시 시도해주세요.")
                return
            elif response.status_code != 200:
                print(f"   ❌ Riot API 오류: {response.status_code} - {response.text}")
                return
            
            account_info = response.json()
            puuid = account_info['puuid']
            print(f"   ✅ PUUID: {puuid[:8]}...")
        except Exception as e:
            print(f"   ❌ 오류 발생: {e}")
            return
        
        # 2. 최근 경기 조회 (솔로 랭크 또는 자유랭크 포함)
        print("\n2️⃣ 최근 경기 조회 중... (솔로 랭크 + 자유랭크)")
        rate_limit_delay()
        try:
            # queue 파라미터 없이 모든 큐 타입의 경기 조회
            # 420 = 솔로 랭크, 400 = 일반 draft, 440 = 자유랭크 등
            match_list = lol_watcher.match.matchlist_by_puuid(
                MATCH_REGION,
                puuid,
                count=1  # queue 파라미터 제거하여 모든 큐 타입 포함
            )
            
            if not match_list:
                print("   ❌ 최근 경기를 찾을 수 없습니다.")
                return
            
            match_id = match_list[0]
            print(f"   ✅ 매치 ID: {match_id}")
        except ApiError as e:
            if e.response.status_code == 429:
                retry_after = int(e.response.headers.get('Retry-After', 2))
                print(f"   ⏳ Rate Limit에 걸렸습니다. {retry_after}초 후 다시 시도해주세요.")
                return
            else:
                print(f"   ❌ 매치 리스트 조회 오류: {e}")
                return
        
        # 3. 매치 상세 정보 조회
        print("\n3️⃣ 매치 상세 정보 조회 중...")
        rate_limit_delay()
        try:
            match_detail = lol_watcher.match.by_id(MATCH_REGION, match_id)
            print("   ✅ 매치 정보 수집 완료")
        except ApiError as e:
            if e.response.status_code == 429:
                retry_after = int(e.response.headers.get('Retry-After', 2))
                print(f"   ⏳ Rate Limit에 걸렸습니다. {retry_after}초 후 다시 시도해주세요.")
                return
            else:
                print(f"   ❌ 매치 상세 정보 조회 오류: {e}")
                return
        
        # 3-1. 타임라인 데이터 조회 (사망 위치, 오브젝트 교환 분석용)
        print("   📍 타임라인 데이터 조회 중... (사망 위치 및 오브젝트 교환 분석)")
        timeline_data = None
        try:
            rate_limit_delay()
            timeline_data = lol_watcher.match.timeline_by_match(MATCH_REGION, match_id)
            print("   ✅ 타임라인 데이터 수집 완료")
        except ApiError as e:
            print(f"   ⚠️ 타임라인 데이터 조회 실패 (선택적 데이터): {e}")
            # 타임라인 데이터가 없어도 기본 분석은 가능
        except Exception as e:
            print(f"   ⚠️ 타임라인 데이터 조회 실패: {e}")
        
        # 4. 참가자 데이터 추출
        print("\n4️⃣ 참가자 데이터 추출 중...")
        participants_data = []
        target_participant = None
        
        # 팀별 총 킬 수 계산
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
            
            kill_participation = ((kills + assists) / total_kills * 100) if total_kills > 0 else 0
            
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
                                # x, y 좌표로 판단 (맵 크기: 14800 x 14800, 중앙: 7400, 7400)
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
                                    # 이후 프레임에서 이 플레이어의 사망 확인
                                    for later_frame in frames:
                                        if later_frame.get('timestamp', 0) > timestamp:
                                            if 'events' in later_frame:
                                                for later_event in later_frame['events']:
                                                    if (later_event.get('type') == 'CHAMPION_KILL' and 
                                                        later_event.get('victimId') == participant_id and
                                                        later_event.get('timestamp', 0) - timestamp < 30000):  # 30초 이내
                                                        deaths_after_objective += 1
                                                        break
                            
                            # 오브젝트 손실 이벤트
                            if event_type in ['DRAGON_KILL', 'BARON_KILL', 'HERALD_KILL']:
                                killer_team = event.get('teamId', 0)
                                timestamp = event.get('timestamp', 0)
                                
                                # 우리 팀 오브젝트를 적이 가져갔고, 그 전에 죽었는지 확인
                                if killer_team != team_id:
                                    # 이전 프레임에서 이 플레이어의 사망 확인
                                    for prev_frame in frames:
                                        if prev_frame.get('timestamp', 0) < timestamp:
                                            if 'events' in prev_frame:
                                                for prev_event in prev_frame['events']:
                                                    if (prev_event.get('type') == 'CHAMPION_KILL' and 
                                                        prev_event.get('victimId') == participant_id and
                                                        timestamp - prev_event.get('timestamp', 0) < 30000):  # 30초 이내
                                                        deaths_before_objective_lost += 1
                                                        break
            
            # 세부 지표와 함수 지표를 특징으로 하는 구조
            participant_data = {
                # === 기본 정보 ===
                'participantId': participant_id,
                'summonerName': participant.get('riotIdGameName') or participant.get('summonerName', 'Unknown'),
                'championName': champion_name,
                'teamPosition': participant.get('teamPosition', 'UNKNOWN'),
                'championRole': champion_info.get('role', 'Unknown'),
                'isTank': champion_info.get('isTank', False),
                'isSupport': champion_info.get('isSupport', False),
                'isCarry': champion_info.get('isCarry', False),
                'damageType': champion_info.get('damageType', 'Unknown'),
                'championDescription': champion_info.get('description', ''),
                
                # === 함수 지표 (계산된 지표) - 특징 ===
                # 효율성 지표
                'dpm': calculated_metrics['dpm'],  # 분당 딜량
                'damagePerGold': calculated_metrics['damagePerGold'],  # 딜/골드 비율
                'damagePerDeath': calculated_metrics['damagePerDeath'],  # 데스당 딜량
                'kdaRatio': calculated_metrics['kdaRatio'],  # KDA 비율
                'damagePerKill': calculated_metrics['damagePerKill'],  # 킬당 딜량
                'visionPerMinute': calculated_metrics['visionPerMinute'],  # 분당 시야 점수
                # 타임라인 기반 지표 (10분 시점)
                'csAt10': calculated_metrics['csAt10'],
                'goldAt10': calculated_metrics['goldAt10'],
                'levelAt10': calculated_metrics['levelAt10'],
                'xpAt10': calculated_metrics['xpAt10'],
                # 분당 지표
                'csPerMinute': calculated_metrics['cs_per_min'],
                'goldPerMinute': calculated_metrics['gold_per_min'],
                
                # === 세부 지표 - 특징 ===
                # 솔킬 및 특수 킬 지표
                'soloKills': participant.get('soloKills', 0),
                'firstBloodKill': participant.get('firstBloodKill', False),
                'firstBloodAssist': participant.get('firstBloodAssist', False),
                'doubleKills': participant.get('doubleKills', 0),
                'tripleKills': participant.get('tripleKills', 0),
                'quadraKills': participant.get('quadraKills', 0),
                'pentaKills': participant.get('pentaKills', 0),
                # 오브젝트 딜량 및 처치
                'damageDealtToObjectives': participant.get('damageDealtToObjectives', 0),
                'damageDealtToTurrets': participant.get('damageDealtToTurrets', 0),
                'turretKills': participant.get('turretKills', 0),
                'inhibitorKills': participant.get('inhibitorKills', 0),
                'dragonKills': participant.get('dragonKills', 0),
                'baronKills': participant.get('baronKills', 0),
                'firstTowerKill': participant.get('firstTowerKill', False),
                'firstTowerAssist': participant.get('firstTowerAssist', False),
                'firstInhibitorKill': participant.get('firstInhibitorKill', False),
                'firstInhibitorAssist': participant.get('firstInhibitorAssist', False),
                # 시야 관련 세부 지표
                'visionScore': participant['visionScore'],
                'wardsPlaced': participant.get('wardsPlaced', 0),
                'wardsKilled': participant.get('wardsKilled', 0),
                'visionWardsBoughtInGame': participant.get('visionWardsBoughtInGame', 0),
                'keyWards': key_wards,  # 핵심 와드 (전략적 위치)
                # 사망 위치 및 오브젝트 교환 분석
                'deathsInEnemyTerritory': deaths_in_enemy_territory,
                'deathsAfterObjective': deaths_after_objective,
                'deathsBeforeObjectiveLost': deaths_before_objective_lost,
                # 기타 세부 지표
                'totalDamageTaken': participant['totalDamageTaken'],
                'trueDamageDealt': participant.get('trueDamageDealt', 0),
                'totalHeal': participant.get('totalHeal', 0) + participant.get('totalHealsOnTeammates', 0),
                'totalShieldedOnTeammates': participant.get('totalShieldedOnTeammates', 0),
                'timeCCingOthers': participant.get('timeCCingOthers', 0),
                'totalTimeSpentDead': participant.get('totalTimeSpentDead', 0),
                'longestTimeSpentLiving': participant.get('longestTimeSpentLiving', 0),
                
                # === 기본 지표 (참고용) ===
                'totalDamageDealt': participant['totalDamageDealtToChampions'],
                'totalCS': calculated_metrics['cs_total'],
                'goldEarned': participant['goldEarned'],
                'totalMinionsKilled': participant.get('totalMinionsKilled', 0),
                'neutralMinionsKilled': participant.get('neutralMinionsKilled', 0),
                'kills': kills,
                'deaths': participant['deaths'],
                'assists': assists,
                'killParticipation': round(kill_participation, 1),
                
                # === 메타 정보 ===
                'win': participant['win'],
                'teamId': team_id
            }
            participants_data.append(participant_data)
            
            if participant['puuid'] == puuid:
                target_participant = participant_data
        
        if not target_participant:
            print("   ❌ 참가자 정보를 찾을 수 없습니다.")
            return
        
        # 같은 팀 멤버 필터링
        target_team_id = target_participant['teamId']
        same_team = [p for p in participants_data if p['teamId'] == target_team_id]
        
        print(f"   ✅ 같은 팀 5명 데이터 추출 완료")
        print(f"   📊 경기 결과: {'승리' if target_participant['win'] else '패배'}")
        
        # 4-1. 게임 주요 이벤트 및 요약 추출 (game_summary 모듈 사용)
        print("   📖 게임 줄거리 데이터 생성 중...")
        game_summary = extract_game_summary(timeline_data, match_detail, participants_data, target_team_id)
        
        # 5. AI 분석
        print("\n5️⃣ AI 분석 중...")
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
- **오브젝트**: `turretKills`, `inhibitorKills`, `dragonKills`, `baronKills`, `firstTowerKill`
- **사망 위치 및 교환**: `deathsInEnemyTerritory` (적 진영에서 죽은 횟수), `deathsAfterObjective` (오브젝트 처치 후 죽은 횟수 - 교환), `deathsBeforeObjectiveLost` (오브젝트 손실 전에 죽은 횟수)
- **기타**: `totalHeal`, `timeCCingOthers` (CC 시간), `totalTimeSpentDead` (죽어있던 시간)

**[분석 절대 원칙 - 챔피언 특성 기반 평가]**
1. **캐리형 챔피언 (isCarry: true):** 
   - 딜량(`totalDamageDealt`)이 핵심 지표. 킬은 많은데 딜량이 낮으면 '킬딸'로 간주.
   - `soloKills`가 높으면 개인 기량이 뛰어난 것으로 평가.
   - `damageDealtToTurrets`와 `damageDealtToObjectives`도 중요. 오브젝트 딜량이 높으면 승리에 기여한 것으로 평가.
2. **탱커 챔피언 (isTank: true):** 
   - 딜량보다 받은 피해량(`totalDamageTaken`)과 킬 관여율이 중요. 
   - 데스가 많아도 받은 피해량이 압도적이면 '탱킹하느라 희생함'으로 참작.
   - `timeCCingOthers`가 높으면 CC로 팀에 기여한 것으로 평가.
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
        # JSON 직렬화 가능한 데이터만 포함 (예: datetime, set 등 제거)
        try:
            # JSON 직렬화 가능하도록 데이터 정리
            clean_same_team = []
            for p in same_team:
                clean_p = {}
                for key, value in p.items():
                    # JSON 직렬화 가능한 타입만 포함
                    if isinstance(value, (str, int, float, bool, list, dict, type(None))):
                        # 문자열에 제어 문자 제거
                        if isinstance(value, str):
                            # 제어 문자 제거 (탭, 개행 등은 유지)
                            value = ''.join(char for char in value if ord(char) >= 32 or char in '\n\r\t')
                        clean_p[key] = value
                    elif isinstance(value, (set, tuple)):
                        clean_p[key] = list(value)
                    else:
                        # 기타 타입은 문자열로 변환
                        clean_p[key] = str(value)
                clean_same_team.append(clean_p)
            
            # JSON 직렬화 시도
            participant_json = json.dumps(clean_same_team, ensure_ascii=False, indent=2)
            
            # JSON 유효성 검증
            json.loads(participant_json)  # 역직렬화로 검증
            
        except (TypeError, ValueError) as json_err:
            print(f"   ⚠️ JSON 직렬화 오류: {json_err}")
            import traceback
            traceback.print_exc()
            # 원본 데이터로 시도 (default=str 사용)
            try:
                participant_json = json.dumps(same_team, ensure_ascii=False, indent=2, default=str)
                json.loads(participant_json)  # 검증
            except Exception as e2:
                print(f"   ❌ JSON 직렬화 완전 실패: {e2}")
                print("   💡 문제가 있는 데이터 필드 확인 중...")
                # 각 필드별로 검증
                for i, p in enumerate(same_team):
                    for key, value in p.items():
                        try:
                            json.dumps({key: value}, ensure_ascii=False, default=str)
                        except Exception as field_err:
                            print(f"   ⚠️ 문제 필드 [{i}].{key}: {type(value)} = {str(value)[:50]}")
                return
        
        user_prompt = f"""{game_summary_text}

같은 팀 5명의 경기 데이터:
{participant_json}"""
        
        # 디버깅: 프롬프트 길이 확인
        prompt_length = len(user_prompt) + len(system_prompt)
        print(f"   📊 프롬프트 길이: {prompt_length:,} 문자 (약 {prompt_length // 4:,} 토큰)")
        print(f"   📊 JSON 길이: {len(participant_json):,} 문자")
        
        # 메시지 검증
        try:
            # System prompt 검증
            system_prompt_bytes = system_prompt.encode('utf-8')
            # User prompt 검증
            user_prompt_bytes = user_prompt.encode('utf-8')
            print(f"   ✅ 메시지 인코딩 검증 완료")
        except UnicodeEncodeError as enc_err:
            print(f"   ❌ 인코딩 오류: {enc_err}")
            return
        
        try:
            # OpenAI API 호출 전에 패치 재확인
            # httpx 모듈이 다시 로드되었을 수 있으므로 패치 재적용
            if httpx._models._normalize_header_value is not patched_httpx_normalize:
                httpx._models._normalize_header_value = patched_httpx_normalize
            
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
        except openai.BadRequestError as e:
            print(f"   ❌ OpenAI API Bad Request 오류: {e}")
            print("   💡 가능한 원인: 메시지가 너무 길거나 JSON 형식 오류")
            print(f"   📊 System Prompt 길이: {len(system_prompt):,} 문자")
            print(f"   📊 User Prompt 길이: {len(user_prompt):,} 문자")
            print(f"   📊 총 길이: {len(system_prompt) + len(user_prompt):,} 문자")
            
            # JSON 데이터 크기 확인
            if len(participant_json) > 50000:
                print(f"   ⚠️ JSON 데이터가 너무 큽니다: {len(participant_json):,} 문자")
                print("   💡 JSON 데이터를 축약하여 재시도...")
                # JSON을 더 간결하게 만들기
                try:
                    # keyWards를 요약 형식으로 변환
                    for p in clean_same_team:
                        if 'keyWards' in p and isinstance(p['keyWards'], list):
                            # 와드 개수만 저장
                            p['keyWardsCount'] = len(p['keyWards'])
                            # 처음 5개만 저장
                            p['keyWards'] = p['keyWards'][:5]
                    
                    participant_json = json.dumps(clean_same_team, ensure_ascii=False, indent=2)
                    user_prompt = f"""{game_summary_text}

같은 팀 5명의 경기 데이터:
{participant_json}"""
                    
                    response = openai_client.chat.completions.create(
                        model="gpt-4o-mini",
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        temperature=0.7
                    )
                    analysis_result = response.choices[0].message.content
                except Exception as e2:
                    print(f"   ❌ 재시도 실패: {e2}")
                    import traceback
                    traceback.print_exc()
                    return
            else:
                # 에러 응답 상세 정보 확인
                try:
                    if hasattr(e, 'response') and e.response is not None:
                        error_body = e.response.text
                        print(f"   📋 에러 응답 본문: {error_body}")
                    elif hasattr(e, 'body') and e.body:
                        print(f"   📋 에러 본문: {e.body}")
                except Exception as err_info:
                    print(f"   ⚠️ 에러 정보 추출 실패: {err_info}")
                
                # JSON 유효성 재검증
                try:
                    test_json = json.loads(participant_json)
                    print(f"   ✅ JSON 유효성 검증 통과")
                except json.JSONDecodeError as json_err:
                    print(f"   ❌ JSON 유효성 검증 실패: {json_err}")
                    print(f"   📍 JSON 오류 위치: {json_err.pos if hasattr(json_err, 'pos') else '알 수 없음'}")
                
                # 간단한 테스트 요청으로 API 연결 확인 (영어로 테스트)
                print("   🔍 API 연결 테스트 중...")
                try:
                    test_response = openai_client.chat.completions.create(
                        model="gpt-4o-mini",
                        messages=[
                            {"role": "user", "content": "test"}
                        ],
                        max_tokens=10
                    )
                    print("   ✅ API 연결 정상")
                except Exception as test_err:
                    print(f"   ❌ API 연결 테스트 실패: {test_err}")
                    print("   💡 httpx 패치가 문제일 수 있습니다. 패치를 제거하고 재시도...")
                    # httpx 패치 제거 후 재시도 (원본 함수 복원)
                    try:
                        # 원본 함수 복원
                        httpx._models._normalize_header_value = _httpx_original_normalize
                    except:
                        # 복원 실패 시 그냥 진행
                        pass
                    # 새로운 클라이언트 생성 (로컬 변수로 생성)
                    retry_client = OpenAI(api_key=OPENAI_API_KEY)
                    print("   🔄 패치 제거 후 재시도...")
                    try:
                        response = retry_client.chat.completions.create(
                            model="gpt-4o-mini",
                            messages=[
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": user_prompt}
                            ],
                            temperature=0.7
                        )
                        analysis_result = response.choices[0].message.content
                        print("   ✅ 패치 제거 후 성공!")
                    except Exception as retry_err:
                        print(f"   ❌ 재시도 실패: {retry_err}")
                        import traceback
                        traceback.print_exc()
                        return
                
                import traceback
                traceback.print_exc()
                return
        except UnicodeEncodeError as e:
            print(f"   ❌ 인코딩 오류: {e}")
            import traceback
            traceback.print_exc()
            return
        except Exception as e:
            print(f"   ❌ OpenAI API 오류: {e}")
            import traceback
            traceback.print_exc()
            return
        
        # 6. 결과 출력
        print("\n" + "="*60)
        print("📊 AI 분석 결과")
        print("="*60)
        print(analysis_result)
        print("\n" + "="*60)
        print("📈 당신의 통계")
        print("="*60)
        kda = f"{target_participant['kills']}/{target_participant['deaths']}/{target_participant['assists']}"
        print(f"챔피언: {target_participant['championName']}")
        print(f"K/D/A: {kda}")
        print(f"딜량: {target_participant['totalDamageDealt']:,}")
        print(f"받은 피해: {target_participant['totalDamageTaken']:,}")
        print(f"시야 점수: {target_participant['visionScore']}")
        print(f"골드: {target_participant['goldEarned']:,}")
        print(f"킬 관여율: {target_participant['killParticipation']}%")
        print("="*60 + "\n")
        
    except Exception as e:
        print(f"\n❌ 오류가 발생했습니다: {str(e)}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    print("="*60)
    print("롤 경기 분석 테스트 스크립트")
    print("="*60)
    
    while True:
        try:
            summoner_input = input("\n소환사명#태그를 입력하세요 (종료: quit): ").strip()
            
            if summoner_input.lower() in ['quit', 'q', 'exit']:
                print("\n프로그램을 종료합니다.")
                break
            
            if '#' not in summoner_input:
                print("❌ 올바른 형식으로 입력해주세요: 소환사명#태그")
                continue
            
            summoner_name, tag = summoner_input.rsplit('#', 1)
            analyze_match(summoner_name, tag)
            
        except KeyboardInterrupt:
            print("\n\n프로그램을 종료합니다.")
            break
        except Exception as e:
            print(f"\n❌ 오류: {e}")

