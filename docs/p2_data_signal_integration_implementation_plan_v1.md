# P2 Data & Signal Integration Implementation Plan v1

## 0. 문서 상태

- 판정: 구현 착수 가능
- 대상 저장소: `D:\quant_investing-worktrees\trading-program`
- 선행 조건: P1 Safety Core와 `002_order_intent_idempotency` 적용 완료
- 기준 문서:
  - `docs/quant_ai_stock_selection_trading_automation_concept_v2.md`
  - `docs/individual_stock_trading_design_addendum_v1.md`
  - `docs/quant_ai_trading_runtime_environment_design_v1.md`
  - `docs/kis_open_api_implementation_reference_v1.md`

이 계획은 P2의 데이터 수집, point-in-time 유니버스, 팩터 점수, 시장 레짐, 장 운영
상태를 구현하고 P1 주문 안전 체인에 검증된 신호를 공급하는 것을 목표로 한다.

## 1. 목표와 비목표

### 1.1 목표

1. KRX, DART, KIS에서 재현 가능한 원천 데이터를 수집한다.
2. 수집 성공 여부와 데이터 신선도를 증명하지 못하면 `NO_TRADE`로 처리한다.
3. 생존편향과 미래정보 편향이 없는 `as_of` 유니버스를 만든다.
4. 전일 종가 데이터로 불변 팩터 스냅샷을 생성한다.
5. 지수선물 기반 시장 레짐으로 신규 `BUY` 노출만 축소한다.
6. 장중에는 팩터를 재계산하지 않고 시세, TTL, 스프레드, 가격 이탈만 재검증한다.
7. KIS 계좌 및 주문 상태를 읽어 P1 Reconciler가 실제 브로커 상태를 대조할 수 있게 한다.

### 1.2 비목표

- 개별주식선물 직접 주문
- `live_approval` 또는 `live_auto` 자동 활성화
- 데이터 수집 실패 시 임의 기본값으로 거래 지속
- Qwen이 KIS 주문 API를 직접 호출하는 구조
- 검증되지 않은 운영 DB에 자동으로 Alembic revision을 stamp하는 동작

P2 코드가 주문 제출 어댑터를 포함하더라도 기본값은 비활성이다. 실행 모드 승격과 실제
주문 제출은 별도 승인 및 KIS 가상계좌 acceptance gate를 통과해야 한다.

## 2. 절대 불변식

1. 운영 DB 스키마는 Alembic만 변경한다. `create_all()`은 격리된 테스트 DB에서만 쓴다.
2. 설정 객체는 전역으로 교체하지 않는다. `get_settings_for_mode()`로 생성한 인스턴스를 주입한다.
3. 모든 의사결정 데이터는 `source`, `as_of`, `fetched_at`, `snapshot_id`를 가진다.
4. 가격, 재무, 공시 중 필수 데이터가 없으면 종목 제외 또는 `NO_TRADE`다.
5. 캐시가 있다는 이유만으로 정상 데이터로 간주하지 않는다.
6. 수정주가는 조회 시점에 알려진 기업행사만 사용한다.
7. 팩터 스냅샷은 변경하지 않는다. 새 snapshot을 만든 뒤 활성 포인터만 원자적으로 교체한다.
8. 시장 레짐은 신규 `BUY`만 제한한다. `SELL`, `REDUCE`, `EXIT`는 실제 보유 수량 안에서만 허용한다.
9. WebSocket 이벤트만으로 주문, 체결, 잔고를 최종 확정하지 않는다. REST와 reconciliation이 정본이다.
10. 주문 POST의 결과가 불명확하면 자동 재시도하지 않는다.

## 3. 실행 모드 계약

| 모드 | 데이터 | 주문 처리 | KIS 환경 |
|---|---|---|---|
| `dry_run` | fixture, cache, 허용된 공개 데이터 | 계획만 생성, 주문 API 호출 금지 | 미설정 또는 virtual |
| `paper_trading` | 실제 또는 fixture 데이터 | 내부 모의 체결만 허용 | 미설정 또는 virtual |
| `kis_virtual` | 실제 KRX/DART/KIS 데이터 | 가상계좌 endpoint만 허용 | virtual 필수 |
| `live_approval` | 실제 데이터만 허용 | 수동 승인과 Live Gate 통과 후만 허용 | real 필수 |
| `live_auto` | 실제 데이터만 허용 | 승인된 정책 범위와 Live Gate 통과 후만 허용 | real 필수 |

