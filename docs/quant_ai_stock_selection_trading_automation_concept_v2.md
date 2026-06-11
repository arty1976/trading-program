# AI 기반 한국형 퀀트 자동매매 프로그램 개념 설계서 v2

> 목적: KRX Open API, 한국투자증권 API, 지수선물·개별주식선물 데이터, 팩터 투자 철학, Qwen 3.7 Max 기반 AI Decision Engine을 결합하여 **투자 종목을 선별하고, 매수·매도 타이밍을 판단하며, 실제 주문까지 안전하게 연결할 수 있는 자동화 매매 프로그램**의 전체 개념을 정의한다.

---

## 0. 핵심 철학

본 프로그램은 단순히 “AI가 좋다고 판단한 종목을 자동 매수”하는 구조가 아니다. 실전 매매 프로그램의 핵심은 **좋은 종목을 고르는 능력**과 동시에 **잘못된 주문을 막는 능력**이다.

```text
퀀트 팩터가 근거를 만들고,
포트폴리오 최적화가 비중을 제안하고,
백테스터가 편향과 비용을 검증하고,
Qwen 3.7 Max가 신호 충돌을 종합 해석하고,
Risk Guard가 최종적으로 계좌를 보호하고,
OMS가 실수 없이 주문을 실행한다.
```

최종 원칙은 다음과 같다.

```text
AI는 판단의 속도와 해석력을 높이고,
퀀트는 판단의 근거를 만들며,
Risk Guard는 계좌를 지키고,
OMS는 실수 없이 주문을 실행한다.
```

---

## 1. 프로그램의 목표

본 자동매매 프로그램의 목표는 다음 4가지다.

1. **투자 가능 종목 선별**  
   KOSPI/KOSDAQ 전체 종목 중 거래정지, 관리종목, 유동성 부족 종목, 과도한 변동성 종목을 제외하고 투자 가능한 유니버스를 구성한다.

2. **퀀트 팩터 기반 종목 점수화**  
   가치, 모멘텀, 퀄리티, 저변동성, 유동성, 선물 확인 신호를 종합하여 종목별 우선순위를 산출한다.

3. **AI 기반 매수·매도 타이밍 판단**  
   Qwen 3.7 Max가 각 종목의 현물 팩터, 개별주식선물, 지수선물, 시장 레짐, 포트폴리오 상태를 종합해 BUY / SELL / HOLD / REDUCE / EXIT 판단을 구조화된 JSON으로 생성한다.

4. **안전한 주문 실행**  
   AI 판단은 곧바로 주문으로 이어지지 않는다. Data Quality Guard, AI Decision Validator, Risk Guard, 모드별 Operator Approval Gate, Order State Machine, Execution Reconciler를 통과한 주문만 한국투자증권 API를 통해 실행된다.

---

## 2. 전체 시스템 아키텍처

```mermaid
graph TD
    A[KRX Open API] --> B[Data Collector]
    A2[DART / 공시 데이터] --> B
    A3[한국투자증권 실시간 시세 / WebSocket] --> C[Realtime Market Monitor]
    A4[지수선물 / 개별주식선물] --> C

    B --> D[Local DB / PostgreSQL]
    C --> D

    D --> E[Data Quality Guard]
    E --> F[Universe Builder]
    F --> G[Factor Engine]
    G --> H[Portfolio Optimizer]
    H --> I[Market Regime Engine]
    I --> J[Qwen 3.7 Max AI Decision Engine]

    J --> K[AI Decision Validator]
    K --> L[Risk Guard]
    L --> M[Operator Approval Gate]
    M --> N[OMS / Order Management System]
    N --> O[한국투자증권 REST API]
    O --> P[Execution Reconciler]
    P --> D

    D --> Q[Monitoring Dashboard]
    L --> Q
    N --> Q
    P --> Q
    Q --> R[Telegram / Discord Alert]
```

---

## 3. 데이터 소스별 역할

