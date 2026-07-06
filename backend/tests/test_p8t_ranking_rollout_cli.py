from __future__ import annotations

import argparse
import copy
import json

from backend.run_factor_candidate_ranking_rollout_gate import run_cli
from backend.tests.p8t_fixtures import rollout_context


def _write(path, document) -> str:
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _args(tmp_path, ctx, **overrides):
    config_doc = {"candidate_ranking_rollout_gate_config": ctx.config.model_dump(mode="json")}
    ns = argparse.Namespace(
        config_json=_write(tmp_path / "config.json", config_doc),
        p8s_review_json=_write(tmp_path / "p8s.json", ctx.p8s_document),
        p8r_execution_json=_write(tmp_path / "p8r.json", ctx.p8r_document),
        p8q_plan_json=None,
        manifest_path=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def test_cli_ready_exits_zero(tmp_path, capsys):
    ctx = rollout_context()
    code = run_cli(_args(tmp_path, ctx))
    assert code == 0
    printed = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert printed["candidate_ranking_rollout_gate"]["status"] == "RANKING_ROLLOUT_READY_CANDIDATE"
    assert printed["ranking_application_blocked"] is True


def test_cli_blocked_exits_one(tmp_path):
    ctx = rollout_context(min_approved_canary_days=20)
    assert run_cli(_args(tmp_path, ctx)) == 1


def test_cli_not_ready_exits_two(tmp_path):
    ctx = rollout_context(source_canary_review_id="CCRR-" + "a" * 24)
    assert run_cli(_args(tmp_path, ctx)) == 2


def test_cli_unsafe_payload_exits_four(tmp_path, capsys):
    ctx = rollout_context()
    unsafe = copy.deepcopy(ctx.p8r_document)
    unsafe["ranking_application_allowed"] = True
    args = _args(tmp_path, ctx, p8r_execution_json=_write(tmp_path / "unsafe.json", unsafe))
    assert run_cli(args) == 4
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"


def test_cli_invalid_config_exits_three(tmp_path):
    ctx = rollout_context()
    args = _args(
        tmp_path,
        ctx,
        config_json=_write(tmp_path / "bad.json", {"candidate_ranking_rollout_gate_config": {}}),
    )
    assert run_cli(args) == 3


def test_cli_writes_outputs_and_manifest(tmp_path):
    ctx = rollout_context()
    out_json = tmp_path / "out" / "gate.json"
    out_md = tmp_path / "out" / "gate.md"
    manifest = tmp_path / "out" / "manifest.jsonl"
    args = _args(
        tmp_path,
        ctx,
        output_json=str(out_json),
        output_md=str(out_md),
        manifest_path=str(manifest),
        json=False,
    )
    assert run_cli(args) == 0
    assert json.loads(out_json.read_text(encoding="utf-8"))["schema_version"] == "p8t.v1"
    assert "RANKING_ROLLOUT_READY_CANDIDATE" in out_md.read_text(encoding="utf-8")
    lines = [line for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1
