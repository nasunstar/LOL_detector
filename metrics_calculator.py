"""
지표 계산 모듈

효율성 지표, 10분 시점 지표, 기본 지표 등을 계산하는 함수들을 제공합니다.
"""


def calculate_basic_metrics(participant, game_duration):
    """
    기본 지표 계산 (CS, 골드 등)
    
    Args:
        participant: Riot API participant 데이터
        game_duration: 게임 시간 (분 단위)
    
    Returns:
        dict: 기본 지표 딕셔너리
    """
    cs_total = participant.get('totalMinionsKilled', 0) + participant.get('neutralMinionsKilled', 0)
    cs_per_min = round(cs_total / game_duration, 1) if game_duration > 0 else 0
    gold_per_min = round(participant['goldEarned'] / game_duration, 1) if game_duration > 0 else 0
    
    return {
        'cs_total': cs_total,
        'cs_per_min': cs_per_min,
        'gold_per_min': gold_per_min
    }


def calculate_efficiency_metrics(participant, game_duration):
    """
    효율성 지표 계산 (DPM, KDA Ratio 등)
    
    Args:
        participant: Riot API participant 데이터
        game_duration: 게임 시간 (분 단위)
    
    Returns:
        dict: 효율성 지표 딕셔너리
    """
    total_damage = participant['totalDamageDealtToChampions']
    deaths = participant['deaths']
    kills = participant['kills']
    assists = participant['assists']
    
    # 분당 딜량
    dpm = round(total_damage / game_duration, 1) if game_duration > 0 else 0
    
    # 딜/골드 비율
    damage_per_gold = round(total_damage / participant['goldEarned'], 2) if participant['goldEarned'] > 0 else 0
    
    # 데스당 딜량
    damage_per_death = round(total_damage / max(deaths, 1), 0)
    
    # KDA 비율
    kda_ratio = round((kills + assists) / max(deaths, 1), 2)
    
    # 킬당 딜량
    damage_per_kill = round(total_damage / max(kills, 1), 0) if kills > 0 else 0
    
    # 분당 시야 점수
    vision_per_min = round(participant['visionScore'] / game_duration, 1) if game_duration > 0 else 0
    
    return {
        'dpm': dpm,
        'damagePerGold': damage_per_gold,
        'damagePerDeath': damage_per_death,
        'kdaRatio': kda_ratio,
        'damagePerKill': damage_per_kill,
        'visionPerMinute': vision_per_min
    }


def extract_timeline_metrics_at_10(timeline_data, participant_id):
    """
    타임라인 데이터에서 10분 시점 지표 추출
    
    Args:
        timeline_data: Riot API timeline 데이터
        participant_id: 참가자 ID
    
    Returns:
        dict: 10분 시점 지표 딕셔너리 (csAt10, goldAt10, levelAt10, xpAt10)
    """
    cs_at_10 = 0
    gold_at_10 = 0
    level_at_10 = 0
    xp_at_10 = 0
    
    if timeline_data and 'info' in timeline_data and 'frames' in timeline_data['info']:
        frames = timeline_data['info']['frames']
        for frame in frames:
            timestamp = frame.get('timestamp', 0) / 1000  # 초 단위
            minute = int(timestamp / 60)
            
            if minute == 10 and 'participantFrames' in frame:
                pid_str = str(participant_id)
                if pid_str in frame['participantFrames']:
                    pframe = frame['participantFrames'][pid_str]
                    cs_at_10 = pframe.get('minionsKilled', 0) + pframe.get('jungleMinionsKilled', 0)
                    gold_at_10 = pframe.get('totalGold', 0)
                    level_at_10 = pframe.get('level', 1)
                    xp_at_10 = pframe.get('xp', 0)
                    break
    
    return {
        'csAt10': cs_at_10,
        'goldAt10': gold_at_10,
        'levelAt10': level_at_10,
        'xpAt10': xp_at_10
    }


def calculate_all_metrics(participant, match_detail, timeline_data):
    """
    모든 지표를 계산하여 반환
    
    Args:
        participant: Riot API participant 데이터
        match_detail: Riot API match detail 데이터
        timeline_data: Riot API timeline 데이터
    
    Returns:
        dict: 모든 계산된 지표 딕셔너리
    """
    # 게임 시간 계산
    game_duration = match_detail['info']['gameDuration'] / 60  # 분 단위
    
    # 기본 지표
    basic_metrics = calculate_basic_metrics(participant, game_duration)
    
    # 효율성 지표
    efficiency_metrics = calculate_efficiency_metrics(participant, game_duration)
    
    # 10분 시점 지표
    participant_id = participant['participantId']
    timeline_metrics = extract_timeline_metrics_at_10(timeline_data, participant_id)
    
    # 모든 지표 합치기
    all_metrics = {
        **basic_metrics,
        **efficiency_metrics,
        **timeline_metrics
    }
    
    return all_metrics

