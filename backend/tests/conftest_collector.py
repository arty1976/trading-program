"""Shared fixtures for P5A collector contract tests."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest


KST = ZoneInfo("Asia/Seoul")


def _now_kst() -> datetime:
    return datetime.now(KST)


def _write_fixture(tmp_path: Path, payload: dict[str, Any]) -> Path:
    fixture_path = tmp_path / f"fixture_{uuid4().hex}.json"
    fixture_path.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")
    return fixture_path


@pytest.fixture()
def krx_listed_fixture(tmp_path: Path) -> Path:
    payload = {
        "schema_version": "p5a.v1",
        "collector_name": "krx-listed",
        "source": "krx",
        "collected_at": _now_kst().isoformat(),
        "source_version": "krx-fixture-v1",
        "records": [
            {
                "symbol": "005930",
                "name": "Samsung Electronics",
                "market": "KOSPI",
                "listing_date": "1975-06-11",
                "is_active": True,
            },
            {
                "symbol": "035420",
                "name": "NAVER",
                "market": "KOSPI",
                "listing_date": "2008-11-28",
                "is_active": True,
            },
        ],
    }
    return _write_fixture(tmp_path, payload)


@pytest.fixture()
def krx_daily_fixture(tmp_path: Path) -> Path:
    payload = {
        "schema_version": "p5a.v1",
        "collector_name": "krx-daily",
        "source": "krx",
        "collected_at": _now_kst().isoformat(),
        "source_version": "krx-fixture-v1",
        "records": [
            {
                "symbol": "005930",
                "trade_date": "2024-01-15",
                "open_price": "78000",
                "high_price": "79000",
                "low_price": "77500",
                "close_price": "78500",
                "volume": 15000000,
                "trading_value": "1177500000000",
            },
            {
                "symbol": "035420",
                "trade_date": "2024-01-15",
                "open_price": "180000",
                "high_price": "185000",
                "low_price": "178000",
                "close_price": "183000",
                "volume": 500000,
                "trading_value": "91500000000",
            },
        ],
    }
    return _write_fixture(tmp_path, payload)


@pytest.fixture()
def dart_disclosure_fixture(tmp_path: Path) -> Path:
    payload = {
        "schema_version": "p5a.v1",
        "collector_name": "dart-disclosures",
        "source": "dart",
        "collected_at": _now_kst().isoformat(),
        "source_version": "dart-fixture-v1",
        "records": [
            {
                "receipt_no": "20240115000123",
                "report_name": "Annual Report",
                "disclosure_date": "2024-01-15",
                "symbol": "005930",
                "corp_code": "00126380",
                "risk_tags": [],
            },
            {
                "receipt_no": "20240115000124",
                "report_name": "유상증자 결정",
                "disclosure_date": "2024-01-15",
                "symbol": "035420",
                "corp_code": "00113944",
                "risk_tags": [],
            },
        ],
    }
    return _write_fixture(tmp_path, payload)


@pytest.fixture()
def dart_financials_fixture(tmp_path: Path) -> Path:
    payload = {
        "schema_version": "p5a.v1",
        "collector_name": "dart-financials",
        "source": "dart",
        "collected_at": _now_kst().isoformat(),
        "source_version": "dart-fixture-v1",
        "records": [
            {
                "symbol": "005930",
                "fiscal_year": 2023,
                "fiscal_quarter": 4,
                "report_date": "2024-02-15",
                "revenue": "258935000000000",
                "operating_income": "65568000000000",
                "net_income": "51966000000000",
                "equity": "452710000000000",
                "assets": "530000000000000",
                "liabilities": "77290000000000",
            },
            {
                "symbol": "035420",
                "fiscal_year": 2023,
                "fiscal_quarter": 4,
                "report_date": "2024-02-15",
                "revenue": "8200000000000",
                "operating_income": "1300000000000",
                "net_income": "1000000000000",
                "equity": "9000000000000",
                "assets": "12000000000000",
                "liabilities": "3000000000000",
            },
        ],
    }
    return _write_fixture(tmp_path, payload)
