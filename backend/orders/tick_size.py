"""KRX tick-size schedule and price rounding utility.

# TODO(PRE-LIVE): Verify current KRX tick-size schedule before enabling
# live trading. The table below is based on the 2023 KRX schedule and may
# have changed. Check the official KRX rulebook or KIS API docs.
"""

from __future__ import annotations

import math

# KRX tick-size bands: (upper_bound_exclusive, tick_size)
# Prices are in KRW.  The last entry uses float("inf") as sentinel.
_TICK_BANDS: list[tuple[int | float, int]] = [
    (1_000, 1),
    (5_000, 5),
    (10_000, 10),
    (50_000, 50),
    (100_000, 100),
    (500_000, 500),
    (float("inf"), 1_000),
]


def krx_tick_size(price: int) -> int:
    """Return the KRX tick size for *price* (KRW integer).

    >>> krx_tick_size(500)
    1
    >>> krx_tick_size(3_000)
    5
    >>> krx_tick_size(70_000)
    50
    >>> krx_tick_size(500_000)
    1000
    """
    if price <= 0:
        raise ValueError(f"price must be positive, got {price}")
    for upper, tick in _TICK_BANDS:
        if price < upper:
            return tick
    # Unreachable because the last band uses inf
    return _TICK_BANDS[-1][1]  # pragma: no cover


def round_to_tick(price: float, side: str) -> int:
    """Round *price* to the nearest valid KRX tick.

    Conservative rounding (slippage-unfavourable direction):
    - BUY  → round **up**   (pay more, always fillable)
    - SELL → round **down** (receive less, always fillable)

    Returns an integer KRW price.  If the result would be ≤ 0 the minimum
    tick for the band is returned instead.

    >>> round_to_tick(70_025.0, "BUY")
    70050
    >>> round_to_tick(70_025.0, "SELL")
    70000
    """
    if price <= 0:
        raise ValueError(f"price must be positive, got {price}")

    # Use the band for the approximate integer price
    approx = max(1, int(price))
    tick = krx_tick_size(approx)

    if side == "BUY":
        rounded = int(math.ceil(price / tick)) * tick
    elif side == "SELL":
        rounded = int(math.floor(price / tick)) * tick
    else:
        raise ValueError(f"side must be 'BUY' or 'SELL', got {side!r}")

    return max(tick, rounded)
