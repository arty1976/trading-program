from backend.data.base_collector import BaseCollector


FINANCIAL_REPORT_ALLOWLIST = frozenset(
    {
        "symbol",
        "year",
        "quarter",
        "report_type",
        "published_at",
        "known_at",
        "version",
        "source",
        "account_name",
        "amount",
        "unit",
        "period_start",
        "period_end",
    }
)


class FinancialCollector(BaseCollector):
    def __init__(self, **kwargs):
        super().__init__(
            collector_name="financial_collector",
            collector_version="p2-03",
            **kwargs,
        )
