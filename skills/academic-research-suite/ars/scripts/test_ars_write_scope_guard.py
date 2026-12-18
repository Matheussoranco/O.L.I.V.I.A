
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

import ars_write_scope_guard as guard  # noqa: E402


TEST_MANIFEST = {
    "version": 1,
    "agents": {
        "bibliography_agent": {
            "bucket": "A",
            "skill": "deep-research",
            "phase": "2",
            "allowed_write_globs": ["phase2_*/**"],
        },
        "synthesis_agent": {
            "bucket": "A",
            "skill": "deep-research",
            "phase": "3",
            "allowed_write_globs": ["phase3_*/**"],
        },
        "formatter_agent": {
            "bucket": "A",
            "skill": "academic-paper",
            "phase": "7",
            "allowed_write_globs": ["phase7_*/**"],
        },
        "broad_test_agent": {
            "bucket": "A",
            "skill": "test",
            "phase": "X",
            "allowed_write_globs": ["**"],
        },
    },
}


def payload(tool_name, tool_input, cwd, agent_type=None, agent_id=None):
    p = {
        "session_id": "test",
        "cwd": cwd,
        "hook_event_name": "PreToolUse",
        "tool_name": tool_name,
        "tool_input": tool_input,
    }
    if agent_type is not None:
        p["agent_type"] = agent_type
    if agent_id is not None:
        p["agent_id"] = agent_id
    return p


def symlink_or_skip(testcase, target, link_name):
    try:
        os.symlink(target, link_name)
    except (OSError, NotImplementedError) as exc:
        if getattr(exc, "winerror", None) == 1314:
            testcase.skipTest("Windows symlink privilege is not available")
        raise


class WriteScopeGuardTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.realpath(self._tmp.name)
        for d in ("phase2_investigation", "phase3_analysis", "phase7_format", "hooks", "scripts"):
            os.makedirs(os.path.join(self.ws, d), exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def decide(self, p):
        return guard.evaluate_decision(p, TEST_MANIFEST, self.ws)


    def test_in_scope_write_allowed(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "phase2_investigation/annotated_bib.md"), "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        self.assertEqual(self.decide(p)["decision"], "allow")

    def test_out_of_scope_write_denied(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "phase3_analysis/synthesis.md"), "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        d = self.decide(p)
        self.assertEqual(d["decision"], "deny")
        self.assertIn("bibliography_agent", d["reason"])

    def test_in_scope_edit_allowed(self):
        p = payload("Edit",
                    {"file_path": os.path.join(self.ws, "phase3_analysis/synthesis.md"),
                     "old_string": "a", "new_string": "b"},
                    cwd=self.ws, agent_type="synthesis_agent")
        self.assertEqual(self.decide(p)["decision"], "allow")

    def test_out_of_scope_multiedit_denied_via_top_level_file_path(self):
        p = payload("MultiEdit",
                    {"file_path": os.path.join(self.ws, "phase2_investigation/bib.md"),
                     "edits": [{"old_string": "a", "new_string": "b"},
                               {"old_string": "c", "new_string": "d"}]},
                    cwd=self.ws, agent_type="synthesis_agent")
        d = self.decide(p)
        self.assertEqual(d["decision"], "deny")

    def test_in_scope_multiedit_allowed(self):
        p = payload("MultiEdit",
                    {"file_path": os.path.join(self.ws, "phase3_analysis/synthesis.md"),
                     "edits": [{"old_string": "a", "new_string": "b"}]},
                    cwd=self.ws, agent_type="synthesis_agent")
        self.assertEqual(self.decide(p)["decision"], "allow")


    def test_bash_denied_wholesale_for_bucket_a(self):
        for cmd in ("rm x",
                    "python make_synthesis.py",
                    "grep foo f",
                    "rg --pre 'sh -c touch' x f"):
            p = payload("Bash", {"command": cmd}, cwd=self.ws, agent_type="bibliography_agent")
            d = self.decide(p)
            self.assertEqual(d["decision"], "deny", f"{cmd!r} should deny (all-Bash-deny)")
            self.assertTrue(d.get("bash_denied"), f"{cmd!r} should set bash_denied")

    def test_bash_deny_reason_routes_to_structured_and_search_tools(self):
        p = payload("Bash", {"command": "grep foo f"}, cwd=self.ws, agent_type="bibliography_agent")
        reason = self.decide(p)["reason"].lower()
        self.assertIn("grep", reason)
        self.assertIn("write/edit", reason.replace(" ", ""))

    def test_bash_allowed_for_non_bucket_a(self):
        p = payload("Bash", {"command": "cp a b"}, cwd=self.ws, agent_type="report_compiler_agent")
        self.assertEqual(self.decide(p)["decision"], "allow")
        p2 = payload("Bash", {"command": "rm x"}, cwd=self.ws)
        self.assertEqual(self.decide(p2)["decision"], "allow")


    def test_infra_hooks_json_denied_for_every_agent(self):
        for at in ("bibliography_agent", "synthesis_agent", "formatter_agent", "broad_test_agent"):
            p = payload("Write",
                        {"file_path": os.path.join(self.ws, "hooks/hooks.json"), "content": "x"},
                        cwd=self.ws, agent_type=at)
            d = self.decide(p)
            self.assertEqual(d["decision"], "deny", f"{at} must not write hooks/hooks.json")
            self.assertIn("infrastructure", d["reason"].lower())

    def test_infra_manifest_denied_even_with_broad_glob(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "scripts/ars_phase_scope_manifest.json"), "content": "x"},
                    cwd=self.ws, agent_type="broad_test_agent")
        self.assertEqual(self.decide(p)["decision"], "deny")

    def test_infra_hook_script_denied(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "scripts/ars_write_scope_guard.py"), "content": "x"},
                    cwd=self.ws, agent_type="broad_test_agent")
        self.assertEqual(self.decide(p)["decision"], "deny")

    def test_infra_agent_frontmatter_denied(self):
        os.makedirs(os.path.join(self.ws, "deep-research/agents"), exist_ok=True)
        p = payload("Edit",
                    {"file_path": os.path.join(self.ws, "deep-research/agents/bibliography_agent.md"),
                     "old_string": "a", "new_string": "b"},
                    cwd=self.ws, agent_type="broad_test_agent")
        self.assertEqual(self.decide(p)["decision"], "deny")


    def test_traversal_bypass_to_infra_denied(self):
        raw = os.path.join(self.ws, "phase2_investigation/../hooks/hooks.json")
        p = payload("Write", {"file_path": raw, "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        d = self.decide(p)
        self.assertEqual(d["decision"], "deny")
        self.assertIn("infrastructure", d["reason"].lower())

    def test_traversal_escaping_workspace_denied(self):
        raw = os.path.join(self.ws, "phase2_investigation/../../outside.md")
        p = payload("Write", {"file_path": raw, "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        self.assertEqual(self.decide(p)["decision"], "deny")

    def test_main_session_escape_allowed(self):
        raw = os.path.join(self.ws, "../sibling-worktree/file.md")
        p = payload("Write", {"file_path": raw, "content": "x"}, cwd=self.ws)
        d = self.decide(p)
        self.assertEqual(d["decision"], "allow")
        self.assertTrue(d.get("absent_agent_type_advisory"),
                        "absent agent_type escape write must still surface the advisory")

    def test_non_bucket_a_agent_escape_allowed(self):
        raw = os.path.join(self.ws, "../sibling-worktree/file.md")
        p = payload("Write", {"file_path": raw, "content": "x"},
                    cwd=self.ws, agent_type="report_compiler_agent")
        d = self.decide(p)
        self.assertEqual(d["decision"], "allow")
        self.assertFalse(d.get("absent_agent_type_advisory"))


    def test_absent_agent_type_allowed(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "phase7_format/anything.md"), "content": "x"},
                    cwd=self.ws)
        d = self.decide(p)
        self.assertEqual(d["decision"], "allow")
        self.assertTrue(d.get("absent_agent_type_advisory"),
                        "absent agent_type write must surface a fail-loud advisory, not silently no-op")

    def test_absent_agent_type_still_denied_for_infra(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "hooks/hooks.json"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide(p)["decision"], "deny")

    def test_non_bucket_a_agent_type_allowed(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "phase7_format/report.md"), "content": "x"},
                    cwd=self.ws, agent_type="report_compiler_agent")
        self.assertEqual(self.decide(p)["decision"], "allow")


    def test_absolute_path_under_workspace_matches_relative_glob(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "phase7_format/paper.md"), "content": "x"},
                    cwd=self.ws, agent_type="formatter_agent")
        self.assertEqual(self.decide(p)["decision"], "allow")

    def test_relative_path_resolved_against_cwd(self):
        p = payload("Write",
                    {"file_path": "phase7_format/paper.md", "content": "x"},
                    cwd=self.ws, agent_type="formatter_agent")
        self.assertEqual(self.decide(p)["decision"], "allow")


