"""P9Y fixtures: close a P9X-verified authorized dual-write capture."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_dual_write_capture_closeout_runner import (
    close_dual_write_capture,
)
from backend.tests.p9x_fixtures import (
    P9X_NOW,
    DualWriteCaptureVerificationContext,
    p9x_kwargs,
    verified_context_p9x,
    verify_and_record_p9x,
)


P9Y_NOW = P9X_NOW + timedelta(minutes=5)


class DualWriteCaptureCloseoutContext:
    def __init__(
        self,
        *,
        verification_ctx: DualWriteCaptureVerificationContext,
        verification_evidence,
        root: Path,
    ) -> None:
        self.verification_ctx = verification_ctx
        self.verification_evidence = verification_evidence
        self.closeout_journal_path = root / "p9y-closeout.jsonl"
        self.closeout_manifest_path = root / "p9y-closeout-manifest.jsonl"
        self.export_json_path = root / "p9y-closeout.json"
        self.export_markdown_path = root / "p9y-closeout.md"


async def closeable_context_p9y(session, tmp_path):
    verification_ctx = await verified_context_p9x(session, tmp_path)
    verification_evidence = verify_and_record_p9x(verification_ctx)
    return DualWriteCaptureCloseoutContext(
        verification_ctx=verification_ctx,
        verification_evidence=verification_evidence,
        root=tmp_path,
    )


def p9y_kwargs(ctx: DualWriteCaptureCloseoutContext, **overrides):
    defaults = {
        **p9x_kwargs(ctx.verification_ctx, verified_at=P9Y_NOW),
        "p9x_manifest_path": ctx.verification_ctx.verification_manifest_path,
        "closeout_journal_path": ctx.closeout_journal_path,
        "closeout_manifest_path": ctx.closeout_manifest_path,
        "now": P9Y_NOW,
        "p9x_verified_at": P9Y_NOW,
        "export_json_path": ctx.export_json_path,
        "export_markdown_path": ctx.export_markdown_path,
    }
    defaults.update(overrides)
    return defaults


def close_p9y(ctx: DualWriteCaptureCloseoutContext, **overrides):
    return close_dual_write_capture(**p9y_kwargs(ctx, **overrides))


__all__ = [
    "P9Y_NOW",
    "DualWriteCaptureCloseoutContext",
    "closeable_context_p9y",
    "close_p9y",
    "p9y_kwargs",
]
