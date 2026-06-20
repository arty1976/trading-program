import pytest
import asyncio
import subprocess
import sys
import json
from unittest.mock import AsyncMock, patch
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select

from backend.db.session import get_session
from backend.db.models.trade import OperatorApproval
from backend.config import Settings
from backend.manage_approvals import async_main, build_parser
from backend.trading.approval_gate import (
    approve_operator_request,
    reject_operator_request,
)

KST = ZoneInfo("Asia/Seoul")


async def invoke_cli(argv: list[str]) -> int:
    return await async_main(build_parser().parse_args(argv))

@pytest.mark.asyncio
async def test_cli_list_pending_empty(capsys):
    # Ensure DB is empty of operator approvals
    async with get_session() as session:
        from sqlalchemy import delete
        await session.execute(delete(OperatorApproval))
        await session.commit()

    exit_code = await invoke_cli(["--list-pending"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "No pending approval requests found." in captured.out

@pytest.mark.asyncio
async def test_cli_list_pending_populated(capsys):
    async with get_session() as session:
        from sqlalchemy import delete
        await session.execute(delete(OperatorApproval))
        
        now_kst = datetime.now(KST)
        app1 = OperatorApproval(
            approval_id="APP_CLI_TEST_01",
            order_intent_id="INT_CLI_TEST_01",
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000.0,
            notional_value=700000.0,
            status="PENDING",
            valid_until=now_kst + timedelta(minutes=10)
        )
        session.add(app1)
        await session.commit()

    exit_code = await invoke_cli(["--list-pending"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "APP_CLI_TEST_01" in captured.out
    assert "005930" in captured.out
    assert "BUY" in captured.out

@pytest.mark.asyncio
async def test_cli_approve_success(capsys):
    async with get_session() as session:
        from sqlalchemy import delete
        await session.execute(delete(OperatorApproval))
        
        now_kst = datetime.now(KST)
        app = OperatorApproval(
            approval_id="APP_CLI_TEST_02",
            order_intent_id="INT_CLI_TEST_02",
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000.0,
            notional_value=700000.0,
            status="PENDING",
            valid_until=now_kst + timedelta(minutes=10)
        )
        session.add(app)
        await session.commit()

    exit_code = await invoke_cli(["--approve", "APP_CLI_TEST_02", "--operator", "Alice", "--reason", "Looks good"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "SUCCESS" in captured.out
    assert "APPROVED by operator 'Alice'" in captured.out

    async with get_session() as session:
        stmt = select(OperatorApproval).where(OperatorApproval.approval_id == "APP_CLI_TEST_02")
        res = await session.execute(stmt)
        record = res.scalar_one()
        assert record.status == "APPROVED"
        assert record.operator_name == "Alice"
        assert record.reason == "Looks good"

@pytest.mark.asyncio
async def test_cli_reject_success(capsys):
    async with get_session() as session:
        from sqlalchemy import delete
        await session.execute(delete(OperatorApproval))
        
        now_kst = datetime.now(KST)
        app = OperatorApproval(
            approval_id="APP_CLI_TEST_03",
            order_intent_id="INT_CLI_TEST_03",
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000.0,
            notional_value=700000.0,
            status="PENDING",
            valid_until=now_kst + timedelta(minutes=10)
        )
        session.add(app)
        await session.commit()

    exit_code = await invoke_cli(["--reject", "APP_CLI_TEST_03", "--operator", "Bob", "--reason", "Too risky"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "SUCCESS" in captured.out
    assert "REJECTED by operator 'Bob'" in captured.out

    async with get_session() as session:
        stmt = select(OperatorApproval).where(OperatorApproval.approval_id == "APP_CLI_TEST_03")
        res = await session.execute(stmt)
        record = res.scalar_one()
        assert record.status == "REJECTED"
        assert record.operator_name == "Bob"
        assert record.reason == "Too risky"

@pytest.mark.asyncio
async def test_cli_requires_operator(capsys):
    exit_code = await invoke_cli(["--approve", "APP_CLI_TEST_04"])
    assert exit_code == 2
    captured = capsys.readouterr()
    assert "[ERROR]" in captured.err

@pytest.mark.asyncio
async def test_cli_approve_expired(capsys):
    async with get_session() as session:
        from sqlalchemy import delete
        await session.execute(delete(OperatorApproval))
        
        now_kst = datetime.now(KST)
        app = OperatorApproval(
            approval_id="APP_CLI_TEST_EXPIRED",
            order_intent_id="INT_CLI_TEST_EXPIRED",
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000.0,
            notional_value=700000.0,
            status="PENDING",
            valid_until=now_kst - timedelta(minutes=10)
        )
        session.add(app)
        await session.commit()

    exit_code = await invoke_cli(["--approve", "APP_CLI_TEST_EXPIRED", "--operator", "Alice"])
    assert exit_code == 3
    captured = capsys.readouterr()
    assert "[ERROR] State rule violation" in captured.err

@pytest.mark.asyncio
async def test_cli_non_pending_fails(capsys):
    async with get_session() as session:
        from sqlalchemy import delete
        await session.execute(delete(OperatorApproval))
        
        now_kst = datetime.now(KST)
        app = OperatorApproval(
            approval_id="APP_CLI_TEST_NON_PENDING",
            order_intent_id="INT_CLI_TEST_NON_PENDING",
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000.0,
            notional_value=700000.0,
            status="APPROVED",
            valid_until=now_kst + timedelta(minutes=10)
        )
        session.add(app)
        await session.commit()

    exit_code = await invoke_cli(["--approve", "APP_CLI_TEST_NON_PENDING", "--operator", "Bob"])
    assert exit_code == 3
    captured = capsys.readouterr()
    assert "[ERROR] State rule violation" in captured.err

@pytest.mark.asyncio
async def test_cli_cleanup_on_list(capsys):
    async with get_session() as session:
        from sqlalchemy import delete
        await session.execute(delete(OperatorApproval))
        
        now_kst = datetime.now(KST)
        app_valid = OperatorApproval(
            approval_id="APP_VALID",
            order_intent_id="INT_VALID",
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000.0,
            notional_value=700000.0,
            status="PENDING",
            valid_until=now_kst + timedelta(minutes=10)
        )
        app_expired = OperatorApproval(
            approval_id="APP_EXPIRED",
            order_intent_id="INT_EXPIRED",
            symbol="000660",
            side="SELL",
            decision="SELL",
            quantity=5,
            price=150000.0,
            notional_value=750000.0,
            status="PENDING",
            valid_until=now_kst - timedelta(minutes=10)
        )
        session.add(app_valid)
        session.add(app_expired)
        await session.commit()

    exit_code = await invoke_cli(["--list-pending"])
    assert exit_code == 0
    captured = capsys.readouterr()
    
    assert "APP_VALID" in captured.out
    assert "APP_EXPIRED" not in captured.out

    async with get_session() as session:
        stmt = select(OperatorApproval).where(OperatorApproval.approval_id == "APP_EXPIRED")
        res = await session.execute(stmt)
        rec = res.scalar_one()
        assert rec.status == "EXPIRED"

@pytest.mark.asyncio
async def test_cli_json_list(capsys):
    async with get_session() as session:
        from sqlalchemy import delete
        await session.execute(delete(OperatorApproval))
        
        now_kst = datetime.now(KST)
        app = OperatorApproval(
            approval_id="APP_JSON_TEST",
            order_intent_id="INT_JSON_TEST",
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000.0,
            notional_value=700000.0,
            status="PENDING",
            valid_until=now_kst + timedelta(minutes=10)
        )
        session.add(app)
        await session.commit()

    exit_code = await invoke_cli(["--list-pending", "--json"])
    assert exit_code == 0
    captured = capsys.readouterr()
    
    data = json.loads(captured.out)
    assert len(data) == 1
    assert data[0]["approval_id"] == "APP_JSON_TEST"
    assert data[0]["symbol"] == "005930"
    assert data[0]["status"] == "PENDING"

def test_cli_smoke_help():
    res = subprocess.run(
        [sys.executable, "backend/manage_approvals.py", "--help"],
        capture_output=True,
        text=True
    )
    assert res.returncode == 0
    assert "Operator Approval Management CLI" in res.stdout


def test_operator_approval_settings_defaults_and_ranges():
    settings = Settings(_env_file=None)
    assert settings.OPERATOR_APPROVAL_POLL_INTERVAL_SECONDS == 1.0
    assert settings.OPERATOR_APPROVAL_MAX_WAIT_SECONDS == 300
    assert settings.OPERATOR_APPROVAL_DEFAULT_TTL_SECONDS == 300

    with pytest.raises(ValueError):
        Settings(_env_file=None, OPERATOR_APPROVAL_POLL_INTERVAL_SECONDS=0.01)
    with pytest.raises(ValueError):
        Settings(_env_file=None, OPERATOR_APPROVAL_MAX_WAIT_SECONDS=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, OPERATOR_APPROVAL_DEFAULT_TTL_SECONDS=86401)


@pytest.mark.asyncio
async def test_only_one_concurrent_operator_decision_wins():
    async with get_session() as session:
        from sqlalchemy import delete

        await session.execute(delete(OperatorApproval))
        session.add(
            OperatorApproval(
                approval_id="APP_CLI_RACE",
                order_intent_id="INT_CLI_RACE",
                symbol="005930",
                side="BUY",
                decision="BUY",
                quantity=10,
                price=70000.0,
                notional_value=700000.0,
                status="PENDING",
                valid_until=datetime.now(KST) + timedelta(minutes=10),
            )
        )
        await session.commit()

    outcomes = await asyncio.gather(
        approve_operator_request("APP_CLI_RACE", "Alice"),
        reject_operator_request("APP_CLI_RACE", "Bob"),
        return_exceptions=True,
    )

    successes = [item for item in outcomes if isinstance(item, OperatorApproval)]
    failures = [item for item in outcomes if isinstance(item, ValueError)]
    assert len(successes) == 1
    assert len(failures) == 1
    assert successes[0].status in {"APPROVED", "REJECTED"}


@pytest.mark.asyncio
async def test_cli_rejects_oversized_operator_name(capsys):
    exit_code = await invoke_cli(
        ["--approve", "APP_ANY", "--operator", "X" * 51]
    )
    assert exit_code == 2
    assert "at most 50 characters" in capsys.readouterr().err


@pytest.mark.asyncio
async def test_cli_masks_runtime_error_in_output_and_internal_log(capsys):
    secret = "operator-db-secret"
    with patch(
        "backend.manage_approvals.cleanup_expired_requests",
        new=AsyncMock(side_effect=RuntimeError(f"password={secret}")),
    ), patch("backend.manage_approvals.logger.error") as log_error:
        exit_code = await invoke_cli(["--list-pending"])

    assert exit_code == 1
    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err
    assert "********" in captured.err
    logged_arguments = " ".join(str(value) for value in log_error.call_args.args)
    assert secret not in logged_arguments
    assert "********" in logged_arguments
