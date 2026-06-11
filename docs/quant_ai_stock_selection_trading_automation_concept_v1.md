# AI 퀀트 투자종목 선별 및 매수·매도 타이밍 자동화 매매 프로그램 개념 설계서 v1

> 본 문서는 `D:\quant_investing` 프로젝트의 기존 철학을 기준으로, **투자종목 선별**, **매수·매도 타이밍 판단**, **Qwen 3.7 Max 기반 AI 의사결정**, **KRX Open API 데이터 수집**, **한국투자증권 API 주문 집행**을 하나의 자동화 매매 프로그램으로 통합하기 위한 개념 설계서다.  
> 목적은 “AI가 감으로 종목을 찍는 프로그램”이 아니라, **정량 팩터가 근거를 만들고, Qwen 3.7 Max가 신호 충돌을 해석하며, Risk Guard와 OMS가 최종 주문을 통제하는 실전형 자동매매 시스템**을 만드는 것이다.

---

## 0. 핵심 결론

이 프로그램의 핵심 구조는 다음 한 문장으로 요약된다.

```text
정량 데이터로 투자 후보를 선별하고,
선물·시장 레짐으로 매수 가능성을 확인하며,
Qwen 3.7 Max가 BUY / SELL / HOLD / REDUCE / EXIT 판단 JSON을 생성하고,
Risk Guard가 계좌 보호 규칙을 통과시킨 뒤,
OMS가 한국투자증권 API로 주문을 실행한다.
```

중요한 원칙은 다음과 같다.

```text
AI는 주문 버튼이 아니다.
AI는 판단 엔진이다.
실제 주문은 Risk Guard와 OMS를 통과한 경우에만 실행된다.
```

---

## 1. 시스템이 해결하려는 문제

기존 수동 매매는 다음 문제가 있다.

1. 많은 종목 중 투자 후보를 계속 선별하기 어렵다.
2. 매수 타이밍과 매도 타이밍이 감정에 흔들린다.
3. 시장 전체 위험이 커졌는데도 개별 종목만 보고 매수할 수 있다.
4. 손절, 비중 축소, 리밸런싱을 일관되게 실행하기 어렵다.
5. 실시간 선물, 현물, 계좌 상태, 리스크 제한을 동시에 보기 어렵다.

본 프로그램은 이를 다음 방식으로 해결한다.

| 문제 | 자동화 해결 방식 |
|---|---|
| 종목이 너무 많음 | KRX 데이터 기반 유니버스 필터링과 팩터 랭킹 |
| 매수·매도 기준이 불명확 | 사전 정의된 reason code와 점수 체계 |
| 시장 전체 위험 무시 | KOSPI200/KOSDAQ150 선물 기반 시장 레짐 필터 |
| 파생 수급 반영 부족 | 개별주식선물, 미결제약정, 베이시스 반영 |
| 감정 매매 | Qwen 판단 + Risk Guard + OMS 상태 머신 |
| 주문 사고 | 중복 주문 방지, kill switch, dry-run, paper, 모의투자 게이트 |

---

## 2. 전체 아키텍처

```mermaid
graph TD
    KRX[KRX Open API] -->|일별 주식·지수·파생상품 데이터| MDB[(Market Data DB)]
    KISREST[한국투자증권 REST API] <-->|잔고·예수금·주문·체결| OMS[OMS 주문관리]
    KISWS[한국투자증권 WebSocket] -->|실시간 현물·지수선물·주식선물 체결/호가| RT[Realtime Monitor]

    MDB --> U[Universe Builder]
    U --> FE[Factor Engine]
    RT --> FE
    FE --> SA[Signal Aggregator]
    PORT[(Portfolio / Account DB)] --> SA
    RCFG[Risk Config] --> SA

    SA --> CTX[AI Context Builder]
    CTX --> OR[OpenRouter Client]
    OR --> QWEN[Qwen 3.7 Max]
    QWEN --> OR
    OR --> VAL[Pydantic / JSON Validator]
    VAL --> DDB[(AI Decision DB)]
    VAL --> RG[Risk Guard]

    RG -->|승인| OMS
    RG -->|거부·축소·보류| ALERT[Telegram / Dashboard Alert]
    OMS --> KISREST
    OMS --> ODB[(Order / Execution DB)]

    API[FastAPI Backend] --> MDB
    API --> PORT
    API --> DDB
    API --> ODB
    DASH[운용자 대시보드] --> API
```

