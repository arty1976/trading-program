# Project Context

## Repository Root

- Primary project directory: `D:\quant_investing-worktrees\trading-program`
- Treat this directory as the default working directory for all project work, commands, tests, and file references.

## P8D Risk Policy Persistence / Review / Active Lifecycle Handoff (2026-07-02)

- 현재 목표: P8C `KisVirtualRiskPolicyEvidence`를 append-only DB에 영속하고 operator 승인/거부, revocation, supersession, effective-window active policy 조회, secret-safe JSON/Markdown export 감사를 제공한다. P8C `RISK_POLICY_READY`만 승인 후보이며 승인 결과 `ACTIVE_READY_CANDIDATE`는 활성 정책 후보일 뿐 virtual execution 또는 주문 제출 권한이 아니다. 실제 KIS source/client/adapter와 order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: `backend/db/models/kis_virtual_risk_policy.py`, `backend/db/models/__init__.py`, Alembic `018_risk_policy_review`, `backend/portfolio/kis_virtual_risk_policy_persistence_models.py`, `backend/portfolio/kis_virtual_risk_policy_persistence_contracts.py`, `backend/portfolio/kis_virtual_risk_policy_repository.py`, `backend/portfolio/kis_virtual_risk_policy_review.py`, `backend/portfolio/kis_virtual_risk_policy_active.py`, `backend/portfolio/kis_virtual_risk_policy_export.py`, `backend/run_kis_virtual_risk_policy_review.py`, `backend/portfolio/__init__.py`, `backend/tests/conftest.py`, `backend/tests/p8d_fixtures.py`, P8D 전용 테스트 7개, `project.md`.
- 검증 결과: P8D 전용 `29 passed`; 전체 pytest `1733 passed, 3 skipped, 22 warnings`(실패 0). `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite Alembic `upgrade head` → `018_risk_policy_review`, `alembic check` drift 없음(`No new upgrade operations detected`), `backend/main.py --selfcheck` `SELFCHECK PASSED`(migration_guard db_heads/script_heads=`018_risk_policy_review`). 테스트와 CLI에서 실제 KIS source/client/adapter, order/hashkey/signing/cash-order/OMS/network 호출은 0이었다.
- 주요 구현: migration 018로 `kis_virtual_risk_policies`, `kis_virtual_risk_policy_checks`, `kis_virtual_risk_policy_reviews`, `kis_virtual_risk_policy_revocations`, `kis_virtual_risk_policy_supersessions` 5개 테이블을 추가한다. policy row는 policy version·design·source status·effective window·threshold column(decimal은 canonical string, integer는 정수)·allowed market sessions·policy/source/design-output/output fingerprint·no-submit false 플래그를 저장하고, 7개 pre-trade check(price-band/halt/duplicate/pending/holdings/cash/kill-switch)를 required/enabled/fingerprint row로 정규화한다. 동일 policy ID+output fingerprint 재시도는 저장 evidence를 typed P8C evidence로 replay·idempotent 처리하고, 다른 fingerprint, check row 변조, threshold column 변조, 직접 column 불일치는 `P8D_POLICY_FINGERPRINT_CONFLICT`/`P8D_POLICY_REPLAY_MISMATCH`로 fail-closed 차단한다. P8C NOT_READY/FAIL도 감사 목적으로 저장 가능하지만 승인 불가이고 downstream은 차단된다. missing review는 NOT_READY, RISK_POLICY_READY+APPROVED는 ACTIVE_READY_CANDIDATE, REJECTED/P8C FAIL은 FAIL, revocation은 REVOKED, superseded old policy는 SUPERSEDED가 우선하며 successor는 독립 승인이 필요하다. active policy 조회는 approved·미revoke·미supersede·effective window 포함 정책만 반환하며 같은 policy_version 활성 중복과 overlapping effective window는 fail-closed(`P8D_DUPLICATE_ACTIVE_POLICY_VERSION`/`P8D_OVERLAPPING_ACTIVE_WINDOW`)로 차단한다. DB check constraint와 typed evidence는 network_calls=0 및 virtual/order/hashkey/signing/cash-order/OMS/submitted/endpoint/live/kis_real 플래그 false를 재검증하고, export/CLI는 raw/account/token/secret/hashkey/tr_id/broker-order 식별자 금지를 재검증한다.
- 다음 단계: 별도 integration 단계에서 ACTIVE_READY_CANDIDATE·active policy를 Risk Guard runtime adapter와 OMS/live gate에 연결하되, one-time authorization·reconciliation·operator approval 경계를 구현하기 전까지 no-submit을 유지한다.
- 남은 위험: repository와 DB unique/FK/check constraint가 append-only 경계를 제공하지만 운영 PostgreSQL role/trigger 수준 UPDATE·DELETE 금지와 동시 writer 활성 uniqueness는 별도 검증이 필요하다. active 조회의 duplicate/overlap 방어는 query 시 fail-closed이며 write 시점 강제는 아니므로, 다수 active 후보가 존재하면 정책 승인 후 supersede/revoke로 정리해야 한다. P8D 승인은 정책 lineage·완전성·활성 window 승인이지 threshold 수치의 운용 적정성, 시장 세션·가격제한 계산의 정확성을 보증하지 않는다. 실제 KIS 주문 경로는 생성·호출하지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P8C Versioned Risk Policy Contract Handoff (2026-07-02)

- 현재 목표: P8B active `READY_FOR_IMPLEMENTATION` design만 READY 후보로 받아 실제 수치가 있는 versioned pre-trade Risk Policy Contract를 deterministic evidence로 생성한다. 결과 `RISK_POLICY_READY`는 P8D 영속·운영 검토 후보일 뿐 virtual execution 또는 주문 제출 권한이 아니며 실제 KIS source/client/adapter와 order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: `backend/portfolio/kis_virtual_risk_policy_models.py`, `backend/portfolio/kis_virtual_risk_policy_builder.py`, `backend/portfolio/kis_virtual_risk_policy_contracts.py`, `backend/portfolio/kis_virtual_risk_policy_manifest.py`, `backend/run_kis_virtual_risk_policy.py`, `backend/portfolio/__init__.py`, `backend/tests/p8c_fixtures.py`, P8C 전용 테스트 5개, `project.md`. 신규 migration은 없으며 Alembic head는 P8B의 `017_live_gate_design_review`를 유지한다.
- 검증 결과: P8C 전용 `50 passed`; P8B/P8C 영향권 `69 passed`; 전체 pytest `1704 passed, 3 skipped, 22 warnings`(실패 0). `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite Alembic `upgrade head` → `017_live_gate_design_review`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 complete policy/exit 0, NOT_READY 또는 FAIL/exit 1, unsafe secret/raw input/exit 4, invalid input/exit 3을 검증했고 실제 KIS/OMS/network 호출은 0이었다.
- 주요 구현: P8B operator-safe export를 typed `RiskPolicyDesignSource`로 복원해 P8A design output과 8개 contract fingerprint, review/revocation/supersession lineage, active-head 및 동적 lifecycle status를 다시 검증한다. versioned policy는 policy version·유효기간, order/batch/daily notional, symbol/sector exposure, loss/open-order, cash buffer, price deviation, stale quote, market session과 price-band/halt/duplicate/pending/holdings/cash/kill-switch 필수 check를 포함한다. 누락 또는 false 필수 check와 빈 session은 NOT_READY, 0 이하 수치·100% 초과 exposure·비정상 유효기간은 FAIL, active P8B READY와 완전한 정책만 RISK_POLICY_READY다. policy/source/output fingerprint는 generated time과 무관하게 deterministic하며 JSON/Markdown export와 JSONL manifest는 policy ID+fingerprint 기준 append-only/idempotent다. typed contract와 안전 scanner는 network_calls=0 및 virtual/order/hashkey/signing/cash-order/OMS/submitted/endpoint/live/kis_real 플래그 false와 raw/account/token/secret/hashkey/tr_id/broker-order 식별자 금지를 재검증한다.
- 다음 단계: P8D에서는 P8C policy evidence를 append-only DB에 영속하고 operator 승인/거부, version supersession/revocation, effective-window active policy 조회 및 audit export를 구현한다. 승인된 policy도 Risk Guard runtime adapter와 OMS/live gate에 연결하지 않고 별도 integration 단계까지 no-submit을 유지한다.
- 남은 위험: P8C는 threshold 형식·완전성과 기본 범위만 검증하며 실제 운용자에게 적합한 수치인지, 종목 유동성·시장 변동성에 따른 동적 한도인지, KRX/NXT 세션·가격제한 계산이 정확한지는 보증하지 않는다. manifest는 다중 writer lock과 durable active-version uniqueness를 제공하지 않으므로 P8D DB transaction과 operator review가 필요하다. 실제 KIS 주문 경로는 생성·호출하지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P8B Live-Gate Design Persistence / Review Lifecycle Handoff (2026-07-02)

- 현재 목표: P8A `LiveGateDesignEvidence`를 append-only DB에 영속하고 operator 승인/거부, revocation, supersession, 조회 및 secret-safe export를 제공한다. P8A `DESIGN_READY`만 승인 후보이며 승인 결과 `READY_FOR_IMPLEMENTATION`은 후속 구현 검토 가능 상태일 뿐 virtual execution 또는 주문 제출 권한이 아니다. 실제 KIS source/client/adapter와 order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: `backend/db/models/kis_virtual_live_gate_design.py`, `backend/db/models/__init__.py`, Alembic `017_live_gate_design_review`, P8B persistence models/contracts/repository/review/export 모듈, `backend/run_kis_virtual_live_gate_design_review.py`, `backend/portfolio/__init__.py`, `backend/tests/conftest.py`, `backend/tests/p8b_fixtures.py`, P8B 전용 테스트 6개, `project.md`.
- 검증 결과: P8B 전용 `19 passed`; 전체 pytest `1654 passed, 3 skipped, 22 warnings`(실패 0). `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite Alembic `upgrade head` → `017_live_gate_design_review`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. 테스트와 CLI에서 실제 KIS source/client/adapter, order/hashkey/signing/cash-order/OMS/network 호출은 0이었다.
- 주요 구현: migration 017로 design, review, revocation, supersession 4개 테이블을 추가하고 output fingerprint와 risk/OMS/live-gate/reconciliation/operator-approval/kill-switch/audit/rollback 8개 계약 fingerprint를 독립 저장한다. 동일 design ID+fingerprint 재시도는 저장 row를 typed P8A evidence로 replay한 뒤 idempotent 처리하고 다른 fingerprint, 계약 fingerprint 변조, 정규화 JSON과 직접 column 불일치는 fail-closed로 차단한다. P8A NOT_READY/FAIL도 감사 목적으로 저장할 수 있지만 승인할 수 없다. missing review는 NOT_READY, DESIGN_READY+APPROVED는 READY_FOR_IMPLEMENTATION, REJECTED/P8A FAIL은 FAIL, revocation은 REVOKED, superseded old design은 SUPERSEDED가 우선하며 successor는 독립 승인이 필요하다. DB check constraint와 typed evidence는 network_calls=0 및 virtual/order/hashkey/signing/cash-order/OMS/submitted/endpoint/live/kis_real 플래그 false를 재검증한다. 저장·export에서는 P8A의 broker 식별자 금지 정책 필드명도 안전한 `external_order_identifier_pre_submission_forbidden`으로 치환하고 replay 시에만 typed 계약으로 복원한다.
- 다음 단계: P8C에서는 active `READY_FOR_IMPLEMENTATION` design만 입력으로 받아 실제 수치가 있는 versioned Risk Policy와 OMS/live-gate 구현 계획을 검토하되, runtime adapter나 KIS/OMS 제출 경로는 별도 승인·reconciliation·one-time authorization 구현 전까지 계속 닫는다.
- 남은 위험: repository와 DB unique/FK/check constraint가 append-only 사용 경계를 제공하지만 운영 PostgreSQL role/trigger 수준 UPDATE·DELETE 금지와 동시 writer unique-conflict retry는 별도 검증이 필요하다. P8B 승인은 설계 artifact의 lineage·완전성 승인이지 Risk Guard 수치의 적정성, OMS state machine 구현, market-session/price-band 계산, 최종 authoritative reconciliation의 작동을 보증하지 않는다. 실제 KIS 주문 경로는 생성·호출하지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P8A Risk / OMS / Live-Gate Design Contract Handoff (2026-07-02)

- 현재 목표: P7K `OPERATOR_PACKAGE_READY` evidence를 주문 입력으로 사용하지 않고, 실제 KIS virtual/live 경계를 열기 전에 필요한 Risk Guard, OMS boundary, Live Gate, reconciliation, operator approval, kill switch, audit log, rollback의 설계 완전성을 fail-closed evidence로 검증한다. `DESIGN_READY`는 후속 구현 설계를 시작할 수 있다는 뜻일 뿐 주문 권한이 아니며 KIS order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: `.gitignore`, `backend/portfolio/kis_virtual_live_gate_design_models.py`, `backend/portfolio/kis_virtual_live_gate_design_builder.py`, `backend/portfolio/kis_virtual_live_gate_design_contracts.py`, `backend/portfolio/kis_virtual_live_gate_design_manifest.py`, `backend/run_kis_virtual_live_gate_design.py`, `backend/portfolio/__init__.py`, `backend/tests/p8a_fixtures.py`, P8A 전용 테스트 5개, `project.md`. 신규 migration은 없으며 Alembic head는 `016_multirun_readiness_review`를 유지한다.
- 검증 결과: P8A 전용 `56 passed`; P7K/P8A 영향권 `95 passed`; 전체 pytest `1635 passed, 3 skipped, 22 warnings`(실패 0). `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite Alembic `upgrade head` → `016_multirun_readiness_review`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 DESIGN_READY/exit 0, package 또는 설계 누락 NOT_READY/exit 1, unsafe secret/raw input/exit 4, invalid input/exit 3을 검증했고 실제 KIS source/client/adapter·주문/OMS/network 호출은 0이었다.
- 주요 구현: P7K export의 package ID/readiness ID/output fingerprint와 no-submit Literal False 계약을 다시 검증한 뒤 content-addressed `VGD-` 설계 evidence를 생성한다. Risk contract는 max order/batch/daily notional, symbol/sector exposure, loss/open-order 한도, cash/holdings, duplicate/pending conflict, halt/session/price-band/stale-quote 15개 필수 check의 정의 여부를 감사한다. OMS contract는 internal order ID, pre-submit broker ID 금지, idempotency key, endpoint 미호출과 `CREATED → RISK_CHECKED → APPROVED_FOR_SUBMISSION`만 허용하며 `SUBMITTED/ACKNOWLEDGED/FILLED` 포함 또는 필수 상태 위반을 FAIL로 처리한다. operator approval·dual confirmation·one-time authorization·expiry·dry-run replay·final reconciliation·kill switch·real/live-auto disable, authoritative reconciliation, append-only redacted audit, no-auto-resubmit rollback 계약을 독립 상태로 남긴다. 필수 설계 누락은 NOT_READY, OMS 위반 또는 expected package fingerprint 불일치는 FAIL, 모든 계약 PASS와 P7K READY가 함께 있어야 DESIGN_READY다. 모든 결과는 virtual/order/hashkey/signing/cash-order/OMS 권한과 submitted/endpoint/live/kis_real 플래그가 false이며 JSON/Markdown export와 append-only/idempotent JSONL manifest를 제공한다.
- 다음 단계: P8B에서 P8A design evidence와 정책 버전을 append-only DB에 영속하고 operator 설계 승인/거부·supersession/revocation·조회/export를 추가한다. 실제 risk threshold 값, OMS adapter, authorization 소비, broker endpoint 연결은 별도 구현·검증과 명시 승인 전까지 계속 닫는다.
- 남은 위험: P8A는 설계 check의 존재와 상태 전이 허용 범위를 검증하지만 max notional/exposure/loss 등의 실제 수치, 정책 버전 승인, 시장별 가격제한·세션 계산을 실행하지 않는다. manifest 기반이라 동시 writer locking과 durable supersession/revocation이 없고, DESIGN_READY가 런타임 Risk Guard·OMS·reconciliation의 구현 완전성을 보증하지 않는다. 실제 KIS source/client/adapter와 주문 endpoint는 생성·호출하지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7K Virtual Execution Operator Package Handoff (2026-07-02)

- 현재 목표: P7J active `READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW` evidence만 운영자 검토 package의 READY 후보로 받아 readiness, 승인 review, policy/metrics lineage, risk checklist와 one-time no-submit authorization envelope를 secret-safe manifest로 묶는다. `OPERATOR_PACKAGE_READY`는 P8A risk/OMS/live-gate 설계를 검토할 수 있다는 뜻일 뿐 KIS virtual 주문 권한이 아니며 order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: `.gitignore`, `backend/portfolio/kis_virtual_operator_package_models.py`, `backend/portfolio/kis_virtual_operator_package_builder.py`, `backend/portfolio/kis_virtual_operator_package_contracts.py`, `backend/portfolio/kis_virtual_operator_package_manifest.py`, `backend/run_kis_virtual_operator_package.py`, `backend/portfolio/__init__.py`, `backend/tests/p7k_fixtures.py`, P7K 전용 테스트 5개, `project.md`. 신규 migration은 없으며 Alembic head는 P7J의 `016_multirun_readiness_review`를 유지한다.
- 검증 결과: P7K 전용 `39 passed`; 전체 pytest `1579 passed, 3 skipped, 22 warnings`(실패 0). `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite Alembic `upgrade head` → `016_multirun_readiness_review`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 active READY package/exit 0, NOT_ELIGIBLE/exit 1, invalid input/exit 3, unsafe secret/raw input/exit 4를 검증했고 실제 KIS source/client/adapter·주문/OMS/network 호출은 0이었다.
- 주요 구현: P7J operator-safe export를 `OperatorPackageReadinessSource`로 복원해 P7I readiness output fingerprint, P7J policy/metrics fingerprint, review/revocation/supersession lineage와 동적 lifecycle status를 다시 검증한다. active head + P7J READY + approved review + 최소 run/replay/failure/rollback 정책을 모두 만족해야 `OPERATOR_PACKAGE_READY`가 되며 NOT_READY·missing review·REVOKED·SUPERSEDED는 NOT_ELIGIBLE, P7J FAIL 또는 명시 기대 fingerprint 불일치는 FAIL evidence로 남는다. 최신 approved review를 deterministic하게 선택하고 content-addressed `VOP-` package와 `VOA-` no-submit reference를 생성한다. envelope와 package는 virtual/order/hashkey/signing/cash-order/OMS 권한, submitted/endpoint/OMS/live/kis_real 플래그를 모두 Literal False로 강제한다. JSON/Markdown export와 JSONL manifest는 package ID+fingerprint 기준 append-only/idempotent이며 raw/account/token/secret/hashkey/tr_id/broker_order_id를 차단한다.
- 다음 단계: P8A에서는 본 package를 주문 입력으로 사용하지 않고 risk policy, OMS boundary, reconciliation, operator approval, live gate의 설계·검증 checklist만 작성한다. 실제 KIS virtual execution 활성화나 주문 endpoint 연결은 별도 명시 승인과 durable authorization/reconciliation 구현 전까지 금지한다.
- 남은 위험: P7K는 manifest 기반이라 one-time review reference의 소비·만료·revocation을 DB transaction으로 강제하지 않으며 다중 writer file locking도 없다. 따라서 package는 설계 검토 증거로만 사용해야 하고 P8A/P7L에서 durable authorization 상태와 active-head 재조회가 필요하다. P7I 누적 성과는 실제 mark-to-market이 아닌 PnL proxy이고 P7K 정책은 live pre-trade risk 검증을 대체하지 않는다. 실제 KIS source/client/adapter와 주문 endpoint는 생성·호출하지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7J Multi-Run Readiness Persistence / Review Lifecycle Handoff (2026-07-02)

- 현재 목표: P7I `KisVirtualMultirunReadinessEvidence`와 각 paper run의 typed metric companion provenance를 재계산 가능한 형태로 append-only DB에 영속하고, operator 승인/거부, revocation, supersession, 조회 및 secret-safe export를 제공한다. `READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW`는 운영 검토 가능 상태일 뿐 주문 권한이 아니며 실제 KIS order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: `backend/db/models/kis_virtual_multirun_readiness.py`, `backend/db/models/__init__.py`, Alembic `016_multirun_readiness_review`, P7J persistence models/contracts/repository/review/export 모듈, `backend/run_kis_virtual_multirun_readiness_review.py`, `backend/portfolio/__init__.py`, `backend/tests/conftest.py`, `backend/tests/p7j_fixtures.py`, P7J 전용 테스트 7개, `project.md`.
- 검증 결과: P7J 전용 `15 passed`; P7I/P7J 영향권 `51 passed`; 전체 pytest `1540 passed, 3 skipped, 22 warnings`(실패 0). `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite Alembic `upgrade head` → `016_multirun_readiness_review`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. 테스트 중 실제 KIS source/client/adapter, order/hashkey/signing/cash-order/OMS/network 호출은 0이었다.
- 주요 구현: migration 016으로 readiness aggregate, run companion provenance, reviews, revocations, supersessions 5개 테이블을 추가했다. readiness ID/output fingerprint가 같은 재시도는 저장 evidence와 companion을 다시 재생 검증한 뒤 idempotent 처리하고 다른 fingerprint는 conflict로 차단한다. 저장·조회 시 companion 전체로 P7I builder를 재실행해 output fingerprint, policy/metrics fingerprint, run/promotion/metric companion fingerprint를 대조한다. P7I `VIRTUAL_EXECUTION_REVIEW_READY`만 APPROVED 후보이며 missing review는 NOT_READY, reject 또는 P7I FAIL은 FAIL, revocation은 REVOKED, superseded old evidence는 SUPERSEDED가 우선한다. 새 evidence는 독립 승인을 받아야만 active READY가 된다. 모든 DB row와 export는 submitted/endpoint/OMS/live/kis_real false를 재검증하고 broker/account/token/secret/hashkey/tr_id/raw payload를 차단한다.
- 다음 단계: 별도 P7K 설계에서 P7J active READY evidence를 입력으로 하는 제한된 virtual-execution operator review package와 one-time authorization 경계를 검토한다. 실제 KIS 주문 제출, hashkey/signing, cash-order 및 OMS submit은 명시적인 별도 단계와 안전 승인 전까지 열지 않는다.
- 남은 위험: append-only는 repository API와 unique/FK/check constraint로 강제하지만 운영 PostgreSQL role/trigger 수준 UPDATE·DELETE 금지, 동시 writer의 unique-conflict idempotent retry와 transaction isolation은 별도 검증이 필요하다. companion provenance는 P7I/P7H content fingerprint를 재생하지만 P6/P7 ledger row에 직접 FK로 연결하지 않으므로 원천 ledger retention 정책에 의존한다. supersession은 old evidence당 단일 successor만 허용하지만 전략/기간별 active-head 조회 인덱스와 chain cycle 전역 검증은 아직 없다. 실제 KIS 주문 경로는 생성·호출하지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7I Multi-Run Paper Promotion / Virtual Execution Review Readiness Handoff (2026-07-01)

