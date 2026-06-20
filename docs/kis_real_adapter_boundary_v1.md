# KIS Real Adapter Boundary Contract v1

## Purpose

P3-11 defines a read-only real-account boundary. It does not enable real orders.
The only permitted real-account operations are OAuth authentication, cash-balance
position reads, and same-day open-order reads used by reconciliation or an explicit
read-only smoke check.

## Official Traceability

- Verification date: 2026-06-20 (Asia/Seoul)
- Official repository: <https://github.com/koreainvestment/open-trading-api>
- Verified `main` commit: `33e0e1e65cd1c8c8b639531483ec0b327087bab1`
- Authentication reference: `examples_llm/kis_auth.py`
- Balance reference: `examples_llm/domestic_stock/inquire_balance/inquire_balance.py`
- Same-day order reference: `examples_user/domestic_stock/domestic_stock_functions.py`, function `inquire_daily_ccld`
- Cash-order reference used only to verify the blocked boundary: `examples_llm/domestic_stock/order_cash/order_cash.py`

| Capability | Endpoint | Real TR ID | Virtual TR ID | P3-11 policy |
|---|---|---|---|---|
| Positions | `/uapi/domestic-stock/v1/trading/inquire-balance` | `TTTC8434R` | `VTTC8434R` | Read allowed |
| Same-day unexecuted orders | `/uapi/domestic-stock/v1/trading/inquire-daily-ccld` | `TTTC0081R` | `VTTC0081R` | Read allowed |
| Cash buy | `/uapi/domestic-stock/v1/trading/order-cash` | `TTTC0011U` | `VTTC0011U` | Real blocked, virtual allowed |
| Cash sell | `/uapi/domestic-stock/v1/trading/order-cash` | `TTTC0012U` | `VTTC0012U` | Real blocked, virtual allowed |

Official base URLs verified from `examples_llm/kis_auth.py`:

- Real: `https://openapi.koreainvestment.com:9443`
- Virtual: `https://openapivts.koreainvestment.com:29443`

The official API portal remains the primary source for production activation.
Endpoint, TR ID, request fields, account permissions, and rate limits must be
reconfirmed there immediately before any future real-order implementation.

## Capability Matrix

| Adapter | Environment | Positions | Open orders | Submit order |
|---|---|---:|---:|---:|
| `KISVirtualAdapter` | virtual | yes | yes | yes, virtual only |
| `KISRealReadOnlyAdapter` | real | yes | yes | no |

`KISRealReadOnlyAdapter.submit_order()` and `get_hashkey()` always raise before
network access. The adapter factory also refuses the `order_submission` purpose
for `live_approval` and `live_auto`.

## Enable Conditions

Real read-only access requires all of the following:

1. `TRADING_MODE` is `live_approval` or `live_auto`.
2. `KIS_ENV=real`.
3. Real credentials and account fields are present.
4. `KIS_REAL_READ_ONLY_ENABLED=true` is explicitly set by the operator.
5. `KIS_REAL_ORDER_ENABLED=false` remains unchanged.
6. The adapter is requested only for `reconciliation` or `read_only_smoke`.

The smoke result exposes only status, timestamp, environment, and record counts.
It does not return account numbers, tokens, symbols, quantities, or raw responses.

## Real-Order Release Preconditions

Real order submission remains unavailable until a separate approved revision:

1. re-verifies the API portal contract and records the confirmation date;
2. completes P3-12 runbook, kill-switch, alerting, backup, and recovery drills;
3. proves virtual order, correction, cancellation, partial-fill, timeout, and
   reconciliation behavior over the required observation period;
4. introduces a separately reviewed real-order capability and immutable release
   approval rather than changing the read-only adapter;
5. keeps `LIVE_AUTO_ENABLED=false` until the final operational approval.
