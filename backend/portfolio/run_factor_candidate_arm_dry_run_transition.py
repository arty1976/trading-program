"""P9N CLI: preflight/apply/export the P8U ARM_DRY_RUN transition."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.db import get_db_session
from backend.portfolio.factor_candidate_arm_dry_run_transition_applier import (
    apply_arm_dry_run_transition,
    load_stored_readiness,
    preflight_arm_dry_run_transition_apply,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_contracts import (
    arm_dry_run_transition_authorization_from_document,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_export import (
    export_arm_dry_run_transition_apply_json,
    render_arm_dry_run_transition_apply_markdown,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyEvidence,
    ArmDryRunTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    ranking_activation_p8t_gate_from_document,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLIED: 0,
    ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLY_BLOCKED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9N apply the P8U ARM_DRY_RUN transition (no rollout/order path)"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for command in ("preflight", "apply"):
        item = subparsers.add_parser(command)
        item.add_argument("--authorization-json", required=True, help="P9M export JSON")
        item.add_argument("--activation-journal-path", required=True, help="P8U journal")
        item.add_argument(
            "--authorization-journal-path",
            required=True,
            help="P9M NSAA authorization journal",
        )
        item.add_argument(
            "--source-gate-json",
            required=True,
            help="P8T gate JSON required by the existing P8U machine",
        )
        item.add_argument("--operator", required=True, help="Applier (must be approver)")
        item.add_argument("--reason", help="Operator reason recorded on the transition")
        item.add_argument("--apply-manifest-path", help="P9N apply evidence manifest")
        item.add_argument("--output-json")
        item.add_argument("--output-md")
        item.add_argument("--json", action="store_true")

    export = subparsers.add_parser("export")
    export.add_argument("--evidence-json", required=True, help="P9N evidence JSON")
    export.add_argument("--output-json")
    export.add_argument("--output-md")
    export.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(
        marker in message
        for marker in ("unsafe", "secret", "token", "raw", "broker", "forbidden")
    ):
        return 4
    if "not_found" in message or "not found" in message:
        return 2
    return 3


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        command = getattr(args, "command", None) or ("apply" if getattr(args, "apply", False) else "preflight")
        if command == "export":
            return _run_export(args)

        authorization = _load_authorization(args.authorization_json)
        source_gate = _load_source_gate(args.source_gate_json)

        if command == "preflight":
            activation_error = False
            try:
                transitions = read_ranking_activation_journal(args.activation_journal_path)
            except Exception:
                transitions = []
                activation_error = True
            authorization_error = False
            try:
                authorization_state = replay_new_rollout_start_authorization_journal(
                    args.authorization_journal_path
                )
            except Exception:
                authorization_state = None
                authorization_error = True
            async with get_db_session() as session:
                stored = await load_stored_readiness(
                    session, authorization, activation_lineage=transitions, now=now
                )
            preflight = preflight_arm_dry_run_transition_apply(
                authorization,
                activation_transitions=transitions,
                authorization_state=authorization_state,
                stored_readiness=stored,
                source_gate=source_gate,
                applier_operator_name=args.operator,
                now=now,
                authorization_journal_error=authorization_error,
                activation_journal_error=activation_error,
            )
            _emit(
                {
                    "mode": "preflight",
                    "authorization_id": authorization.authorization_id,
                    "readiness_id": authorization.readiness_id,
                    "blocked": preflight.blocked,
                    "authorization_still_authorized": (
                        preflight.authorization_still_authorized
                    ),
                    "authorization_within_ttl": preflight.authorization_within_ttl,
                    "authorization_journal_replay_verified": (
                        preflight.authorization_journal_replay_verified
                    ),
                    "readiness_verified": preflight.readiness_verified,
                    "activation_binding_verified": (
                        preflight.activation_binding_verified
                    ),
                    "lineage_verified": preflight.lineage_verified,
                    "source_gate_verified": preflight.source_gate_verified,
                    "applier_is_approver": preflight.applier_is_approver,
                    "observed_pre_apply_state": preflight.observed_state.value,
                    "observed_pre_apply_output_mode": (
                        preflight.observed_output_mode.value
                    ),
                    "observed_pre_apply_head": preflight.observed_head,
                    "transition_applied": False,
                    "arm_dry_run_applied": False,
                    "dry_run_armed": False,
                    "rollout_started": False,
                    "shadow_activated": False,
                    "reason_codes": sorted(preflight.reason_codes),
                }
            )
            return 1 if preflight.blocked else 0

        if command != "apply":
            raise RuntimeError(f"unknown command: {command}")

        async with get_db_session() as session:
            result = await apply_arm_dry_run_transition(
                session,
                authorization,
                activation_journal_path=args.activation_journal_path,
                authorization_journal_path=args.authorization_journal_path,
                source_gate=source_gate,
                applier_operator_name=args.operator,
                reason=args.reason or f"P9N apply of {authorization.authorization_id}",
                now=now,
                apply_manifest_path=args.apply_manifest_path,
            )
        evidence = result.evidence
        _write_exports(args, evidence)
        _emit(
            {
                "mode": "apply",
                "apply_id": evidence.apply_id,
                "status": evidence.status.value,
                "authorization_id": evidence.authorization_id,
                "readiness_id": evidence.readiness_id,
                "applied_transition_id": evidence.applied_transition_id,
                "resulting_activation_state": (
                    evidence.resulting_activation_state.value
                    if evidence.resulting_activation_state
                    else None
                ),
                "resulting_output_mode": (
                    evidence.resulting_output_mode.value
                    if evidence.resulting_output_mode
                    else None
                ),
                "transition_applied": evidence.transition_applied,
                "arm_dry_run_applied": evidence.arm_dry_run_applied,
                "dry_run_armed": evidence.dry_run_armed,
                "rollout_started": False,
                "shadow_activated": False,
                "ranking_replacement_blocked": True,
                "order_oms_kis_broker_calls": 0,
                "reason_codes": evidence.reason_codes,
            }
        )
        return _EXIT[evidence.status]

    except Exception as exc:
        _emit(
            {
                "status": "ERROR",
                "error": type(exc).__name__,
                "reason": str(exc)[:300],
            }
        )
        return _classify_error(exc)


def _load_authorization(path: str) -> Any:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return arm_dry_run_transition_authorization_from_document(document)


def _load_source_gate(path: str) -> Any:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return ranking_activation_p8t_gate_from_document(document)


def _load_evidence(path: str) -> ArmDryRunTransitionApplyEvidence:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return ArmDryRunTransitionApplyEvidence.model_validate(
        document.get("arm_dry_run_transition_apply", document)
    )


def _write_exports(args: argparse.Namespace, evidence: ArmDryRunTransitionApplyEvidence) -> None:
    if getattr(args, "output_json", None):
        target = Path(args.output_json)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                export_arm_dry_run_transition_apply_json(evidence),
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    if getattr(args, "output_md", None):
        target = Path(args.output_md)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            render_arm_dry_run_transition_apply_markdown(evidence), encoding="utf-8"
        )


def _run_export(args: argparse.Namespace) -> int:
    evidence = _load_evidence(args.evidence_json)
    _write_exports(args, evidence)
    _emit(
        {
            "mode": "export",
            "apply_id": evidence.apply_id,
            "status": evidence.status.value,
            "transition_applied": evidence.transition_applied,
            "arm_dry_run_applied": evidence.arm_dry_run_applied,
            "dry_run_armed": evidence.dry_run_armed,
            "rollout_started": False,
            "shadow_activated": False,
            "order_oms_kis_broker_calls": 0,
        }
    )
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