- 현재 목표: 여러 P7H paper-run promotion을 기간·전략·배치·세션 단위로 집계하고, P7H READY operator-review 결과, 최소 표본/다양성, ledger/replay parity, item failure/skip/rollback, 손실/PnL proxy 정책을 모두 통과할 때만 `VIRTUAL_EXECUTION_REVIEW_READY` evidence를 생성한다. 이 상태는 KIS virtual execution을 운영자가 검토할 수 있다는 뜻일 뿐 주문 권한이 아니며 실제 KIS order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: `backend/portfolio/kis_virtual_multirun_readiness_models.py`, `backend/portfolio/kis_virtual_multirun_readiness_builder.py`, `backend/portfolio/kis_virtual_multirun_readiness_contracts.py`, `backend/portfolio/kis_virtual_multirun_readiness_manifest.py`, `backend/run_kis_virtual_multirun_readiness.py`, `backend/portfolio/__init__.py`, `backend/tests/p7i_fixtures.py`, P7I 전용 테스트 5개, `project.md`. 신규 migration은 없으며 Alembic head는 P7H의 `015_paper_run_promotion_review`를 유지한다.
- 검증 결과: P7I 전용 `36 passed`; 전체 pytest `1525 passed, 3 skipped, 22 warnings`(실패 0). `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite Alembic `upgrade head` → `015_paper_run_promotion_review`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 3 READY run REVIEW_READY/exit 0, 단일 run·정책 미달 NOT_READY/exit 1, FAIL promotion 포함 FAIL/exit 1, metric companion 누락 invalid/exit 3, secret field unsafe/exit 4를 검증했고 KIS source/client/adapter·주문/OMS/network 호출은 0이었다.
- 주요 구현: P7H promotion에는 gross notional·cost/tax/slippage·PnL proxy·strategy/batch/symbol 메타데이터가 없으므로 이를 임의 추정하지 않고 fingerprint로 P7H promotion에 결합되는 필수 `PaperRunReadinessInput` metric companion으로 명시했다. builder는 promotion/run/input 중복을 차단하고 content-addressed lineage를 정렬해 deterministic aggregate fingerprint를 생성한다. 집계는 run/session/strategy/batch/symbol 수, 기간, executed/failed/skipped item, cash impact, gross notional, cost/tax/slippage, positive/negative cash impact, max single-run loss, cumulative PnL proxy, replay/failure/rollback rate를 포함한다. 기본 정책은 READY run 3개 이상, session 3개 또는 기간 2일 이상, replay parity 1.0, failure/rollback 0, failed/skipped item 0, 단일 손실 1,000,000원 이하, 누적 PnL proxy -1,000,000원 이상이다. P7H NOT_READY/FAIL은 입력 안전성 감사 후 readiness FAIL evidence로 남기되 절대 통과하지 않는다. 결과는 항상 `virtual_execution_allowed=false`, `network_calls=0`, submitted/endpoint/OMS/live/kis_real false이며 secret-safe JSON/Markdown export와 append-only/idempotent JSONL manifest를 제공한다.
- 다음 단계: P7J에서 P7I readiness evidence와 metric companion provenance를 append-only DB에 영속하고 operator 승인/거부·supersession/revocation·조회/export 감사를 추가한다. 실제 KIS virtual 주문을 여는 단계는 아니며 별도 OMS/risk/reconciliation 실행 승인 전까지 no-submit을 유지한다.
- 남은 위험: P7I metric companion은 content fingerprint로 변조 탐지는 하지만 원천 성과 ledger에 대한 DB FK/서명 provenance는 아직 없으므로 P7J에서 P6/P7 durable ledger와 연결해야 한다. `cumulative_pnl_proxy_krw`는 실제 mark-to-market PnL이 아니라 제출자가 명시한 보수적 proxy이며 promotion 판단의 보조 지표다. 기본 임계값은 초기 안전값으로 전략별 통계 검증을 거쳐 정책 버전으로 고정해야 한다. manifest 동시 writer locking과 장기 retention도 아직 없다. 실제 KIS source/client/adapter와 주문 endpoint는 생성·호출하지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7H Paper Run Review / Promotion Gate Handoff (2026-07-01)

- 현재 목표: P7G `KisVirtualBatchPaperRun`을 append-only operator review와 promotion gate에 연결하고, `COMPLETED` + cash/position reconciliation PASS + ledger/replay parity + APPROVED review인 경우에만 후속 paper promotion `READY` 증거를 허용한다. PARTIAL/ROLLED_BACK/FAILED, missing/rejected review, lineage/fingerprint/false-only flag 위반은 fail-closed로 차단하며 실제 KIS order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: `backend/db/models/kis_virtual_paper_promotion.py`, `backend/db/models/__init__.py`, Alembic `015_paper_run_promotion_review`, P7H models/repository/gate/review/contracts/export 모듈, `backend/run_kis_virtual_paper_promotion_review.py`, `backend/portfolio/__init__.py`, `backend/tests/conftest.py`, `backend/tests/p7h_fixtures.py`, P7H 전용 테스트 6개, `project.md`.
- 검증 결과: P7H 전용 `35 passed`; 전체 pytest `1489 passed, 3 skipped, 22 warnings`(실패 0). `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite에서 Alembic `upgrade head` → `015_paper_run_promotion_review`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 missing review NOT_READY/exit 2, approved review 및 READY promotion/exit 0, rejected review 및 FAIL promotion/exit 1, missing run invalid/exit 3, JSON/Markdown export를 검증했고 KIS source/client/adapter·주문/OMS/network 호출은 0이었다.
- 주요 구현: migration 015로 `kis_virtual_paper_run_reviews`와 `kis_virtual_paper_run_promotion_evidence`를 추가하고 review/promotion ID unique, paper_run_id promotion unique, P7G run/plan FK RESTRICT, READY⇒COMPLETED·전 item 실행·failed/skipped 0, ledger==replay, submitted/endpoint/OMS/live/kis_real false DB CHECK를 적용했다. P7G repository에서 plan/run을 재구성한 뒤 조회 paper_run_id, execution_plan_id, paper_session_id, run item/cash/position, ledger/replay fingerprint와 P7G reconciliation을 재검증한다. review는 content-addressed append-only이며 reject가 하나라도 있으면 FAIL이 우선한다. missing review의 NOT_READY는 DB에 저장하지 않고 동적 gate 결과로만 반환하고, APPROVED READY 또는 REJECTED/non-COMPLETED FAIL처럼 최종 판정만 `paper_run_id UNIQUE` promotion evidence로 봉인한다. 같은 paper_run_id+fingerprint는 저장 evidence를 재생 검증한 뒤 idempotent 처리하며 다른 fingerprint는 conflict다. promotion 저장 후 추가 review를 차단해 append-only 판정이 사후 변경되지 않게 한다. Decimal fingerprint를 정규화해 SQLite/PostgreSQL numeric scale 차이에 영향받지 않는다.
- 다음 단계: P7I에서 여러 P7H READY run의 기간·전략·세션별 누적 증거를 집계하는 KIS virtual execution readiness gate를 검토한다. 단일 READY run만으로 실제 KIS 주문 권한을 열지 않고, 별도 risk/approval/OMS/reconciliation 운영 승인 전까지 no-submit 경계를 유지한다.
- 남은 위험: append-only는 repository API와 unique/FK/check constraint로 강제하지만 운영 PostgreSQL role/trigger 수준 UPDATE·DELETE 금지와 동시 review/promotion writer의 transaction retry·격리 정책은 별도 검증이 필요하다. P7H READY는 단일 deterministic paper run에 대한 operator 승인일 뿐 충분한 기간·표본·성과 안정성을 의미하지 않는다. review 봉인 후 정정은 기존 row 수정이 아니라 별도 supersession/revocation 모델이 필요하다. 실제 KIS source/client/adapter와 주문 endpoint는 생성·호출하지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7G Batch Execution Plan Persistence / Paper Runner Handoff (2026-07-01)

- 현재 목표: P7F `KisVirtualBatchExecutionPlan` 중 `PLAN_CREATED` 결과만 append-only DB에 영속 저장하고, plan에 고정된 SELL-before-BUY 실행 순서와 paper session binding을 보존한 채 P6A `SimulatedFillEngine`으로 deterministic full/partial/cancel/expire/fail paper run을 수행한다. cash/position delta와 ledger/replay fingerprint를 독립 reconciliation하고 all-or-none rollback 또는 best-effort partial evidence를 생성하며, 실제 KIS order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: P7F plan/item에 `status`, `quantity`, `limit_price_krw` 실행 입력을 추가한 models/planner; `backend/db/models/kis_virtual_batch_execution.py`; Alembic `014_batch_execution_plan_paper_runner`; P7G persistence models/repository/paper runner/reconciliation/contracts/export 모듈; `backend/run_kis_virtual_batch_paper_runner.py`; package/model exports; `backend/tests/conftest.py`, `backend/tests/p7g_fixtures.py`, P7G 전용 테스트 6개; `project.md`.
- 검증 결과: P7G 전용 `22 passed`; P7F 영향권 `27 passed`; 전체 pytest `1454 passed, 3 skipped, 22 warnings`(실패 0). `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite에서 Alembic `upgrade head` → `014_batch_execution_plan_paper_runner`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI full run은 COMPLETED/exit 0, failure rollback evidence는 exit 1, invalid input exit 3, unsafe secret 입력 exit 4로 검증했고 실제 KIS/OMS/네트워크 호출은 0이었다.
- 주요 구현: migration 014로 `kis_virtual_batch_execution_plans`, `kis_virtual_batch_execution_plan_items`, `kis_virtual_batch_paper_runs`, `kis_virtual_batch_paper_run_items`를 추가하고 plan/run ID와 item index/ref uniqueness, FK RESTRICT, PLAN_CREATED·false-only 실행 플래그·ledger/replay DB CHECK를 적용했다. 같은 plan/run ID와 fingerprint는 저장된 normalized evidence를 재구성·검증한 뒤 idempotent 처리하고 다른 fingerprint는 fail-closed conflict다. runner는 plan 순서를 그대로 사용하고 P6A simulated fill/cost/slippage를 적용하며, 같은 입력을 두 번 실행해 ledger fingerprint parity를 확인한다. all-or-none 실패는 선행 성공 delta를 ROLLED_BACK/0으로 되돌리고 후속 item을 SKIPPED로 기록하며, best-effort 실패는 나머지 item을 계속 실행해 PARTIAL evidence를 만든다. 저장 전후 cash aggregate, symbol별 position delta, plan/session/order-ref lineage, ledger/replay fingerprint를 재검증한다. JSON/Markdown export와 CLI는 broker_order_id/account_no/token/secret/hashkey/tr_id/raw payload를 차단하고 `submitted=false`, endpoint/OMS/live/kis_real 플래그 false를 유지한다.
- 다음 단계: P7H에서 영속 paper run의 operator review/promotion gate와 다회 run/session 상태 전이를 검토한다. COMPLETED + reconciliation PASS 증거만 후속 paper promotion 검토 대상으로 허용하고, 실제 KIS 주문 권한은 별도 운영 승인·live safety gate 전까지 계속 닫는다.
- 남은 위험: append-only는 repository API와 unique/FK/check constraint로 강제하지만 운영 PostgreSQL role/trigger 수준 UPDATE·DELETE 금지와 동시 writer 경합 retry/격리 정책은 별도 검증이 필요하다. all-or-none rollback은 현재 run evidence의 delta를 0으로 보정하며 P6C durable cash/position ledger에 별도 compensating entry를 기록하지 않는다. runner는 plan 단위 deterministic paper simulation이며 opening cash/holdings 검증과 세션 간 carry-forward는 P7F의 upstream batch impact/P6 계층에 의존한다. 비용·세금·slippage는 P6A 합성 모델이고 실제 증권사 체결과 동기화되지 않는다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7F Batch Execution Plan / Paper Session Gate Handoff (2026-07-01)

- 현재 목표: P7E READY `StoredVirtualOrderBatch`만 입력으로 받아 deterministic multi-order virtual simulation / paper session 실행 계획을 생성하는 gate를 구현한다. P7F는 실제 주문 제출 단계가 아니며 KIS order/hashkey/signing/cash-order/OMS submit은 계속 금지한다. batch item 실행 순서·paper session binding·rollback/partial-failure evidence·replay fingerprint를 fail-closed로 생성한다.
- 변경 파일: `backend/portfolio/kis_virtual_batch_execution_models.py`, `backend/portfolio/kis_virtual_batch_execution_planner.py`, `backend/portfolio/kis_virtual_batch_execution_contracts.py`, `backend/portfolio/kis_virtual_batch_execution_manifest.py`, `backend/run_kis_virtual_batch_execution_plan.py`, `backend/portfolio/__init__.py`, `backend/tests/p7f_fixtures.py`, P7F 전용 테스트 5개, `project.md`. (신규 migration 없음 — manifest 기반 execution plan evidence만 생성; DB 영속은 P7G에서 검토.)
- 검증 결과: P7F 전용 `36 passed`; 전체 pytest `1432 passed, 3 skipped, 22 warnings`(실패 0; warning은 계약 테스트에서 의도적으로 `model_construct`로 만든 무효 객체 직렬화 경고). `compileall backend -q` PASS; `git diff --check` PASS; 신규 migration 없음으로 Alembic head는 `013_virtual_order_batch_review` 유지(fresh SQLite `upgrade head`/`check` drift 없음); fresh SQLite `alembic upgrade head` 후 `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 READY batch PLAN_CREATED/exit 0(SELL-before-BUY, all_or_none/best_effort), REVIEW_ONLY 등 미적격 NOT_ELIGIBLE/exit 1, 입력 누락·batch_id 불일치 exit 3으로 검증했고 모든 결과에서 `submitted=false`·order/signing/cash-order/oms 플래그 false였다. 실제 KIS source/client/adapter는 생성하지 않았고 네트워크 호출 0이었다.
- 주요 구현: planner는 `evaluate_persisted_batch_readiness(stored) == READY`(P7C_APPROVED_SIMULATIONS + approved review + downstream_ready + replay PASS)일 때에만 진행하고 REVIEW_ONLY(P7A_INTENTS)·NOT_READY·FAIL·UNSAFE를 fail-closed 차단한다. batch_id/output_fingerprint 재계산, replay_audit item_count(expected==actual==len(items)) 재검증, item별 boundary_decision BLOCKED·ORDER_SUBMISSION_DISABLED·submitted/endpoint/live flag false·fingerprint self-consistency 재검증 후, SELL→BUY(같은 side는 symbol asc, 동률은 item_index) deterministic 정렬로 `ExecutionPlanItem`을 생성한다. paper_session_id는 제공 시 `PS-[0-9a-f]{24}` 검증, 미제공 시 batch fingerprint로 content-addressed 파생하고, item별 `planned_order_ref`(PO-)도 content-addressed로 생성한다. rollback policy는 all_or_none(기본, on_failure=ROLLBACK_ALL, 전 refs 롤백)·best_effort(on_failure=SKIP_ITEM, 실패 item만 skip·나머지 continue) 중 명시하며 item마다 partial-failure 시나리오 evidence를 생성한다. `KisVirtualBatchExecutionPlan`은 content-addressed `VXP-` id·fingerprint self-check, 정렬/실패액션/replay==재계산 일관성, submitted/order/signing/cash-order/oms/live/kis_real 플래그 Literal False를 강제하고, P7A `assert_virtual_order_safe`로 broker_order_id/account/token/secret/hashkey/tr_id/raw payload를 차단한다. append-only·idempotent secret-safe JSONL manifest와 operator-safe JSON/Markdown export를 제공한다.
- 실제 KIS 주문/hashkey/현금주문/OMS 호출 0, `submitted=false` 유지, execution plan evidence만 생성, `LIVE_AUTO_ENABLED=false`/`KIS_REAL_ORDER_ENABLED=false` 유지.
- 다음 단계: P7G Batch Execution Plan Persistence / Paper Session Runner에서 본 execution plan을 append-only DB에 영속 저장하고(신규 migration 후보), plan을 P6A/P6C paper session에 바인딩해 순서대로 시뮬레이션 실행·ledger 반영·rollback 실집행(가상)까지 fail-closed로 연결한다. 실제 KIS 주문 제출은 여전히 열지 않는다.
- 남은 위험: 실행 계획은 evidence만 생성하고 실제 paper session 실행·ledger 반영·rollback 실집행은 하지 않는다(P7G 대상). partial-failure evidence는 item당 단일 실패 시나리오를 정적으로 산출하며 다단계 연쇄 실패·부분 롤백 순서는 모델링하지 않는다. paper_session_id 미제공 시 batch fingerprint 기반 파생이라 동일 batch는 동일 session id로 수렴하므로 재실행 구분이 필요하면 P7G에서 별도 session 시퀀스를 도입해야 한다. NOTIONAL/정렬 정책은 P7D/P7E 정책에 의존한다. 실제 KIS 주문 경로는 전혀 열지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7E Virtual Order Batch Persistence / Review Handoff (2026-07-01)

- 현재 목표: P7D `VirtualOrderBatch`/portfolio impact 결과를 재계산하지 않고 append-only DB에 영속 저장하며, batch/item replay reconstruction, P7E operator 승인/거부, readiness status, JSON/Markdown export, replay audit을 제공한다. 저장·조회 경계에서 P7D output/impact/replay fingerprint, false-only 실행 플래그, secret/raw/broker field 부재를 다시 검증하고 실제 KIS/OMS 제출은 계속 금지한다.
- 변경 파일: `backend/db/models/kis_virtual_order_batch.py`, `backend/db/models/__init__.py`, Alembic `013_virtual_order_batch_review`, P7E persistence models/repository/contracts/review/export 모듈, `backend/run_kis_virtual_order_batch_review.py`, `backend/portfolio/__init__.py`, `backend/tests/conftest.py`, `backend/tests/p7e_fixtures.py`, P7E 전용 테스트 5개, `project.md`.
- 검증 결과: P7E 전용 `25 passed`; 전체 pytest `1396 passed, 3 skipped, 17 warnings`(실패 0); `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite에서 Alembic `upgrade head` → `013_virtual_order_batch_review`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI record/status/review/replay-audit/export, P7A REVIEW_ONLY, rejected FAIL을 검증했으며 실제 KIS source/client/adapter, order/hashkey/signing/cash-order/OMS/network 호출은 0이었다.
- 주요 구현: migration 013으로 `kis_virtual_order_batches`, `kis_virtual_order_batch_items`, `kis_virtual_order_batch_reviews`를 추가하고 batch ID unique, item index/ref unique, FK RESTRICT, false-only 실행 플래그, impact==replay fingerprint DB CHECK를 적용했다. 같은 batch_id+output fingerprint는 저장 evidence를 재구성·검증한 뒤 idempotent 처리하고 다른 fingerprint는 fail-closed conflict다. parent policy/impact와 item intent/boundary/impact는 normalized typed evidence로 저장하며 raw payload는 저장하지 않는다. 조회 시 item evidence로 P7D batch를 재구성하고 명시 컬럼·item count·output/impact/replay fingerprint를 대조해 tamper를 차단한다. P7E review는 content-addressed append-only audit이다. P7C_APPROVED source는 replay PASS + P7E APPROVED review일 때만 READY, P7A direct source는 승인되어도 REVIEW_ONLY, missing review는 NOT_READY, rejected review 또는 P7D REJECTED batch는 FAIL이다.
- 다음 단계: P7F에서 P7E READY batch만 deterministic multi-order virtual simulation/paper session 입력으로 전달하는 gate와 batch 단위 실행 순서·partial failure rollback evidence를 검토한다. 실제 KIS 주문/OMS submit은 별도 운영 승인·live gate 전까지 계속 금지한다.
- 남은 위험: append-only는 repository API와 unique/FK/check constraint로 강제하지만 운영 PostgreSQL role 수준 UPDATE/DELETE 금지와 동시 writer retry/격리 정책은 별도 검증이 필요하다. replay audit은 조회 시 생성되는 evidence이며 별도 audit table에는 영속하지 않는다. JSON 컬럼은 normalized typed P7D evidence만 저장하나 장기 retention·용량·index 정책은 운영 DB에서 결정해야 한다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7D Virtual Order Batch / Portfolio Impact Gate Handoff (2026-07-01)

- 현재 목표: 여러 P7A `VirtualOrderIntent` 또는 P7C READY/APPROVED simulation evidence를 하나의 content-addressed `VirtualOrderBatch`로 묶고, 각 intent의 P7A boundary를 다시 평가한 뒤 batch 단위 현금·포지션·pending·notional·turnover·섹터/테마 노출·비용/세금/slippage impact를 fail-closed로 검증한다. 결과는 주문이 아니라 no-submit operator-safe evidence이며 실제 KIS/OMS 제출 경계는 계속 닫는다.
- 변경 파일: `backend/portfolio/kis_virtual_order_batch_models.py`, `backend/portfolio/kis_virtual_order_batch_builder.py`, `backend/portfolio/kis_virtual_order_batch_impact.py`, `backend/portfolio/kis_virtual_order_batch_contracts.py`, `backend/portfolio/kis_virtual_order_batch_manifest.py`, `backend/run_kis_virtual_order_batch_gate.py`, `backend/portfolio/__init__.py`, `backend/tests/p7d_fixtures.py`, P7D 전용 테스트 6개, `project.md`. 신규 migration은 없으며 Alembic head는 P7C의 `012_virtual_order_simulation_review`를 유지한다.
- 검증 결과: P7D 전용 `43 passed`; P7A/P7C/P7D 영향권 `70 passed`; 전체 pytest `1371 passed, 3 skipped, 17 warnings`(실패 0); `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite Alembic `upgrade head` → `012_virtual_order_simulation_review`, `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI accepted batch exit 0, rejected batch exit 1, invalid input exit 3, unsafe secret field exit 4와 JSON/Markdown/JSONL 출력을 검증했으며 실제 KIS source/client/adapter, order/hashkey/signing/cash-order/OMS/network 호출은 0이었다.
- 주요 구현: P7A direct batch는 모든 개별 decision이 no-submit `BLOCKED`이고 batch impact도 PASS일 때 `BLOCKED/READY_FOR_SIMULATION` evidence로 종료하지만 operator review가 없으므로 `downstream_ready=false`다. P7C simulation은 reconciliation PASS와 APPROVED review를 재검증한 뒤 안전한 P7A intent로 재구성·boundary 재평가하며 이 경로만 `operator_review_state=APPROVED`가 될 수 있다. 동일 client ref, 동일 종목 같은 방향 중복, 동일 종목 BUY+SELL은 모두 REJECT하며 netting은 허용하지 않는다. BUY cash requirement는 매도대금을 상계하지 않고 검증하고, 누적 SELL 수량·pending conflict·batch notional·turnover·projected sector/theme weight·미분류 신규 종목을 fail-closed로 차단한다. P6A `PaperCostModel`로 commission/tax/slippage/net cash impact를 추정하고 계산을 두 번 재생해 impact/replay fingerprint 일치를 강제한다. manifest는 batch ID 기준 append-only/idempotent이며 raw/account/token/secret/hashkey/tr_id/broker_order_id를 차단한다.
- 다음 단계: P7E에서 P7D batch/impact/operator review evidence를 append-only DB에 영속 저장하고, 동일 batch fingerprint idempotency·review audit·replay 조회·retention/동시 writer 정책을 검증한다. 실제 KIS 주문을 여는 단계는 아니며 별도 OMS/risk/approval/live gate 전까지 제출 금지를 유지한다.
- 남은 위험: P7D exposure는 현재 portfolio position의 sector/theme 또는 policy의 명시적 symbol classification에 의존하며 미분류 신규 종목은 보수적으로 거부한다. 가격 충격은 P6A 고정 bps cost model이고 호가잔량·시장충격·다회 부분체결은 모델링하지 않는다. P7A direct batch의 operator review는 P7E 영속 review 전까지 downstream을 통과할 수 없다. manifest 동시 writer locking과 DB 권한 수준 append-only는 P7E 범위다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7C Virtual Order Simulation Reconciliation / Review Handoff (2026-07-01)

- 현재 목표: P7B `KisVirtualOrderSimulationResult` 중 `COMPLETED` 결과만 실제 KIS 주문 제출 없이 append-only DB에 영속 저장하고, simulated fill 기반 cash/position delta와 ledger/replay fingerprint를 독립 재검증한 뒤 operator 승인/거부·조회·JSON/Markdown export 감사를 제공한다. 실제 order/hashkey/signing/cash-order/OMS submit 경계는 계속 닫는다.
- 변경 파일: P7B 결과 계약의 `status=COMPLETED`·`limit_price_krw` 명시, `backend/db/models/kis_virtual_order_simulation.py`, Alembic `012_virtual_order_simulation_review`, P7C persistence/repository/reconciliation/review/export/contracts 모듈, `backend/run_kis_virtual_order_simulation_review.py`, package export, P7C fixture와 전용 테스트 6개, `project.md`.
- 검증 결과: P7C 전용 `22 passed`; P7B 회귀 `39 passed`; 전체 pytest `1328 passed, 3 skipped, 17 warnings`(실패 0); `compileall backend -q` PASS; `git diff --check` PASS. fresh SQLite에서 Alembic `upgrade head`가 `012_virtual_order_simulation_review`까지 성공했고 `alembic check` drift 없음, `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI record/status/APPROVED·REJECTED review/Markdown export를 fixture DB로 검증했으며 실제 KIS/OpenRouter/Telegram/OMS 네트워크 호출과 주문 제출은 0이었다.
- 주요 구현: `kis_virtual_order_simulation_runs`, `kis_virtual_order_simulation_reconciliations`, `kis_virtual_order_simulation_reviews` 3개 테이블과 false-only DB CHECK constraints를 추가했다. `simulation_result_id + output_fingerprint` 동일 입력은 idempotent하고 다른 fingerprint는 충돌로 차단한다. fill별 net cash 합계와 side 기반 position delta를 DB row와 대조하고 ledger/replay fingerprint mismatch를 FAIL로 저장한다. reconciliation PASS와 APPROVED review가 모두 있어야 downstream READY이며 missing review, REJECTED, 어떤 reconciliation FAIL도 fail-closed다. review는 content-addressed append-only audit이며 JSON/Markdown export는 broker/account/token/secret/hashkey/tr_id/raw payload를 재검사한다.
- 다음 단계: P7D에서 P7C READY 결과만 후속 virtual/paper promotion evidence로 전달하는 downstream gate와 운영 조회·보존 정책을 연결한다. 실제 KIS 주문 기능을 여는 단계는 아니며 별도 승인·live safety gate 전까지 제출은 계속 금지한다.
- 남은 위험: 현재 012 스키마는 P7B의 단일 simulated fill 계약을 보존하므로 다회 부분체결은 별도 fill child table 확장이 필요하다. append-only는 repository API와 content-addressed ID/unique constraint로 강제되지만 DB 권한 수준의 UPDATE/DELETE 금지는 운영 PostgreSQL role 정책에서 추가해야 한다. 동시 writer의 동일 ID 경합은 unique constraint로 fail-closed되지만 retry/transaction 격리 정책을 운영 DB에서 검증해야 한다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7B Virtual Order Simulation / Ledger Bridge Handoff (2026-07-01)

