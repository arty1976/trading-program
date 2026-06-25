"""Focused pytest tests for P5I Candidate Order Preflight & Risk Guard Evidence.

Covers the task definition of done, failure paths, fail-closed behavior,
and trading safety invariants. No network calls, no live trading modes.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.execution.candidate_order.builder import (
    BuilderResult,
    CandidateOrderBuilder,
    InternalCandidateOrder,
    MarketDataInput,
    PortfolioDataInput,
    TradeIntentDeltaInput,
)
from backend.execution.candidate_order.manifest import (
    write_candidate_order_preflight_manifest,
)
from backend.execution.candidate_order.models import (
    CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
    CandidateOrderPreflightEvidence,
    CandidateOrderPreflightManifest,
    CandidateOrderPreflightReasonCode,
    CandidateOrderPreflightSnapshot,
    CandidateOrderPreflightStatus,
    _assert_preflight_safe,
)
from backend.execution.candidate_order.preflight import CandidateOrderPreflight


KST = ZoneInfo("Asia/Seoul")
AS_OF_DATE = date(2026, 6, 25)
NOW = datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST)


def _make_buy_delta(
    *,
    symbol: str = "005930",
    current_weight: Decimal = Decimal("0"),
    target_weight: Decimal = Decimal("0.05"),
    weight_delta: Decimal = Decimal("0.05"),
    max_notional_hint: Decimal = Decimal("2000000"),
    strategy_id: str = "MOM",
    run_id: str = "test-pf-001",
) -> TradeIntentDeltaInput:
    return TradeIntentDeltaInput(
        symbol=symbol,
        side_hint="BUY",
        current_weight=current_weight,
        target_weight=target_weight,
        weight_delta=weight_delta,
        max_notional_hint=max_notional_hint,
        strategy_id=strategy_id,
        run_id=run_id,
    )


def _make_market(
    *,
    symbol: str = "005930",
    close_price_krw: Decimal = Decimal("70000"),
    avg_trading_value_20d_krw: Decimal = Decimal("10000000000"),
) -> MarketDataInput:
    return MarketDataInput(
        symbol=symbol,
        close_price_krw=close_price_krw,
        avg_trading_value_20d_krw=avg_trading_value_20d_krw,
    )


def _make_portfolio(
    *,
    total_equity_krw: Decimal = Decimal("100000000"),
    available_cash_krw: Decimal = Decimal("90000000"),
    current_position_qty: int = 0,
    sector: str | None = None,
    theme: str | None = None,
    sector_weights: dict[str, Decimal] | None = None,
    theme_weights: dict[str, Decimal] | None = None,
) -> PortfolioDataInput:
    return PortfolioDataInput(
        total_equity_krw=total_equity_krw,
        available_cash_krw=available_cash_krw,
        current_position_qty=current_position_qty,
        sector=sector,
        theme=theme,
        sector_weights=sector_weights or {},
        theme_weights=theme_weights or {},
    )


class TestPreflightPass:
    """Tests for successful preflight pass scenarios."""

    def test_preflight_passes_with_valid_buy(self) -> None:
        preflight = CandidateOrderPreflight()
        delta = _make_buy_delta()
        market = _make_market()
        portfolio = _make_portfolio()
        snapshot = preflight.run(
            delta, market, portfolio, as_of_date=AS_OF_DATE, now=NOW
        )
        assert snapshot.status in (
            CandidateOrderPreflightStatus.PASS,
            CandidateOrderPreflightStatus.WARN,
        )

    def test_preflight_oms_submit_attempted_false(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.manifest.oms_submit_attempted is False

    def test_preflight_approval_gate_not_called(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.manifest.approval_gate_called is False

    def test_preflight_no_network_calls(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.manifest.network_calls == 0
        for evidence in snapshot.evidence:
            assert evidence.network_calls == 0

    def test_preflight_evidence_oms_submit_allowed_false(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        for evidence in snapshot.evidence:
            assert evidence.oms_submit_allowed is False

    def test_preflight_evidence_approval_gate_called_false(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        for evidence in snapshot.evidence:
            assert evidence.approval_gate_called is False

    def test_preflight_reason_codes_include_oms_and_approval(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        reason_values = {code.value for code in snapshot.evidence[0].reason_codes}
        assert "OMS_SUBMIT_FORBIDDEN" in reason_values
        assert "APPROVAL_GATE_NOT_CALLED" in reason_values

    def test_preflight_output_fingerprint_is_sha256(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert len(snapshot.output_fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in snapshot.output_fingerprint)
        assert snapshot.manifest.output_fingerprint == snapshot.output_fingerprint

    def test_preflight_schema_version(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.schema_version == CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION

    def test_preflight_manifest_evidence_count(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.manifest.evidence_count == len(snapshot.evidence)


class TestPreflightRedaction:
    """CRITICAL: Computed order quantity and price must be REDACTED."""

    def test_evidence_has_no_quantity_field(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "quantity" not in evidence_dict
        assert "qty" not in evidence_dict

    def test_evidence_has_no_price_field(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "price" not in evidence_dict

    def test_evidence_has_no_order_value_field(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "order_value" not in evidence_dict
        assert "order_id" not in evidence_dict

    def test_evidence_has_no_client_order_id(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "client_order_id" not in evidence_dict
        assert "broker_order_id" not in evidence_dict

    def test_evidence_has_boolean_validation_fields(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "builder_passed" in evidence_dict
        assert "builder_quantity_valid" in evidence_dict
        assert "builder_price_valid" in evidence_dict
        assert "builder_notional_within_limit" in evidence_dict
        assert "builder_output_redacted" in evidence_dict
        assert evidence_dict["builder_output_redacted"] is True

    def test_evidence_has_risk_boolean_fields(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "risk_guard_passed" in evidence_dict
        assert "risk_position_size_ok" in evidence_dict
        assert "risk_sector_concentration_ok" in evidence_dict
        assert "risk_leverage_ok" in evidence_dict
        assert "risk_liquidity_ok" in evidence_dict
        assert "risk_cash_ratio_ok" in evidence_dict

    def test_evidence_has_redacted_notional_hint_only(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "builder_notional_hint_krw" in evidence_dict
        assert isinstance(evidence_dict["builder_notional_hint_krw"], str)

    def test_full_snapshot_dump_has_no_executable_fields(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        full_dump = snapshot.model_dump(mode="json")
        dump_str = json.dumps(full_dump)
        assert '"quantity"' not in dump_str
        assert '"price"' not in dump_str


class TestPreflightFailClosed:
    """Fail-closed behavior tests."""

    def test_hold_produces_fail(self) -> None:
        preflight = CandidateOrderPreflight()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-hold",
        )
        snapshot = preflight.run(
            delta, _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.status == CandidateOrderPreflightStatus.FAIL
        assert snapshot.evidence[0].builder_passed is False

    def test_insufficient_cash_produces_fail(self) -> None:
        preflight = CandidateOrderPreflight()
        portfolio = _make_portfolio(available_cash_krw=Decimal("0"))
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), portfolio,
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.status == CandidateOrderPreflightStatus.FAIL
        assert snapshot.evidence[0].builder_passed is False

    def test_sell_no_position_produces_fail(self) -> None:
        preflight = CandidateOrderPreflight()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.02"),
            weight_delta=Decimal("-0.03"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-sell",
        )
        portfolio = _make_portfolio(current_position_qty=0)
        snapshot = preflight.run(
            delta, _make_market(), portfolio,
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.status == CandidateOrderPreflightStatus.FAIL

    def test_fail_snapshot_has_errors(self) -> None:
        preflight = CandidateOrderPreflight()
        portfolio = _make_portfolio(available_cash_krw=Decimal("0"))
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), portfolio,
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert len(snapshot.errors) > 0

    def test_fail_evidence_next_stage_not_allowed(self) -> None:
        preflight = CandidateOrderPreflight()
        portfolio = _make_portfolio(available_cash_krw=Decimal("0"))
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), portfolio,
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.evidence[0].next_stage_allowed is False


class TestPreflightSafetyConstraints:
    """Model-level safety constraint enforcement."""

    def test_evidence_rejects_oms_submit_allowed(self) -> None:
        with pytest.raises(ValueError, match="OMS submit must remain forbidden"):
            CandidateOrderPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                side_hint="BUY",
                current_weight=Decimal("0"),
                target_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                reason_codes=[CandidateOrderPreflightReasonCode.PREFLIGHT_PASS],
                oms_submit_allowed=True,
            )

    def test_evidence_rejects_approval_gate_called(self) -> None:
        with pytest.raises(ValueError, match="Approval gate must not be called"):
            CandidateOrderPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                side_hint="BUY",
                current_weight=Decimal("0"),
                target_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                reason_codes=[CandidateOrderPreflightReasonCode.PREFLIGHT_PASS],
                approval_gate_called=True,
            )

    def test_evidence_rejects_network_calls(self) -> None:
        with pytest.raises(ValueError, match="Network calls are forbidden"):
            CandidateOrderPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                side_hint="BUY",
                current_weight=Decimal("0"),
                target_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                reason_codes=[CandidateOrderPreflightReasonCode.PREFLIGHT_PASS],
                network_calls=1,
            )

    def test_manifest_rejects_oms_submit_attempted(self) -> None:
        with pytest.raises(ValueError, match="OMS submit attempts are forbidden"):
            CandidateOrderPreflightManifest(
                snapshot_id="test-snap",
                strategy_id="MOM",
                as_of_date=AS_OF_DATE,
                created_at=NOW,
                status=CandidateOrderPreflightStatus.PASS,
                evidence_count=1,
                reason_counts={"PREFLIGHT_PASS": 1},
                output_fingerprint="a" * 64,
                policy={},
                oms_submit_attempted=True,
            )

    def test_manifest_rejects_approval_gate_called(self) -> None:
        with pytest.raises(ValueError, match="Approval gate must not be called"):
            CandidateOrderPreflightManifest(
                snapshot_id="test-snap",
                strategy_id="MOM",
                as_of_date=AS_OF_DATE,
                created_at=NOW,
                status=CandidateOrderPreflightStatus.PASS,
                evidence_count=1,
                reason_counts={"PREFLIGHT_PASS": 1},
                output_fingerprint="a" * 64,
                policy={},
                approval_gate_called=True,
            )

    def test_manifest_rejects_network_calls(self) -> None:
        with pytest.raises(ValueError, match="Network calls are forbidden"):
            CandidateOrderPreflightManifest(
                snapshot_id="test-snap",
                strategy_id="MOM",
                as_of_date=AS_OF_DATE,
                created_at=NOW,
                status=CandidateOrderPreflightStatus.PASS,
                evidence_count=1,
                reason_counts={"PREFLIGHT_PASS": 1},
                output_fingerprint="a" * 64,
                policy={},
                network_calls=1,
            )


class TestPreflightForbiddenKeys:
    """Executable and sensitive field rejection in _assert_preflight_safe."""

    def test_safe_dict_passes(self) -> None:
        _assert_preflight_safe({"symbol": "005930", "builder_passed": True})

    def test_quantity_rejected(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"quantity": 100})

    def test_price_rejected(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"price": 70000})

    def test_order_value_rejected(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"order_value": 7000000})

    def test_client_order_id_rejected(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"client_order_id": "test-001"})

    def test_broker_order_id_rejected(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"broker_order_id": "broker-001"})

    def test_api_key_rejected(self) -> None:
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            _assert_preflight_safe({"api_key": "secret123"})

    def test_token_rejected(self) -> None:
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            _assert_preflight_safe({"token": "abc"})

    def test_secret_rejected(self) -> None:
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            _assert_preflight_safe({"secret": "abc"})

    def test_password_rejected(self) -> None:
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            _assert_preflight_safe({"password": "abc"})

    def test_raw_candidate_rejected(self) -> None:
        with pytest.raises(ValueError, match="Raw preflight field is forbidden"):
            _assert_preflight_safe({"raw_candidate": {}})

    def test_raw_response_rejected(self) -> None:
        with pytest.raises(ValueError, match="Raw preflight field is forbidden"):
            _assert_preflight_safe({"raw_response": {}})

    def test_nested_forbidden_key_rejected(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"evidence": [{"quantity": 100}]})


class TestPreflightManifestWriter:
    """Manifest writer tests with redaction enforcement."""

    def test_manifest_written_atomically(self, tmp_path: Path) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        path = write_candidate_order_preflight_manifest(
            snapshot, artifact_root=tmp_path,
        )
        assert path.exists()
        payload = json.loads(path.read_text())
        assert "manifest" in payload
        assert "evidence" in payload

    def test_manifest_has_no_executable_fields(self, tmp_path: Path) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        path = write_candidate_order_preflight_manifest(
            snapshot, artifact_root=tmp_path,
        )
        content = path.read_text()
        assert '"quantity"' not in content
        assert '"price"' not in content

    def test_manifest_no_overwrite(self, tmp_path: Path) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        write_candidate_order_preflight_manifest(snapshot, artifact_root=tmp_path)
        with pytest.raises(FileExistsError):
            write_candidate_order_preflight_manifest(snapshot, artifact_root=tmp_path)

    def test_manifest_oms_submit_false(self, tmp_path: Path) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        path = write_candidate_order_preflight_manifest(
            snapshot, artifact_root=tmp_path,
        )
        payload = json.loads(path.read_text())
        assert payload["manifest"]["oms_submit_attempted"] is False
        assert payload["manifest"]["approval_gate_called"] is False
        assert payload["manifest"]["network_calls"] == 0


class TestPreflightNoLiveMode:
    """No live_auto or live_approval activation."""

    def test_preflight_uses_dry_run_mode(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        assert snapshot.manifest.oms_submit_attempted is False
        assert snapshot.manifest.approval_gate_called is False

    def test_no_live_auto_activation(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(), _make_market(), _make_portfolio(),
            as_of_date=AS_OF_DATE, now=NOW,
        )
        for evidence in snapshot.evidence:
            assert evidence.oms_submit_allowed is False
            assert evidence.approval_gate_called is False
