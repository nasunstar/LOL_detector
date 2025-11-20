"""
와드 분석 모듈

타임라인 데이터에서 와드 이벤트를 추출하고, 전략적으로 중요한 위치의 와드만 필터링합니다.
"""


def get_ward_location_name(x, y):
    """
    와드 좌표를 의미 있는 위치 이름으로 변환
    
    맵 크기: 14800 x 14800
    중앙: 7400, 7400
    
    Args:
        x, y: 와드 좌표
    
    Returns:
        str: 위치 이름 (예: "용 앞", "바론 앞", "적 정글" 등)
    """
    # 용 위치 (하단): 약 (9800, 10400)
    # 바론 위치 (상단): 약 (5000, 4400)
    # 강 위치: 중앙 라인
    
    dragon_x, dragon_y = 9800, 10400
    baron_x, baron_y = 5000, 4400
    
    # 용 앞 (반경 2000 이내)
    if ((x - dragon_x) ** 2 + (y - dragon_y) ** 2) ** 0.5 < 2000:
        return "용 앞"
    
    # 바론 앞 (반경 2000 이내)
    if ((x - baron_x) ** 2 + (y - baron_y) ** 2) ** 0.5 < 2000:
        return "바론 앞"
    
    # 강 (중앙 라인 근처)
    if 6000 < x < 8800 and 6000 < y < 8800:
        return "강"
    
    # 적 정글 (팀 100 기준: x < 6000, 팀 200 기준: x > 8800)
    if x < 6000 or x > 8800:
        if y < 6000:  # 상단 정글
            return "적 정글(상단)"
        elif y > 8800:  # 하단 정글
            return "적 정글(하단)"
        else:
            return "적 정글"
    
    # 우리 정글
    if 6000 < x < 8800:
        if y < 6000:
            return "우리 정글(상단)"
        elif y > 8800:
            return "우리 정글(하단)"
        else:
            return "우리 정글"
    
    return "기타"


def extract_key_wards(timeline_data, participant_id, team_id):
    """
    타임라인 데이터에서 핵심 와드만 추출
    
    핵심 와드 기준:
    1. 제어 와드 (VISION_WARD)
    2. 용/바론 앞 와드
    3. 적 정글 와드
    4. 강 와드 (중요 교전 지역)
    
    Args:
        timeline_data: Riot API timeline 데이터
        participant_id: 참가자 ID
        team_id: 팀 ID
    
    Returns:
        list: 핵심 와드 리스트 (최대 15개)
    """
    if not timeline_data or 'info' not in timeline_data or 'frames' not in timeline_data['info']:
        return []
    
    key_wards = []
    frames = timeline_data['info']['frames']
    
    for frame in frames:
        if 'events' not in frame:
            continue
        
        for event in frame['events']:
            event_type = event.get('type', '')
            
            # 와드 설치 이벤트
            if event_type == 'WARD_PLACED':
                creator_id = event.get('creatorId', 0)
                
                # 해당 참가자가 설치한 와드만
                if creator_id == participant_id:
                    timestamp = event.get('timestamp', 0)
                    x = event.get('position', {}).get('x', 0)
                    y = event.get('position', {}).get('y', 0)
                    ward_type = event.get('wardType', 'SIGHT_WARD')
                    
                    # 위치 이름 변환
                    location = get_ward_location_name(x, y)
                    
                    # 핵심 와드 필터링
                    is_key_ward = False
                    
                    # 1. 제어 와드는 모두 핵심
                    if ward_type == 'VISION_WARD':
                        is_key_ward = True
                    
                    # 2. 용/바론 앞 와드는 모두 핵심
                    elif location in ['용 앞', '바론 앞']:
                        is_key_ward = True
                    
                    # 3. 적 정글 와드는 핵심
                    elif '적 정글' in location:
                        is_key_ward = True
                    
                    # 4. 강 와드는 핵심
                    elif location == '강':
                        is_key_ward = True
                    
                    if is_key_ward:
                        # 시간 변환 (밀리초 → 분:초)
                        minutes = int(timestamp / 60000)
                        seconds = int((timestamp % 60000) / 1000)
                        time_str = f"{minutes}:{seconds:02d}"
                        
                        ward_type_kr = "제어 와드" if ward_type == 'VISION_WARD' else "일반 와드"
                        
                        key_wards.append({
                            'time': time_str,
                            'location': location,
                            'type': ward_type_kr
                        })
    
    # 최대 15개만 반환 (시간순 정렬)
    key_wards.sort(key=lambda w: w['time'])
    return key_wards[:15]


def get_ward_location_summary(key_wards):
    """
    핵심 와드 리스트를 요약 형식으로 변환
    
    Args:
        key_wards: 핵심 와드 리스트
    
    Returns:
        dict: 위치별 와드 개수 요약
    """
    summary = {}
    
    for ward in key_wards:
        location = ward['location']
        if location not in summary:
            summary[location] = {'total': 0, 'control': 0}
        
        summary[location]['total'] += 1
        if ward['type'] == '제어 와드':
            summary[location]['control'] += 1
    
    return summary