- 현재 목표: P7A `VirtualOrderBoundaryDecision` 중 BLOCKED/ORDER_SUBMISSION_DISABLED 상태의 적격 virtual order intent를 실제 KIS 제출로 보내지 않고 P6A `SimulatedFillEngine`·cost/slippage 모델과 paper ledger 호환 증거로 연결하는 가상 주문 시뮬레이션 bridge를 구현한다. P7B는 실제 주문 단계가 아니며 order/hashkey/signing/cash-order/OMS submit은 계속 금지한다.
- 변경 파일: `backend/portfolio/kis_virtual_order_simulation_models.py`, `backend/portfolio/kis_virtual_order_simulation_bridge.py`, `backend/portfolio/kis_virtual_order_simulation_contracts.py`, `backend/portfolio/kis_virtual_order_simulation_manifest.py`, `backend/run_kis_virtual_order_simulation.py`, `backend/portfolio/__init__.py`, `backend/tests/p7b_fixtures.py`, P7B 전용 테스트 5개, `project.md`. (신규 migration 없음.)
- 검증 결과: P7B 전용 `39 passed`; 전체 pytest `1306 passed, 3 skipped, 17 warnings`(실패 0; warning은 계약 테스트에서 의도적으로 `model_construct`로 만든 무효 객체 직렬화 경고). `compileall backend -q` PASS; `git diff --check` PASS; 신규 migration 없음으로 Alembic head는 `011_kis_virtual_readonly_evidence` 유지(fresh SQLite `upgrade head`/`check` drift 없음); fresh SQLite `alembic upgrade head` 후 `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 full/cancel 완료 exit 0, REJECTED decision fail-closed exit 1, 잘못된 입력 exit 3, unsafe evidence exit 4로 검증했고 모든 결과에서 `submitted=false`·order/signing/cash-order/oms 플래그 false였다. 실제 KIS 주문/hashkey/현금주문/OMS 호출은 0이었다(실제 KIS source/client/adapter 미생성).
- 주요 구현: bridge는 입력 decision이 BLOCKED이고 reason_codes에 ORDER_SUBMISSION_DISABLED가 있으며 submitted/order/signing/cash-order/oms/live/kis_real 플래그가 모두 false인지 P7A 계약으로 재검증한 뒤에만 진행(REJECTED·플래그 위반·코드 누락은 fail-closed). virtual order intent를 합성 `PaperOrder`(P7A fingerprint 기반 lineage, `PO-` id)로 변환하고 P6A `PaperCostModel`/`SimulatedFillEngine`으로 FULL(FILLED)/PARTIAL(가용수량 축소→PARTIALLY_FILLED)/CANCEL(CANCELLED)/EXPIRE(EXPIRED) 시뮬레이션을 수행한다. BUY는 현금 감소·포지션 증가, SELL은 현금 증가·포지션 감소로 ledger delta 증거(`cash_impact_krw`, `position_delta_quantity`, `ledger_fingerprint`)를 만들고, 시뮬레이션을 두 번 실행해 동일 fingerprint를 확인하는 결정론적 replay 검증을 수행한다. `KisVirtualOrderSimulationResult`는 content-addressed `VOS-` id·fingerprint self-check, `simulated_order_id`(PO-)/`simulated_fill_id`(SF-)/`paper_session_id`(PS-)만 사용, submitted/order/signing/cash-order/oms/live/kis_real 플래그 Literal False, fill_mode↔status 일관성·replay==ledger fingerprint를 강제한다. P6A `assert_paper_ledger_safe`로 broker_order_id/account/token/secret/hashkey/tr_id/raw payload를 차단하고 quantity/price는 허용한다. append-only·idempotent secret-safe JSONL manifest와 operator-safe JSON/Markdown export를 제공한다.
- 실제 KIS 주문/hashkey/현금주문/OMS 호출 0, `submitted=false` 유지, simulated fill/ledger evidence만 생성, `LIVE_AUTO_ENABLED=false`/`KIS_REAL_ORDER_ENABLED=false` 유지.
- 다음 단계: P7C Virtual Order Simulation Reconciliation / Operator Review에서 P7B 시뮬레이션 결과를 append-only DB(신규 migration 후보)에 영속 저장하고, ledger delta reconciliation·operator 승인/거부·조회/export 감사를 붙인다. 실제 KIS 주문 제출은 여전히 열지 않는다.
- 남은 위험: ledger 증거는 opening cash/position 없이 단일 주문의 cash/position delta만 산출하는 ledger-compatible 증거이며 P6C durable ledger에 아직 반영하지 않았다(P7C 대상). PARTIAL은 가용수량=요청//2의 단일 부분체결만 모델링하고 다회 부분체결·정정/취소 시퀀스는 다루지 않는다. 비용률은 P6A 시뮬레이션 기본값(configurable)이며 실제 증권사 요율과 자동 동기화되지 않는다. 실제 KIS 주문 경로는 전혀 열지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P7A KIS Virtual Order Boundary (No-Submit, Fail-Closed) Handoff (2026-07-01)

- 현재 목표: 가상 주문 시뮬레이션의 첫 경계 계층으로, 단일 가상 주문 intent를 정의·검증하고 fail-closed 경계 결정을 기록한다. P7A는 절대 주문을 제출하지 않으며 order/hashkey/signing/현금주문/OMS endpoint를 전혀 호출하지 않는다. 잘 구성되고 적격한 intent는 제출 경계가 닫혀 있어(BLOCKED, `KIS_REAL_ORDER_ENABLED=false`) 종료되고, 부적격 intent는 REJECTED로 종료된다. DB 없이 append-only manifest 기반(P6H/P6J/P6K와 동일 패턴).
- 변경 파일: `backend/portfolio/kis_virtual_order_models.py`, `backend/portfolio/kis_virtual_order_boundary.py`, `backend/portfolio/kis_virtual_order_contracts.py`, `backend/portfolio/kis_virtual_order_manifest.py`, `backend/run_kis_virtual_order_boundary.py`, `backend/portfolio/__init__.py`, `backend/tests/p7a_fixtures.py`, P7A 전용 테스트 5개, `project.md`. (신규 migration 없음.)
- 검증 결과: P7A 전용 `32 passed`; 전체 pytest `1267 passed, 3 skipped, 12 warnings`(실패 0); `compileall backend -q` PASS; `git diff --check` PASS; 신규 migration 없음으로 Alembic head는 `011_kis_virtual_readonly_evidence` 유지(fresh SQLite `upgrade head`/`check` drift 없음); fresh SQLite `alembic upgrade head` 후 `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 적격 intent BLOCKED/exit 0, 부적격 intent REJECTED/exit 1, 잘못된 입력 exit 3, unsafe evidence exit 4로 검증했고 모든 결정에서 `submitted=false`·order/signing/cash-order/oms 플래그 false였다. 실제 KIS 주문/hashkey/현금주문/OMS 호출은 0이었다(어떤 경로도 KIS 미접촉).
- 주요 구현: `VirtualOrderIntent`(client_intent_ref·symbol·side·quantity·limit_price_krw·intended_notional_krw, notional=price×quantity 강제, broker_order_id/hashkey/tr_id/account/token/secret/raw 금지하되 quantity/price는 허용하는 P7A 전용 `assert_virtual_order_safe` 스캐너). `evaluate_virtual_order_boundary`는 P5G `PortfolioStateSnapshot`과 `PortfolioStatePolicy`로 INSUFFICIENT_CASH·POSITION_UNAVAILABLE(SELL 보유 초과)·POSITION_LIMIT_EXCEEDED·PENDING_CONFLICT·NOTIONAL_LIMIT_EXCEEDED·STATE_NOT_PASS·LIVE_ORDER_FLAG_DETECTED를 검사하고, 위반이 없으면 ORDER_SUBMISSION_DISABLED+SUBMISSION_BOUNDARY_CLOSED로 BLOCKED 종료(절대 SUBMITTED 없음). `VirtualOrderBoundaryDecision`은 content-addressed `VOB-` ID·fingerprint self-check, submitted/order/signing/cash-order/oms/live/kis_real 플래그 Literal False, BLOCKED↔ORDER_SUBMISSION_DISABLED 일관성을 강제한다. contracts는 모든 제출 플래그 false·env virtual·secret/broker/raw 금지를 재검증하고, append-only·idempotent secret-safe JSONL manifest와 operator-safe JSON/Markdown export를 제공한다.
- 실제 KIS 주문/hashkey/현금주문/OMS 호출 0, 어떤 경로도 주문 미제출, `LIVE_AUTO_ENABLED=false`/`KIS_REAL_ORDER_ENABLED=false` 유지.
- 다음 단계: P7B에서 BLOCKED 경계 결정 위에 가상 주문 시뮬레이션(체결 모델은 P6A SimulatedFillEngine 재사용)·intent→simulated fill→P6A ledger 연결을 fail-closed로 검토하되, 실제 KIS order-cash 제출은 별도 운영 승인·gate 단계로 계속 분리한다. 그 전까지 P7A 경계는 모든 intent를 제출 차단 상태로 유지한다.
- 남은 위험: 경계는 단일 intent를 단일 P5G 스냅샷에 대해 평가하며 다건 동시 intent·체결 시뮬레이션·정정/취소는 모델링하지 않았다(P7B 대상). 적격성 한도(현금/포지션/노출/노션)는 `PortfolioStatePolicy` 기본값에 의존하므로 운영 정책과 동기화가 필요하다. NOTIONAL 한도는 일별 한도를 단일 주문에 보수적으로 적용한다. 실제 KIS 주문 경로는 본 단계에서 전혀 열지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6K One-Time KIS Virtual Read-Only Execution Guard Handoff (2026-06-30)

- 현재 목표: P6J의 승인형 actual read-only smoke를 실제 KIS virtual 자격증명 환경에서 운영 승인하에 1회만 안전하게 실행·기록하도록 env preflight·approval preflight·one-time guard·증거 기록 계층과 운영 CLI를 구현한다. P6K는 주문 단계가 아니며, 실제 허용 범위는 KIS virtual read-only 잔고/미체결 조회 1회뿐이다. 주문/hashkey/signing/현금주문/OMS submit은 계속 금지한다.
- 변경 파일: `backend/portfolio/kis_virtual_execution_models.py`, `backend/portfolio/kis_virtual_execution_guard.py`, `backend/portfolio/kis_virtual_execution_runner.py`, `backend/portfolio/kis_virtual_execution_manifest.py`, `backend/portfolio/kis_virtual_execution_export.py`, `backend/run_kis_virtual_readonly_once.py`, `backend/portfolio/__init__.py`, `backend/tests/p6k_fixtures.py`, P6K 전용 테스트 6개, `project.md`. (신규 migration 없음 — dedupe는 append-only manifest 기반.)
- 검증 결과: P6K 전용 `43 passed`; 전체 pytest `1235 passed, 3 skipped, 12 warnings`(실패 0); `compileall backend -q` PASS; `git diff --check` PASS; 신규 migration 없음으로 Alembic head는 `011_kis_virtual_readonly_evidence` 유지(fresh SQLite `upgrade head`/`check` drift 없음); fresh SQLite `alembic upgrade head` 후 `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 confirmed+approved+env valid PASS/exit 0(read 2회, P6I record), duplicate 기본 차단/exit 2, allow-repeat+reason 재실행 PASS/exit 0, allow-repeat 무reason exit 3, not-confirmed/not-approved gate exit 2, env invalid exit 3, 미존재 smoke id exit 3로 검증했고 모든 gate에서 source builder 미호출(KIS 무접촉)을 확인했다. 검증 중 실제 KIS/네트워크 호출은 0이었다(주입형 fake source·fake settings로만 테스트).
- 주요 구현: env preflight(`TRADING_MODE==kis_virtual`, `KIS_ENV==virtual`, `LIVE_AUTO_ENABLED==false`, `KIS_REAL_ORDER_ENABLED==false`, 필수 credential은 presence/count만 — 값 출력 금지); approval preflight(P6I `evaluate_kis_virtual_readiness`==READY, rejected/missing review면 차단); one-time guard(같은 smoke_result_id의 PASS가 manifest에 있으면 기본 재실행 차단, `--allow-repeat-readonly-smoke`+reason 있을 때만 허용, 매 실행 새 `KVX-` execution_id). runner는 env·confirm·approval·repeat 4중 gate를 모두 통과해야만 주입형 `build_source`를 호출하므로 gate 미충족 시 KIS 객체 생성·접촉이 전혀 없다. 내부적으로 P6J runner를 재사용해 positions+open_orders read-only만 호출하고, rate limit/auth/network/market closed/empty balance를 모두 secret-safe failure evidence로 기록한다. PASS는 P6J `build_recordable_smoke_result`로 mint해 P6I DB에 record하고 `p6i_record_id`를 남긴다. `KisVirtualExecutionResult`는 content-addressed `KVX-` ID·fingerprint self-check, order/signing/cash-order/oms/live/kis_real 플래그 Literal False, gate=contacted false·network 0, KIS 실패=contacted true·counts 0를 강제한다. append-only·idempotent secret-safe JSONL manifest와 operator-safe JSON/Markdown export는 raw/secret/order field를 `assert_portfolio_state_safe`로 차단하고 execution_id/smoke_result_id/p6j_attempt_id/p6i_record_id/status/reason_codes/safe counts/fingerprints만 포함한다.
- 실제 KIS 주문/hashkey/현금주문/OMS 호출 0, read-only 호출만 허용, `LIVE_AUTO_ENABLED=false`/`KIS_REAL_ORDER_ENABLED=false` 유지.
- 다음 단계: P7A KIS Virtual Order Boundary(가상 주문 시뮬레이션 경계)를 별도 브랜치에서 fail-closed로 검토한다. 그 전 실제 운영 실행은 본 CLI(`run_kis_virtual_readonly_once.py`)를 실 자격증명 환경에서 `--confirm-kis-virtual-readonly-smoke --record-to-db`로 1회 실행해 토큰/페이지네이션/요율 제한/휴장일 실제 응답을 safe evidence로 남기는 절차로 수행한다.
- 남은 위험: 실제 KIS 엔드포인트 호출은 본 단계에서도 수행하지 않았다(fake source·fake settings로만 검증). dedupe는 manifest 파일 기반이므로 manifest 경로가 일관돼야 one-time 보장이 유지된다(운영 시 고정 경로 필요). `_build_real_source`는 P6J→P6H read-only KISVirtualAdapter 래퍼(주문/hashkey 메서드 미사용)에 의존하며 실제 어댑터는 `kis_virtual` 설정에서만 생성된다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6J Actual KIS Virtual Read-Only Smoke (Approval-Gated) Handoff (2026-06-30)

- 현재 목표: P6I에 저장된 READY/APPROVED read-only evidence가 있을 때에 한해 실제 KIS virtual read-only smoke를 1회 수행하는 승인형 CLI·계약·runner를 구현한다. 실제 접촉은 `--confirm-kis-virtual-readonly-smoke` 플래그와 명시적 `smoke_result_id`의 operator APPROVED가 둘 다 충족될 때만 허용한다. 주문, hashkey/signing endpoint, 현금주문, OMS submit은 계속 금지하고, 실제 호출 결과는 safe counts/status/fingerprint만 저장하며 실패/예외/요율제한/인증실패/휴장일/빈잔고 응답도 secret-safe failure evidence로 기록한다.
- 변경 파일: `backend/portfolio/kis_virtual_actual_smoke_models.py`, `backend/portfolio/kis_virtual_actual_smoke_runner.py`, `backend/portfolio/kis_virtual_actual_smoke_contracts.py`, `backend/portfolio/kis_virtual_actual_smoke_manifest.py`, `backend/run_kis_virtual_actual_readonly_smoke.py`, `backend/portfolio/__init__.py`, `backend/tests/p6j_fixtures.py`, P6J 전용 테스트 5개, `project.md`.
- 검증 결과: P6J 전용 `36 passed`; 전체 pytest `1192 passed, 3 skipped, 12 warnings`(실패 0); `compileall backend -q` PASS; `git diff --check` PASS; 신규 migration 없음으로 Alembic head는 `011_kis_virtual_readonly_evidence` 유지(fresh SQLite `upgrade head`/`check` drift 없음); fresh SQLite `alembic upgrade head` 후 `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 confirmed+approved PASS/exit 0(read 2회, record-to-db로 P6I 신규 evidence 생성), not-confirmed/approval-not-granted gate exit 2(KIS 무접촉, source.reads=0, source builder 미호출), 미존재 smoke id exit 3로 검증했다. 검증 중 실제 KIS/네트워크 호출은 0이었다(주입형 fake source로만 테스트; 실제 KIS 네트워크 테스트는 기본 미수행).
- 주요 구현: `KisVirtualActualSmokeResult`(content-addressed `KVA-` ID·fingerprint self-check, order/signing/cash-order/oms/live/kis_real 플래그 Literal False, gate 실패는 contacted_kis=false·network_calls=0 강제, KIS 실패는 contacted_kis=true·counts 0). runner는 confirmed·approved 이중 게이트를 먼저 통과해야만 read-only source를 최대 1회(positions+open_orders) 호출하고, `KISRateLimitError→RATE_LIMITED`, `AuthenticationError→AUTH_FAILED`, `KISResponseError(휴장)→MARKET_CLOSED`/그외 `KIS_RESPONSE_ERROR`, `APIConnectionError→NETWORK_ERROR`, 빈잔고→`EMPTY_BALANCE`, 그외→`UNEXPECTED`로 분류해 모두 safe failure evidence로 기록한다. PASS는 P6H REAL `KisVirtualReadonlySmokeResult`로 mint해 P6I repository에 safe evidence로 record 가능(`--record-to-db`). contracts는 flag false·network 범위·환경 virtual·gate 일관성을 재검증하고 raw/secret/order-field(`assert_portfolio_state_safe`)를 차단하며, append-only·idempotent secret-safe JSONL manifest와 operator-safe JSON/Markdown export를 제공한다. CLI는 confirmed&approved일 때만 실제 source를 구성하므로 게이트 미충족 시 KIS 객체 생성·접촉이 전혀 없다.
- 다음 단계: P6K(또는 운영 절차)에서 실제 KIS virtual 자격증명 환경(`TRADING_MODE=kis_virtual`, `KIS_ENV=virtual`)에서 본 CLI를 `--confirm-kis-virtual-readonly-smoke`로 1회 실집행해 토큰 발급·페이지네이션·요율 제한·휴장일 응답을 점검하고 그 safe evidence를 P6I DB에 record한다(여전히 주문/hashkey/현금주문/OMS 금지). 그 다음 P7A KIS Virtual Order Boundary(가상 주문 시뮬레이션 경계)를 별도 브랜치에서 fail-closed로 검토한다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.
- 남은 위험: 실제 KIS 엔드포인트 호출은 본 단계에서도 수행하지 않았고(주입형 fake source로만 검증), 실 자격증명 환경의 토큰·페이지네이션·요율 제한·휴장일 실제 응답은 P6K 실집행에서 처음 관찰한다. `_build_real_source`는 P6H의 read-only KISVirtualAdapter 래퍼(주문/hashkey 메서드 미사용)에 의존하며, 실제 어댑터는 `kis_virtual` 설정에서만 생성된다. real smoke source 구성 실패(자격증명 부재)는 exit 3 fail-closed이다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6I KIS Virtual Read-Only Evidence Persistence / Operator Audit Handoff (2026-06-30)

