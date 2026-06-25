"""Fixture/mock portfolio state provider for P5G."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.models import assert_portfolio_state_safe


class PortfolioStateProviderResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payload: dict[str, Any]
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: int = Field(default=0, ge=0)

    def model_post_init(self, __context: Any) -> None:
        assert_portfolio_state_safe(self.payload)


def load_portfolio_state_fixture(path: str | Path) -> PortfolioStateProviderResult:
    fixture_path = Path(path)
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert_portfolio_state_safe(payload)
    fingerprint = _fingerprint(payload)
    return PortfolioStateProviderResult(
        payload=payload,
        input_fingerprint=fingerprint,
        network_calls=0,
    )


class FixturePortfolioStateProvider:
    """Read-only fixture provider. It never calls KIS or any network."""

    def __init__(self, fixture_path: str | Path) -> None:
        self.fixture_path = Path(fixture_path)

    def load(self) -> PortfolioStateProviderResult:
        return load_portfolio_state_fixture(self.fixture_path)


def _fingerprint(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
