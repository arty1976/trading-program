"""P8D CLI for versioned risk-policy persistence, review, and safe export."""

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
from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)
from backend.portfolio.kis_virtual_risk_policy_active import (
    resolve_active_risk_policy,
)
from backend.portfolio.kis_virtual_risk_policy_export import (
    export_risk_policy_review_json,
    render_risk_policy_review_markdown,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    KisVirtualRiskPolicyEvidence,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyPersistenceStatus,
)
from backend.portfolio.kis_virtual_risk_policy_repository import (
    VirtualRiskPolicyRepository,
)
from backend.portfolio.kis_virtual_risk_policy_review import summarize_risk_policy


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    RiskPolicyPersistenceStatus.ACTIVE_READY_CANDIDATE: 0,
    RiskPolicyPersistenceStatus.NOT_READY: 2,
    RiskPolicyPersistenceStatus.FAIL: 1,
    RiskPolicyPersistenceStatus.REVOKED: 1,
    RiskPolicyPersistenceStatus.SUPERSEDED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8D no-submit versioned risk-policy persistence and review"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    for name in ("record", "status", "review", "revoke", "supersede", "export", "active"):
        action.add_argument(f"--{name}", action="store_true")
    parser.add_argument("--policy-id")
    parser.add_argument("--new-policy-id")
    parser.add_argument("--policy-version")
    parser.add_argument("--evidence-json")
    parser.add_argument("--operator")
    parser.add_argument("--decision", choices=["APPROVED", "REJECTED"])
    parser.add_argument("--reason")
    parser.add_argument("--format", choices=["json", "md"], default="json")
    parser.add_argument("--output")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _error_code(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in ("unsafe", "forbidden", "secret")):
        return 4
    if any(
        marker in message
        for marker in (
            "mismatch",
            "conflict",
            "revoked",
            "superseded",
            "overlapping",
            "duplicate",
        )
    ):
        return 1
    return 3


def _extract_evidence(document: dict[str, Any]) -> dict[str, Any]:
    assert_operator_package_payload_safe(document)
    payload = (
        document.get("risk_policy_evidence")
        or document.get("kis_virtual_risk_policy")
        or document.get("evidence")
    )
    if not isinstance(payload, dict):
        raise ValueError("P8D_RISK_POLICY_EVIDENCE_REQUIRED")
    return payload


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            repository = VirtualRiskPolicyRepository(session)
            if args.record:
                if not args.evidence_json:
                    raise ValueError("P8D_EVIDENCE_JSON_REQUIRED")
                document = json.loads(
                    Path(args.evidence_json).read_text(encoding="utf-8")
                )
                evidence = KisVirtualRiskPolicyEvidence.model_validate(
                    _extract_evidence(document)
                )
                receipt = await repository.record_policy(evidence, now=now)
                await session.commit()
                stored = await repository.get_policy(evidence.risk_policy_id)
                if stored is None:
                    raise ValueError("P8D_POLICY_NOT_FOUND_AFTER_RECORD")
                _emit(
                    {
                        **receipt.model_dump(mode="json"),
                        "policy_status": stored.policy_status.value,
                        "policy_only": True,
                        "order_submission_allowed": False,
                        "submitted": False,
                        "oms_submit_attempted": False,
                    }
                )
                return _EXIT[stored.policy_status]

            if args.active:
                resolution = await resolve_active_risk_policy(
                    repository, now=now, policy_version=args.policy_version
                )
                _emit(resolution.model_dump(mode="json"))
                return 0 if resolution.resolved else 2

            if not args.policy_id:
                raise ValueError("P8D_POLICY_ID_REQUIRED")
            if args.review:
                if not args.decision:
                    raise ValueError("P8D_REVIEW_DECISION_REQUIRED")
                event = await repository.record_review(
                    args.policy_id,
                    operator_name=args.operator or "",
                    decision=args.decision,
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                _emit(
                    {
                        "review_id": event.review_id,
                        "decision": event.decision.value,
                        "policy_id": event.policy_id,
                        "order_submission_allowed": False,
                    }
                )
            elif args.revoke:
                event = await repository.record_revocation(
                    args.policy_id,
                    operator_name=args.operator or "",
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                _emit(
                    {
                        "revocation_id": event.revocation_id,
                        "policy_id": event.policy_id,
                        "order_submission_allowed": False,
                    }
                )
            elif args.supersede:
                if not args.new_policy_id:
                    raise ValueError("P8D_NEW_POLICY_ID_REQUIRED")
                event = await repository.record_supersession(
                    args.policy_id,
                    args.new_policy_id,
                    operator_name=args.operator or "",
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                _emit(
                    {
                        "supersession_id": event.supersession_id,
                        "old_policy_id": event.old_policy_id,
                        "new_policy_id": event.new_policy_id,
                        "order_submission_allowed": False,
                    }
                )
            stored = await repository.get_policy(args.policy_id)
            if stored is None:
                raise ValueError("P8D_POLICY_NOT_FOUND")
            if args.export:
                content = (
                    render_risk_policy_review_markdown(stored)
                    if args.format == "md"
                    else json.dumps(
                        export_risk_policy_review_json(stored),
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                if args.output:
                    Path(args.output).write_text(content + "\n", encoding="utf-8")
                else:
                    print(content)
            elif args.status:
                _emit(summarize_risk_policy(stored))
            return _EXIT[stored.policy_status]
    except Exception as exc:
        _emit(
            {
                "status": "ERROR",
                "error": type(exc).__name__,
                "reason": str(exc)[:300],
            }
        )
        return _error_code(exc)


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