- 현재 목표: P6H `KisVirtualReadonlySmokeResult`와 P5G `PortfolioStateSnapshot` 변환 증거를 append-only·idempotent DB(테이블 3개, migration 011)에 영속 저장하고, operator 승인/거부/조회/export 감사 체계를 fail-closed로 구현한다. 실제 KIS 주문, hashkey/signing endpoint, 현금주문, OMS submit, OpenRouter, Telegram 호출은 전부 금지하며, raw KIS/broker payload·account_no·token·app_secret·secret·hashkey·tr_id·broker_order_id는 저장/출력하지 않는다. smoke/read-only 증거만 저장하고, readiness READY가 아니거나 order/signing endpoint 호출·OMS submit·fingerprint mismatch·stale snapshot·rejected/누락 review가 있으면 fail-closed로 차단한다.
- 변경 파일: `backend/db/models/kis_virtual.py`, `backend/db/models/__init__.py`, `db/versions/011_kis_virtual_readonly_evidence.py`, `backend/portfolio/kis_virtual_evidence_models.py`, `backend/portfolio/kis_virtual_evidence_repository.py`, `backend/portfolio/kis_virtual_operator_review.py`, `backend/portfolio/kis_virtual_evidence_contracts.py`, `backend/portfolio/kis_virtual_evidence_export.py`, `backend/run_kis_virtual_readonly_evidence.py`, `backend/portfolio/__init__.py`, `backend/tests/conftest.py`(p6i_database fixture), `backend/tests/test_p6c_persistence_models.py`(010 migration 테스트를 head 대신 010 명시 타깃으로 고정), `backend/tests/p6i_fixtures.py`, P6I 전용 테스트 6개, `project.md`.
- 검증 결과: P6I 전용 `31 passed`; 전체 pytest `1156 passed, 3 skipped, 12 warnings`(실패 0); `compileall backend -q` PASS; `git diff --check` PASS; fresh SQLite `alembic upgrade head` → `011_kis_virtual_readonly_evidence`, `alembic check` drift 없음(autogenerate 기반으로 모델·migration 일치), `downgrade base` 정상; fresh SQLite `alembic upgrade head` 후 `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 record→status(MISSING_REVIEW/exit 2)→review APPROVED(exit 0)→status(READY/exit 0)→export(json/md, secret-safe)→review REJECTED(exit 1), 입력 누락·미존재 ID는 exit 3으로 검증했다. 검증 중 실제 KIS/네트워크/OMS/주문/hashkey 호출은 0이었다(외부 호출 없음).
- 주요 구현: migration 011로 `kis_virtual_readonly_smoke_runs`/`kis_virtual_portfolio_state_evidence`/`kis_virtual_operator_reviews` 3테이블 추가(order/signing/oms/live/kis_real 플래그는 DB CheckConstraint로 false 강제, status='PASS', 환경/금액 제약). content-addressed `KVE-`/`KVR-` 증거·리뷰 ID와 fingerprint self-check; 같은 `smoke_result_id` 동일 fingerprint는 idempotent, 다른 fingerprint는 fail-closed conflict; review는 append-only이며 operator/reason 필수; readiness는 rejected→REJECTED, approved 없음→MISSING_REVIEW, approved 있고 reject 없음→READY로 판정. contracts는 readiness PASS·order/signing/oms/live flag·fingerprint match·network 예상 범위(FIXTURE 0, REAL 1..16)·snapshot staleness·raw/secret/order-field(`assert_portfolio_state_safe`)를 모두 fail-closed로 검사하고, JSON/Markdown export는 secret/order-field-safe만 출력한다. CLI exit code는 0 success/approved/ready, 1 fail/rejected, 2 missing review, 3 invalid input/db, 4 unsafe secret/order/raw로 분리한다.
- 다음 단계: P6J에서 본 evidence/review 체계 위에서 실제 KIS virtual read-only smoke를 `--confirm-kis-virtual-readonly-smoke`로 1회 승인 실집행해 토큰 발급·페이지네이션·요율 제한·휴장일 응답을 점검하고(여전히 주문/hashkey/현금주문/OMS 금지), 그 다음 P7A KIS Virtual Order Boundary(가상 주문 시뮬레이션 경계)를 별도 브랜치에서 fail-closed로 검토한다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.
- 남은 위험: 영속 저장은 repository API와 unique/FK/CheckConstraint로 append-only를 강제하나 DB UPDATE/DELETE를 막는 전용 role/trigger는 아직 없다. SQLite는 `DateTime(timezone=True)`의 tz를 보존하지 않아 read 시 KST로 재부착하므로 KST 단일 타임존 가정에 의존한다(실제 PostgreSQL에서는 tz 보존). real smoke 경로의 실제 KIS 엔드포인트 호출은 P6J에서 처음 수행하며 현재는 주입형 fake source로만 검증했다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6H KIS Virtual Read-Only Smoke / Portfolio State Adapter Handoff (2026-06-30)

- 현재 목표: P6G `VirtualReadinessDecision`이 READY일 때에 한해, KIS virtual 계좌의 잔고/현금/미체결 read-only 조회 결과를 P5G `PortfolioStateSnapshot`으로 변환하는 어댑터 계약과 read-only smoke를 구현한다. 기본 경로는 fixture/mock 전용이고 네트워크 호출이 0이며, 실제 KIS virtual read 호출은 `--confirm-kis-virtual-readonly-smoke` 플래그가 있을 때만 발생한다. real smoke도 잔고/미체결 read 엔드포인트만 호출하고 safe counts/status/fingerprint만 출력하며, 주문/hashkey/현금주문 endpoint·OMS submit·raw payload·account_no/token/hashkey/tr_id 노출은 fail-closed로 차단한다.
- 변경 파일: `backend/portfolio/kis_virtual_state_models.py`, `backend/portfolio/kis_virtual_state_adapter.py`, `backend/portfolio/kis_virtual_readonly_smoke.py`, `backend/portfolio/kis_virtual_readonly_contracts.py`, `backend/portfolio/kis_virtual_readonly_manifest.py`, `backend/run_kis_virtual_readonly_smoke.py`, `backend/portfolio/__init__.py`, `backend/tests/p6h_fixtures.py`, `backend/tests/test_p6h_kis_virtual_state_models.py`, `backend/tests/test_p6h_kis_virtual_state_adapter.py`, `backend/tests/test_p6h_kis_virtual_readonly_smoke.py`, `backend/tests/test_p6h_kis_virtual_readonly_contracts.py`, `backend/tests/test_p6h_kis_virtual_readonly_manifest.py`, `backend/tests/test_p6h_run_kis_virtual_readonly_smoke_cli.py`, `project.md`.
- 검증 결과: P6H 전용 `42 passed`; 전체 pytest `1125 passed, 3 skipped, 12 warnings`(실패 0); `compileall backend -q` PASS; `git diff --check` PASS; 신규 migration 없음으로 Alembic head는 `010_paper_trading_ledger` 유지(fresh SQLite `upgrade head`/`current` PASS); fresh SQLite `alembic upgrade head` 후 `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI는 fixture PASS/exit 0, readiness 미충족 BLOCKED/exit 2(KIS 무접촉), schema/stale/invalid 등 FAIL/exit 1, readiness manifest 부재·미존재 READY·실계정 미구성 confirm은 exit 3으로 검증했고, 모든 경로에서 `network_calls`는 fixture 0/REAL은 read 횟수만, `oms_submit_attempted=false`, `order_endpoint_called=false`, `signing_endpoint_called=false`, `live_auto_enabled=false`, `kis_real_order_enabled=false`였다. 검증 중 실제 KIS/네트워크 호출은 수행하지 않았다(real 경로는 주입형 fake source로만 테스트).
- 주요 구현: redacted `KisVirtualReadout`(cash/positions/pending, `extra=forbid`, post-init `assert_portfolio_state_safe`)와 safe `KisVirtualReadonlySmokeResult`(content-addressed `KVS-` ID·fingerprint self-check, FIXTURE/REAL 모드, PASS/BLOCKED/FAIL); 어댑터는 readout를 P5G provider payload로 번역해 기존 검증된 `PortfolioStateBuilder`에 위임하므로 weight/freshness/cash/position/pending 불변식을 P5G와 동일하게 강제하고, raw payload·account_no/token/secret/hashkey/tr_id는 `assert_portfolio_state_safe`로, schema/stale/missing-cash/invalid-position/pending mismatch는 P6H reason taxonomy로 fail-closed 매핑; smoke 러너는 readiness READY를 선결 게이트로 두어 미충족 시 KIS에 접촉하지 않고 BLOCKED을 반환하며, REAL은 주입형 read-only source(주문/hashkey 메서드 미사용)만 호출해 safe counts/fingerprint를 산출(스냅샷·raw 미출력); append-only·idempotent secret-safe JSONL manifest와 operator용 JSON/Markdown export; readiness manifest를 읽어 read-only smoke를 수행하고 confirm 플래그로만 실 KIS read source를 구성하는 CLI.
- 다음 단계: P6I에서 read-only smoke/portfolio-state 증거를 append-only·idempotent DB에 영속 저장하고 operator 승인/감사·조회를 붙인 뒤, 그 위에서 KIS virtual read-only를 실제 `--confirm-kis-virtual-readonly-smoke`로 한 번 실집행해 토큰 캐시·페이지네이션·요율 제한 동작을 점검한다(여전히 주문/hashkey/현금주문은 금지). 그 다음에야 KIS virtual 주문 시뮬레이션 경계를 별도 브랜치에서 fail-closed로 검토한다.
- 남은 위험: real smoke는 잔고/미체결 read만 수행하고 sector/theme·시장가치·현금 가중치 같은 P5G 스냅샷 필드를 KIS에서 직접 얻지 못하므로 full `PortfolioStateSnapshot` 변환은 fixture 경로에서만 검증된다(REAL은 counts/fingerprint만). real 경로의 토큰 발급·페이지네이션·요율 제한·휴장일 응답은 주입형 fake source로만 테스트했고 실제 KIS virtual 엔드포인트로는 아직 호출하지 않았다. read-only 증거는 파일(JSONL/Markdown) 기반이고 DB 영속·동시 writer·retention은 아직 없다(P6I 대상). `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6G Paper Promotion Evidence Pack / KIS Virtual Readiness Gate Handoff (2026-06-30)

- 현재 목표: PASS인 P6F `PaperReplayBatch`(promotion PASS)만 입력으로 받아 multi-day replay 결과·session lineage·reconciliation/replay parity·risk guard/no-trade 통계·cost/slippage/drawdown/turnover 집계를 하나의 operator-review용 `PromotionEvidencePack`으로 묶고, KIS virtual 단계 진행 가능 여부를 fail-closed로 판정하는 `VirtualReadinessDecision`을 생성한다. READY는 KIS virtual provisioning을 "검토 가능"하다는 의미일 뿐 실제 KIS/가상계좌/OMS 호출이나 live flag를 열지 않으며, KRX/DART/KIS/OpenRouter/Telegram/OMS 네트워크 호출은 계속 금지한다.
- 변경 파일: `backend/paper_trading/promotion_evidence_models.py`, `backend/paper_trading/promotion_evidence_builder.py`, `backend/paper_trading/virtual_readiness_gate.py`, `backend/paper_trading/promotion_evidence_contracts.py`, `backend/paper_trading/promotion_evidence_manifest.py`, `backend/run_paper_promotion_evidence.py`, `backend/paper_trading/__init__.py`, `backend/tests/test_p6g_promotion_evidence_models.py`, `backend/tests/test_p6g_promotion_evidence_builder.py`, `backend/tests/test_p6g_virtual_readiness_gate.py`, `backend/tests/test_p6g_promotion_evidence_contracts.py`, `backend/tests/test_p6g_promotion_evidence_manifest.py`, `backend/tests/test_p6g_run_paper_promotion_evidence_cli.py`, `project.md`.
- 검증 결과: P6G 전용 `36 passed`; 전체 pytest `1083 passed, 3 skipped, 12 warnings`(실패 0). 직전 실행에서 P2/P3 migration 서브프로세스 테스트 10건(`test_p2_db_bootstrap.py`, `test_p3_operator_approval.py::test_005_migration_upgrade_downgrade_cycle`)이 테스트에 하드코딩된 `'.venv/Scripts/python.exe'` 슬래시 상대경로를 Windows `CreateProcess`가 거부(WinError 2)해 실패했는데(미변경 P6F 브랜치에서도 동일 재현된 기존 로컬 환경 이슈), 후속 커밋에서 해당 6개 호출을 `sys.executable`로 교체해 해소했다. Alembic은 fresh SQLite에서 `upgrade head` → `010_paper_trading_ledger`, `downgrade base`까지 직접 실행 PASS(신규 migration 없음, 010 유지); `compileall backend -q` PASS; `git diff --check` PASS; fresh SQLite `alembic upgrade head` 후 `backend/main.py --selfcheck` `SELFCHECK PASSED`. CLI `--review-warning`은 `REVIEW_REQUIRED`/exit 2, `--blocking-warning`은 `BLOCKED`/exit 1, 정상 PASS batch는 `READY`/exit 0, PASS batch 부재는 exit 3으로 검증했고 모든 경로에서 `network_calls=0`, `oms_submit_attempted=false`, `kis_virtual_call_attempted=false`, `live_auto_enabled=false`, `kis_real_order_enabled=false`였다. 검증 중 실제 KIS/OpenRouter/Telegram/OMS/가상계좌 호출은 수행하지 않았다.
- 주요 구현: frozen `PromotionEvidencePack`/`VirtualReadinessDecision`과 content-addressed `PEP-`/`PVR-` ID·output fingerprint self-check; PASS batch만 허용하고 reconciliation/replay/network/OMS/broker/live-flag 10개 evidence criterion을 재도출해 하나라도 불충족이면 pack 생성 자체를 fail-closed로 거부하는 builder; PASS·NO_TRADE day만 redacted lineage(`DayEvidenceRef`)로 보존하고 FAIL/SKIPPED day는 차단; REVIEW/BLOCKING severity를 가진 `EvidenceWarning`으로 미해결 경고를 각각 `REVIEW_REQUIRED`/`BLOCKED`로 매핑하고 BLOCKING이 REVIEW에 우선; READY일 때만 `kis_virtual_allowed=true`이고 next step은 항상 `KIS_VIRTUAL_PROVISIONING_REVIEW`; `assert_paper_ledger_safe` 재검증과 secret/raw/broker/account-field 금지를 거친 operator-safe JSON/Markdown export; pack_id 기준 append-only·idempotent JSONL evidence manifest; P6F replay batch manifest를 읽어 pack+readiness를 산출하고 readiness 상태별 exit code를 분리하는 네트워크 없는 fixture CLI.
- 다음 단계: P6H에서 본 evidence pack/readiness decision을 append-only·idempotent DB에 영속 저장하고 operator 승인/거부 감사·조회/export를 추가한 뒤, 그 위에서 비로소 실제 KIS 가상계좌 연결(provisioning, 토큰 발급, 가상 주문/체결 reconciliation)을 별도 브랜치에서 fail-closed로 연다. KIS virtual 호출을 여는 단계 전까지 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.
- 남은 위험: evidence pack은 P6F batch가 이미 통과시킨 정책 임계값을 재평가하지 않고 batch 안에 인코딩된 PASS 사실과 안전 플래그·lineage만 재검증하므로, 정책 임계값 자체의 적정성은 P6F policy 책임으로 남는다. warning은 현재 operator/CLI가 명시적으로 주입하는 입력이며 지표 기반 자동 경고 도출은 하지 않는다. evidence는 파일(JSONL/Markdown) 기반이고 DB 영속·동시 writer·retention은 아직 없다(P6H 대상). 실제 KIS 가상계좌·토큰·가상 주문은 전혀 접촉하지 않았으며 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6F Paper Trading Multi-Day Replay / Promotion Gate Handoff (2026-06-30)

- 현재 목표: P6E 하루 단위 fixture paper session을 여러 거래일에 반복 실행하고, TRADE/NO_TRADE/FAILURE day를 하나의 `PaperReplayBatch`로 묶어 P6B reconciliation, P6C replay parity, P6D 성과 지표와 drawdown/turnover/cost/slippage/risk block/no-trade 비율을 집계한 뒤 fail-closed promotion decision을 생성한다. PASS는 `PAPER_TRADING_ONLY` 증거일 뿐 KIS virtual/live 승격이나 주문 권한을 열지 않으며 실제 KRX/DART/KIS/OpenRouter/Telegram/OMS 호출은 계속 금지한다.
- 변경 파일: `.gitignore`, `backend/deterministic_ids.py`, `backend/data/universe_builder.py`, `backend/data/factor_engine.py`, `backend/ai/candidate_evidence_builder.py`, `backend/strategy/target_weight_builder.py`, `backend/ai/decision_bridge.py`, `backend/portfolio/state_builder.py`, `backend/trading/trade_intent_builder.py`, `backend/trading/candidate_order_preflight.py`, `backend/trading/paper_e2e_runner.py`, `backend/paper_trading/__init__.py`, `backend/paper_trading/replay_batch_models.py`, `backend/paper_trading/replay_batch_runner.py`, `backend/paper_trading/promotion_gate.py`, `backend/paper_trading/replay_batch_contracts.py`, `backend/paper_trading/replay_batch_manifest.py`, `backend/run_paper_replay_batch.py`, P5B/P5C/P5D/P5E/P5J deterministic regression tests, `backend/tests/p6f_fixtures.py`, P6F 전용 테스트 6개, `project.md`.
- 검증 결과: P6F 전용 `28 passed`; P5B~P6F 영향권 `336 passed`; 전체 pytest `1047 passed, 3 skipped, 12 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; `git diff --check` PASS; fresh SQLite Alembic `upgrade head` revision `010_paper_trading_ledger`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. CLI `TRADE → NO_TRADE → TRADE`는 promotion PASS/exit 0, `TRADE → FAILURE → SKIPPED`는 promotion FAIL/exit 1로 검증했고 두 경로 모두 `network_calls=0`, `oms_submit_attempted=false`, `live_auto_enabled=false`, `kis_real_order_enabled=false`였다.
- 주요 구현: content-addressed deterministic evidence ID를 P5B~P5I fixture chain에 적용해 동일 입력의 P5J manifest/lineage/preflight와 P6C paper session ID를 재현; P6F 전용 collector daily-price 및 portfolio timestamp rebasing으로 임의 fixture 거래일 지원; 실제 P6E orchestrator/P6C repository/P6D report engine을 사용하는 async multi-day runner; 정상 upstream 중단으로 취급되는 NO_TRADE day; failure day 이후 모든 후속 날짜 SKIPPED; compounded return, terminal daily drawdown, aggregate turnover, cost/slippage rate, risk block/no-trade 비율 계산; typed promotion policy와 `PAPER_TRADING_ONLY` PASS/FAIL decision; full lineage/reconciliation/replay fingerprint 계약; exact batch 재기록을 중복하지 않는 append-only secret/raw/broker/order-field-safe JSONL manifest; pass/failure exit code가 분리된 운영 CLI.
- 다음 단계: P6G Paper Promotion Evidence Persistence / Operator Review에서 replay batch와 promotion decision을 DB에 append-only·idempotent 저장하고, 충분한 거래일 수·전략별 attribution·operator 승인/거부 감사·조회/export를 추가한다. 그 증거가 누적되기 전에는 KIS virtual 또는 live 경계를 열지 않는다.
- 남은 위험: 날짜 rebasing은 고정 fixture의 날짜 필드만 옮기는 합성 replay라 실제 거래소 휴장일·corporate action·가격 경로를 반영하지 않는다. 각 거래일 session은 동일 starting cash로 독립 실행되므로 compounded return은 synthetic index이며 현금/포지션 carry-forward 포트폴리오가 아니다. drawdown은 P6D의 일별 terminal 값 기반으로 intraday maximum drawdown이 아니다. content-addressed ID는 동일 증거를 같은 ID로 수렴시키므로 별도의 실행 시도 감사 ID가 필요하면 P6G에서 분리해야 한다. P6E 최초 저장과 idempotent 재시도의 receipt fingerprint가 달라 batch audit line이 추가될 수 있고, 실제 PostgreSQL 동시 writer·장기간 대량 session은 검증하지 않았다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6E Paper Trading Day Session Orchestrator / Fixture Market Feed Handoff (2026-06-30)

- 현재 목표: 중단된 P6E 작업을 복구해 P5J PASS dry-run부터 P6A ledger/fill, P6B reconciliation, P6C persistence/replay, P6D daily report까지 한 번의 fixture-only paper session으로 연결하고, 단계별 lineage와 안전 증거를 secret-safe session manifest 및 CLI 결과로 남긴다. 모든 non-PASS 단계는 downstream을 fail-closed로 차단하며 실제 KRX/DART/KIS/OpenRouter/Telegram/OMS 호출과 OMS submit은 금지한다.
- 변경 파일: `.gitignore`, `backend/data/__init__.py`, `backend/data/fixture_providers.py`, `backend/data/no_trade_policy.py`, `backend/data/simulated_market_feed.py`, `backend/paper_trading/__init__.py`, `backend/paper_trading/persistence_repository.py`, `backend/paper_trading/session_orchestrator.py`, `backend/paper_trading/session_orchestrator_contracts.py`, `backend/paper_trading/session_orchestrator_manifest.py`, `backend/paper_trading/session_orchestrator_models.py`, `backend/run_paper_trading_day.py`, `backend/tests/test_p6e_fixture_market_data.py`, `backend/tests/test_p6e_run_paper_trading_day_cli.py`, `backend/tests/test_p6e_session_orchestrator.py`, `backend/tests/test_p6e_session_orchestrator_contracts.py`, `backend/tests/test_p6e_session_orchestrator_manifest.py`, `backend/tests/test_p6e_session_orchestrator_models.py`, `project.md`.
- 검증 결과: P6E 전용 `54 passed`; 전체 pytest `1018 passed, 3 skipped, 12 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; `git diff --check` PASS; fresh SQLite Alembic `upgrade head` revision `010_paper_trading_ledger`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS; `backend/run_paper_trading_day.py --date 2026-06-22 --strategy-id paper-e2e-v1 --p5j-run-id AUTO` fixture smoke에서 P5J/P6A/P6B/P6C/P6D 전 단계 PASS, `network_calls=0`, `oms_submit_attempted=false`. 검증 중 실제 외부 네트워크 호출과 OMS submit은 수행하지 않았다.
- 주요 구현: deterministic listed/financial/disclosure/OHLCV fixture provider와 `SimulatedMarketFeed`; 결측 fixture를 명시적으로 `NO_TRADE` 처리하는 policy; P5J run/date/strategy 및 market/preflight symbol/date/network lineage 검증; P6A~P6D ordered stage orchestration과 모든 WARN/FAIL/SKIPPED downstream 차단; P6C strict deterministic session-id/fingerprint idempotency 유지; SQLite `Numeric(30, 8)`의 최하위 1e-8 변환 오차만 허용하면서 material cash/position mismatch와 fingerprint 변조는 계속 차단; P6C replay와 P6D report 재검증 후 frozen P6E manifest 생성; append-only secret/broker/order-field-safe manifest 및 fixture CLI; 생성 manifest 디렉터리 ignore/cleanup.
- 다음 단계: P6F Durable Report Persistence / Multi-Session Daily Aggregation에서 P6D report와 P6E session manifest를 DB에 append-only·idempotent 저장하고, 동일 거래일의 여러 session을 strategy/symbol별로 중복 없이 집계하며 operator 조회/export와 retention 정책을 구현한다.
- 남은 위험: 전체 PASS fixture chain은 현재 상위 P5A~P5J fixture 기준일인 `2026-06-22`에 묶여 있어 임의 거래일은 stale/lineage gate에서 의도적으로 차단된다. 거래소 휴장일·corporate action·장중 mark/equity 시계열·다종목 동시 체결·실제 PostgreSQL numeric/동시 writer는 검증하지 않았다. idempotent DB 재실행은 행 중복을 막지만 JSONL report/orchestrator manifest는 재실행 증거를 추가 기록할 수 있어 P6F에서 manifest-level dedupe 정책이 필요하다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6D Paper Trading Daily Report / Performance Analytics Handoff (2026-06-29)

- 현재 목표: P6C에 영속 저장된 PASS paper session을 DB에서 복원하고 deterministic session replay를 다시 통과시킨 뒤, 시작/종료 현금·포지션 평가액·realized/unrealized/net PnL·total return·terminal drawdown·turnover·비용·fill/cancel/expire·risk guard block count를 계산한 secret-safe 일별 보고서와 append-only manifest를 생성한다. 실제 OMS/KIS/OpenRouter/Telegram 호출은 계속 금지한다.
- 변경 파일: `backend/paper_trading/report_models.py`, `backend/paper_trading/performance_metrics.py`, `backend/paper_trading/report_contracts.py`, `backend/paper_trading/report_engine.py`, `backend/paper_trading/report_manifest.py`, `backend/paper_trading/__init__.py`, `backend/tests/conftest.py`, `backend/tests/test_p6d_report_models.py`, `backend/tests/test_p6d_performance_metrics.py`, `backend/tests/test_p6d_report_engine.py`, `backend/tests/test_p6d_report_contracts.py`, `backend/tests/test_p6d_report_manifest.py`, `project.md`.
- 검증 결과: P6D 전용 `24 passed`; P6A/P6B/P6C/P6D 영향권 `111 passed`; 전체 pytest `964 passed, 3 skipped, 12 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; `git diff --check` PASS; fresh SQLite Alembic `upgrade head` revision `010_paper_trading_ledger`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. 검증 중 실제 KIS/OpenRouter/Telegram/OMS 네트워크 호출과 OMS submit은 수행하지 않았다.
- 주요 구현: frozen `PaperPerformanceMetrics`/`PaperDailyReport`; `net_pnl / starting_equity` total return과 `gross filled notional / starting_equity` turnover; 시작·종료 equity 두 점 기반 terminal drawdown; 수수료·거래세·슬리피지 및 gross-before-cost PnL reconciliation; quantity 기준 fill ratio와 order-count 기준 cancel/expire ratio; persisted order reason 기반 risk guard block count; P6B reconciliation PASS와 P6C ledger/PnL/reconciliation 3중 replay fingerprint parity를 선행 강제하는 async report engine; deterministic report ID/output fingerprint; append-only secret/raw/broker-id-safe JSONL report manifest; `network_calls=0`, `oms_submit_attempted=false` 강제.
- 다음 단계: P6E Durable Report Persistence / Multi-Session Daily Aggregation에서 P6D report를 DB에 append-only 저장하고, 동일 거래일의 여러 paper session을 중복 없이 집계하며, strategy/symbol별 attribution·operator 조회/export CLI·retention 정책을 구현한다.
- 남은 위험: P6C에는 장중 mark/equity 시계열이 없어서 현재 drawdown은 시작·종료 두 점의 terminal drawdown이며 intraday maximum drawdown이 아니다. preflight에서 차단되어 paper order가 생성되지 않은 risk guard attempt는 P6C ledger에 없으므로 현재 block count는 persisted order reason에 존재하는 차단 코드만 집계한다. report는 session 단위이고 multi-session 일별 aggregation과 DB persistence가 없으며, 실제 PostgreSQL 대량 조회·실제 KIS 가상계좌·corporate action은 검증하지 않았다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6C Durable Paper Ledger Persistence / Session Replay Handoff (2026-06-29)

- 현재 목표: P6A `PaperLedgerSnapshot`/`PaperPnLSnapshot`과 P6B PASS reconciliation을 관계형 DB에 append-only·idempotent 세션 증거로 저장하고, 프로세스/engine 재시작 후 DB에서 복원한 order/fill/cash/position event를 deterministic replay하여 ledger/PnL/reconciliation fingerprint parity를 검증한다. 실제 OMS/KIS/OpenRouter/Telegram 호출과 broker/account identifier 저장은 계속 금지한다.
- 변경 파일: `backend/db/models/paper.py`, `backend/db/models/__init__.py`, `backend/db/__init__.py`, `db/versions/010_paper_trading_ledger.py`, `backend/paper_trading/persistence_models.py`, `backend/paper_trading/persistence_contracts.py`, `backend/paper_trading/persistence_repository.py`, `backend/paper_trading/session_replay.py`, `backend/paper_trading/session_manifest.py`, `backend/paper_trading/__init__.py`, `backend/tests/conftest.py`, `backend/tests/test_p6c_persistence_models.py`, `backend/tests/test_p6c_persistence_repository.py`, `backend/tests/test_p6c_session_replay.py`, `backend/tests/test_p6c_persistence_contracts.py`, `backend/tests/test_p6c_session_manifest.py`, `project.md`.
- 검증 결과: P6C 전용 `26 passed`; P6A/P6B/P6C 영향권 `87 passed`; 전체 pytest `940 passed, 3 skipped, 12 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; `git diff --check` PASS; migration 010 upgrade/downgrade cycle PASS; fresh SQLite Alembic `upgrade head` revision `010_paper_trading_ledger`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. 검증 중 실제 KIS/OpenRouter/Telegram/OMS 네트워크 호출과 OMS submit은 수행하지 않았다.
- 주요 구현: `paper_sessions`, `paper_orders`, `simulated_fills`, `paper_cash_ledger`, `paper_position_ledger`, `paper_reconciliation_runs` 6개 테이블과 revision 010; deterministic `paper_session_id`; P6A/P6B schema·lineage·fingerprint 재검증 후에만 저장하는 repository; 동일 입력 재시도 시 행을 추가하지 않는 idempotent receipt; order/fill/cash/position/reconciliation 행별 fingerprint 및 payload-column parity 검증; duplicate fill/orphan/overfill/invalid transition/negative balance와 DB payload 변조 fail-closed; SQLite engine 재시작 후 ledger/PnL/reconciliation 3중 fingerprint parity를 확인하는 session replay; append-only secret/raw/broker-id-safe JSONL manifest; `network_calls=0`, `oms_submit_attempted=false` 강제.
- 다음 단계: P6D Paper Session Lifecycle / Daily Performance Attribution에서 session open/close 상태, 거래일 단위 성과·비용·turnover attribution, multi-session aggregation, retention/archival 정책과 operator 조회 CLI를 추가하되 실제 broker 경계는 계속 닫는다.
- 남은 위험: 현재 append-only는 repository API와 unique/FK/check constraint로 강제하며 DB UPDATE/DELETE를 막는 전용 role/trigger는 아직 없다. 동일 세션의 동시 writer race는 unique constraint로 차단되지만 PostgreSQL 다중 worker에서 충돌을 정상 idempotent receipt로 전환하는 advisory lock/transaction retry는 별도 검증이 필요하다. 실제 PostgreSQL restart·backup/restore session replay, 다종목 동시 체결, corporate action과 정정 주문은 수행하지 않았으며 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6B Paper Ledger Reconciliation / Invariant Audit Handoff (2026-06-29)

- 현재 목표: P6A `PaperLedgerSnapshot`과 `PaperPnLSnapshot`을 입력으로 받아 order/fill/cash/position/cost/PnL 정합성을 fail-closed로 감사하고, 같은 입력의 deterministic replay가 동일 ledger/PnL fingerprint를 생성하는지 검증한다. 실제 OMS/KIS/OpenRouter/Telegram 호출과 broker/account identifier 사용은 계속 금지한다.
- 변경 파일: `backend/paper_trading/__init__.py`, `backend/paper_trading/ledger_models.py`, `backend/paper_trading/ledger_engine.py`, `backend/paper_trading/reconciliation_models.py`, `backend/paper_trading/invariant_checks.py`, `backend/paper_trading/reconciliation_engine.py`, `backend/paper_trading/replay_audit.py`, `backend/paper_trading/reconciliation_manifest.py`, `backend/tests/conftest.py`, `backend/tests/test_p6b_reconciliation_models.py`, `backend/tests/test_p6b_invariant_checks.py`, `backend/tests/test_p6b_reconciliation_engine.py`, `backend/tests/test_p6b_replay_audit.py`, `backend/tests/test_p6b_reconciliation_manifest.py`, `project.md`.
- 검증 결과: P6B 전용 `31 passed`; P6A/P6B 영향권 `61 passed`; 전체 pytest `914 passed, 3 skipped, 9 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; fresh SQLite Alembic `upgrade head` revision `009_database_restore_events`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. 검증 중 실제 KIS/OpenRouter/Telegram/OMS 네트워크 호출과 OMS submit은 수행하지 않았다.
- 주요 구현: typed invariant finding/audit/reconciliation/replay 계약; orphan fill, overfill, duplicate fill ID, fill sequence/ID 불일치, invalid order aggregate/status transition, negative cash/position, cash-position-cost-realized/unrealized PnL 불일치, source/output fingerprint 변조를 fail-closed로 탐지; opening position을 포함한 재무 상태 재구성; order/fill event로 ledger와 PnL을 재생하고 source/replay fingerprint parity를 검증; append-only secret/raw/broker-id-safe reconciliation manifest; `network_calls=0`, `oms_submit_attempted=false`, broker identifier 부재 강제.
- 다음 단계: P6C Durable Paper Ledger Persistence / Session Replay에서 현재 in-memory order/fill event와 reconciliation evidence를 append-only DB에 저장하고, 재시작·중복 delivery·동시 worker 환경에서 idempotent replay와 session/day 단위 reconciliation을 검증한다.
- 남은 위험: 현재 감사 대상과 manifest는 프로세스 메모리/로컬 JSON 기반이며 DB transaction, crash recovery, multi-worker locking이 없다. replay ordering은 P6A deterministic timestamp/sequence 계약에 의존하며 corporate action, 정정 주문, 장중 다종목 동시 이벤트는 아직 모델링하지 않았다. 실제 KIS 가상계좌나 live broker 데이터와의 reconciliation은 수행하지 않았고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.