P2 완료만으로 `live_*`가 활성화되지 않는다. `LIVE_AUTO_ENABLED=false` 기본값을 유지한다.

## 4. 작업 패키지

### P2-00. DB 부트스트랩과 revision 검증

변경 파일:

- `backend/db/session.py`
- `backend/db/adopt_db.py`
- `backend/db/migration_guard.py`
- `db/versions/003_p2_data_signals.py`

구현:

1. 운영 `init_db()`에서 `Base.metadata.create_all()`을 제거한다.
2. 테스트 전용 `create_test_schema(engine)`를 별도 helper로 제공한다.
3. 시작 시 Alembic script head와 DB current revision을 비교한다.
4. revision 없음, 구버전, 복수 head, 알 수 없는 revision이면 시작을 중단한다.
5. `adopt_db.py`는 기본적으로 dry-run이며 다음을 검증한다.
   - P1 필수 테이블, 컬럼, 인덱스, 고유 제약
   - `order_intent_id`, `client_order_id`, `execution_id` 중복 부재
   - nullable 및 자료형 호환성
6. 모든 검증을 통과하고 `--apply`가 명시된 경우에만 `002`로 stamp한다.
7. adoption 전에 DB 백업 경로를 요구하고 검사 결과를 JSON으로 남긴다.

완료 조건:

- 빈 SQLite/PostgreSQL DB가 `upgrade head`에 성공한다.
- 잘못된 기존 DB는 stamp되지 않는다.
- revision이 head가 아니면 애플리케이션이 fail-closed로 종료된다.

### P2-01. 설정과 공통 데이터 계약

변경 파일:

- `backend/config.py`
- `.env.example`
- `backend/data/contracts.py`

추가 설정:

- 팩터 가중치 7종
- EOD completeness 최소값
- 정규장 및 종가 동시호가 시세 최대 나이
- 최대 스프레드 비율
- collector timeout, retry, rate-limit
- 시장 레짐 임계값과 BUY 배율
- 기업행사 및 공시 freshness 정책

규칙:

- 가중치는 `Decimal`로 검증하고 허용 오차 `1e-6` 안에서 합계가 1이어야 한다.
- 모든 P2 설정은 `config_hash`에 포함한다.
- 시간 의존 검증은 `now()` 직접 호출 대신 주입된 clock을 사용한다.

완료 조건:

- 잘못된 임계값과 모드/KIS 조합이 Settings 생성 시 거부된다.
- P1의 `get_settings_for_mode()` 및 명시적 의존성 주입이 유지된다.

### P2-02. P2 스키마와 repository 계층

변경 파일:

- `backend/db/models/market.py`
- `backend/db/repositories/`
- `db/versions/003_p2_data_signals.py`

테이블:

- `collection_manifests`
- `market_raw_data`
- `market_daily_prices`
- `corporate_actions`
- `corporate_disclosures`
- `disclosure_corrections`
- `financial_reports`
- `financial_facts`
- `stock_status_events`
- `stock_futures_daily`
- `index_futures_daily`
- `factor_snapshots`
- `stock_factors`
- `active_factor_snapshot`
- `market_regime_snapshots`

핵심 제약:

- 원시 일봉: `(symbol, trade_date, source)` unique
- 공시: `(source, announcement_id, version)` unique
- 기업행사: `(symbol, event_type, effective_at, version)` unique
- 팩터: `(snapshot_id, symbol)` unique 및 snapshot FK
- 활성 포인터: `(trade_date, strategy_version)` PK
- 시장 레짐: `(regime_date, strategy_version, snapshot_id)` unique

원칙:

- 원시 가격은 덮어쓰지 않는다.
- 수정주가는 `corporate_actions.known_at <= as_of`인 행사만 적용해 조회 시 계산한다.
- `effective_at`은 가격 조정 적용 구간을 결정하고 `known_at`은 정보 사용 가능 시점을 결정한다.
- 재무제표 원천 계정과 ROE, PER, PBR, F-Score 같은 파생 지표를 분리한다.
- upsert는 migration이 아니라 repository에서 DB-native conflict 처리로 구현한다.
- SQLite와 PostgreSQL 공통 모델은 SQLAlchemy `JSON`을 사용한다.

완료 조건:

- 마이그레이션 upgrade/downgrade가 양쪽 DB에서 검증된다.
- 동시 upsert에도 중복 행이 생기지 않는다.
- 과거 `as_of` 조회 결과가 이후 정정공시나 기업행사에 의해 변하지 않는다.

