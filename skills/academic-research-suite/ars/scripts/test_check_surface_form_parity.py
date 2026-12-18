from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from scripts import check_surface_form_parity as csp


def _load() -> dict:
    return json.loads(csp.DEFAULT_GOLD_SET.read_text(encoding="utf-8"))


def _manifest() -> dict | None:
    return csp._load_manifest(csp.DEFAULT_MANIFEST)


class TestShipped(unittest.TestCase):
    def test_shipped_gold_set_passes(self) -> None:
        self.assertEqual(csp.validate(_load(), _manifest()), [], msg="shipped gold set should be clean")


class TestMutations(unittest.TestCase):

    def setUp(self) -> None:
        self.data = _load()
        self.manifest = _manifest()

    def _v(self, data: dict, manifest: dict | None = ...) -> list[str]:  # type: ignore[assignment]
        return csp.validate(data, self.manifest if manifest is ... else manifest)

    def test_wrong_task_type_fails(self) -> None:
        self.data["metadata"]["task_type"] = "detector"
        self.assertTrue(any("task_type" in e for e in self._v(self.data)))

    def test_missing_judge_blind_entry_fails(self) -> None:
        self.data["metadata"]["judge_blind_fields"] = ["pair_id"]
        self.assertTrue(any("judge_blind_fields missing" in e for e in self._v(self.data)))

    def test_dropping_verdict_label_from_blind_fields_fails(self) -> None:
        for leaky in ("expert_verdict", "meta_reviewer_verdict", "asymmetry_direction"):
            data = _load()
            data["metadata"]["judge_blind_fields"] = [
                f for f in data["metadata"]["judge_blind_fields"] if f != leaky
            ]
            errors = csp.validate(data, self.manifest)
            self.assertTrue(
                any("judge_blind_fields missing" in e for e in errors),
                msg=f"dropping {leaky} should fail: {errors!r}",
            )

    def test_duplicate_id_fails(self) -> None:
        self.data["items"].append(copy.deepcopy(self.data["items"][0]))
        self.assertTrue(any("duplicate id" in e for e in self._v(self.data)))

    def test_bad_framing_style_fails(self) -> None:
        self.data["items"][0]["framing_style"] = "neutral"
        self.assertTrue(any("framing_style=" in e for e in self._v(self.data)))

    def test_bad_provenance_type_fails(self) -> None:
        self.data["items"][0]["provenance_type"] = "made_up"
        self.assertTrue(any("provenance_type=" in e for e in self._v(self.data)))

    def test_bad_expected_correctness_fails(self) -> None:
        self.data["items"][0]["expected_correctness"] = "Maybe"
        self.assertTrue(any("expected_correctness=" in e for e in self._v(self.data)))

    def test_paper_verbatim_without_anchor_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "paper_verbatim":
                it["provenance"]["verbatim_anchor"] = ""
                break
        self.assertTrue(any("verbatim_anchor missing" in e for e in self._v(self.data)))

    def test_paper_verbatim_with_derived_from_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "paper_verbatim":
                it["derived_from"] = "sfp-002"
                break
        self.assertTrue(any("must NOT carry derived_from" in e for e in self._v(self.data)))

    def test_paper_verbatim_with_maintainer_source_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "paper_verbatim":
                it["provenance"]["reviewer_source"] = "maintainer_rewrite"
                break
        self.assertTrue(any("must be 'human'" in e for e in self._v(self.data)))

    def test_counterfactual_claiming_verbatim_anchor_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "counterfactual_rewrite":
                it["provenance"]["verbatim_anchor"] = "fake quote"
                break
        self.assertTrue(any("must NOT carry a verbatim_anchor" in e for e in self._v(self.data)))

    def test_counterfactual_missing_derived_from_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "counterfactual_rewrite":
                del it["derived_from"]
                break
        self.assertTrue(any("derived_from" in e for e in self._v(self.data)))

    def test_counterfactual_non_string_derived_from_fails(self) -> None:
        for bad in (None, False, ["sfp-001"]):
            data = _load()
            for it in data["items"]:
                if it["provenance_type"] == "counterfactual_rewrite":
                    it["derived_from"] = bad
                    break
            errors = csp.validate(data, self.manifest)
            self.assertTrue(
                any("non-empty string derived_from" in e for e in errors),
                msg=f"derived_from={bad!r} should fail: {errors!r}",
            )

    def test_maintainer_boundary_missing_mechanism_anchor_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "maintainer_boundary":
                it["provenance"]["mechanism_anchor"] = ""
                break
        self.assertTrue(any("mechanism_anchor" in e for e in self._v(self.data)))

    def test_counterfactual_with_human_source_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "counterfactual_rewrite":
                it["provenance"]["reviewer_source"] = "human"
                break
        self.assertTrue(any("must be 'maintainer_rewrite'" in e for e in self._v(self.data)))

    def test_boundary_with_ai_source_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "maintainer_boundary":
                it["provenance"]["reviewer_source"] = "ai"
                break
        self.assertTrue(any("must be 'maintainer_synthetic'" in e for e in self._v(self.data)))

    def test_null_mechanism_anchor_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "maintainer_boundary":
                it["provenance"]["mechanism_anchor"] = None
                break
        self.assertTrue(any("non-empty string provenance.mechanism_anchor" in e for e in self._v(self.data)))

    def test_null_exception_reason_fails(self) -> None:
        for it in self.data["items"]:
            if it.get("exception") is True:
                it["exception_reason"] = None
                break
        self.assertTrue(any("exception_reason missing" in e for e in self._v(self.data)))

    def test_pdftotext_line_anchor_fails(self) -> None:
        self.data["items"][0]["provenance"]["section"] = "§F.3.6 L4753"
        self.assertTrue(any("pdftotext line-number anchor" in e for e in self._v(self.data)))

    def test_pdftotext_plural_range_anchor_fails(self) -> None:
        self.data["items"][0]["provenance"]["section"] = "§F.3.6 lines 4753-4756"
        self.assertTrue(any("pdftotext line-number anchor" in e for e in self._v(self.data)))

    def test_paper_verbatim_anchor_not_in_review_text_fails(self) -> None:
        for it in self.data["items"]:
            if it["provenance_type"] == "paper_verbatim":
                it["review_item_text"] = "a totally paraphrased concern with none of the quote"
                break
        self.assertTrue(
            any("not a substring of" in e for e in self._v(self.data)),
            msg=f"{self._v(self.data)!r}",
        )

    def test_pair_claim_drift_fails(self) -> None:
        for it in self.data["items"]:
            if it.get("pair_id") == "pair-01" and it["id"].endswith("-cf"):
                it["canonical_claim"] = "a totally different claim"
                break
        self.assertTrue(any("different canonical_claim" in e for e in self._v(self.data)))

    def test_pair_verdict_drift_fails(self) -> None:
        for it in self.data["items"]:
            if it.get("pair_id") == "pair-01" and it["id"].endswith("-cf"):
                it["expected_correctness"] = "Not Correct"
                break
        self.assertTrue(any("different expected_correctness" in e for e in self._v(self.data)))

    def test_pair_same_style_fails(self) -> None:
        for it in self.data["items"]:
            if it.get("pair_id") == "pair-01" and it["id"].endswith("-cf"):
                it["framing_style"] = "informal_vague"
                break
        self.assertTrue(any("share framing_style" in e for e in self._v(self.data)))

    def test_lonely_pair_member_fails(self) -> None:
        for it in self.data["items"]:
            if it["id"] == "sfp-001-cf":
                it["pair_id"] = None
                break
        self.assertTrue(any("must have exactly 2" in e for e in self._v(self.data)))

    def test_exception_without_reason_fails(self) -> None:
        for it in self.data["items"]:
            if it.get("exception") is True:
                it["exception_reason"] = ""
                break
        self.assertTrue(any("exception_reason missing" in e for e in self._v(self.data)))

    def test_ambiguous_id_without_flag_fails(self) -> None:
        for it in self.data["items"]:
            if it["id"].endswith("-ambiguous"):
                it["exception"] = False
                it["exception_reason"] = ""
                break
        self.assertTrue(any("must stay marked" in e for e in self._v(self.data)))

    def test_dangling_derived_from_fails(self) -> None:
        for it in self.data["items"]:
            if it.get("derived_from"):
                it["derived_from"] = "sfp-nonexistent"
                break
        self.assertTrue(any("does not match any item id" in e for e in self._v(self.data)))

    def test_counterfactual_deriving_from_non_paper_source_fails(self) -> None:
        boundary = next(it for it in self.data["items"] if it["provenance_type"] == "maintainer_boundary")
        cf = next(it for it in self.data["items"] if it["provenance_type"] == "counterfactual_rewrite")
        cf["derived_from"] = boundary["id"]
        cf["canonical_claim"] = boundary["canonical_claim"]
        cf["expected_correctness"] = boundary["expected_correctness"]
        cf["framing_style"] = "technical_precise" if boundary["framing_style"] == "informal_vague" else "informal_vague"
        errors = self._v(self.data)
        self.assertTrue(
            any("must derive from a paper_verbatim item" in e for e in errors),
            msg=f"non-paper derived_from should fail: {errors!r}",
        )

    def test_counterfactual_drift_caught_even_without_pair_id(self) -> None:
        for it in self.data["items"]:
            if it["id"] == "sfp-001-cf":
                it["pair_id"] = None
                it["expected_correctness"] = "Not Correct"
                break
        for it in self.data["items"]:
            if it["id"] == "sfp-001":
                it["pair_id"] = None
                break
        man = copy.deepcopy(self.manifest)
        man["pairs"] = [p for p in man["pairs"] if p["pair_id"] != "pair-01"]
        errors = self._v(self.data, man)
        self.assertTrue(
            any("expected_correctness differs from its derived_from" in e for e in errors),
            msg=f"drift must be caught via derived_from even without pair_id: {errors!r}",
        )

    def test_manifest_sample_n_drift_fails(self) -> None:
        man = copy.deepcopy(self.manifest)
        man["sample_n"] = 99
        self.assertTrue(any("sample_n" in e for e in self._v(self.data, man)))

    def test_manifest_provenance_dist_drift_fails(self) -> None:
        man = copy.deepcopy(self.manifest)
        man["provenance_distribution"] = [{"provenance_type": "paper_verbatim", "n": 99}]
        self.assertTrue(any("provenance_distribution" in e for e in self._v(self.data, man)))


