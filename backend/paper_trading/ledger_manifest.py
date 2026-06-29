"""Secret-safe P6A ledger manifest construction and append-only export."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import (
    PAPER_LEDGER_SCHEMA_VERSION,
    PaperLedgerSnapshot,
    PaperPnLSnapshot,
    assert_paper_ledger_safe,
    calculate_paper_ledger_output_fingerprint,
    calculate_paper_pnl_output_fingerprint,
    paper_fingerprint,
)
from backend.trading.paper_e2e_contracts import assert_paper_e2e_ready
from backend.trading.paper_e2e_models import (
    PaperE2EManifest,
    PaperE2EStepName,
    RedactedPreflightSummary,
    redacted_preflight_fingerprint,
)


class PaperLedgerManifestError(RuntimeError):
    """Raised when ledger evidence is incomplete or unsafe."""


class PaperLedgerManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest_id: str = Field(pattern=r"^PLM-[0-9a-f]{24}$")
    schema_version: str = PAPER_LEDGER_SCHEMA_VERSION
    ledger_id: str = Field(pattern=r"^PL-[0-9a-f]{24}$")
    created_at: datetime
    status: Literal["PASS"] = "PASS"
    p5j_run_id: str = Field(min_length=1, max_length=160)
    p5j_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p5j_lineage_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p5i_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p5i_summary_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    ledger_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    pnl_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    order_count: int = Field(ge=0)
    fill_count: int = Field(ge=0)
    order_status_counts: dict[str, int]
    total_commission_krw: Decimal = Field(ge=0)
    total_transaction_tax_krw: Decimal = Field(ge=0)
    total_slippage_cost_krw: Decimal = Field(ge=0)
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    broker_identifiers_present: Literal[False] = False
    external_network_calls: dict[str, int] = Field(
        default_factory=lambda: {
            "KIS": 0,
            "OMS": 0,
            "OPENROUTER": 0,
            "TELEGRAM": 0,
        }
    )
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper ledger manifest time must be timezone-aware")
        return value

    @field_validator("external_network_calls")
    @classmethod
    def validate_external_network_calls(cls, value: dict[str, int]) -> dict[str, int]:
        required = {"KIS", "OMS", "OPENROUTER", "TELEGRAM"}
        normalized = {str(key).upper(): int(count) for key, count in value.items()}
        if set(normalized) != required or any(normalized.values()):
            raise ValueError("Paper ledger external network calls must be zero")
        return dict(sorted(normalized.items()))

    @model_validator(mode="after")
    def validate_manifest_output(self) -> "PaperLedgerManifest":
        if _manifest_output_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Paper ledger manifest output fingerprint mismatch")
        return self

    def model_post_init(self, __context) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def build_paper_ledger_manifest(
    *,
    p5j_manifest: PaperE2EManifest,
    preflight: RedactedPreflightSummary,
    ledger: PaperLedgerSnapshot,
    pnl: PaperPnLSnapshot,
    created_at: datetime,
) -> PaperLedgerManifest:
    try:
        assert_paper_e2e_ready(p5j_manifest)
    except Exception as exc:
        raise PaperLedgerManifestError("P5J_MANIFEST_NOT_PASS") from exc
    p5i_step = next(
        step
        for step in p5j_manifest.steps
        if step.stage is PaperE2EStepName.CANDIDATE_ORDER_PREFLIGHT
    )
    if p5i_step.output_fingerprint != preflight.preflight_output_fingerprint:
        raise PaperLedgerManifestError("P5I_PREFLIGHT_LINEAGE_MISMATCH")
    if redacted_preflight_fingerprint(preflight) != preflight.summary_fingerprint:
        raise PaperLedgerManifestError("P5I_PREFLIGHT_SUMMARY_TAMPERED")
    if not preflight.risk_guard_allowed or preflight.risk_guard_status != "PASS":
        raise PaperLedgerManifestError("P5I_RISK_GUARD_NOT_PASS")
    if not ledger.orders:
        raise PaperLedgerManifestError("PAPER_LEDGER_EMPTY")
    if ledger.output_fingerprint != calculate_paper_ledger_output_fingerprint(ledger):
        raise PaperLedgerManifestError("PAPER_LEDGER_FINGERPRINT_MISMATCH")
    if pnl.ledger_id != ledger.ledger_id:
        raise PaperLedgerManifestError("PAPER_PNL_LEDGER_MISMATCH")
    if (
        pnl.ledger_output_fingerprint != ledger.output_fingerprint
        or pnl.output_fingerprint != calculate_paper_pnl_output_fingerprint(pnl)
    ):
        raise PaperLedgerManifestError("PAPER_PNL_FINGERPRINT_MISMATCH")
    for order in ledger.orders:
        if (
            order.lineage.p5j_output_fingerprint != p5j_manifest.output_fingerprint
            or order.lineage.p5j_lineage_fingerprint
            != p5j_manifest.lineage.lineage_fingerprint
            or order.lineage.p5i_output_fingerprint
            != preflight.preflight_output_fingerprint
            or order.lineage.p5i_summary_fingerprint
            != preflight.summary_fingerprint
        ):
            raise PaperLedgerManifestError("PAPER_ORDER_LINEAGE_MISMATCH")
    if ledger.network_calls != 0 or ledger.oms_submit_attempted:
        raise PaperLedgerManifestError("PAPER_LEDGER_SAFETY_BOUNDARY_OPEN")

    status_counts = Counter(order.status.value for order in ledger.orders)
    payload = {
        "ledger_id": ledger.ledger_id,
        "p5j_output_fingerprint": p5j_manifest.output_fingerprint,
        "p5j_lineage_fingerprint": p5j_manifest.lineage.lineage_fingerprint,
        "p5i_output_fingerprint": preflight.preflight_output_fingerprint,
        "p5i_summary_fingerprint": preflight.summary_fingerprint,
        "ledger_output_fingerprint": ledger.output_fingerprint,
        "pnl_output_fingerprint": pnl.output_fingerprint,
        "order_count": len(ledger.orders),
        "fill_count": len(ledger.fills),
        "order_status_counts": dict(sorted(status_counts.items())),
        "total_commission_krw": str(ledger.total_commission_krw),
        "total_transaction_tax_krw": str(ledger.total_transaction_tax_krw),
        "total_slippage_cost_krw": str(ledger.total_slippage_cost_krw),
        "network_calls": 0,
        "oms_submit_attempted": False,
        "broker_identifiers_present": False,
        "external_network_calls": {
            "KIS": 0,
            "OMS": 0,
            "OPENROUTER": 0,
            "TELEGRAM": 0,
        },
    }
    output_fingerprint = paper_fingerprint(payload)
    return PaperLedgerManifest(
        manifest_id="PLM-" + output_fingerprint[:24],
        ledger_id=ledger.ledger_id,
        created_at=created_at,
        p5j_run_id=p5j_manifest.run_id,
        p5j_output_fingerprint=p5j_manifest.output_fingerprint,
        p5j_lineage_fingerprint=p5j_manifest.lineage.lineage_fingerprint,
        p5i_output_fingerprint=preflight.preflight_output_fingerprint,
        p5i_summary_fingerprint=preflight.summary_fingerprint,
        ledger_output_fingerprint=ledger.output_fingerprint,
        pnl_output_fingerprint=pnl.output_fingerprint,
        order_count=len(ledger.orders),
        fill_count=len(ledger.fills),
        order_status_counts=dict(sorted(status_counts.items())),
        total_commission_krw=ledger.total_commission_krw,
        total_transaction_tax_krw=ledger.total_transaction_tax_krw,
        total_slippage_cost_krw=ledger.total_slippage_cost_krw,
        output_fingerprint=output_fingerprint,
    )


def write_paper_ledger_manifest(
    manifest: PaperLedgerManifest,
    output_path: str | Path,
) -> Path:
    payload = manifest.model_dump(mode="json")
    assert_paper_ledger_safe(payload)
    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, sort_keys=True, indent=2)
        handle.write("\n")
    return path


def _manifest_output_fingerprint(manifest: PaperLedgerManifest) -> str:
    return paper_fingerprint(
        {
            "ledger_id": manifest.ledger_id,
            "p5j_output_fingerprint": manifest.p5j_output_fingerprint,
            "p5j_lineage_fingerprint": manifest.p5j_lineage_fingerprint,
            "p5i_output_fingerprint": manifest.p5i_output_fingerprint,
            "p5i_summary_fingerprint": manifest.p5i_summary_fingerprint,
            "ledger_output_fingerprint": manifest.ledger_output_fingerprint,
            "pnl_output_fingerprint": manifest.pnl_output_fingerprint,
            "order_count": manifest.order_count,
            "fill_count": manifest.fill_count,
            "order_status_counts": manifest.order_status_counts,
            "total_commission_krw": str(manifest.total_commission_krw),
            "total_transaction_tax_krw": str(manifest.total_transaction_tax_krw),
            "total_slippage_cost_krw": str(manifest.total_slippage_cost_krw),
            "network_calls": manifest.network_calls,
            "oms_submit_attempted": manifest.oms_submit_attempted,
            "broker_identifiers_present": manifest.broker_identifiers_present,
            "external_network_calls": manifest.external_network_calls,
        }
    )
