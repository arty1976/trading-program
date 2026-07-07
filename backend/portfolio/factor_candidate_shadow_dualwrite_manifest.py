"""Append-only idempotent JSONL stores for P8V dual-write outputs and reports.

The output store holds one row per (day, side) ranking output; the report store
holds one row per daily comparison report. Rows are revalidated and
re-fingerprinted on read, so persisted-row tampering is rejected fail-closed.
"""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_shadow_dualwrite_contracts import (
    assert_shadow_daily_comparison_safe,
    assert_shadow_ranking_output_safe,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    RankingOutputSide,
    ShadowDailyComparisonReport,
    ShadowRankingOutputRecord,
)


class CandidateShadowDualwriteManifestError(RuntimeError):
    """Raised when a P8V store is unsafe, corrupt, or conflicting."""


_OUTPUT_KEY = "shadow_ranking_output"
_REPORT_KEY = "shadow_daily_comparison_report"


def read_shadow_ranking_outputs(path: str | Path) -> list[ShadowRankingOutputRecord]:
    records = [
        _validated_output(document)
        for document in _read_documents(path, _OUTPUT_KEY)
    ]
    seen: dict[tuple, str] = {}
    for record in records:
        key = (record.as_of_date, record.side)
        if seen.setdefault(key, record.record_id) != record.record_id:
            raise CandidateShadowDualwriteManifestError("P8V_STORE_DUPLICATE_DAY_SIDE")
    return records


def read_shadow_daily_comparisons(path: str | Path) -> list[ShadowDailyComparisonReport]:
    return [
        _validated_report(document)
        for document in _read_documents(path, _REPORT_KEY)
    ]


def write_shadow_ranking_output(
    path: str | Path, record: ShadowRankingOutputRecord
) -> Path:
    try:
        assert_shadow_ranking_output_safe(record)
    except Exception as exc:
        raise CandidateShadowDualwriteManifestError("P8V_STORE_UNSAFE") from exc
    existing = read_shadow_ranking_outputs(path)
    for item in existing:
        if item.record_id == record.record_id:
            if item.output_fingerprint != record.output_fingerprint:
                raise CandidateShadowDualwriteManifestError(
                    "P8V_STORE_IDEMPOTENCY_CONFLICT"
                )
            return Path(path)
        if item.as_of_date == record.as_of_date and item.side is record.side:
            raise CandidateShadowDualwriteManifestError("P8V_STORE_DUPLICATE_DAY_SIDE")
    from backend.portfolio.factor_candidate_shadow_dualwrite_export import (
        export_shadow_ranking_output_json,
    )

    return _append(path, export_shadow_ranking_output_json(record))


def write_shadow_daily_comparison(
    path: str | Path, report: ShadowDailyComparisonReport
) -> Path:
    try:
        assert_shadow_daily_comparison_safe(report)
    except Exception as exc:
        raise CandidateShadowDualwriteManifestError("P8V_STORE_UNSAFE") from exc
    for item in read_shadow_daily_comparisons(path):
        if item.report_id == report.report_id:
            if item.output_fingerprint != report.output_fingerprint:
                raise CandidateShadowDualwriteManifestError(
                    "P8V_STORE_IDEMPOTENCY_CONFLICT"
                )
            return Path(path)
        if item.as_of_date == report.as_of_date:
            raise CandidateShadowDualwriteManifestError("P8V_STORE_DUPLICATE_DAY_SIDE")
    from backend.portfolio.factor_candidate_shadow_dualwrite_export import (
        export_shadow_daily_comparison_json,
    )

    return _append(path, export_shadow_daily_comparison_json(report))


def _read_documents(path: str | Path, key: str) -> list[dict]:
    target = Path(path)
    if not target.exists():
        return []
    documents: list[dict] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document[key]
            if not isinstance(record, dict):
                raise TypeError(key)
        except Exception as exc:
            raise CandidateShadowDualwriteManifestError("P8V_STORE_CORRUPT") from exc
        documents.append(record)
    return documents


def _validated_output(document: dict) -> ShadowRankingOutputRecord:
    try:
        record = ShadowRankingOutputRecord.model_validate(document)
    except Exception as exc:
        raise CandidateShadowDualwriteManifestError("P8V_STORE_CORRUPT") from exc
    try:
        assert_shadow_ranking_output_safe(record)
    except Exception as exc:
        raise CandidateShadowDualwriteManifestError("P8V_STORE_UNSAFE") from exc
    return record


def _validated_report(document: dict) -> ShadowDailyComparisonReport:
    try:
        report = ShadowDailyComparisonReport.model_validate(document)
    except Exception as exc:
        raise CandidateShadowDualwriteManifestError("P8V_STORE_CORRUPT") from exc
    try:
        assert_shadow_daily_comparison_safe(report)
    except Exception as exc:
        raise CandidateShadowDualwriteManifestError("P8V_STORE_UNSAFE") from exc
    return report


def _append(path: str | Path, entry: dict) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def find_shadow_ranking_output(
    path: str | Path, *, as_of_date, side: RankingOutputSide
) -> ShadowRankingOutputRecord | None:
    for record in read_shadow_ranking_outputs(path):
        if record.as_of_date == as_of_date and record.side is side:
            return record
    return None


def find_previous_adopted_output(
    path: str | Path, *, before_date
) -> ShadowRankingOutputRecord | None:
    candidates = [
        record
        for record in read_shadow_ranking_outputs(path)
        if record.side is RankingOutputSide.ADOPTED_SHADOW
        and record.as_of_date < before_date
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda record: record.as_of_date)