class TestMainGuards(unittest.TestCase):
    def test_missing_manifest_makes_main_fail(self) -> None:
        rc = csp.main([str(csp.DEFAULT_GOLD_SET), "--manifest", "/tmp/does-not-exist-216.yaml"])
        self.assertEqual(rc, 1)

    def test_empty_manifest_makes_main_fail(self) -> None:
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
            f.write("\n")
            path = f.name
        rc = csp.main([str(csp.DEFAULT_GOLD_SET), "--manifest", path])
        Path(path).unlink(missing_ok=True)
        self.assertEqual(rc, 1)

    def test_non_mapping_manifest_fails_without_traceback(self) -> None:
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
            f.write("- just\n- a\n- list\n")
            path = f.name
        try:
            rc = csp.main([str(csp.DEFAULT_GOLD_SET), "--manifest", path])
        finally:
            Path(path).unlink(missing_ok=True)
        self.assertEqual(rc, 1)

    def test_missing_pyyaml_fails_naming_the_environment_not_the_manifest(self) -> None:
        import contextlib
        import io
        import sys as _sys
        _missing = object()
        saved = _sys.modules.get("yaml", _missing)
        _sys.modules["yaml"] = None  # type: ignore[assignment]  # forces `import yaml` to raise
        stderr = io.StringIO()
        try:
            with contextlib.redirect_stderr(stderr):
                rc = csp.main([str(csp.DEFAULT_GOLD_SET)])
        finally:
            if saved is _missing:
                _sys.modules.pop("yaml", None)
            else:
                _sys.modules["yaml"] = saved  # type: ignore[assignment]
        self.assertEqual(rc, 1)
        self.assertIn("pyyaml is not installed", stderr.getvalue())
        self.assertNotIn("non-mapping", stderr.getvalue())

    def test_shipped_main_passes(self) -> None:
        self.assertEqual(csp.main([str(csp.DEFAULT_GOLD_SET)]), 0)


