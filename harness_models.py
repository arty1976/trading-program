# -*- coding: utf-8 -*-
"""Qwen-Harness Pydantic message schemas and safety invariants."""

from pathlib import PurePosixPath
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


PhaseName = Literal["P0", "P1", "P2", "P3"]
ImplementationAgent = Literal["architect", "coder-core", "coder-data", "coder-oms"]

AGENT_ALLOWED_PATHS: dict[str, tuple[str, ...]] = {
    "coder-core": (
        "backend/config.py",
        "backend/main.py",
        "backend/run_trading_day.py",
        "backend/db",
        "backend/logging_utils",
        "backend/utils",
        "db",
    ),
    "coder-data": ("backend/data", "backend/universe"),
    "coder-oms": ("backend/execution", "backend/ai", "backend/risk"),
}


class StrictMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

FORBIDDEN_OWNED_ROOTS = {
    ".",
    ".qwen",
    "state",
    "docs",
    "tests",
}

FORBIDDEN_HARNESS_FILES = {
    "AGENTS.md",
    "README.md",
    "QWEN.md",
    "harness_models.py",
    "project.md",
    "qwen_orchestrator.py",
    "run-harness.ps1",
}


def normalize_owned_path(raw_path: str) -> str:
    """Return a normalized repository-relative path or raise ValueError."""
    path_text = raw_path.strip().replace("\\", "/")
    if not path_text:
        raise ValueError("owned_paths must not contain empty paths")

    path = PurePosixPath(path_text)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"owned path must stay inside the repository: {raw_path}")

    normalized = path.as_posix().rstrip("/")
    if normalized in {"", "."}:
        raise ValueError("repository-wide ownership is forbidden")

    first_part = path.parts[0]
    if first_part in FORBIDDEN_OWNED_ROOTS or normalized in FORBIDDEN_HARNESS_FILES:
        raise ValueError(f"harness/control path ownership is forbidden: {raw_path}")
    return normalized


def paths_overlap(left: str, right: str) -> bool:
    """Return True when either path owns the other path or directory."""
    left_path = PurePosixPath(left)
    right_path = PurePosixPath(right)
    return left_path == right_path or left_path in right_path.parents or right_path in left_path.parents


def path_allowed_for_agent(agent: str, path: str) -> bool:
    """Validate a path against the selected implementation role."""
    candidate_agents = AGENT_ALLOWED_PATHS if agent == "architect" else {agent: AGENT_ALLOWED_PATHS[agent]}
    for allowed_paths in candidate_agents.values():
        for allowed in allowed_paths:
            if path == allowed or path.startswith(f"{allowed}/"):
                return True
    return False


class TaskPlanItem(StrictMessage):
    task_id: str = Field(..., min_length=1, pattern=r"^[A-Za-z0-9_-]+$")
    description: str = Field(..., min_length=1)
    owned_paths: List[str] = Field(..., min_length=1)
    agent: ImplementationAgent

    @field_validator("owned_paths")
    @classmethod
    def validate_owned_paths(cls, paths: List[str], info) -> List[str]:
        normalized = [normalize_owned_path(path) for path in paths]
        if len(normalized) != len(set(normalized)):
            raise ValueError("owned_paths must not contain duplicates")

        agent = info.data.get("agent")
        if agent and any(not path_allowed_for_agent(agent, path) for path in normalized):
            raise ValueError(f"owned_paths contain paths outside the {agent} allowlist")
        return normalized

    @model_validator(mode="after")
    def validate_agent_paths(self) -> "TaskPlanItem":
        if any(not path_allowed_for_agent(self.agent, path) for path in self.owned_paths):
            raise ValueError(f"owned_paths contain paths outside the {self.agent} allowlist")
        return self


class PhasePlan(StrictMessage):
    tasks: List[TaskPlanItem] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_plan(self) -> "PhasePlan":
        task_ids = [task.task_id for task in self.tasks]
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("PhasePlan contains duplicate task_id values")

        owned: list[tuple[str, str]] = []
        for task in self.tasks:
            for path in task.owned_paths:
                for other_task_id, other_path in owned:
                    if paths_overlap(path, other_path):
                        raise ValueError(
                            f"owned path overlap between {other_task_id}:{other_path} "
                            f"and {task.task_id}:{path}"
                        )
                owned.append((task.task_id, path))
        return self


class TaskOrder(StrictMessage):
    """Supervisor-issued implementation task contract."""

    task_id: str = Field(..., min_length=1, pattern=r"^[A-Za-z0-9_-]+$")
    phase: PhaseName
    agent: ImplementationAgent
    goal: str = Field(..., min_length=1)
    owned_paths: List[str] = Field(..., min_length=1)
    design_refs: List[str]
    design_specs_ref: Optional[str] = None
    io_contract: str = Field(..., min_length=1)
    definition_of_done: List[str] = Field(..., min_length=1)
    pytest_cmd: str = Field(..., min_length=1)
    forbidden: List[str] = Field(..., min_length=1)

    @field_validator("owned_paths")
    @classmethod
    def normalize_task_paths(cls, paths: List[str]) -> List[str]:
        normalized = [normalize_owned_path(path) for path in paths]
        if len(normalized) != len(set(normalized)):
            raise ValueError("owned_paths must not contain duplicates")
        return normalized

    @model_validator(mode="after")
    def validate_agent_paths(self) -> "TaskOrder":
        if any(not path_allowed_for_agent(self.agent, path) for path in self.owned_paths):
            raise ValueError(f"owned_paths contain paths outside the {self.agent} allowlist")
        return self


class WorkResult(StrictMessage):
    """Generated implementation or test-file result."""

    task_id: str
    agent: str
    status: Literal["DONE", "BLOCKED", "FAILED"]
    changed_files: List[str]
    file_contents: Optional[Dict[str, str]] = None
    pytest_passed: bool = Field(
        description=(
            "Advisory agent self-report only; the orchestrator's physical pytest exit code "
            "is authoritative"
        )
    )
    notes: str
    blocking_reason: Optional[str] = None

    @model_validator(mode="after")
    def validate_result(self) -> "WorkResult":
        if self.status in {"BLOCKED", "FAILED"} and not self.blocking_reason:
            raise ValueError("BLOCKED/FAILED results require blocking_reason")
        self.changed_files = [normalize_owned_path(path) for path in self.changed_files]
        if len(self.changed_files) != len(set(self.changed_files)):
            raise ValueError("changed_files must not contain duplicates")
        if self.file_contents is not None:
            normalized_contents: Dict[str, str] = {}
            for path, content in self.file_contents.items():
                normalized_path = normalize_owned_path(path)
                if normalized_path in normalized_contents:
                    raise ValueError("file_contents contains duplicate normalized paths")
                normalized_contents[normalized_path] = content
            self.file_contents = normalized_contents
        return self


class TestReport(StrictMessage):
    task_id: str
    scenarios: List[str]
    failures: List[str]


class AuditCheckItem(StrictMessage):
    item: str
    verdict: Literal["PASS", "FAIL"]
    file_line: str


class ReviewReport(StrictMessage):
    task_id: str
    checks: List[AuditCheckItem] = Field(..., min_length=1)
    verdict: Literal["MERGE", "REJECT"]

    @model_validator(mode="after")
    def enforce_verdict_consistency(self) -> "ReviewReport":
        has_failure = any(check.verdict == "FAIL" for check in self.checks)
        if has_failure and self.verdict != "REJECT":
            raise ValueError("verdict must be REJECT when any audit check fails")
        if not has_failure and self.verdict != "MERGE":
            raise ValueError("verdict must be MERGE when every audit check passes")
        return self
