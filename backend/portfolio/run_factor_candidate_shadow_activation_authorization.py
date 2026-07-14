"""P9R CLI for shadow-activation authorization (never applies ACTIVATE_SHADOW).

Governance is SINGLE_OPERATOR_TWO_STEP. ``action INITIATE`` and ``action CONFIRM``
are separate command executions by the same designated operator principal: a single
invocation can never both initiate and confirm, and there is no co-operator.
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
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.db import get_db_session
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_export import (
    export_shadow_activation_authorization_json,
    render_shadow_activation_authorization_markdown,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_gate import (
    evaluate_shadow_activation_authorization,
    make_shadow_activation_authorization_action,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    append_shadow_activation_authorization_action,
    replay_shadow_activation_authorization_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationActionType,
    ShadowActivationAuthorizationPolicy,
    ShadowActivationAuthorizationStatus,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
    ShadowActivationReadinessRepository,
)


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED: 0,
    ShadowActivationAuthorizationStatus.AUTHORIZATION_PENDING: 2,
    ShadowActivationAuthorizationStatus.AUTHORIZATION_AWAITING_CONFIRMATION: 2,
    ShadowActivationAuthorizationStatus.AUTHORIZATION_REJECTED: 1,
    ShadowActivationAuthorizationStatus.AUTHORIZATION_WITHDRAWN: 1,
    ShadowActivationAuthorizationStatus.AUTHORIZATION_EXPIRED: 1,
    ShadowActivationAuthorizationStatus.AUTHORIZATION_BLOCKED: 1,
}

EXIT_OK = 0
EXIT_CLOSED = 1
EXIT_PENDING = 2
EXIT_RUNTIME = 3
EXIT_UNSAFE = 4
EXIT_COOLDOWN = 5


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9R single-operator shadow activation authorization gate"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("action", "Append one INITIATE / CONFIRM / REJECT / WITHDRAW action"),
        ("status", "Replay the journal and derive the current status"),
        ("export", "Export secret-safe authorization JSON / Markdown"),
    ):
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("--readiness-id", required=True, help="P9Q SARE readiness id")
        sub.add_argument(
            "--journal-path", required=True, help="P9R SHAA authorization journal"
        )
        sub.add_argument(
            "--activation-journal-path", required=True, help="Live P8U journal"
        )
        sub.add_argument("--policy-json", help="Custom governance policy JSON")
        sub.add_argument(
            "--designated-operator", help="Designated operator principal id"
        )
        sub.add_argument("--cooldown-seconds", type=int)
        sub.add_argument("--ttl-seconds", type=int)
        sub.add_argument(
            "--now",
            help=(
                "Timezone-aware ISO-8601 evaluation instant. Defaults to the wall "
                "clock; injected explicitly so cooldown and TTL are reproducible."
            ),
        )
        sub.add_argument("--json", action="store_true")
        if name == "action":
            sub.add_argument(
                "--action",
                required=True,
                choices=[item.value for item in ShadowActivationAuthorizationActionType],
            )
            sub.add_argument(
                "--operator-principal",
                required=True,
                help="Operator principal id performing this single action",
            )
            sub.add_argument("--operator-display-name")
            sub.add_argument("--reason", required=True)
        if name == "export":
            sub.add_argument("--output-json")
            sub.add_argument("--output-md")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if "cooldown" in message:
        return EXIT_COOLDOWN
    if any(
        marker in message
        for marker in (
            "unsafe",
            "secret",
            "token",
            "raw",
            "broker_order",
            "forbidden",
            "mismatch",
            "not_ready",
            "drift",
            "not_aware",
            "closed",
            "duplicate",
            "expired",
            "already",
            "timestamp",
            "required",
            "corrupt",
            "chain",
            "sequence",
        )
    ):
        return EXIT_UNSAFE
    return EXIT_RUNTIME


def _load_policy(args: argparse.Namespace) -> ShadowActivationAuthorizationPolicy | None:
    if getattr(args, "policy_json", None):
        document = json.loads(Path(args.policy_json).read_text(encoding="utf-8"))
        return ShadowActivationAuthorizationPolicy.model_validate(document)
    if not getattr(args, "designated_operator", None):
        return None
    payload: dict[str, Any] = {
        "designated_operator_principal_id": args.designated_operator
    }
    if getattr(args, "cooldown_seconds", None) is not None:
        payload["minimum_confirmation_delay_seconds"] = args.cooldown_seconds
    if getattr(args, "ttl_seconds", None) is not None:
        payload["authorization_ttl_seconds"] = args.ttl_seconds
    return ShadowActivationAuthorizationPolicy.model_validate(payload)


async def _load_readiness(readiness_id: str, *, now: datetime, live_lineage):
    async with get_db_session() as session:
        return await ShadowActivationReadinessRepository(
            session
        ).get_shadow_activation_readiness(
            readiness_id,
            now=now,
            live_activation_lineage=live_lineage,
        )


def _resolve_now(raw: str | None) -> datetime:
    if not raw:
        return datetime.now(KST)
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("P9R_NOW_NOT_AWARE")
    return value


async def run_cli(args: argparse.Namespace) -> int:
    try:
        now = _resolve_now(getattr(args, "now", None))
    except Exception as exc:
        _emit({"error": "P9R_NOW_NOT_AWARE", "reason": str(exc)[:120]})
        return EXIT_RUNTIME
    try:
        live_lineage = read_ranking_activation_journal(args.activation_journal_path)
        policy = _load_policy(args)
        stored = await _load_readiness(
            args.readiness_id, now=now, live_lineage=live_lineage
        )
        if stored is None:
            _emit({"status": "NOT_FOUND", "readiness_id": args.readiness_id})
            return EXIT_PENDING

        journal_state = replay_shadow_activation_authorization_journal(
            args.journal_path
        )
        effective_policy = journal_state.governance_policy or policy
        if effective_policy is None:
            _emit({"error": "P9R_POLICY_REQUIRED"})
            return EXIT_RUNTIME

        if args.command == "action":
            action = ShadowActivationAuthorizationActionType(args.action)
            if policy is None:
                policy = effective_policy
            record = make_shadow_activation_authorization_action(
                stored,
                action,
                now=now,
                operator_principal_id=args.operator_principal,
                operator_display_name=args.operator_display_name,
                reason=args.reason,
                policy=policy,
                journal_state=journal_state,
                live_activation_lineage=live_lineage,
            )
            append_shadow_activation_authorization_action(args.journal_path, record)
            _emit(
                {
                    "action": action.value,
                    "action_id": record.action_id,
                    "readiness_id": record.binding.readiness_id,
                    "operator_principal_id": (
                        record.operator_action.operator_principal_id
                    ),
                    "governance_mode": record.governance_policy.governance_mode.value,
                    "recorded_at": record.operator_action.recorded_at.isoformat(),
                    "single_operator_two_step": True,
                    "two_person_approval": False,
                    "transition_applied": False,
                    "activate_shadow_applied": False,
                    "shadow_activated": False,
                }
            )
            return EXIT_OK

        evidence = evaluate_shadow_activation_authorization(
            stored,
            journal_state=journal_state,
            activation_lineage=live_lineage,
            now=now,
            policy=policy,
        )
        if args.command == "export":
            if args.output_json:
                target = Path(args.output_json)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(
                        export_shadow_activation_authorization_json(evidence),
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
                    render_shadow_activation_authorization_markdown(evidence),
                    encoding="utf-8",
                )
        _emit(
            {
                "authorization_id": evidence.authorization_id,
                "status": evidence.status.value,
                "lifecycle": evidence.lifecycle.value,
                "governance_mode": evidence.governance_mode.value,
                "designated_operator_principal_id": (
                    evidence.designated_operator_principal_id
                ),
                "readiness_id": evidence.readiness_id,
                "readiness_status": evidence.readiness_status,
                "completed_confirmation_count": evidence.completed_confirmation_count,
                "required_confirmation_count": evidence.required_confirmation_count,
                "initiated_at": _stamp(evidence.initiated_at),
                "earliest_confirm_at": _stamp(evidence.earliest_confirm_at),
                "confirmed_at": _stamp(evidence.confirmed_at),
                "expires_at": _stamp(evidence.expires_at),
                "cooldown_satisfied": evidence.cooldown_satisfied,
                "authorization_within_ttl": evidence.authorization_within_ttl,
                "same_principal_verified": evidence.same_principal_verified,
                "readiness_verified": evidence.readiness_verified,
                "activation_binding_verified": evidence.activation_binding_verified,
                "source_gate_verified": evidence.source_gate_verified,
                "lineage_verified": evidence.lineage_verified,
                "observed_activation_state": (
                    evidence.observed_activation_state.value
                ),
                "observed_output_mode": evidence.observed_output_mode.value,
                "observed_activation_head": evidence.observed_activation_head,
                "shadow_activation_authorized": evidence.shadow_activation_authorized,
                "transition_applied": False,
                "activate_shadow_applied": False,
                "shadow_activated": False,
                "ranking_replacement_blocked": True,
                "order_oms_kis_network_calls": 0,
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


def _stamp(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
