"""P8N CLI for shadow-only P5C candidate adoption validation."""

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

from backend.data.factor_models import CandidateFactorEvidence
from backend.portfolio.factor_candidate_shadow_contracts import (
    assert_candidate_shadow_safe,
    export_candidate_shadow_json,
    render_candidate_shadow_markdown,
)
from backend.portfolio.factor_candidate_shadow_manifest import (
    write_candidate_shadow_manifest,
)
from backend.portfolio.factor_candidate_shadow_runner import (
    run_p5c_candidate_shadow_validation,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineHookConfig,
    FactorEngineValidationStatus,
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
        description="P8N P5C candidate shadow-only adoption validation"
    )
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--candidate-json", required=True)
    parser.add_argument("--manifest-path", required=True)
    parser.add_argument("--top-n", type=int, default=5)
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
        for marker in (
            "unsafe",
            "secret",
            "token",
            "raw",
            "account",
            "hashkey",
            "broker_order",
            "network",
        )
    ):
        return 4
    return 3


def _load(path: str) -> Any:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_candidate_shadow_safe(value)
    return value


def _extract_candidates(
    document: Any,
) -> tuple[list[CandidateFactorEvidence], dict[str, str] | None]:
    if isinstance(document, dict):
        items = document.get("candidates")
        network_calls = document.get("manifest", {}).get("network_calls", 0)
        if items is None and isinstance(document.get("factor_snapshot"), dict):
            snapshot = document["factor_snapshot"]
            items = snapshot.get("candidates")
            network_calls = snapshot.get("manifest", {}).get("network_calls", 0)
        if network_calls != 0:
            raise ValueError("P8N_NETWORK_INPUT_FORBIDDEN")
        sectors = document.get("sector_by_symbol")
    elif isinstance(document, list):
        items = document
        sectors = None
    else:
        items = None
        sectors = None
    if not isinstance(items, list):
        raise ValueError("P8N_CANDIDATES_REQUIRED")
    if sectors is not None and not isinstance(sectors, dict):
        raise ValueError("P8N_SECTOR_MAP_INVALID")
    return [CandidateFactorEvidence.model_validate(item) for item in items], sectors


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
        candidates, sectors = _extract_candidates(_load(args.candidate_json))
        if config.apply_active_adoption:
            from backend.db import get_db_session

            async with get_db_session() as session:
                result = await run_p5c_candidate_shadow_validation(
                    config,
                    candidates,
                    session=session,
                    now=now,
                    sector_by_symbol=sectors,
                    top_n=args.top_n,
                )
        else:
            result = await run_p5c_candidate_shadow_validation(
                config,
                candidates,
                now=now,
                sector_by_symbol=sectors,
                top_n=args.top_n,
            )
        evidence = result.evidence
        write_candidate_shadow_manifest(args.manifest_path, evidence)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(
                    export_candidate_shadow_json(evidence),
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
                render_candidate_shadow_markdown(evidence), encoding="utf-8"
            )
        _emit(
            {
                "status": evidence.status.value,
                "validation_id": evidence.validation_id,
                "adoption_id": evidence.adoption_id,
                "candidate_count": evidence.candidate_count,
                "changed_symbol_count": evidence.changed_symbol_count,
                "top_n_overlap": evidence.top_n_overlap,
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
