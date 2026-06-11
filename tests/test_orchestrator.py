import asyncio
import subprocess
import threading
from pathlib import Path

import pytest

from harness_models import WorkResult
from qwen_orchestrator import (
    HarnessSafetyError,
    MODEL_MAX,
    QwenOrchestrator,
    git_commit_checkpoint,
)


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )


def init_repo(repo: Path) -> None:
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "harness-test@example.com")
    git(repo, "config", "user.name", "Harness Test")
    (repo / "README.md").write_text("fixture\n", encoding="utf-8")
    git(repo, "add", "README.md")
    git(repo, "commit", "-qm", "fixture")


def done_result(path: str, content: str = "VALUE = 1\n") -> WorkResult:
    return WorkResult(
        task_id="core",
        agent="coder-core",
        status="DONE",
        changed_files=[path],
        file_contents={path: content},
        pytest_passed=False,
        notes="generated",
    )


def test_all_agents_are_pinned_to_qwen_37_max(tmp_path: Path) -> None:
    orchestrator = QwenOrchestrator(base_dir=tmp_path, state_dir=tmp_path / "state")

    assert set(orchestrator.agents.values()) == {MODEL_MAX}
    assert MODEL_MAX == "qwen/qwen3.7-max"


def test_phase_is_persisted_across_orchestrator_instances(tmp_path: Path) -> None:
    first = QwenOrchestrator(base_dir=tmp_path, state_dir=tmp_path / "state")
    first.advance_phase()
    second = QwenOrchestrator(base_dir=tmp_path, state_dir=tmp_path / "state")

    assert second.current_phase == "P1"


def test_manifest_must_match_file_contents(tmp_path: Path) -> None:
    orchestrator = QwenOrchestrator(base_dir=tmp_path, state_dir=tmp_path / "state")
    result = done_result("backend/config.py")
    result.changed_files.append("backend/utils/extra.py")

    with pytest.raises(HarnessSafetyError, match="exactly match"):
        orchestrator.validate_work_result(
            result, "core", "coder-core", ["backend/config.py"]
        )


def test_writer_refuses_preexisting_uncommitted_target(tmp_path: Path) -> None:
    init_repo(tmp_path)
    target = tmp_path / "backend" / "config.py"
    target.parent.mkdir(parents=True)
    target.write_text("USER_VALUE = 7\n", encoding="utf-8")
    orchestrator = QwenOrchestrator(base_dir=tmp_path, state_dir=tmp_path / "state")

    with pytest.raises(HarnessSafetyError, match="pre-existing uncommitted"):
        orchestrator.write_result_files(
            "core", done_result("backend/config.py"), ["backend/config.py"]
        )

    assert target.read_text(encoding="utf-8") == "USER_VALUE = 7\n"


def test_git_checkpoint_commits_only_verified_files(tmp_path: Path) -> None:
    init_repo(tmp_path)
    (tmp_path / "owned.txt").write_text("owned\n", encoding="utf-8")
    (tmp_path / "unrelated.txt").write_text("unrelated\n", encoding="utf-8")

    assert git_commit_checkpoint("task-1", ["owned.txt"], tmp_path)

    committed = git(tmp_path, "show", "--pretty=format:", "--name-only", "HEAD").stdout.splitlines()
    status = git(tmp_path, "status", "--short").stdout
    assert committed == ["owned.txt"]
    assert "unrelated.txt" in status


def test_git_checkpoint_rejects_pre_staged_user_change(tmp_path: Path) -> None:
    init_repo(tmp_path)
    (tmp_path / "user.txt").write_text("user\n", encoding="utf-8")
    (tmp_path / "owned.txt").write_text("owned\n", encoding="utf-8")
    git(tmp_path, "add", "user.txt")

    with pytest.raises(HarnessSafetyError, match="index already contains"):
        git_commit_checkpoint("task-1", ["owned.txt"], tmp_path)


def test_approval_rejects_file_changed_after_hash(tmp_path: Path) -> None:
    target = tmp_path / "backend" / "config.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    orchestrator = QwenOrchestrator(base_dir=tmp_path, state_dir=tmp_path / "state")
    orchestrator.active_tasks = {
        "core": {
            "status": "COMPLETED",
            "pytest_output": "passed",
            "auditor_output": "MERGE",
            "written_files": ["backend/config.py"],
        }
    }
    orchestrator.active_gate_checks = {"pytest": "passed"}
    orchestrator.active_state_hash = orchestrator.compute_phase_state_hash()
    target.write_text("VALUE = 2\n", encoding="utf-8")

    success, message = orchestrator.receive_external_approval(
        "P0", orchestrator.active_state_hash, method="TEST"
    )

    assert not success
    assert "changed" in message


def test_worker_thread_can_signal_approval_event(tmp_path: Path) -> None:
    target = tmp_path / "backend" / "config.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    orchestrator = QwenOrchestrator(base_dir=tmp_path, state_dir=tmp_path / "state")
    orchestrator.active_tasks = {
        "core": {
            "status": "COMPLETED",
            "pytest_output": "passed",
            "auditor_output": "MERGE",
            "written_files": ["backend/config.py"],
        }
    }
    orchestrator.active_gate_checks = {"pytest": "passed"}
    orchestrator.active_state_hash = orchestrator.compute_phase_state_hash()

    async def scenario() -> None:
        orchestrator.approval_loop = asyncio.get_running_loop()
        worker = threading.Thread(
            target=orchestrator.receive_external_approval,
            args=("P0", orchestrator.active_state_hash, "TEST"),
        )
        worker.start()
        await asyncio.wait_for(orchestrator.approval_event.wait(), timeout=2)
        worker.join(timeout=2)

    asyncio.run(scenario())

    assert orchestrator.approval_success


def test_p0_gate_requires_selfcheck_entrypoint(tmp_path: Path) -> None:
    orchestrator = QwenOrchestrator(base_dir=tmp_path, state_dir=tmp_path / "state")
    orchestrator.run_gate_command = lambda command, label: "passed"  # type: ignore[method-assign]

    with pytest.raises(HarnessSafetyError, match="backend/main.py"):
        orchestrator.run_required_gate_checks()
