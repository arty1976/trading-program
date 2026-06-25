"""Tests for P5J End-to-End Dry Run Orchestration.

Covers:
1. Step-by-step lineage fingerprints with hash chain validation
2. network_calls=0 verification for every step
3. Fail-closed policy enforcement checks
4. Secret-safe manifest (no API keys, no order quantity/price in clear text)
5. oms_submit_attempted=false confirmation
6. LIVE_AUTO_ENABLED=false and KIS_REAL_ORDER_ENABLED=false config verification
7. Orchestrator aborts chain immediately if any step returns FAILED or NO_TRADE
8. No real KRX/DART/KIS/OpenRouter/Telegram/OMS network calls permitted
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from backend.config import Settings
from backend.db.base import Base
from backend.utils.manifest import (
    DRY_RUN_MANIFEST_SCHEMA_VERSION,
    ConfigVerification,
    DryRunManifest,
    DryRunOverallStatus,
    DryRunStepResult,
    DryRunStepStatus,
    assert_manifest_secret_safe,
    compute_fingerprint,
    compute_lineage_chain_hash,
)
from backend.run_trading_day import (
    P5_STEPS,
    StepExecutor,
    run_p5j_dry_run,
    run_trading_day,
)


KST = ZoneInfo("Asia/Seoul")

# --- Fixtures ---


@pytest.fixture
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove all config-related environment variables for test isolation."""
    for key in [
        "TRADING_MODE",
        "KIS_ENV",
        "KIS_APP_KEY",
        "KIS_APP_SECRET",
        "KIS_ACCOUNT_NO",
        "KIS_ACCOUNT_PASSWORD",
        "DATABASE_URL",
        "DAILY_LOSS_LIMIT",
        "MAX_POSITION_WEIGHT",
        "MAX_PORTFOLIO_ITEMS",
        "LOG_LEVEL",
        "TZ",
        "LIVE_AUTO_ENABLED",
        "KIS_REAL_ORDER_ENABLED",
        "KIS_REAL_READ_ONLY_ENABLED",
        "OPENROUTER_API_KEY",
        "TELEGRAM_ALERTS_ENABLED",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    ]:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def dry_run_settings(_clean_env: None) -> Settings:
    """Return a Settings instance configured for dry_run mode."""
    return Settings(_env_file=None)


@pytest.fixture
def target_date() -> datetime:
    return datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)


