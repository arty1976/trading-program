import pytest
from pydantic import ValidationError

from harness_models import PhasePlan, ReviewReport, WorkResult


def test_phase_plan_rejects_parent_child_path_overlap() -> None:
    with pytest.raises(ValidationError, match="owned path overlap"):
        PhasePlan.model_validate(
            {
                "tasks": [
                    {
                        "task_id": "data-parent",
                        "description": "Own data package",
                        "owned_paths": ["backend/data"],
                        "agent": "coder-data",
                    },
                    {
                        "task_id": "data-child",
                        "description": "Own nested loader",
                        "owned_paths": ["backend/data/loader.py"],
                        "agent": "coder-data",
                    },
                ]
            }
        )


def test_phase_plan_rejects_agent_path_escape() -> None:
    with pytest.raises(ValidationError, match="allowlist"):
        PhasePlan.model_validate(
            {
                "tasks": [
                    {
                        "task_id": "bad-data",
                        "description": "Attempt OMS ownership",
                        "owned_paths": ["backend/execution/orders.py"],
                        "agent": "coder-data",
                    }
                ]
            }
        )


def test_work_result_normalizes_manifest_paths() -> None:
    result = WorkResult.model_validate(
        {
            "task_id": "core",
            "agent": "coder-core",
            "status": "DONE",
            "changed_files": ["backend\\config.py"],
            "file_contents": {"backend\\config.py": "VALUE = 1\n"},
            "pytest_passed": False,
            "notes": "generated",
        }
    )

    assert result.changed_files == ["backend/config.py"]
    assert result.file_contents == {"backend/config.py": "VALUE = 1\n"}


def test_review_report_rejects_merge_with_failed_check() -> None:
    with pytest.raises(ValidationError, match="verdict must be REJECT"):
        ReviewReport.model_validate(
            {
                "task_id": "audit",
                "checks": [
                    {
                        "item": "No live bypass",
                        "verdict": "FAIL",
                        "file_line": "backend/main.py:1",
                    }
                ],
                "verdict": "MERGE",
            }
        )