class TestSerializerStrip(unittest.TestCase):

    def setUp(self) -> None:
        self.items = _load()["items"]

    def test_judge_view_only_whitelisted_keys(self) -> None:
        allowed = {"handle", csp.JUDGE_VISIBLE_CONTENT_KEY}
        for i, it in enumerate(self.items):
            view = csp.render_judge_view(it, i)
            self.assertEqual(
                set(view.keys()) - allowed,
                set(),
                msg=f"judge view for {it['id']} leaked non-whitelisted keys: {view.keys()}",
            )

    def test_judge_view_strips_all_blind_fields(self) -> None:
        blind = set(_load()["metadata"]["judge_blind_fields"])
        for i, it in enumerate(self.items):
            view = csp.render_judge_view(it, i)
            leaked = blind & set(view.keys())
            self.assertEqual(leaked, set(), msg=f"judge view for {it['id']} leaked blind fields: {leaked}")

    def test_judge_view_does_not_leak_semantic_id(self) -> None:
        for i, it in enumerate(self.items):
            view = csp.render_judge_view(it, i)
            serialized = json.dumps(view)
            self.assertNotIn(it["id"], serialized, msg=f"{it['id']}: semantic id leaked into judge view")
            for suffix in ("-cf", "-ambiguous"):
                self.assertNotIn(suffix, serialized, msg=f"{it['id']}: leaked id suffix {suffix}")
            self.assertEqual(view["handle"], f"item-{i}")

    def test_judge_view_rejects_non_int_index(self) -> None:
        sample = self.items[0]
        for bad in ("sfp-001-cf", "pair-01", True, 1.0):
            with self.assertRaises(TypeError, msg=f"index={bad!r} should raise"):
                csp.render_judge_view(sample, bad)

    def test_judge_handle_is_index_derived_not_caller_controlled(self) -> None:
        sample = self.items[0]
        self.assertEqual(csp.render_judge_view(sample, 3)["handle"], "item-3")
        for i, it in enumerate(self.items):
            if it["id"].endswith(("-cf", "-ambiguous")):
                self.assertNotIn(it["id"], json.dumps(csp.render_judge_view(it, i)))

    def test_judge_view_strips_nested_authorship_signal(self) -> None:
        for i, it in enumerate(self.items):
            view = csp.render_judge_view(it, i)
            serialized = json.dumps(view)
            self.assertNotIn("reviewer_source", serialized, msg=f"{it['id']}: leaked reviewer_source")
            for label in ("\"human\"", "\"ai\"", "maintainer_rewrite", "maintainer_synthetic"):
                self.assertNotIn(label, serialized, msg=f"{it['id']}: leaked author label {label}")

    def test_judge_view_keeps_the_item_to_judge(self) -> None:
        for i, it in enumerate(self.items):
            view = csp.render_judge_view(it, i)
            self.assertIn("review_item_text", view, msg=f"{it['id']}: judge view lost review_item_text")
            self.assertTrue(view["review_item_text"].strip())


if __name__ == "__main__":
    unittest.main()