---

## 3. 주요 모듈 정의

### 3.1 KRX Data Collector

KRX Open API는 실시간 주문용이 아니라 **공식 일별 데이터 수집원**으로 사용한다.

수집 대상은 다음과 같다.

| 데이터 | 활용 목적 |
|---|---|
| 상장 종목 목록 | 투자 가능 universe 구성 |
| 일별 OHLCV | 수익률, 모멘텀, 변동성 계산 |
| 거래량·거래대금 | 유동성 필터 |
| 시가총액 | 소형주·대형주 분류, 과소 유동성 제거 |
| PER/PBR/배당수익률 | 가치 팩터 |
| 업종 정보 | 업종 분산, 업종 상대강도 |
| 지수 데이터 | 시장 레짐, 벤치마크 비교 |
| 지수선물 일별 데이터 | 시장 risk-on/risk-off 판단 |
| 주식선물 일별 데이터 | 종목별 파생 수급 확인 |

원칙:

```text
KRX 데이터는 매일 장 시작 전 또는 장 마감 후 배치로 수집한다.
live 매매 중에는 KRX를 반복 호출하지 않고 DB 캐시를 사용한다.
```

---

### 3.2 KIS Realtime & Execution Layer

한국투자증권 API는 두 가지 역할을 담당한다.

| API | 역할 |
|---|---|
| REST API | 계좌, 예수금, 잔고, 주문, 정정, 취소, 체결 조회 |
| WebSocket | 실시간 현물 체결, 호가, 지수선물, 주식선물 모니터링 |

실시간 감시 대상:

```text
보유 종목
오늘의 매수 후보 종목
KOSPI200 선물
KOSDAQ150 선물
개별주식선물 상장 대형주
시장 급락 감시용 지수/ETF
```

---

### 3.3 Universe Builder

투자 후보군을 먼저 줄인다. 이 단계는 AI가 아니라 규칙 기반으로 처리한다.

#### 기본 제외 조건

```text
거래정지 종목 제외
관리종목 제외
상장폐지 위험 종목 제외
ETF/ETN 제외
스팩 제외
우선주 제외
거래대금 부족 종목 제외
가격 왜곡이 심한 저가주 제외
데이터 결측 종목 제외
```

#### 기본 편입 조건 예시

```text
최근 20일 평균 거래대금 >= 20억 원
최근 60거래일 데이터 존재
거래정지/관리종목 아님
일평균 거래량이 최소 기준 이상
시가총액 하위 극단값 제외
```

---

## 4. 투자종목 선별 로직

투자 후보는 단일 조건으로 고르지 않고, 여러 팩터를 조합해 고른다.

```text
최종 종목 점수 =
  가치 팩터
+ 모멘텀 팩터
+ 퀄리티 팩터
+ 저변동성 팩터
+ 유동성 팩터
+ 개별주식선물 확인 신호
+ 시장 레짐 조정값
```

---

### 4.1 가치 팩터 Value Factor

저평가된 종목을 찾는 팩터다.

사용 지표 예시:

| 지표 | 해석 |
|---|---|
| PER | 낮을수록 이익 대비 저평가 가능성 |
| PBR | 낮을수록 장부가 대비 저평가 가능성 |
| 배당수익률 | 높을수록 방어적 매력 |
| EV/EBITDA | 낮을수록 영업현금흐름 대비 저평가 가능성 |

점수화 예시:

```text
value_score = z(-PER) + z(-PBR) + z(dividend_yield)
```

주의:

