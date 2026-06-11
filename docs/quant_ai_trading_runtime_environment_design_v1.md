# AI 기반 한국형 퀀트 자동매매 프로그램 작동 환경 설계서 v1

## 0. 문서 목적

본 문서는 KRX Open API, 한국투자증권 KIS API, OpenRouter 기반 Qwen 3.7 Max, PostgreSQL, FastAPI, 운용자 대시보드를 사용하는 **한국형 퀀트 자동매매 프로그램**의 실제 작동 환경을 정의한다.

이 프로그램은 단순 백테스트 도구가 아니라 다음 흐름으로 작동하는 실전 운용 시스템이다.

```text
데이터 수집
→ 데이터 품질 검증
→ 종목별 팩터 계산
→ 투자 후보 선정
→ Qwen 3.7 Max 종목별 판단
→ AI Decision Validator
→ Risk Guard
→ Operator Approval Gate
→ OMS 주문 상태 머신
→ 한국투자증권 API 주문 실행
→ 체결 대조
→ 감사 로그 저장
```

핵심 원칙은 다음과 같다.

```text
개발은 로컬에서,
검증은 dry-run과 모의투자에서,
실전은 안정적인 서버에서,
주문은 Risk Guard, 모드별 Operator Approval Gate, OMS를 통과한 것만 실행한다.
```

---

## 1. 전체 권장 환경 구조

자동매매 프로그램은 **개발/검증 환경**과 **실전 운용 환경**을 분리한다.

```text
[개발/검증 환경: Windows PC]
D:\quant_investing
- 코드 작성
- 백테스트
- dry-run
- paper trading
- 대시보드 확인
- Qwen-Harness 개발/검증

        ↓ 검증 완료 후 배포

[실전 운용 환경: 서버 또는 고정 실행 PC]
Ubuntu Server / Windows Server / GCP VM
- 장중 자동 실행
- KRX/KIS/OpenRouter API 연결
- PostgreSQL DB
- FastAPI 백엔드
- Scheduler
- Telegram 알림
- Risk Guard
- OMS
- 체결 대조
- Audit Log
```

`D:\quant_investing`는 개발 원본 폴더로 두고, 실전 운용은 별도 서버 또는 안정적인 고정 실행 PC에서 수행하는 구조가 안전하다.

---

## 2. 로컬 개발 환경

### 2.1 기본 작업 폴더

```powershell
D:\quant_investing
```

### 2.2 권장 사양

```text
OS: Windows 11
Python: 3.12.x
Backend: FastAPI
Frontend: HTML / JavaScript / CSS Dashboard
DB: PostgreSQL 권장, 초기 개발은 SQLite 가능
AI: OpenRouter API + Qwen 3.7 Max
Broker API: 한국투자증권 KIS Developers
Market Data: KRX Open API
공시 데이터: DART API, 2단계 권장
알림: Telegram Bot
```

### 2.3 로컬 환경의 역할

로컬 개발 환경에서는 다음을 수행한다.

```text
- 전략 아이디어 개발
- 팩터 계산 코드 작성
- 백테스트 실행
- Qwen-Harness 테스트
- AI 판단 JSON Schema 검증
- 대시보드 UI 확인
- dry-run 실행
- paper trading 검증
```

Windows 환경은 개발과 수동 검증에는 충분하지만, 장중 실전 자동매매를 안정적으로 운용하려면 서버형 환경을 권장한다.

---

## 3. 실전 운용 환경 권장안

### 3.1 1순위 권장 환경

```text
OS: Ubuntu Server 22.04 LTS 또는 24.04 LTS
Python: 3.12
DB: PostgreSQL
Process Manager: systemd 또는 supervisor
Reverse Proxy: Nginx 선택
Scheduler: APScheduler / cron
Log: journald + 파일 로그
Monitoring: Telegram 알림 + 대시보드
Timezone: Asia/Seoul
```

### 3.2 실전 서버에서 상시 실행해야 하는 구성요소

