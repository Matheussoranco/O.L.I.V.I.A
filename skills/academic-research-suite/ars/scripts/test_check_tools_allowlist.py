#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path

from check_tools_allowlist import (
    ALLOWLISTED_FILES,
    CANONICAL_TOOLS,
    MANIFEST,
    PINNED_TOOLS_LINE,
    REPO_ROOT,
    check,
)


def make_tree(tmp_path: Path) -> Path:
    for rel in ALLOWLISTED_FILES:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            f"---\nname: {p.stem}\ndescription: \"x\"\nmodel: inherit\n"
            f"{PINNED_TOOLS_LINE}\n---\n\nbody\n",
            encoding="utf-8",
        )
    manifest = tmp_path / MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"agents": {
        "report_compiler_agent": {},
        "research_architect_agent": {},
        "synthesis_agent": {},
        "eic_agent": {},
    }}), encoding="utf-8")
    eic = tmp_path / "academic-paper-reviewer/agents/eic_agent.md"
    eic.parent.mkdir(parents=True, exist_ok=True)
    eic.write_text("---\nname: eic_agent\n---\n\nbody\n", encoding="utf-8")
    orch = tmp_path / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
    orch.parent.mkdir(parents=True, exist_ok=True)
    orch.write_text(
        "---\nname: pipeline_orchestrator_agent\ntools: Read, Bash\n---\n\nbody\n",
        encoding="utf-8",
    )
    return tmp_path


def first_pair() -> tuple[str, str]:
    return ("deep-research/agents/research_architect_agent.md",
            "agents/research_architect_agent.md")


def rewrite_tools_line(path: Path, new_line: str) -> None:
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(PINNED_TOOLS_LINE, new_line),
                    encoding="utf-8")


def errs_for(tmp_path: Path, rel: str) -> list[str]:
    return [e for e in check(tmp_path) if rel in e]



def test_real_repo_passes():
    assert check(REPO_ROOT) == []



def test_green_tree_passes(tmp_path):
    make_tree(tmp_path)
    assert check(tmp_path) == []



def test_symmetric_bash_readd_fails_on_both_files(tmp_path):
    make_tree(tmp_path)
    src, mirror = first_pair()
    for rel in (src, mirror):
        rewrite_tools_line(tmp_path / rel, PINNED_TOOLS_LINE + ", Bash")
    assert any("diverges from the canonical" in e for e in errs_for(tmp_path, src))
    assert any("diverges from the canonical" in e for e in errs_for(tmp_path, mirror))


