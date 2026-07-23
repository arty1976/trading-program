# Quant Trading Program

한국 주식시장용 AI 퀀트 종목 선별 및 자동매매 시스템 구현 워크트리다.

이 브랜치는 기존 `D:\quant_investing`의 교육·백테스트 대시보드와 독립된 깨끗한 구현 공간이다. 최신 시스템 요구사항은 `docs/quant_ai_stock_selection_trading_automation_concept_v2.md`를 기준으로 하며, v1은 설계 이력으로 보존한다.

## Design Documents

- `docs/quant_ai_stock_selection_trading_automation_concept_v2.md`: 전체 시스템 기준 설계
- `docs/individual_stock_trading_design_addendum_v1.md`: 종목 단위 현물 매매, 주문, 체결 대조 상세 계약
- `docs/quant_ai_trading_runtime_environment_design_v1.md`: 개발·검증·실전 실행 환경과 운영 프로세스 계약
- `docs/kis_open_api_implementation_reference_v1.md`: 공식 KIS 샘플 저장소·API 포털을 사용하는 구현 및 검증 규칙
- `docs/kis_real_adapter_boundary_v1.md`: 실계좌 read-only adapter capability와 실주문 차단 계약
- `docs/production_safety_runbook_v1.md`: 운영 전 정지 리허설, read-only smoke, halt·rollback 절차
- `docs/backup_restore_supervisor_runbook_v1.md`: 검증 백업·격리 복구 증거와 서비스 재시작 절차
- `docs/ai_decision_codes_v1.md`: AI 판단 reason/risk/invalidate 코드 레지스트리 정본
- `docs/schemas/ai_decision.schema.json`: AI 판단 출력 JSON Schema 정본
- `docs/quant_ai_stock_selection_trading_automation_concept_v1.md`: 이전 설계 이력

문서 간 충돌이 있으면 v2의 안전 원칙을 우선한다. 개별주식 현물 매매의 상세 동작은 추가문서, 배포·프로세스·환경 설정은 런타임 환경 설계, 한국투자증권 API 구현 근거와 검증은 KIS 참조 규칙을 적용한다.

## Initial Scope

1. Data Quality Guard와 상장·거래정지·기업행위 이력
2. Order State Machine과 주문 TTL·멱등성
3. Execution Reconciler와 계좌 정합성 검사
4. AI Decision Validator와 장애 시 Fallback Rule Engine
5. Risk Guard, Kill Switch, 단계별 Live Gate
6. KRX·DART 데이터, Universe Builder, 설명 가능한 팩터 엔진
7. 편향을 방지한 백테스트와 현실적인 비용·세금·슬리피지
8. 시장 레짐, 선물 확인 신호, 매수·매도 타이밍 엔진
9. Audit Log, 성과 Attribution, 운용자 통제 대시보드
10. KIS 모의투자 및 운영자 승인 기반 실거래

실행 모드는 `DRY_RUN → PAPER_TRADING → KIS_VIRTUAL → LIVE_APPROVAL → LIVE_AUTO` 순서로만 승격한다. 설정값 표기는 소문자 snake_case(`dry_run` 등)를 사용하며, 모드·KIS환경·계좌·DB 허용 조합은 런타임 설계서 §5.3 매트릭스를 따른다. 실계좌 주문은 안전 모듈과 모의투자 게이트를 통과한 이후에만 검토한다.

한국투자증권 연동은 공식 [`koreainvestment/open-trading-api`](https://github.com/koreainvestment/open-trading-api)의 `examples_llm`, `examples_user`, `kis_auth.py`, `domestic_stock` 샘플을 참조한다. 엔드포인트와 TR ID는 공식 API 포털에서 구현 시점에 재검증하고, 샘플의 직접 주문 호출은 프로젝트의 Risk Guard·Operator Approval Gate·OMS·Reconciler를 우회하지 않도록 어댑터로 감싼다.

## Product Boundary

1차 제품은 국내 개별주식 **현물**을 종목 단위로 `BUY / SELL / HOLD / REDUCE / EXIT` 판단하고 주문하는 시스템이다. 개별주식선물은 현물 신호 확인, 지수선물은 시장 레짐과 전체 비중 조절에만 사용한다.

개별주식선물 직접 주문은 현물 자동매매가 최소 3개월 이상 안정적으로 운영되고, 별도 Futures OMS와 증거금·만기·롤오버·파생계좌 대조 기능이 검증된 이후의 2단계 범위다.

## Runtime Profile

개발과 검증은 Windows 워크트리에서 진행되어 왔으며, 2026-07-23부터 Mac mini M4(macOS/Apple Silicon)에서도 이어서 수행할 수 있다. 소스 설계서의 `D:\quant_investing` 명령 예시는 현재 사용하는 프로젝트 루트 경로로 해석한다.

- 개발: Windows 11 또는 macOS Apple Silicon, Python 3.12, FastAPI, SQLite 또는 PostgreSQL
- 실전 권장: Ubuntu Server 또는 안정적인 고정 실행 PC, Python 3.12, PostgreSQL
- 시간대: `Asia/Seoul`
- 프로세스 관리: systemd/supervisor 또는 동등한 Windows 서비스 관리자
- 운영 구성: API, KRX batch, KIS realtime, signal, Qwen decision, Risk Guard, OMS, reconciler, alert worker
- 운영 원칙: 프로세스는 자동 복구할 수 있지만 주문은 reconciliation 없이 자동 재전송하지 않는다.

실제 키가 담긴 `.env`, 로컬 DB, 로그, 토큰 캐시는 커밋하지 않는다. 저장소에는 마스킹된 `.env.example`만 유지한다.

Mac mini M4로 이관할 때는 `.venv/`, 캐시, 로컬 SQLite DB, 로그, 토큰 캐시를 재사용하지 말고 macOS에서 Python 3.12 가상환경을 새로 만든다. 상세 절차는 `docs/mac_mini_m4_handoff_2026-07-23.md`를 따른다.
