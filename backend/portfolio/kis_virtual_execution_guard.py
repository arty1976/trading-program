"""P6K operational guards: env preflight and one-time execution dedupe.

Credential checks expose only presence/count — never a credential value.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.kis_virtual_execution_models import ExecutionReason


REQUIRED_CREDENTIALS = ("KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ACCOUNT_NO")


class KisVirtualExecutionGuardError(RuntimeError):
    """Raised when an operational precondition for execution is not met."""


class EnvPreflight(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: bool
    reason_codes: list[str] = Field(default_factory=list)
    credentials_present: bool
    credential_count: int = Field(ge=0)


def evaluate_env_preflight(settings: Any) -> EnvPreflight:
    """Validate the virtual-only runtime invariants without reading secrets."""
    reasons: list[str] = []
    if getattr(settings, "TRADING_MODE", None) != "kis_virtual":
        reasons.append("TRADING_MODE_NOT_KIS_VIRTUAL")
    if getattr(settings, "KIS_ENV", None) != "virtual":
        reasons.append("KIS_ENV_NOT_VIRTUAL")
    if bool(getattr(settings, "LIVE_AUTO_ENABLED", False)):
        reasons.append("LIVE_AUTO_ENABLED_TRUE")
    if bool(getattr(settings, "KIS_REAL_ORDER_ENABLED", False)):
        reasons.append("KIS_REAL_ORDER_ENABLED_TRUE")

    credential_count = sum(
        1
        for name in REQUIRED_CREDENTIALS
        if str(getattr(settings, name, "") or "").strip()
    )
    credentials_present = credential_count == len(REQUIRED_CREDENTIALS)
    if not credentials_present:
        reasons.append("CREDENTIALS_MISSING")

    return EnvPreflight(
        ok=not reasons,
        reason_codes=sorted(reasons),
        credentials_present=credentials_present,
        credential_count=credential_count,
    )


def assert_env_preflight(settings: Any) -> EnvPreflight:
    preflight = evaluate_env_preflight(settings)
    if not preflight.ok:
        raise KisVirtualExecutionGuardError(
            "ENV_INVALID:" + ",".join(preflight.reason_codes)
        )
    return preflight


def check_repeat_guard(
    *,
    existing_pass_exists: bool,
    allow_repeat: bool,
    reason: str,
) -> ExecutionReason | None:
    """Return the blocking reason for a repeat attempt, or None if permitted."""
    if existing_pass_exists and not allow_repeat:
        return ExecutionReason.DUPLICATE_EXECUTION
    if existing_pass_exists and allow_repeat and not (reason or "").strip():
        return ExecutionReason.REPEAT_REASON_REQUIRED
    return None