### P2-03. 안전한 수집 기반

신규 파일:

- `backend/data/base_collector.py`
- `backend/data/manifest.py`
- `backend/data/raw_ingestion.py`
- `backend/data/krx_collector.py`
- `backend/data/dart_collector.py`
- `backend/data/financial_collector.py`

manifest 필드:

- `source`, `target_date`, `snapshot_id`
- `requested_universe_hash`
- `requested_symbol_count`, `covered_symbol_count`
- `http_success`, `complete_pages_fetched`, `pagination_cursor`
- `collector_name`, `collector_version`
- `started_at`, `completed_at`, `status`, `error_code`

수집 규칙:

- 재시도는 GET과 멱등 조회에만 지수 backoff로 적용한다.
- DART 0건은 성공한 전체 페이지 조회와 대상 coverage가 증명된 경우에만 정상이다.
- global collector 실패는 전체 `NO_TRADE`다.
- 종목별 partial은 해당 종목을 제외하고 감사 로그에 남긴다.
- HTTP 헤더는 저장하지 않는다.
- 응답 JSON을 구조화 파싱하고 데이터셋별 저장 allowlist를 적용한다.
- 파싱 실패 원문과 계좌, 토큰, secret 포함 payload는 저장하지 않는다.
- `payload_hash`는 마스킹 및 정규화 이후 payload로 계산한다.

KIS 구현은 `docs/kis_open_api_implementation_reference_v1.md`에 따라 사용한 공식 저장소
커밋, 샘플 경로, endpoint, TR ID, 실전/모의 차이를 구현 기록에 남긴다.

### P2-04. 데이터셋별 Quality Guard

변경 파일:

- `backend/data/quality_guard.py`
- `backend/data/contracts.py`

계약:

1. `EodPriceSnapshot`
   - OHLCV 논리 검증
   - `trade_date == previous_trading_session(target_date)`
   - dataset completeness 임계값 통과
2. `RealtimeQuote`
   - `bid_price <= price <= ask_price` 또는 명시된 시장 상태 예외
   - 미래 timestamp 거부 및 clock skew 제한
   - 정규장 최대 나이 기본 5초
   - 종가 동시호가 최대 나이 기본 60초
   - 최대 spread 초과 시 차단
3. `DisclosureBatch`
   - manifest 성공, pagination 완료, 대상 coverage 증명
4. `FinancialSnapshot`
   - 보고서 ID, 기간, 발표 시각, 정정 버전 및 필수 원천 계정 검증

Guard는 입력의 `is_stale` 값을 신뢰하지 않고 clock과 정책으로 직접 계산한다.

### P2-05. 시장 달력과 세션 상태 머신

신규 파일:

- `backend/market/market_clock.py`
- `backend/market/calendar_repository.py`

상태:

- `PRE_MARKET`
- `OPEN_AUCTION`
- `REGULAR_SESSION`
- `CLOSE_AUCTION`
- `AFTER_MARKET`
- `CLOSED`
- `HOLIDAY`

달력은 주말뿐 아니라 법정 휴장, 임시 휴장, 단축장을 지원해야 한다.
`previous_trading_session()`은 DB의 검증된 거래 달력으로 계산한다.

허용 행동:

- 장전: 수집, 유니버스, 팩터 snapshot만 허용
- 시초가 동시호가: 관찰과 gap 검증만 허용, 신규 주문 금지
- 정규장: 검증된 시세와 신호로 주문 계획 허용
- 종가 동시호가: 별도 freshness와 가격 정책을 통과한 제한적 리밸런싱만 허용
- 장후: reconciliation과 감사만 허용
- 휴장: 주문 관련 행동 금지

### P2-06. Point-in-time Universe Builder

신규 파일:

- `backend/universe/universe_builder.py`
- `backend/universe/listing_history.py`

입력:

- `as_of`, 대상 거래일, collection snapshot IDs, strategy version

필터:

- 해당 시점 상장 종목
- ETF, ETN, SPAC, 우선주 제외
- 활성 거래정지, 관리종목, 상장폐지 예정 제외
- severe DART event hard block
- 150 거래일 이상 원시 가격 및 point-in-time 수정주가 사용 가능
- 최근 20일 평균 거래대금 기준 통과
- 필수 데이터와 manifest 완료

출력은 `universe_snapshot_id`, 포함/제외 종목, 제외 사유 코드, 입력 lineage를 저장한다.

