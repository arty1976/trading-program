from __future__ import annotations

from datetime import timedelta

from backend.portfolio.kis_virtual_multirun_readiness_builder import build_multirun_readiness
from backend.tests.p7i_fixtures import P7I_NOW, readiness_input


def readiness_bundle(offset: int = 0):
    companions = [readiness_input(offset + index) for index in range(3)]
    evidence = build_multirun_readiness(companions, now=P7I_NOW + timedelta(minutes=offset))
    return evidence, companions
