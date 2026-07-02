from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from backend.backtest.walkforward_engine import run_walk_forward
from backend.tests import p8h_fixtures
from backend.tests.p8j_fixtures import P8J_NOW, STRICT_THRESHOLDS, walkforward_config


P8I_NOW = datetime(2026, 7, 2, 13, 0, tzinfo=ZoneInfo("Asia/Seoul"))


@lru_cache(maxsize=1)
def robust_evidence():
    return run_walk_forward(walkforward_config(), now=P8J_NOW)


@lru_cache(maxsize=1)
def fragile_evidence():
    return run_walk_forward(
        walkforward_config(thresholds=STRICT_THRESHOLDS), now=P8J_NOW
    )


@lru_cache(maxsize=1)
def backtest_result():
    return p8h_fixtures.run()


def robust_evidence_document():
    return {
        "schema_version": "p8j.v1",
        "walkforward_evidence": robust_evidence().model_dump(mode="json"),
    }
