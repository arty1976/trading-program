from __future__ import annotations

from datetime import timedelta

from backend.portfolio.kis_virtual_order_simulation_repository import (
    VirtualOrderSimulationRepository,
)
from backend.tests.p7b_fixtures import NOW, result


P7C_NOW = NOW + timedelta(minutes=5)


def simulation_result():
    return result()


def persisted_simulation():
    return VirtualOrderSimulationRepository._persisted_from_result(
        simulation_result(), created_at=P7C_NOW
    )