## P6A Paper Trading Ledger / Simulated Fill Engine Handoff (2026-06-29)

- 현재 목표: P5J PASS `PaperE2EManifest`와 P5I redacted preflight evidence만 입력으로 받아 실제 OMS/KIS 제출 없이 paper order ledger와 deterministic simulated fill을 생성한다. 부분체결·완전체결·취소·만료, 모의 수수료·거래세·슬리피지, 체결 후 현금·포지션·realized/unrealized PnL을 fixture/mock 기반으로 검증한다.
- 변경 파일: `backend/paper_trading/__init__.py`, `backend/paper_trading/ledger_models.py`, `backend/paper_trading/ledger_engine.py`, `backend/paper_trading/fill_engine.py`, `backend/paper_trading/cost_model.py`, `backend/paper_trading/pnl_engine.py`, `backend/paper_trading/ledger_manifest.py`, `backend/tests/test_p6a_ledger_models.py`, `backend/tests/test_p6a_fill_engine.py`, `backend/tests/test_p6a_cost_model.py`, `backend/tests/test_p6a_pnl_engine.py`, `backend/tests/test_p6a_ledger_manifest.py`, `backend/tests/conftest.py`, `backend/trading/paper_e2e_models.py`, `backend/trading/paper_e2e_runner.py`, `project.md`.
- 검증 결과: P6A 전용 `30 passed`; P5J/P6A 영향권 `54 passed`; 전체 pytest `883 passed, 3 skipped, 9 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; fresh SQLite Alembic `upgrade head` revision `009_database_restore_events`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. 실제 KIS/OpenRouter/Telegram/OMS 네트워크 호출과 OMS submit은 수행하지 않았다.
- 주요 구현: P5J/P5I/summary fingerprint를 재검증하는 `PaperLedgerEngine`; `paper_order_id`와 `simulated_fill_id`만 사용하는 paper-only ID 경계; CREATED→ACTIVE→PARTIALLY_FILLED→FILLED 및 CANCELLED/EXPIRED 상태 전이; fixture 가용수량 기반 deterministic partial fill; BUY/SELL 불리한 방향의 configurable slippage, commission, sell transaction tax; 체결별 현금·평균원가·포지션·realized PnL 갱신; mark-to-market unrealized/net/gross-before-cost PnL snapshot; append-only secret/raw/broker-id-safe ledger manifest; `network_calls=0`, `oms_submit_attempted=false`, broker/account identifier 부재 강제.
- 다음 단계: P6B Durable Paper Ledger Persistence / Replay & Reconciliation에서 현재 in-memory ledger를 append-only DB event/manifest로 저장하고, 재시작 후 deterministic replay, 중복 fill 방지, paper session reconciliation과 일별 성과 attribution을 검증한다.
- 남은 위험: 현재 ledger는 프로세스 메모리 기반이며 재시작 persistence와 동시 worker locking이 없다. 비용률은 검증용 configurable simulation 기본값으로 실제 증권사 요율·시장별 세제와 자동 동기화되지 않는다. 단일 P5J 후보 중심 fixture이며 다종목 동시 체결, 호가잔량·장중 가격경로, corporate action, 정정 주문은 아직 모델링하지 않았다. 실제 KIS 가상계좌나 live broker 식별자는 생성·저장하지 않았다.

## P5J Paper Trading End-to-End Dry Run Handoff (2026-06-29)

- 현재 목표: 기존 P5A Collector Contract부터 P5I Candidate Order/Risk Guard Preflight까지를 fixture/mock 기반 `dry_run`으로 한 바퀴 연결하고, 단계별 상태·입출력 지문·전체 lineage 지문을 secret/order-field-safe manifest로 남긴다. Approval Gate와 OMS submit은 호출하지 않으며 실제 KRX/DART/KIS/OpenRouter/Telegram/OMS 네트워크 호출을 수행하지 않는다.
- 변경 파일: `backend/trading/paper_e2e_models.py`, `backend/trading/paper_e2e_runner.py`, `backend/trading/paper_e2e_contracts.py`, `backend/trading/paper_e2e_manifest.py`, `backend/tests/test_p5j_paper_e2e_models.py`, `backend/tests/test_p5j_paper_e2e_runner.py`, `backend/tests/test_p5j_paper_e2e_contracts.py`, `backend/tests/test_p5j_paper_e2e_manifest.py`, `project.md`.
- 검증 결과: P5J 전용 `24 passed`; 전체 pytest `853 passed, 3 skipped, 9 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; `git diff --check` PASS; fresh SQLite Alembic `upgrade head` revision `009_database_restore_events`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. 검증 중 실제 외부 네트워크 호출과 OMS 제출은 수행하지 않았다.
- 주요 구현: `PaperE2ERunner`, `PaperE2ERunRequest`, `PaperE2EManifest`, `PaperE2EStepEvidence`, `PaperE2ELineage`, `PaperE2ESafetyEvidence`, `RedactedPreflightSummary`; P5A~P5I 기존 builder/contract 직접 재사용; 단계별 `network_calls=0` 및 PASS-only downstream gate; WARN/FAIL/예외 발생 시 미실행 downstream을 명시적 BLOCKED로 기록; P5I 내부 quantity/price를 외부 결과에 노출하지 않는 redacted summary; Approval Gate `DRY_RUN_BLOCKED`, `approval_gate_called=false`, `oms_submit_attempted=false`; append-only JSON manifest export와 lineage/output fingerprint 재검증; `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false` 고정 evidence.
- 다음 단계: P6A Paper Trading Ledger / Simulated Fill Engine에서 P5J PASS manifest만 입력으로 받아 모의 주문 원장, deterministic simulated fill, 수수료·세금·슬리피지, 부분체결·취소·만료 상태 전이를 구현하되 실제 OMS/KIS 제출 경계는 계속 닫는다.
- 남은 위험: 현재 체인은 고정 fixture와 deterministic mock AI decision에 기반하며 실제 KRX/DART 시세, KIS 가상계좌, OpenRouter/GLM, Telegram을 호출하지 않았다. P5I CandidateOrderBuilder 내부 계산은 redacted evidence로만 확인하며 체결 원장·시장 미시구조·부분체결·비용 모델은 P6A에서 별도 검증해야 한다. P5J manifest는 로컬 JSON export 계약이며 DB persistence/retention 정책은 아직 확정되지 않았다.

## P5I Candidate Order Builder Integration / Risk Guard Preflight Handoff (2026-06-25)

- 현재 목표: P5H PASS `TradeIntentSnapshot`만 기존 P3 `CandidateOrderBuilder` 내부 경계로 전달하고, 생성된 후보 주문을 OMS로 제출하지 않은 채 `RiskGuard` PASS/WARN/FAIL preflight evidence로 봉인한다. 실제 OMS 제출, KIS 호출, OpenRouter/Telegram 호출은 수행하지 않는다.
- 변경 파일: `backend/trading/candidate_order_preflight_models.py`, `backend/trading/candidate_order_preflight.py`, `backend/trading/candidate_order_preflight_manifest.py`, `backend/tests/conftest.py`, `backend/tests/test_p5i_candidate_order_preflight_models.py`, `backend/tests/test_p5i_candidate_order_preflight_builder.py`, `backend/tests/test_p5i_candidate_order_preflight_manifest.py`, `project.md`.
- 검증 결과: P5I 전용 `10 passed`; P5H/P5I + CandidateOrderBuilder/RiskGuard 영향권 `60 passed`; 전체 pytest `829 passed, 3 skipped, 9 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; `git diff --check` PASS; fresh SQLite Alembic `upgrade head` revision `009_database_restore_events`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. 검증 중 실제 KIS/OpenRouter/Telegram/OMS 네트워크 호출은 수행하지 않았다.
- 주요 구현: `CandidateOrderPreflightMarketInput`, `CandidateOrderPreflightEvidence`, `CandidateOrderPreflightSnapshot`, `CandidateOrderPreflightManifest`, `CandidateOrderPreflightPolicy`; P5H lineage와 P5E/P5F/P5G linkage 재검증; `TradeIntentDelta`를 내부 `AIDecisionPayload`/`TradingPipelineContext`로 변환; `CandidateOrderBuilder` output을 내부에서만 사용해 `RiskGuardInput`으로 전달; RiskGuard FAIL은 전 모드 차단, WARN은 `live_auto` 차단, dry_run WARN은 review-required 상태로 보존; manifest/evidence에는 quantity, price, order_value, broker/client id, raw broker/KIS payload를 저장하지 않는 redacted evidence만 기록; `oms_submit_attempted=false` 고정.
- 다음 단계: P5J Paper Trading End-to-End Dry Run에서 P5A~P5I 체인을 실제 네트워크 없이 paper/dry-run fixture로 한 바퀴 연결하고, CandidateOrder/RiskGuard 이후에도 Approval/OMS 제출이 열리지 않는지 확인한다.
- 남은 위험: P5I는 CandidateOrderBuilder와 RiskGuard를 fixture/mock 입력으로 연결했으며 실제 시장가/호가, KIS read-only account, real-time pending order, broker submission은 수행하지 않았다. CandidateOrderBuilder 내부에서는 quantity/price가 계산되지만 P5I evidence에는 저장하지 않는다. 실제 주문 경로로 확장하기 전 P5J/P6에서 approval gate, OMS idempotency, reconciler freshness, live gate를 다시 fail-closed로 묶어야 한다.

## P5H Trade Intent Delta Builder / Candidate Order Intent Boundary Handoff (2026-06-25)

- 현재 목표: P5E `PortfolioTargetSnapshot`, P5F `AIDecisionBridgeResult`, P5G `PortfolioStateSnapshot`이 모두 PASS일 때만 주문 전 단계의 `TradeIntentDelta` evidence를 만든다. 이 단계는 실제 주문 수량, 주문가, broker identifier를 만들지 않고 OMS/KIS/OpenRouter/Telegram 네트워크 호출도 하지 않는다.
- 변경 파일: `backend/trading/trade_intent_models.py`, `backend/trading/trade_intent_builder.py`, `backend/trading/trade_intent_contracts.py`, `backend/trading/trade_intent_manifest.py`, `backend/tests/conftest.py`, `backend/tests/test_p5h_trade_intent_models.py`, `backend/tests/test_p5h_trade_intent_builder.py`, `backend/tests/test_p5h_trade_intent_contracts.py`, `backend/tests/test_p5h_trade_intent_manifest.py`, `project.md`.
- 검증 결과: P5H 전용 `13 passed`; P5E/P5F/P5G/P5H 영향권 `66 passed`; 전체 pytest `819 passed, 3 skipped, 9 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; `git diff --check` PASS; fresh SQLite Alembic `upgrade head` revision `009_database_restore_events`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. 검증 중 실제 KIS/OpenRouter/Telegram/OMS 네트워크 호출은 수행하지 않았다.
- 주요 구현: `TradeIntentDelta`, `TradeIntentSnapshot`, `TradeIntentManifest`, `TradeIntentLineage`, `TradeIntentPolicy`, `TradeIntentReasonCode`, `TradeIntentSideHint`; `target_weight - current_weight` 기반 `weight_delta` 계산; `BUY/SELL/REDUCE/EXIT/HOLD` side hint; `max_notional_hint`, `cash_impact_hint`; P5G portfolio-state compatibility gate 재사용으로 pending conflict, cash shortfall, exposure breach, daily usage, lineage mismatch, upstream network_calls>0 fail-closed; Candidate Order Builder 전단 `assert_trade_intent_ready_for_candidate_order_builder` 계약; append-only secret/order-field-safe manifest.
- 다음 단계: P5I Candidate Order Builder Integration / Risk Guard Preflight에서 P5H PASS trade intent만 기존 P3 Candidate Order Builder와 연결하되, 주문 수량/가격 산출 직전 Risk Guard, Approval Gate, OMS 전단 fail-closed 체인을 유지한다.
- 남은 위험: P5H는 fixture/mock 기반 delta evidence만 생성하며 실제 KIS read-only portfolio state와 real-time pending order 상태는 사용하지 않았다. `max_notional_hint`는 주문 한도가 아니라 다음 단계 preflight용 보수적 힌트이며, 실제 수량·호가·tick size·liquidity cap은 P5I/P6 Risk Guard에서 다시 검증해야 한다. Trade intent manifest는 로컬 JSON evidence이고 DB persistence/retention 정책은 아직 없다.

## P5G Portfolio State Contract / Current Holdings & Cash Boundary Handoff (2026-06-25)

- 현재 목표: P5F까지 생성된 target-weight alignment가 실제 주문 수량으로 넘어가기 전에, 현재 보유·현금·pending order·daily usage·sector/theme exposure를 read-only `PortfolioStateSnapshot` 계약으로 검증한다. 이 단계는 실제 KIS 계좌 조회, OMS 주문, OpenRouter/GLM, Telegram 호출을 하지 않고 fixture/mock provider만 사용한다.
- 변경 파일: `backend/portfolio/__init__.py`, `backend/portfolio/models.py`, `backend/portfolio/fixture_loader.py`, `backend/portfolio/state_builder.py`, `backend/portfolio/state_contracts.py`, `backend/portfolio/state_manifest.py`, `tests/fixtures/portfolio/portfolio_state_pass.json`, `tests/fixtures/portfolio/portfolio_state_invalid.json`, `backend/tests/test_p5g_portfolio_models.py`, `backend/tests/test_p5g_portfolio_state_builder.py`, `backend/tests/test_p5g_portfolio_state_contracts.py`, `backend/tests/test_p5g_portfolio_manifest.py`, `project.md`.
- 검증 결과: P5G 전용 `19 passed`; P5E/P5F/P5G 영향권 `53 passed`; 전체 pytest `806 passed, 3 skipped, 9 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; `git diff --check` PASS; fresh SQLite Alembic `upgrade head` revision `009_database_restore_events`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. 검증 중 실제 KIS/OpenRouter/Telegram/OMS 네트워크 호출은 수행하지 않았다.
- 주요 구현: `PortfolioStateSnapshot`, `CashSnapshot`, `PositionSnapshot`, `PendingOrderSnapshot`, `ExposureSnapshot`, `DailyUsageSnapshot`, `PortfolioStateManifest`, `PortfolioStateReasonCode`; fixture 기반 `PortfolioStateProviderResult`/`FixturePortfolioStateProvider`; stale/missing/mismatch/negative cash/invalid position/pending conflict/daily usage/exposure/network_calls>0 fail-closed; `held_shares`와 `remaining_shares`만 사용하고 executable order field(`quantity`, `order_price`, `broker_order_id`, `account_no`, `hashkey`, `tr_id`)와 raw broker/KIS/account/secret-like field를 차단; P5E `PortfolioTargetSnapshot`과 P5F bridge result에 대한 별도 portfolio-state compatibility gate; append-only secret/order-field-safe manifest.
- 다음 단계: P5H Candidate Order Intent Boundary에서 P5G portfolio state gate를 통과한 target/AI decision만 대상으로 하되, 여전히 실제 주문을 열지 않고 주문 후보와 OMS 전단 계약을 안전하게 연결한다.
- 남은 위험: 현재 portfolio state는 fixture/mock provider 기반이며 실제 KIS read-only account smoke는 수행하지 않았다. 실계좌 조회를 붙일 때는 계좌번호·토큰·raw broker payload 저장 금지, fresh reconciliation 선행, pending order와 현금 가용성의 장중 stale 정책을 별도로 검증해야 한다. DB persistence/retention 정책은 아직 JSON manifest 수준이다.

## P5F AI Decision Bridge / Target Weight Alignment Gate Handoff (2026-06-23)

- 현재 목표: P5E `PortfolioTargetSnapshot`과 `TargetWeightDecisionEvidence`를 기존 AI Decision Validator 앞단에 연결하는 bridge를 구현한다. 이 단계는 OpenRouter/GLM 호출, 주문 생성, OMS/KIS/Telegram 호출을 하지 않으며 mock AI decision JSON이 P5E target-weight evidence 범위 안에 있는지만 검증한다.
- 변경 파일: `backend/ai/__init__.py`, `backend/ai/decision_bridge_models.py`, `backend/ai/decision_bridge.py`, `backend/ai/decision_bridge_manifest.py`, `backend/tests/p5f_fixtures.py`, `backend/tests/test_p5f_decision_bridge_models.py`, `backend/tests/test_p5f_decision_bridge.py`, `backend/tests/test_p5f_decision_bridge_validator.py`, `backend/tests/test_p5f_decision_bridge_manifest.py`, `project.md`.
- 검증 결과: P5F 전용 `26 passed`; P5D/P5E/P5F 및 AI validator 영향권 `78 passed`; 전체 pytest `787 passed, 3 skipped, 9 warnings`; `compileall backend qwen_orchestrator.py harness_models.py -q` PASS; `git diff --check` PASS; fresh SQLite Alembic `upgrade head` revision `009_database_restore_events`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`, `OPENROUTER_MODEL=z-ai/glm-5.2` 유지.
- 주요 구현: `AIDecisionInputPacket`, `AIDecisionInputItem`, `TargetWeightBoundedDecision`, `AIDecisionBridgeResult`, `AIDecisionBridgeReasonCode`; PASS `PortfolioTargetSnapshot` only gate; CRISIS/WARN/FAIL/network_calls>0/lineage mismatch fail-closed; symbol, strategy_id, target_weight maximum, allowed reason_codes alignment 검증; executable trade fields(`quantity`, `order_qty`, `order_price`, `limit_price`, `market_order`, `broker_order_id`, `account_no`, `hashkey`, `tr_id`) 차단; raw Qwen/GLM/OpenRouter response와 secret-like key 차단; 기존 `AIDecisionValidator` rejection을 bridge FAIL로 전파; append-only secret/order-field-safe bridge manifest.
- 다음 단계: P5G Portfolio State Contract / Current Holdings & Cash Boundary에서 현재 보유, 현금, 기존 sector/theme exposure, pending orders를 안전한 read-only snapshot으로 정의하고 P5E/P5F target alignment에 연결한다.
- 남은 위험: P5F는 mock AI decision JSON만 검증하며 실제 GLM/OpenRouter structured output smoke는 수행하지 않았다. bridge manifest는 로컬 JSON evidence이고 DB persistence/retention 정책은 아직 없다. P5G 전까지 target_weight는 현재 보유 포지션과 현금 잔고를 직접 반영하지 않는다.

## P5E Strategy Selection / Portfolio Target Weight Contract Handoff (2026-06-23)

- 현재 목표: P5D `CandidateEvidencePacket` 중 PASS 상태만 입력으로 받아 전략별 후보와 목표 비중 evidence를 생성한다. 이 단계는 주문 수량, 주문가, broker order identifier를 만들지 않으며 OMS/KIS/OpenRouter/Telegram 네트워크 호출도 하지 않는다.
- 변경 파일: `backend/strategy/__init__.py`, `backend/strategy/target_weight_models.py`, `backend/strategy/target_weight_builder.py`, `backend/strategy/target_weight_manifest.py`, `backend/tests/test_p5e_target_weight_builder.py`, `backend/tests/test_p5e_target_weight_manifest.py`, `project.md`.
- 검증 결과: P5E 전용 `8 passed`; P5B/P5C/P5D/P5E 및 AI validator 영향권 `55 passed`; 전체 pytest `761 passed, 3 skipped, 9 warnings`; `compileall backend qwen_orchestrator.py harness_models.py` PASS; fresh SQLite Alembic `upgrade head` revision `009_database_restore_events`, `alembic check` drift 없음; fresh SQLite `backend/main.py --selfcheck` PASS. 로컬 기본 `.env` PostgreSQL selfcheck는 현재 PC의 `quant_user` 인증 실패로 막혔으며, P5E 검증은 명시적 SQLite `DATABASE_URL` override로 수행했다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false` 유지.
- 주요 구현: `StrategyPolicy`, `SizingConstraint`, `TargetWeightProposal`, `TargetWeightDecisionEvidence`, `PortfolioTargetSnapshot`, `PortfolioTargetManifest`, `AllocationReasonCode`; PASS candidate evidence-only gate; CRISIS regime, WARN/FAIL packet, lineage mismatch, upstream network_calls>0 fail-closed; rank/score 기반 target_weight 계산; regime gross exposure, 최소 현금, 종목별 최대비중, 유동성 cap, sector/theme concentration cap 반영; append-only secret/raw/order-field-safe manifest.
- 다음 단계: P5F 또는 P6 전 단계에서 Qwen/GLM decision output과 P5E target_weight evidence를 연결하되, 여전히 AI Decision Validator, Risk Guard, Approval Gate, OMS 전단 fail-closed 체인을 유지해야 한다.
- 남은 위험: sector/theme는 현재 P5D evidence의 `universe_member.market`와 risk tag 기반 fallback으로 제한된다. production sector/theme taxonomy와 현재 보유 포지션/현금/기존 sector exposure 반영은 별도 portfolio state contract에서 보강해야 한다. P5E 산출물은 로컬 JSON manifest이며 DB persistence/retention 정책은 아직 없다.

## P5D Qwen Candidate Evidence Builder Handoff (2026-06-23)

- 현재 목표: P5C `FactorSnapshot`과 `MarketRegimeSnapshot`을 입력으로 받아 Qwen 판단용 안전한 `CandidateEvidencePacket`과 종목별 `QwenDecisionInput`을 생성한다. 이 단계는 주문을 생성하지 않으며 PASS universe, PASS factor snapshot, non-CRISIS market regime에서만 reason_code/evidence 기반 JSON을 만든다.
- 변경 파일: `backend/ai/__init__.py`, `backend/ai/candidate_evidence_models.py`, `backend/ai/candidate_evidence_builder.py`, `backend/ai/candidate_evidence_manifest.py`, `backend/tests/test_p5d_candidate_evidence_builder.py`, `backend/tests/test_p5d_candidate_evidence_manifest.py`, `project.md`.
- 검증 결과: P5D 전용 `8 passed`; P5A/P5B/P5C/P5D 및 AI validator/Qwen/candidate 영향 범위 `162 passed`; 전체 pytest `753 passed, 3 skipped, 9 warnings`; `compileall`, `git diff --check` PASS. fresh SQLite revision `009_database_restore_events`, Alembic drift 없음, `backend/main.py --selfcheck` PASS. P5D fixture 경로는 candidate evidence manifest `network_calls=0`을 유지하며 실제 KRX/DART/KIS/OpenRouter/Telegram 네트워크를 호출하지 않는다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`는 변경하지 않았다.
- 주요 구현: `CandidateEvidencePacket`, `CandidateEvidenceItem`, `QwenDecisionInput`, `CandidateEvidenceManifest`, `LineageFingerprint`, `MarketRegimeContext`; P5C factor reason을 AI Decision Validator registry reason/risk/invalidate code로 매핑; factor rank 기반 후보 선정; universe/factor/packet lineage fingerprint 포함; CRISIS regime 및 universe/factor WARN·FAIL 차단; raw collector/Qwen response와 secret-like key 차단; append-only secret-safe candidate evidence manifest.
- 다음 단계: P5E에서 Qwen 판단 결과를 직접 주문으로 연결하지 않고 Strategy Selection / Portfolio Target Weight Contract로 넘기는 목표 비중 계약을 만든다. 후보 evidence와 Qwen decision은 계속 AI Decision Validator, Risk Guard, Operator/Live Gate, OMS 전단 fail-closed 체인을 통과해야 한다.
- 남은 위험: reason-code mapping은 현재 factor baseline과 AI schema registry의 최소 교집합이며 production taxonomy calibration이 필요하다. risk_notes는 universe/factor evidence로 증명 가능한 보수적 코드만 사용하며 portfolio cash/position 한도 판단은 P5E/P6 risk 단계로 남긴다. QwenDecisionInput은 실제 OpenRouter 호출과 연결하지 않았고 fixture/mock JSON 계약만 검증했다. candidate evidence manifest는 로컬 JSON이고 DB persistence/retention은 아직 없다.

## OpenRouter Model Default Update (2026-06-23)

- 현재 목표: OpenRouter 기본 AI 모델을 기존 Qwen 계열에서 GLM-5.2로 전환한다. 공식 OpenRouter 모델 페이지 기준 model id는 `z-ai/glm-5.2`이며, GLM 5.2는 Z.ai의 reasoning model로 1M-token context window와 long-horizon agent workflow 용도를 지원한다고 확인했다.
- 변경 파일: `.env.example`, `backend/config.py`, `backend/tests/test_p3_qwen_runtime_adapter.py`, `qwen_orchestrator.py`, `tests/test_orchestrator.py`, `docs/antigravity_qwen_harness_orchestration_prompts_v1.md`, `docs/qwen_harness_build_prompt_v1.md`, `docs/quant_ai_trading_runtime_environment_design_v1.md`, `project.md`.
- 검증 결과: 진행 중. 기본 설정과 하네스 pin을 `z-ai/glm-5.2`로 변경했으며 실제 OpenRouter 네트워크 호출은 수행하지 않는다.
- 다음 단계: 관련 단위 테스트와 selfcheck를 실행하고 검증 결과를 갱신한다.
- 남은 위험: 기존 Python 모듈명과 런타임 adapter 이름은 `qwen_*` 호환성을 유지한다. 실제 GLM-5.2의 structured output/json_schema 지원, rate limit, 가격, latency는 유효한 OpenRouter key로 별도 승인된 read-only smoke에서 확인해야 한다.