```text
저PER, 저PBR만으로 매수하지 않는다.
가치 함정(value trap)을 피하기 위해 퀄리티와 모멘텀을 함께 본다.
```

---

### 4.2 모멘텀 팩터 Momentum Factor

가격 추세가 좋은 종목을 찾는 팩터다.

사용 지표 예시:

| 지표 | 해석 |
|---|---|
| 20일 수익률 | 단기 추세 |
| 60일 수익률 | 중기 추세 |
| 120일 수익률 | 장기 추세 |
| 52주 신고가 근접도 | 강한 주도주 여부 |
| 이동평균 배열 | 추세 정렬 여부 |

점수화 예시:

```text
momentum_score =
  0.30 * z(return_20d)
+ 0.40 * z(return_60d)
+ 0.30 * z(return_120d)
```

매수 후보 조건 예시:

```text
return_20d > 0
return_60d > 0
현재가 > 20일 이동평균
20일 이동평균 > 60일 이동평균
거래대금 증가 동반
```

---

### 4.3 퀄리티 팩터 Quality Factor

재무 체력이 좋은 기업을 찾는 팩터다.

사용 지표 예시:

| 지표 | 해석 |
|---|---|
| ROE | 자기자본 대비 수익성 |
| GP/A | 총자산 대비 매출총이익 |
| 영업이익률 | 본업 수익성 |
| F-Score | 재무 건전성 종합 점수 |
| 부채비율 | 낮을수록 안정성 높음 |
| 영업현금흐름 | 이익의 질 확인 |

점수화 예시:

```text
quality_score =
  z(ROE)
+ z(GP_A)
+ z(operating_margin)
+ z(F_score)
- z(debt_ratio)
```

---

### 4.4 저변동성 팩터 Low Volatility Factor

위험 대비 수익률이 좋은 종목을 찾기 위한 팩터다.

사용 지표 예시:

| 지표 | 해석 |
|---|---|
| 20일 변동성 | 단기 위험 |
| 60일 변동성 | 중기 위험 |
| 베타 | 시장 민감도 |
| ATR | 평균 진폭 |
| 최근 MDD | 고점 대비 낙폭 |

점수화 예시:

```text
low_vol_score =
  z(-volatility_60d)
+ z(-beta)
+ z(-atr_ratio)
+ z(-recent_mdd)
```

활용 원칙:

```text
시장 위험이 커질수록 저변동성·고퀄리티 종목 비중을 높인다.
시장 위험이 낮고 모멘텀이 강하면 모멘텀 가중치를 높인다.
```

---

### 4.5 유동성 팩터 Liquidity Factor

실제 주문이 가능한 종목인지 판단한다.

사용 지표 예시:

| 지표 | 해석 |
|---|---|
| 20일 평균 거래대금 | 주문 가능 규모 |
| 당일 거래대금 증가율 | 수급 유입 여부 |
| 호가 스프레드 | 체결 비용 |
| 거래량 급증 | 이벤트성 관심 |

점수화 예시:

```text
liquidity_score =
  z(avg_trading_value_20d)
+ z(trading_value_ratio_20d)
- z(bid_ask_spread)
```

---

### 4.6 개별주식선물 확인 신호 Stock Futures Confirmation

개별주식선물이 있는 종목은 현물 신호를 선물 신호로 확인한다.

사용 지표:

| 지표 | 해석 |
|---|---|
| 주식선물 수익률 | 선물시장의 방향성 |
| 선물-현물 괴리율 | 현물 대비 선물 강도 |
| 미결제약정 변화율 | 신규 포지션 유입 여부 |
| 주식선물 거래량 증가율 | 파생 수급 집중 여부 |

긍정 신호:

```text
현물 상승 + 주식선물 상승
주식선물 수익률 > 현물 수익률
주식선물 상승 + 미결제약정 증가
선물 거래량 증가
```

부정 신호:

```text
현물 상승 + 주식선물 약세
주식선물 하락 + 미결제약정 증가
선물-현물 괴리율 음의 방향 확대
선물 거래량 급증하며 하락
```

