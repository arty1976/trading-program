from __future__ import annotations

import json
from pathlib import Path

from backend.backtest.engine import BacktestEngine, load_backtest_inputs
from backend.backtest.models import BacktestConfig


P8H_FIXTURES = Path(__file__).parent / "fixtures" / "backtest"


def config(name: str = "config_basic.json", **updates) -> BacktestConfig:
    payload = json.loads((P8H_FIXTURES / name).read_text(encoding="utf-8"))
    payload.update(updates)
    return BacktestConfig.model_validate(payload)


def run(name: str = "config_basic.json", **updates):
    value = config(name, **updates)
    return BacktestEngine().run(value, load_backtest_inputs(P8H_FIXTURES, value))