class GlobMatchBoundaryTest(unittest.TestCase):

    POSITIVE = [
        ("phase2_investigation/notes.txt", ["phase2_*/**"]),
        ("phase2_investigation/sub/deep.txt", ["phase2_*/**"]),
        ("phase7_format/paper.md", ["phase7_*/**"]),
        ("scripts/ars_write_scope_guard.py", ["**/ars_write_scope_guard.py"]),
        ("a/b/c/ars_write_scope_guard.py", ["**/ars_write_scope_guard.py"]),
        ("ars_write_scope_guard.py", ["ars_write_scope_guard.py"]),
        ("deep-research/agents/bibliography_agent.md", ["deep-research/agents/*.md"]),
    ]
    NEGATIVE = [
        ("phase3_analysis/x.md", ["phase2_*/**"]),
        ("phase2x/notes.txt", ["phase2_*/**"]),
        ("other/phase2_investigation/x.md", ["phase2_*/**"]),
        ("phase2_x.md", ["phase2_*/**"]),
        ("phase1_malicious.py", ["phase1_*/**"]),
        ("phase2_investigation", ["phase2_*/**"]),
        ("ars_write_scope_guard.py", ["**/ars_write_scope_guard.py"]),
    ]

    def test_positive_matches(self):
        for rel, globs in self.POSITIVE:
            self.assertTrue(guard._matches_any(rel, globs), f"{rel} should match {globs}")

    def test_negative_non_matches(self):
        for rel, globs in self.NEGATIVE:
            self.assertFalse(guard._matches_any(rel, globs), f"{rel} should NOT match {globs}")

    @unittest.skipIf(os.sep == "\\", "POSIX-only: `\\` is a path separator on Windows")
    def test_posix_literal_backslash_in_filename_not_split_into_segments(self):
        self.assertFalse(
            guard._matches_any("phase2_x\\notes.md", ["phase2_*/**"]),
            "a literal backslash in a POSIX filename must not be treated as a path separator")


class DenyJSONShapeTest(unittest.TestCase):

    def test_render_deny_decision_json(self):
        out = guard.render_hook_output({"decision": "deny", "reason": "ARS scope guard: nope"})
        obj = json.loads(out)
        hso = obj["hookSpecificOutput"]
        self.assertEqual(hso["hookEventName"], "PreToolUse")
        self.assertEqual(hso["permissionDecision"], "deny")
        self.assertEqual(hso["permissionDecisionReason"], "ARS scope guard: nope")

    def test_render_allow_is_passthrough_not_grant(self):
        out = guard.render_hook_output({"decision": "allow", "reason": ""})
        hso = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(hso["hookEventName"], "PreToolUse")
        self.assertNotIn("permissionDecision", hso)


class NormalizationRegressionTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.realpath(self._tmp.name)
        for d in ("phase2_investigation", "phase3_analysis", "hooks", "scripts", ".claude-plugin"):
            os.makedirs(os.path.join(self.ws, d), exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def decide(self, p):
        return guard.evaluate_decision(p, TEST_MANIFEST, self.ws)

    def test_bash_bypass_shapes_that_broke_the_old_parser_still_deny(self):
        shapes = [
            'echo x > "' + os.path.join(self.ws, "hooks/hooks.json") + '"',
            "echo x>" + os.path.join(self.ws, "phase3_analysis/leak.md"),
            'cp "a;b" ' + os.path.join(self.ws, "phase3_analysis/leak.md"),
            "cp -t " + os.path.join(self.ws, "phase3_analysis") + " src.md",
        ]
        for cmd in shapes:
            p = payload("Bash", {"command": cmd}, cwd=self.ws, agent_type="bibliography_agent")
            self.assertEqual(self.decide(p)["decision"], "deny", f"{cmd!r} should deny")

    def test_root_level_phase_named_file_denied(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "phase2_x.md"), "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        self.assertEqual(self.decide(p)["decision"], "deny")

    def test_plugin_json_infra_protected(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, ".claude-plugin/plugin.json"), "content": "x"},
                    cwd=self.ws, agent_type="broad_test_agent")
        d = self.decide(p)
        self.assertEqual(d["decision"], "deny")
        self.assertIn("infrastructure", d["reason"].lower())

    def test_symlink_traversal_to_infra_denied(self):
        symlink_or_skip(self, os.path.join(self.ws, "phase2_investigation"),
                        os.path.join(self.ws, "link"))
        raw = os.path.join(self.ws, "link/../hooks/hooks.json")
        p = payload("Write", {"file_path": raw, "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        d = self.decide(p)
        self.assertEqual(d["decision"], "deny")
        self.assertIn("infrastructure", d["reason"].lower())

    def test_symlink_escaping_workspace_denied(self):
        outside = tempfile.mkdtemp()
        try:
            symlink_or_skip(self, outside, os.path.join(self.ws, "exit"))
            raw = os.path.join(self.ws, "exit/leak.md")
            p = payload("Write", {"file_path": raw, "content": "x"},
                        cwd=self.ws, agent_type="bibliography_agent")
            self.assertEqual(self.decide(p)["decision"], "deny")
        finally:
            import shutil
            shutil.rmtree(outside, ignore_errors=True)


class BashBypassRegressionTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.realpath(self._tmp.name)
        for d in ("phase2_investigation", "phase3_analysis", "phase7_format", "hooks", "scripts"):
            os.makedirs(os.path.join(self.ws, d), exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def decide(self, p):
        return guard.evaluate_decision(p, TEST_MANIFEST, self.ws)

    def _bash(self, cmd):
        return self.decide(payload("Bash", {"command": cmd}, cwd=self.ws,
                                   agent_type="bibliography_agent"))

    def test_all_historical_bash_bypasses_denied(self):
        shapes = [
            "echo hi &> phase3_analysis/leak.md",
            "cat <> phase3_analysis/leak.md",
            "command rm hooks/hooks.json",
            "sudo -u bob rm x",
            "(rm x)", "{ rm x; }",
            "if true; then rm x; fi",
            "echo $(rm hooks/hooks.json)",
            "echo >(rm hooks/hooks.json)",
            "echo `rm x`",
            "echo x>f", 'cp "a;b" /elsewhere',
            "rg --pre 'sh -c touch' x f", "git grep --open-files-in-pager=touch x",
            "sort --compress-program=touch big.txt", "GIT_EXTERNAL_DIFF=touch git diff",
            "uniq in.txt out.txt", "git status",
            "grep in rm file", "grep foo 2>&1",
        ]
        for cmd in shapes:
            self.assertEqual(self._bash(cmd)["decision"], "deny", f"{cmd!r} must deny (all-Bash-deny)")


    def test_deep_path_glob_match_does_not_crash(self):
        deep_under = "phase2_investigation/" + "/".join(["a"] * 2000) + "/leak.md"
        self.assertTrue(guard._matches_any(deep_under, ["phase2_*/**"]))
        deep_other = "phase3_analysis/" + "/".join(["a"] * 2000) + "/leak.md"
        self.assertFalse(guard._matches_any(deep_other, ["phase2_*/**"]))
        p = payload("Write", {"file_path": os.path.join(self.ws, deep_under), "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        self.assertEqual(self.decide(p)["decision"], "allow")


class MalformedPayloadTest(unittest.TestCase):

    def decide(self, p):
        return guard.evaluate_decision(p, TEST_MANIFEST, "/tmp")

    def test_list_payload_does_not_crash(self):
        p = {"tool_name": "Bash", "tool_input": [], "cwd": "/tmp"}
        d = self.decide(p)
        self.assertEqual(d["decision"], "allow")

    def test_null_tool_input_does_not_crash(self):
        p = {"tool_name": "Write", "tool_input": None, "cwd": "/tmp", "agent_type": "bibliography_agent"}
        d = self.decide(p)
        self.assertEqual(d["decision"], "deny")
        self.assertTrue(d.get("schema_drift_advisory"))


class PluginRootInfraScopeTest(unittest.TestCase):

    def setUp(self):
        self._proj = tempfile.TemporaryDirectory()
        self._plugin = tempfile.TemporaryDirectory()
        self.ws = os.path.realpath(self._proj.name)
        self.plugin = os.path.realpath(self._plugin.name)
        for d in ("phase2_investigation", ".claude", "hooks", "shared/agents"):
            os.makedirs(os.path.join(self.ws, d), exist_ok=True)
        for d in ("scripts", "hooks", ".claude", "shared/agents", "agents"):
            os.makedirs(os.path.join(self.plugin, d), exist_ok=True)

    def tearDown(self):
        self._proj.cleanup()
        self._plugin.cleanup()

    def decide_in_project(self, p):
        return guard.evaluate_decision(p, TEST_MANIFEST, self.ws, self.plugin)


    def test_user_project_root_claude_md_allowed_main_session(self):
        p = payload("Write", {"file_path": os.path.join(self.ws, "CLAUDE.md"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "allow")

    def test_user_project_dotclaude_claude_md_allowed_main_session(self):
        p = payload("Write", {"file_path": os.path.join(self.ws, ".claude/CLAUDE.md"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "allow")

    def test_user_project_shared_agents_md_allowed(self):
        p = payload("Write", {"file_path": os.path.join(self.ws, "shared/agents/foo.md"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "allow")

    def test_user_project_hooks_json_allowed(self):
        p = payload("Write", {"file_path": os.path.join(self.ws, "hooks/hooks.json"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "allow")

    def test_user_project_hooks_sh_allowed(self):
        p = payload("Write", {"file_path": os.path.join(self.ws, "hooks/install.sh"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "allow")


    def test_plugin_own_claude_md_allowed(self):
        p = payload("Write", {"file_path": os.path.join(self.plugin, "CLAUDE.md"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "allow")

    def test_plugin_own_dotclaude_claude_md_allowed(self):
        os.makedirs(os.path.join(self.plugin, ".claude"), exist_ok=True)
        p = payload("Write", {"file_path": os.path.join(self.plugin, ".claude/CLAUDE.md"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "allow")

    def test_plugin_own_guard_script_denied(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.plugin, "scripts/ars_write_scope_guard.py"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "deny")

    def test_plugin_own_hooks_json_denied(self):
        p = payload("Write", {"file_path": os.path.join(self.plugin, "hooks/hooks.json"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "deny")

    def test_plugin_own_shared_agents_md_denied(self):
        p = payload("Write", {"file_path": os.path.join(self.plugin, "shared/agents/bar.md"), "content": "x"},
                    cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "deny")

    def test_plugin_own_toplevel_agents_md_denied(self):
        p = payload("Write", {"file_path": os.path.join(self.plugin, "agents/synthesis_agent.md"),
                              "content": "x"}, cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "deny")

    def test_user_project_toplevel_agents_md_allowed(self):
        os.makedirs(os.path.join(self.ws, "agents"), exist_ok=True)
        p = payload("Write", {"file_path": os.path.join(self.ws, "agents/my_agent.md"),
                              "content": "x"}, cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "allow")


    def test_fallback_none_plugin_root_claude_md_allowed(self):
        p = payload("Write", {"file_path": os.path.join(self.ws, "CLAUDE.md"), "content": "x"},
                    cwd=self.ws)
        d = guard.evaluate_decision(p, TEST_MANIFEST, self.ws)
        self.assertEqual(d["decision"], "allow")

    def test_fallback_none_plugin_root_still_protects_load_bearing_infra(self):
        os.makedirs(os.path.join(self.ws, "scripts"), exist_ok=True)
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "scripts/ars_write_scope_guard.py"), "content": "x"},
                    cwd=self.ws)
        d = guard.evaluate_decision(p, TEST_MANIFEST, self.ws)
        self.assertEqual(d["decision"], "deny")
        self.assertIn("infrastructure", d["reason"])


    def test_bucket_a_phase_scope_unaffected_allow(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.ws, "phase2_investigation/bib.md"), "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        self.assertEqual(self.decide_in_project(p)["decision"], "allow")

    def test_bucket_a_cannot_reach_user_claude_md(self):
        p = payload("Write", {"file_path": os.path.join(self.ws, "CLAUDE.md"), "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        d = self.decide_in_project(p)
        self.assertEqual(d["decision"], "deny")
        self.assertIn("bibliography_agent", d["reason"])


    def test_dual_root_traversal_from_phase_into_plugin_infra_denied(self):
        rel_into_plugin = os.path.relpath(
            os.path.join(self.plugin, "hooks/hooks.json"),
            os.path.join(self.ws, "phase2_investigation"))
        raw = "phase2_investigation/" + rel_into_plugin
        p = payload("Write", {"file_path": raw, "content": "x"}, cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "deny")

    def test_dual_root_symlink_into_plugin_infra_denied(self):
        link = os.path.join(self.ws, "sneaky_link.py")
        target = os.path.join(self.plugin, "scripts/ars_write_scope_guard.py")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w") as fh:
            fh.write("# real guard\n")
        symlink_or_skip(self, target, link)
        p = payload("Write", {"file_path": link, "content": "x"}, cwd=self.ws)
        self.assertEqual(self.decide_in_project(p)["decision"], "deny")

    def test_dual_root_bucket_a_escape_toward_plugin_infra_denied(self):
        p = payload("Write",
                    {"file_path": os.path.join(self.plugin, "scripts/ars_write_scope_guard.py"),
                     "content": "x"},
                    cwd=self.ws, agent_type="bibliography_agent")
        self.assertEqual(self.decide_in_project(p)["decision"], "deny")

    def test_dual_root_bucket_a_sibling_worktree_escape_still_allowed_for_main(self):
        sibling = os.path.realpath(os.path.join(self.ws, "..", "sibling_worktree"))
        os.makedirs(sibling, exist_ok=True)
        try:
            p = payload("Write", {"file_path": os.path.join(sibling, "notes.md"), "content": "x"},
                        cwd=self.ws)
            self.assertEqual(self.decide_in_project(p)["decision"], "allow")
        finally:
            import shutil
            shutil.rmtree(sibling, ignore_errors=True)


class MainPluginRootComputationTest(unittest.TestCase):

    def test_plugin_root_from_env(self):
        import subprocess
        guard_path = os.path.join(REPO_ROOT, "scripts", "ars_write_scope_guard.py")
        with tempfile.TemporaryDirectory() as proj, tempfile.TemporaryDirectory() as plug:
            env = dict(os.environ, CLAUDE_PROJECT_DIR=proj, CLAUDE_PLUGIN_ROOT=plug)
            inp = json.dumps({"tool_name": "Write", "cwd": proj,
                              "tool_input": {"file_path": os.path.join(proj, "CLAUDE.md"),
                                             "content": "x"}})
            out = subprocess.run([sys.executable, guard_path], input=inp, env=env,
                                 capture_output=True, text=True)
            decision = json.loads(out.stdout)
            self.assertNotIn("permissionDecision", decision["hookSpecificOutput"])

    def test_plugin_own_file_denied_via_env(self):
        import subprocess
        guard_path = os.path.join(REPO_ROOT, "scripts", "ars_write_scope_guard.py")
        with tempfile.TemporaryDirectory() as proj, tempfile.TemporaryDirectory() as plug:
            os.makedirs(os.path.join(plug, "scripts"))
            env = dict(os.environ, CLAUDE_PROJECT_DIR=proj, CLAUDE_PLUGIN_ROOT=plug)
            inp = json.dumps({"tool_name": "Write", "cwd": proj,
                              "tool_input": {"file_path": os.path.join(plug, "scripts/ars_write_scope_guard.py"),
                                             "content": "x"}})
            out = subprocess.run([sys.executable, guard_path], input=inp, env=env,
                                 capture_output=True, text=True)
            decision = json.loads(out.stdout)
            self.assertEqual(decision["hookSpecificOutput"].get("permissionDecision"), "deny")


if __name__ == "__main__":
    unittest.main()
