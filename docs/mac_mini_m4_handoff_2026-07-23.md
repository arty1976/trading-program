# Mac mini M4 Migration Handoff (2026-07-23)

## Current Goal

- Move this project from the Windows development workspace to a Mac mini M4 and continue development there.
- Preserve the current P9U source state and safety context.
- Recreate the Python environment on macOS instead of copying Windows runtime artifacts.

## Source State To Preserve

- Windows source path checked: `C:\Users\ryujo\OneDrive\Documents\quant_investing`.
- Current branch checked before this handoff: `codex/p9u-shadow-active-dual-write-capture-readiness-gate`.
- Current P9U source commit checked before this handoff: `a5ca9ee feat(kis): implement P9U shadow dual-write capture readiness gate`.
- Working tree was clean before adding this handoff documentation.
- The current branch has no upstream shown by `git branch -vv`; a plain clone from `origin` may not contain it unless the branch is pushed or the full `.git` directory is copied.

## Windows Prep Verification

- `python -m compileall -q backend db` passed on Windows.
- `python -m pytest <P9U test files> -W error -q` passed on Windows: `34 passed in 121.44s`.
- `python -m alembic -c db/alembic.ini current` reported `036_shadow_active_dual_write_capture_readiness_gate (head)`.
- `python backend/main.py --selfcheck` passed on Windows: `SELFCHECK PASSED`.
- `git diff --check` reported only local line-ending conversion warnings from Windows git configuration.

## Files And Artifacts

- Tracked project files are the source of truth.
- Do not copy `.venv/`, `.pytest_cache/`, `__pycache__/`, or other cache directories as reusable runtime state.
- Ignored local artifacts observed on Windows:
  - `db/trading.db` (local SQLite dev DB)
  - `state/audit_log.txt` (local audit output)
- Do not commit or casually move real `.env`, account numbers, API keys, KIS tokens, OpenRouter keys, token caches, logs, reports, or other secret-bearing runtime files.
- If the local dev DB or audit log is needed for manual inspection, transfer it separately as non-source evidence and keep it out of git.

## macOS Bootstrap

Run these from the project root on the Mac mini:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m compileall -q backend db
python -m pytest backend/tests/test_p9u_*.py -W error -q
python -m pytest -q
python -m alembic -c db/alembic.ini upgrade head
python backend/main.py --selfcheck
```

If `python3.12` is not installed on macOS, install Python 3.12 first and rerun the bootstrap. The project relies on `tzdata` and `zoneinfo` for `Asia/Seoul`; keep timezone-aware behavior intact.

## Cross-Platform Notes

- `run-harness.ps1` is Windows PowerShell oriented. On macOS, call the orchestrator directly:

```bash
source .venv/bin/activate
python qwen_orchestrator.py "P0 기반 구축"
python qwen_orchestrator.py --resume "P0 기반 구축"
```

- Windows-only `asyncio.WindowsSelectorEventLoopPolicy()` calls are guarded by `sys.platform == "win32"` in the current code paths found during migration prep.
- Several docs still contain historical Windows paths such as `D:\quant_investing`; on macOS, treat them as examples and use the Mac project root instead.

## Mac mini Agent Prompt

Use this prompt for the Mac mini agent after the project is present on macOS:

```text
너는 Mac mini M4에서 이 `quant_investing` 저장소를 이어받는 Codex 에이전트다.

먼저 저장소 루트의 `AGENTS.md`, `project.md`, `README.md`, 그리고 `docs/mac_mini_m4_handoff_2026-07-23.md`를 읽어라. 장기 컨텍스트는 개인 메모리에 저장하지 말고 필요하면 `project.md`에 짧은 handoff 형식으로 기록한다.

목표는 Windows에서 작성된 현재 P9U 브랜치 상태를 macOS/Apple Silicon 개발 환경에서 재현하고 검증하는 것이다. 현재 핵심 브랜치는 `codex/p9u-shadow-active-dual-write-capture-readiness-gate`, 핵심 커밋은 `a5ca9ee`다. 단, 이 브랜치는 Windows에서 upstream이 없었으므로 Mac에서 `git status --short --branch`, `git branch -vv`, `git log -1 --oneline --decorate`로 실제 이관 상태를 먼저 확인한다.

절대 실거래 모드(`live_approval`, `live_auto`)를 활성화하지 말고, `.env`, 계좌번호, API 키, 토큰 캐시, 로컬 DB, 로그를 커밋하지 않는다. 기본 실행은 `dry_run`/테스트 검증에 한정한다. AI는 주문 API를 직접 호출하지 않으며 모든 주문 경로는 Safety Guard, Operator Approval Gate, OMS, Reconciler 경계를 지켜야 한다.

macOS에서 Python 3.12 가상환경을 새로 만들고 `requirements.txt`를 설치한 뒤 다음을 실행해라:

1. `python -m compileall -q backend db`
2. `python -m pytest backend/tests/test_p9u_*.py -W error -q`
3. `python -m pytest -q`
4. `python -m alembic -c db/alembic.ini upgrade head`
5. `python backend/main.py --selfcheck`

검증 결과를 `project.md`에 `현재 목표 / 변경 파일 / 검증 결과 / 다음 단계 / 남은 위험` 형식으로 짧게 기록한다. 검증이 끝나기 전에는 P9V 구현을 시작하지 않는다. 검증이 통과하면 다음 기능 후보는 P9V Dual-Write Capture Authorization Gate이며, P9U READY_CANDIDATE를 소비해 별도 승인 액션만 기록하고 P8V/P8W 캡처 실행은 절대 하지 않는 read-only authorization gate로 설계해야 한다.
```

## Remaining Risks

- If the Mac transfer uses a fresh clone from GitHub, the local P9U branch may be missing until it is pushed or imported by copying the full repository metadata.
- Full pytest on macOS may surface platform-specific path, event loop, or dependency issues that were not present on Windows.
- Local ignored SQLite state was observed on Windows; treat it as disposable dev state unless the operator explicitly needs it for comparison.
