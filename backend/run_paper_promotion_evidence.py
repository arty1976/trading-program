"""P6G fixture-only promotion evidence + KIS virtual readiness CLI.

Reads a P6F replay-batch manifest (JSONL), packages the selected PASS batch
into a promotion evidence pack, evaluates the KIS virtual readiness gate, and
writes operator-safe JSON/Markdown evidence.  No network, OMS, KIS, or virtual
account activity is performed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.paper_trading.promotion_evidence_builder import (
    PromotionEvidenceError,
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_contracts import (
    export_evidence_json,
    render_evidence_markdown,
)
from backend.paper_trading.promotion_evidence_manifest import (
    write_promotion_evidence_manifest,
)
from backend.paper_trading.promotion_evidence_models import (
    EvidenceWarning,
    ReadinessStatus,
    WarningSeverity,
)
from backend.paper_trading.replay_batch_models import (
    PaperReplayBatch,
    PromotionStatus,
)
from backend.paper_trading.virtual_readiness_gate import evaluate_virtual_readiness


KST = ZoneInfo("Asia/Seoul")

_EXIT_BY_STATUS = {
    ReadinessStatus.READY: 0,
    ReadinessStatus.BLOCKED: 1,
    ReadinessStatus.REVIEW_REQUIRED: 2,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P6G promotion evidence pack and KIS virtual readiness gate",
    )
    parser.add_argument(
        "--batch-manifest",
        required=True,
        help="Path to the P6F replay_batch_manifest.jsonl input",
    )
    parser.add_argument(
        "--batch-id",
        default=None,
        help="Optional PRB- batch id; defaults to the latest PASS batch",
    )
    parser.add_argument(
        "--manifest-dir",
        default="paper_promotion_evidence",
        help="Output directory for the promotion evidence manifest",
    )
    parser.add_argument(
        "--markdown-out",
        default=None,
        help="Optional path to write the operator-review Markdown summary",
    )
    parser.add_argument(
        "--review-warning",
        action="append",
        default=[],
        metavar="CODE",
        help="Add an unresolved REVIEW warning (repeatable)",
    )
    parser.add_argument(
        "--blocking-warning",
        action="append",
        default=[],
        metavar="CODE",
        help="Add an unresolved BLOCKING warning (repeatable)",
    )
    return parser


def load_batch(manifest_path: Path, batch_id: str | None) -> PaperReplayBatch:
    if not manifest_path.exists():
        raise FileNotFoundError("BATCH_MANIFEST_NOT_FOUND")
    selected: PaperReplayBatch | None = None
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if batch_id is not None and record.get("batch_id") != batch_id:
            continue
        batch = PaperReplayBatch.model_validate(record)
        if batch_id is not None:
            if batch.status is not PromotionStatus.PASS:
                raise ValueError("SELECTED_BATCH_NOT_PASS")
            return batch
        if batch.status is PromotionStatus.PASS:
            selected = batch
    if selected is None:
        raise ValueError("NO_PASS_BATCH_FOUND")
    return selected


def _warnings(args: argparse.Namespace) -> list[EvidenceWarning]:
    warnings: list[EvidenceWarning] = []
    for code in args.review_warning:
        warnings.append(EvidenceWarning(code=code, severity=WarningSeverity.REVIEW))
    for code in args.blocking_warning:
        warnings.append(EvidenceWarning(code=code, severity=WarningSeverity.BLOCKING))
    return warnings


def run_cli(args: argparse.Namespace) -> int:
    manifest_path = Path(args.batch_manifest)
    try:
        batch = load_batch(manifest_path, args.batch_id)
    except Exception as exc:
        print(
            json.dumps(
                {"status": "ERROR", "reason": str(exc)[:300]},
                ensure_ascii=False,
            )
        )
        return 3

    now = datetime.combine(batch.end_date, time(18, 0), tzinfo=KST)
    try:
        pack = build_promotion_evidence_pack(
            batch,
            now=now,
            warnings=_warnings(args),
        )
        decision = evaluate_virtual_readiness(pack, now=now)
        write_promotion_evidence_manifest(
            Path(args.manifest_dir) / "promotion_evidence_manifest.jsonl",
            pack,
            decision,
        )
        bundle = export_evidence_json(pack, decision)
        if args.markdown_out:
            markdown_path = Path(args.markdown_out)
            markdown_path.parent.mkdir(parents=True, exist_ok=True)
            markdown_path.write_text(
                render_evidence_markdown(pack, decision),
                encoding="utf-8",
                newline="\n",
            )
    except PromotionEvidenceError as exc:
        print(
            json.dumps(
                {"status": "ERROR", "error": "PromotionEvidenceError", "reason": str(exc)[:300]},
                ensure_ascii=False,
            )
        )
        return 3
    except Exception as exc:  # pragma: no cover - defensive fail-closed
        print(
            json.dumps(
                {"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]},
                ensure_ascii=False,
            )
        )
        return 1

    output = {
        "status": decision.status.value,
        "pack_id": pack.pack_id,
        "decision_id": decision.decision_id,
        "batch_id": pack.batch_id,
        "promotion_decision_id": pack.promotion_decision_id,
        "kis_virtual_allowed": decision.kis_virtual_allowed,
        "next_step": decision.next_step,
        "reason_codes": decision.reason_codes,
        "scheduled_day_count": pack.metrics_summary.scheduled_day_count,
        "trade_session_count": pack.metrics_summary.trade_session_count,
        "network_calls": decision.network_calls,
        "oms_submit_attempted": decision.oms_submit_attempted,
        "kis_virtual_call_attempted": decision.kis_virtual_call_attempted,
        "live_auto_enabled": decision.live_auto_enabled,
        "kis_real_order_enabled": decision.kis_real_order_enabled,
        "bundle_schema_version": bundle["schema_version"],
    }
    print(json.dumps(output, ensure_ascii=False))
    return _EXIT_BY_STATUS[decision.status]


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(run_cli(args))


if __name__ == "__main__":
    main()