## OpenRouter Model Default Update Verification (2026-06-23)

- 현재 목표: OpenRouter 기본 AI 모델과 하네스 pin을 Qwen 계열 대신 GLM-5.2로 전환한 상태를 검증한다.
- 변경 파일: `.env.example`, `backend/config.py`, `backend/tests/test_p3_qwen_runtime_adapter.py`, `qwen_orchestrator.py`, `tests/test_orchestrator.py`, `QWEN.md`, `docs/antigravity_qwen_harness_orchestration_prompts_v1.md`, `docs/qwen_harness_build_prompt_v1.md`, `docs/quant_ai_trading_runtime_environment_design_v1.md`, `project.md`.
- 검증 결과: targeted GLM/P5D 영향권 `31 passed`; `compileall backend qwen_orchestrator.py harness_models.py` PASS; `git diff --check` PASS; 예전 Qwen 기본 model slug와 Qwen 환경 기본값 잔존 없음. 실제 OpenRouter 네트워크 호출은 수행하지 않았다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false` 유지.
- 다음 단계: 실제 GLM-5.2 structured output/json_schema 동작, latency, rate limit은 유효한 OpenRouter key로 별도 승인된 read-only smoke에서 확인한다.
- 남은 위험: 기존 Python 모듈명과 adapter 이름은 `qwen_*` 호환성을 유지한다. 명칭까지 GLM으로 리브랜딩하려면 별도 브랜치에서 폭넓은 import/문서 리네임과 회귀 검증이 필요하다.

## P5C Factor Engine + Market Regime Handoff (2026-06-23)

- 현재 목표: P5B `UniverseSnapshot` 중 PASS universe만 입력으로 받아 fixture/mock 기반 value, momentum, quality, low_volatility, liquidity, trading_value_flow factor snapshot과 market regime snapshot을 생성하고, Qwen 후보 생성 전 factor PASS gate를 fail-closed로 고정한다.
- 변경 파일: `backend/data/__init__.py`, `backend/data/factor_models.py`, `backend/data/factor_engine.py`, `backend/data/factor_contracts.py`, `backend/data/factor_manifest.py`, `backend/tests/test_p5c_factor_models.py`, `backend/tests/test_p5c_factor_engine.py`, `backend/tests/test_p5c_factor_contracts.py`, `backend/tests/test_p5c_factor_manifest.py`, `project.md`.
- 검증 결과: P5C 전용 `17 passed`; P5A/P5B/P5C 및 AI validator/Qwen/candidate 영향 범위 `154 passed`; 전체 pytest `745 passed, 3 skipped, 9 warnings`; `compileall`, `git diff --check` PASS. fresh SQLite revision `009_database_restore_events`, Alembic drift 없음, `backend/main.py --selfcheck` PASS. P5C fixture 경로는 factor manifest `network_calls=0`을 유지하며 실제 KRX/DART/KIS/Telegram 네트워크를 호출하지 않는다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`는 변경하지 않았다.
- 주요 구현: `FactorSnapshot`, `FactorScore`, `MarketRegimeSnapshot`, `CandidateFactorEvidence`, `FactorBuildManifest`, `FactorPolicy`; 표준 `FactorReasonCode`와 human-readable reason description; PASS universe-only factor calculation; stale/missing/abnormal price·volume·trading value·financial·market-regime input 차단; deterministic output fingerprint와 universe lineage fingerprint; append-only secret-safe factor manifest; Qwen 후보 evidence payload 및 live 모드 CRISIS regime 차단 gate.
- 다음 단계: P5D에서 factor snapshot의 candidate evidence를 Qwen 판단 입력 계약으로 확장하고, Qwen이 직접 주문하지 못하도록 reason_code/evidence 기반 후보 설명과 downstream validator 연결을 고정한다. 실제 KRX/DART adapter와 real-data smoke는 별도 승인 전까지 계속 제외한다.
- 남은 위험: value factor는 fixture용 `market_cap` 입력에 의존하며 shares outstanding/float-adjusted market cap 공식 수집기는 아직 없다. 수급 factor는 fixture `foreign_net_buy`/`institution_net_buy` 최소 계약만 검증하며 production investor-flow taxonomy가 아니다. market regime은 KOSPI-like index/MA/breadth/volatility mock 입력 기반의 baseline이며 선물 확인 신호와 거래소 캘린더는 후속 과제다. factor manifest는 로컬 JSON이고 DB persistence/retention은 아직 없다.

## P5B Universe Builder + Data Quality Deepening Handoff (2026-06-22)

- 현재 목표: P5A `NormalizedCollectorResult` 네 종(listed stock, daily price, DART disclosure, financial statement)을 fixture/mock 경계 안에서 결합해 투자 가능 `UniverseSnapshot`을 만들고, 상폐·비활성·거래정지·관리종목·필수 가격 결측·stale·거래대금 부족·공시 위험·재무 결측을 후보 생성 전에 표준 reason code로 차단한다.
- 변경 파일: `backend/data/__init__.py`, `backend/data/universe_models.py`, `backend/data/universe_builder.py`, `backend/data/universe_contracts.py`, `backend/data/universe_manifest.py`, `backend/tests/test_p5b_universe_models.py`, `backend/tests/test_p5b_universe_builder.py`, `backend/tests/test_p5b_universe_quality_gates.py`, `backend/tests/test_p5b_universe_manifest.py`, `project.md`.
- 검증 결과: P5B 전용 `17 passed`; P5A collector, Data Quality, Factor/Qwen/candidate 경계 포함 영향 범위 `109 passed`; 전체 pytest `728 passed, 3 skipped, 9 warnings`; `compileall`, `git diff --check` PASS. fresh SQLite revision `009_database_restore_events`, Alembic drift 없음, `backend/main.py --selfcheck` PASS. 수동 fixture 결합은 universe `PASS`, included `005930`, excluded `000660`, manifest `network_calls=0`을 확인했다. 실제 KRX/DART/KIS/Telegram 네트워크는 호출하지 않았고 실거래 플래그도 변경하지 않았다.
- 주요 구현: `UniverseSnapshot`, `UniverseMember`, `UniversePolicy`, `UniverseBuildManifest`; 표준 `UniverseReasonCode`와 사람이 읽을 수 있는 exclusion reason; deterministic output SHA-256과 네 collector lineage fingerprint; policy exclusion을 보존하는 PASS snapshot; source-wide stale/schema/status/empty 오류 또는 포함 종목 0건의 전체 FAIL; input warning의 universe WARN 승격; append-only secret-safe JSON manifest; factor row filtering과 factor/Qwen PASS universe 및 included-symbol 검증 경계.
- 다음 단계: P5C에서 PASS universe만 입력으로 받는 factor snapshot 계산·랭킹·candidate selection 계약을 강화하고, universe snapshot ID/fingerprint를 factor 및 Qwen lineage에 필수로 연결한다. 실제 KRX/DART adapter와 real-data smoke는 여전히 별도 승인 단계로 유지한다.
- 남은 위험: 기본 거래대금 기준과 blocked disclosure tag 집합은 최소 안전 정책이며 운영 캘리브레이션이 필요하다. stale 판정은 P5A batch target date에 의존하고 KRX 영업일 캘린더와 아직 결합되지 않았다. 재무 필수 필드는 assets/liabilities/equity의 존재만 확인하며 보고서 최신성·단위·연결/별도 기준은 후속 과제다. universe manifest는 로컬 JSON이고 DB persistence/retention은 아직 없다.

## P5A Data Collector Contract Handoff (2026-06-22)

- 현재 목표: 실제 KRX/DART API ingestion을 열기 전에 fixture/mock 기반 collector 계약, 정규화 스키마, deterministic replay, secret-safe manifest, downstream fail-closed boundary를 고정한다. 자동 테스트와 기본 CLI 경로에서는 외부 API를 호출하지 않으며 real smoke는 `--real-smoke --confirm-real-data-smoke`의 이중 확인 없이는 실행되지 않는다.
- 변경 파일: `.gitignore`, `backend/config.py`, `backend/data/collector_manifest.py`, `backend/data/collector_contracts.py`, `backend/data/collectors/`, `backend/data/schemas/`, `backend/manage_collectors.py`, `backend/tests/test_p5a_*.py`, `tests/fixtures/collectors/`, `project.md`.
- 검증 결과: P5A 전용 `30 passed`; 기존 P2 collector/config/Data Quality 영향 범위 포함 `70 passed`; 전체 pytest `711 passed, 3 skipped, 9 warnings`; `compileall`, `git diff --check` PASS. fresh SQLite revision `009_database_restore_events`, Alembic drift 없음, `backend/main.py --selfcheck` PASS. 수동 `krx-listed` fixture CLI는 `PASS`, 2 records, `network_calls=0`; 확인 없는 real smoke는 exit `2`, `network_calls=0`으로 차단되었다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`는 변경하지 않았다.
- 주요 구현: `CollectorName/Mode/Status`와 typed collector errors; timezone-aware·extra-forbid Pydantic records; 6자리 종목코드 정규화와 OHLC/재무 검증; 민감 필드 fixture 거부; deterministic input/output SHA-256; stale trade-date `WARN` 표시; DART report-name risk tag mapping; KRX/DART fixture/mock collectors; real endpoint가 의도적으로 연결되지 않은 confirmed smoke scaffold; append-only JSON manifest; universe/factor-engine 진입 전 PASS/non-empty/fresh/schema/warning 정책 검증; 안전한 CLI exit code 0/1/2/3/4.
- 다음 단계: P5B에서 공식 출처와 응답 스키마를 별도로 검증한 KRX read-only adapter를 이 계약 뒤에 연결하고, fixture/replay parity와 명시적 real-data smoke를 추가한다. DART 실제 adapter는 같은 경계를 재사용하는 후속 단계로 분리한다. 실거래 플래그는 계속 잠근다.
- 남은 위험: 실제 KRX/DART endpoint·인증·pagination·rate-limit semantics는 P5A에서 의도적으로 구현하지 않았다. stale 판정은 현재 CLI `--date`가 제공된 KRX daily batch를 기준으로 하며 거래소 영업일 캘린더 결합은 후속 작업이다. risk tag keyword mapping과 sample fixture 범위는 최소 계약 증거이며 production taxonomy가 아니다. manifest는 로컬 append-only JSON 증거이고 DB persistence/retention 정책은 아직 없다.

## P4C Backup / Restore Evidence & Service Supervisor Drill Handoff (2026-06-22)

- 현재 목표: 실제 거래 기능을 열지 않고 SQLite/PostgreSQL 백업의 무결성·격리 복구 증거를 생성하며, DB 복구 후 fresh authoritative reconciliation과 인증된 latch reset 전에는 주문을 금지하고, 서비스 재시작 및 alert worker 실행 정책을 반복 가능한 offline drill과 배포 템플릿으로 고정한다.
- 변경 파일: `README.md`, `backend/db/models/system.py`, `backend/db/models/__init__.py`, `backend/db/__init__.py`, `db/versions/009_database_restore_events.py`, `backend/execution/reconciliation_evidence.py`, `backend/operations/backup_restore.py`, `backend/operations/recovery_guard.py`, `backend/operations/service_supervisor_drill.py`, `backend/operations/__init__.py`, `backend/manage_backup_restore.py`, `backend/run_service_supervisor_drill.py`, `backend/tests/test_p4c_backup_restore.py`, `backend/tests/test_p4c_service_supervisor_drill.py`, `deploy/systemd/`, `deploy/windows/quant-alert-worker-task.xml.example`, `docs/backup_restore_supervisor_runbook_v1.md`, `project.md`.
- 검증 결과: P4C 전용 `8 passed`; reconciliation/live gate/P4A/P4B 영향 범위 `57 passed` 후 전체 pytest `681 passed, 3 skipped, 9 warnings`; `compileall`, `git diff --check` PASS. fresh SQLite에서 revision `009_database_restore_events`, `alembic check` drift 없음, restore event 초기 0건, `backend/main.py --selfcheck` PASS. 임시 SQLite 운영 CLI에서 backup integrity와 isolated restore parity PASS, SHA-256 증거 생성, pending alert outbox 행의 복구 보존 확인, `network_calls=0`, `order_api_calls=0`, restore marker 기록 후 `fresh_reconciliation_required=true` 및 durable `emergency_stop=TRIPPED`를 확인했다. Offline supervisor CLI는 4 scenarios PASS, service manager/network/order API actions 모두 0건이다.
- 주요 구현: append-only `database_restore_events`와 revision 009; restore 시각보다 뒤의 real/live-auto authoritative zero-mismatch `CLEAN` checkpoint만 인정하는 gate; restore marker와 durable emergency-stop trip의 단일 DB transaction; 증거·backup 기존 파일 overwrite 금지와 SHA-256 재검증; SQLite native backup/integrity/temp restore parity; PostgreSQL custom `pg_dump`/random temp DB `pg_restore` parity; one-shot 60초 alert worker, overlap 금지, trading-day on-failure restart를 명시한 systemd/Windows 템플릿과 offline restart drill.
- 다음 단계: 승인된 quiescent PostgreSQL 환경의 backup/restore 및 실제 서비스 관리자 설치·재시작 검증은 운영 증거 backlog로 유지하고, 기본 개발 순서는 `P5A Data Collector Contract`로 진행한다. PostgreSQL 다중 alert worker용 claim/lease 또는 `SKIP LOCKED`는 다중 worker 배포 전 별도 운영 과제로 남긴다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`는 계속 유지한다.
- 남은 위험: 실제 PostgreSQL dump/restore와 실제 서비스 관리자 설치·재시작은 이번 작업에서 수행하지 않았다. 실제 Telegram smoke와 token-in-URL 인프라 로깅 검토도 여전히 별도 승인 사항이다. PostgreSQL alert worker 다중 인스턴스는 아직 동일 alert 동시 선택 가능성이 있어 현재 템플릿은 단일 one-shot worker와 overlap 금지를 전제로 한다. 백업 source snapshot과 dump parity를 보장하려면 모든 DB writer를 중지한 quiescent maintenance window가 필요하다.

## P4B Telegram Alert Delivery & Alert Outbox Handoff (2026-06-20)

- 현재 목표: 실거래 기능을 열지 않고 safety latch, operator approval, reconciliation, OMS, live-auto gate의 운영 이벤트를 DB outbox에 영속화하고, 명시적으로 확인된 경우에만 Telegram으로 전달한다.
- 변경 파일: `.env.example`, `backend/config.py`, `backend/db/models/system.py`, `backend/db/models/__init__.py`, `backend/db/__init__.py`, `db/versions/008_alert_outbox.py`, `backend/alerts/`, `backend/manage_alerts.py`, `backend/risk/safety_latch.py`, `backend/trading/approval_gate.py`, `backend/execution/reconciler.py`, `backend/execution/oms.py`, `backend/trading/live_auto_gate.py`, `backend/trading/pipeline.py`, `backend/main.py`, `backend/tests/test_p4b_*.py`.
- 검증 결과: P4B 전용 `26 passed`; P4A/P3 영향 범위 `173 passed`; 전체 pytest `673 passed, 3 skipped`; `compileall`, `git diff --check` PASS. fresh SQLite revision `008_alert_outbox`, Alembic drift 없음, outbox 초기 행 0건, `backend/main.py --selfcheck` PASS, `manage_alerts.py --send-test --json`은 `dry_run=true`, `network_calls=0` PASS.
- 주요 구현: `AlertOutbox`와 revision 008; secret-safe `AlertPayload`; dedupe와 retry/backoff를 갖춘 outbox service/one-shot worker; fake-first Telegram transport; `enabled + credentials + --confirm-real-telegram` 없이는 real network를 거부하는 CLI; CRITICAL FAILED alert 또는 alert DB 조회 실패 시 live 주문 직전 pipeline/OMS 차단; safety/approval/reconciler/OMS/live gate 이벤트 연동; selfcheck는 outbox와 설정만 검사하고 Telegram을 호출하지 않는다.
- 다음 단계: 운영자가 별도로 승인한 환경에서만 실제 Telegram smoke를 1회 수행하고, alert worker 서비스 감독·주기 실행·모니터링 정책을 확정한다. `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`는 유지한다.
- 남은 위험: 실제 Telegram 전달은 이번 작업에서 실행하지 않았다. Telegram Bot API의 token-in-path 특성 때문에 transport 구간에서 httpx/httpcore 내부 로그를 억제했지만, 운영 reverse proxy·EDR·네트워크 장비의 URL 로깅 정책도 별도 점검해야 한다. PostgreSQL 다중 worker에서 동일 alert를 동시에 선택하지 않도록 claim/lease 또는 `SKIP LOCKED`를 추가하는 작업은 후속 과제다.

## P4A Durable Runtime Safety Latch Handoff (2026-06-20)

- 현재 목표: P3-12의 process-local stop 상태를 보완하는 DB 영속 `kill_switch`/`emergency_stop` 래치를 구현하고, 상태 조회 실패까지 주문 차단으로 처리한다.
- 변경 파일: `.env.example`, `backend/config.py`, `backend/db/models/system.py`, `backend/risk/safety_latch.py`, `backend/risk/kill_switch.py`, `backend/manage_safety_latches.py`, `backend/main.py`, `backend/run_trading_day.py`, `backend/trading/live_auto_gate.py`, `backend/trading/pipeline.py`, `backend/execution/oms.py`, `backend/tests/test_p4a_durable_safety_latch.py`, `db/versions/007_safety_latches.py`.
- 검증 결과: 영향 범위 `80 passed`와 설정 경계조건 `22 passed`; P3-08B 마스킹 회귀 추가 후 전체 pytest `647 passed, 3 skipped`; `compileall`과 `git diff --check` PASS. fresh SQLite에서 revision `007_safety_latches`, Alembic drift 없음, 두 초기 행 `NORMAL`, `backend/main.py --selfcheck`와 관리 CLI status/reset PASS.
- 주요 구현: revision 007이 두 래치 행을 seed하며 누락/비정상 상태/DB 오류는 모두 fail-closed 처리한다. trip/reset과 `AuditLog`는 같은 DB transaction에서 처리한다. reset은 `SAFETY_CONTROL_TOKEN_SHA256`와 일회성 `SAFETY_CONTROL_TOKEN` 검증으로 만든 인증 컨텍스트, operator, reason이 모두 있어야 한다. pipeline과 OMS는 durable check 실패 시 OMS 생성/브로커 호출 전에 차단한다.
- 다음 단계: P4B alert delivery는 별도 작업으로 진행하되 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`를 유지한다.
- 남은 위험: DB 단일 장애 시 의도적으로 거래가 전부 차단된다. 운영 배포 전 control token의 외부 secret 주입/회전, CLI OS 접근 통제, PostgreSQL 다중 인스턴스 동시 trip/reset 검증이 필요하다.

## P3-12 Production Safety Drill Handoff (2026-06-20)

- 현재 목표: 실전 기능을 열지 않고 kill switch, emergency stop, 운영자 승인/거절, reconciler mismatch, release manifest 누락, real-order boundary의 정지 계약을 반복 실행 가능한 offline drill과 운영 runbook으로 검증한다. GitHub 작업 이슈는 `arty1976/trading-program#12`이다.
- 변경 파일: `README.md`, `backend/operations/__init__.py`, `backend/operations/safety_drill.py`, `backend/risk/kill_switch.py`, `backend/run_kis_readonly_smoke.py`, `backend/run_safety_drill.py`, `backend/tests/test_kill_switch.py`, `backend/tests/test_p3_safety_drill.py`, `docs/production_safety_runbook_v1.md`, `project.md`.
- 검증 결과: P3-12/kill switch 전용 `20 passed`; safety gate·approval·reconciler·run-trading 영향 범위 `88 passed`; 전체 pytest `641 passed, 3 skipped`; offline CLI `7 scenarios PASS`, `release_authorized=false`, network/order calls `0`; read-only smoke 무확인 실행 exit `2`; `compileall`, `git diff --check`, fresh SQLite revision `006` upgrade와 `backend/main.py --selfcheck` PASS.
- 주요 구현: 외부 I/O가 없는 `ProductionSafetyDrill`; 순수 JSON/텍스트 CLI; 항상 false인 release authorization; real read-only smoke 명시적 확인 CLI와 unsafe flag 거부; kill-switch reset의 operator/reason 필수화와 감사 이벤트; stop 사유 마스킹; 증거 수집·승인 리허설·mismatch·manifest·halt·rollback 절차 문서화.
- 다음 단계: durable runtime safety latch, 인증된 emergency control, alert delivery, backup/restore evidence, service supervisor drill을 별도 승인 과제로 구현한 뒤 runbook의 production blocker를 해소한다.
- 남은 위험: kill switch와 emergency-stop state는 아직 process-local이므로 재시작 시 latch가 유지되지 않는다. 실제 KIS real read-only smoke, 알림 전달, 백업 복구, 서비스 재시작 훈련은 수행하지 않았다. real 주문 capability는 없고 `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`가 유지된다.

## P3-11 Live Broker Boundary Handoff (2026-06-20)

- 현재 목표: 실전 주문을 활성화하지 않고 KIS real 계정의 조회 capability를 reconciliation/read-only smoke 용도로만 분리하며, OMS의 real 주문 결합을 구조적으로 차단한다. GitHub 작업 이슈는 `arty1976/trading-program#10`이다.
- 변경 파일: `.env.example`, `README.md`, `backend/config.py`, `backend/execution/__init__.py`, `backend/execution/broker_adapter.py`, `backend/execution/kis_adapter.py`, `backend/execution/oms.py`, `backend/main.py`, `backend/tests/test_p3_live_broker_boundary.py`, `backend/tests/test_p3_oms_lifecycle.py`, `conftest.py`, `docs/kis_real_adapter_boundary_v1.md`, `project.md`.
- 검증 결과: P3-11 전용 `14 passed`; config/main/KIS/OMS/reconciler/live gate 영향 범위 `145 passed`; 전체 pytest `628 passed, 3 skipped`; `compileall`, `git diff --check`, fresh SQLite revision `006` upgrade와 `backend/main.py --selfcheck` PASS.
- 주요 구현: broker environment/purpose/capability 계약; `KISRealReadOnlyAdapter`; real 주문·hashkey 네트워크 전 차단; reconciliation/read-only smoke 전용 factory; runtime reconciler-only wiring; 비민감 smoke count 결과; `KIS_REAL_READ_ONLY_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false` 기본값과 real order 설정 거부; OMS capability misbinding 차단.
- 공식 추적성: `koreainvestment/open-trading-api` `main` 커밋 `33e0e1e65cd1c8c8b639531483ec0b327087bab1`을 2026-06-20 GitHub API로 확인했다. balance `TTTC/VTTC8434R`, same-day orders `TTTC/VTTC0081R`, cash order `TTTC/VTTC0011U·0012U`와 공식 경로를 문서화하고 virtual adapter 계약도 정렬했다.
- 다음 단계: P3-12 Production Runbook / Kill Switch Drill에서 실제 read-only smoke 실행 절차, 알림, 백업·복구, checkpoint 모니터링, 장애 훈련과 운영 승인 체크리스트를 확정한다.
- 남은 위험: 실제 KIS 계정 및 API에는 이번 작업에서 접속하지 않았으므로 운영 read-only smoke는 미실행이다. 실전 배포 직전 공식 API 포털에서 endpoint/TR ID/필드/호출 제한을 다시 확인해야 한다. real 주문 capability는 존재하지 않고 `LIVE_AUTO_ENABLED=false`도 유지된다.

## P3-10 Reconciler Health Persistence Handoff (2026-06-19)

- 현재 목표: 실제 브로커 reconciliation 결과를 DB에 영속 증거로 남기고, P3-09 Live Auto Release Gate가 최신 authoritative checkpoint의 clean 여부와 freshness를 검증하도록 연결한다. GitHub 작업 이슈는 `arty1976/trading-program#8`이다.
- 변경 파일: `.env.example`, `backend/config.py`, `backend/db/__init__.py`, `backend/db/models/__init__.py`, `backend/db/models/system.py`, `backend/execution/reconciler.py`, `backend/execution/reconciliation_evidence.py`, `backend/trading/live_auto_gate.py`, `backend/tests/test_p3_live_auto_gate.py`, `backend/tests/test_p3_reconciliation_evidence.py`, `db/versions/006_reconciliation_checkpoints.py`, `project.md`.
- 검증 결과: P3-10/P3-09 전용 `36 passed`; reconciler/OMS/operator approval 영향 범위 `80 passed`; 전체 pytest `614 passed, 3 skipped`; `compileall`, `git diff --check`, fresh SQLite `alembic upgrade head`, `alembic check`, `backend/main.py --selfcheck` PASS.
- 주요 구현: `reconciliation_checkpoints` append-only evidence 테이블과 `006` migration; live_auto 점검 시작 전 `RUNNING` 선커밋; 결과를 `CLEAN/MISMATCH/ERROR`로 종결; simulated/non-authoritative 기록 배제; 최신 기록 우선; 미래 timestamp, 만료, stale, mismatch count, 저장 실패를 모두 fail-closed 처리; 기본 freshness `300s`.
- 다음 단계: P3-11에서 live broker adapter boundary와 실제 계정 조회/주문 경계를 독립적으로 리뷰하고, P3-12에서 production runbook, checkpoint 모니터링, kill switch drill을 확정한다.
- 남은 위험: checkpoint retention/archival 정책은 아직 없고 운영 중 레코드가 누적된다. 실제 KIS real adapter와 live OMS 제출 경로는 계속 차단되어 있어 이 변경만으로 실주문은 활성화되지 않는다. `LIVE_AUTO_ENABLED=false` 기본값도 유지된다.