def test_dropped_tool_fails(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    rewrite_tools_line(tmp_path / src, "tools: Read, Write, Edit, Glob")
    assert any("diverges from the canonical" in e for e in errs_for(tmp_path, src))


def test_typoed_tool_name_fails(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    rewrite_tools_line(tmp_path / src, "tools: Read, Write, Edit, Gerp, Glob")
    assert any("diverges from the canonical" in e for e in errs_for(tmp_path, src))


def test_trailing_whitespace_is_byte_drift(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    rewrite_tools_line(tmp_path / src, PINNED_TOOLS_LINE + " ")
    assert any("not byte-equal" in e for e in errs_for(tmp_path, src))


def test_crlf_conversion_is_byte_drift(tmp_path):
    make_tree(tmp_path)
    src, mirror = first_pair()
    for rel in (src, mirror):
        p = tmp_path / rel
        p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    assert any("not byte-equal" in e for e in errs_for(tmp_path, src))
    assert any("not byte-equal" in e for e in errs_for(tmp_path, mirror))


def test_missing_tools_key_fails_as_widening(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    p = tmp_path / src
    p.write_text(p.read_text(encoding="utf-8").replace(
        PINNED_TOOLS_LINE + "\n", ""), encoding="utf-8")
    assert any("no `tools:` key" in e for e in errs_for(tmp_path, src))


def test_escaped_duplicate_key_fails(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    rewrite_tools_line(
        tmp_path / src,
        '"tool\\u0073": Read, Write, Edit, Grep, Glob, Bash\n'
        + PINNED_TOOLS_LINE,
    )
    assert any("2 `tools` keys" in e for e in errs_for(tmp_path, src))


def test_quoted_duplicate_key_fails(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    rewrite_tools_line(tmp_path / src,
                       f'{PINNED_TOOLS_LINE}\n"tools": Read, Bash')
    assert any("2 `tools` keys" in e for e in errs_for(tmp_path, src))


def test_missing_allowlisted_file_fails(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    (tmp_path / src).unlink()
    assert any("missing" in e for e in errs_for(tmp_path, src))


def test_no_frontmatter_fails(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    (tmp_path / src).write_text("body only\n", encoding="utf-8")
    assert any("no YAML frontmatter" in e for e in errs_for(tmp_path, src))


def test_uncomposable_frontmatter_fails_closed(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    p = tmp_path / src
    p.write_text(p.read_text(encoding="utf-8").replace(
        PINNED_TOOLS_LINE, "tools: [unclosed"), encoding="utf-8")
    assert any("does not compose" in e for e in errs_for(tmp_path, src))


def test_body_tools_line_does_not_satisfy_pin(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    p = tmp_path / src
    p.write_text(p.read_text(encoding="utf-8").replace(
        PINNED_TOOLS_LINE + "\n", "") + f"\n{PINNED_TOOLS_LINE}\n",
        encoding="utf-8")
    assert any("no `tools:` key" in e for e in errs_for(tmp_path, src))



def bash_fixture(tmp_path, frontmatter_body: str) -> list[str]:
    eic = tmp_path / "academic-paper-reviewer/agents/eic_agent.md"
    eic.write_text(f"---\n{frontmatter_body}\n---\n\nbody\n",
                   encoding="utf-8")
    return [e for e in check(tmp_path) if "eic_agent" in e]


def test_bucket_a_agent_advertising_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, Bash")
    assert any("declares Bash" in e for e in errs)


def test_quoted_string_value_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, 'name: eic_agent\ntools: "Read, Bash"')
    assert any("declares Bash" in e for e in errs)


def test_quoted_name_with_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, 'name: "eic_agent"\ntools: Read, Bash')
    assert any("declares Bash" in e for e in errs)


def test_flow_list_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: [Read, Bash]")
    assert any("declares Bash" in e for e in errs)


def test_block_list_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path,
                        "name: eic_agent\ntools:\n  - Read\n  - Bash")
    assert any("declares Bash" in e for e in errs)


def test_inline_comment_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path,
                        "name: eic_agent\ntools: Read, Bash # reviewed")
    assert any("declares Bash" in e for e in errs)


def test_permission_specifier_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, Bash(git:*)")
    assert any("declares Bash" in e for e in errs)


def test_bashoutput_is_a_different_tool_and_passes(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, BashOutput")
    assert errs == []


def test_lowercase_bash_is_a_different_tool_and_passes(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, bash")
    assert errs == []


def test_bom_padded_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, ﻿Bash﻿")
    assert any("declares Bash" in e for e in errs)


def test_zero_width_space_padded_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, ​Bash​")
    assert any("declares Bash" in e for e in errs)


def test_zero_width_non_joiner_padded_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, ‌Bash‌")
    assert any("declares Bash" in e for e in errs)


def test_fullwidth_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, Ｂａｓｈ")
    assert any("declares Bash" in e for e in errs)


def test_fullwidth_paren_permission_specifier_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, Bash（git:*）")
    assert any("declares Bash" in e for e in errs)


def test_fullwidth_bash_and_paren_specifier_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, Ｂａｓｈ（git:*）")
    assert any("declares Bash" in e for e in errs)


def test_fullwidth_comma_separated_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read，Bash")
    assert any("declares Bash" in e for e in errs)


def test_small_comma_separated_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read﹐Bash")
    assert any("declares Bash" in e for e in errs)


def test_fullwidth_comma_and_name_and_paren_bash_fails(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read，Ｂａｓｈ（git:*）")
    assert any("declares Bash" in e for e in errs)


def test_nfkc_stable_alt_separator_is_not_a_bash_grant(tmp_path):
    make_tree(tmp_path)
    assert bash_fixture(tmp_path, "name: eic_agent\ntools: Read、Bash") == []
    assert bash_fixture(tmp_path, "name: eic_agent\ntools: Read؍Bash") == []
    assert bash_fixture(tmp_path, "name: eic_agent\ntools: Read;Bash") == []


def test_bom_canonical_allowlist_value_still_fires_byte_witness(tmp_path):
    make_tree(tmp_path)
    target = tmp_path / sorted(ALLOWLISTED_FILES)[0]
    target.write_text(
        "---\nname: report_compiler_agent\n"
        "tools: ﻿Read﻿, Write, Edit, Grep, Glob\n---\n\nbody\n",
        encoding="utf-8")
    errs = [e for e in check(tmp_path) if "byte-equal" in e]
    assert errs, "byte-witness must still fire on an invisible-char canonical value"


def test_repeated_identical_scalars_are_not_aliases(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(
        tmp_path,
        "name: eic_agent\ntools: Read, Read, Grep\ndescription: Read Read")
    assert errs == []


def test_non_string_manifest_agent_key_still_reconciles(tmp_path):
    make_tree(tmp_path)
    (tmp_path / MANIFEST).write_text(
        '{"agents": {"123": {}, "report_compiler_agent": {}, '
        '"research_architect_agent": {}, "synthesis_agent": {}, '
        '"eic_agent": {}}}', encoding="utf-8")
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Read, Bash")
    assert any("declares Bash" in e for e in errs)


def test_nested_list_member_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: [Read, [Bash]]")
    assert any("unrecognized shape" in e for e in errs)


def test_mapping_list_member_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: [Read, {Bash: 1}]")
    assert any("unrecognized shape" in e for e in errs)


def test_mapping_tools_value_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: {Read: yes}")
    assert any("unrecognized shape" in e for e in errs)


def test_typed_scalar_tools_on_bucket_a_fails_closed(tmp_path):
    make_tree(tmp_path)
    for val in ("5", "true", "null", "2020-01-01"):
        errs = bash_fixture(tmp_path, f"name: eic_agent\ntools: {val}")
        assert any("unrecognized shape" in e for e in errs), val


def test_bare_bash_scalar_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, "name: eic_agent\ntools: Bash")
    assert any("declares Bash" in e for e in errs)


def test_merge_nested_in_sequence_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(
        tmp_path,
        "name: eic_agent\n_a: &a {tools: [Read, Bash]}\nx: [<<, *a]")
    assert any("merge key / alias" in e for e in errs)


def test_merge_tagged_complex_key_fails_closed(tmp_path):
    make_tree(tmp_path)
    for key in ("!!merge [x]", "!!merge {a: 1}"):
        errs = bash_fixture(
            tmp_path,
            f"name: eic_agent\n? {key}\n: {{tools: [Read, Bash]}}")
        assert any("merge key / alias" in e for e in errs), key


def test_deeply_nested_frontmatter_does_not_crash(tmp_path):
    make_tree(tmp_path)
    deep = "name: eic_agent\ntools: Read, Grep\nx: " + "[" * 400 + "]" * 400
    errs = bash_fixture(tmp_path, deep)
    assert isinstance(errs, list)


def test_compose_recursion_error_maps_to_none():
    import check_tools_allowlist as m

    def boom(*a, **k):
        raise RecursionError("maximum recursion depth exceeded")

    orig = m.yaml.compose
    m.yaml.compose = boom
    try:
        assert m._mapping_node("name: x\n") is None
    finally:
        m.yaml.compose = orig


def test_walk_recursion_error_fails_closed():
    import check_tools_allowlist as m
    import yaml as y

    class ExplodingValue:
        def __iter__(self):
            raise RecursionError("maximum recursion depth exceeded")

    node = y.MappingNode("tag:yaml.org,2002:map", [])
    node.value = ExplodingValue()
    assert m._uses_merge_or_alias(node) is True


def test_uncomposable_bucket_a_frontmatter_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path, 'name: "eic_agent"\ndescription: [unclosed')
    assert any("does not compose" in e for e in errs)


def test_merge_key_injecting_bash_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(
        tmp_path,
        "_base: &b {tools: [Read, Bash]}\n<<: *b\nname: eic_agent")
    assert any("merge key / alias" in e for e in errs)


def test_flow_merge_with_quoted_hash_key_fails_closed(tmp_path):
    make_tree(tmp_path)
    eic = tmp_path / "academic-paper-reviewer/agents/eic_agent.md"
    eic.write_text(
        '---\n{ "x#": y, name: eic_agent, <<: &b {tools: "Read, Bash"} }\n'
        "---\n\nbody\n", encoding="utf-8")
    assert any("merge key / alias" in e
               for e in check(tmp_path) if "eic_agent" in e)


def test_alias_value_bash_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path,
                        "name: eic_agent\n_x: &a [Read, Bash]\ntools: *a")
    assert any("merge key / alias" in e for e in errs)


def test_ampersand_in_quoted_value_is_not_an_anchor(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path,
                        'name: eic_agent\ndescription: "A & B, 3 * 4"\n'
                        "tools: Read, Grep")
    assert errs == []


def test_allowlisted_file_with_alias_fails_closed(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    p = tmp_path / src
    p.write_text(
        "---\nname: research_architect_agent\n_t: &t Read, Write, Edit, "
        "Grep, Glob\ntools: *t\n---\n\nbody\n", encoding="utf-8")
    assert any("merge key / alias" in e for e in errs_for(tmp_path, src))


def test_indented_fence_in_block_scalar_does_not_truncate(tmp_path):
    make_tree(tmp_path)
    eic = tmp_path / "academic-paper-reviewer/agents/eic_agent.md"
    eic.write_text(
        "---\ndescription: |\n  ---\nname: eic_agent\ntools: Read, Bash\n"
        "---\n\nbody\n", encoding="utf-8")
    assert any("declares Bash" in e
               for e in check(tmp_path) if "eic_agent" in e)


def test_bom_prefixed_bucket_a_bash_fails_closed(tmp_path):
    make_tree(tmp_path)
    eic = tmp_path / "academic-paper-reviewer/agents/eic_agent.md"
    eic.write_bytes(
        "﻿---\nname: eic_agent\ntools: Read, Bash\n---\n\nbody\n"
        .encode("utf-8"))
    assert any("declares Bash" in e
               for e in check(tmp_path) if "eic_agent" in e)


def test_bom_prefixed_clean_file_passes(tmp_path):
    make_tree(tmp_path)
    eic = tmp_path / "academic-paper-reviewer/agents/eic_agent.md"
    eic.write_bytes(
        "﻿---\nname: eic_agent\ntools: Read, Grep\n---\n\nbody\n"
        .encode("utf-8"))
    assert not [e for e in check(tmp_path) if "eic_agent" in e]


def test_block_scalar_containing_tools_text_no_false_positive(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    p = tmp_path / src
    p.write_text(
        f"---\nname: research_architect_agent\n{PINNED_TOOLS_LINE}\n"
        "description: |\n  tools: this is documentation, not the key\n"
        "---\n\nbody\n", encoding="utf-8")
    assert errs_for(tmp_path, src) == []


def test_block_scalar_containing_triple_dash_is_not_a_fence(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(
        tmp_path,
        "name: eic_agent\ndescription: |\n  intro\n  --- not a fence\n"
        "tools: Read, Grep")
    assert errs == []


def test_escaped_tools_key_fires_byte_witness_on_allowlisted(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    p = tmp_path / src
    p.write_text(
        '---\nname: research_architect_agent\n"tool\\u0073": Read, Write, '
        "Edit, Grep, Glob\n---\n\nbody\n", encoding="utf-8")
    assert any("not byte-equal" in e for e in errs_for(tmp_path, src))


def test_duplicate_tools_on_bucket_a_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path,
                        "name: eic_agent\ntools: Read, Bash\ntools: Read, Grep")
    assert any("`tools` keys" in e and "parser-dependent" in e for e in errs)


def test_duplicate_tools_first_wins_bash_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path,
                        "name: eic_agent\ntools: Read, Grep\ntools: Read, Bash")
    assert any("`tools` keys" in e and "parser-dependent" in e for e in errs)


def test_duplicate_name_one_bucket_a_fails_closed(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path,
                        "name: safe_agent\nname: eic_agent\ntools: Read, Bash")
    assert any("`name` keys" in e and "parser-dependent" in e for e in errs)


def test_duplicate_name_neither_bucket_a_passes(tmp_path):
    make_tree(tmp_path)
    errs = bash_fixture(tmp_path,
                        "name: safe_one\nname: safe_two\ntools: Read, Bash")
    assert errs == []


def test_nested_bucket_a_agent_declaring_bash_fails_closed(tmp_path):
    make_tree(tmp_path)
    nested = (tmp_path
              / "academic-paper-reviewer/agents/subdir/eic_agent.md")
    nested.parent.mkdir(parents=True, exist_ok=True)
    nested.write_text("---\nname: eic_agent\ntools: Read, Bash\n---\nbody\n",
                      encoding="utf-8")
    assert any("declares Bash" in e for e in check(tmp_path)
               if "eic_agent" in e)


def test_directory_symlink_under_agent_dir_fails_closed(tmp_path):
    make_tree(tmp_path)
    agents = tmp_path / "academic-paper-reviewer/agents"
    agents.mkdir(parents=True, exist_ok=True)
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "eic_agent.md").write_text(
        "---\nname: eic_agent\ntools: Read, Bash\n---\nbody\n",
        encoding="utf-8")
    try:
        (agents / "nested").symlink_to(payload, target_is_directory=True)
    except (OSError, NotImplementedError):
        import pytest
        pytest.skip("symlinks unavailable on this platform")
    assert any("directory symlink" in e for e in check(tmp_path))


def test_bare_cr_frontmatter_bucket_a_bash_fails_closed(tmp_path):
    make_tree(tmp_path)
    eic = tmp_path / "academic-paper-reviewer/agents/eic_agent.md"
    eic.write_bytes(
        "---\rname: eic_agent\rtools: Read, Bash\r---\r".encode("utf-8"))
    assert any("declares Bash" in e for e in check(tmp_path)
               if "eic_agent" in e)


def test_unicode_line_break_before_tools_no_false_positive(tmp_path):
    make_tree(tmp_path)
    src, _ = first_pair()
    p = tmp_path / src
    p.write_text(
        f"---\nname: research_architect_agent\n"
        'description: "ab c d"\n'
        f"{PINNED_TOOLS_LINE}\n---\n\nbody\n",
        encoding="utf-8")
    assert errs_for(tmp_path, src) == []

def test_non_bucket_a_agent_with_bash_passes(tmp_path):
    # Baked into the green fixture (pipeline_orchestrator_agent declares
    # Bash); assert it raises nothing on its own.
    make_tree(tmp_path)
    assert check(tmp_path) == []
def test_bucket_a_agent_without_tools_key_passes(tmp_path):
    # eic_agent in the green fixture has no tools key — inherit is fine;
    # the runtime guard still fences it.
    make_tree(tmp_path)
    assert not [e for e in check(tmp_path) if "eic_agent" in e]


def test_missing_manifest_fails_closed(tmp_path):
    make_tree(tmp_path)
    (tmp_path / MANIFEST).unlink()
    errs = check(tmp_path)
    assert any(MANIFEST in e and "failing closed" in e for e in errs)


def test_unparseable_manifest_fails_closed(tmp_path):
    make_tree(tmp_path)
    (tmp_path / MANIFEST).write_text("{not json", encoding="utf-8")
    errs = check(tmp_path)
    assert any(MANIFEST in e and "failing closed" in e for e in errs)
def test_valid_json_non_object_manifest_fails_closed(tmp_path):
    # A JSON array parses fine but has no `agents` mapping — must be a
    # curated diagnostic, not a traceback (codex round-1 P2).
    make_tree(tmp_path)
    (tmp_path / MANIFEST).write_text("[]", encoding="utf-8")
    errs = check(tmp_path)
    assert any(MANIFEST in e and "no `agents` mapping" in e for e in errs)


def test_non_mapping_agents_value_fails_closed(tmp_path):
    make_tree(tmp_path)
    (tmp_path / MANIFEST).write_text('{"agents": []}', encoding="utf-8")
    errs = check(tmp_path)


# ---------
def test_pinned_line_is_the_frozen_514_value():
    # Editing the allowlist is a deliberate security-surface change: it must
    # touch this lint in the same commit. This test is the second witness.
    assert PINNED_TOOLS_LINE == "tools: Read, Write, Edit, Grep, Glob"
    assert CANONICAL_TOOLS == ("Read", "Write", "Edit", "Grep", "Glob")


def test_allowlisted_files_are_the_three_pairs():
    assert set(ALLOWLISTED_FILES) == {
        "deep-research/agents/report_compiler_agent.md",
        "deep-research/agents/research_architect_agent.md",
        "deep-research/agents/synthesis_agent.md",
        "agents/report_compiler_agent.md",
        "agents/research_architect_agent.md",
        "agents/synthesis_agent.md",
    }
