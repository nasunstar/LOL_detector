"""
게임 줄거리 생성 모듈

타임라인 데이터를 분석하여 게임의 주요 이벤트와 줄거리를 생성합니다.
RAG를 활용하여 토큰을 절약하고 더 풍부한 줄거리를 제공합니다.
"""

import json


def extract_game_summary(timeline_data, match_detail, participants_data, target_team_id):
    """
    타임라인 데이터에서 게임 주요 이벤트와 요약 정보를 추출합니다.
    
    Args:
        timeline_data: Riot API 타임라인 데이터
        match_detail: Riot API 매치 상세 데이터
        participants_data: 참가자 데이터 리스트 (participantId 포함)
        target_team_id: 분석 대상 팀 ID
    
    Returns:
        dict: 게임 요약 정보
    """
    if not timeline_data or 'info' not in timeline_data or 'frames' not in timeline_data['info']:
        return {
            'gameDuration': round(match_detail['info']['gameDuration'] / 60, 1),
            'result': '승리' if any(p['win'] for p in participants_data if p['teamId'] == target_team_id) else '패배',
            'majorEvents': [],
            'gamePhases': {},
            'teamStats': {}
        }
    
    frames = timeline_data['info']['frames']
    game_duration_minutes = match_detail['info']['gameDuration'] / 60
    
    # participantId -> 소환사명 매핑
    participant_id_map = {}
    for p in participants_data:
        pid = p.get('participantId')
        if pid:
            participant_id_map[pid] = p['summonerName']
    
    # participantId가 없는 경우 match_detail에서 직접 매핑
    if not participant_id_map:
        for participant in match_detail['info']['participants']:
            participant_id_map[participant['participantId']] = (
                participant.get('riotIdGameName') or 
                participant.get('summonerName', 'Unknown')
            )
    
    # 주요 이벤트 추출
    major_events = []
    
    # 게임 단계별 통계 (초반/중반/후반)
    early_game = {'kills': {'our_team': 0, 'enemy_team': 0}, 'objectives': {'our_team': [], 'enemy_team': []}}
    mid_game = {'kills': {'our_team': 0, 'enemy_team': 0}, 'objectives': {'our_team': [], 'enemy_team': []}}
    late_game = {'kills': {'our_team': 0, 'enemy_team': 0}, 'objectives': {'our_team': [], 'enemy_team': []}}
    
    # 팀별 골드 추이 (10분, 20분, 30분)
    gold_snapshots = {}
    
    # 타워-오브젝트 교환 추적
    tower_kills = []  # (timestamp, team_id, tower_type)
    objective_kills = []  # (timestamp, team_id, objective_type)
    tower_objective_trades = []  # 교환 이벤트
    
    # 초반 갱킹 추적 (10분 이전)
    early_ganks = []  # (timestamp, ganker_id, lane, result)
    
    for frame in frames:
        timestamp = frame.get('timestamp', 0) / 1000  # 초 단위
        minute = int(timestamp / 60)
        
        # 골드 스냅샷 (10분, 20분, 30분)
        if minute in [10, 20, 30] and minute not in gold_snapshots:
            our_team_gold = 0
            enemy_team_gold = 0
            if 'participantFrames' in frame:
                for pid, pframe in frame['participantFrames'].items():
                    pid_int = int(pid)
                    # participants_data에서 찾거나 match_detail에서 직접 찾기
                    p = next((p for p in participants_data if p.get('participantId') == pid_int), None)
                    if not p:
                        # match_detail에서 직접 찾기
                        for participant in match_detail['info']['participants']:
                            if participant['participantId'] == pid_int:
                                team_id = participant['teamId']
                                if team_id == target_team_id:
                                    our_team_gold += pframe.get('totalGold', 0)
                                else:
                                    enemy_team_gold += pframe.get('totalGold', 0)
                                break
                    else:
                        if p['teamId'] == target_team_id:
                            our_team_gold += pframe.get('totalGold', 0)
                        else:
                            enemy_team_gold += pframe.get('totalGold', 0)
            gold_snapshots[minute] = {
                'our_team': our_team_gold,
                'enemy_team': enemy_team_gold,
                'difference': our_team_gold - enemy_team_gold
            }
        
        # 게임 단계 분류
        phase = 'early' if minute <= 15 else ('mid' if minute <= 30 else 'late')
        phase_data = early_game if phase == 'early' else (mid_game if phase == 'mid' else late_game)
        
        if 'events' in frame:
            for event in frame['events']:
                event_type = event.get('type', '')
                
                # 킬 이벤트
                if event_type == 'CHAMPION_KILL':
                    killer_id = event.get('killerId', 0)
                    victim_id = event.get('victimId', 0)
                    # participants_data에서 찾거나 match_detail에서 직접 찾기
                    killer_team = next((p['teamId'] for p in participants_data if p.get('participantId') == killer_id), None)
                    victim_team = next((p['teamId'] for p in participants_data if p.get('participantId') == victim_id), None)
                    
                    if not killer_team or not victim_team:
                        # match_detail에서 직접 찾기
                        for participant in match_detail['info']['participants']:
                            if participant['participantId'] == killer_id:
                                killer_team = participant['teamId']
                            if participant['participantId'] == victim_id:
                                victim_team = participant['teamId']
                    
                    if killer_team == target_team_id:
                        phase_data['kills']['our_team'] += 1
                    elif victim_team == target_team_id:
                        phase_data['kills']['enemy_team'] += 1
                    
                    if killer_id > 0 and victim_id > 0:
                        killer_name = participant_id_map.get(killer_id, 'Unknown')
                        victim_name = participant_id_map.get(victim_id, 'Unknown')
                        
                        # 초반 갱킹 감지 (10분 이전, 정글러가 라인에서 킬)
                        if minute <= 10:
                            # killer가 정글러인지 확인
                            killer_position = None
                            for p in participants_data:
                                if p.get('participantId') == killer_id:
                                    killer_position = p.get('teamPosition', '')
                                    break
                            
                            if killer_position == 'JUNGLE':
                                # 어시스트한 사람들 확인 (갱킹)
                                assists = event.get('assistingParticipantIds', [])
                                if assists:
                                    assist_names = [participant_id_map.get(aid, 'Unknown') for aid in assists]
                                    early_ganks.append({
                                        'time': minute,
                                        'type': 'gank',
                                        'team': 'our' if killer_team == target_team_id else 'enemy',
                                        'description': f"{minute}분: {killer_name}(정글)이(가) {victim_name} 갱킹 성공 (어시: {', '.join(assist_names)})"
                                    })
                        
                        # 첫 킬
                        if event.get('firstBlood', False):
                            major_events.append({
                                'time': minute,
                                'type': 'first_blood',
                                'team': 'our' if killer_team == target_team_id else 'enemy',
                                'description': f"{minute}분: {killer_name}이(가) {victim_name}에게 첫 킬"
                            })
                        # 멀티킬 (트리플 이상만)
                        elif event.get('multiKillType') in ['TRIPLE_KILL', 'QUADRA_KILL', 'PENTA_KILL']:
                            major_events.append({
                                'time': minute,
                                'type': 'multikill',
                                'team': 'our' if killer_team == target_team_id else 'enemy',
                                'description': f"{minute}분: {killer_name} {event.get('multiKillType')}"
                            })
                
                # 오브젝트 이벤트
                elif event_type in ['DRAGON_KILL', 'BARON_KILL', 'HERALD_KILL']:
                    team_id_obj = event.get('teamId', 0)
                    is_our_team = team_id_obj == target_team_id
                    
                    objective_name = "용" if event_type == 'DRAGON_KILL' else ("바론" if event_type == 'BARON_KILL' else "전령")
                    phase_data['objectives']['our_team' if is_our_team else 'enemy_team'].append({
                        'time': minute,
                        'type': objective_name
                    })
                    
                    # 오브젝트 처치 기록
                    objective_kills.append({
                        'timestamp': timestamp,
                        'team_id': team_id_obj,
                        'type': objective_name,
                        'minute': minute
                    })
                    
                    # 타워-오브젝트 교환 확인 (30초 이내)
                    for tower_kill in tower_kills:
                        time_diff = abs(timestamp - tower_kill['timestamp'])
                        if time_diff <= 30 and tower_kill['team_id'] != team_id_obj:
                            # 교환 발생
                            tower_objective_trades.append({
                                'time': minute,
                                'type': 'trade',
                                'team': 'our' if is_our_team else 'enemy',
                                'description': f"{minute}분: {'우리 팀' if is_our_team else '적 팀'} {objective_name} 처치 ↔ {tower_kill['minute']}분 적 타워 파괴 (교환)"
                            })
                            break
                    
                    major_events.append({
                        'time': minute,
                        'type': 'objective',
                        'team': 'our' if is_our_team else 'enemy',
                        'description': f"{minute}분: {'우리 팀' if is_our_team else '적 팀'} {objective_name} 처치"
                    })
                
                # 타워/억제기 파괴
                elif event_type == 'BUILDING_KILL':
                    building_type = event.get('buildingType', '')
                    if building_type == 'TOWER_BUILDING':
                        team_id_obj = event.get('teamId', 0)
                        is_our_team = team_id_obj == target_team_id
                        tower_type = event.get('towerType', '')
                        
                        # 타워 파괴 기록
                        tower_kills.append({
                            'timestamp': timestamp,
                            'team_id': team_id_obj,
                            'tower_type': tower_type,
                            'minute': minute
                        })
                        
                        # 오브젝트-타워 교환 확인 (30초 이내)
                        for obj_kill in objective_kills:
                            time_diff = abs(timestamp - obj_kill['timestamp'])
                            if time_diff <= 30 and obj_kill['team_id'] != team_id_obj:
                                # 교환 발생
                                tower_objective_trades.append({
                                    'time': minute,
                                    'type': 'trade',
                                    'team': 'our' if is_our_team else 'enemy',
                                    'description': f"{minute}분: {'우리 팀' if is_our_team else '적 팀'} 타워 파괴 ↔ {obj_kill['minute']}분 적 {obj_kill['type']} 처치 (교환)"
                                })
                                break
                        
                        if tower_type in ['INNER_TURRET', 'INHIBITOR_BUILDING', 'NEXUS_TURRET']:
                            building_name = "억제기 타워" if tower_type == 'INHIBITOR_BUILDING' else ("넥서스 타워" if tower_type == 'NEXUS_TURRET' else "내부 타워")
                            major_events.append({
                                'time': minute,
                                'type': 'tower',
                                'team': 'our' if is_our_team else 'enemy',
                                'description': f"{minute}분: {'우리 팀' if is_our_team else '적 팀'} {building_name} 파괴"
                            })
    
    # 게임 단계별 요약 생성
    game_phases = {
        'early': {
            'kills': f"{early_game['kills']['our_team']}-{early_game['kills']['enemy_team']}",
            'objectives': {
                'our_team': len(early_game['objectives']['our_team']),
                'enemy_team': len(early_game['objectives']['enemy_team'])
            }
        },
        'mid': {
            'kills': f"{mid_game['kills']['our_team']}-{mid_game['kills']['enemy_team']}",
            'objectives': {
                'our_team': len(mid_game['objectives']['our_team']),
                'enemy_team': len(mid_game['objectives']['enemy_team'])
            }
        },
        'late': {
            'kills': f"{late_game['kills']['our_team']}-{late_game['kills']['enemy_team']}",
            'objectives': {
                'our_team': len(late_game['objectives']['our_team']),
                'enemy_team': len(late_game['objectives']['enemy_team'])
            }
        }
    }
    
    # 팀 통계 요약
    our_team_total_kills = sum(p['kills'] for p in participants_data if p['teamId'] == target_team_id)
    enemy_team_total_kills = sum(p['kills'] for p in participants_data if p['teamId'] != target_team_id)
    
    team_stats = {
        'totalKills': f"{our_team_total_kills}-{enemy_team_total_kills}",
        'goldSnapshots': gold_snapshots,
        'objectives': {
            'our_team': {
                'dragons': sum(1 for p in participants_data if p['teamId'] == target_team_id for _ in range(p.get('dragonKills', 0))),
                'barons': sum(1 for p in participants_data if p['teamId'] == target_team_id for _ in range(p.get('baronKills', 0))),
                'turrets': sum(p.get('turretKills', 0) for p in participants_data if p['teamId'] == target_team_id)
            },
            'enemy_team': {
                'dragons': sum(1 for p in participants_data if p['teamId'] != target_team_id for _ in range(p.get('dragonKills', 0))),
                'barons': sum(1 for p in participants_data if p['teamId'] != target_team_id for _ in range(p.get('baronKills', 0))),
                'turrets': sum(p.get('turretKills', 0) for p in participants_data if p['teamId'] != target_team_id)
            }
        }
    }
    
    # 타워-오브젝트 교환 이벤트를 주요 이벤트에 추가
    major_events.extend(tower_objective_trades)
    
    # 초반 갱킹을 주요 이벤트에 추가
    major_events.extend(early_ganks)
    
    # 시간순으로 정렬
    major_events.sort(key=lambda x: x['time'])
    
    return {
        'gameDuration': round(game_duration_minutes, 1),
        'result': '승리' if any(p['win'] for p in participants_data if p['teamId'] == target_team_id) else '패배',
        'majorEvents': major_events[:25],  # 최대 25개 이벤트 (교환, 갱킹 포함)
        'gamePhases': game_phases,
        'teamStats': team_stats,
        'towerObjectiveTrades': len(tower_objective_trades),
        'earlyGanks': len(early_ganks)
    }


