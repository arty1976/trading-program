"""P9S CLI: apply the P8U ACTIVATE_SHADOW transition under single-operator governance.

The production governance mode is always SINGLE_OPERATOR_TWO_STEP. This CLI
deliberately exposes no ``--governance-mode``, no ``--co-operator``, and no
``--second-operator``: there is exactly one real operator, and asking for a second
one is not a supported operation.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.db import get_db_session
from backend.portfolio.factor_candidate_activate_shadow_transition_applier import (
    apply_activate_shadow_transition,
    preflight_activate_shadow,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_contracts import (
    activate_shadow_authorization_from_document,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_export import (
    export_activate_shadow_transition_apply_json,
    render_activate_shadow_transition_apply_markdown,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_manifest import (
    read_activate_shadow_transition_apply_manifest,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    ranking_activation_p8t_gate_from_document,
)


EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_NOT_FOUND = 2
EXIT_RUNTIME = 3
EXIT_UNSAFE = 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "P9S single-operator ACTIVATE_SHADOW transition apply "
            "(SINGLE_OPERATOR_TWO_STEP governance)"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("preflight", "Validate every source; mutate nothing"),
        ("apply", "Re-run preflight, then append exactly one ACTIVATE_SHADOW CRAT"),
        ("export", "Export secret-safe apply JSON / Markdown"),
    ):
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("--authorization-json", required=True, help="P9R SHAE document")
        sub.add_argument(
            "--authorization-journal-path", required=True, help="P9R SHAA journal"
        )
        sub.add_argument(
            "--activation-journal-path", required=True, help="Live P8U journal"
        )
        sub.add_argument("--source-gate-json", required=True, help="Current P8T gate")
        sub.add_argument(
            "--now", required=True, help="Timezone-aware ISO-8601 apply instant"
        )
        sub.add_argument("--apply-manifest-path", help="P9S SATE evidence manifest")
        sub.add_argument("--json", action="store_true")
        if name in ("preflight", "apply"):
            sub.add_argument(
                "--operator-principal",
                required=True,
                help="The one canonical operator principal id",
            )
            sub.add_argument("--operator-display-name", help="Audit metadata only")
            sub.add_argument("--reason", required=True)
        if name == "export":
            sub.add_argument("--output-json")
            sub.add_argument("--output-md")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(
        marker in message
        for marker in (
            "unsafe",
            "secret",
            "token",
            "forbidden",
            "mismatch",
            "not_authorized",
            "drift",
            "not_aware",
            "co_operator",
            "dual_operator",
            "invalid",
            "corrupt",
        )
    ):
        return EXIT_UNSAFE
    return EXIT_RUNTIME


def _resolve_now(raw: str) -> datetime:
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("P9S_NOW_NOT_AWARE")
    return value


def _load_json(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _summary(evidence) -> dict[str, Any]:
    return {
        "apply_id": evidence.apply_id,
        "status": evidence.status.value,
        "governance_mode": evidence.governance_mode.value,
        "one_real_operator": True,
        "second_operator_required": False,
        "co_operator_present": False,
        "designated_operator_principal_id": evidence.designated_operator_principal_id,
        "apply_operator_principal_id": evidence.apply_operator_principal_id,
        "initiate_action_id": evidence.initiate_action_id,
        "confirm_action_id": evidence.confirm_action_id,
        "cooldown_satisfied": evidence.cooldown_satisfied,
        "authorization_within_ttl": evidence.authorization_within_ttl,
        "same_principal_verified": evidence.same_principal_verified,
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
        "activate_shadow_applied": evidence.activate_shadow_applied,
        "shadow_active": evidence.shadow_active,
        "adopted_ranking_authoritative": False,
        "ranking_replacement_blocked": True,
        "order_oms_kis_network_calls": 0,
    }


async def run_cli(args: argparse.Namespace) -> int:
    try:
        now = _resolve_now(args.now)
    except Exception as exc:
        _emit({"error": "P9S_NOW_NOT_AWARE", "reason": str(exc)[:120]})
        return EXIT_RUNTIME

    try:
        authorization = activate_shadow_authorization_from_document(
            _load_json(args.authorization_json)
        )
        source_gate = ranking_activation_p8t_gate_from_document(
            _load_json(args.source_gate_json)
        )

        if args.command == "export":
            if not args.apply_manifest_path:
                _emit({"error": "P9S_APPLY_MANIFEST_REQUIRED"})
                return EXIT_RUNTIME
            records = read_activate_shadow_transition_apply_manifest(
                args.apply_manifest_path
            )
            records = [
                item
                for item in records
                if item.authorization_id == authorization.authorization_id
            ]
            if not records:
                _emit({"status": "NOT_FOUND", "authorization_id": authorization.authorization_id})
                return EXIT_NOT_FOUND
            evidence = records[-1]
            if args.output_json:
                target = Path(args.output_json)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(
                        export_activate_shadow_transition_apply_json(evidence),
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            if args.output_md:
                target = Path(args.output_md)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    render_activate_shadow_transition_apply_markdown(evidence),
                    encoding="utf-8",
                )
            _emit(_summary(evidence))
            return (
                EXIT_OK
                if evidence.status
                is ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
                else EXIT_BLOCKED
            )

        async with get_db_session() as session:
            if args.command == "preflight":
                preflight = await preflight_activate_shadow(
                    session,
                    authorization,
                    activation_journal_path=args.activation_journal_path,
                    authorization_journal_path=args.authorization_journal_path,
                    source_gate=source_gate,
                    apply_operator_principal_id=args.operator_principal,
                    now=now,
                )
                _emit(
                    {
                        "command": "preflight",
                        "governance_mode": "SINGLE_OPERATOR_TWO_STEP",
                        "one_real_operator": True,
                        "second_operator_required": False,
                        "blocked": preflight.blocked,
                        "cooldown_satisfied": preflight.cooldown_satisfied,
                        "authorization_within_ttl": preflight.authorization_within_ttl,
                        "same_principal_verified": preflight.same_principal_verified,
                        "readiness_verified": preflight.readiness_verified,
                        "activation_binding_verified": (
                            preflight.activation_binding_verified
                        ),
                        "source_gate_verified": preflight.source_gate_verified,
                        "observed_pre_apply_head": preflight.observed_head,
                        "transition_applied": False,
                        "activate_shadow_applied": False,
                        "mutated": False,
                        "reason_codes": sorted(preflight.reason_codes),
                    }
                )
                return EXIT_BLOCKED if preflight.blocked else EXIT_OK

            result = await apply_activate_shadow_transition(
                session,
                authorization,
                activation_journal_path=args.activation_journal_path,
                authorization_journal_path=args.authorization_journal_path,
                source_gate=source_gate,
                apply_operator_principal_id=args.operator_principal,
                apply_operator_display_name=args.operator_display_name,
                reason=args.reason,
                now=now,
                apply_manifest_path=args.apply_manifest_path,
            )
            _emit(_summary(result.evidence))
            return (
                EXIT_OK
                if result.evidence.status
                is ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
                else EXIT_BLOCKED
            )

    except Exception as exc:
        _emit(
            {
                "status": "ERROR",
                "error": type(exc).__name__,
                "reason": str(exc)[:300],
            }
        )
        return _classify_error(exc)


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