---

### 4.7 지수선물 기반 시장 레짐 Market Regime

한 종목이 좋아도 시장 전체가 위험하면 신규 매수를 제한한다.

사용 지표:

```text
KOSPI200 선물 수익률
KOSDAQ150 선물 수익률
선물-현물 베이시스
미결제약정 변화
환율
미국 지수선물
시장 변동성
```

레짐 예시:

| 레짐 | 조건 예시 | 매매 정책 |
|---|---|---|
| risk_on | 지수선물 강세, 베이시스 양호, 거래대금 증가 | 신규 매수 허용 |
| neutral | 혼조, 베이시스 보통 | 강한 종목만 제한 매수 |
| risk_off | 지수선물 급락, 베이시스 악화, 환율 급등 | 신규 매수 금지, 보유 축소 우선 |
| panic | 급락·서킷 위험·API 이상 | kill switch 또는 전체 주문 중단 |

---

## 5. 최종 종목 점수 산식 예시

초기 버전에서는 아래처럼 단순하고 설명 가능한 가중합을 사용한다.

```text
base_stock_score =
  0.20 * value_score
+ 0.25 * momentum_score
+ 0.20 * quality_score
+ 0.15 * low_vol_score
+ 0.10 * liquidity_score
+ 0.10 * stock_futures_score
```

시장 레짐을 반영한 최종 점수는 다음과 같이 계산한다.

```text
final_stock_score = base_stock_score * market_regime_multiplier
```

레짐별 multiplier 예시:

| 시장 레짐 | multiplier |
|---|---:|
| risk_on | 1.00 |
| neutral | 0.80 |
| risk_off | 0.30 |
| panic | 0.00 |

---

## 6. 투자 후보 선정 방식

### 6.1 장 시작 전 후보 선정

매일 장 시작 전에 다음 과정을 수행한다.

```text
1. KRX 데이터 업데이트
2. 전일 기준 가격/거래대금/재무/파생상품 데이터 정제
3. universe 필터 적용
4. 종목별 팩터 점수 계산
5. 업종별 편중 제한 적용
6. 상위 N개 후보 선정
7. Qwen 3.7 Max용 후보 컨텍스트 생성
8. 오늘의 관심종목 basket 확정
```

예시:

```text
전체 종목 2,500개
→ 거래정지/관리/ETF/스팩/우선주 제외
→ 유동성 필터 통과 700개
→ 팩터 점수 상위 100개
→ 업종 분산 후 최종 후보 30개
→ 장중 매수 감시 후보 10~20개
```

---

## 7. 매수 타이밍 판단

매수는 “좋은 종목”이라는 이유만으로 실행하지 않는다.  
좋은 종목이면서 **지금 매수해도 되는 상태**일 때만 실행한다.

### 7.1 매수 가능 조건

```text
universe 통과
final_stock_score 상위권
시장 레짐 neutral 이상
개별주식선물 신호가 중립 이상
거래대금 증가 또는 충분한 유동성
변동성 과열 아님
계좌 현금 충분
종목당 최대 비중 미만
당일 손실한도 미도달
AI confidence 기준 이상
Risk Guard 승인
```

### 7.2 매수 트리거 예시

| 트리거 | 설명 |
|---|---|
| Breakout Buy | 20일 또는 60일 고점 돌파 + 거래대금 증가 |
| Pullback Buy | 상승 추세 중 20일선 근처 조정 후 반등 |
| Momentum Continuation | 20/60/120일 모멘텀 동시 양호 |
| Futures Confirmed Buy | 현물 신호 + 주식선물 강세 + 미결제약정 증가 |
| Regime Recovery Buy | 시장 레짐이 risk_off에서 neutral로 회복 |

### 7.3 매수 금지 조건