### P2-07. 팩터 엔진

신규 파일:

- `backend/factors/value.py`
- `backend/factors/momentum.py`
- `backend/factors/quality.py`
- `backend/factors/low_volatility.py`
- `backend/factors/liquidity.py`
- `backend/factors/futures_confirmation.py`
- `backend/factors/event_risk.py`
- `backend/factors/scoring_engine.py`

계산 규칙:

- Value: PER, PBR, EV/EBITDA, 배당수익률
- Momentum: 20/60/120 거래일 point-in-time 수정주가 수익률
- Quality: ROE, 영업이익률, 부채비율, Piotroski F-Score
- Low Volatility: 20/60/120일 변동성과 지수 beta
- Liquidity: 거래대금, 거래량 변화, spread
- Futures: 가격, 거래량, 미결제약정, 현선물 basis
- Event Risk: severe event hard block, minor event만 감점

재무 원천 계정에는 현재/이전 기간의 자산, 부채, 자본, 매출, 매출총이익, 영업이익,
순이익, 영업현금흐름, 유동자산, 유동부채, 장기부채, 발행주식 수를 포함한다.
분모 0, 음수 자본, 정정공시는 명시적 reason code로 처리한다.

정규화:

- 최소 표본 수 확인
- 1/99 percentile winsorization
- rank 또는 z-score 중 전략 설정으로 하나만 선택
- 낮을수록 좋은 지표는 방향 반전
- 필수 팩터 결측은 종목 제외
- 주식선물 미상장만 중립 처리 가능

### P2-08. 팩터 snapshot 발행

발행은 단일 DB transaction에서 다음 순서로 실행한다.

1. `factor_snapshots` header 삽입
2. 모든 `stock_factors` 삽입
3. 행 수, weight, finite value, lineage 검증
4. `active_factor_snapshot` 포인터 upsert
5. commit

실패하면 전체 rollback되고 기존 활성 포인터가 유지된다. `factor_snapshots`에는
`is_active` 컬럼을 두지 않는다.

### P2-09. 시장 레짐 엔진

신규 파일:

- `backend/market/regime_engine.py`

입력:

- KOSPI200/KOSDAQ150 선물 추세
- basis, 미결제약정, 거래량, 시장 변동성
- 입력 snapshot과 freshness

출력:

- `risk_on`, `neutral`, `risk_off`, `panic`
- confidence, BUY multiplier, reason codes, valid_until

레짐 누락, 만료, 계산 실패는 신규 `BUY`를 차단한다. 청산 주문은 레짐 배율을 우회하지만
reconciled holding 이하이고 주문 후 절대 노출이 감소해야 한다. 공매도와 음수 포지션은 금지한다.

### P2-10. KIS 읽기 경로와 주문 경계

신규 파일:

- `backend/execution/kis_account_client.py`
- `backend/execution/kis_order_adapter.py`
- `backend/data/kis_websocket_listener.py`
- `backend/execution/oms.py`

분리:

- `KisAccountMarketClient`: 계좌, 잔고, 미체결, 체결 조회
- `KisOmsOrderAdapter`: 제출, 정정, 취소, 주문 상태 조회
- WebSocket: 실시간 가격 및 이벤트 cache
- REST: 주문과 계좌 상태의 최종 정본

주문 어댑터는 OMS factory만 생성한다. AST dependency test로 OMS 및 허용된 state machine 외부의
import를 금지한다.

주문 POST 규칙:

- 자동 재시도 금지
- timeout 또는 연결 종료 시 `SUBMISSION_UNKNOWN`
- client/order intent와 요청 hash를 영속화
- REST 조회와 reconciliation으로 결과를 확인하기 전 재제출 금지
- dry-run과 paper 모드에서 order adapter 생성 금지
- virtual/real endpoint와 설정 matrix 불일치 시 시작 차단

### P2-11. 일일 오케스트레이터 연결

변경 파일:

- `backend/run_trading_day.py`
- `backend/main.py`

`pre_market_phase`:

- 거래일 확인
- collector 실행 및 manifest 검증
- EOD Quality Guard
- universe snapshot 생성
- factor snapshot 생성 및 활성 포인터 교체
- market regime 생성

`market_hours_phase`:

- 활성 factor 및 regime snapshot 조회
- quote freshness, spread, price drift, signal TTL 검증
- P1 gate chain 실행
- P2 기본 상태에서는 주문 계획까지만 수행

`post_market_phase`:

