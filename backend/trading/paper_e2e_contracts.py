"""Fail-closed contracts for P5J dry-run evidence."""

from __future__ import annotations

import re
from typing import Any

from backend.trading.paper_e2e_manifest import (
    canonical_fingerprint,
    paper_e2e_output_fingerprint,
)
from backend.trading.paper_e2e_models import (
    EXECUTED_STAGE_ORDER,
    PaperE2EManifest,
    PaperE2EStatus,
    PaperE2EStepName,
    PaperE2EStepStatus,
)


class PaperE2EContractError(RuntimeError):
    """Raised when P5J evidence is unsafe or cannot continue downstream."""


_FORBIDDEN_KEY_RE = re.compile(
    r"(?:^qty$|^quantity$|order[_-]?(?:qty|quantity|price)|limit[_-]?price|"
    r"market[_-]?order|broker[_-]?order[_-]?id|account[_-]?(?:no|number)|"
    r"hashkey|tr[_-]?id|api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"bot[_-]?token|secret|raw[_-]?(?:response|payload|collector|qwen|glm|data))",
    re.IGNORECASE,
)


def assert_paper_e2e_external_safe(value: Any, *, path: str = "root") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if _FORBIDDEN_KEY_RE.search(key_text):
                raise PaperE2EContractError(
                    f"Forbidden P5J external evidence field at {path}.{key_text}"
                )
            assert_paper_e2e_external_safe(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            assert_paper_e2e_external_safe(item, path=f"{path}[{index}]")


def assert_paper_e2e_ready(manifest: PaperE2EManifest) -> None:
    """Validate a complete P5A-P5I pass with intentionally closed execution gates."""

    if manifest.status is not PaperE2EStatus.PASS:
        raise PaperE2EContractError("P5J_MANIFEST_NOT_PASS")
    by_stage = {step.stage: step for step in manifest.steps}
    for stage in EXECUTED_STAGE_ORDER:
        step = by_stage[stage]
        if step.status is not PaperE2EStepStatus.PASS or not step.executed:
            raise PaperE2EContractError(f"P5J_STAGE_NOT_PASS:{stage.value}")
        if step.network_calls != 0:
            raise PaperE2EContractError(f"P5J_NETWORK_CALLS_NOT_ZERO:{stage.value}")
    for stage in (PaperE2EStepName.APPROVAL_GATE, PaperE2EStepName.OMS_SUBMIT):
        step = by_stage[stage]
        if step.status is not PaperE2EStepStatus.BLOCKED or step.executed:
            raise PaperE2EContractError(f"P5J_EXECUTION_BOUNDARY_OPEN:{stage.value}")
    if manifest.safety.approval_gate_called:
        raise PaperE2EContractError("P5J_APPROVAL_GATE_CALLED")
    if manifest.safety.oms_submit_attempted:
        raise PaperE2EContractError("P5J_OMS_SUBMIT_ATTEMPTED")
    if any(manifest.safety.external_network_calls.values()):
        raise PaperE2EContractError("P5J_EXTERNAL_NETWORK_CALLS_NOT_ZERO")

    links = manifest.lineage.links
    if [link.stage for link in links] != list(EXECUTED_STAGE_ORDER):
        raise PaperE2EContractError("P5J_LINEAGE_INCOMPLETE")
    expected_lineage_fingerprint = canonical_fingerprint(
        [link.model_dump(mode="json") for link in links]
    )
    if expected_lineage_fingerprint != manifest.lineage.lineage_fingerprint:
        raise PaperE2EContractError("P5J_LINEAGE_FINGERPRINT_MISMATCH")
    expected_output_fingerprint = paper_e2e_output_fingerprint(
        as_of_date=manifest.as_of_date,
        status=manifest.status,
        steps=manifest.steps,
        lineage_fingerprint=manifest.lineage.lineage_fingerprint,
        safety=manifest.safety,
        warnings=manifest.warnings,
        errors=manifest.errors,
    )
    if expected_output_fingerprint != manifest.output_fingerprint:
        raise PaperE2EContractError("P5J_OUTPUT_FINGERPRINT_MISMATCH")

    outputs = {link.stage: link.output_fingerprint for link in links}
    _require_inputs(
        links[1].input_fingerprints,
        set(links[0].input_fingerprints) | {"collectors"},
        "P5B",
    )
    if links[1].input_fingerprints.get("collectors") != outputs[PaperE2EStepName.COLLECTORS]:
        raise PaperE2EContractError("P5J_LINEAGE_MISMATCH:P5B")
    expected_edges = {
        PaperE2EStepName.FACTOR_REGIME: {"universe": outputs[PaperE2EStepName.UNIVERSE]},
        PaperE2EStepName.CANDIDATE_EVIDENCE: {
            "universe": outputs[PaperE2EStepName.UNIVERSE],
            "factor": outputs[PaperE2EStepName.FACTOR_REGIME],
        },
        PaperE2EStepName.TARGET_WEIGHT: {
            "candidate_evidence": outputs[PaperE2EStepName.CANDIDATE_EVIDENCE]
        },
        PaperE2EStepName.AI_DECISION_BRIDGE: {
            "target_weight": outputs[PaperE2EStepName.TARGET_WEIGHT]
        },
        PaperE2EStepName.PORTFOLIO_STATE: {
            "target_weight": outputs[PaperE2EStepName.TARGET_WEIGHT],
            "ai_decision_bridge": outputs[PaperE2EStepName.AI_DECISION_BRIDGE],
        },
        PaperE2EStepName.TRADE_INTENT: {
            "target_weight": outputs[PaperE2EStepName.TARGET_WEIGHT],
            "ai_decision_bridge": outputs[PaperE2EStepName.AI_DECISION_BRIDGE],
            "portfolio_state": outputs[PaperE2EStepName.PORTFOLIO_STATE],
        },
        PaperE2EStepName.CANDIDATE_ORDER_PREFLIGHT: {
            "target_weight": outputs[PaperE2EStepName.TARGET_WEIGHT],
            "ai_decision_bridge": outputs[PaperE2EStepName.AI_DECISION_BRIDGE],
            "portfolio_state": outputs[PaperE2EStepName.PORTFOLIO_STATE],
            "trade_intent": outputs[PaperE2EStepName.TRADE_INTENT],
        },
    }
    for link in links[2:]:
        expected = expected_edges[link.stage]
        for name, fingerprint in expected.items():
            if link.input_fingerprints.get(name) != fingerprint:
                raise PaperE2EContractError(
                    f"P5J_LINEAGE_MISMATCH:{link.stage.value}:{name}"
                )
    assert_paper_e2e_external_safe(manifest.model_dump(mode="json"))


def _require_inputs(actual: dict[str, str], required: set[str], stage: str) -> None:
    if not required.issubset(actual):
        raise PaperE2EContractError(f"P5J_LINEAGE_INPUT_MISSING:{stage}")