```text
시장 레짐 risk_off 또는 panic
지수선물 급락
개별주식선물 하락 + 미결제약정 증가
당일 거래대금 없는 급등
종목이 이미 최대 비중 초과
AI 판단 confidence 부족
주문 중복 가능성 존재
미체결 주문 존재
데이터 결측 또는 이상치
```

---

## 8. 매도 타이밍 판단

매도는 네 가지로 나눈다.

```text
SELL: 일반 매도
REDUCE: 일부 비중 축소
EXIT: 전량 청산
HOLD: 유지
```

### 8.1 매도 트리거

| 트리거 | 설명 |
|---|---|
| Stop Loss | 손절선 도달 |
| Trailing Stop | 고점 대비 일정 비율 하락 |
| Factor Decay | 종목 점수가 하위권으로 하락 |
| Momentum Breakdown | 20일선/60일선 이탈, 모멘텀 훼손 |
| Futures Negative Divergence | 현물은 버티지만 주식선물 약세 + 미결제약정 증가 |
| Regime Risk Off | 지수선물 급락, 베이시스 악화, 시장 레짐 risk_off |
| Rebalance Sell | 목표 비중 초과 또는 더 좋은 후보로 교체 |
| Risk Limit Sell | 포트폴리오 MDD 또는 일손실 제한 접근 |

### 8.2 손절·비중축소 예시

```text
개별 종목 손실률 <= -7% → REDUCE 또는 EXIT 후보
고점 대비 하락률 <= -10% → Trailing Stop 검토
시장 레짐 risk_off + 종목 선물 약세 → REDUCE 우선
시장 panic + 포트폴리오 손실한도 근접 → 신규 매수 중단 + 방어적 청산
```

### 8.3 이익 실현 원칙

```text
단순히 수익이 났다고 전량 매도하지 않는다.
팩터 점수와 추세가 유지되면 보유한다.
목표 비중을 초과하면 일부 REDUCE 한다.
모멘텀 훼손 또는 선물 부정 신호가 나오면 이익 보호를 우선한다.
```

---

## 9. Qwen 3.7 Max AI Decision Engine

Qwen 3.7 Max는 OpenRouter를 통해 호출한다.  
역할은 **신호 충돌을 종합 해석하고 구조화된 판단 JSON을 생성하는 것**이다.

### 9.1 Qwen에게 전달되는 입력

```json
{
  "symbol": "005930",
  "name": "삼성전자",
  "timestamp": "2026-06-11T10:15:00+09:00",
  "mode": "paper_trading",
  "spot_data": {
    "current_price": 85000,
    "return_20d": 0.081,
    "return_60d": 0.145,
    "volatility_20d": 0.021,
    "trading_value_ratio_20d": 1.8
  },
  "factor_scores": {
    "value_score": 0.42,
    "momentum_score": 1.31,
    "quality_score": 0.85,
    "low_vol_score": 0.34,
    "liquidity_score": 1.22,
    "stock_futures_score": 0.75,
    "final_stock_score": 1.04
  },
  "stock_futures_data": {
    "futures_return_1d": 0.018,
    "spot_return_1d": 0.012,
    "basis_pct": 0.22,
    "open_interest_change": 0.11,
    "volume_ratio_20d": 2.4
  },
  "market_regime": {
    "regime": "risk_on",
    "kospi200_futures_return": 0.006,
    "kosdaq150_futures_return": -0.004,
    "basis_zscore": 1.1
  },
  "portfolio_state": {
    "is_holding": true,
    "position_weight": 0.08,
    "unrealized_return": 0.052,
    "cash_ratio": 0.24
  },
  "risk_limits": {
    "max_position_weight": 0.15,
    "daily_loss_limit_triggered": false,
    "new_buy_allowed": true
  }
}
```

---

### 9.2 Qwen 출력 JSON Schema

Qwen은 자유문장으로 주문을 지시하면 안 된다.  
반드시 아래와 같은 구조화된 JSON만 출력해야 한다.