- REST 기반 주문, 체결, 잔고 reconciliation
- 미확정 제출 상태 확인
- 일일 snapshot 마감
- 감사 로그 및 성능 통계 기록

## 5. 구현 순서와 병합 단위

1. PR 1: P2-00, P2-01 DB/설정 기반
2. PR 2: P2-02, P2-03 스키마/repository/collector 기반
3. PR 3: P2-04, P2-05 Quality Guard/시장 달력
4. PR 4: P2-06, P2-07 Universe/팩터
5. PR 5: P2-08, P2-09 snapshot/레짐
6. PR 6: P2-10 KIS 읽기 경로와 OMS 경계
7. PR 7: P2-11 오케스트레이터 통합과 회귀 검증

각 PR은 독립 migration, unit test, full regression을 통과해야 하며 다음 PR은 이전 PR의
MERGE 이후 시작한다.

## 6. 검증 계획

### 6.1 자동 테스트

- 전체 기존 P0/P1 회귀 테스트
- 빈 SQLite/PostgreSQL DB `upgrade head`
- 기존 create_all DB adoption 성공 및 실패 경로
- 중복 order intent가 있는 DB adoption 거부
- DB revision 없음, 구버전, 복수 head 시작 차단
- weekend, holiday, 임시 휴장, 단축장 previous session 계산
- stale EOD, stale quote, future quote, wide spread 차단
- DART 0건 정상과 수집 실패 구분
- 정정공시 전후 point-in-time 조회
- 기업행사 known/effective 시점별 수정주가 재현
- 필수 재무/가격/공시 결측 종목 제외
- 팩터 계산 중 실패 시 기존 활성 snapshot 유지
- 동시 snapshot 발행 시 date/strategy별 단일 포인터 보장
- 레짐 누락/만료 시 BUY 차단
- panic에서도 검증된 SELL/REDUCE/EXIT 허용
- OMS 외부 KIS order adapter import 금지
- 주문 timeout 후 자동 재전송 금지
- dry-run/paper에서 KIS 주문 API 호출 0회

### 6.2 명령

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m alembic -c db/alembic.ini upgrade head
.venv\Scripts\python.exe -m compileall -q backend db
.venv\Scripts\python.exe backend/main.py --selfcheck
.venv\Scripts\python.exe backend/run_trading_day.py --mode dry_run
```

PostgreSQL migration과 repository 동시성 테스트는 실제 PostgreSQL CI service에서 실행한다.

### 6.3 자격증명 기반 acceptance

기본 CI와 분리된 운용자 실행 단계로 다음을 검증한다.

1. KIS virtual 인증 및 token 갱신
2. 잔고, 미체결, 체결 pagination
3. WebSocket 재연결, 재구독, 중복 제거
4. virtual 주문 제출, 정정, 취소, 부분체결
5. REST reconciliation 완료

이 단계가 완료되기 전에는 `kis_virtual` 주문 제출을 활성화하지 않는다.

## 7. 완료 기준

P2는 다음 조건을 모두 만족해야 완료다.

1. P0/P1 전체 회귀 테스트가 통과한다.
2. SQLite와 PostgreSQL migration이 재현 가능하다.
3. 데이터 lineage와 manifest가 모든 factor snapshot까지 연결된다.
4. 임의 시점의 universe, 수정주가, 재무자료, 공시 상태가 재현된다.
5. 데이터 수집 실패와 stale cache가 거래로 이어지지 않는다.
6. factor snapshot 발행 실패가 기존 활성 snapshot을 손상시키지 않는다.
7. 레짐은 BUY만 축소하고 검증된 청산 경로를 막지 않는다.
8. dry-run 결과에 universe, factor, regime, 제외 사유와 lineage가 기록된다.
9. 실제 주문 adapter는 OMS 외부에서 호출할 수 없다.
10. auditor가 MERGE 판정을 내린다.

## 8. 남은 운영 위험

- KRX/DART/KIS 호출 제한과 필드 정의는 구현 시점 공식 문서로 재확인해야 한다.
- DART 정정공시와 기업행사 분류 오류는 수동 검토 queue가 필요할 수 있다.
- 시장 달력의 임시 변경은 운영 중 별도 업데이트 경로가 필요하다.
- PostgreSQL 장애 복구, worker supervisor, Telegram 경보와 운영 대시보드는 후속 운영 작업이다.
- `live_approval`과 `live_auto` 승격은 P2 완료와 별개의 운용 승인이다.
