# -*- coding: utf-8 -*-
"""Fail-closed async orchestrator for the Qwen trading harness."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import http.server
import json
import os
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Set, Tuple, Type, TypeVar
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ValidationError

from harness_models import (
    PhasePlan,
    ReviewReport,
    TaskOrder,
    WorkResult,
    normalize_owned_path,
)


SEOUL_TZ = ZoneInfo("Asia/Seoul")
BASE_DIR = Path(__file__).resolve().parent
STATE_DIR = BASE_DIR / "state"
STATE_DIR.mkdir(exist_ok=True)
AUDIT_LOG_FILE = STATE_DIR / "audit_log.txt"
MODEL_MAX = "qwen/qwen3.7-max"
VALID_PHASES = ("P0", "P1", "P2", "P3")


class HarnessSafetyError(RuntimeError):
    """Raised when a fail-closed harness invariant is violated."""


def load_env(base_dir: Path = BASE_DIR) -> None:
    env_file = base_dir / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if separator:
            k = key.strip()
            v = value.strip()
            if k == "OPENROUTER_API_KEY" or k not in os.environ:
                os.environ[k] = v


load_env()

TRADING_MODE = os.environ.get("TRADING_MODE", "dry_run").lower()
if TRADING_MODE not in {"dry_run", "paper_trading"}:
    print(
        "[ERROR] Fail-Closed: the development harness only permits "
        f"dry_run or paper_trading (received {TRADING_MODE}).",
        file=sys.stderr,
    )
    raise SystemExit(1)

KIS_ENV = os.environ.get("KIS_ENV", "").lower()
if KIS_ENV not in {"", "virtual"}:
    print(
        "[ERROR] Fail-Closed: dry_run/paper_trading only permit KIS_ENV=virtual or unset "
        f"(received {KIS_ENV}).",
        file=sys.stderr,
    )
    raise SystemExit(1)

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
LLM_TIMEOUT = int(os.environ.get("LLM_TIMEOUT_SECONDS", "45"))
MAX_REBUILDS = int(os.environ.get("MAX_TASK_REBUILDS", "2"))
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT_AGENTS", "3"))
ENABLE_REST = os.environ.get("ENABLE_REST_APPROVAL", "false").lower() == "true"
REST_PORT = int(os.environ.get("REST_PORT", "8700"))
APPROVAL_TOKEN = os.environ.get("HARNESS_APPROVAL_TOKEN", "secure_default_token")

if ENABLE_REST and APPROVAL_TOKEN == "secure_default_token":
    print(
        "[ERROR] Fail-Closed: configure HARNESS_APPROVAL_TOKEN before enabling REST approval.",
        file=sys.stderr,
    )
    raise SystemExit(1)


def mask_secrets(data: str) -> str:
    if not isinstance(data, str):
        data = str(data)
    masked = data
    
    # 1. Dynamic scanning of environment variables
    for key, value in os.environ.items():
        key_upper = key.upper()
        if any(term in key_upper for term in ("KEY", "SECRET", "TOKEN", "PASSWORD", "PASS", "NO", "URL")):
            if value and len(value) > 4 and value not in ("development", "production", "dry_run", "paper_trading", "kis_virtual", "live_approval", "live_auto", "virtual", "real"):
                masked = masked.replace(value, "********")
                
    # 2. Hardcoded list to ensure critical project secrets are always covered
    for key in (
        "OPENROUTER_API_KEY",
        "KRX_API_KEY",
        "KIS_APP_KEY",
        "KIS_APP_SECRET",
        "KIS_ACCOUNT_NO",
        "KIS_ACCOUNT_PASSWORD",
        "DART_API_KEY",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "HARNESS_APPROVAL_TOKEN",
        "DATABASE_URL"
    ):
        value = os.environ.get(key)
        if value and len(value) > 4:
            masked = masked.replace(value, "********")
            
    # 3. Pattern matching for OpenRouter keys to catch unregistered key leakages
    import re
    masked = re.sub(r'sk-or-v1-[a-zA-Z0-9]+', '********', masked)
    return masked


def write_audit_log(message: str) -> None:
    timestamp = datetime.now(SEOUL_TZ).isoformat()
    masked = mask_secrets(f"[{timestamp}] {message}\n")
    AUDIT_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_LOG_FILE.open("a", encoding="utf-8") as audit_file:
        audit_file.write(masked)
    print(masked.rstrip())


def call_openrouter_sync(messages: list, response_format: dict, model: str) -> dict:
    if not OPENROUTER_API_KEY:
        raise ValueError("OPENROUTER_API_KEY not found in environment")
    payload = {
        "model": model,
        "messages": messages,
        "response_format": response_format,
        "temperature": 0.1,
    }
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/quant-trading/harness",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=LLM_TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


async def detect_json_schema_capability() -> str:
    schema = {
        "name": "capability_check",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"ok": {"type": "boolean"}},
            "required": ["ok"],
            "additionalProperties": False,
        },
    }
    try:
        response = await asyncio.to_thread(
            call_openrouter_sync,
            [{"role": "user", "content": "Respond with ok=true."}],
            {"type": "json_schema", "json_schema": schema},
            MODEL_MAX,
        )
        if response.get("choices"):
            write_audit_log("[Orchestrator] json_schema capability detected.")
            return "json_schema"
    except Exception as exc:
        write_audit_log(
            f"[Orchestrator] json_schema capability check failed: {exc}. "
            "Using json_object fallback."
        )
    return "json_object_fallback"


def _git_lines(base_dir: Path, *args: str) -> list[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=base_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    return [line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()]


def git_commit_checkpoint(task_id: str, files: List[str], base_dir: Path = BASE_DIR) -> bool:
    """Stage only verified task files and fail if the index already contains changes."""
    normalized_files = sorted({normalize_owned_path(path) for path in files})
    if not normalized_files:
        raise HarnessSafetyError(f"Task {task_id} has no verified files to checkpoint")

    pre_staged = _git_lines(base_dir, "diff", "--cached", "--name-only")
    if pre_staged:
        raise HarnessSafetyError(
            "Refusing checkpoint because the Git index already contains changes: "
            + ", ".join(pre_staged)
        )

    changed = _git_lines(base_dir, "status", "--porcelain", "--", *normalized_files)
    if not changed:
        write_audit_log(f"[Git] No task-owned changes to commit for {task_id}.")
        return False

    subprocess.run(["git", "add", "--", *normalized_files], cwd=base_dir, check=True)
    staged = _git_lines(base_dir, "diff", "--cached", "--name-only")
    unexpected = sorted(set(staged) - set(normalized_files))
    if unexpected:
        subprocess.run(["git", "restore", "--staged", "--", *normalized_files], cwd=base_dir, check=False)
        raise HarnessSafetyError("Unexpected files entered the checkpoint: " + ", ".join(unexpected))
    if not staged:
        raise HarnessSafetyError(f"Task {task_id} produced no staged checkpoint content")

    commit_message = f"[harness-checkpoint] Task {task_id} completed and verified"
    try:
        subprocess.run(["git", "commit", "-m", commit_message], cwd=base_dir, check=True)
    except Exception:
        subprocess.run(
            ["git", "restore", "--staged", "--", *normalized_files],
            cwd=base_dir,
            check=False,
        )
        raise
    write_audit_log(f"[Git] Checkpoint commit created: {commit_message}")
    return True


class SecureApprovalHandler(http.server.BaseHTTPRequestHandler):
    orchestrator: Optional["QwenOrchestrator"] = None

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_POST(self) -> None:
        if self.path != "/approve":
            self.send_response(404)
            self.end_headers()
            return
        if self.headers.get("Authorization") != f"Bearer {APPROVAL_TOKEN}":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"Unauthorized")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if self.orchestrator is None:
                raise HarnessSafetyError("Approval server is not attached to an orchestrator")
            success, message = self.orchestrator.receive_external_approval(
                data.get("phase_id"), data.get("state_hash"), method="REST"
            )
            self.send_response(200 if success else 400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {"status": "APPROVED" if success else "REJECTED", "message": message}
                ).encode("utf-8")
            )
        except Exception as exc:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(mask_secrets(str(exc)).encode("utf-8"))


def run_rest_server(orchestrator: "QwenOrchestrator", port: int) -> None:
    SecureApprovalHandler.orchestrator = orchestrator
    server = http.server.HTTPServer(("127.0.0.1", port), SecureApprovalHandler)
    write_audit_log(f"[REST Server] Listening on http://127.0.0.1:{port}/approve")
    try:
        server.serve_forever()
    finally:
        server.server_close()


ModelT = TypeVar("ModelT", bound=BaseModel)


class QwenOrchestrator:
    def __init__(
        self,
        resume: bool = False,
        base_dir: Path = BASE_DIR,
        state_dir: Optional[Path] = None,
    ) -> None:
        self.resume = resume
        self.base_dir = base_dir.resolve()
        self.state_dir = (state_dir or (self.base_dir / "state")).resolve()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.phase_file = self.state_dir / "phase.json"
        self.approvals_file = self.state_dir / "consumed_approvals.json"
        self.schema_mode = "json_object_fallback"
        self.current_phase = self.load_phase()
        self.active_tasks: Dict[str, dict] = {}
        self.active_gate_checks: Dict[str, str] = {}
        self.task_written_files: Dict[str, Set[str]] = {}
        self.task_rebuild_counts: Dict[str, int] = {}
        self.sem = asyncio.Semaphore(MAX_CONCURRENT)

        self.approval_event = asyncio.Event()
        self.approval_success = False
        self.approval_message = ""
        self.active_state_hash = ""
        self.approval_loop: Optional[asyncio.AbstractEventLoop] = None
        self.approval_lock = threading.Lock()
        self.approval_finalized = False
        self.consumed_approvals = self.load_consumed_approvals()

        self.agents = {
            "supervisor": MODEL_MAX,
            "architect": MODEL_MAX,
            "coder-core": MODEL_MAX,
            "coder-data": MODEL_MAX,
            "coder-oms": MODEL_MAX,
            "tester": MODEL_MAX,
            "auditor": MODEL_MAX,
        }

    def load_phase(self) -> str:
        if not self.phase_file.exists():
            return "P0"
        try:
            phase = json.loads(self.phase_file.read_text(encoding="utf-8"))["phase"]
        except (OSError, KeyError, json.JSONDecodeError) as exc:
            raise HarnessSafetyError(f"Invalid persisted phase state: {exc}") from exc
        if phase not in (*VALID_PHASES, "COMPLETE"):
            raise HarnessSafetyError(f"Unknown persisted phase: {phase}")
        return phase

    def save_phase(self) -> None:
        self._write_json_atomic(self.phase_file, {"phase": self.current_phase})

    def load_consumed_approvals(self) -> Set[str]:
        if not self.approvals_file.exists():
            return set()
        try:
            values = json.loads(self.approvals_file.read_text(encoding="utf-8"))
            return {str(value) for value in values}
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise HarnessSafetyError(f"Invalid approval replay state: {exc}") from exc

    def save_consumed_approvals(self) -> None:
        self._write_json_atomic(self.approvals_file, sorted(self.consumed_approvals))

    @staticmethod
    def _write_json_atomic(path: Path, data: object) -> None:
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            mask_secrets(json.dumps(data, indent=2, ensure_ascii=False)), encoding="utf-8"
        )
        os.replace(temporary, path)

    def load_agent_prompt(self, agent_name: str) -> str:
        path = self.base_dir / ".qwen" / "agents" / f"{agent_name}.md"
        return path.read_text(encoding="utf-8") if path.exists() else f"Agent: {agent_name}"

    def load_skill_prompt(self, skill_name: str) -> str:
        path = self.base_dir / ".qwen" / "skills" / skill_name / "SKILL.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def save_task_state(self, task_id: str, state_type: str, data: dict) -> None:
        self._write_json_atomic(self.state_dir / f"{task_id}_{state_type}.json", data)

    def load_task_state(self, task_id: str, state_type: str) -> Optional[dict]:
        path = self.state_dir / f"{task_id}_{state_type}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    async def get_qwen_inference(
        self, messages: list, schema: dict, model: str
    ) -> str:
        response_format: dict = {"type": "json_object"}
        if self.schema_mode == "json_schema":
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.get("title", "ResponseSchema"),
                    "strict": True,
                    "schema": schema,
                },
            }
        response = await asyncio.to_thread(
            call_openrouter_sync, messages, response_format, model
        )
        choices = response.get("choices", [])
        if not choices:
            raise ValueError(f"Invalid API response structure: {response}")
        return choices[0]["message"]["content"]

    async def run_agent_inference(
        self,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict,
        model: str,
    ) -> dict:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        for attempt in range(3):
            try:
                raw_output = await self.get_qwen_inference(messages, schema, model)
                return json.loads(raw_output)
            except (
                json.JSONDecodeError,
                ValueError,
                urllib.error.HTTPError,
                urllib.error.URLError,
                socket.timeout,
                TimeoutError,
            ) as exc:
                write_audit_log(
                    f"[Warning] Inference failed for {agent_name}: {exc}. "
                    f"Attempts remaining: {2 - attempt}"
                )
                if attempt == 2:
                    raise
                await asyncio.sleep(2)
        raise AssertionError("unreachable")

    async def run_agent_role(
        self, agent_name: str, system_prompt: str, user_prompt: str, schema: dict
    ) -> dict:
        async with self.sem:
            return await self.run_agent_inference(
                agent_name,
                system_prompt,
                user_prompt,
                schema,
                self.agents.get(agent_name, MODEL_MAX),
            )

    async def run_agent_model(
        self,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        model_type: Type[ModelT],
    ) -> ModelT:
        for attempt in range(3):
            raw_result = await self.run_agent_role(
                agent_name, system_prompt, user_prompt, model_type.model_json_schema()
            )
            try:
                return model_type.model_validate(raw_result)
            except ValidationError as exc:
                write_audit_log(
                    f"[Warning] Schema validation failed for {agent_name}: {exc}. "
                    f"Attempts remaining: {2 - attempt}"
                )
                if attempt == 2:
                    raise HarnessSafetyError(
                        f"{agent_name} failed schema validation after three attempts"
                    ) from exc
        raise AssertionError("unreachable")

    def _load_validated_state(
        self, task_id: str, state_type: str, model_type: Type[ModelT]
    ) -> Optional[ModelT]:
        data = self.load_task_state(task_id, state_type)
        if data is None:
            return None
        try:
            return model_type.model_validate(data)
        except ValidationError as exc:
            write_audit_log(
                f"[Resume] Ignoring invalid {state_type} state for {task_id}: {exc}"
            )
            return None

    @staticmethod
    def _path_in_roots(path: str, roots: List[str]) -> bool:
        candidate = PurePosixPath(path)
        return any(
            candidate == PurePosixPath(root) or PurePosixPath(root) in candidate.parents
            for root in roots
        )

    def validate_work_result(
        self,
        result: WorkResult,
        task_id: str,
        expected_agent: str,
        allowed_roots: List[str],
    ) -> List[str]:
        if result.task_id != task_id:
            raise HarnessSafetyError(
                f"Result task_id mismatch: expected {task_id}, received {result.task_id}"
            )
        if result.agent != expected_agent:
            raise HarnessSafetyError(
                f"Result agent mismatch: expected {expected_agent}, received {result.agent}"
            )
        if result.status != "DONE":
            raise HarnessSafetyError(
                f"{expected_agent} returned {result.status}: {result.blocking_reason or result.notes}"
            )
        contents = result.file_contents or {}
        changed_files = [normalize_owned_path(path) for path in result.changed_files]
        content_files = [normalize_owned_path(path) for path in contents]
        if not changed_files or set(changed_files) != set(content_files):
            raise HarnessSafetyError(
                "changed_files must be non-empty and exactly match file_contents keys"
            )
        unauthorized = [
            path for path in changed_files if not self._path_in_roots(path, allowed_roots)
        ]
        if unauthorized:
            raise HarnessSafetyError(
                f"Unauthorized {expected_agent} output paths: {', '.join(unauthorized)}"
            )
        return sorted(changed_files)

    def _assert_target_available(self, task_id: str, path: str, expected: str) -> None:
        if path in self.task_written_files.setdefault(task_id, set()):
            return
        status = _git_lines(
            self.base_dir, "status", "--porcelain", "--untracked-files=all", "--", path
        )
        full_path = (self.base_dir / path).resolve()
        if status and (not full_path.exists() or full_path.read_text(encoding="utf-8") != expected):
            raise HarnessSafetyError(
                f"Refusing to overwrite pre-existing uncommitted content: {path}"
            )

    def write_result_files(
        self, task_id: str, result: WorkResult, allowed_roots: List[str]
    ) -> List[str]:
        files = self.validate_work_result(
            result, task_id, result.agent, allowed_roots
        )
        contents = result.file_contents or {}
        for path in files:
            full_path = (self.base_dir / path).resolve()
            if not full_path.is_relative_to(self.base_dir):
                raise HarnessSafetyError(f"Path traversal detected: {path}")
            content = contents[path]
            self._assert_target_available(task_id, path, content)
            full_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = full_path.with_suffix(full_path.suffix + f".{task_id}.tmp")
            temporary.write_text(content, encoding="utf-8")
            os.replace(temporary, full_path)
            self.task_written_files[task_id].add(path)
            write_audit_log(f"[Orchestrator] Wrote verified task file: {path}")
        return files

    def coder_skills(self, coder_name: str) -> str:
        skills = ["codegen-standards", "trading-safety"]
        if coder_name == "coder-core":
            skills.append("db-schema")
        if coder_name in {"coder-data", "coder-oms"}:
            skills.append("kis-api")
        return "\n".join(self.load_skill_prompt(skill) for skill in skills)

    @staticmethod
    def route_architect_order(order: TaskOrder) -> str:
        if any(path.startswith(("backend/data", "backend/universe")) for path in order.owned_paths):
            return "coder-data"
        if any(
            path.startswith(("backend/execution", "backend/ai", "backend/risk"))
            for path in order.owned_paths
        ):
            return "coder-oms"
        return "coder-core"

    def run_pytest(self, test_files: Optional[List[str]] = None) -> Tuple[bool, str]:
        cmd = [sys.executable, "-m", "pytest", "-q"]
        if test_files:
            cmd.extend(test_files)
        result = subprocess.run(
            cmd,
            cwd=self.base_dir,
            capture_output=True,
            text=True,
        )
        output = (result.stdout + "\n" + result.stderr).strip()
        if result.returncode == 5:
            write_audit_log(
                "[Tester Error] pytest collected no tests; treating this as a hard failure."
            )
        return result.returncode == 0, output

    def get_workspace_context(self) -> str:
        context_parts = []
        for target_dir in ["backend", "db"]:
            dir_path = self.base_dir / target_dir
            if not dir_path.exists():
                continue
            for root, dirs, files in os.walk(dir_path):
                if "tests" in dirs:
                    dirs.remove("tests")
                if "migrations" in dirs:
                    dirs.remove("migrations")
                for file in files:
                    if file.endswith(".py") and not file.startswith("."):
                        full_path = Path(root) / file
                        rel_path = full_path.relative_to(self.base_dir).as_posix()
                        try:
                            content = full_path.read_text(encoding="utf-8")
                            context_parts.append(f"=== {rel_path} ===\n{content}")
                        except Exception as exc:
                            write_audit_log(f"[Warning] Failed to read {rel_path} for context: {exc}")
        return "\n\n".join(context_parts)

    async def process_task(
        self, task_id: str, description: str, target_agent: str, owned_paths: List[str]
    ) -> None:
        self.task_rebuild_counts.setdefault(task_id, 0)
        self.task_written_files.setdefault(task_id, set())
        order = self._load_validated_state(task_id, "order", TaskOrder) if self.resume else None
        if order is None:
            order = TaskOrder(
                task_id=task_id,
                phase=self.current_phase,
                agent=target_agent,
                goal=description,
                owned_paths=owned_paths,
                design_refs=[],
                design_specs_ref=None,
                io_contract="Strict Pydantic JSON contracts and repository-relative file manifests",
                definition_of_done=[
                    "Implementation files satisfy the task goal",
                    "Generated tests pass under the repository Python interpreter",
                    "Trading safety audit returns MERGE",
                ],
                pytest_cmd=f"{sys.executable} -m pytest -q",
                forbidden=[
                    "live trading enablement",
                    "writes outside owned_paths",
                    "bypassing risk, approval, OMS, or reconciliation gates",
                ],
            )
            self.save_task_state(task_id, "order", order.model_dump())

        for attempt in range(MAX_REBUILDS + 1):
            use_resume = self.resume and attempt == 0
            try:
                await self._execute_task_attempt(order, use_resume=use_resume)
                return
            except Exception as exc:
                self.task_rebuild_counts[task_id] = attempt
                self.active_tasks[task_id]["status"] = "FAILED"
                write_audit_log(
                    f"[Orchestrator] Task {task_id} attempt {attempt + 1} failed: {exc}"
                )
                if attempt >= MAX_REBUILDS:
                    self.active_tasks[task_id]["status"] = "BLOCKED"
                    raise HarnessSafetyError(
                        f"Task {task_id} exhausted {MAX_REBUILDS} rebuilds: {exc}"
                    ) from exc
                write_audit_log(
                    f"[Orchestrator] Rebuilding {task_id} "
                    f"({attempt + 1}/{MAX_REBUILDS})."
                )

    async def _execute_task_attempt(self, order: TaskOrder, use_resume: bool) -> None:
        task_id = order.task_id
        coder_name = order.agent
        if order.agent == "architect":
            architect_result = (
                self._load_validated_state(task_id, "architect_result", WorkResult)
                if use_resume
                else None
            )
            if architect_result is None:
                workspace_context = self.get_workspace_context()
                architect_result = await self.run_agent_model(
                    "architect",
                    self.load_agent_prompt("architect")
                    + "\n"
                    + self.load_skill_prompt("db-schema"),
                    f"Existing Workspace Code:\n{workspace_context}\n\n"
                    f"Create a design specification for this goal: {order.goal}\n\n"
                    "CRITICAL: DO NOT attempt to use tools or call functions like `run_command` or output any Anthropic/Bedrock tool-use blocks (e.g. `{'type': 'tool_use', ...}`). You are NOT running in an interactive agent loop. You must return ONLY a single JSON object conforming to the requested Pydantic schema.",
                    WorkResult,
                )
                self.save_task_state(
                    task_id, "architect_result", architect_result.model_dump()
                )
            if architect_result.status != "DONE":
                raise HarnessSafetyError(
                    f"Architect returned {architect_result.status}: "
                    f"{architect_result.blocking_reason or architect_result.notes}"
                )
            order.design_specs_ref = f"state/{task_id}_architect_result.json"
            coder_name = self.route_architect_order(order)
            order.agent = coder_name
            self.save_task_state(task_id, "order", order.model_dump())

        coder_result = (
            self._load_validated_state(task_id, "coder_result", WorkResult)
            if use_resume
            else None
        )
        if coder_result is None:
            workspace_context = self.get_workspace_context()
            coder_result = await self.run_agent_model(
                coder_name,
                self.load_agent_prompt(coder_name) + "\n" + self.coder_skills(coder_name),
                json.dumps(
                    {
                        "task_order": order.model_dump(),
                        "instruction": (
                            f"Implement the task. In your return JSON structure:\n"
                            f"1. The `task_id` MUST be exactly '{task_id}'.\n"
                            f"2. The `agent` MUST be exactly '{coder_name}'.\n"
                            f"3. The `status` MUST be exactly 'DONE' (or 'FAILED' or 'BLOCKED'). DO NOT use 'SUCCESS' or any other value.\n"
                            f"4. The `pytest_passed` MUST be a boolean (true or false).\n"
                            f"5. The `notes` MUST be a string providing notes about your implementation.\n"
                            f"6. All paths in `changed_files` and keys of `file_contents` MUST be subpaths of: {order.owned_paths}. Writing to any paths outside these (especially 'tests/...') is strictly forbidden.\n"
                            f"7. `changed_files` must exactly equal `file_contents` keys.\n"
                            "8. If implementing configuration/settings, ensure that `Settings` supports all 5 trading modes: 'dry_run', 'paper_trading', 'kis_virtual', 'live_approval', 'live_auto', and KIS_ENV supports 'virtual', 'real', and '' (empty string), exactly matching Section 5.3 matrix of the design.\n"
                            "Return every changed file and its complete content.\n\n"
                            "CRITICAL: DO NOT attempt to use tools or call functions like `run_command` or output any Anthropic/Bedrock tool-use blocks (e.g. `{'type': 'tool_use', ...}`). You are NOT running in an interactive agent loop. You must return ONLY a single JSON object conforming to the requested Pydantic schema."
                        ),
                        "existing_workspace_code": workspace_context,
                    },
                    ensure_ascii=False,
                ),
                WorkResult,
            )
            self.save_task_state(task_id, "coder_result", coder_result.model_dump())
        self.validate_work_result(
            coder_result, task_id, coder_name, order.owned_paths
        )
        coder_files = self.write_result_files(task_id, coder_result, order.owned_paths)

        implementation_context = "\n\n".join(
            f"=== {path} ===\n{(self.base_dir / path).read_text(encoding='utf-8')}"
            for path in coder_files
        )
        tester_result = (
            self._load_validated_state(task_id, "tester_result", WorkResult)
            if use_resume
            else None
        )
        if tester_result is None:
            workspace_context = self.get_workspace_context()
            tester_result = await self.run_agent_model(
                "tester",
                self.load_agent_prompt("tester")
                + "\n"
                + self.load_skill_prompt("testing"),
                (
                    f"Create focused pytest files under backend/tests only. In your return JSON structure:\n"
                    f"1. The `task_id` MUST be exactly '{task_id}'.\n"
                    f"2. The `agent` MUST be exactly 'tester'.\n"
                    f"3. The `status` MUST be exactly 'DONE' (or 'FAILED' or 'BLOCKED'). DO NOT use 'SUCCESS' or any other value.\n"
                    f"4. The `pytest_passed` MUST be a boolean (true or false).\n"
                    f"5. The `notes` MUST be a string providing notes about your implementation.\n"
                    f"6. All paths in `changed_files` and keys of `file_contents` MUST be subpaths of: ['backend/tests'].\n"
                    f"7. `changed_files` must exactly equal `file_contents` keys.\n"
                    f"Task: {order.goal}\nDefinition of done: {order.definition_of_done}\n"
                    f"Existing Workspace Code:\n{workspace_context}\n\n"
                    f"Implementation:\n{implementation_context}\n\n"
                    "CRITICAL: DO NOT attempt to use tools or call functions like `run_command` or output any Anthropic/Bedrock tool-use blocks (e.g. `{'type': 'tool_use', ...}`). You are NOT running in an interactive agent loop. You must return ONLY a single JSON object conforming to the requested Pydantic schema."
                ),
                WorkResult,
            )
            self.save_task_state(task_id, "tester_result", tester_result.model_dump())
        self.validate_work_result(
            tester_result, task_id, "tester", ["backend/tests"]
        )
        tester_files = self.write_result_files(
            task_id, tester_result, ["backend/tests"]
        )

        tests_passed, pytest_output = self.run_pytest(test_files=tester_files)
        write_audit_log(
            f"[Tester] pytest completed for {task_id}; passed={tests_passed}."
        )

        all_files = sorted(set(coder_files + tester_files))
        audit_context = "\n\n".join(
            f"=== {path} ===\n{(self.base_dir / path).read_text(encoding='utf-8')}"
            for path in all_files
        )
        audit_report = (
            self._load_validated_state(task_id, "audit_report", ReviewReport)
            if use_resume
            else None
        )
        if audit_report is None:
            workspace_context = self.get_workspace_context()
            audit_report = await self.run_agent_model(
                "auditor",
                self.load_agent_prompt("auditor")
                + "\n"
                + self.load_skill_prompt("trading-safety"),
                (
                    f"Audit every supplied implementation and test file. A single failed check "
                    f"requires REJECT. In your return JSON structure:\n"
                    f"1. The `task_id` MUST be exactly '{task_id}'.\n"
                    f"2. The `verdict` MUST be either 'MERGE' or 'REJECT'.\n"
                    f"3. The `checks` MUST be a list of objects, where each object has EXACTLY these three fields: `item`, `verdict`, and `file_line`. DO NOT add any other fields like `detail` or `comments` to the objects inside the `checks` list.\n"
                    f"   - `item`: (string) description of the check\n"
                    f"   - `verdict`: 'PASS' or 'FAIL'\n"
                    f"   - `file_line`: (string) the file path and line number/range checked\n"
                    f"Physical pytest passed: {tests_passed}\nOutput:\n{pytest_output}\n\n"
                    f"Existing Workspace Code:\n{workspace_context}\n\n"
                    f"Files:\n{audit_context}\n\n"
                    "CRITICAL: DO NOT attempt to use tools or call functions like `run_command` or output any Anthropic/Bedrock tool-use blocks (e.g. `{'type': 'tool_use', ...}`). You are NOT running in an interactive agent loop. You must return ONLY a single JSON object conforming to the requested Pydantic schema."
                ),
                ReviewReport,
            )
            self.save_task_state(task_id, "audit_report", audit_report.model_dump())

        if not tests_passed:
            raise HarnessSafetyError(f"Physical pytest failed:\n{pytest_output}")
        if audit_report.verdict != "MERGE":
            failures = [
                f"{check.item} ({check.file_line})"
                for check in audit_report.checks
                if check.verdict == "FAIL"
            ]
            raise HarnessSafetyError("Safety audit rejected: " + ", ".join(failures))

        self.active_tasks[task_id].update(
            {
                "status": "COMPLETED",
                "pytest_output": pytest_output,
                "auditor_output": json.dumps(
                    audit_report.model_dump(), ensure_ascii=False, sort_keys=True
                ),
                "written_files": all_files,
            }
        )
        write_audit_log(f"[Orchestrator] Task {task_id} completed successfully.")

    def run_gate_command(self, command: List[str], label: str) -> str:
        result = subprocess.run(
            command,
            cwd=self.base_dir,
            capture_output=True,
            text=True,
        )
        output = (result.stdout + "\n" + result.stderr).strip()
        if result.returncode != 0:
            raise HarnessSafetyError(
                f"{label} failed with exit code {result.returncode}:\n{output}"
            )
        write_audit_log(f"[Gate Checklist] {label} passed.")
        return output

    def run_required_gate_checks(self) -> Dict[str, str]:
        checks = {
            "pytest": self.run_gate_command(
                [sys.executable, "-m", "pytest", "-q"], "full pytest suite"
            )
        }
        if self.current_phase == "P0":
            main_file = self.base_dir / "backend" / "main.py"
            if not main_file.exists():
                raise HarnessSafetyError("P0 requires backend/main.py --selfcheck")
            checks["selfcheck"] = self.run_gate_command(
                [sys.executable, str(main_file), "--selfcheck"], "P0 selfcheck"
            )
        elif self.current_phase == "P1":
            runner = self.base_dir / "backend" / "run_trading_day.py"
            if not runner.exists():
                raise HarnessSafetyError(
                    "P1 requires backend/run_trading_day.py --mode dry_run"
                )
            checks["dry_run"] = self.run_gate_command(
                [sys.executable, str(runner), "--mode", "dry_run"],
                "P1 dry_run day cycle",
            )
        return checks

    def compute_phase_state_hash(self) -> str:
        task_payload: dict = {}
        for task_id in sorted(self.active_tasks):
            task = self.active_tasks[task_id]
            file_hashes = {}
            for path in sorted(task.get("written_files", [])):
                full_path = self.base_dir / path
                if not full_path.is_file():
                    raise HarnessSafetyError(
                        f"Verified phase file disappeared before approval: {path}"
                    )
                file_hashes[path] = hashlib.sha256(full_path.read_bytes()).hexdigest()
            task_payload[task_id] = {
                "status": task.get("status"),
                "pytest_output": task.get("pytest_output", ""),
                "auditor_output": task.get("auditor_output", ""),
                "files": file_hashes,
            }
        payload = {
            "phase": self.current_phase,
            "tasks": task_payload,
            "gate_checks": self.active_gate_checks,
        }
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    async def evaluate_phase_transition(self) -> None:
        incomplete = [
            task_id
            for task_id, task in self.active_tasks.items()
            if task.get("status") != "COMPLETED"
        ]
        if incomplete:
            raise HarnessSafetyError(
                "Phase contains incomplete tasks: " + ", ".join(sorted(incomplete))
            )

        self.active_gate_checks = self.run_required_gate_checks()
        self.active_state_hash = self.compute_phase_state_hash()
        write_audit_log(
            f"[Gate] Automated checks passed for {self.current_phase}; "
            f"state hash={self.active_state_hash}"
        )
        if not await self.await_operator_approval(
            self.current_phase, self.active_state_hash
        ):
            raise HarnessSafetyError(
                f"Phase approval rejected: {self.approval_message}"
            )

        current_hash = self.compute_phase_state_hash()
        if current_hash != self.active_state_hash:
            raise HarnessSafetyError(
                "Phase files changed after approval; refusing checkpoint"
            )
        for task_id in sorted(self.active_tasks):
            if self.compute_phase_state_hash() != self.active_state_hash:
                raise HarnessSafetyError(
                    "Phase files changed during checkpoint creation; refusing remaining commits"
                )
            git_commit_checkpoint(
                task_id,
                self.active_tasks[task_id].get("written_files", []),
                self.base_dir,
            )
        self.advance_phase()

    async def await_operator_approval(self, phase_id: str, state_hash: str) -> bool:
        self.approval_loop = asyncio.get_running_loop()
        self.approval_event.clear()
        with self.approval_lock:
            self.approval_success = False
            self.approval_message = ""
            self.approval_finalized = False
        threading.Thread(
            target=self.cli_input_worker,
            args=(phase_id, state_hash),
            daemon=True,
        ).start()
        write_audit_log(
            "[Gate] Awaiting operator approval through CLI or authenticated REST."
        )
        await self.approval_event.wait()
        return self.approval_success

    def _signal_approval_event(self) -> None:
        if self.approval_loop and self.approval_loop.is_running():
            self.approval_loop.call_soon_threadsafe(self.approval_event.set)
        else:
            self.approval_event.set()

    def cli_input_worker(self, phase_id: str, state_hash: str) -> None:
        try:
            print("\n" + "=" * 70)
            print(" OPERATOR PHASE TRANSITION GATE")
            print(f" Target Phase: {phase_id}")
            print(f" Verification Hash: {state_hash}")
            print("=" * 70)
            answer = input("Approve phase transition? (yes/no): ").strip().lower()
            if answer in {"yes", "y"}:
                success, message = self.receive_external_approval(
                    phase_id, state_hash, method="CLI"
                )
                if not success:
                    print(f"[CLI Gate Reject] {message}")
            else:
                self.receive_external_rejection(
                    f"Operator rejected via CLI: {answer}"
                )
        except Exception as exc:
            self.receive_external_rejection(f"CLI input exception: {exc}")

    def receive_external_approval(
        self, phase_id: str, state_hash: str, method: str
    ) -> Tuple[bool, str]:
        with self.approval_lock:
            if self.approval_finalized:
                return False, "Approval process has already finalized."
            if phase_id != self.current_phase:
                return (
                    False,
                    f"Incorrect phase. Current={self.current_phase}, requested={phase_id}",
                )
            if state_hash != self.active_state_hash:
                return False, "Stale approval token: state hash mismatch."
            try:
                current_hash = self.compute_phase_state_hash()
            except HarnessSafetyError as exc:
                return False, str(exc)
            if current_hash != state_hash:
                return False, "Stale approval token: verified files changed."
            token_key = f"{phase_id}:{state_hash}"
            if token_key in self.consumed_approvals:
                return False, "Replay protection: approval token already consumed."
            self.consumed_approvals.add(token_key)
            self.save_consumed_approvals()
            self.approval_success = True
            self.approval_message = f"Phase approved via {method}."
            self.approval_finalized = True
        self._signal_approval_event()
        write_audit_log(
            f"[Audit Log] Phase transition approved: phase={phase_id}, method={method}"
        )
        return True, self.approval_message

    def receive_external_rejection(self, reason: str) -> None:
        with self.approval_lock:
            if self.approval_finalized:
                return
            self.approval_success = False
            self.approval_message = reason
            self.approval_finalized = True
        self._signal_approval_event()

    def advance_phase(self) -> None:
        phase_map = {"P0": "P1", "P1": "P2", "P2": "P3", "P3": "COMPLETE"}
        next_phase = phase_map[self.current_phase]
        write_audit_log(
            f"[Orchestrator] Advancing phase {self.current_phase} -> {next_phase}"
        )
        self.current_phase = next_phase
        self.save_phase()

    async def start(self, initial_task: str) -> None:
        if self.current_phase == "COMPLETE":
            raise HarnessSafetyError("All harness phases are already complete")
        self.schema_mode = await detect_json_schema_capability()
        write_audit_log(
            f"[Orchestrator] Active structured output mode: {self.schema_mode}"
        )
        if ENABLE_REST:
            threading.Thread(
                target=run_rest_server, args=(self, REST_PORT), daemon=True
            ).start()

        plan = (
            self._load_validated_state("phase_plan", self.current_phase, PhasePlan)
            if self.resume
            else None
        )
        if plan is None:
            plan = await self.run_agent_model(
                "supervisor",
                self.load_agent_prompt("supervisor"),
                (
                    f"Create the complete PhasePlan for {self.current_phase}.\n"
                    f"Domain goal: {initial_task}\n\n"
                    "CRITICAL RULES FOR JSON STRUCTURE:\n"
                    "1. The root JSON object MUST contain exactly ONE key: \"tasks\". DO NOT include keys like \"phase\", \"goal\", or \"domain_goal\" at the root level.\n"
                    "2. The value of \"tasks\" MUST be a list of TaskPlanItem objects.\n"
                    "3. Each TaskPlanItem object must have EXACTLY these four fields: \"task_id\", \"description\", \"owned_paths\", \"agent\".\n\n"
                    "RULES FOR AGENTS & PATHS:\n"
                    "1. The 'agent' field must be one of: 'coder-core', 'coder-data', 'coder-oms'. DO NOT use 'architect'. Assign tasks directly to the coders.\n"
                    "2. DO NOT create overlapping owned_paths between tasks! If Task A owns 'backend/config.py', no other task can own 'backend/config.py'.\n"
                    "3. All paths in 'owned_paths' must be allowed for the assigned agent. Ownership of paths in 'docs', 'tests', 'state', or '.' is strictly forbidden. DO NOT assign paths starting with 'docs/' or 'tests/'.\n"
                    "Role path allowlists (owned_paths must be subpaths of these):\n"
                    "  - coder-core: ['backend/config.py', 'backend/main.py', 'backend/run_trading_day.py', 'backend/db', 'backend/logging_utils', 'backend/utils', 'db']\n"
                    "  - coder-data: ['backend/data', 'backend/universe']\n"
                    "  - coder-oms: ['backend/execution', 'backend/ai', 'backend/risk']"
                ),
                PhasePlan,
            )
            self.save_task_state("phase_plan", self.current_phase, plan.model_dump())

        for task in plan.tasks:
            self.active_tasks[task.task_id] = {
                "owned_paths": task.owned_paths,
                "agent": task.agent,
                "description": task.description,
                "status": "PENDING",
            }
        outcomes = await asyncio.gather(
            *(
                self.process_task(
                    task.task_id, task.description, task.agent, task.owned_paths
                )
                for task in plan.tasks
            ),
            return_exceptions=True,
        )
        failures = [str(outcome) for outcome in outcomes if isinstance(outcome, Exception)]
        if failures:
            raise HarnessSafetyError("Phase task failures:\n" + "\n".join(failures))
        await self.evaluate_phase_transition()


def main() -> int:
    parser = argparse.ArgumentParser(description="Qwen-Harness Orchestrator CLI")
    parser.add_argument("task", nargs="+", help="Phase implementation goal")
    parser.add_argument("--resume", action="store_true", help="Resume validated state")
    arguments = parser.parse_args()
    orchestrator = QwenOrchestrator(resume=arguments.resume)
    try:
        asyncio.run(orchestrator.start(" ".join(arguments.task)))
    except KeyboardInterrupt:
        write_audit_log("[Orchestrator] Terminated by user.")
        return 130
    except Exception as exc:
        write_audit_log(f"[Orchestrator] Fail-closed termination: {exc}")
        print(mask_secrets(str(exc)), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