@pytest.fixture
def in_memory_engine():
    """Create an in-memory SQLite engine with StaticPool for cross-session persistence."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    return engine


@pytest.fixture
async def initialized_db(in_memory_engine):
    """Initialize the in-memory database with all tables."""
    async with in_memory_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield in_memory_engine
    await in_memory_engine.dispose()


@pytest.fixture
async def patch_db_session(initialized_db):
    """Patch get_session to use the in-memory engine."""
    factory = async_sessionmaker(
        initialized_db,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def mock_get_session():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    with patch("backend.db.session.get_session", mock_get_session):
        yield mock_get_session


# --- ConfigVerification Tests ---


class TestConfigVerification:
    """Tests for config verification in the dry-run manifest."""

    def test_valid_dry_run_config(self, dry_run_settings: Settings):
        """Valid dry_run config passes verification."""
        cv = ConfigVerification(
            trading_mode=dry_run_settings.TRADING_MODE,
            kis_env=dry_run_settings.KIS_ENV,
            live_auto_enabled=dry_run_settings.LIVE_AUTO_ENABLED,
            kis_real_order_enabled=dry_run_settings.KIS_REAL_ORDER_ENABLED,
            live_auto_require_release_manifest=dry_run_settings.LIVE_AUTO_REQUIRE_RELEASE_MANIFEST,
        )
        assert cv.trading_mode == "dry_run"
        assert cv.kis_env == ""
        assert cv.live_auto_enabled is False
        assert cv.kis_real_order_enabled is False

    def test_rejects_non_dry_run_mode(self):
        """ConfigVerification rejects non-dry_run trading mode."""
        with pytest.raises(ValueError, match="TRADING_MODE must be 'dry_run'"):
            ConfigVerification(
                trading_mode="live_auto",
                kis_env="real",
                live_auto_enabled=False,
                kis_real_order_enabled=False,
                live_auto_require_release_manifest=True,
            )

    def test_rejects_live_auto_enabled(self):
        """ConfigVerification rejects LIVE_AUTO_ENABLED=true."""
        with pytest.raises(ValueError, match="LIVE_AUTO_ENABLED must be false"):
            ConfigVerification(
                trading_mode="dry_run",
                kis_env="",
                live_auto_enabled=True,
                kis_real_order_enabled=False,
                live_auto_require_release_manifest=True,
            )

    def test_rejects_kis_real_order_enabled(self):
        """ConfigVerification rejects KIS_REAL_ORDER_ENABLED=true."""
        with pytest.raises(ValueError, match="KIS_REAL_ORDER_ENABLED must be false"):
            ConfigVerification(
                trading_mode="dry_run",
                kis_env="",
                live_auto_enabled=False,
                kis_real_order_enabled=True,
                live_auto_require_release_manifest=True,
            )

    def test_rejects_non_empty_kis_env(self):
        """ConfigVerification rejects non-empty KIS_ENV for dry_run."""
        with pytest.raises(ValueError, match="KIS_ENV must be empty string"):
            ConfigVerification(
                trading_mode="dry_run",
                kis_env="virtual",
                live_auto_enabled=False,
                kis_real_order_enabled=False,
                live_auto_require_release_manifest=True,
            )


# --- DryRunStepResult Tests ---


class TestDryRunStepResult:
    """Tests for individual step result validation."""

    def test_valid_pass_step(self):
        """A valid PASS step result is accepted."""
        step = DryRunStepResult(
            step_id="P5A",
            step_name="Data Collection",
            status=DryRunStepStatus.PASS,
            input_fingerprint="a" * 64,
            output_fingerprint="b" * 64,
            lineage_chain_hash="c" * 64,
            network_calls=0,
            fail_closed_checks=["network_calls_zero"],
        )
        assert step.status == DryRunStepStatus.PASS
        assert step.network_calls == 0

    def test_rejects_non_zero_network_calls(self):
        """Step result with non-zero network_calls is rejected."""
        with pytest.raises(ValueError, match="network_calls must be 0"):
            DryRunStepResult(
                step_id="P5A",
                step_name="Data Collection",
                status=DryRunStepStatus.PASS,
                network_calls=1,
            )

    def test_abort_point_requires_reason(self):
        """is_abort_point=True requires abort_reason."""
        with pytest.raises(ValueError, match="is_abort_point is true but abort_reason is empty"):
            DryRunStepResult(
                step_id="P5A",
                step_name="Data Collection",
                status=DryRunStepStatus.FAIL,
                is_abort_point=True,
                abort_reason=None,
            )

    def test_abort_point_requires_fail_or_no_trade(self):
        """is_abort_point=True requires status FAIL or NO_TRADE."""
        with pytest.raises(ValueError, match="is_abort_point is true but status"):
            DryRunStepResult(
                step_id="P5A",
                step_name="Data Collection",
                status=DryRunStepStatus.PASS,
                is_abort_point=True,
                abort_reason="test",
            )

    def test_skipped_step_is_valid(self):
        """A SKIPPED step is valid."""
        step = DryRunStepResult(
            step_id="P5B",
            step_name="Universe Selection",
            status=DryRunStepStatus.SKIPPED,
            fail_closed_checks=["skipped_due_to_abort"],
        )
        assert step.status == DryRunStepStatus.SKIPPED


# --- DryRunManifest Tests ---


class TestDryRunManifest:
    """Tests for the full manifest model."""

    def _make_valid_manifest(self, **overrides) -> DryRunManifest:
        """Create a valid DryRunManifest with optional overrides."""
        defaults = dict(
            run_id="DRY-20240615-abcdef123456",
            schema_version=DRY_RUN_MANIFEST_SCHEMA_VERSION,
            trade_date="2024-06-15",
            trading_mode="dry_run",
            created_at=datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST),
            completed_at=datetime(2024, 6, 15, 10, 0, 1, tzinfo=KST),
            status=DryRunOverallStatus.PASS,
            config_verification=ConfigVerification(
                trading_mode="dry_run",
                kis_env="",
                live_auto_enabled=False,
                kis_real_order_enabled=False,
                live_auto_require_release_manifest=True,
            ),
            steps=[],
            total_network_calls=0,
            oms_submit_attempted=False,
            secret_safe=True,
            abort_point=None,
            abort_reason=None,
            output_fingerprint="d" * 64,
        )
        defaults.update(overrides)
        return DryRunManifest(**defaults)

    def test_valid_manifest(self):
        """A valid manifest passes all checks."""
        manifest = self._make_valid_manifest()
        assert manifest.oms_submit_attempted is False
        assert manifest.total_network_calls == 0
        assert manifest.secret_safe is True
        assert manifest.trading_mode == "dry_run"

    def test_rejects_oms_submit_attempted_true(self):
        """Manifest rejects oms_submit_attempted=true."""
        with pytest.raises(ValueError, match="oms_submit_attempted must be false"):
            self._make_valid_manifest(oms_submit_attempted=True)

    def test_rejects_non_zero_total_network_calls(self):
        """Manifest rejects non-zero total_network_calls."""
        with pytest.raises(ValueError, match="total_network_calls must be 0"):
            self._make_valid_manifest(total_network_calls=1)

    def test_rejects_secret_safe_false(self):
        """Manifest rejects secret_safe=false."""
        with pytest.raises(ValueError, match="secret_safe must be true"):
            self._make_valid_manifest(secret_safe=False)

    def test_rejects_non_dry_run_trading_mode(self):
        """Manifest rejects non-dry_run trading_mode."""
        with pytest.raises(ValueError, match="trading_mode must be dry_run"):
            self._make_valid_manifest(trading_mode="live_auto")

    def test_aborted_requires_abort_point(self):
        """ABORTED status requires abort_point."""
        with pytest.raises(ValueError, match="ABORTED status requires abort_point"):
            self._make_valid_manifest(
                status=DryRunOverallStatus.ABORTED,
                abort_point=None,
                abort_reason="test",
            )

    def test_aborted_requires_abort_reason(self):
        """ABORTED status requires abort_reason."""
        with pytest.raises(ValueError, match="ABORTED status requires abort_reason"):
            self._make_valid_manifest(
                status=DryRunOverallStatus.ABORTED,
                abort_point="P5A",
                abort_reason=None,
            )

    def test_naive_timestamp_rejected(self):
        """Naive (non-timezone-aware) timestamps are rejected."""
        with pytest.raises(ValueError, match="timestamps must be timezone-aware"):
            self._make_valid_manifest(
                created_at=datetime(2024, 6, 15, 10, 0, 0),
            )


# --- Secret-Safe Manifest Tests ---


class TestSecretSafeManifest:
    """Tests for secret-safe manifest enforcement."""

    def test_no_api_keys_in_manifest(self):
        """Manifest must not contain API keys."""
        unsafe = {"api_key": "secret123"}
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_app_key_in_manifest(self):
        """Manifest must not contain app_key."""
        unsafe = {"app_key": "secret123"}
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_app_secret_in_manifest(self):
        """Manifest must not contain app_secret."""
        unsafe = {"app_secret": "secret123"}
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_token_in_manifest(self):
        """Manifest must not contain tokens."""
        unsafe = {"access_token": "secret123"}
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_password_in_manifest(self):
        """Manifest must not contain passwords."""
        unsafe = {"password": "secret123"}
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_account_no_in_manifest(self):
        """Manifest must not contain account numbers."""
        unsafe = {"account_no": "12345678"}
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_quantity_in_manifest(self):
        """Manifest must not contain order quantity in clear text."""
        unsafe = {"quantity": 100}
        with pytest.raises(ValueError, match="Executable order field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_price_in_manifest(self):
        """Manifest must not contain order price in clear text."""
        unsafe = {"price": 70000}
        with pytest.raises(ValueError, match="Executable order field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_qty_in_manifest(self):
        """Manifest must not contain qty field."""
        unsafe = {"qty": 100}
        with pytest.raises(ValueError, match="Executable order field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_order_value_in_manifest(self):
        """Manifest must not contain order_value field."""
        unsafe = {"order_value": 7000000}
        with pytest.raises(ValueError, match="Executable order field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_client_order_id_in_manifest(self):
        """Manifest must not contain client_order_id field."""
        unsafe = {"client_order_id": "test-001"}
        with pytest.raises(ValueError, match="Executable order field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_no_broker_order_id_in_manifest(self):
        """Manifest must not contain broker_order_id field."""
        unsafe = {"broker_order_id": "test-001"}
        with pytest.raises(ValueError, match="Executable order field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_nested_secret_detection(self):
        """Secrets in nested structures are detected."""
        unsafe = {"steps": [{"details": {"api_key": "secret"}}]}
        with pytest.raises(ValueError, match="Sensitive field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_nested_executable_detection(self):
        """Executable fields in nested structures are detected."""
        unsafe = {"steps": [{"details": {"quantity": 100}}]}
        with pytest.raises(ValueError, match="Executable order field is forbidden"):
            assert_manifest_secret_safe(unsafe)

    def test_safe_manifest_passes(self):
        """A safe manifest with no secrets or executable fields passes."""
        safe = {
            "run_id": "DRY-20240615-abcdef",
            "status": "PASS",
            "oms_submit_attempted": False,
            "total_network_calls": 0,
            "steps": [
                {
                    "step_id": "P5A",
                    "status": "PASS",
                    "network_calls": 0,
                }
            ],
        }
        assert_manifest_secret_safe(safe)


# --- Lineage Fingerprint Tests ---


class TestLineageFingerprints:
    """Tests for lineage fingerprint computation and hash chain validation."""

    def test_compute_fingerprint_is_sha256(self):
        """compute_fingerprint returns a 64-character hex SHA-256 hash."""
        fp = compute_fingerprint({"step": "P5A", "status": "PASS"})
        assert len(fp) == 64
        assert all(c in "0123456789abcdef" for c in fp)

    def test_compute_fingerprint_is_deterministic(self):
        """Same input produces the same fingerprint."""
        payload = {"step": "P5A", "status": "PASS"}
        fp1 = compute_fingerprint(payload)
        fp2 = compute_fingerprint(payload)
        assert fp1 == fp2

    def test_compute_fingerprint_different_inputs_differ(self):
        """Different inputs produce different fingerprints."""
        fp1 = compute_fingerprint({"step": "P5A"})
        fp2 = compute_fingerprint({"step": "P5B"})
        assert fp1 != fp2

    def test_compute_fingerprint_key_order_independent(self):
        """Fingerprint is independent of key ordering (canonical JSON)."""
        fp1 = compute_fingerprint({"a": 1, "b": 2})
        fp2 = compute_fingerprint({"b": 2, "a": 1})
        assert fp1 == fp2

    def test_compute_lineage_chain_hash_links_steps(self):
        """Lineage chain hash links previous output to current input."""
        prev_fp = compute_fingerprint({"step": "P5A", "output": "data"})
        curr_fp = compute_fingerprint({"step": "P5B", "input": "data"})
        chain_hash = compute_lineage_chain_hash(prev_fp, curr_fp)
        assert len(chain_hash) == 64

    def test_compute_lineage_chain_hash_with_none(self):
        """Lineage chain hash handles None fingerprints (first step)."""
        chain_hash = compute_lineage_chain_hash(None, None)
        assert len(chain_hash) == 64

    def test_lineage_chain_hash_is_deterministic(self):
        """Same inputs produce the same chain hash."""
        h1 = compute_lineage_chain_hash("a" * 64, "b" * 64)
        h2 = compute_lineage_chain_hash("a" * 64, "b" * 64)
        assert h1 == h2

    def test_lineage_chain_hash_different_inputs_differ(self):
        """Different inputs produce different chain hashes."""
        h1 = compute_lineage_chain_hash("a" * 64, "b" * 64)
        h2 = compute_lineage_chain_hash("a" * 64, "c" * 64)
        assert h1 != h2


# --- StepExecutor Tests ---


class TestStepExecutor:
    """Tests for the StepExecutor wrapper."""

    def test_default_execute_returns_pass(self):
        """Default executor returns PASS with fingerprints."""
        executor = StepExecutor("P5A", "Data Collection")
        result = asyncio.run(executor.execute(None))
        assert result["status"] == "PASS"
        assert result["network_calls"] == 0
        assert "input_fingerprint" in result
        assert "output_fingerprint" in result
        assert "lineage_chain_hash" in result

    def test_default_execute_with_previous_fingerprint(self):
        """Default executor uses previous output fingerprint as input."""
        prev_fp = compute_fingerprint({"previous": True})
        executor = StepExecutor("P5B", "Universe Selection")
        result = asyncio.run(executor.execute(prev_fp))
        assert result["input_fingerprint"] == prev_fp

    def test_custom_executor_called(self):
        """Custom executor function is called."""
        def custom_fn(prev_fp, step_input):
            return {
                "status": "PASS",
                "input_fingerprint": prev_fp or compute_fingerprint({"init": True}),
                "output_fingerprint": compute_fingerprint({"custom": True}),
                "lineage_chain_hash": compute_lineage_chain_hash(prev_fp, prev_fp),
                "network_calls": 0,
                "fail_closed_checks": ["custom_check"],
                "details": {"custom": True},
            }

        executor = StepExecutor("P5A", "Data Collection", custom_fn)
        result = asyncio.run(executor.execute(None))
        assert result["status"] == "PASS"
        assert result["details"] == {"custom": True}

    def test_custom_async_executor_called(self):
        """Custom async executor function is awaited."""
        async def custom_async_fn(prev_fp, step_input):
            return {
                "status": "PASS",
                "input_fingerprint": prev_fp or compute_fingerprint({"init": True}),
                "output_fingerprint": compute_fingerprint({"async": True}),
                "lineage_chain_hash": compute_lineage_chain_hash(prev_fp, prev_fp),
                "network_calls": 0,
                "fail_closed_checks": ["async_check"],
                "details": {"async": True},
            }

        executor = StepExecutor("P5A", "Data Collection", custom_async_fn)
        result = asyncio.run(executor.execute(None))
        assert result["status"] == "PASS"
        assert result["details"] == {"async": True}


# --- run_p5j_dry_run Integration Tests ---


class TestRunP5JDryRun:
    """Integration tests for the full P5J dry-run orchestration."""

    @pytest.mark.asyncio
    async def test_all_steps_pass(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """All 9 steps pass and manifest status is PASS."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert manifest.status == DryRunOverallStatus.PASS
        assert len(manifest.steps) == 9
        assert all(s.status == DryRunStepStatus.PASS for s in manifest.steps)
        assert manifest.abort_point is None
        assert manifest.abort_reason is None

    @pytest.mark.asyncio
    async def test_oms_submit_attempted_false(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """oms_submit_attempted is always false."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert manifest.oms_submit_attempted is False

    @pytest.mark.asyncio
    async def test_total_network_calls_zero(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """total_network_calls is always 0."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert manifest.total_network_calls == 0
        for step in manifest.steps:
            assert step.network_calls == 0

    @pytest.mark.asyncio
    async def test_secret_safe_true(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """secret_safe is always true."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert manifest.secret_safe is True

    @pytest.mark.asyncio
    async def test_config_verification_in_manifest(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest contains config verification with safe flags."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        cv = manifest.config_verification
        assert cv.trading_mode == "dry_run"
        assert cv.kis_env == ""
        assert cv.live_auto_enabled is False
        assert cv.kis_real_order_enabled is False

    @pytest.mark.asyncio
    async def test_lineage_chain_in_manifest(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Each step has lineage fingerprints and chain hash."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        for step in manifest.steps:
            if step.status == DryRunStepStatus.PASS:
                assert step.input_fingerprint is not None
                assert step.output_fingerprint is not None
                assert step.lineage_chain_hash is not None
                assert len(step.input_fingerprint) == 64
                assert len(step.output_fingerprint) == 64
                assert len(step.lineage_chain_hash) == 64

    @pytest.mark.asyncio
    async def test_output_fingerprint_in_manifest(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest has a valid output fingerprint."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert len(manifest.output_fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in manifest.output_fingerprint)

    @pytest.mark.asyncio
    async def test_manifest_written_to_file(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest is written to a JSON file."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        manifest_file = tmp_path / f"{manifest.run_id}.json"
        assert manifest_file.exists()
        content = json.loads(manifest_file.read_text(encoding="utf-8"))
        assert content["run_id"] == manifest.run_id
        assert content["oms_submit_attempted"] is False
        assert content["total_network_calls"] == 0

    @pytest.mark.asyncio
    async def test_manifest_stored_in_db(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest is stored in the SystemHealth table."""
        from backend.db.models.system import SystemHealth

        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )

        # Verify the manifest was stored
        from sqlalchemy import select
        from backend.db.session import get_session

        async with get_session() as session:
            result = await session.execute(
                select(SystemHealth).order_by(SystemHealth.id.desc()).limit(1)
            )
            record = result.scalar_one_or_none()
            assert record is not None
            assert record.details["manifest_type"] == "p5j_dry_run"
            assert record.details["run_id"] == manifest.run_id
            assert record.details["oms_submit_attempted"] is False


# --- Abort Chain Tests ---


class TestAbortChain:
    """Tests for abort-on-failure behavior."""

    @pytest.mark.asyncio
    async def test_abort_on_fail_step(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Orchestrator aborts when a step returns FAIL."""
        def fail_executor(prev_fp, step_input):
            return {
                "status": "FAIL",
                "abort_reason": "Simulated failure",
                "input_fingerprint": prev_fp or compute_fingerprint({"init": True}),
                "output_fingerprint": compute_fingerprint({"fail": True}),
                "lineage_chain_hash": compute_lineage_chain_hash(prev_fp, prev_fp),
                "network_calls": 0,
                "fail_closed_checks": ["simulated_failure"],
                "details": {"fail": True},
            }

        step_executors = {"P5C": fail_executor}
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            step_executors=step_executors,
            report_dir=tmp_path,
        )
        assert manifest.status == DryRunOverallStatus.ABORTED
        assert manifest.abort_point == "P5C"
        assert "Simulated failure" in (manifest.abort_reason or "")

    @pytest.mark.asyncio
    async def test_abort_on_no_trade_step(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Orchestrator aborts when a step returns NO_TRADE."""
        def no_trade_executor(prev_fp, step_input):
            return {
                "status": "NO_TRADE",
                "abort_reason": "No actionable signal",
                "input_fingerprint": prev_fp or compute_fingerprint({"init": True}),
                "output_fingerprint": compute_fingerprint({"no_trade": True}),
                "lineage_chain_hash": compute_lineage_chain_hash(prev_fp, prev_fp),
                "network_calls": 0,
                "fail_closed_checks": ["no_trade_signal"],
                "details": {"no_trade": True},
            }

        step_executors = {"P5E": no_trade_executor}
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            step_executors=step_executors,
            report_dir=tmp_path,
        )
        assert manifest.status == DryRunOverallStatus.ABORTED
        assert manifest.abort_point == "P5E"

    @pytest.mark.asyncio
    async def test_subsequent_steps_skipped_after_abort(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Steps after the abort point are SKIPPED."""
        def fail_executor(prev_fp, step_input):
            return {
                "status": "FAIL",
                "abort_reason": "Early abort",
                "input_fingerprint": prev_fp or compute_fingerprint({"init": True}),
                "output_fingerprint": compute_fingerprint({"fail": True}),
                "lineage_chain_hash": compute_lineage_chain_hash(prev_fp, prev_fp),
                "network_calls": 0,
                "fail_closed_checks": ["early_abort"],
                "details": {"fail": True},
            }

        step_executors = {"P5A": fail_executor}
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            step_executors=step_executors,
            report_dir=tmp_path,
        )
        assert manifest.status == DryRunOverallStatus.ABORTED
        assert manifest.abort_point == "P5A"
        # P5A is FAIL, all others should be SKIPPED
        assert manifest.steps[0].status == DryRunStepStatus.FAIL
        assert manifest.steps[0].is_abort_point is True
        for step in manifest.steps[1:]:
            assert step.status == DryRunStepStatus.SKIPPED

    @pytest.mark.asyncio
    async def test_abort_on_non_zero_network_calls(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Orchestrator aborts when a step reports non-zero network_calls."""
        def network_executor(prev_fp, step_input):
            return {
                "status": "PASS",
                "input_fingerprint": prev_fp or compute_fingerprint({"init": True}),
                "output_fingerprint": compute_fingerprint({"network": True}),
                "lineage_chain_hash": compute_lineage_chain_hash(prev_fp, prev_fp),
                "network_calls": 5,  # Non-zero!
                "fail_closed_checks": [],
                "details": {"network": True},
            }

        step_executors = {"P5A": network_executor}
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            step_executors=step_executors,
            report_dir=tmp_path,
        )
        assert manifest.status == DryRunOverallStatus.ABORTED
        assert manifest.abort_point == "P5A"
        assert "network_calls" in (manifest.abort_reason or "")

    @pytest.mark.asyncio
    async def test_abort_on_exception_during_step(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Orchestrator aborts when a step executor raises an exception."""
        def exception_executor(prev_fp, step_input):
            raise RuntimeError("Step crashed")

        step_executors = {"P5B": exception_executor}
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            step_executors=step_executors,
            report_dir=tmp_path,
        )
        assert manifest.status == DryRunOverallStatus.ABORTED
        assert manifest.abort_point == "P5B"
        # Subsequent steps should be skipped
        assert manifest.steps[1].status == DryRunStepStatus.FAIL
        assert manifest.steps[1].is_abort_point is True
        for step in manifest.steps[2:]:
            assert step.status == DryRunStepStatus.SKIPPED


# --- run_trading_day Integration Tests ---


class TestRunTradingDay:
    """Integration tests for run_trading_day with P5J dry-run."""

    @pytest.mark.asyncio
    async def test_dry_run_mode_produces_manifest(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """run_trading_day in dry_run mode produces a manifest."""
        result = await run_trading_day(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert result["mode"] == "dry_run"
        assert "manifest" in result
        assert result["manifest_status"] == "PASS"
        assert result["oms_submit_attempted"] is False
        assert result["total_network_calls"] == 0
        assert result["secret_safe"] is True
        assert result["broker_submission"] is False

    @pytest.mark.asyncio
    async def test_report_file_written(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """run_trading_day writes a report file."""
        result = await run_trading_day(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        report_path = Path(result["report_path"])
        assert report_path.exists()
        content = json.loads(report_path.read_text(encoding="utf-8"))
        assert content["mode"] == "dry_run"
        assert content["broker_submission"] is False

    @pytest.mark.asyncio
    async def test_no_guard_registry_no_planned_orders(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Without guard_registry, no planned orders are produced."""
        result = await run_trading_day(
            target_date=target_date,
            settings=dry_run_settings,
            guard_registry=None,
            report_dir=tmp_path,
        )
        assert result["planned_orders"] == []
        assert result["broker_submission"] is False

    @pytest.mark.asyncio
    async def test_manifest_contains_all_9_steps(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest contains all 9 P5 steps (P5A through P5I)."""
        result = await run_trading_day(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        manifest_data = result["manifest"]
        step_ids = [s["step_id"] for s in manifest_data["steps"]]
        expected_ids = [step_id for step_id, _ in P5_STEPS]
        assert step_ids == expected_ids
        assert len(step_ids) == 9

    @pytest.mark.asyncio
    async def test_manifest_schema_version(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest has the correct schema version."""
        result = await run_trading_day(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert result["manifest"]["schema_version"] == DRY_RUN_MANIFEST_SCHEMA_VERSION


# --- Fail-Closed Policy Tests ---


class TestFailClosedPolicy:
    """Tests for fail-closed policy enforcement in the dry-run chain."""

    @pytest.mark.asyncio
    async def test_fail_closed_checks_present_in_pass_steps(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Each PASS step includes fail-closed checks."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        for step in manifest.steps:
            if step.status == DryRunStepStatus.PASS:
                assert len(step.fail_closed_checks) > 0
                assert "network_calls_zero" in step.fail_closed_checks

    @pytest.mark.asyncio
    async def test_skipped_steps_have_skip_check(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """SKIPPED steps include skipped_due_to_abort check."""
        def fail_executor(prev_fp, step_input):
            return {
                "status": "FAIL",
                "abort_reason": "Early abort",
                "input_fingerprint": prev_fp or compute_fingerprint({"init": True}),
                "output_fingerprint": compute_fingerprint({"fail": True}),
                "lineage_chain_hash": compute_lineage_chain_hash(prev_fp, prev_fp),
                "network_calls": 0,
                "fail_closed_checks": ["early_abort"],
                "details": {},
            }

        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            step_executors={"P5A": fail_executor},
            report_dir=tmp_path,
        )
        for step in manifest.steps[1:]:
            assert step.status == DryRunStepStatus.SKIPPED
            assert "skipped_due_to_abort" in step.fail_closed_checks

    @pytest.mark.asyncio
    async def test_invalid_status_treated_as_fail(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """An invalid status string is treated as FAIL and aborts the chain."""
        def invalid_status_executor(prev_fp, step_input):
            return {
                "status": "INVALID_STATUS",
                "input_fingerprint": prev_fp or compute_fingerprint({"init": True}),
                "output_fingerprint": compute_fingerprint({"invalid": True}),
                "lineage_chain_hash": compute_lineage_chain_hash(prev_fp, prev_fp),
                "network_calls": 0,
                "fail_closed_checks": [],
                "details": {},
            }

        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            step_executors={"P5A": invalid_status_executor},
            report_dir=tmp_path,
        )
        assert manifest.status == DryRunOverallStatus.ABORTED
        assert manifest.abort_point == "P5A"


# --- No Network Calls Tests ---


class TestNoNetworkCalls:
    """Verify no network calls are made during the dry-run."""

    @pytest.mark.asyncio
    async def test_all_step_network_calls_zero(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Every step in the manifest has network_calls=0."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        for step in manifest.steps:
            assert step.network_calls == 0

    @pytest.mark.asyncio
    async def test_manifest_total_network_calls_zero(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest total_network_calls is 0."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert manifest.total_network_calls == 0

    @pytest.mark.asyncio
    async def test_manifest_dump_has_no_network_calls_field_positive(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest JSON dump has network_calls=0 for every step."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        dump = manifest.model_dump(mode="json")
        for step in dump["steps"]:
            assert step["network_calls"] == 0
        assert dump["total_network_calls"] == 0


# --- P5 Steps Coverage Tests ---


class TestP5StepsCoverage:
    """Verify all 9 P5 steps are covered in the chain."""

    def test_p5_steps_list_has_9_entries(self):
        """P5_STEPS contains exactly 9 steps (P5A through P5I)."""
        assert len(P5_STEPS) == 9

    def test_p5_steps_ids_are_sequential(self):
        """P5 step IDs are P5A through P5I."""
        expected = ["P5A", "P5B", "P5C", "P5D", "P5E", "P5F", "P5G", "P5H", "P5I"]
        actual = [step_id for step_id, _ in P5_STEPS]
        assert actual == expected

    def test_p5_steps_have_names(self):
        """Each P5 step has a non-empty name."""
        for step_id, step_name in P5_STEPS:
            assert len(step_name) > 0

    @pytest.mark.asyncio
    async def test_manifest_covers_all_p5_steps(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest steps list covers all P5A through P5I."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        step_ids = [s.step_id for s in manifest.steps]
        expected = [step_id for step_id, _ in P5_STEPS]
        assert step_ids == expected


# --- Manifest Writer Tests ---


class TestManifestWriter:
    """Tests for manifest file and DB persistence."""

    @pytest.mark.asyncio
    async def test_write_manifest_creates_file(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """write_dry_run_manifest creates a JSON file."""
        from backend.utils.manifest.writer import write_dry_run_manifest

        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        # The file should already exist from the run
        manifest_file = tmp_path / f"{manifest.run_id}.json"
        assert manifest_file.exists()

    @pytest.mark.asyncio
    async def test_write_manifest_rejects_overwrite(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """write_dry_run_manifest rejects overwriting an existing file."""
        from backend.utils.manifest.writer import write_dry_run_manifest

        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        # Attempting to write again should raise FileExistsError
        with pytest.raises(FileExistsError, match="Dry run manifest already exists"):
            write_dry_run_manifest(manifest, artifact_root=tmp_path)

    @pytest.mark.asyncio
    async def test_store_manifest_in_db_returns_true(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """store_manifest_in_db returns True on success."""
        from backend.utils.manifest.writer import store_manifest_in_db

        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        result = await store_manifest_in_db(manifest)
        assert result is True

    @pytest.mark.asyncio
    async def test_store_manifest_in_db_returns_false_on_failure(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
    ):
        """store_manifest_in_db returns False on failure (non-fatal)."""
        from backend.utils.manifest.writer import store_manifest_in_db

        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        # Patch get_session to raise an exception to simulate DB failure
        from unittest.mock import patch
        with patch("backend.db.session.get_session") as mock_get:
            mock_get.side_effect = RuntimeError("Simulated DB connection failure")
            result = await store_manifest_in_db(manifest)
        assert result is False


# --- Timestamp Validation Tests ---


class TestTimestampValidation:
    """Tests for timezone-aware timestamp validation."""

    @pytest.mark.asyncio
    async def test_manifest_created_at_is_timezone_aware(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest created_at is timezone-aware."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert manifest.created_at.tzinfo is not None
        assert manifest.created_at.utcoffset() is not None

    @pytest.mark.asyncio
    async def test_manifest_completed_at_is_timezone_aware(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest completed_at is timezone-aware."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert manifest.completed_at is not None
        assert manifest.completed_at.tzinfo is not None
        assert manifest.completed_at.utcoffset() is not None

    @pytest.mark.asyncio
    async def test_manifest_trade_date_matches_target(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Manifest trade_date matches the target date."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert manifest.trade_date == target_date.date().isoformat()


# --- Run ID Tests ---


class TestRunId:
    """Tests for run ID generation and uniqueness."""

    @pytest.mark.asyncio
    async def test_run_id_starts_with_dry_prefix(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Run ID starts with 'DRY-' prefix."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert manifest.run_id.startswith("DRY-")

    @pytest.mark.asyncio
    async def test_run_id_contains_date(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Run ID contains the target date."""
        manifest = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path,
        )
        assert "20240615" in manifest.run_id

    @pytest.mark.asyncio
    async def test_run_ids_are_unique(
        self,
        dry_run_settings: Settings,
        target_date: datetime,
        tmp_path: Path,
        patch_db_session,
    ):
        """Two runs produce different run IDs."""
        manifest1 = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path / "run1",
        )
        manifest2 = await run_p5j_dry_run(
            target_date=target_date,
            settings=dry_run_settings,
            report_dir=tmp_path / "run2",
        )
        assert manifest1.run_id != manifest2.run_id