```json
{
  "symbol": "005930",
  "decision": "BUY",
  "confidence": 0.78,
  "target_weight": 0.10,
  "max_order_value": 2000000,
  "time_horizon": "swing",
  "reason_codes": [
    "POSITIVE_MOMENTUM_60D",
    "TRADING_VALUE_EXPANSION",
    "FUTURES_CONFIRMATION",
    "MARKET_REGIME_RISK_ON"
  ],
  "risk_notes": [
    "position weight below max limit",
    "cash ratio sufficient"
  ],
  "invalid_if": [
    "market_regime turns risk_off",
    "stock futures OI rises while futures price falls",
    "daily loss limit triggered"
  ]
}
```

허용 decision:

```text
BUY
SELL
HOLD
REDUCE
EXIT
NO_TRADE
```

---

### 9.3 AI 판단 제한 규칙

```text
AI는 직접 주문 API를 호출하지 않는다.
AI는 허용 universe 밖 종목을 추천할 수 없다.
AI는 target_weight 한도를 초과할 수 없다.
AI confidence가 기준 미만이면 주문하지 않는다.
AI 응답이 JSON Schema를 통과하지 못하면 NO_TRADE 처리한다.
AI가 출력한 reason_codes가 사전 등록 목록에 없으면 주문하지 않는다.
```

---

## 10. Risk Guard

Risk Guard는 AI보다 우선한다.  
아무리 AI가 매수라고 판단해도 Risk Guard가 거부하면 주문은 나가지 않는다.

### 10.1 필수 리스크 규칙

```text
종목당 최대 비중 제한
업종당 최대 비중 제한
전체 주식 비중 제한
일일 최대 손실률 제한
포트폴리오 MDD 제한
당일 최대 주문 횟수 제한
동일 종목 중복 주문 금지
미체결 주문 존재 시 신규 주문 금지
API 오류 반복 시 주문 중단
데이터 결측 시 주문 중단
AI 응답 실패 시 주문 중단
live 모드에서 난수 데이터 사용 금지
```

### 10.2 Kill Switch 조건

```text
한국투자증권 API 오류 반복
OpenRouter 응답 실패 반복
계좌 잔고와 내부 DB 불일치
실시간 체결 수신 장애
시장 급락 또는 서킷브레이커 위험
일일 손실 한도 초과
수동 kill switch 버튼 작동
```

Kill Switch가 작동하면:

```text
신규 매수 즉시 중단
미체결 주문 취소 검토
보유 종목은 설정에 따라 유지/축소/청산
운용자에게 Telegram/대시보드 알림
```

---

## 11. OMS 주문 관리 시스템

OMS는 주문 실행의 마지막 관문이다.

### 11.1 OrderIntent

전략과 AI는 직접 주문하지 않고 `OrderIntent`를 만든다.

```json
{
  "symbol": "005930",
  "side": "BUY",
  "order_type": "LIMIT",
  "quantity": 10,
  "limit_price": 85000,
  "reason_codes": ["FUTURES_CONFIRMATION", "MARKET_REGIME_RISK_ON"],
  "source_decision_id": "AI_DECISION_20260611_001"
}
```

### 11.2 주문 상태 머신

```text
CREATED
→ RISK_APPROVED
→ SENT
→ ACKNOWLEDGED
→ PARTIALLY_FILLED
→ FILLED
→ CANCEL_REQUESTED
→ CANCELLED
→ REJECTED
→ ERROR
```

주문 사고 방지를 위해 모든 주문은 상태 전이를 기록해야 한다.

---

## 12. 자동화 운용 스케줄

### 12.1 장 시작 전

```text
08:00 KRX 데이터 수집
08:10 데이터 정합성 검사
08:20 universe 생성
08:30 팩터 점수 계산
08:40 포트폴리오 목표비중 계산
08:50 오늘의 후보 종목 확정
08:55 Risk Guard 설정 확인
```

### 12.2 장중