| 데이터 소스 | 역할 | 사용 위치 |
|---|---|---|
| KRX Open API | 일별 시세, 거래대금, 시가총액, 시장 통계 | 백테스트, 팩터 계산, 유니버스 구성 |
| 한국투자증권 REST API | 현재가, 계좌, 잔고, 주문, 체결 조회 | 실전 주문 실행, 잔고 동기화 |
| 한국투자증권 WebSocket | 실시간 체결가, 호가, 체결 이벤트 | 장중 모니터링, 급변 대응 |
| 지수선물 | KOSPI200/KOSDAQ150 시장 레짐 판단 | 전체 비중 조절, 신규 매수 허용 여부 |
| 개별주식선물 | 종목별 수급 확인 신호 | 매수·매도 타이밍 보조 필터 |
| DART 공시 | 유상증자, CB, 횡령/배임, 거래정지, 실적공시 | 이벤트 리스크 차단 |
| 내부 DB | 원천 데이터, 팩터, AI 판단, 주문, 체결, 로그 저장 | 전체 시스템 상태 관리 |

한국투자증권 REST·WebSocket 구현은 공식 [`koreainvestment/open-trading-api`](https://github.com/koreainvestment/open-trading-api)의 `examples_llm`, `examples_user`, `kis_auth.py`, `domestic_stock` 샘플을 참조한다. 구현별 참조 커밋과 경로를 기록하고 TR ID·요청·응답·호출 제한은 공식 API 포털에서 재검증한다. 자세한 적용 규칙은 `docs/kis_open_api_implementation_reference_v1.md`를 따른다.

---

## 4. 투자 종목 선별 절차

### 4.1 1차 유니버스 구성

```text
KOSPI + KOSDAQ 전체 종목
→ ETF / ETN / 스팩 / 우선주 제외
→ 거래정지 / 관리종목 제외
→ 상장폐지 예정 또는 투자주의 환기종목 제외
→ 최근 20일 평균 거래대금 기준 미달 종목 제외
→ 가격 이상치 또는 데이터 결측 종목 제외
```

### 4.2 생존편향 방지

실전 프로그램은 현재 상장 종목만 기준으로 판단하면 안 된다. 백테스트와 리서치 단계에서는 과거에 상장폐지되었거나 거래정지되었던 종목도 이력으로 관리해야 한다.

권장 테이블:

```sql
CREATE TABLE listed_stock_history (
    stock_code text NOT NULL,
    stock_name text NOT NULL,
    market text,
    listing_date date,
    delisting_date date,
    is_active boolean,
    suspension_start date,
    suspension_end date,
    management_issue_start date,
    management_issue_end date,
    corporate_action_history jsonb,
    created_at timestamptz DEFAULT now(),
    PRIMARY KEY (stock_code, listing_date)
);
```

---

## 5. 팩터 스코어링 체계

종목 선별의 핵심은 AI의 직감이 아니라 **수치화된 팩터 근거**다.

### 5.1 표준 팩터

| 팩터 | 주요 지표 | 해석 |
|---|---|---|
| 가치 Value | PER, PBR, EV/EBITDA, 배당수익률 | 저평가 여부 |
| 모멘텀 Momentum | 20일, 60일, 120일 수익률 | 추세 지속 여부 |
| 퀄리티 Quality | ROE, 영업이익률, 부채비율, F-Score | 기업 체력 |
| 저변동성 Low Volatility | 20일/60일/120일 변동성, 베타 | 방어력 |
| 유동성 Liquidity | 거래대금, 거래량 증가율, 호가 스프레드 | 체결 가능성 |
| 선물 확인 Futures Confirmation | 주식선물 수익률, 미결제약정, 선물-현물 괴리 | 파생 수급 확인 |
| 시장 레짐 Market Regime | KOSPI200 선물, KOSDAQ150 선물, 베이시스 | 전체 위험선호 |

### 5.2 종합 점수 예시

```text
stock_score =
  0.20 * value_score
+ 0.25 * momentum_score
+ 0.20 * quality_score
+ 0.10 * low_volatility_score
+ 0.10 * liquidity_score
+ 0.10 * stock_futures_score
+ 0.05 * event_risk_score
```

초기 버전에서는 과최적화를 피하기 위해 가중치를 단순하게 시작한다. 이후 백테스트와 실거래 성과 분석을 통해 가중치를 조정한다.

---

## 6. 개별주식선물과 지수선물 반영

### 6.1 지수선물의 역할

지수선물은 개별 종목을 고르는 도구가 아니라 **전체 시장 위험도 판단 도구**다.

```text
KOSPI200 선물 강세 + 베이시스 개선 + 미결제약정 증가
→ risk_on
→ 신규 매수 허용

KOSPI200 선물 급락 + 베이시스 악화 + 미결제약정 증가
→ risk_off
→ 신규 매수 중단 또는 비중 축소
```

### 6.2 개별주식선물의 역할

개별주식선물은 현물 종목의 매수 신호를 확인하거나 경고하는 보조 지표로 사용한다.

```text
현물 모멘텀 양호 + 주식선물 강세 + 미결제약정 증가
→ 매수 신뢰도 상승

현물 상승 + 주식선물 약세 + 미결제약정 증가
→ 현물 상승 신뢰도 하락
→ 신규 매수 보류 또는 비중 축소
```

선물 신호는 단독 매수 근거가 아니다.

```text
현물 팩터가 1차,
선물 신호는 확인 필터,
시장 레짐은 비중 조절 필터다.
```

---

## 7. Qwen 3.7 Max AI Decision Engine

### 7.1 AI의 역할

Qwen 3.7 Max는 주문 실행자가 아니다. AI는 여러 신호가 충돌할 때 이를 해석하여 **구조화된 판단 JSON**을 만든다.

AI가 해석하는 정보:

```text
- 종목별 팩터 점수
- 현물 가격과 거래대금 흐름
- 개별주식선물 신호
- 지수선물 시장 레짐
- DART 공시 이벤트
- 현재 포트폴리오 비중
- 현금 비중
- 미체결 주문 여부
- Risk Guard 한도
```

### 7.2 AI 출력 JSON 예시

```json
{
  "symbol": "005930",
  "name": "삼성전자",
  "decision": "BUY",
  "confidence": 0.78,
  "target_weight": 0.10,
  "max_order_value": 2000000,
  "valid_until": "2026-06-11T10:15:00+09:00",
  "reason_codes": [
    "POSITIVE_60D_MOMENTUM",
    "TRADING_VALUE_EXPANSION",
    "QUALITY_SCORE_TOP_QUINTILE",
    "FUTURES_CONFIRMATION",
    "MARKET_REGIME_RISK_ON"
  ],
  "risk_notes": [
    "POSITION_WEIGHT_BELOW_LIMIT",
    "CASH_RATIO_SUFFICIENT",
    "NO_NEGATIVE_DISCLOSURE_DETECTED"
  ],
  "invalidate_if": [
    "PRICE_CHANGE_BELOW_THRESHOLD",
    "KOSPI200_FUTURES_TURNS_RISK_OFF",
    "BID_ASK_SPREAD_EXCEEDS_LIMIT"
  ]
}
```

코드 값은 `docs/ai_decision_codes_v1.md` 레지스트리, 구조는 `docs/schemas/ai_decision.schema.json`을 정본으로 한다. 임계값 수치는 코드에 넣지 않고 설정 정책으로 관리한다.

### 7.3 AI Decision Validator

AI 판단은 반드시 검증기를 통과해야 한다.

```text
AI Decision Validator
- JSON Schema 검증
- 종목코드 존재 여부 확인
- decision 값 제한: BUY / SELL / HOLD / REDUCE / EXIT
- confidence 최소값 검사
- target_weight 한도 검사
- reason_codes, risk_notes, invalidate_if는 JSON Schema enum에 등록된 값만 허용
- valid_until은 `Asia/Seoul` 오프셋(`+09:00`)을 포함해야 하며 현재 시각보다 미래인지 검사
- 설명과 수치의 모순 검사
- 입력 데이터에 없는 내용을 근거로 삼으면 주문 금지
```

AI가 데이터에 없는 뉴스를 만들어내거나, 수치와 모순되는 판단을 내리면 해당 신호는 폐기한다.

---

## 8. 매수·매도 타이밍 판단

### 8.1 매수 판단 조건

매수는 다음 조건이 조합될 때만 허용한다.

```text
1. 유니버스 필터 통과
2. 데이터 품질 검사 통과
3. 종합 팩터 점수 상위권
4. 거래대금 충분
5. 변동성 과도하지 않음
6. 개별주식선물 신호가 중립 이상
7. 시장 레짐이 neutral 또는 risk_on
8. DART 부정 공시 없음
9. 포트폴리오 비중 한도 여유 있음
10. 현금 비중 충분
11. Qwen confidence 기준 충족
12. Risk Guard가 신규 매수를 허용
```

### 8.2 매도 판단 조건

매도는 다음 상황에서 발생한다.

```text
1. 손절선 도달
2. 목표수익 또는 리밸런싱 매도 조건 도달
3. 가격 모멘텀 훼손
4. 거래대금 동반 하락
5. 주식선물 약세 + 미결제약정 증가
6. 시장 레짐 risk_off 전환
7. 부정 공시 발생
8. 종목 비중 과다
9. 더 높은 점수의 종목으로 교체 필요
10. 전체 포트폴리오 MDD 제한 접근
11. 데이터 이상 또는 API 이상으로 방어적 축소 필요
```

### 8.3 신호 유효기간 TTL

AI가 오전에 낸 매수 신호가 오후에도 유효하다고 보면 안 된다.

```text
Signal TTL
- 장중 단기 신호: 3~10분
- 일반 매수 후보 신호: 당일 장중
- 리밸런싱 신호: 다음 리밸런싱 전까지
- 손절/리스크 신호: 즉시 실행 또는 취소 전까지
```

---

## 9. Data Quality Guard

데이터가 틀리면 모든 판단이 무효다. 따라서 AI와 팩터 계산 전에 데이터 품질을 검사한다.

```text
Data Quality Guard
- 시가/고가/저가/종가 이상치 검사
- 거래량 0 또는 비정상 급증 검사
- 액면분할, 무상증자, 유상증자, 배당락 보정
- 상장폐지, 거래정지, 관리종목 이력 반영
- KRX 데이터와 한국투자증권 현재가 불일치 검사
- 동일 종목코드 변경 이력 관리
- 결측 데이터 발생 시 live 주문 금지
```

권장 원칙:

```text
데이터 결측이 있으면 판단 보류,
가격 이상치가 있으면 주문 금지,
KRX와 KIS 데이터가 크게 불일치하면 신규 매수 금지.
```

---

## 10. 장 운영 시간별 상태 머신

한국 주식시장은 장전, 동시호가, 정규장, 장마감, 시간외에 따라 허용 행동이 다르다.

```text
PRE_MARKET       장전 데이터 준비
OPEN_AUCTION     시초가 동시호가
REGULAR_SESSION  정규장
CLOSE_AUCTION    종가 동시호가
AFTER_MARKET     시간외
CLOSED           장마감
HOLIDAY          휴장
```

상태별 행동:

| 상태 | 허용 작업 |
|---|---|
| PRE_MARKET | KRX 데이터 수집, 후보 종목 선정, 목표 비중 계산 |
| OPEN_AUCTION | 신규 주문 제한, 급격한 갭 확인 |
| REGULAR_SESSION | 실시간 시세 수신, 신호 판단, 주문 실행 |
| CLOSE_AUCTION | 종가 리밸런싱 제한 실행 |
| AFTER_MARKET | 체결 대조, 로그 정리 |
| CLOSED | 성과 리포트, 다음날 준비 |
| HOLIDAY | 주문 금지, 데이터 유지보수 |

---

## 11. OMS와 주문 상태 머신

OMS는 단순 주문 전송기가 아니라 주문의 생애주기를 관리하는 핵심 모듈이다.

```text
CREATED
VALIDATED
SUBMITTED
PARTIALLY_FILLED
FILLED
CANCEL_REQUESTED
CANCELLED
REJECTED
EXPIRED
ERROR
```

주문 의도마다 불변의 `order_intent_id`를 생성하고, 실제 주문 제출마다 고유한 `client_order_id`를 생성한다.

```text
order_intent_id = UUID 또는 ULID
client_order_id = 날짜 + 전략명 + 종목코드 + 주문방향 + 리밸런싱회차 + 주문의도축약값 + 수정버전 + 분할순번
```

동일 주문의 통신 재시도는 같은 `client_order_id`를 재사용한다. 정정 주문이나 분할 주문은 같은 `order_intent_id` 아래에서 수정버전 또는 분할순번을 증가시켜 새 `client_order_id`를 사용한다. 브로커 ID 길이 제한이 있으면 전체 내부 키를 DB에 보존하고 충돌 방지 축약값으로 매핑한다. 이 두 ID를 기준으로 중복 주문, 재시도, 정정·분할 주문과 체결 대조를 관리한다.

---

## 12. Execution Reconciler

WebSocket 체결 이벤트만 믿으면 안 된다. 반드시 REST API로 실제 계좌와 내부 DB를 대조해야 한다.

```text
Execution Reconciler
- 내부 주문 DB 조회
- 한국투자증권 체결 내역 조회
- 잔고 조회
- 미체결 주문 조회
- 내부 포트폴리오와 실제 계좌 비교
- 불일치 발생 시 신규 주문 중단
```

권장 주기:

```text
정규장 중: 1~5분 단위
오류 발생 후: 즉시 대조
장마감 후: 전체 대조
```

---

## 13. Risk Guard

Risk Guard는 AI보다 우선한다. AI가 매수 판단을 내도 Risk Guard가 거부하면 주문은 나가지 않는다.

### 13.1 필수 리스크 한도

```text
종목당 최대 비중: 10~15%
업종당 최대 비중: 30%
단일 테마 최대 비중: 35%
현금 최소 비중: 10%
일간 손실 -2% 도달: 신규 매수 중단
월간 손실 -6% 도달: 방어모드
MDD -10% 도달: 운용자 승인 전까지 live 중단
```

### 13.2 주문 전 체크

```text
- 오늘 이미 주문한 종목인지 확인
- 미체결 주문 존재 여부 확인
- 주문 수량이 0 이하인지 확인
- 주문금액이 종목당 한도 이내인지 확인
- 주문금액이 최근 20일 평균 거래대금의 0.5~1.0% 이하인지 확인
- 전체 현금 비중 확인
- 하루 최대 주문 횟수 확인
- 하루 최대 손실률 확인
- API 오류 반복 여부 확인
```

---

## 14. 비용·세금·슬리피지 현실화

백테스트와 실전 차이를 줄이기 위해 다음 비용을 반드시 반영한다.

```text
- 증권사 수수료
- 유관기관 수수료
- 매도 거래세
- 호가 스프레드
- 슬리피지
- 시장 충격 비용
- 부분 체결 비용
- 미체결 후 재주문 비용
```

유동성 제한:

```text
주문금액 <= 최근 20일 평균 거래대금의 0.5~1.0%
```

---

## 15. DART 공시·이벤트 필터

부정 공시는 AI 해석보다 규칙 기반 차단이 우선한다.

```text
감시 대상 공시
- 유상증자
- 전환사채 발행
- 최대주주 변경
- 횡령/배임
- 거래정지
- 실적 쇼크
- 주요 계약 해지
- 대규모 소송
```

처리 방식:

```text
부정 공시 발생:
- 신규 매수 금지
- 보유 종목이면 REDUCE 또는 EXIT 검토

긍정 공시 발생:
- 즉시 추격매수 금지
- 거래대금, 갭 상승, 변동성 조건 확인 후 판단
```

---

## 16. Fallback Rule Engine

OpenRouter 또는 Qwen 3.7 Max 장애 시 적극 매수는 중단한다.

```text
Qwen 호출 실패:
- 신규 매수 금지
- 기존 보유 종목은 규칙 기반 손절/익절만 허용
- 리밸런싱 보류
- 운용자 알림 전송

Qwen JSON 파싱 실패:
- 해당 판단 폐기
- 주문 금지
- 오류 로그 저장

Qwen confidence 낮음:
- HOLD 처리
```

---

## 17. 실전 모드 전환 게이트

### 17.1 실행 모드

```text
DRY_RUN         실제 주문 없이 주문 예정 내역만 생성
PAPER_TRADING   가상 잔고 기반 체결 시뮬레이션
KIS_VIRTUAL     한국투자증권 모의투자 환경
LIVE_APPROVAL   실계좌 + 수동 승인
LIVE_AUTO       실계좌 + 자동 주문
```

### 17.2 모드 전환 조건

```text
dry_run 통과 조건:
- 주문 후보 생성 정상
- 주문 JSON 검증 100%
- 중복 주문 0건

paper trading 통과 조건:
- 최소 20거래일 이상
- 체결 시뮬레이션 오류 0건
- Risk Guard 차단 로직 정상 작동

한국투자증권 모의투자 통과 조건:
- 최소 1~3개월
- 주문/정정/취소/체결 대조 오류 0건
- 실시간 WebSocket 재접속 정상
- 장마감 reconciliation 정상

소액 live 통과 조건:
- 1종목당 소액
- 하루 주문 횟수 제한
- 전체 투자금 제한
- 수동 승인 모드 우선

완전 live 전환 조건:
- 최소 3개월 이상 안정 운용
- 실거래 주문 오류 0건
- 월간 리스크 리포트 PASS
```

---

## 18. 운용자 승인 모드

초기 실전 운영은 완전 자동이 아니라 수동 승인 기반으로 시작한다.

```text
AI 판단 생성
→ Risk Guard 검증
→ 주문 예정 내역 생성
→ Telegram/대시보드 승인 요청
→ 운용자가 승인하면 주문 실행
```

단계적 자동화:

```text
1단계: 모든 주문 수동 승인
2단계: 매도는 자동, 매수는 승인
3단계: 소액 매수 자동
4단계: 전체 자동
```

---

## 19. 운용자 대시보드

교육 모듈은 포함하지 않는다. 대시보드는 실전 운용 통제판 역할만 한다.

필수 화면:

```text
- 오늘의 시장 레짐
- 오늘의 매수 후보
- 오늘의 매도 후보
- Qwen 판단 결과
- Risk Guard 차단 사유
- 주문 예정 목록
- 미체결 주문
- 실제 잔고
- 내부 포트폴리오와 실제 계좌 차이
- 일간 손익
- 누적 손익
- MDD
- 실행 모드 표시: dry_run / paper_trading / kis_virtual / live_approval / live_auto
- API 연결 상태
- OpenRouter 연결 상태
- 한국투자증권 연결 상태
```

필수 제어 버튼:

```text
- 전체 신규 매수 중단
- 전체 주문 중단
- 미체결 주문 전체 취소
- live 모드 즉시 중지
- 전략별 ON/OFF
- 종목별 블랙리스트 등록
- kill switch
```

---

## 20. Audit Log

실제 매매에서는 왜 샀고 왜 팔았는지 반드시 남아야 한다.

저장 항목:

```text
- AI 입력 데이터
- AI 출력 JSON
- 팩터 점수
- 시장 레짐
- Risk Guard 승인/거부 사유
- 주문 요청
- 한국투자증권 응답
- 체결 결과
- 수동 승인 여부
- 오류 로그
- 모드 변경 이력
- kill switch 작동 이력
```

---

## 21. 성과 Attribution

성과가 좋거나 나쁠 때 원인을 분석해야 전략이 개선된다.

```text
- 팩터별 성과 기여도
- 종목별 수익 기여도
- 업종별 수익 기여도
- 매수 신호별 승률
- 매도 신호별 효과
- Qwen 판단별 성과
- Risk Guard 차단이 실제 손실을 막았는지
- 선물 신호가 유효했는지
- 리밸런싱 주기별 성과
- 거래비용 차감 전후 성과
```

---

## 22. 보안과 키 관리

```text
- .env 파일 분리
- GitHub에 API 키 업로드 금지
- API 키 암호화 저장
- 실전 계좌와 모의 계좌 키 분리
- OpenRouter 키와 KIS 키 권한 분리
- 주문 가능 IP 제한 가능하면 적용
- 로그에 계좌번호/토큰 출력 금지
- 토큰 자동 갱신 실패 시 주문 중단
```

---

## 23. 권장 프로젝트 폴더 구조

```text
quant_investing/
├─ backend/
│  ├─ main.py
│  ├─ config.py
│  ├─ data/
│  │  ├─ krx_client.py
│  │  ├─ kis_market_client.py
│  │  ├─ dart_client.py
│  │  ├─ data_quality_guard.py
│  │  └─ corporate_actions.py
│  ├─ universe/
│  │  ├─ universe_builder.py
│  │  └─ listing_history.py
│  ├─ factors/
│  │  ├─ value.py
│  │  ├─ momentum.py
│  │  ├─ quality.py
│  │  ├─ low_volatility.py
│  │  ├─ liquidity.py
│  │  └─ futures_confirmation.py
│  ├─ portfolio/
│  │  ├─ optimizer.py
│  │  ├─ risk_parity.py
│  │  ├─ black_litterman.py
│  │  └─ kelly.py
│  ├─ ai/
│  │  ├─ qwen_decision_engine.py
│  │  ├─ decision_schema.py
│  │  ├─ decision_validator.py
│  │  └─ fallback_rule_engine.py
│  ├─ risk/
│  │  ├─ risk_guard.py
│  │  ├─ limits.py
│  │  └─ kill_switch.py
│  ├─ execution/
│  │  ├─ kis_order_client.py
│  │  ├─ oms.py
│  │  ├─ order_state_machine.py
│  │  └─ reconciler.py
│  ├─ market/
│  │  ├─ market_clock.py
│  │  ├─ regime_engine.py
│  │  ├─ index_futures.py
│  │  └─ stock_futures.py
│  ├─ monitoring/
│  │  ├─ audit_log.py
│  │  ├─ attribution.py
│  │  └─ alert.py
│  └─ tests/
│     ├─ test_data_quality.py
│     ├─ test_decision_validator.py
│     ├─ test_risk_guard.py
│     ├─ test_order_state_machine.py
│     └─ test_reconciler.py
├─ frontend/
│  ├─ index.html
│  ├─ app.js
│  └─ styles.css
├─ db/
│  ├─ schema.sql
│  └─ migrations/
├─ logs/
├─ reports/
├─ .env.example
└─ README.md
```

---

## 24. 구현 우선순위

| 우선순위 | 모듈 | 이유 |
|---|---|---|
| 1 | Data Quality Guard | 잘못된 데이터로 매매하는 것을 방지 |
| 2 | Order State Machine | 실제 주문 사고 방지 |
| 3 | Execution Reconciler | 내부 DB와 실제 계좌 불일치 방지 |
| 4 | AI Decision Validator | Qwen 판단 오류·환각 방지 |
| 5 | Risk Guard 수치화 | 계좌 손실 한도 명확화 |
| 6 | Live Gate | dry-run에서 live까지 안전하게 이동 |
| 7 | Operator Approval Mode | 초기 실거래 사고 방지 |
| 8 | Audit Log | 손실 원인 분석과 개선 |
| 9 | 비용·슬리피지 현실화 | 백테스트와 실전 괴리 축소 |
| 10 | DART 공시 필터 | 돌발 악재 회피 |
| 11 | Attribution | 전략 개선 루프 구축 |
| 12 | Dashboard Control Panel | 운용 통제와 수동 개입 |

---

## 25. 결론

이 프로그램은 단순한 퀀트 백테스터나 AI 추천기가 아니다. 목표는 **데이터 기반 종목 선별**, **AI 기반 신호 해석**, **리스크 기반 주문 통제**, **실전 체결 대조**, **성과 분석 루프**를 모두 갖춘 한국형 자동매매 시스템이다.

가장 중요한 원칙은 다음이다.

```text
좋은 종목을 고르는 능력보다,
잘못된 주문을 막는 능력이 먼저다.
```

따라서 다음 구현 단계는 수익률 개선보다 아래 5개 모듈을 먼저 완성하는 것이다.

```text
1. Data Quality Guard
2. AI Decision Validator
3. Order State Machine
4. Execution Reconciler
5. Live Gate
```

이 5개가 안정화되어야 Qwen 3.7 Max 기반 매수·매도 판단을 실제 계좌 주문으로 연결할 수 있다.
