# 챔피언 데이터베이스 구조

## 파일 형식
- **파일명**: `champions.json`
- **형식**: JSON

## 데이터 구조

```json
{
  "champions": {
    "챔피언영문이름": {
      "role": "역할",
      "isTank": true/false,
      "isSupport": true/false,
      "isCarry": true/false,
      "damageType": "AD/AP/Hybrid",
      "description": "챔피언 설명"
    }
  }
}
```

## 필드 설명

### 필수 필드
- **role**: 챔피언의 주 역할
  - 가능한 값: `Tank`, `Fighter`, `Mage`, `Assassin`, `Marksman`, `Support`
  
- **isTank**: 탱커 여부 (boolean)
  - `true`: 탱커형 챔피언 (받은 피해량이 중요)
  - `false`: 탱커가 아님
  
- **isSupport**: 서포터 여부 (boolean)
  - `true`: 서포터 챔피언 (딜량보다 시야/힐이 중요)
  - `false`: 서포터가 아님
  
- **isCarry**: 캐리형 여부 (boolean)
  - `true`: 캐리형 챔피언 (딜량이 핵심)
  - `false`: 캐리형이 아님
  
- **damageType**: 데미지 타입
  - 가능한 값: `AD`, `AP`, `Hybrid`
  
- **description**: 챔피언 설명 (선택사항)
  - 챔피언의 특성과 평가 기준을 간단히 설명

## 사용 예시

```json
{
  "champions": {
    "Aatrox": {
      "role": "Fighter",
      "isTank": false,
      "isSupport": false,
      "isCarry": true,
      "damageType": "AD",
      "description": "탑 라인 전사형 챔피언. 딜량과 받은 피해량 모두 중요."
    },
    "Soraka": {
      "role": "Support",
      "isTank": false,
      "isSupport": true,
      "isCarry": false,
      "damageType": "AP",
      "description": "힐러 서포터. 딜량보다 힐량과 시야 점수가 중요."
    },
    "Thresh": {
      "role": "Support",
      "isTank": true,
      "isSupport": true,
      "isCarry": false,
      "damageType": "Hybrid",
      "description": "탱커 서포터. 시야 점수와 어시스트가 핵심."
    }
  }
}
```

## 주의사항

1. **챔피언 이름은 Riot API에서 사용하는 영문 이름을 사용해야 합니다.**
   - 예: `Aatrox`, `Ahri`, `Soraka` (대소문자 구분)
   - Riot API의 `championName` 필드와 정확히 일치해야 합니다.

2. **하이브리드 챔피언 처리**
   - 예: `Thresh`는 `isTank: true`와 `isSupport: true` 둘 다 가능
   - 예: `Yasuo`는 `isCarry: true`와 `damageType: "Hybrid"` 가능

3. **데이터 누락 시**
   - 챔피언 정보가 없으면 기본값으로 처리됩니다.
   - `role: "Unknown"`, `isTank: false`, `isSupport: false`, `isCarry: false`

## 데이터 채우는 방법

제미나이 딥 리서치나 다른 AI 도구를 사용하여:
1. 모든 챔피언의 영문 이름 목록 수집
2. 각 챔피언의 역할, 특성 분석
3. JSON 형식으로 정리하여 `champions.json`에 추가

