# Qwen-Harness Pointer: K-Stock Quant Auto-Trading

목표: 안전 모듈 우선의 한국 개별주식 현물 자동매매 시스템 구현

## 1. 실행 방법

### Windows PowerShell

```powershell
# 최초 환경 점검 및 자동매매 P0 기반 시스템 기동
.\run-harness.ps1 -Task "P0 기반 구축"

# 특정 중단 지점부터 재개 실행
.\run-harness.ps1 -Task "P0 기반 구축" -Resume
```

### Python CLI 직접 실행

```bash
python qwen_orchestrator.py "P0 기반 구축"
```

### macOS / Linux shell

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python qwen_orchestrator.py "P0 기반 구축"
python qwen_orchestrator.py --resume "P0 기반 구축"
```

`run-harness.ps1`은 Windows PowerShell 실행기다. macOS에서는 위처럼 Python CLI를 직접 사용한다.

## 2. 에이전트 및 모델 매핑 정보

본 하네스의 7개 에이전트 역할은 모두 OpenRouter의 `z-ai/glm-5.2` 모델을 사용합니다. 역할별 책임과 파일 소유 경계는 분리하되 모델은 단일 모델로 고정합니다.

| 에이전트 | 매핑 모델 | 소유 영역 및 주요 임무 |
| :--- | :--- | :--- |
| **supervisor** | `z-ai/glm-5.2` | 전체 작업 지시서(`TaskOrder`) 발행 및 3-Gate 승인 통제. 코드 작성 금지 |
| **architect** | `z-ai/glm-5.2` | 모듈 인터페이스, Pydantic 스키마 및 DB DDL 설계 명세 작성 |
| **coder-core** | `z-ai/glm-5.2` | `backend/config.py`, `backend/main.py`, `backend/run_trading_day.py`, `backend/db/`, `db/`. 설정·진입점·DB 인프라 구축 |
| **coder-data** | `z-ai/glm-5.2` | `backend/data/`, `backend/universe/`. 데이터 수집 및 Data Quality Guard 구축 |
| **coder-oms** | `z-ai/glm-5.2` | `backend/execution/`, `backend/ai/`, `backend/risk/`. OMS 및 Risk Guard 구축 |
| **tester** | `z-ai/glm-5.2` | `backend/tests/`. Coder 구현 후 pytest 기반 실패 경로 우선 테스트 파일 생성. 실제 판정은 로컬 pytest가 수행 |
| **auditor** | `z-ai/glm-5.2` | 읽기 전용. `AGENTS.md` Trading Safety 규칙 준수 여부 정밀 감사 |

## 3. 하네스 변경 이력

| 날짜 | 변경 사항 | 대상 | 사유 |
| :--- | :--- | :--- | :--- |
| 2026-06-11 | 초기 하네스 빌드 완료 | 전체 | 시스템 최초 구성 |
| 2026-06-23 | 전체 에이전트 모델을 `z-ai/glm-5.2`로 통일 | 모델 매핑 | OpenRouter 기본 모델을 GLM-5.2로 전환 |
| 2026-06-11 | NO-GO 안전 보완 및 13개 테스트 통과 | 테스트/게이트/스키마/데이터 | 테스트 생성 순서, 승인 예시, Git 범위, 단계 연속성 fail-closed 강화 |
