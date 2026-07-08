"""P8X manifests: read captured trading days + append monitoring summaries.

``read_captured_trading_days`` inspects the P8W capture manifest (read-only) to
learn which trading days already have a capture, so the orchestrator can flag
duplicates without re-running them. ``write_daily_capture_monitoring_summary``
appends operator monitoring summaries to an idempotent JSONL manifest.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from backend.portfolio.factor_candidate_daily_capture_contracts import (
    assert_daily_capture_monitoring_safe,
)
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringSummary,
)


class CandidateDailyCaptureManifestError(RuntimeError):
    """Raised when a P8X manifest is unsafe, corrupt, or conflicting."""


_SUMMARY_KEY = "daily_capture_monitoring_summary"
_CAPTURE_KEY = "p5c_dualwrite_capture"


def read_captured_trading_days(path: str | Path) -> set[date]:
    target = Path(path)
    if not target.exists():
        return set()
    captured: set[date] = set()
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document[_CAPTURE_KEY]
            captured.add(date.fromisoformat(record["as_of_date"]))
        except Exception as exc:
            raise CandidateDailyCaptureManifestError(
                "P8X_CAPTURE_MANIFEST_CORRUPT"
            ) from exc
    return captured


def read_daily_capture_monitoring_summaries(
    path: str | Path,
) -> list[DailyCaptureMonitoringSummary]:
    target = Path(path)
    if not target.exists():
        return []
    summaries: list[DailyCaptureMonitoringSummary] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            summary = DailyCaptureMonitoringSummary.model_validate(document[_SUMMARY_KEY])
        except Exception as exc:
            raise CandidateDailyCaptureManifestError("P8X_MANIFEST_CORRUPT") from exc
        try:
            assert_daily_capture_monitoring_safe(summary)
        except Exception as exc:
            raise CandidateDailyCaptureManifestError("P8X_MANIFEST_UNSAFE") from exc
        summaries.append(summary)
    return summaries


def write_daily_capture_monitoring_summary(
    path: str | Path,
    summary: DailyCaptureMonitoringSummary,
) -> Path:
    try:
        assert_daily_capture_monitoring_safe(summary)
        from backend.portfolio.factor_candidate_daily_capture_export import (
            export_daily_capture_monitoring_json,
        )

        entry = export_daily_capture_monitoring_json(summary)
    except Exception as exc:
        raise CandidateDailyCaptureManifestError("P8X_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except (json.JSONDecodeError, TypeError) as exc:
                raise CandidateDailyCaptureManifestError("P8X_MANIFEST_CORRUPT") from exc
            record = document.get(_SUMMARY_KEY)
            if not isinstance(record, dict):
                raise CandidateDailyCaptureManifestError("P8X_MANIFEST_CORRUPT")
            if record.get("summary_id") != summary.summary_id:
                continue
            if record.get("output_fingerprint") != summary.output_fingerprint:
                raise CandidateDailyCaptureManifestError(
                    "P8X_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target