```text
09:00~09:05 장 초반 급변 구간 관찰, 기본 신규 매수 제한
09:05~14:50 실시간 후보 종목·보유 종목 모니터링
정해진 주기마다 Qwen 판단 요청
Risk Guard 통과 시 주문 실행
선물 급변, 시장 레짐 악화 시 신규 매수 중단
```

### 12.3 장 마감 전

```text
14:50~15:10 신규 매수 제한 또는 축소
15:10~15:20 미체결 주문 정리
15:20~15:30 종가 기준 리밸런싱 주문 여부 판단
```

### 12.4 장 마감 후

```text
체결 내역 대조
계좌 잔고와 내부 DB reconciliation
일일 손익 계산
AI 판단 로그와 주문 결과 저장
다음 거래일 후보 준비
```

---

## 13. 데이터베이스 핵심 테이블

```sql
CREATE TABLE stock_universe_daily (
    trade_date date NOT NULL,
    symbol text NOT NULL,
    name text,
    market text,
    is_tradable boolean,
    avg_trading_value_20d numeric,
    market_cap numeric,
    exclusion_reason text,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE factor_scores_daily (
    trade_date date NOT NULL,
    symbol text NOT NULL,
    value_score numeric,
    momentum_score numeric,
    quality_score numeric,
    low_vol_score numeric,
    liquidity_score numeric,
    stock_futures_score numeric,
    final_stock_score numeric,
    rank_total integer,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE market_regime_snapshot (
    ts timestamptz NOT NULL,
    regime text NOT NULL,
    kospi200_futures_return numeric,
    kosdaq150_futures_return numeric,
    basis_zscore numeric,
    risk_score numeric,
    PRIMARY KEY (ts)
);

CREATE TABLE ai_trade_decisions (
    decision_id text PRIMARY KEY,
    ts timestamptz NOT NULL,
    symbol text NOT NULL,
    decision text NOT NULL,
    confidence numeric NOT NULL,
    target_weight numeric,
    max_order_value numeric,
    reason_codes jsonb,
    risk_notes jsonb,
    raw_input jsonb,
    raw_output jsonb,
    validation_status text
);

CREATE TABLE order_intents (
    order_intent_id text PRIMARY KEY,
    decision_id text,
    ts timestamptz NOT NULL,
    symbol text NOT NULL,
    side text NOT NULL,
    order_type text NOT NULL,
    quantity integer,
    limit_price numeric,
    status text NOT NULL,
    reject_reason text
);
```

---

## 14. 프로젝트 폴더 구조 예시

```text
D:\quant_investing\
├─ backend\
│  ├─ main.py
│  ├─ data_manager.py
│  ├─ factor_analyzer.py
│  ├─ portfolio_optimizer.py
│  ├─ backtester.py
│  ├─ krx_client.py
│  ├─ kis_client.py
│  ├─ openrouter_qwen_client.py
│  ├─ risk_guard.py
│  ├─ oms.py
│  └─ scheduler.py
│
├─ backend\strategy\
│  ├─ universe_builder.py
│  ├─ factor_engine.py
│  ├─ signal_aggregator.py
│  ├─ market_regime.py
│  ├─ stock_futures_signal.py
│  └─ timing_engine.py
│
├─ backend\schemas\
│  ├─ ai_decision_schema.py
│  ├─ order_intent_schema.py
│  ├─ risk_schema.py
│  └─ market_context_schema.py
│
├─ backend\execution\
│  ├─ broker_base.py
│  ├─ paper_broker.py
│  ├─ kis_virtual_broker.py
│  └─ kis_live_broker.py
│
├─ frontend\
│  ├─ index.html
│  ├─ app.js
│  └─ styles.css
│
├─ .qwen\
│  ├─ agents\
│  │  ├─ architect.md
│  │  ├─ coder.md
│  │  └─ validator.md
│  └─ skills\quant\SKILL.md
│
├─ tests\
│  ├─ test_factors.py
│  ├─ test_ai_decision_schema.py
│  ├─ test_risk_guard.py
│  ├─ test_oms_state_machine.py
│  └─ test_backtest_no_lookahead.py
│
└─ QWEN.md
```

