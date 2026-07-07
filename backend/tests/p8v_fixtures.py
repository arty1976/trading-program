"""P8V fixtures: SHADOW_ACTIVE journal states and dual-write ranking outputs."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
    append_ranking_activation_transition,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_builder import (
    build_shadow_ranking_output_record,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    RankingOutputEntry,
    RankingOutputSide,
    ShadowRankingOutputRecord,
)
from backend.tests.p8u_fixtures import transition_chain


KST = ZoneInfo("Asia/Seoul")
P8V_NOW = datetime(2026, 7, 7, 16, 0, tzinfo=KST)
DAY_1 = date(2026, 7, 6)
DAY_2 = date(2026, 7, 7)

_SHADOW_CHAIN = transition_chain(
    [RankingActivationAction.ARM_DRY_RUN, RankingActivationAction.ACTIVATE_SHADOW]
)


def shadow_active_state() -> RankingActivationJournalState:
    last = _SHADOW_CHAIN[-1]
    return RankingActivationJournalState(
        current_state=last.to_state,
        output_mode=last.output_mode,
        transition_count=len(_SHADOW_CHAIN),
        last_transition_id=last.transition_id,
        source_gate_id=last.source_gate_id,
        adoption_id=last.adoption_id,
    )


def dry_run_state() -> RankingActivationJournalState:
    first = _SHADOW_CHAIN[0]
    return RankingActivationJournalState(
        current_state=first.to_state,
        output_mode=first.output_mode,
        transition_count=1,
        last_transition_id=first.transition_id,
        source_gate_id=first.source_gate_id,
        adoption_id=first.adoption_id,
    )


def write_shadow_active_journal(path) -> RankingActivationJournalState:
    for evidence in _SHADOW_CHAIN:
        append_ranking_activation_transition(path, evidence)
    return replay_ranking_activation_journal(path)


def make_entries(
    symbols: list[str], sectors: list[str] | None = None
) -> list[RankingOutputEntry]:
    sectors = sectors if sectors is not None else ["tech"] * len(symbols)
    return [
        RankingOutputEntry(
            symbol=symbol,
            rank=index + 1,
            score=Decimal("100") - index,
            sector=sector,
        )
        for index, (symbol, sector) in enumerate(zip(symbols, sectors))
    ]


BASE_SYMBOLS = [f"S{index:03d}" for index in range(10)]
NEAR_SYMBOLS = BASE_SYMBOLS[:9] + ["S999"]  # one top-10 replacement
DIVERGENT_SYMBOLS = [f"X{index:03d}" for index in range(7)] + BASE_SYMBOLS[:3]


def output_record(
    *,
    side: RankingOutputSide,
    as_of_date: date = DAY_1,
    symbols: list[str] | None = None,
    sectors: list[str] | None = None,
    journal_state: RankingActivationJournalState | None = None,
) -> ShadowRankingOutputRecord:
    return build_shadow_ranking_output_record(
        side=side,
        as_of_date=as_of_date,
        entries=make_entries(symbols if symbols is not None else BASE_SYMBOLS, sectors),
        journal_state=journal_state if journal_state is not None else shadow_active_state(),
        now=P8V_NOW,
    )


def legacy_record(**kwargs) -> ShadowRankingOutputRecord:
    return output_record(side=RankingOutputSide.LEGACY, **kwargs)


def adopted_record(**kwargs) -> ShadowRankingOutputRecord:
    kwargs.setdefault("symbols", NEAR_SYMBOLS)
    return output_record(side=RankingOutputSide.ADOPTED_SHADOW, **kwargs)


def divergent_adopted_record(**kwargs) -> ShadowRankingOutputRecord:
    kwargs.setdefault("symbols", DIVERGENT_SYMBOLS)
    kwargs.setdefault("sectors", ["fin"] * 7 + ["tech"] * 3)
    return output_record(side=RankingOutputSide.ADOPTED_SHADOW, **kwargs)


__all__ = [
    "KST",
    "P8V_NOW",
    "DAY_1",
    "DAY_2",
    "BASE_SYMBOLS",
    "NEAR_SYMBOLS",
    "DIVERGENT_SYMBOLS",
    "shadow_active_state",
    "dry_run_state",
    "write_shadow_active_journal",
    "make_entries",
    "output_record",
    "legacy_record",
    "adopted_record",
    "divergent_adopted_record",
]