## P3-09 Live Auto Release Gate Handoff (2026-06-19)

- 현재 목표: `live_auto`를 활성화하는 대신 OMS 직전의 최종 Release Gate를 구현해 모든 명시적 안전 조건이 PASS일 때만 진행하도록 fail-closed 계약을 고정한다. 정본 GitHub 이슈는 `arty1976/trading-program#6`이며 잘못 생성된 `urbanbus_onprem_solution#40`은 수정하지 않았다.
- 변경 파일: `.env.example`, `backend/config.py`, `backend/trading/live_auto_release_manifest.py`, `backend/trading/live_auto_gate.py`, `backend/trading/pipeline.py`, `backend/tests/test_p3_live_auto_gate.py`, `backend/tests/test_p3_operator_approval.py`.
- 검증 결과: P3-09 전용 테스트 `26 passed`; P3 승인·KIS·OMS·quality/risk 영향 범위 `107 passed`; 전체 pytest `604 passed, 3 skipped`; `compileall`, `git diff --check`, SQLite Alembic drift 검사와 `backend/main.py --selfcheck` PASS.
- 주요 구현: `LIVE_AUTO_ENABLED=false` 기본 유지; timezone-aware release manifest loader; 누락·invalid·expired·revoked manifest 차단; strategy/symbol/order·일일 한도 검증; Data Quality·AI·Risk WARN/FAIL 차단; runtime kill/emergency 상태 미확인 또는 triggered 차단; broker real-ready 검증; unresolved approval·reconciler 상태 차단; gate BLOCKED/ERROR 시 OMS 호출 0회; simulated mode 호환과 live_approval 수동 승인 유지; 안전 필드만 포함한 audit event.
- 다음 단계: 별도 영속 reconciler health/checkpoint 모델을 구현하고 실제 real broker adapter를 만들기 전까지 기본 reconciler checker는 항상 mismatch로 처리해 `live_auto` PASS를 운영 환경에서 허용하지 않는다.
- 남은 위험: 현재 OMS와 KIS adapter는 live mode 자체를 계속 차단하며 실주문은 활성화되지 않는다. 실제 release manifest는 `state/` ignore 대상이고 커밋하지 않는다. 운영 release authority, manifest 서명·무결성, persisted reconciliation freshness, 일일 한도 reset 정책은 후속 승인 과제다.

## P3-08B Operator Approval CLI & Config Handoff (2026-06-19)

- 현재 목표: `operator_approvals`의 PENDING 요청을 운영자가 CLI로 조회·승인·거절하고, 승인 polling·최대 대기·기본 TTL을 환경 설정으로 제어한다.
- 변경 파일: `.env.example`, `backend/config.py`, `backend/trading/approval_gate.py`, `backend/manage_approvals.py`, `backend/tests/test_p3_operator_approval_cli.py`, `backend/tests/test_p3_oms_lifecycle.py`.
- 검증 결과: 최초 구현 시 CLI 전용 `13 passed`, 영향 범위 `55 passed`. 2026-06-20 재검증에서 CLI·승인·설정 범위 `42 passed`, 전체 `647 passed, 3 skipped`, `compileall`, `git diff --check`, direct CLI `--help` PASS.
- 주요 구현: `--list-pending`, `--approve`, `--reject`, `--operator`, `--reason`, `--json` CLI; Windows direct script import/event-loop 호환; polling interval·max wait·default TTL 설정 범위 검증; 만료 PENDING 일괄 정리; 승인/거절 조건부 DB UPDATE로 동시 결정 단일 승자 보장; operator/reason 길이 제한. 2026-06-20에 runtime/DB 예외 traceback의 원문 비밀값 누출을 제거하고 출력과 내부 로그 양쪽의 마스킹 회귀 테스트를 추가했다.
- 다음 단계: 운영 대시보드 또는 인증된 HTTP API가 필요하면 동일한 atomic helper를 재사용하고, 별도 인증·권한·CSRF·감사 정책을 먼저 확정한다.
- 남은 위험: CLI 접근 권한은 현재 OS/DB 접근 통제에 의존한다. 실제 `.env`는 저장소에서 수정하지 않았으며 배포 환경에 세 설정값을 별도 주입해야 한다. GitHub Actions status check는 아직 구성되어 있지 않다.

## P3-08 Operator Approval Gate Integration Handoff (2026-06-19)

- 현재 목표: Risk Guard와 OMS 주문 제출 경계 사이에 Operator Approval Gate를 연동하고, live_approval 모드에서 AI/Risk/DQ WARN 발생 시 즉시 중단하지 않고 수동 승인을 대기하는 비동기 DB Polling 흐름 및 DB 영속 상태를 구현하고 검증한다.
- 변경 파일:
  - `backend/db/models/trade.py` [MODIFY]
  - `backend/db/models/__init__.py` [MODIFY]
  - `db/versions/005_operator_approvals.py` [NEW]
  - `backend/trading/approval_gate.py` [NEW]
  - `backend/trading/pipeline.py` [MODIFY]
  - `backend/tests/test_p3_operator_approval.py` [NEW]
  - `backend/tests/test_p3_quality_gate_pipeline.py` [MODIFY]
  - `backend/tests/test_p3_risk_guard_pipeline.py` [MODIFY]
  - `backend/tests/test_p2_migration_004.py` [MODIFY]
  - `conftest.py` [MODIFY]
- 검증 결과: 신규 11종의 Operator Approval 단위 테스트를 포함하여 전체 pytest `565 passed, 3 skipped, 9 warnings`로 100% 통과. `compileall` PASS, `git diff --check` PASS, SQLite 로컬 DB 마이그레이션 적용 후 `backend/main.py --selfcheck` PASS.
- 주요 구현:
  - **OperatorApproval ORM Model & Migration**: `operator_approvals` DB 테이블 스키마를 구성하고 Alembic 마이그레이션(`005_operator_approvals`)을 통해 로컬 SQLite(selfcheck, trading) DB에 원활하게 배포. `order_intent_id` 및 `client_order_id`에 Unique 제약과 인덱스 추가.
  - **OperatorApprovalGate**: `live_approval` 모드에서 승인이 대기 상태일 때 비동기 루프(`asyncio.sleep`)로 DB 상태를 1초 간격으로 폴링. 타임존 naive vs aware 비교 예외를 SQLite DB의 KST 로컬라이즈 정규화로 예방. `live_auto` 모드 진입 시 fail-closed 차단 처리.
  - **파이프라인 연동 흐름 제어**: AI Validation, Risk Guard, Data Quality 단계에서 발생한 `WARN` 상태를 파이프라인 조기 중단 없이 축적하여 최종 `OperatorApprovalGate`에서 수동 승인을 얻어내도록 연동. 승인 시 `oms_submit_fn`으로 전달, 거절/만료 시 OMS 전이 차단.
  - **테스트 격리 및 stuck 방지**: pytest 실행 중 5분 대기 폴링으로 stuck 되는 현상을 막기 위해 mock gate fn을 동적으로 주입하여 bypass 및 검증. Windows 환경 psycopg 3 비동기 루프 호환을 위해 `SelectorEventLoopPolicy` 강제 적용.
- 다음 단계: 2단계 Universe 구성, 팩터 데이터 수집기, 실거래(live) 환경 배포 준비 및 실계좌 WebSocket 이벤트 통합.
- 남은 위험: 실전 운영 시 operator_approvals DB 상태가 GUI 또는 CLI 매니저를 통해 적절히 승인되지 않고 timeout(`EXPIRED`)에 직면할 가능성 및 런타임 Polling 오버헤드.

## P3-07 KIS Virtual Adapter & Broker Submission Boundary Handoff (2026-06-19)

- 현재 목표: KIS Virtual Broker Adapter 구현을 통해 OMS 주문 생성 경계를 KIS OpenAPI(모의투자)에 연동하고, 브로커 주문번호를 영속화하며 Reconciler와 대조를 완료한다. (안전 경계 보완 패치 완료)
- 변경 파일:
  - `backend/execution/broker_adapter.py` [NEW]
  - `backend/execution/kis_adapter.py` [NEW/MODIFY]
  - `backend/execution/oms.py` [MODIFY]
  - `backend/execution/__init__.py` [MODIFY]
  - `backend/config.py` [MODIFY]
  - `backend/utils/exceptions.py` [MODIFY]
  - `backend/tests/test_p3_kis_adapter.py` [NEW/MODIFY]
- 검증 결과: 신규 보완 8개 테스트를 포함하여 전체 pytest `554 passed, 3 skipped, 7 warnings`로 회귀 오류 없이 성공적으로 통과. `compileall` PASS, `git diff --check` PASS, `backend/main.py --selfcheck` PASS.
- 주요 구현:
  - **BrokerAdapterInterface**: positions, open orders 및 submit order를 아우르는 공통 브로커 어댑터 프로토콜 선언.
  - **KISVirtualAdapter**:
    - OAuth 토큰 발급 및 `state/.kis_token_cache.json`에 atomic write(`.tmp` 파일 생성 후 `os.replace` 교체)로 로컬 파일 캐싱 처리. 1시간 버퍼를 통해 만료 전 갱신 보장.
    - 실전(real) 환경 및 live 모드로의 초기화/생성을 차단하는 fail-closed 가드(`TRADING_MODE != "kis_virtual"` 혹은 `KIS_ENV != "virtual"` 시 `APIConnectionError` 발생) 구축.
    - 주문 제출(지정가, BUY/SELL 분기 및 TR ID `VTTC0801U`/`VTTC0802U` 매핑) 및 hashkey API(`/oauth2/HASHKEY`) 연동 (`KIS_HASHKEY_REQUIRED=True` 일 때).
    - 잔고/미체결 주문 연속 페이지네이션 조회(`tr_cont`, `ctx_area_fk100`/`ctx_area_nk100`) 처리.
    - KIS 미체결 조회 시 응답의 `odno`(주문번호)를 내부 DB 테이블과 매핑하여 `client_order_id`로 역변환/복원 후 Reconciler에 반환하는 연동 완료.
    - 민감한 OAuth 토큰 값을 로그에서 전면 제거하고 성공 메시지만 남겨 누출 차단. `submit_order()` 응답에서 raw payload를 제거하고 정제된 데이터 구조(`broker_order_id`, `status`, `tr_id`, `msg_cd`, `msg`)만 반환.
  - **OMS & KIS Adapter 연동**: `OrderManagementSystem`에 adapter를 주입하여, `VALIDATED` 상태에서 가상 브로커 API를 호출하고 수신한 `broker_order_id`를 `SUBMITTED` 상태와 함께 DB에 영속화.
    - `live_approval`, `live_auto` 모드 진입 시 `ERROR`로 전이하고 즉각 차단.
    - `kis_virtual` 모드에서 `broker_adapter`가 누락되거나 `broker_order_id`가 반환되지 않으면 `ERROR`로 전이 및 차단 (`SUBMITTED` 상태 진입 방지).
    - API 에러 분류 세분화: KIS 주문 거부(`rt_cd != 0` 및 custom `KISOrderRejectedError` 발생) 시 `REJECTED` 상태로 전이하고, 네트워크/rate limit/포맷 에러 등은 `ERROR` 상태로 전이.
  - **환경 설정 확장**: `.env` 및 `backend/config.py`에 누락되었던 `KIS_PRODUCT_CODE` 설정 필드를 기본값 `"01"`로 추가하고, `KIS_HASHKEY_REQUIRED` (기본값 `True`) 설정을 추가함.
- 다음 단계: 운용자 수동 승인 게이트(Operator Approval Gate) 설계 및 구현.
- 남은 위험: 실전투자 API와 모의투자 API 간의 상세 예외 및 체결 통보 WebSocket 연동에 따른 실시간 상태 동기화 이슈.

## P3-06 OMS State Machine & Order Lifecycle Contract Handoff (2026-06-19)

- 현재 목표: P3-06 OMS State Machine 및 Order Lifecycle Contract 구현 및 기존 테스트와의 정밀 통합.
- 변경 파일:
  - `backend/execution/order_state_machine.py` [MODIFY]
  - `backend/execution/reconciler.py` [MODIFY]
  - `backend/execution/oms.py` [NEW]
  - `backend/execution/__init__.py` [MODIFY]
  - `backend/tests/test_p3_oms_lifecycle.py` [NEW]
  - `backend/tests/test_order_state_machine.py` [MODIFY]
  - `backend/tests/test_reconciler.py` [MODIFY]
  - `backend/tests/test_execution_reconciler.py` [MODIFY]
  - `backend/db/engine.py` [MODIFY]
- 검증 결과: 신규 테스트 및 기존 레거시 테스트를 포함하여 전체 pytest `540 passed, 3 skipped, 7 warnings`로 회귀 테스트 전원 성공적으로 통과. `compileall` PASS.
- 주요 구현:
  - **OrderStatus 및 전이 규격화**: `CREATED`, `VALIDATED`, `SUBMITTED`, `PARTIALLY_FILLED`, `FILLED`, `CANCEL_REQUESTED`, `CANCELLED`, `REJECTED`, `EXPIRED`, `ERROR` 상태 확장 및 `normalize_order_status` 구현.
  - **DB 상태 영속화**: `transition_persistent()` 비동기 메소드 도입하여 DB `orders.status`, `updated_at`, `broker_order_id` 갱신 및 `AuditLog` 기록.
  - **멱등성 및 ID 생성**: `order_intent_id` (50자 이하) 및 `client_order_id` (100자 이하)의 고유성 규칙 및 멱등성 검증 강화.
  - **Reconciler 오탐 방지**: `dry_run` / `paper_trading` 등 offline 모드 및 broker adapter 부재 시 실제 브로커 대조 단계를 건너뛰도록 처리하여 오탐 차단.
  - **파이프라인 어댑터**: OMS 연동을 위한 `create_oms_submit_fn(oms)` 어댑터 함수 제공.
  - **SQLite 엔진 호환성**: `backend/db/engine.py`에서 SQLite 엔진 생성 시 `pool_size` 및 `max_overflow` 인자가 넘어가서 에러가 발생하는 예외를 DB 종류(SQLite 여부)에 맞춤 설정하도록 구조 개선.
- 다음 단계: KIS 브로커 실주문 전송 모듈(API 어댑터) 구현 및 REST/WebSocket 실연동.
- 남은 위험: KIS API Rate limits 및 실제 실거래 환경에서의 계정 불일치 검증 절차 확립.

## P3-05 Candidate Order Builder & OrderIntent Contract Handoff (2026-06-19)

- 현재 목표: Validated AI Decision, 계좌/포트폴리오 스냅샷, 시장 가격 정보를 결합하여 안전한 `OrderIntent`를 빌드하고 Risk Guard 호환 필드 및 주문량 계산, KRX 호가단위(tick size) 반올림 처리를 구현한다.
- 변경 파일:
  - `backend/orders/order_intent.py` [NEW]
  - `backend/orders/candidate_builder.py` [NEW]
  - `backend/orders/tick_size.py` [NEW]
  - `backend/orders/order_events.py` [NEW]
  - `backend/orders/__init__.py` [NEW]
  - `backend/tests/test_p3_candidate_order_builder.py` [NEW]
  - `backend/tests/test_p3_candidate_order_pipeline.py` [NEW]
- 검증 결과: 신규 테스트 32개를 포함하여 전체 pytest `528 passed, 3 skipped, 7 warnings`로 회귀 테스트 모두 성공적으로 통과. `compileall` PASS.
- 주요 구현:
  - **OrderIntent**: `order_intent_id`, `client_order_id`, `symbol`, `side`, `quantity`, `price`, `order_value` 등 Risk Guard 및 OMS와 완벽히 호환되는 Pydantic 기반 데이터 계약 구현.
  - **CandidateOrderBuilder**: `BUY` 주문 시 최대 예산(설정 한도 및 가용 현금 고려)을 기반으로 수량 계산, `SELL/REDUCE/EXIT` 주문 시 현재 보유 수량(잔고)을 초과하지 않도록 안전 수량 계산. `HOLD` 판단 시 주문 생성 원천 차단.
  - **KRX Tick Size Utility**: 한국 거래소(KRX)의 가격대별 호가단위(1원, 5원, 10원, 50원, 100원, 500원, 1,000원)에 맞추어 `BUY`는 올림(ceil), `SELL/REDUCE/EXIT`은 내림(floor) 처리하여 호가 공백 및 잔고 초과 방지.
  - **Audit Event / CandidateOrderResult**: 주문 빌드 결과 상태(`PASS` 또는 차단 사유)와 경고, 생성된 `OrderIntent`를 포함하는 `CandidateOrderResult` 반환 구조 설계 및 감사 이벤트 기록.
- 다음 단계: OMS(Order Management System) 통합 및 KIS 실주문 전송 모듈(API 어댑터) 구현.
- 남은 위험: KIS Open API rate limits 및 동적 시장 호가 변화에 따른 체결 거부 가능성, WebSocket 호가 수신 시점과의 시차 검증.

## P3-04 Qwen Runtime Adapter & P3-03C Confidence Hard Fail Handoff (2026-06-19)

- 현재 목표: Qwen/OpenRouter structured output adapter를 구현해 파이프라인 계약을 안전하게 연동하고, BUY/SELL low-confidence 결정을 fail-closed로 차단하는 P3-03C 정책을 통합 반영한다.
- 변경 파일:
  - `backend/ai/validator.py`
  - `backend/ai/qwen_worker.py`
  - `backend/ai/qwen_adapter.py` [NEW]
  - `backend/ai/__init__.py`
  - `backend/trading/pipeline.py`
  - `backend/tests/test_p3_03c_confidence_hard_fail.py` [NEW]
  - `backend/tests/test_p3_qwen_runtime_adapter.py` [NEW]
  - `backend/tests/test_p3_ai_decision_validator_pipeline.py`
- 검증 결과: 신규 테스트 22개를 포함하여 전체 pytest `496 passed, 3 skipped, 7 warnings`로 회귀 테스트 모두 통과. `compileall` PASS, `git diff --check` PASS, SQLite DB 마이그레이션 적용 후 `backend/main.py --selfcheck` PASS.
- 주요 구현:
  - **P3-03C**: BUY/SELL confidence 미달 시 `FAIL` 반환 및 `AI_CONFIDENCE_BELOW_{decision}_THRESHOLD` violation code 생성. HOLD/REDUCE/EXIT은 기존의 `WARN` 유지.
  - **P3-04B**: `create_qwen_pipeline_adapter`를 통해 `QwenDecisionWorkerResult`를 파이프라인에 안전하게 연동. `FAIL` 또는 raw_decision이 없는 fallback 시 `QwenRuntimeBlockedError`를 발생시켜 파이프라인 candidate/risk/oms 단계를 fail-closed로 차단.
  - **Audit Event & Schema Fallback**: `QWEN_RUNTIME_SUCCESS`, `QWEN_RUNTIME_FALLBACK`, `QWEN_RUNTIME_BLOCKED`, `QWEN_RUNTIME_SCHEMA_FALLBACK` 감사 이벤트를 DB 및 로그에 기록. OpenRouter JSON Schema 미지원 400 에러 시 `json_object` fallback 지원 및 경고 누적. API key 등 자격증명/보안 마스킹 보장.
- 다음 단계: 실제 KIS broker 주문 전송 및 REST/WebSocket 실연동 및 2단계 파생계좌 reconciliation/OMS 연동.
- 남은 위험: 실제 OpenRouter API 및 KIS API 호출 권한/제한 검증, DART 공시 API 연동, 실운영 환경 구성 등.

## P3-03 AI Decision Validator 1차 보완 handoff (2026-06-18)

- 현재 목표: Qwen JSON 문자열 응답부터 AI 판단 검증 결과와 모드별 WARN 처리까지 P3-03 런타임 계약을 fail-closed로 보완한다.
- 변경 파일: `.env.example`, `backend/config.py`, `backend/ai/validation_policy.py`, `backend/ai/validation_result.py`, `backend/ai/validator.py`, `backend/ai/__init__.py`, `backend/trading/pipeline.py`, `backend/tests/test_ai_validator.py`, `backend/tests/test_config.py`, `backend/tests/test_p3_ai_validator_pipeline.py`, `backend/tests/test_p3_ai_decision_validator_pipeline.py`.
- 검증 결과: 관련 Validator/P3/설정/실행기 테스트 `81 passed`; 전체 pytest `474 passed, 3 skipped, 7 warnings`; `compileall` 및 `git diff --check` PASS. 격리 SQLite DB를 revision `004_p2_data_signals`까지 올린 뒤 `backend/main.py --selfcheck` PASS, dry-run은 `NO_TRADE`와 `broker_submission=false`로 정상 종료했다.
- 주요 구현: dict와 JSON string Qwen 응답을 지원하고 malformed JSON은 `MALFORMED_JSON` FAIL로 차단한다. `now_provider`로 만료 시각을 결정론적으로 검증하며, JSON Schema의 `reason_codes`/`risk_notes`/`invalidate_if` enum을 런타임 레지스트리로 명시 검증한다. `AIDecisionValidationResult`가 PASS/WARN/FAIL, 위반 코드, 경고, 검증 payload를 전달한다. confidence 기준은 BUY/SELL/HOLD/REDUCE/EXIT별 설정으로 분리하고 기존 `MIN_AI_CONFIDENCE`는 개별 설정이 없을 때 fallback으로 유지한다. confidence 미달 WARN은 `dry_run`/`paper_trading`/`kis_virtual`만 진행하고 `live_approval`은 수동 승인 필요, `live_auto`는 차단한다.
- 다음 단계: 실제 OpenRouter structured output adapter가 문자열/객체 응답과 timeout/재시도 오류를 이 결과 계약으로 변환하도록 연결한다.
- 남은 위험: 실제 OpenRouter 호출과 KIS 주문 전송은 검증하지 않았으며 계속 비활성 상태다. 로컬 `.env` PostgreSQL 인증 문제로 외부 DB smoke test는 격리 SQLite로 대체했다.

## P3-03 AI Decision Validator Runtime Integration handoff (2026-06-18)

- 현재 목표: `Data Quality -> Signal -> Qwen Decision -> AI Decision Validator -> Candidate Order -> Risk Guard -> OMS Submit` 순서를 런타임 파이프라인의 필수 계약으로 고정한다.
- 변경 파일: `backend/config.py`, `backend/ai/validator.py`, `backend/trading/pipeline.py`, `backend/tests/test_ai_validator.py`, `backend/tests/test_p3_ai_validator_pipeline.py`, `backend/tests/test_p3_quality_gate_pipeline.py`, `backend/tests/test_p3_risk_guard_pipeline.py`.
- 검증 결과: P3-03 및 연관 P3 테스트 `49 passed`; 설정/실행기 회귀 `29 passed`; 전체 pytest `455 passed, 3 skipped, 7 warnings`; `compileall` 및 `git diff --check` PASS. 격리 SQLite DB를 revision `004_p2_data_signals`까지 올린 뒤 `backend/main.py --selfcheck` PASS, `backend/run_trading_day.py --mode dry_run`은 `NO_TRADE`와 `broker_submission=false`로 정상 종료했다.
- 주요 구현: Qwen 출력은 Candidate Order 생성 전에 JSON Schema, 코드 레지스트리, KST 만료, 파이프라인 종목 일치, `MIN_AI_CONFIDENCE`, `MAX_SINGLE_ORDER_VALUE_KRW` 검사를 통과해야 한다. 실패 또는 Validator 장애는 모든 실행 모드에서 fail-closed로 Candidate/Risk/OMS를 차단하고 `AI_DECISION_VALIDATION_BLOCKED` 감사 이벤트를 남긴다. 통과한 정규화 payload만 Candidate Order와 Risk Guard에 전달한다. HOLD도 Validator 통과 후 주문 없이 종료한다.
- 다음 단계: 실제 Qwen/OpenRouter structured output을 이 파이프라인 callback에 연결할 때 정식 payload가 그대로 전달되는지 통합 검증한다.
- 남은 위험: 이번 작업은 mock Qwen/OMS 경로만 검증했다. 실제 OpenRouter 응답 파싱 실패, 네트워크 timeout/retry, 실제 KIS 주문 전송은 범위 밖이며 계속 비활성 상태다. 로컬 `.env`의 PostgreSQL 계정은 현재 인증 실패하므로 외부 DB smoke test는 격리 SQLite로 대체했다.

## 현재 목표

v2, 개별주식 매매 추가문서, 런타임 환경 설계, 공식 KIS Open API 참조 규칙을 기준으로 한국 주식시장용 자동매매 시스템을 안전 우선 순서로 구현한다. 1차 제품은 국내 개별주식 현물의 종목 단위 판단·주문이며, 개발·검증과 실전 운용 환경을 분리한다.

**현재 단계: P1 안전 코어 완료 / P2 PR3 구현 및 검증 완료** — P2-00 DB 부트스트랩, P2-01 설정·공통 데이터 계약, P2-02 스키마·repository 계층, P2-03 안전한 수집 기반을 구현하고 회귀 검증을 완료했다.

## P3-02 Risk Guard Integration Gate handoff (2026-06-17)