```text
FastAPI 서버
Qwen Decision Worker
KRX Data Collector
KIS WebSocket Listener
Order Manager
Execution Reconciler
Risk Guard
Scheduler
Telegram Alert Worker
```

### 3.3 서버 운용 원칙

```text
- 장중 자동매매 프로세스는 systemd 또는 supervisor로 관리한다.
- 장애 발생 시 자동 재시작되도록 설정한다.
- 단, 주문 관련 오류 발생 시에는 무조건 재주문하지 않고 Risk Guard 상태를 확인한다.
- 서버 시간대는 반드시 Asia/Seoul로 고정한다.
- live 모드에서는 난수 데이터, 샘플 데이터, 가짜 가격 데이터를 절대 사용하지 않는다.
```

---

## 4. 추천 프로젝트 폴더 구조

`D:\quant_investing` 기준 권장 폴더 구조는 다음과 같다.

```text
D:\quant_investing
│
├─ backend/
│  ├─ main.py
│  ├─ data_manager.py
│  ├─ factor_analyzer.py
│  ├─ portfolio_optimizer.py
│  ├─ backtester.py
│  │
│  ├─ collectors/
│  │  ├─ krx_collector.py
│  │  ├─ kis_market_collector.py
│  │  ├─ dart_collector.py
│  │  └─ futures_collector.py
│  │
│  ├─ ai/
│  │  ├─ qwen_decision_engine.py
│  │  ├─ decision_schema.py
│  │  ├─ decision_validator.py
│  │  └─ fallback_rule_engine.py
│  │
│  ├─ trading/
│  │  ├─ oms.py
│  │  ├─ order_state_machine.py
│  │  ├─ kis_order_client.py
│  │  ├─ execution_reconciler.py
│  │  └─ signal_ttl.py
│  │
│  ├─ risk/
│  │  ├─ risk_guard.py
│  │  ├─ portfolio_limits.py
│  │  ├─ data_quality_guard.py
│  │  └─ kill_switch.py
│  │
│  ├─ db/
│  │  ├─ models.py
│  │  ├─ schema.sql
│  │  └─ migrations/
│  │
│  └─ utils/
│     ├─ logger.py
│     ├─ config.py
│     └─ telegram_alert.py
│
├─ frontend/
│  ├─ index.html
│  ├─ styles.css
│  └─ app.js
│
├─ tests/
│  ├─ test_factor.py
│  ├─ test_risk_guard.py
│  ├─ test_decision_validator.py
│  ├─ test_oms.py
│  └─ test_reconciler.py
│
├─ logs/
├─ data/
├─ artifacts/
├─ .env
├─ .env.example
├─ requirements.txt
├─ run-harness.ps1
├─ run-server.ps1
└─ README.md
```

---

## 5. 환경변수 설정

실전 자동매매에서 API 키와 계좌정보는 절대 코드에 직접 입력하지 않는다. 반드시 `.env`로 분리한다.

### 5.1 `.env.example`

```env
# 실행 모드: dry_run / paper_trading / kis_virtual / live_approval / live_auto
APP_ENV=development
TRADING_MODE=dry_run
TIMEZONE=Asia/Seoul

# Database
DATABASE_URL=postgresql+psycopg://quant_user:password@localhost:5432/quant_trading

# KRX Open API
KRX_API_KEY=your_krx_api_key

# 한국투자증권 KIS API
KIS_APP_KEY=your_kis_app_key
KIS_APP_SECRET=your_kis_app_secret
KIS_ACCOUNT_NO=your_account_no
KIS_PRODUCT_CODE=01
KIS_ENV=virtual

# OpenRouter / Qwen
OPENROUTER_API_KEY=your_openrouter_key
OPENROUTER_MODEL=qwen/qwen3.7-max

# DART
DART_API_KEY=your_dart_api_key

# Telegram
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
TELEGRAM_CHAT_ID=your_chat_id

# Risk Limits
MAX_POSITION_WEIGHT=0.10
MAX_SECTOR_WEIGHT=0.30
MAX_THEME_WEIGHT=0.35
MIN_CASH_RATIO=0.10
DAILY_LOSS_LIMIT=-0.02
MONTHLY_LOSS_LIMIT=-0.06
MAX_DRAWDOWN_LIMIT=-0.10

# AI Decision
MIN_AI_CONFIDENCE=0.70
AI_TIMEOUT_SECONDS=20
AI_MAX_RETRY=2

# Order
MAX_DAILY_ORDER_COUNT=30
MAX_ORDER_VALUE_PER_STOCK=2000000
ORDER_LIQUIDITY_LIMIT_RATIO=0.005
ORDER_TTL_SECONDS=600

# Reconciliation
RECONCILE_INTERVAL_SECONDS=120
```

