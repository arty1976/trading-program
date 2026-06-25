import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.portfolio.fixture_loader import load_portfolio_state_fixture
from backend.portfolio.state_builder import PortfolioStateBuilder
from backend.portfolio.state_manifest import write_portfolio_state_manifest


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/portfolio"
AS_OF = date(2026, 6, 22)
KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)


def test_manifest_is_append_only_secret_safe_and_order_field_safe(tmp_path):
    snapshot = PortfolioStateBuilder().build(
        provider_result=load_portfolio_state_fixture(FIXTURES / "portfolio_state_pass.json"),
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )
    path = write_portfolio_state_manifest(snapshot, artifact_root=tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    serialized = json.dumps(payload).lower()
    assert payload["manifest"]["network_calls"] == 0
    assert payload["manifest"]["position_count"] == 1
    assert payload["snapshot"]["positions"][0]["held_shares"] == 20
    assert "raw_kis" not in serialized
    assert "api_key" not in serialized
    assert "account_no" not in serialized
    assert "quantity" not in serialized
    assert "order_price" not in serialized
    assert "broker_order_id" not in serialized
    with pytest.raises(FileExistsError):
        write_portfolio_state_manifest(snapshot, artifact_root=tmp_path)
