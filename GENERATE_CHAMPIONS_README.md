# 챔피언 데이터베이스 자동 생성 가이드

## 개요

`generate_champions.py` 스크립트는 Riot API와 OpenAI API를 사용하여 모든 챔피언의 데이터를 자동으로 생성합니다.

## 준비사항

1. **OpenAI API 키**가 `.env` 파일에 설정되어 있어야 합니다.
   ```env
   OPENAI_API_KEY=sk-...
   ```

2. **필요한 패키지 설치**
   ```bash
   pip install -r requirements.txt
   ```

## 사용 방법

```bash
python generate_champions.py
```

## 동작 과정

1. **Riot API 호출**: 최신 챔피언 목록과 기본 정보를 가져옵니다.
2. **데이터 분석**: 각 챔피언의 역할, 탱커 여부, 서포터 여부, 캐리 여부 등을 자동 판단합니다.
3. **AI 설명 생성**: OpenAI API를 사용하여 각 챔피언의 맞춤형 전략 설명을 생성합니다.
4. **파일 저장**: 기존 `champions.json` 파일을 백업하고, 새로운 데이터를 저장합니다.

## 예상 소요 시간

- 챔피언 수: 약 168명
- API 호출 딜레이: 0.1초/챔피언
- 예상 시간: 약 2-3분

## 생성되는 파일

- `champions.json`: 새로 생성된 챔피언 데이터베이스
- `champions_backup_YYYYMMDD_HHMMSS.json`: 기존 파일 백업 (있는 경우)

## 주의사항

1. **OpenAI API 비용**: 챔피언당 1회 API 호출이 발생하므로, 약간의 비용이 발생할 수 있습니다.
   - `gpt-4o-mini` 사용 시 매우 저렴합니다.
   
2. **API 제한**: OpenAI API의 Rate Limit에 걸리지 않도록 0.1초 딜레이를 두었습니다.
   - 만약 제한에 걸리면 스크립트를 다시 실행하면 됩니다.

3. **인터넷 연결**: Riot API와 OpenAI API 호출을 위해 안정적인 인터넷 연결이 필요합니다.

## 문제 해결

### OpenAI API 오류
- `.env` 파일에 `OPENAI_API_KEY`가 올바르게 설정되어 있는지 확인하세요.
- API 키에 충분한 크레딧이 있는지 확인하세요.

### Riot API 오류
- 인터넷 연결을 확인하세요.
- Riot API 서버가 정상 작동하는지 확인하세요.

### 중단된 경우
- 스크립트를 다시 실행하면 됩니다.
- 이미 생성된 데이터는 유지되며, 누락된 챔피언만 추가로 생성됩니다.