저장소 루트의 `.env.example`을 정본 템플릿으로 유지하며, 본 문서 예시와 키 목록을 동기화한다.

### 5.2 거래 모드 정의

실행 모드는 v2 설계서 §17.1과 동일한 5단계를 정본으로 사용하며, 설정값은 소문자 snake_case로 표기한다.

```text
dry_run        DRY_RUN        실제 주문 없음. 주문 예정 내역만 생성.
paper_trading  PAPER_TRADING  내부 가상 잔고 기반 체결 시뮬레이션.
kis_virtual    KIS_VIRTUAL    한국투자증권 모의투자 API 사용.
live_approval  LIVE_APPROVAL  실계좌 주문 + 운용자 수동 승인 필수.
live_auto      LIVE_AUTO      실계좌 자동 주문.
```

`live_approval`과 `live_auto`는 Live Gate를 통과하기 전에는 실행되지 않도록 코드 차원에서 차단해야 한다. 모드 승격은 `dry_run → paper_trading → kis_virtual → live_approval → live_auto` 순서로만 허용한다.

Operator Approval Gate는 모든 주문 경로에 존재한다. `live_approval`은 만료 시간이 있는 운용자 수동 승인을 반드시 요구하고, `live_auto`는 Live Gate로 승인된 자동화 정책 범위 안에서만 자동 통과한다. `dry_run`, `paper_trading`, `kis_virtual`에서는 승인 결과를 기록하되 실계좌 주문 권한을 부여하지 않는다.

### 5.3 모드–KIS환경–계좌–DB 일치 매트릭스

시작 시 아래 조합만 허용하고, 불일치하면 fail-closed로 프로세스를 시작하지 않는다.

| TRADING_MODE | KIS_ENV | 계좌/키 | DATABASE | 실주문 |
|---|---|---|---|---|
| dry_run | virtual 또는 미설정 | 모의 키 또는 미설정 | 개발/검증 DB | 없음 |
| paper_trading | virtual 또는 미설정 | 모의 키 또는 미설정 | 개발/검증 DB | 없음 |
| kis_virtual | virtual | 모의투자 키·계좌 | 검증 DB | 모의주문 |
| live_approval | real | 실전 키·계좌 | 실전 DB | 수동 승인 후 |
| live_auto | real | 실전 키·계좌 | 실전 DB | 자동 |

금지 조합 예시: `kis_virtual` + `KIS_ENV=real`, `live_*` + 모의투자 키, `live_*` + 개발 DB. 이 경우 즉시 종료하고 운용자에게 알린다.

### 5.4 KIS Open API 구현 참조 규칙

한국투자증권 연동은 공식 저장소 <https://github.com/koreainvestment/open-trading-api>와 공식 API 포털을 기준으로 구현한다. 세부 규칙은 `docs/kis_open_api_implementation_reference_v1.md`를 정본으로 사용한다.

```text
examples_llm    단일 API 기능과 chk_*.py 검증 흐름 참조
examples_user   국내주식 REST·WebSocket 통합 사용 예제 참조
kis_auth.py     토큰, 모의(vps)·실전(prod), 공통 호출, WebSocket 인증 구조 참조
domestic_stock  1차 제품인 국내 개별주식 현물 기능 참조
```

