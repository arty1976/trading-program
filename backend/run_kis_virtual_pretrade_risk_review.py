"""P8F CLI for pre-trade risk evaluation persistence, review, and safe export."""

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
from backend.portfolio.kis_virtual_pretrade_risk_models import (
    KisVirtualPretradeRiskEvidence,
)
from backend.portfolio.kis_virtual_pretrade_risk_persistence_models import (
    PretradeRiskPersistenceStatus,
)
from backend.portfolio.kis_virtual_pretrade_risk_repository import (
    VirtualPretradeRiskRepository,
)
from backend.portfolio.kis_virtual_pretrade_risk_review import (
    summarize_pretrade_risk_evaluation,
)
from backend.portfolio.kis_virtual_pretrade_risk_review_export import (
    export_pretrade_risk_review_json,
    render_pretrade_risk_review_markdown,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    PretradeRiskPersistenceStatus.EXECUTION_REVIEW_CANDIDATE: 0,
    PretradeRiskPersistenceStatus.NOT_READY: 2,
    PretradeRiskPersistenceStatus.FAIL: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8F no-submit pre-trade risk evaluation persistence and review"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    for name in ("record", "status", "review", "export"):
        action.add_argument(f"--{name}", action="store_true")
    parser.add_argument("--evaluation-id")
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
    if any(marker in message for marker in ("mismatch", "conflict")):
        return 1
    return 3


def _extract_evidence(document: dict[str, Any]) -> dict[str, Any]:
    assert_operator_package_payload_safe(document)
    payload = (
        document.get("pretrade_risk_evidence")
        or document.get("kis_virtual_pretrade_risk")
        or document.get("evidence")
    )
    if not isinstance(payload, dict):
        raise ValueError("P8F_PRETRADE_RISK_EVIDENCE_REQUIRED")
    return payload


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            repository = VirtualPretradeRiskRepository(session)
            if args.record:
                if not args.evidence_json:
                    raise ValueError("P8F_EVIDENCE_JSON_REQUIRED")
                document = json.loads(
                    Path(args.evidence_json).read_text(encoding="utf-8")
                )
                evidence = KisVirtualPretradeRiskEvidence.model_validate(
                    _extract_evidence(document)
                )
                receipt = await repository.record_evaluation(evidence, now=now)
                await session.commit()
                stored = await repository.get_evaluation(evidence.pretrade_risk_id)
                if stored is None:
                    raise ValueError("P8F_EVALUATION_NOT_FOUND_AFTER_RECORD")
                _emit(
                    {
                        **receipt.model_dump(mode="json"),
                        "evaluation_status": stored.evaluation_status.value,
                        "evaluation_only": True,
                        "order_submission_allowed": False,
                        "submitted": False,
                        "oms_submit_attempted": False,
                    }
                )
                return _EXIT[stored.evaluation_status]

            if not args.evaluation_id:
                raise ValueError("P8F_EVALUATION_ID_REQUIRED")
            if args.review:
                if not args.decision:
                    raise ValueError("P8F_REVIEW_DECISION_REQUIRED")
                event = await repository.record_review(
                    args.evaluation_id,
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
                        "evaluation_id": event.evaluation_id,
                        "order_submission_allowed": False,
                    }
                )
            stored = await repository.get_evaluation(args.evaluation_id)
            if stored is None:
                raise ValueError("P8F_EVALUATION_NOT_FOUND")
            if args.export:
                content = (
                    render_pretrade_risk_review_markdown(stored)
                    if args.format == "md"
                    else json.dumps(
                        export_pretrade_risk_review_json(stored),
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                if args.output:
                    Path(args.output).write_text(content + "\n", encoding="utf-8")
                else:
                    print(content)
            elif args.status:
                _emit(summarize_pretrade_risk_evaluation(stored))
            return _EXIT[stored.evaluation_status]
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
