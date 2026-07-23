"""P9X fixtures: replay P9W/P9V/P9U/P8U/P8V/P8W evidence without mutation."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_dual_write_capture_verification_runner import (
    verify_and_record_dual_write_capture_apply,
    verify_dual_write_capture_apply,
)
from backend.tests.p9v_fixtures import P9V_AFTER_TTL
from backend.tests.p9w_fixtures import (
    DualWriteCaptureApplyContext,
    apply_p9w,
    authorized_context_p9w,
)


P9X_NOW = P9V_AFTER_TTL + timedelta(days=1)


class DualWriteCaptureVerificationContext:
    def __init__(
        self,
        *,
        apply_ctx: DualWriteCaptureApplyContext,
        apply_evidence,
        root: Path,
    ) -> None:
        self.apply_ctx = apply_ctx
        self.apply_evidence = apply_evidence
        self.verification_manifest_path = root / "p9x-verification.jsonl"
        self.export_json_path = root / "p9x-verification.json"
        self.export_markdown_path = root / "p9x-verification.md"


async def verified_context_p9x(session, tmp_path):
    apply_ctx = await authorized_context_p9w(session, tmp_path)
    apply_evidence = apply_p9w(apply_ctx)
    return DualWriteCaptureVerificationContext(
        apply_ctx=apply_ctx,
        apply_evidence=apply_evidence,
        root=tmp_path,
    )


def p9x_kwargs(ctx: DualWriteCaptureVerificationContext, **overrides):
    apply_ctx = ctx.apply_ctx
    defaults = {
        "stored_readiness": apply_ctx.stored,
        "authorization_journal_path": apply_ctx.auth_ctx.journal_path,
        "prerequisites": apply_ctx.prerequisites,
        "live_activation_state": apply_ctx.live_state,
        "apply_journal_path": apply_ctx.apply_journal_path,
        "capture_manifest_path": apply_ctx.capture_manifest_path,
        "store_path": apply_ctx.store_path,
        "report_path": apply_ctx.report_path,
        "verified_at": P9X_NOW,
    }
    defaults.update(overrides)
    return defaults


def verify_p9x(ctx: DualWriteCaptureVerificationContext, **overrides):
    return verify_dual_write_capture_apply(**p9x_kwargs(ctx, **overrides))


def verify_and_record_p9x(ctx: DualWriteCaptureVerificationContext, **overrides):
    return verify_and_record_dual_write_capture_apply(
        verification_manifest_path=ctx.verification_manifest_path,
        export_json_path=ctx.export_json_path,
        export_markdown_path=ctx.export_markdown_path,
        **p9x_kwargs(ctx, **overrides),
    )


__all__ = [
    "P9X_NOW",
    "DualWriteCaptureVerificationContext",
    "p9x_kwargs",
    "verified_context_p9x",
    "verify_and_record_p9x",
    "verify_p9x",
]