공식 샘플은 참고용이며 변경될 수 있으므로 구현 작업마다 참조 커밋과 파일 경로를 기록한다. 요청 규격, TR ID, 환경별 URL, 호출 제한은 공식 API 포털에서 재검증한다. 공식 샘플의 `kis_devlp.yaml` 비밀값은 복사하지 않고 이 프로젝트의 타입 검증된 `.env`와 secret 관리 정책을 유지한다.

KIS 호출 코드는 인증·시세·계좌·주문·WebSocket 어댑터로 분리한다. 주문 어댑터는 OMS만 호출할 수 있고 AI, 신호 엔진, 대시보드가 KIS 주문 함수를 직접 호출해서는 안 된다.

---

## 6. 필수 실행 프로세스

하나의 `main.py`에 모든 기능을 넣기보다 역할별 프로세스를 분리하는 것이 안전하다.

### 6.1 `api_server`

```text
- FastAPI 백엔드 실행
- 대시보드 API 제공
- 시스템 상태 조회
- 운용자 승인 요청 처리
```

### 6.2 `krx_batch_collector`

```text
- 매일 아침 KRX 데이터 수집
- 전일 종가, 거래대금, 시가총액, 종목 정보 업데이트
- 데이터 품질 검사 실행
```

### 6.3 `kis_realtime_listener`

```text
- 한국투자증권 WebSocket 연결
- 현재가, 호가, 체결 수신
- 지수선물, 개별주식선물 실시간 모니터링
```

### 6.4 `signal_engine`

```text
- 종목별 팩터 점수 계산
- 투자 후보 종목 생성
- 매수/매도 후보 산출
- Signal TTL 부여
```

### 6.5 `qwen_decision_worker`

```text
- OpenRouter를 통해 Qwen 3.7 Max 호출
- 종목별 BUY / SELL / HOLD / REDUCE / EXIT 판단 생성
- 구조화된 JSON Decision 생성
```

### 6.6 `risk_guard_worker`

```text
- AI Decision Validator 실행
- 종목 코드, confidence, target_weight, 등록 코드 enum, `valid_until`의 `+09:00` 오프셋과 만료 여부 검증
- 포트폴리오 리스크 한도 확인
- 주문 허용/차단 판단
```

### 6.7 `oms_worker`

```text
- 주문 생성
- 주문 상태 머신 관리
- 한국투자증권 API 주문 전송
- 정정/취소/미체결 관리
```

### 6.8 `reconciler_worker`

```text
- 실제 체결 내역 조회
- 실제 잔고 조회
- 내부 DB 포지션과 실제 계좌 비교
- 불일치 발생 시 신규 주문 중단
```

### 6.9 `alert_worker`

```text
- Telegram 알림
- 주문, 체결, 장애, 손익 보고
- kill switch 작동 알림
```

---

## 7. 하루 작동 흐름

## 7.1 장전: 07:30 ~ 08:30

```text
- KRX 일별 데이터 수집
- 전일 데이터 품질 검사
- 상장폐지/거래정지/관리종목 필터
- 팩터 점수 계산
- 오늘의 투자 후보 선정
- 목표 비중 계산
```

## 7.2 장 시작 전: 08:30 ~ 09:00

```text
- 한국투자증권 API 토큰 확인
- 계좌 잔고 확인
- 보유 종목 확인
- 미체결 주문 확인
- 시장 상태 확인
- 오늘의 주문 후보 생성
```

## 7.3 정규장: 09:00 ~ 15:20

```text
- 실시간 현재가/호가 수신
- 지수선물/개별주식선물 모니터링
- Qwen 종목별 판단
- AI Decision Validator 검증
- Risk Guard 검증
- 주문 TTL 확인
- 주문 실행 또는 대기
- 체결 대조
- 대시보드 업데이트
```

