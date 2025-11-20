# 계산이 이루어지는 위치

## 📍 계산 위치

모든 지표 계산은 다음 두 파일에서 이루어집니다:

1. **`test_analysis.py`** (라인 222-256)
2. **`main.py`** (라인 226-260)

두 파일 모두 동일한 계산 로직을 사용합니다.

---

## 🔢 계산 코드 위치 상세

### 1. 효율성 지표 계산

**위치**: `test_analysis.py` 라인 228-236 / `main.py` 라인 232-240

```python
# 효율성 지표 계산
total_damage = participant['totalDamageDealtToChampions']
deaths = participant['deaths']
dpm = round(total_damage / game_duration, 1) if game_duration > 0 else 0  # 분당 딜량
damage_per_gold = round(total_damage / participant['goldEarned'], 2) if participant['goldEarned'] > 0 else 0  # 딜/골드 비율
damage_per_death = round(total_damage / max(deaths, 1), 0)  # 데스당 딜량
kda_ratio = round((kills + assists) / max(deaths, 1), 2)  # KDA 비율
damage_per_kill = round(total_damage / max(kills, 1), 0) if kills > 0 else 0  # 킬당 딜량
vision_per_min = round(participant['visionScore'] / game_duration, 1) if game_duration > 0 else 0  # 분당 시야 점수
```

### 2. 10분 시점 지표 계산

**위치**: `test_analysis.py` 라인 238-256 / `main.py` 라인 242-260

```python
# 타임라인 기반 지표 (10분 시점)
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
```

### 3. 기본 지표 계산

**위치**: `test_analysis.py` 라인 222-226 / `main.py` 라인 226-230

```python
# 추가 지표 계산
game_duration = match_detail['info']['gameDuration'] / 60  # 분 단위
cs_total = participant.get('totalMinionsKilled', 0) + participant.get('neutralMinionsKilled', 0)
cs_per_min = round(cs_total / game_duration, 1) if game_duration > 0 else 0
gold_per_min = round(participant['goldEarned'] / game_duration, 1) if game_duration > 0 else 0
```

---

## 📊 계산 흐름

```
1. 매치 상세 정보 수집 (match_detail)
   ↓
2. 각 참가자(participant) 데이터 루프
   ↓
3. 기본 지표 계산 (CS, 골드 등)
   ↓
4. 효율성 지표 계산 (DPM, KDA Ratio 등)
   ↓
5. 타임라인 데이터에서 10분 시점 지표 추출
   ↓
6. participant_data 딕셔너리에 모든 지표 저장
   ↓
7. OpenAI API로 분석 요청
```

---

## 💡 개선 제안

현재는 `test_analysis.py`와 `main.py`에 동일한 계산 로직이 중복되어 있습니다. 

**제안**: 계산 로직을 별도 모듈(`metrics_calculator.py`)로 분리하여 재사용성을 높일 수 있습니다.

```python
# metrics_calculator.py
def calculate_efficiency_metrics(participant, game_duration):
    """효율성 지표 계산"""
    # ... 계산 로직
    
def extract_timeline_metrics(timeline_data, participant_id):
    """타임라인 기반 지표 추출"""
    # ... 추출 로직
```

이렇게 하면:
- 코드 중복 제거
- 유지보수 용이
- 테스트 용이

