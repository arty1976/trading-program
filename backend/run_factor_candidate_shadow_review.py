"""P8O CLI for candidate shadow persistence and rollout review."""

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
from backend.portfolio.factor_candidate_shadow_contracts import (
    assert_candidate_shadow_safe,
)
from backend.portfolio.factor_candidate_shadow_export import (
    export_candidate_shadow_rollout_json,
    render_candidate_shadow_rollout_markdown,
)
from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowRolloutPolicy,
    CandidateShadowRolloutStatus,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
)
from backend.portfolio.factor_candidate_shadow_review import (
    summarize_candidate_shadow_rollout,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    CandidateShadowRolloutStatus.ROLLOUT_REVIEW_CANDIDATE: 0,
    CandidateShadowRolloutStatus.REVIEW_ONLY: 0,
    CandidateShadowRolloutStatus.ROLLOUT_BLOCKED: 1,
    CandidateShadowRolloutStatus.FAIL: 1,
    CandidateShadowRolloutStatus.NOT_READY: 2,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8O no-submit candidate shadow persistence and rollout review"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--record", metavar="PATH")
    action.add_argument("--review-json", metavar="PATH")
    action.add_argument("--status", metavar="SHADOW_VALIDATION_ID")
    action.add_argument("--export", dest="export_id", metavar="SHADOW_VALIDATION_ID")
    parser.add_argument("--rollout-policy-json")
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _load(path: str) -> Any:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_candidate_shadow_safe(document)
    return document


def _policy(path: str | None) -> CandidateShadowRolloutPolicy:
    if path is None:
        return CandidateShadowRolloutPolicy()
    document = _load(path)
    payload = document.get("rollout_policy", document) if isinstance(document, dict) else document
    return CandidateShadowRolloutPolicy.model_validate(payload)


def _extract_evidence(document: Any) -> dict[str, Any]:
    if isinstance(document, dict):
        payload = (
            document.get("factor_candidate_shadow_validation")
            or document.get("shadow_validation_evidence")
            or document
        )
        if isinstance(payload, dict):
            return payload
    raise ValueError("P8O_SHADOW_EVIDENCE_REQUIRED")


def _error_code(exc: Exception) -> int:
    message = str(exc).lower()
    if any(
        marker in message
        for marker in (
            "unsafe", "secret", "token", "raw", "account", "hashkey",
            "tr_id", "broker_order", "order_endpoint", "submitted",
        )
    ):
        return 4
    if any(marker in message for marker in ("conflict", "replay_mismatch")):
        return 1
    return 3


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        policy = _policy(args.rollout_policy_json)
        async with get_db_session() as session:
            repository = CandidateShadowRepository(session)
            shadow_validation_id: str
            if args.record:
                evidence = FactorCandidateShadowEvidence.model_validate(
                    _extract_evidence(_load(args.record))
                )
                receipt = await repository.record_validation(evidence, now=now)
                await session.commit()
                shadow_validation_id = evidence.validation_id
                stored = await repository.get_validation(
                    shadow_validation_id, rollout_policy=policy
                )
                _emit(
                    {
                        **receipt.model_dump(mode="json"),
                        **summarize_candidate_shadow_rollout(stored),
                    }
                )
                return _EXIT[stored.rollout_status]
            if args.review_json:
                document = _load(args.review_json)
                if not isinstance(document, dict):
                    raise ValueError("P8O_REVIEW_DOCUMENT_REQUIRED")
                shadow_validation_id = str(document.get("shadow_validation_id", ""))
                reviewed_at = datetime.fromisoformat(document["reviewed_at"]) if document.get("reviewed_at") else now
                await repository.record_review(
                    shadow_validation_id,
                    operator_name=str(document.get("operator_name", "")),
                    decision=str(document.get("decision", "")),
                    reason=str(document.get("reason", "")),
                    now=reviewed_at,
                )
                await session.commit()
            else:
                shadow_validation_id = args.status or args.export_id or ""

            stored = await repository.get_validation(
                shadow_validation_id, rollout_policy=policy
            )
            if stored is None:
                raise ValueError("P8O_SHADOW_VALIDATION_NOT_FOUND")
            if args.export_id:
                payload = export_candidate_shadow_rollout_json(stored)
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                if args.output_md:
                    target = Path(args.output_md)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        render_candidate_shadow_rollout_markdown(stored),
                        encoding="utf-8",
                    )
                if not args.output_json and not args.output_md:
                    print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                _emit(summarize_candidate_shadow_rollout(stored))
            return _EXIT[stored.rollout_status]
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _error_code(exc)


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
