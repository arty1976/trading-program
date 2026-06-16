"""Trading Modes constants and validation logic."""

class TradingMode:
    DRY_RUN = "dry_run"
    PAPER_TRADING = "paper_trading"
    KIS_VIRTUAL = "kis_virtual"
    LIVE_APPROVAL = "live_approval"
    LIVE_AUTO = "live_auto"

VALID_MODES = {
    TradingMode.DRY_RUN,
    TradingMode.PAPER_TRADING,
    TradingMode.KIS_VIRTUAL,
    TradingMode.LIVE_APPROVAL,
    TradingMode.LIVE_AUTO,
}