def format_game_summary_for_ai(game_summary):
    """
    게임 요약을 AI 프롬프트에 최적화된 형식으로 변환합니다.
    토큰을 절약하면서도 핵심 정보를 전달합니다.
    """
    summary_text = f"""경기 요약:
- 경기 시간: {game_summary['gameDuration']}분
- 결과: {game_summary['result']}
- 총 킬: {game_summary['teamStats']['totalKills']} (우리팀-적팀)

게임 단계별 요약:
- 초반(0-15분): 킬 {game_summary['gamePhases']['early']['kills']}, 오브젝트 우리팀 {game_summary['gamePhases']['early']['objectives']['our_team']}개 / 적팀 {game_summary['gamePhases']['early']['objectives']['enemy_team']}개
- 중반(15-30분): 킬 {game_summary['gamePhases']['mid']['kills']}, 오브젝트 우리팀 {game_summary['gamePhases']['mid']['objectives']['our_team']}개 / 적팀 {game_summary['gamePhases']['mid']['objectives']['enemy_team']}개
- 후반(30분+): 킬 {game_summary['gamePhases']['late']['kills']}, 오브젝트 우리팀 {game_summary['gamePhases']['late']['objectives']['our_team']}개 / 적팀 {game_summary['gamePhases']['late']['objectives']['enemy_team']}개

골드 추이:
"""
    
    for minute, gold_data in sorted(game_summary['teamStats']['goldSnapshots'].items()):
        diff_text = f"+{gold_data['difference']:,}" if gold_data['difference'] >= 0 else f"{gold_data['difference']:,}"
        summary_text += f"- {minute}분: 우리팀 {gold_data['our_team']:,}골드 / 적팀 {gold_data['enemy_team']:,}골드 (차이: {diff_text})\n"
    
    summary_text += "\n주요 이벤트:\n"
    for event in game_summary['majorEvents'][:15]:  # 최대 15개 (교환, 갱킹 포함)
        summary_text += f"- {event['description']}\n"
    
    # 타워-오브젝트 교환 요약
    if game_summary.get('towerObjectiveTrades', 0) > 0:
        summary_text += f"\n타워-오브젝트 교환: 총 {game_summary['towerObjectiveTrades']}회 발생\n"
    
    # 초반 갱킹 요약
    if game_summary.get('earlyGanks', 0) > 0:
        summary_text += f"초반 갱킹(10분 이전): 총 {game_summary['earlyGanks']}회 발생\n"
    
    return summary_text

