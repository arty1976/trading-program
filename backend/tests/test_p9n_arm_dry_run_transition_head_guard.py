from __future__ import annotations

from pathlib import Path


def test_p9n_adds_no_p9n_migration_and_project_head_is_p9u_036():
    versions = {path.name for path in Path("db/versions").glob("*.py")}
    assert "031_new_rollout_cycle_readiness_gate.py" in versions
    assert "032_arm_dry_run_transition_persistence_review.py" in versions
    assert "033_new_rollout_start_authorization_persistence_review.py" in versions
    assert "034_shadow_activation_readiness_gate.py" in versions
    assert "035_activate_shadow_transition_persistence_review.py" in versions
    assert "036_shadow_active_dual_write_capture_readiness_gate.py" in versions
    assert not any("p9n" in name for name in versions)

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config("db/alembic.ini")
    config.set_main_option("path_separator", "os")
    script = ScriptDirectory.from_config(config)
    heads = script.get_heads()
    assert heads == ["036_shadow_active_dual_write_capture_readiness_gate"]
