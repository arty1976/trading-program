"""P8M CLI for gated factor-engine adoption hook validation (no submit)."""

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

from backend.portfolio.factor_engine_validation_contracts import (
    assert_factor_validation_safe,
    export_factor_validation_json,
    render_factor_validation_markdown,
)
from backend.portfolio.factor_engine_validation_manifest import (
    write_factor_validation_manifest,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineHookConfig,
    FactorEngineValidationStatus,
    FactorInputRow,
)
from backend.portfolio.factor_engine_validation_runner import (
    run_factor_engine_validation,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    FactorEngineValidationStatus.ADOPTION_VALIDATED: 0,
    FactorEngineValidationStatus.SHADOW_VALIDATED: 0,
    FactorEngineValidationStatus.LEGACY_USED: 0,
    FactorEngineValidationStatus.NOT_READY: 2,
    FactorEngineValidationStatus.FAIL: 3,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8M gated factor-engine adoption hook validation"
    )
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--input-json", required=True)
    parser.add_argument("--manifest-path", required=True)
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(
        marker in message
        for marker in ("unsafe", "secret", "token", "raw", "broker_order")
    ):
        return 4
    return 3


def _load(path: str) -> Any:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_factor_validation_safe(value)
    return value


def _extract_rows(document: Any) -> list[FactorInputRow]:
    if isinstance(document, dict) and isinstance(document.get("rows"), list):
        items = document["rows"]
    elif isinstance(document, list):
        items = document
    else:
        raise ValueError("P8M_INPUT_ROWS_REQUIRED")
    return [FactorInputRow.model_validate(item) for item in items]


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        config_document = _load(args.config_json)
        config_payload = (
            config_document.get("factor_hook_config", config_document)
            if isinstance(config_document, dict)
            else config_document
        )
        config = FactorEngineHookConfig.model_validate(config_payload)
        rows = _extract_rows(_load(args.input_json))
        if config.apply_active_adoption:
            from backend.db import get_db_session

            async with get_db_session() as session:
                evidence = await run_factor_engine_validation(
                    config, rows, session=session, now=now
                )
        else:
            evidence = await run_factor_engine_validation(config, rows, now=now)
        write_factor_validation_manifest(args.manifest_path, evidence)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(
                    export_factor_validation_json(evidence),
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
                render_factor_validation_markdown(evidence), encoding="utf-8"
            )
        _emit(
            {
                "status": evidence.status.value,
                "validation_id": evidence.validation_id,
                "adoption_id": evidence.adoption_id,
                "row_count": evidence.row_count,
                "schema_compatible": evidence.schema_compatible,
                "rank_correlation_legacy_vs_adopted": (
                    str(evidence.rank_correlation_legacy_vs_adopted)
                    if evidence.rank_correlation_legacy_vs_adopted is not None
                    else None
                ),
                "changed_symbol_count": evidence.changed_symbol_count,
                "output_fingerprint": evidence.output_fingerprint,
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
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
