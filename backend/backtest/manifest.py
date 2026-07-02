"""Append-only and idempotent JSONL manifest for P8H results."""

from __future__ import annotations

import json
from pathlib import Path

from backend.backtest.models import BacktestResult, assert_backtest_safe
from backend.backtest.report import export_backtest_json


class BacktestManifestError(RuntimeError):
    pass


def write_backtest_manifest(path: str | Path, result: BacktestResult) -> Path:
    try:
        assert_backtest_safe(result)
    except Exception as exc:
        raise BacktestManifestError("P8H_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except json.JSONDecodeError as exc:
                raise BacktestManifestError("P8H_MANIFEST_CORRUPT") from exc
            record = document.get("backtest_result", {})
            if record.get("backtest_id") != result.backtest_id:
                continue
            if record.get("output_fingerprint") != result.output_fingerprint:
                raise BacktestManifestError("P8H_MANIFEST_IDEMPOTENCY_CONFLICT")
            return target
    serialized = json.dumps(
        export_backtest_json(result), ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(serialized + "\n")
    return target