## 7.4 장마감: 15:30 이후

```text
- 전체 체결 대조
- 실제 잔고와 내부 DB 비교
- 일일 손익 계산
- 팩터별 성과 Attribution
- Audit Log 저장
- 다음날 후보 준비
```

---

## 8. 개별주식 매매 작동 환경

개별주식 현물 매매는 1단계 실행 대상이다.

```text
종목별 데이터 수집
→ 종목별 팩터 점수 계산
→ 개별주식선물 확인
→ 시장 레짐 확인
→ Qwen 판단 JSON 생성
→ AI Decision Validator
→ Risk Guard
→ Operator Approval Gate (`live_approval`은 수동 승인, `live_auto`는 승인된 정책만 자동 통과)
→ OMS 주문 생성
→ KIS API 주문 실행
→ 체결 대조
```

각 종목에 대해 다음 판단이 가능해야 한다.

```text
BUY      신규 매수 또는 추가 매수
SELL     일부 또는 전량 매도
HOLD     보유 유지
REDUCE   비중 축소
EXIT     전량 청산
```

주식선물은 초기에는 직접 매매 대상이 아니라 **확인 신호**로 사용한다. 주식선물 직접 매매는 증거금, 만기, 롤오버, 레버리지 관리가 필요하므로 2단계 확장으로 분리한다.

---

## 9. 데이터베이스 환경

실전은 SQLite보다 PostgreSQL을 권장한다.

필수 테이블은 다음과 같다.

```text
market_daily_prices
listed_stock_history
stock_factors
stock_futures_daily
index_futures_daily
market_regime
ai_decisions
orders
executions
positions
portfolio_snapshots
risk_events
audit_logs
system_health
```

특히 중요한 테이블은 다음이다.

```text
ai_decisions  - Qwen 판단과 근거 저장
orders        - 주문 요청과 주문 상태 저장
executions    - 실제 체결 내역 저장
positions     - 내부 포지션 저장
audit_logs    - 왜 사고팔았는지 기록
system_health - API, DB, WebSocket 상태 기록
```

---

## 10. 대시보드 환경

교육 모듈은 포함하지 않는다. 대시보드는 실전 운용 통제판 역할만 수행한다.

### 10.1 필수 화면

```text
현재 모드: dry_run / paper_trading / kis_virtual / live_approval / live_auto
오늘의 시장 레짐
오늘의 매수 후보
오늘의 매도 후보
개별 종목별 Qwen 판단
Risk Guard 차단 사유
주문 예정 목록
미체결 주문
실제 잔고
내부 DB와 계좌 차이
일간 손익
누적 손익
MDD
API 연결 상태
OpenRouter 연결 상태
한국투자증권 연결 상태
```

### 10.2 필수 제어 버튼

```text
전체 신규 매수 중단
전체 주문 중단
미체결 주문 전체 취소
live 모드 즉시 중지
종목별 블랙리스트 등록
전략별 ON/OFF
```

---

## 11. 최초 실행 순서: Windows 개발 환경

### 11.1 가상환경 생성

```powershell
cd D:\quant_investing

python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

### 11.2 환경변수 설정

```powershell
copy .env.example .env
notepad .env
```

`.env`에는 KRX, KIS, OpenRouter, DART, Telegram 키를 입력한다.

### 11.3 DB 초기화

```powershell
python backend\db\init_db.py
```

### 11.4 백테스트 실행

```powershell
python backend\backtester.py
```

### 11.5 FastAPI 서버 실행

```powershell
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

브라우저에서 다음 주소로 접속한다.

```text
http://127.0.0.1:8000
```

### 11.6 dry-run 실행

```powershell
python backend\run_trading_day.py --mode dry_run
```

### 11.7 한국투자증권 모의투자 실행

```powershell
python backend\run_trading_day.py --mode kis_virtual
```

### 11.8 실전 모드 차단

