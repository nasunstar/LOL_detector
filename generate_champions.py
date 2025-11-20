"""
챔피언 데이터베이스 자동 생성 스크립트

Riot API에서 챔피언 목록을 가져오고, OpenAI API를 사용하여
각 챔피언의 맞춤형 전략 설명을 자동으로 생성합니다.

사용법:
    python generate_champions.py
"""

import os
import requests
import json
from openai import OpenAI
from dotenv import load_dotenv
import time
from datetime import datetime

# 환경 변수 로드
load_dotenv()

# OpenAI API 키 가져오기
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
if not OPENAI_API_KEY:
    raise ValueError("OPENAI_API_KEY가 .env 파일에 설정되어야 합니다.")

client = OpenAI(api_key=OPENAI_API_KEY)


def get_ai_description(champion_name, role, damage_type):
    """
    OpenAI에게 챔피언의 핵심 평가 기준을 물어보는 함수
    """
    prompt = f"""
    League of Legends 챔피언 '{champion_name}'에 대한 데이터를 만들고 있어.
    이 챔피언의 주 역할은 {role}이고, 데미지 타입은 {damage_type}야.
    
    '범인 찾기 앱'에서 이 챔피언을 평가할 때 가장 중요한 기준을 한 문장으로 설명해줘.
    
    조건:
    1. 한국어로 작성할 것.
    2. 50자 이내로 짧게.
    3. 이 챔피언의 특성(스택, 피흡, 암살, 포킹, 시야 등)을 구체적으로 언급할 것.
    
    예시 형식:
    - 나서스: 스택 농사가 핵심이며, 후반 왕귀력과 탱킹 능력이 중요함.
    - 룰루: 딜량보다는 아군 보호(변이, 실드)와 생존 여부가 중요함.
    """
    
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",  # gpt-3.5-turbo나 gpt-4o-mini 추천 (빠르고 저렴함)
            messages=[
                {"role": "system", "content": "You are a LoL expert helper."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.7
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"\n[오류] {champion_name} 설명 생성 실패: {e}")
        return "데이터 분석 중..."


def fetch_and_generate_champions():
    """
    Riot API에서 챔피언 데이터를 가져오고, OpenAI로 설명을 생성합니다.
    """
    # Windows 콘솔 인코딩 설정
    import sys
    if sys.platform == 'win32':
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    
    print("Riot API에서 챔피언 목록을 가져오는 중...")
    
    # 1. Riot API로 챔피언 목록 가져오기
    try:
        version_url = "https://ddragon.leagueoflegends.com/api/versions.json"
        versions = requests.get(version_url, timeout=10).json()
        latest_version = versions[0]
        
        data_url = f"https://ddragon.leagueoflegends.com/cdn/{latest_version}/data/en_US/champion.json"
        response = requests.get(data_url, timeout=10)
        response.raise_for_status()
        champion_data = response.json()['data']
    except Exception as e:
        print(f"[오류] Riot API 호출 실패: {e}")
        return
    
    formatted_data = {}
    total_count = len(champion_data)
    
    print(f"[성공] 총 {total_count}명의 챔피언을 발견했습니다.")
    print("AI 설명 생성 중... (시간이 조금 걸릴 수 있습니다)")
    print("-" * 60)
    
    # 2. 각 챔피언 처리
    for idx, (name, info) in enumerate(champion_data.items(), 1):
        tags = info['tags']
        stats = info['info']
        
        # 기본 로직
        primary_role = tags[0]
        is_tank = 'Tank' in tags or (stats['defense'] >= 7)
        is_support = 'Support' in tags
        is_carry = False
        
        if 'Marksman' in tags or 'Assassin' in tags:
            is_carry = True
        elif ('Fighter' in tags or 'Mage' in tags) and (stats['attack'] >= 7 or stats['magic'] >= 8):
            is_carry = True
        
        damage_type = "AD"
        if stats['magic'] > stats['attack']:
            damage_type = "AP"
        elif abs(stats['attack'] - stats['magic']) <= 2 and (stats['attack'] > 4 and stats['magic'] > 4):
            damage_type = "Hybrid"
        
        # 예외 처리
        if name in ["Kaisa", "Ezreal", "Kayle", "Varus", "KogMaw"]:
            damage_type = "Hybrid"
        
        # --- [핵심] AI에게 설명 요청하기 ---
        print(f"[{idx:3d}/{total_count}] {name:15s} | {primary_role:10s} | 설명 생성 중...", end="\r")
        
        description = get_ai_description(name, primary_role, damage_type)
        
        formatted_data[name] = {
            "role": primary_role,
            "isTank": is_tank,
            "isSupport": is_support,
            "isCarry": is_carry,
            "damageType": damage_type,
            "description": description  # AI가 써준 설명
        }
        
        # API 호출 제한을 피하기 위해 약간의 딜레이
        time.sleep(0.1)
    
    # 3. 기존 파일 백업 (있는 경우)
    backup_filename = f"champions_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    if os.path.exists('champions.json'):
        try:
            with open('champions.json', 'r', encoding='utf-8') as f:
                backup_data = json.load(f)
            with open(backup_filename, 'w', encoding='utf-8') as f:
                json.dump(backup_data, f, indent=2, ensure_ascii=False)
            print(f"\n[백업] 기존 파일을 백업했습니다: {backup_filename}")
        except Exception as e:
            print(f"\n[경고] 백업 실패: {e}")
    
    # 4. 새 파일 저장
    final_json = {"champions": formatted_data}
    with open('champions.json', 'w', encoding='utf-8') as f:
        json.dump(final_json, f, indent=2, ensure_ascii=False)
    
    print("-" * 60)
    print(f"[완료] {total_count}명의 챔피언 데이터가 'champions.json'에 저장되었습니다.")
    print(f"[통계] 생성된 챔피언 수: {len(formatted_data)}")


if __name__ == "__main__":
    try:
        fetch_and_generate_champions()
    except KeyboardInterrupt:
        print("\n\n[중단] 사용자에 의해 중단되었습니다.")
    except Exception as e:
        print(f"\n[오류] 오류 발생: {e}")

