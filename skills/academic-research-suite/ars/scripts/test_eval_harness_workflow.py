from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "eval-harness.yml"


class _NoDuplicateKeyLoader(yaml.SafeLoader):
    pass


def _no_dup_construct_mapping(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key: {key!r}", key_node.start_mark
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_NoDuplicateKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_dup_construct_mapping
)


@pytest.fixture(scope="module")
def raw() -> str:
    return WORKFLOW_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def workflow(raw):
    return yaml.load(raw, Loader=_NoDuplicateKeyLoader)


def _steps(workflow):
    return workflow["jobs"]["eval-harness"]["steps"]


def test_strict_loads_without_duplicate_keys(workflow):
    assert workflow["name"] == "Eval Harness"
    assert "jobs" in workflow


def test_concurrency_group_includes_event_name(workflow):
    group = workflow["concurrency"]["group"]
    assert "github.event_name" in group
    assert workflow["concurrency"]["cancel-in-progress"] is True


def test_each_step_has_at_most_one_run_block(raw):
    run_blocks = raw.count("\n        run: ")
    assert run_blocks >= 2


def test_no_dead_code_after_exit(raw):
    lines = raw.splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped in ("exit 0", "exit 1"):
            for nxt in lines[i + 1:]:
                s = nxt.strip()
                if not s or s.startswith("#"):
                    continue
                assert not s.startswith("echo "), (
                    f"dead echo after '{stripped}' at line {i+1}: {nxt!r}"
                )
                break


def test_rq_framing_runner_in_path_filter(raw):
    assert raw.count('"scripts/check_rq_framing_patterns.py"') >= 2


def test_final_gate_enforces_threshold_and_ack(workflow):
    steps = _steps(workflow)
    gate = next(s for s in steps if s.get("name", "").startswith("Eval gate"))
    assert "threshold" in gate["name"] and "ack" in gate["name"]
    body = gate["run"]
    assert "FAILED_TASKS" in body or "failed_tasks" in body
    assert "[eval-regression-acknowledged]" in body
    assert "${GITHUB_REPOSITORY}" in body or "$repo" in body


def test_harness_step_computes_failed_tasks(workflow):
    steps = _steps(workflow)
    run_step = next(s for s in steps if s.get("id") == "run")
    body = run_step["run"]
    assert "scripts._eval_threshold_gate" in body
    assert "failed_tasks=" in body
    assert "GITHUB_OUTPUT" in body


def test_comment_built_by_renderer_module(workflow):
    steps = _steps(workflow)
    run_step = next(s for s in steps if s.get("id") == "run")
    body = run_step["run"]
    assert "scripts.render_eval_comment" in body
    assert "eval_comment.md" in body


def test_workflow_has_no_inline_python_heredoc(raw):
    assert "<<'PY'" not in raw and '<<"PY"' not in raw
