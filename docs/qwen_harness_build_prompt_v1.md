# Qwen-Harness 구축 요청 프롬프트 v1 (trading-program)

`qwen-harness` 스킬을 트리거하는 빌드 요청 프롬프트다. 아래 블록 전체를 복사해 Antigravity에서 실행한다. 스킬의 Phase 0~6 워크플로우에 1:1로 대응하도록 작성했다.

---

```text
Qwen 하네스 구축해줘. 대상 도메인과 요구사항은 아래와 같다.

[도메인]
한국 주식시장 개별주식 현물 AI 퀀트 자동매매 시스템. 워크스페이스는
D:\quant_investing-worktrees\trading-program 이며 현재 구현 코드는 없고 설계 문서만 있다.

[Phase 0 — 감사]
.qwen/ 폴더가 없으므로 신규 구축이다. 단, 빌드 전에 반드시 다음 문서를 읽고
도메인 분석의 근거로 사용하라. 이 목록이 설계 정본이며 문서 간 충돌 시 v2의
안전 원칙이 우선한다.
- AGENTS.md (Trading Safety / Runtime Safety 규칙 — 모든 에이전트에 강제)
- project.md, README.md
- docs/quant_ai_stock_selection_trading_automation_concept_v2.md (기준 설계)
- docs/individual_stock_trading_design_addendum_v1.md (종목 단위 매매 계약)
- docs/quant_ai_trading_runtime_environment_design_v1.md (실행 환경, §5.3 모드 매트릭스)
- docs/kis_open_api_implementation_reference_v1.md (KIS 구현 참조)
- docs/ai_decision_codes_v1.md + docs/schemas/ai_decision.schema.json (AI 판단 정본)

[Phase 1 — 도메인 핵심 제약]
- 좋은 종목 선별보다 잘못된 주문 차단이 우선이다. 구현 순서는 v2 §24를 따른다:
  P0 기반(config fail-closed, DB 스키마, 로깅) → P1 안전 코어(Data Quality Guard,
  Order State Machine, Execution Reconciler, AI Decision Validator, Fallback Rule
  Engine, Risk Guard·Kill Switch·Live Gate) → P2 데이터·신호(KRX/DART/KIS 수집,
  Universe, 팩터, 레짐) → P3 운용(OMS 통합, 승인 게이트, 대시보드, 알림, Attribution)
- 실행 모드 enum: dry_run/paper_trading/kis_virtual/live_approval/live_auto.
  기본 dry_run. live_* 경로는 구현하되 Live Gate로 차단. 파생상품 주문 경로 생성 금지.
- 모든 수치 한도는 .env 정책값, 코드 상수 금지. timezone-aware Asia/Seoul만 사용.
- 멱등성: 불변 order_intent_id + 제출별 client_order_id. TTL 만료 주문 폐기.
- KIS 코드는 공식 koreainvestment/open-trading-api 샘플과 API 포털을 참조하되
  직접 주문 호출 코드는 복사 금지. 참조 커밋·샘플 경로·TR ID·확인일을 기록.

[Phase 2 — 팀 아키텍처]
감독자(Supervisor) + 생성-검증(Generate-Verify) 복합 패턴으로 설계하라.
- supervisor가 Phase 계획과 작업 지시서를 발행한다.
- 구현 작업은 fan-out 가능: 소유 경로가 겹치지 않는 모듈(예: data/와 execution/)만
  병렬 배정한다. 같은 경로는 직렬화한다.
- 모든 구현 산출물은 tester → auditor의 2단 검증 파이프라인을 통과해야 머지된다.

[Phase 3 — 에이전트 정의 .qwen/agents/]
다음 7개 에이전트를 생성하라. supervisor, architect, coder-core, coder-data,
coder-oms, tester, auditor의 모델은 모두 OpenRouter `z-ai/glm-5.2`로 고정한다.

1. supervisor.md (qwen3.7-max)
   - Phase 계획 수립, TaskOrder 발행, WorkResult/ReviewReport 취합, 통합 판정.
   - 직접 코드 작성 금지. Phase 전환은 운용자 승인 후에만.
2. architect.md (qwen3.7-max)
   - 모듈 인터페이스·Pydantic 스키마·DB DDL 설계. 폴더 구조 정본은 v2 §23.
   - 산출물은 코드가 아니라 설계 명세(시그니처, 스키마, 상태 전이표)다.
3. coder-core.md (qwen3.7-max)
   - 소유: backend/config.py, backend/db/, db/. config fail-closed(§5.3 매트릭스),
     14개 테이블 SQLAlchemy 모델, 마스킹 로깅, 시간 유틸.
4. coder-data.md (qwen3.7-max)
   - 소유: backend/data/, backend/universe/. Data Quality Guard(결측=NO_TRADE,
     임의 기본값 금지), 생존편향 방지 Universe Builder, 수집기 인터페이스+stub.
5. coder-oms.md (qwen3.7-max)
   - 소유: backend/execution/, backend/ai/, backend/risk/. 주문 상태 머신,
     멱등성, Reconciler(불일치 시 신규 주문 차단), AI Decision Validator
     (스키마+레지스트리 enum 검증), Fallback Rule Engine, Risk Guard·Kill
     Switch·Live Gate. KIS 클라이언트는 인터페이스+가상 구현만.
6. tester.md (qwen3.7-max)
   - 소유: backend/tests/. 구현과 독립적으로 실패 경로 우선 pytest 작성.
     테스트 파일은 WorkResult로 반환하고, 실제 성공 여부는 오케스트레이터가 로컬
     pytest를 실행해 판정한다. 구현 코드는 수정하지 않는다.
7. auditor.md (qwen3.7-max)
   - 전체 읽기 전용. AGENTS.md Trading Safety 위반(Guard 우회, 하드코딩 한도,
     naive datetime, 키 노출, 파생 주문 경로, silent except, 멱등성 누락)을
     파일:라인 단위 PASS/FAIL로 보고. FAIL 1건이라도 있으면 통합 불가.

각 에이전트 정의서에는 기본 구조(핵심 역할, 작업 원칙, 입출력 Pydantic 스키마,
수신/발신 채널, 예외 처리 정책)를 모두 포함하고, 소유 경로 밖 수정 금지를 명시하라.

[에이전트 간 통신 스키마 — Strict JSON]
Pydantic으로 다음 메시지 모델을 정의하고 모든 채널에 강제하라.
- TaskOrder: task_id, phase, agent, goal, owned_paths[], design_refs[](문서§),
  io_contract, definition_of_done[], pytest_cmd, forbidden[]
- WorkResult: task_id, agent, status(DONE/BLOCKED/FAILED), changed_files[],
  pytest_passed(bool, 에이전트 자체 보고용), notes, blocking_reason?. 최종 판정은
  오케스트레이터가 실행한 실제 pytest 종료 코드를 정본으로 사용한다.
- TestReport: 하위 호환용 분석 스키마. 실행 파이프라인의 tester 산출물은 테스트
  파일 전체 내용을 포함한 WorkResult를 사용한다.
- ReviewReport: task_id, checks[](항목, PASS/FAIL, 파일:라인), verdict(MERGE/REJECT)

[Phase 4 — 스킬 셋 .qwen/skills/]
다음 스킬을 생성하라. 500줄 초과 시 references/로 분리(Progressive Disclosure).
- trading-safety/SKILL.md: AGENTS.md 규칙의 코드 수준 체크리스트와 위반 예시.
- codegen-standards/SKILL.md: Python 3.12, pydantic v2, SQLAlchemy 2.0, 구조화
  로깅, Asia/Seoul datetime, 예외 처리(절대 silent except 금지) 모범 코드 샘플.
- kis-api/SKILL.md: docs/kis_open_api_implementation_reference_v1.md 요약,
  공식 샘플 참조·기록 절차, rate limit·토큰 관리 규칙. 주문 TR은 kis_virtual
  승인 전 구현 금지 명시.
- testing/SKILL.md: 실패 경로 우선 pytest 패턴(모드 불일치, 데이터 결측, 중복
  주문, TTL 만료, reconciliation 불일치, 상태 머신 불법 전이) 예제 포함.
- db-schema/SKILL.md: 런타임 §9 14개 테이블 명세와 제약조건(orders의
  client_order_id 유니크, ai_decisions 원문 JSON 보존).

[Phase 5 — qwen_orchestrator.py]
- asyncio 기반. supervisor → (fan-out coder) → tester → auditor → supervisor
  파이프라인을 구동하고, 모든 TaskOrder/WorkResult/리포트를 ./state/에 JSON으로
  영속화하여 중단 지점부터 재개 가능하게 하라.
- OpenRouter 호출은 structured output(JSON Schema)을 강제하고, 파싱 실패 시
  해당 산출물을 폐기 후 재시도(최대 2회), 그래도 실패하면 BLOCKED로 기록하라.
- API 키는 .env에서만 읽고 state/와 로그에 키·계좌정보를 남기지 마라.
- Phase 전환(P0→P1→P2→P3)은 전체 pytest 통과 + auditor MERGE 판정 + 운용자
  승인 입력이 모두 있어야 진행된다.
- P0는 `backend/main.py --selfcheck`, P1은
  `backend/run_trading_day.py --mode dry_run`을 실제 실행하며 SKIPPED 승인을 허용하지 않는다.
- 승인 해시는 실제 작성 파일의 SHA-256을 포함하고, 승인 시점과 각 Git 체크포인트
  직전에 다시 계산한다. 커밋은 검증된 태스크 파일만 정확히 스테이징한다.

[Phase 6 — run-harness.ps1]
- Python 3.12·가상환경·.env 존재(없으면 .env.example 복사 안내)·OPENROUTER_API_KEY
  설정 여부를 확인 후 오케스트레이터를 기동하라.
- -Task 파라미터로 작업 요청을 전달하고, -Resume 스위치로 state/ 재개를 지원하라.

[QWEN.md]
도메인명 "K-Stock Quant Auto-Trading", 목표 한 줄 "안전 모듈 우선의 한국 개별주식
현물 자동매매 시스템 구현"으로 등록하고 변경 이력 표를 초기화하라.

[금지 — 하네스 전체에 강제]
- live_approval/live_auto 활성화 코드, 실계좌 키 사용, 파생상품 주문 경로,
  Risk Guard·Validator 우회, 데이터 실패의 난수/임의값 대체.
- 이 금지 항목은 모든 agents/*.md와 skills/*/SKILL.md에 명시 포함하라.

구축 완료 후: 생성 파일 트리, 에이전트-모델 매핑표, 첫 실행 명령
(.\run-harness.ps1 -Task "P0 기반 구축")을 보고하고 project.md를 갱신하라.
```

---

## 사용 메모

1. 위 블록을 그대로 실행하면 스킬의 Phase 0(감사)부터 시작해 `.qwen/`, `qwen_orchestrator.py`, `run-harness.ps1`, `QWEN.md`가 생성된다.
2. 첫 구동은 `.\run-harness.ps1 -Task "P0 기반 구축"`. Phase 전환마다 운용자 승인이 필요하다.
3. 하네스 진화(델타 반영)는 같은 스킬에 "기존 하네스에 ○○ 에이전트 추가/△△ 스킬 수정" 형태로 요청하면 부분 갱신된다.
4. `state/`는 `.gitignore`에 이미 포함되어 있어 실행 상태가 커밋되지 않는다.
5. Antigravity Agent Manager 기반 수동 오케스트레이션 방식은 `docs/antigravity_qwen_harness_orchestration_prompts_v1.md`를 참조(병행 가능).