- 현재 목표: Candidate Order와 OMS Submit 사이에 필수 Risk Guard 단계를 삽입해 계좌 위험 한도 위반 주문이 OMS callback에 도달하지 않도록 한다.
- 변경 파일: `backend/risk/risk_policy.py`, `backend/risk/risk_result.py`, `backend/risk/risk_events.py`, `backend/risk/guard.py`, `backend/risk/__init__.py`, `backend/trading/pipeline.py`, `backend/trading/pipeline_context.py`, `backend/tests/test_p3_quality_gate_pipeline.py`, `backend/tests/test_p3_risk_guard_pipeline.py`.
- 검증 결과: P3-02 신규 테스트 `14 passed`; 기존 P3-01 파이프라인 테스트 `9 passed`; 품질 가드 테스트 `24 passed`; 기존 리스크 가드 테스트 `12 passed`; 전체 pytest `443 passed, 3 skipped, 7 warnings`.
- 주요 구현: `RiskPolicy`, `RiskGuardInput`, `RiskGuardResult`를 추가하고 기존 `RiskGuard.validate_pre_trade()` API를 유지하면서 `RiskGuard.evaluate()`를 파이프라인용 구조화 결과로 확장했다. 파이프라인은 Candidate Order 이후 Risk Guard를 항상 실행하고, FAIL은 모든 모드에서 OMS 미호출, WARN은 `dry_run`/`paper_trading`/`kis_virtual`만 통과하며 `live_approval`은 수동 승인 필요, `live_auto`는 차단한다. Risk audit event와 optional `risk_events` DB fallback 저장을 추가했다.
- 다음 단계: Qwen-Harness auditor는 별도 실행이 필요하다. 현재 하네스는 OpenRouter API key와 자체 task orchestration을 요구하므로, 수동 변경분을 기준으로 바로 실행하지 않았다. Codex 수동 checkpoint commit은 생성했다.
- 남은 위험: 실제 KIS 주문 전송은 구현하지 않았고 mock/dry-run callback 테스트만 수행했다. 단독 `backend/tests/test_main.py` 실행은 `backend.data` package import와 테스트의 `backend.db` mock 순서에 민감하지만, 전체 pytest 순서에서는 통과한다.

## P2 PR3 handoff (2026-06-16)

- 현재 목표: P2-03 안전한 수집 기반을 API 키 없이 검증 가능한 공통 collector 경계로 구현한다.
- 변경 파일: `backend/data/base_collector.py`, `backend/data/manifest.py`, `backend/data/raw_ingestion.py`, `backend/data/krx_collector.py`, `backend/data/dart_collector.py`, `backend/data/financial_collector.py`, `backend/data/__init__.py`, `backend/tests/test_p2_collectors.py`.
- 검증 결과: 신규 collector/data 테스트 `31 passed`; 전체 pytest `379 passed, 3 skipped`; `compileall` PASS; SQLite `alembic upgrade head`와 `alembic check` PASS; `backend/main.py --selfcheck` PASS.
- 주요 구현: GET/idempotent 조회만 exponential backoff retry, JSON 파싱 실패 원문 미저장, HTTP header 제거, 계좌·토큰·secret 포함 payload 저장 거부, dataset allowlist 기반 payload 정규화, masking 이후 `payload_hash` 계산, 종목별 partial exclusion audit, DART 0건 성공 조건 검증.
- 다음 단계: P2-04 데이터셋별 Quality Guard를 구현해 EOD 가격, 공시, 재무, 기업행사별 completeness/freshness/coverage 규칙을 거래 차단 신호와 연결한다.
- 남은 위험: 실제 KRX/DART/KIS endpoint 호출, pagination 필드, rate limit, 인증 오류 분류는 공식 문서와 계정 권한을 확인한 뒤 collector 구현체에 연결해야 한다. 현재 P2-03은 안전한 공통 경계와 테스트 가능한 스텁 범위다.

## P2 PR2 handoff (2026-06-16)

- 현재 목표: P2-02의 15개 데이터 테이블 계약과 repository 계층을 revision `004_p2_data_signals`로 고정한다.
- 변경 파일: `backend/db/models/market.py`, `backend/db/models/__init__.py`, `backend/db/repositories/`, `db/versions/004_p2_data_signals.py`, P2 migration·repository 테스트.
- 검증 결과: 전체 pytest `373 passed`; 실제 PostgreSQL 18 UUID 임시 DB를 사용한 `--require-postgres` 통과; SQLite·PostgreSQL upgrade/downgrade 통과; `alembic check`에서 drift 없음; `backend/main.py --selfcheck` PASS.
- 주요 구현: 신규 P2 테이블 11개, 기존 가격·선물·팩터 테이블 conflict key, SQLite/PostgreSQL DB-native upsert, 원시 payload 불변 삽입, `known_at <= as_of` 수정주가, 최신 기업행사 version 선택, factor snapshot·활성 포인터 원자 교체, 시장 레짐 snapshot 조회.
- 다음 단계: P2-03 안전한 수집 기반을 구현한다. KRX·DART·KIS 호출은 공식 문서와 참조 커밋을 재검증하고 repository 경계를 통해서만 저장한다.
- 남은 위험: 운영 CI에는 `P2_TEST_POSTGRES_URL`과 PostgreSQL client 도구 경로를 secret으로 주입해야 한다. 이번 구현은 Codex가 직접 작성·감사했으며 Qwen-Harness coder/tester/auditor 결과 파일과 단계 승인 토큰은 생성하지 않았다.

## P2 PR1 handoff (2026-06-15)

- 현재 목표: PR1의 migration/adoption 안전 경로와 설정·snapshot 계약을 병합 가능한 상태로 마무리한다.
- 변경 파일: `backend/db/`, `db/versions/003_existing_schema_baseline.py`, `db/migration_metadata/metadata_003.py`, `backend/config.py`, `backend/data/contracts.py` 및 관련 테스트.
- 검증 결과: SQLite의 5-table·14-table migration/adoption, 잘못된 legacy schema 거부, revision guard와 전체 회귀를 검증했다. PostgreSQL 테스트는 UUID 임시 DB만 생성·삭제하고 5-table·14-table dump/restore를 각각 검사하도록 구성했다.
- 다음 단계: PR1을 draft PR에 반영한 뒤 P2 데이터 schema/repository 패키지로 진행한다.
- 남은 위험: 현재 셸에는 `P2_TEST_POSTGRES_URL`이 없어 PostgreSQL 통합 테스트 재실행은 CI secret이 주입된 job에서 필수다. KRX·DART·KIS 실제 endpoint와 운영 권한도 후속 구현 시 공식 문서로 재검증해야 한다.

## 변경 파일

- `AGENTS.md`: 프로젝트 작업 및 거래 안전 규칙
- `README.md`: v2 기준 구현 범위와 실행 모드 전환 순서
- `docs/quant_ai_stock_selection_trading_automation_concept_v1.md`: 이전 설계 이력
- `docs/quant_ai_stock_selection_trading_automation_concept_v2.md`: 최신 기준 설계서
- `docs/individual_stock_trading_design_addendum_v1.md`: 개별주식 현물 매매 상세 설계
- `docs/quant_ai_trading_runtime_environment_design_v1.md`: 작동 환경과 운영 프로세스 설계, 실행 모드 5단계 통일과 §5.3 일치 매트릭스 반영
- `docs/kis_open_api_implementation_reference_v1.md`: 공식 KIS 샘플 저장소·API 포털 참조 우선순위, 어댑터 경계, 추적성·검증 규칙 신규 작성
- `docs/p2_data_signal_integration_implementation_plan_v1.md`: P2 데이터·신호 통합 작업 패키지, 안전 불변식, 마이그레이션, 검증 및 완료 기준
- `docs/antigravity_qwen_harness_orchestration_prompts_v1.md`: KIS 구현 작업에 공식 저장소 참조 커밋·경로·TR ID 기록 의무와 OMS 전용 주문 어댑터 규칙 반영
- `docs/ai_decision_codes_v1.md`: AI 판단 코드 레지스트리 정본 신규 작성
- `docs/schemas/ai_decision.schema.json`: AI 판단 JSON Schema 정본 신규 작성
- `.env.example`: 마스킹된 환경 설정 템플릿 신규 작성, 테마 한도·주문 TTL·reconcile 주기 키 추가
- `.gitignore`: 로컬 DB, 토큰 캐시, reports 패턴 보강
## 검증 결과

- 기존 대시보드 코드와 분리된 orphan 브랜치 `codex/trading-program`을 사용한다.
- 현재 워크트리에는 자동매매 구현 코드가 없으며 문서만 존재한다.
- v2에서 Data Quality Guard, DART 이벤트 필터, 주문 TTL, Execution Reconciler, Fallback Rule Engine, 운영자 승인, 단계별 Live Gate, Audit Log, Attribution이 필수 범위로 추가되었다.
- v2를 최신 요구사항으로 사용하고 v1은 변경 이력 확인용으로만 사용한다.
- 추가문서에 따라 종목별 `BUY / SELL / HOLD / REDUCE / EXIT`, 유동성 기반 주문 크기, 불변 `order_intent_id`와 제출별 `client_order_id`, 종목별 체결 대조와 감사 로그를 핵심 계약으로 사용한다.
- 현물 개별주식만 1차 주문 대상이다. 개별주식선물은 확인 필터, 지수선물은 레짐·전체 비중 필터이며 직접 선물 주문은 2단계 범위다.
- Risk Guard 예시 한도는 종목 10~15%, 업종 30%, 테마 35%, 최소 현금 10%, 일간 손실 -2%, 월간 손실 -6%, MDD -10%, 단일 주문은 20일 평균 거래대금의 0.5~1.0%다. 구현 시 환경별 설정과 승인 가능한 정책으로 정의하며 고정 상수로 간주하지 않는다.
- Reconciliation은 정규장 중 1~5분, 장마감 후 전체, 오류 발생 후 즉시 수행하는 것을 초기 정책으로 검토한다.
- 런타임은 개발·검증 Windows 환경과 실전 서버 또는 고정 PC를 분리하며, 모든 거래 시간은 `Asia/Seoul`을 기준으로 한다.
- 역할별 프로세스는 `api_server`, `krx_batch_collector`, `kis_realtime_listener`, `signal_engine`, `qwen_decision_worker`, `risk_guard_worker`, `oms_worker`, `reconciler_worker`, `alert_worker`로 분리한다.
- 실전 저장소는 PostgreSQL을 사용하고 시장·팩터·AI 판단·주문·체결·포지션·리스크·감사·시스템 health 상태를 영속화한다.
- 프로세스 장애 시 자동 재시작은 허용하되 주문 자동 재전송은 금지한다. 복구 후 reconciliation을 통과해야 신규 주문을 재개한다.
- 실행 설정은 `.env` 입력을 타입 검증하며 모드·KIS 환경·계정·DB가 일치하지 않으면 fail closed로 중단한다. 허용 조합은 런타임 설계서 §5.3 매트릭스가 정본이다.
- 실행 모드 설정값은 `dry_run / paper_trading / kis_virtual / live_approval / live_auto` 5단계로 전 문서 통일했다.
- AI 판단의 decision·reason_codes·risk_notes·invalidate_if는 `docs/ai_decision_codes_v1.md` 레지스트리와 `docs/schemas/ai_decision.schema.json`만 허용하며 v2·추가문서 예시를 이에 맞게 수정했다.
- JSON Schema가 reason_codes·risk_notes·invalidate_if 레지스트리 enum과 `valid_until`의 `+09:00` 오프셋을 직접 강제하도록 보강했다.
- 모든 주문 경로에 Operator Approval Gate를 두며, `live_approval`은 수동 승인, `live_auto`는 Live Gate에서 승인된 정책만 자동 통과하도록 계약을 명확히 했다.
- Windows 개발 워크트리의 실전 실행 예시를 제거하고 `live_approval`·`live_auto` 요청을 fail-closed로 차단하도록 명시했다.
- KIS 코드는 공식 `koreainvestment/open-trading-api`와 API 포털을 기준으로 구현하며, 기능별 참조 커밋·샘플 경로·TR ID·확인일을 기록하도록 정했다. 2026-06-11 확인 `main` 커밋은 `33e0e1e65cd1c8c8b639531483ec0b327087bab1`이다.
- 공식 저장소의 `examples_llm`은 기능 단위 호출, `examples_user`는 통합 REST·WebSocket, `kis_auth.py`는 인증 구조, `domestic_stock`은 1차 현물 범위의 참조로 사용한다. 샘플의 직접 주문 호출은 프로젝트의 Risk Guard·Operator Approval Gate·OMS·Reconciler를 우회하지 않는다.
- OpenRouter 모델 ID는 2026-06-23 기준 `z-ai/glm-5.2`로 전환했다. structured output 지원과 rate limit은 구현 시점 재검증 항목이다.
- **Qwen-Harness 구축 상태 (API Key 미설정으로 실호출 대기):** 7개 전용 에이전트 정의 및 5개 스킬 지침 파일 생성 완료. 비동기 오케스트레이터 및 CLI 파워셸 실행기 구조물 구현 완료.
- **Fail-Closed 가드 구현 완료 (로컬 로직 검증):** `TRADING_MODE=live_*` 조건 진입 시 `qwen_orchestrator.py` (L57-59) 및 `run-harness.ps1` (L104-107)에서 즉각 종료(exit code 1)되는 로직 구현.
- **구조화 출력 감지 로직 구현 완료 (실호출 검증은 P0 기동 시):** `qwen_orchestrator.py` (L126-148)에 json_schema strict 및 json_object fallback 동적 감지 로직 구현 및 설계 완료. OpenRouter 401 인증 실패(유효하지 않은 API Key) 상태로 인해 실제 외부 LLM 호출 검증은 P0 기동 시 API Key가 정상 제공되었을 때 수행할 예정.�체결·포지션·리스크·감사·시스템 health 상태를 영속화한다.
- 프로세스 장애 시 자동 재시작은 허용하되 주문 자동 재전송은 금지한다. 복구 후 reconciliation을 통과해야 신규 주문을 재개한다.
- 실행 설정은 `.env` 입력을 타입 검증하며 모드·KIS 환경·계정·DB가 일치하지 않으면 fail closed로 중단한다. 허용 조합은 런타임 설계서 §5.3 매트릭스가 정본이다.
- 실행 모드 설정값은 `dry_run / paper_trading / kis_virtual / live_approval / live_auto` 5단계로 전 문서 통일했다.
- AI 판단의 decision·reason_codes·risk_notes·invalidate_if는 `docs/ai_decision_codes_v1.md` 레지스트리와 `docs/schemas/ai_decision.schema.json`만 허용하며 v2·추가문서 예시를 이에 맞게 수정했다.
- JSON Schema가 reason_codes·risk_notes·invalidate_if 레지스트리 enum과 `valid_until`의 `+09:00` 오프셋을 직접 강제하도록 보강했다.
- 모든 주문 경로에 Operator Approval Gate를 두며, `live_approval`은 수동 승인, `live_auto`는 Live Gate에서 승인된 정책만 자동 통과하도록 계약을 명확히 했다.
- Windows 개발 워크트리의 실전 실행 예시를 제거하고 `live_approval`·`live_auto` 요청을 fail-closed로 차단하도록 명시했다.
- KIS 코드는 공식 `koreainvestment/open-trading-api`와 API 포털을 기준으로 구현하며, 기능별 참조 커밋·샘플 경로·TR ID·확인일을 기록하도록 정했다. 2026-06-11 확인 `main` 커밋은 `33e0e1e65cd1c8c8b639531483ec0b327087bab1`이다.
- 공식 저장소의 `examples_llm`은 기능 단위 호출, `examples_user`는 통합 REST·WebSocket, `kis_auth.py`는 인증 구조, `domestic_stock`은 1차 현물 범위의 참조로 사용한다. 샘플의 직접 주문 호출은 프로젝트의 Risk Guard·Operator Approval Gate·OMS·Reconciler를 우회하지 않는다.
- OpenRouter 모델 ID는 2026-06-23 기준 `z-ai/glm-5.2`로 전환했다. structured output 지원과 rate limit은 구현 시점 재검증 항목이다.
- **Qwen-Harness 구축 검증 완료:** 7개 전용 에이전트, 5개 스킬 모듈, 비동기 오케스트레이터 및 CLI 파워셸 실행기 구성 완료.
- **Fail-Closed 검증 완료:** `TRADING_MODE=live_*` 주입 시 파워셸 실행기 및 오케스트레이터가 즉각 기동을 정지하여 실거래 환경 오작동을 원천 차단함을 확인.
- **구조화 출력 감지 로직 구현 완료:** OpenRouter json_schema strict 모드와 json_object fallback 동적 감지 로직 구동 및 설계 완료 (실호출 검증은 P0 기동 시).
- Qwen-Harness의 supervisor, architect, coder-core, coder-data, coder-oms, tester, auditor 모델을 모두 OpenRouter `z-ai/glm-5.2`로 통일했다.
- Qwen-Harness NO-GO 보완 후 `.venv`에서 `python -m pytest -q`를 실행해 `13 passed`를 확인했다.
- `PhasePlan`은 중복 태스크, 역할별 허용 경로 이탈, 상하위 경로 중첩, 하네스 제어 파일 소유를 거부한다.
- tester는 `backend/tests/` 아래 테스트 파일을 `WorkResult`로 생성하고, 오케스트레이터가 그 파일을 쓴 뒤 실제 pytest를 실행한다. 종료 코드 5(테스트 미수집)는 하드 실패다.
- 승인 상태 해시는 실제 파일 SHA-256, pytest 출력, auditor 결과, 단계 게이트 출력을 포함한다. 승인 시점과 체크포인트 직전에 변조 여부를 다시 확인한다.
- Git 체크포인트는 태스크가 실제 생성한 파일만 스테이징하며, 기존 staged 변경이나 태스크 대상 파일의 미커밋 사용자 변경이 있으면 중단한다.
- P0 `backend/main.py --selfcheck`와 P1 `backend/run_trading_day.py --mode dry_run`은 더 이상 SKIPPED 처리하지 않는다.
- `run-harness.ps1`은 `requirements.txt`를 설치하고 pydantic·pytest·typing_extensions·tzdata 임포트를 확인한다. Windows `Asia/Seoul` 지원을 위해 tzdata를 명시했다.
- 개발 하네스는 `dry_run`·`paper_trading`과 `KIS_ENV=virtual` 또는 미설정 조합만 허용한다. `kis_virtual`, `live_*`, `KIS_ENV=real`은 직접 실행과 PowerShell 런처 모두에서 차단한다.

## 다음 단계

**P1 안전 코어 (진행 중):**
1. `.\run-harness.ps1 -Task "P1 안전 코어 구축"` 으로 하네스 기동.
2. v2 §24 순서에 따라 구현:
   - Data Quality Guard (결측=NO_TRADE, 임의 기본값 절대 금지)
   - Order State Machine (TTL·`order_intent_id`·`client_order_id` 멱등성, 불법 전이 예외)
   - Execution Reconciler (불일치 시 신규 주문 차단, 재시작 후 reconciliation 전 주문 금지)
   - AI Decision Validator (JSON Schema + 레지스트리 enum 검증, valid_until 만료 거부)
   - Fallback Rule Engine (OpenRouter 장애 시 신규 매수 금지, 규칙 기반 청산 보호만)
   - Risk Guard · Kill Switch · Live Gate (.env 정책값 기반)
3. P1 게이트: 전체 pytest 통과 + auditor MERGE + 운용자 승인 + `backend/run_trading_day.py --mode dry_run` 실행으로 주문 예정 내역 JSON 생성 확인 (SKIPPED 불허).

**P2 이후:**
- KRX·DART·KIS 수집기, Universe Builder, 팩터, 시장 레짐, 읽기 전용 선물 신호.
- OMS 워커 통합, 운용자 승인 게이트, 대시보드, Telegram 알림, Attribution.

## 남은 위험

- KRX 및 KIS API의 실제 사용 권한과 호출 제한은 아직 검증하지 않았다.
- DART Open API 키와 공시 유형별 차단 정책은 아직 검증하지 않았다.
- OpenRouter 모델 ID는 확인했으나 구조화 출력 지원과 호출 제한은 구현 시점에 공식 문서로 확인해야 한다.
- KIS API 호출 제한(토큰 발급 주기, REST 초당 한도, WebSocket 등록 종목 수), NXT 대체거래소 처리 정책, VI·가격제한폭 주문 정책, 휴장일 캘린더 출처는 구현 시 공식 API 포털과 참조 커밋의 샘플을 대조해 확정해야 한다.
- 비용·세금·호가단위·가격제한폭 규칙은 거래일 기준 공식 자료로 검증해야 한다.
- 실전 호스트, 프로세스 관리자, 백업·복구 목표, 로그 보존기간과 모니터링 임계치는 아직 확정되지 않았다.
- 런타임 문서의 OpenRouter 모델명과 외부 API 설정은 구현 시점의 공식 문서와 실제 계정 권한으로 검증해야 한다.
- 개별주식선물 직접 매매에는 별도 Futures OMS, 증거금, 만기·롤오버, 레버리지, 청산, 파생계좌 대조가 필요하며 현재 범위에서 제외한다.
- Data Quality Guard, AI Decision Validator, Risk Guard, OMS, Reconciler, Kill Switch, Live Gate가 완성되기 전에는 실계좌 연결을 금지한다.
- 로컬 `.env`의 OpenRouter 자격 증명으로는 실제 Qwen 호출 성공을 확인하지 못했다. 현재 검증은 API 호출 없는 스키마·파일·Git·승인·런처 회귀 테스트까지이며, 유효한 키를 사용한 structured output 실호출은 남아 있다.

## P1 REWORK 완료 Handoff (2026-06-13)

- 현재 목표: P1 Safety Core의 fail-open 경로와 정본 계약 불일치를 제거하고 P2 진입 기준을 복구한다.
- 변경 파일: `backend/config.py`, `backend/main.py`, `backend/run_trading_day.py`, `backend/ai/validator.py`, `backend/execution/`, `backend/risk/`, `backend/db/models/trade.py`, `db/`, `.env.example`, `requirements.txt`, 관련 테스트.
- 검증 결과: 전체 pytest `334 passed`; `backend/main.py --selfcheck` PASS; dry-run은 `NO_TRADE` JSON과 `broker_submission=false` 생성; 자격증명 없는 `live_auto` 차단; 자격증명과 live 승인 설정이 있어도 broker adapter가 없으면 차단; 빈 SQLite DB Alembic upgrade가 revision `002_order_intent_idempotency`까지 성공.
- 주요 수정: CLI mode singleton 변조 제거, 필수 guard import 실패 시 시작 중단, AI Validator를 정본 JSON Schema 필드와 enum에 통일, `jsonschema`·Alembic 필수화, P1 gate chain을 거래일 계획 경로에 연결, broker 미설정 reconciliation fail-closed, live_auto 명시 정책 승인 추가, 주문 intent DB unique 제약과 재시작 멱등성 추가, 문서 기준 리스크 기본값·환경 키 통일, 중복 `backend/db/models.py` 제거.
- 다음 단계: 공식 KIS broker adapter를 별도 P2 작업으로 구현하고 가상계좌 reconciliation을 통과시키기 전까지 `kis_virtual`·`live_*` 실행을 허용하지 않는다.
- 남은 위험: 현재 runner는 안전 검증과 주문 계획까지만 수행하며 실제 broker 주문 전송은 구현하지 않았다. 운영자 승인 REST, KIS REST/WebSocket, KRX·DART 데이터 수집, 장중 worker와 복구 프로세스는 P2 이후 범위다.

## P0 기반 완료 (2026-06-13)

- **pytest:** 139개 전체 통과 (20개 테스트 파일, `pytest-8.4.2`, Python 3.12.0, Windows)
- **selfcheck:** `backend/main.py --selfcheck` → `SELFCHECK PASSED` (DB 연결 OK, §5.3 매트릭스 검증 완료)
- **auditor MERGE:** P0-01 ~ P0-05 전 태스크 MERGE 판정
- **구현 범위:**
  - `backend/config.py`: pydantic settings, §5.3 fail-closed 매트릭스 검증
  - `backend/db/`: 14개 테이블 SQLAlchemy 모델 (`DateTime(timezone=True)` + `_now_kst`, `MetaData(naming_convention=...)`, `client_order_id` unique, `decision_id` unique, `execution_id` unique)
  - `backend/logging_utils/`: 자격증명 마스킹 필터 (`mask_string`, 정규식 `\3` 수정, 비문자열 입력 처리), `MaskingFormatter`, `JsonMaskingFormatter`
  - `backend/main.py`: `--selfcheck` 플래그, `SelectorEventLoop` (Windows), `sys.path` 조정
  - `backend/run_trading_day.py`: P1 dry_run 스모크 테스트용 스텁
- **주요 해결 사항:** stdlib `logging` 충돌 → `backend/logging_utils/` 재명명, `func.now()` naive datetime → `_now_kst` 교체, 정규식 역참조 `\4→\3`, `mask_string` 비문자열 입력, `LogRecord.trade_id` KeyError, Windows asyncio ProactorEventLoop, `sys.path` 직접 실행, 모델 패키지 중복, 하네스 자체 보고 게이트 → 실제 subprocess pytest

## 하네스 수정 Handoff (2026-06-11)

- 현재 목표: Qwen-Harness NO-GO 항목을 fail-closed 방식으로 수정하고 로컬 회귀 테스트로 검증한다.
- 변경 파일: `harness_models.py`, `qwen_orchestrator.py`, `run-harness.ps1`, `requirements.txt`, `tests/test_harness_models.py`, `tests/test_orchestrator.py`, `.qwen/agents/tester.md`, `.qwen/skills/db-schema/SKILL.md`, `QWEN.md`, `docs/qwen_harness_build_prompt_v1.md`, `project.md`.
- 검증 결과: pytest 13개 통과, Python 컴파일 통과, PowerShell 구문 검사 통과, `KIS_ENV=real` 및 `TRADING_MODE=kis_virtual` 기동 차단 확인.
- 다음 단계: 유효한 OpenRouter 키로 PhasePlan structured output과 P0 전체 파이프라인을 실호출 검증한다.
- 남은 위험: 외부 OpenRouter 호출 성공, 모델의 strict JSON Schema 지원·호출 제한, 생성되는 P0 코드의 selfcheck 및 전체 pytest 통과는 아직 확인되지 않았다.
