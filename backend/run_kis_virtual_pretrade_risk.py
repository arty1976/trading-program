"""P8E CLI for no-submit pre-trade risk evaluation evidence."""

from __future__ import annotations

import argparse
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

from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)
from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    VirtualPretradeRiskContractError,
    active_risk_policy_source_from_export,
    export_pretrade_risk_json,
    render_pretrade_risk_markdown,
)
from backend.portfolio.kis_virtual_pretrade_risk_evaluator import (
    evaluate_pretrade_risk,
)
from backend.portfolio.kis_virtual_pretrade_risk_manifest import (
    write_pretrade_risk_manifest,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import (
    CandidateOrderDraft,
    PretradeRiskStatus,
    RiskEvaluationContext,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    PretradeRiskStatus.RISK_PASS: 0,
    PretradeRiskStatus.RISK_REJECT: 1,
    PretradeRiskStatus.FAIL: 3,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8E no-submit pre-trade risk evaluation (evidence only)"
    )
    parser.add_argument("--policy-json", required=True)
    parser.add_argument("--candidate-json", required=True)
    parser.add_argument("--context-json", required=True)
    parser.add_argument(
        "--manifest-path",
        default="kis_virtual_pretrade_risk/kis_virtual_pretrade_risk_manifest.jsonl",
    )
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _load_document(path: str) -> Any:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_operator_package_payload_safe(value)
    return value


def _extract_candidates(document: Any) -> list[dict[str, Any]]:
    if isinstance(document, list):
        drafts = document
    elif isinstance(document, dict) and isinstance(document.get("candidates"), list):
        drafts = document["candidates"]
    elif isinstance(document, dict):
        drafts = [document.get("candidate") or document]
    else:
        raise ValueError("P8E_CANDIDATE_JSON_INVALID")
    if not drafts:
        raise ValueError("P8E_CANDIDATE_JSON_EMPTY")
    return [dict(item) for item in drafts]


def _extract_context(document: Any) -> dict[str, Any]:
    if isinstance(document, dict) and isinstance(document.get("context"), dict):
        return dict(document["context"])
    if isinstance(document, dict):
        return dict(document)
    raise ValueError("P8E_CONTEXT_JSON_INVALID")


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if isinstance(exc, VirtualPretradeRiskContractError) and "unsafe" in message:
        return 4
    if any(
        marker in message
        for marker in ("unsafe", "secret", "forbidden", "raw_payload", "broker")
    ):
        return 4
    return 3


def run_cli(args: argparse.Namespace) -> int:
    try:
        source = active_risk_policy_source_from_export(
            _load_document(args.policy_json)
        )
        candidates = [
            CandidateOrderDraft.model_validate(item)
            for item in _extract_candidates(_load_document(args.candidate_json))
        ]
        context = RiskEvaluationContext.model_validate(
            _extract_context(_load_document(args.context_json))
        )
        evidence = evaluate_pretrade_risk(
            source,
            candidates,
            context,
            now=datetime.now(KST),
        )
        write_pretrade_risk_manifest(args.manifest_path, evidence)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(
                    export_pretrade_risk_json(evidence),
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
                render_pretrade_risk_markdown(evidence), encoding="utf-8"
            )
        _emit(
            {
                "status": evidence.status.value,
                "pretrade_risk_id": evidence.pretrade_risk_id,
                "policy_id": evidence.policy_id,
                "policy_version": evidence.policy_version,
                "candidate_count": len(evidence.candidates),
                "batch_notional_krw": str(evidence.batch_notional_krw),
                "reason_codes": evidence.reason_codes,
                "virtual_execution_allowed": False,
                "order_submission_allowed": False,
                "hashkey_allowed": False,
                "signing_allowed": False,
                "cash_order_allowed": False,
                "oms_submit_allowed": False,
                "network_calls": 0,
                "submitted": False,
                "oms_submit_attempted": False,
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


def main() -> None:
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
