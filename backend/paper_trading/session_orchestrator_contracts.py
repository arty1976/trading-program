"""P6E session orchestrator contracts — fail-closed gate before day manifest."""

from __future__ import annotations

from backend.paper_trading.session_orchestrator_models import (
    ORCHESTRATOR_STAGE_NAMES,
    OrchestratorStageStatus,
    PaperDaySessionInput,
    PaperDaySessionManifest,
)


class PaperSessionOrchestratorContractError(RuntimeError):
    """Raised when a P6E session manifest fails a contract check."""


def assert_day_session_manifest_pass(manifest: PaperDaySessionManifest) -> None:
    """Assert the day session manifest is safe to hand off downstream.

    Checks:
    - No stages with FAIL or SKIPPED status
    - network_calls == 0
    - oms_submit_attempted is False
    - contains_broker_identifiers is False
    - output_fingerprint is present
    """
    try:
        PaperDaySessionManifest.model_validate(manifest.model_dump(mode="python"))
    except Exception as exc:
        raise PaperSessionOrchestratorContractError(
            "DAY_SESSION_MANIFEST_INVALID"
        ) from exc
    if [stage.stage for stage in manifest.stages] != ORCHESTRATOR_STAGE_NAMES:
        raise PaperSessionOrchestratorContractError(
            "DAY_SESSION_MANIFEST_STAGE_ORDER_INVALID"
        )
    non_pass = [
        stage.stage
        for stage in manifest.stages
        if stage.status is not OrchestratorStageStatus.PASS
    ]
    if non_pass:
        raise PaperSessionOrchestratorContractError(
            f"DAY_SESSION_MANIFEST_HAS_NON_PASS_STAGES:{','.join(non_pass)}"
        )
    if manifest.network_calls != 0:
        raise PaperSessionOrchestratorContractError(
            "DAY_SESSION_MANIFEST_NETWORK_CALLS_NONZERO"
        )
    if manifest.oms_submit_attempted is not False:
        raise PaperSessionOrchestratorContractError(
            "DAY_SESSION_MANIFEST_OMS_SUBMIT_ATTEMPTED"
        )
    if manifest.contains_broker_identifiers is not False:
        raise PaperSessionOrchestratorContractError(
            "DAY_SESSION_MANIFEST_CONTAINS_BROKER_IDENTIFIERS"
        )
    if not manifest.output_fingerprint or len(manifest.output_fingerprint) != 64:
        raise PaperSessionOrchestratorContractError(
            "DAY_SESSION_MANIFEST_INVALID_FINGERPRINT"
        )


def validate_orchestrator_inputs(
    *,
    p5j_run_id: str,
    strategy_id: str,
    starting_cash_krw: float | int,
) -> None:
    """Validate orchestrator CLI inputs before constructing the session."""
    if not p5j_run_id or not p5j_run_id.strip():
        raise PaperSessionOrchestratorContractError(
            "ORCHESTRATOR_INPUT_P5J_RUN_ID_EMPTY"
        )
    if not strategy_id or not strategy_id.strip():
        raise PaperSessionOrchestratorContractError(
            "ORCHESTRATOR_INPUT_STRATEGY_ID_EMPTY"
        )
    if starting_cash_krw <= 0:
        raise PaperSessionOrchestratorContractError(
            "ORCHESTRATOR_INPUT_STARTING_CASH_NOT_POSITIVE"
        )


def validate_session_lineage(
    *,
    session_input: PaperDaySessionInput,
    p5j_manifest: object,
    market_snapshots: list[object],
    order_intents: list[dict],
) -> None:
    """Bind P5J, market, and preflight evidence to one session input."""
    manifest_run_id = getattr(p5j_manifest, "run_id", None)
    manifest_date = getattr(p5j_manifest, "as_of_date", None)
    if manifest_run_id != session_input.p5j_run_id:
        raise PaperSessionOrchestratorContractError(
            "ORCHESTRATOR_P5J_RUN_ID_MISMATCH"
        )
    if manifest_date != session_input.session_date:
        raise PaperSessionOrchestratorContractError(
            "ORCHESTRATOR_P5J_SESSION_DATE_MISMATCH"
        )
    if not market_snapshots:
        raise PaperSessionOrchestratorContractError(
            "ORCHESTRATOR_MARKET_SNAPSHOTS_EMPTY"
        )
    market_by_symbol: dict[str, object] = {}
    for snapshot in market_snapshots:
        symbol = str(getattr(snapshot, "symbol", ""))
        if not symbol or symbol in market_by_symbol:
            raise PaperSessionOrchestratorContractError(
                "ORCHESTRATOR_MARKET_SYMBOL_DUPLICATE_OR_EMPTY"
            )
        if getattr(snapshot, "as_of_date", None) != session_input.session_date:
            raise PaperSessionOrchestratorContractError(
                "ORCHESTRATOR_MARKET_SESSION_DATE_MISMATCH"
            )
        if getattr(snapshot, "network_calls", None) != 0:
            raise PaperSessionOrchestratorContractError(
                "ORCHESTRATOR_MARKET_NETWORK_CALLS_NONZERO"
            )
        market_by_symbol[symbol] = snapshot
    if not order_intents:
        raise PaperSessionOrchestratorContractError(
            "ORCHESTRATOR_ORDER_INTENTS_EMPTY"
        )
    for intent in order_intents:
        symbol = str(intent.get("symbol", ""))
        preflight = intent.get("preflight")
        if not symbol or preflight is None:
            raise PaperSessionOrchestratorContractError(
                "ORCHESTRATOR_PREFLIGHT_MISSING"
            )
        if symbol not in market_by_symbol:
            raise PaperSessionOrchestratorContractError(
                "ORCHESTRATOR_PREFLIGHT_MARKET_MISSING"
            )
        if getattr(preflight, "symbol", None) != symbol:
            raise PaperSessionOrchestratorContractError(
                "ORCHESTRATOR_PREFLIGHT_SYMBOL_MISMATCH"
            )
        if getattr(preflight, "strategy_id", None) != session_input.strategy_id:
            raise PaperSessionOrchestratorContractError(
                "ORCHESTRATOR_PREFLIGHT_STRATEGY_MISMATCH"
            )
