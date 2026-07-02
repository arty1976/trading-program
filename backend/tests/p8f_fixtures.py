from __future__ import annotations

from backend.tests.p8e_fixtures import P8E_NOW, evaluate, passing_context


P8F_NOW = P8E_NOW


def pass_evaluation():
    """RISK_PASS evaluation evidence."""
    return evaluate()


def reject_evaluation():
    """RISK_REJECT evaluation evidence (trading halt breach)."""
    return evaluate(context=passing_context(trading_halt_flag=True))


def fail_evaluation():
    """FAIL evaluation evidence (missing quote price context)."""
    return evaluate(context=passing_context(quote_price_krw=None))


def pass_evidence_document():
    """A P8E operator-safe export used as P8F record input."""
    return {
        "schema_version": "p8e.v1",
        "kis_virtual_pretrade_risk": pass_evaluation().model_dump(mode="json"),
    }
