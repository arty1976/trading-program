from datetime import date
from decimal import Decimal

from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.trading.paper_e2e_models import (
    EXECUTED_STAGE_ORDER,
    PaperE2ERunRequest,
    PaperE2EStatus,
    PaperE2EStepName,
    PaperE2EStepStatus,
)
from backend.trading.paper_e2e_runner import PaperE2ERunner


def _by_stage(result):
    return {step.stage: step for step in result.manifest.steps}


def test_runner_connects_p5a_through_p5i_with_zero_network_calls():
    result = PaperE2ERunner().run()
    steps = _by_stage(result)

    assert result.manifest.status is PaperE2EStatus.PASS
    assert all(steps[stage].network_calls == 0 for stage in EXECUTED_STAGE_ORDER)
    assert result.manifest.safety.external_network_calls == {
        "DART": 0,
        "KIS": 0,
        "KRX": 0,
        "OMS": 0,
        "OPENROUTER": 0,
        "TELEGRAM": 0,
    }
    assert result.redacted_preflight.builder_output_redacted is True
    assert result.redacted_preflight.executable_order_fields_present is False
    assert steps[PaperE2EStepName.APPROVAL_GATE].executed is False
    assert steps[PaperE2EStepName.OMS_SUBMIT].executed is False


def test_fixture_runner_is_deterministic_for_identical_request():
    request = PaperE2ERunRequest()
    first = PaperE2ERunner().run(request)
    second = PaperE2ERunner().run(request)

    assert first.manifest.output_fingerprint == second.manifest.output_fingerprint
    assert first.manifest.lineage.lineage_fingerprint == (
        second.manifest.lineage.lineage_fingerprint
    )
    assert first.redacted_preflight.summary_fingerprint == (
        second.redacted_preflight.summary_fingerprint
    )


class _UniverseMustNotRun:
    def build(self, **kwargs):
        raise AssertionError("UniverseBuilder ran after a WARN collector")


def test_warn_collector_blocks_every_downstream_stage():
    result = PaperE2ERunner(universe_builder=_UniverseMustNotRun()).run(
        PaperE2ERunRequest(daily_target_date=date(2026, 6, 23))
    )
    steps = _by_stage(result)

    assert result.manifest.status is PaperE2EStatus.BLOCKED
    assert steps[PaperE2EStepName.COLLECTORS].status is PaperE2EStepStatus.WARN
    assert all(
        steps[stage].status is PaperE2EStepStatus.BLOCKED
        for stage in EXECUTED_STAGE_ORDER[1:]
    )


def test_nonzero_collector_network_count_fails_closed_before_universe():
    def replay_with_network(collector_name, *args, **kwargs):
        result = replay_collector_fixture(collector_name, *args, **kwargs)
        if str(collector_name) == "krx-listed":
            return result.model_copy(update={"network_calls": 1})
        return result

    result = PaperE2ERunner(
        universe_builder=_UniverseMustNotRun(),
        collector_replay=replay_with_network,
    ).run()
    steps = _by_stage(result)

    assert result.manifest.status is PaperE2EStatus.BLOCKED
    assert steps[PaperE2EStepName.COLLECTORS].status is PaperE2EStepStatus.FAIL
    assert steps[PaperE2EStepName.COLLECTORS].network_calls == 1
    assert steps[PaperE2EStepName.UNIVERSE].executed is False


def test_risk_guard_warn_blocks_p5j_instead_of_advancing_to_approval():
    result = PaperE2ERunner().run(
        PaperE2ERunRequest(bid_ask_spread_pct=Decimal("0.019"))
    )
    steps = _by_stage(result)

    assert result.manifest.status is PaperE2EStatus.BLOCKED
    assert (
        steps[PaperE2EStepName.CANDIDATE_ORDER_PREFLIGHT].status
        is PaperE2EStepStatus.WARN
    )
    assert steps[PaperE2EStepName.APPROVAL_GATE].executed is False
    assert steps[PaperE2EStepName.OMS_SUBMIT].executed is False


def test_crisis_regime_fails_closed_at_candidate_evidence_boundary():
    result = PaperE2ERunner().run(
        PaperE2ERunRequest(market_volatility=Decimal("0.08"))
    )
    steps = _by_stage(result)

    assert result.manifest.status is PaperE2EStatus.FAIL
    assert steps[PaperE2EStepName.FACTOR_REGIME].status is PaperE2EStepStatus.PASS
    assert (
        steps[PaperE2EStepName.CANDIDATE_EVIDENCE].status
        is PaperE2EStepStatus.FAIL
    )
    assert steps[PaperE2EStepName.TARGET_WEIGHT].executed is False