현재 Windows 개발 워크트리에서는 `live_approval`과 `live_auto`를 실행하지 않는다. 이 두 모드는 Live Gate를 통과하고 실전 계정·키·PostgreSQL·모니터링·백업·kill switch가 준비된 별도 고정 서버 또는 전용 실행 PC에서만 허용한다. 애플리케이션은 개발 워크트리나 `APP_ENV=development`에서 실전 모드가 요청되면 fail-closed로 종료해야 한다.

실전 호스트에서도 `live_auto`는 `live_approval` 안정 운용 이후에만 허용한다.

---

## 12. Live Gate 조건

실전 매매 전환은 다음 조건을 모두 통과해야 한다.

```text
1. dry_run 주문 후보 생성 정상
2. 주문 JSON Schema 검증 100%
3. 중복 주문 0건
4. paper_trading 최소 20거래일 이상
5. kis_virtual 모의투자 최소 1~3개월 이상
6. 주문/정정/취소/체결 대조 오류 0건
7. WebSocket 재접속 정상
8. 장마감 reconciliation 정상
9. Risk Guard 차단 로직 정상 작동
10. Audit Log 누락 0건
```

소액 live 전환 후에도 다음 제한을 둔다.

```text
- 1종목당 소액 주문
- 하루 주문 횟수 제한
- 전체 투자금 제한
- 수동 승인 모드 우선
- 일정 기간 주문 오류 0건 확인 후 자동화 범위 확대
```

---

## 13. 보안 및 키 관리

```text
- .env 파일은 GitHub에 업로드하지 않는다.
- .gitignore에 .env, logs, local DB, 토큰 캐시를 반드시 포함한다.
- 실전 계좌와 모의투자 계좌 키를 분리한다.
- OpenRouter 키와 KIS 키 권한을 분리한다.
- 로그에 계좌번호, 토큰, secret 값을 출력하지 않는다.
- 가능하면 주문 가능 IP를 제한한다.
- 토큰 자동 갱신 실패 시 신규 주문을 중단한다.
```

---

## 14. 운영 안정성 원칙

```text
- 좋은 종목을 고르는 능력보다 잘못된 주문을 막는 능력이 먼저다.
- AI 판단은 주문 지시가 아니라 검증 대상이다.
- Risk Guard를 통과하지 못한 주문은 절대 실행하지 않는다.
- WebSocket 체결 이벤트만 믿지 않고 REST API로 반드시 체결 대조한다.
- live 모드에서는 데이터 누락, AI 응답 오류, 계좌 불일치 발생 시 신규 매수를 중단한다.
- kill switch는 항상 즉시 작동 가능해야 한다.
```

---

## 15. 결론

이 자동매매 프로그램의 작동 환경은 단순한 Python 스크립트 실행 환경이 아니다.

다음 요소들이 동시에 돌아가는 **운용 시스템**으로 설정되어야 한다.

```text
- 데이터 수집
- 데이터 품질 검증
- 팩터 계산
- AI 판단
- AI 판단 검증
- 리스크 검증
- 주문 상태 관리
- 한국투자증권 주문 실행
- 체결 대조
- 감사 로그
- 운용자 통제 대시보드
- Telegram 알림
```

최종 권장 구조는 다음과 같다.

```text
개발/백테스트:
D:\quant_investing
Windows 11
Python 3.12
FastAPI
SQLite 또는 PostgreSQL

실전 운용:
Ubuntu Server 또는 고정 실행 PC
PostgreSQL
systemd/supervisor 또는 Windows Task Scheduler
Telegram 알림
OpenRouter Qwen 3.7 Max
KRX Open API
한국투자증권 KIS API
DART API
```

최종 원칙은 다음과 같다.

```text
개발은 로컬에서,
검증은 dry-run과 모의투자에서,
실전은 안정적인 서버에서,
주문은 Risk Guard, 모드별 Operator Approval Gate, OMS를 통과한 것만 실행한다.
```
