"""P5A Collector Contract: Fixture-based data collector for KRX/DART market data.

This package provides the fixture-based data collector contract that loads
pre-built fixtures for KRX/DART market data without any network calls.

Key properties:
- network_calls=0 is always recorded in the step manifest
- Fail-closed: if fixture data is missing or malformed, a NO_TRADE signal
  is emitted rather than substituting random/default values
- Lineage metadata (source, timestamp, fixture_hash) is included for
  downstream chain validation
- All collector interfaces match the contract schema expected by Universe
  and Factor stages
"""

from backend.data.collectors.base import (
    SUPPORTED_SCHEMA_VERSION,
    BaseCollector,
    CollectorAuthError,
    CollectorError,
    CollectorMode,
    CollectorName,
    CollectorNetworkError,
    CollectorRateLimitError,
    CollectorSchemaError,
    CollectorStaleDataError,
    CollectorStatus,
    NormalizedCollectorResult,
    RateLimitState,
    RawCollectorResponse,
)
from backend.data.collectors.fixture_loader import (
    load_fixture,
    replay_collector_fixture,
    validate_fixture_schema,
)
from backend.data.collectors.krx_collector import (
    KRXDailyPriceCollector,
    KRXListedStockCollector,
)
from backend.data.collectors.dart_collector import (
    DartDisclosureCollector,
    DartFinancialStatementCollector,
)
from backend.data.collector_manifest import (
    CollectorRunManifest,
    assert_secret_free,
    write_collector_manifest,
)
from backend.data.collector_contracts import (
    CollectorResultUnusableError,
    assert_collector_result_usable_for_universe,
    assert_collector_result_usable_for_factor_engine,
)
from backend.data.collector.no_trade_collector import (
    NoTradeCollectorResult,
    safe_collect_from_fixture,
)

__all__ = [
    "SUPPORTED_SCHEMA_VERSION",
    "BaseCollector",
    "CollectorAuthError",
    "CollectorError",
    "CollectorMode",
    "CollectorName",
    "CollectorNetworkError",
    "CollectorRateLimitError",
    "CollectorSchemaError",
    "CollectorStaleDataError",
    "CollectorStatus",
    "NormalizedCollectorResult",
    "RateLimitState",
    "RawCollectorResponse",
    "load_fixture",
    "replay_collector_fixture",
    "validate_fixture_schema",
    "KRXDailyPriceCollector",
    "KRXListedStockCollector",
    "DartDisclosureCollector",
    "DartFinancialStatementCollector",
    "CollectorRunManifest",
    "assert_secret_free",
    "write_collector_manifest",
    "CollectorResultUnusableError",
    "assert_collector_result_usable_for_universe",
    "assert_collector_result_usable_for_factor_engine",
    "NoTradeCollectorResult",
    "safe_collect_from_fixture",
]
