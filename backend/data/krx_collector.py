from backend.data.base_collector import BaseCollector


KRX_EOD_ALLOWLIST = frozenset(
    {
        "symbol",
        "trade_date",
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "volume",
        "market_type",
    }
)


class KrxCollector(BaseCollector):
    def __init__(self, **kwargs):
        super().__init__(
            collector_name="krx_collector",
            collector_version="p2-03",
            **kwargs,
        )