---

## 15. 운용자 대시보드의 역할

교육 모듈은 실전 매매 프로그램에 포함하지 않는다.  
대시보드는 학습용이 아니라 **운용 통제판**이다.

표시 항목:

```text
오늘의 후보 종목
각 종목의 팩터 점수
AI 판단 결과
reason_codes
Risk Guard 승인/거부 사유
시장 레짐
지수선물/주식선물 상태
보유 종목 손익
미체결 주문
kill switch 상태
paper/live 모드 상태
```

대시보드에서 가능해야 할 조작:

```text
자동매매 시작/중지
신규 매수 차단
전략 모드 변경
종목별 주문 금지
kill switch 실행
paper/live 전환 상태 확인
로그 다운로드
```

---

## 16. 백테스트와 실전 전환 게이트

자동매매는 다음 단계를 모두 통과해야 live로 전환한다.

```text
1. 단위 테스트 통과
2. 데이터 결측·이상치 검증 통과
3. 룩어헤드 편향 테스트 통과
4. 생존 편향 제거 확인
5. 거래비용·슬리피지 반영 백테스트 통과
6. paper trading 1개월 이상 검증
7. 한국투자증권 모의투자 검증
8. 소액 live 검증
9. 주문 사고 0건 확인
10. 운용자 명시 승인
```

live 금지 조건:

```text
난수 데이터 사용
AI JSON 검증 실패
Risk Guard 미구현
주문 상태 머신 미구현
계좌 reconciliation 미구현
kill switch 미구현
모의투자 검증 미완료
```

---

## 17. 개발 로드맵

### Phase 1. 데이터·팩터 기반 선별기

```text
KRX 데이터 수집
universe 필터
가치/모멘텀/퀄리티/저변동성/유동성 점수 계산
후보 종목 랭킹 생성
```

### Phase 2. 매수·매도 타이밍 엔진

```text
Breakout / Pullback / Momentum Continuation 트리거 구현
Stop Loss / Trailing Stop / Factor Decay 매도 규칙 구현
시장 레짐 반영
```

### Phase 3. 선물 확인 신호 통합

```text
KOSPI200/KOSDAQ150 선물 모니터링
개별주식선물 데이터 수집
베이시스·미결제약정·선물 거래량 신호 반영
```

### Phase 4. Qwen 3.7 Max Decision Engine

```text
AI Context Builder 구현
OpenRouter Qwen 호출
JSON Schema 검증
reason code 체계 구축
AI Decision DB 저장
```

### Phase 5. Risk Guard + OMS

```text
종목/업종/계좌 한도 구현
중복 주문 방지
주문 상태 머신
한국투자증권 모의투자 연동
체결 reconciliation
```

### Phase 6. Paper → KIS Virtual → 소액 Live

```text
paper trading
KIS 모의투자
소액 live
운용 로그 검증
전략 개선
```

---

## 18. 최종 철학

이 자동매매 프로그램의 최종 철학은 다음과 같다.

```text
퀀트 팩터가 근거를 만들고,
포트폴리오 최적화가 비중을 제안하고,
백테스터가 편향과 비용을 검증하고,
Qwen 3.7 Max가 신호 충돌을 종합 해석하고,
Risk Guard가 계좌를 보호하고,
OMS가 실수 없이 주문을 실행한다.
```

즉, 이 프로그램은 다음을 지향한다.

```text
감정 매매 제거
설명 가능한 종목 선별
시장 레짐을 반영한 매수·매도 타이밍
AI 판단의 구조화
리스크 우선의 자동매매
실전 주문 사고 방지
```

---

## 19. 주의 사항

본 문서는 자동매매 프로그램의 개념 설계서이며 특정 종목의 매수·매도 추천이 아니다.  
자동매매는 손실 가능성이 있으며, 실전 적용 전 반드시 충분한 백테스트, 모의투자, 소액 검증, 리스크 한도 설정이 필요하다.
