from __future__ import annotations

from pathlib import Path


def test_p9n_adds_no_migration_and_head_stays_031():
    versions = {path.name for path in Path("db/versions").glob("*.py")}
    assert "031_new_rollout_cycle_readiness_gate.py" in versions
    assert not any("arm_dry_run_transition" in name for name in versions)

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config("db/alembic.ini")
    config.set_main_option("path_separator", "os")
    script = ScriptDirectory.from_config(config)
    heads = script.get_heads()
    assert heads == ["031_new_rollout_cycle_readiness_gate"]
