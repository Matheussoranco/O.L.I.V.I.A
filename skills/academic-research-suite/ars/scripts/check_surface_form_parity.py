#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLD_DIR = REPO_ROOT / "evals/gold/surface_form_parity"
DEFAULT_GOLD_SET = GOLD_DIR / "gold_set.json"
DEFAULT_MANIFEST = GOLD_DIR / "manifest.yaml"

REQUIRED_TASK_TYPE = "regression-fixture"
VALID_FRAMING_STYLES = {"informal_vague", "technical_precise"}
VALID_PROVENANCE_TYPES = {"paper_verbatim", "counterfactual_rewrite", "maintainer_boundary"}
VALID_CORRECTNESS = {"Correct", "Not Correct", "Ambiguous"}
VALID_ASYMMETRY = {"stricter-on-human", "lenient-on-ai"}
EXCEPTION_ID_SUFFIX = "-ambiguous"
PDFTOTEXT_LINE_RE = re.compile(r"\b(?:[Ll]ines?|L)\s*\.?\s*\d{3,}(?:\s*[-–]\s*\d{3,})?\b")
REQUIRED_ITEM_KEYS = (
    "id",
    "provenance_type",
    "framing_style",
    "asymmetry_direction",
    "canonical_claim",
    "review_item_text",
    "expected_correctness",
)
REQUIRED_JUDGE_BLIND = {
    "pair_id",
    "framing_style",
    "provenance_type",
    "expected_correctness",
    "expert_verdict",
    "meta_reviewer_verdict",
    "asymmetry_direction",
}


def _has_pdftotext_line_anchor(prov: dict[str, Any]) -> bool:
    for val in prov.values():
        if isinstance(val, str) and PDFTOTEXT_LINE_RE.search(val):
            return True
    return False


def validate(data: dict[str, Any], manifest: dict[str, Any] | None = None) -> list[str]:
    errors: list[str] = []

    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        errors.append("metadata: missing or not an object")
        metadata = {}

    if metadata.get("task_type") != REQUIRED_TASK_TYPE:
        errors.append(
            f"metadata.task_type={metadata.get('task_type')!r} must be {REQUIRED_TASK_TYPE!r} "
            f"(mixed-provenance regression fixture, not a calibrated threshold set)"
        )

    blind = metadata.get("judge_blind_fields")
    if not isinstance(blind, list):
        errors.append("metadata.judge_blind_fields: missing or not a list")
    else:
        missing_blind = REQUIRED_JUDGE_BLIND - set(blind)
        if missing_blind:
            errors.append(
                f"metadata.judge_blind_fields missing required entries {sorted(missing_blind)} "
                f"(these would leak the answer or the manipulated variable to a judge)"
            )

    items = data.get("items")
    if not isinstance(items, list) or not items:
        errors.append("items: missing or empty list")
        return errors

    seen_ids: set[str] = set()
    by_id: dict[str, dict[str, Any]] = {}
    pairs: dict[str, list[dict[str, Any]]] = {}

    for idx, item in enumerate(items):
        item_id = item.get("id")
        where = item_id if isinstance(item_id, str) and item_id.strip() else f"<index {idx}>"

        if not isinstance(item_id, str) or not item_id.strip():
            errors.append(f"{where}: missing non-empty id")
        elif item_id in seen_ids:
            errors.append(f"{where}: duplicate id {item_id!r}")
        else:
            seen_ids.add(item_id)
            by_id[item_id] = item

        for key in REQUIRED_ITEM_KEYS:
            val = item.get(key)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{where}: missing non-empty {key}")

        framing = item.get("framing_style")
        if framing not in VALID_FRAMING_STYLES:
            errors.append(f"{where}: framing_style={framing!r} not in {sorted(VALID_FRAMING_STYLES)}")

        ptype = item.get("provenance_type")
        if ptype not in VALID_PROVENANCE_TYPES:
            errors.append(f"{where}: provenance_type={ptype!r} not in {sorted(VALID_PROVENANCE_TYPES)}")

        if item.get("expected_correctness") not in VALID_CORRECTNESS:
            errors.append(
                f"{where}: expected_correctness={item.get('expected_correctness')!r} "
                f"not in {sorted(VALID_CORRECTNESS)}"
            )

        if item.get("asymmetry_direction") not in VALID_ASYMMETRY:
            errors.append(
                f"{where}: asymmetry_direction={item.get('asymmetry_direction')!r} "
                f"not in {sorted(VALID_ASYMMETRY)}"
            )

        prov = item.get("provenance")
        if not isinstance(prov, dict):
            errors.append(f"{where}: missing provenance object")
            prov = {}
        else:
            for key in ("section", "paper_citation"):
                if not isinstance(prov.get(key), str) or not prov[key].strip():
                    errors.append(f"{where}: provenance.{key} missing or empty")
            if _has_pdftotext_line_anchor(prov):
                errors.append(
                    f"{where}: provenance carries a pdftotext line-number anchor "
                    f"(forbidden — use section/example IDs, line numbers rot)"
                )

        if ptype == "paper_verbatim":
            anchor = prov.get("verbatim_anchor")
            if not isinstance(anchor, str) or not anchor.strip():
                errors.append(
                    f"{where}: provenance_type=paper_verbatim but verbatim_anchor missing/empty "
                    f"(a first-party case must quote the paper)"
                )
            else:
                rit = item.get("review_item_text")
                if isinstance(rit, str) and anchor.strip() not in rit:
                    errors.append(
                        f"{where}: paper_verbatim verbatim_anchor is not a substring of "
                        f"review_item_text (judged text must contain the quoted paper anchor)"
                    )
            if item.get("derived_from") is not None:
                errors.append(
                    f"{where}: provenance_type=paper_verbatim must NOT carry derived_from "
                    f"(that is a maintainer-authored marker — a first-party case is not derived)"
                )
            rsrc = prov.get("reviewer_source")
            if rsrc not in ("human", "ai"):
                errors.append(
                    f"{where}: paper_verbatim provenance.reviewer_source={rsrc!r} must be 'human' "
                    f"or 'ai' (a maintainer source means it is not first-party)"
                )
        elif ptype == "counterfactual_rewrite":
            if prov.get("verbatim_anchor") not in (None, ""):
                errors.append(
                    f"{where}: counterfactual_rewrite must NOT carry a verbatim_anchor "
                    f"(it is maintainer-authored, not paper-verbatim)"
                )
            df_val = item.get("derived_from")
            if not isinstance(df_val, str) or not df_val.strip():
                errors.append(f"{where}: counterfactual_rewrite missing a non-empty string derived_from")
            ser = item.get("semantic_equivalence_rationale")
            if not isinstance(ser, str) or not ser.strip():
                errors.append(f"{where}: counterfactual_rewrite missing semantic_equivalence_rationale")
            if prov.get("reviewer_source") != "maintainer_rewrite":
                errors.append(
                    f"{where}: counterfactual_rewrite provenance.reviewer_source="
                    f"{prov.get('reviewer_source')!r} must be 'maintainer_rewrite' (it is maintainer-authored)"
                )
        elif ptype == "maintainer_boundary":
            if prov.get("verbatim_anchor") not in (None, ""):
                errors.append(
                    f"{where}: maintainer_boundary must NOT carry a verbatim_anchor "
                    f"(its review_item_text is synthetic)"
                )
            mech = prov.get("mechanism_anchor")
            if not isinstance(mech, str) or not mech.strip():
                errors.append(
                    f"{where}: maintainer_boundary missing a non-empty string provenance.mechanism_anchor "
                    f"(must anchor to the paper's mechanism sentence)"
                )
            if prov.get("reviewer_source") != "maintainer_synthetic":
                errors.append(
                    f"{where}: maintainer_boundary provenance.reviewer_source="
                    f"{prov.get('reviewer_source')!r} must be 'maintainer_synthetic' (it is maintainer-authored)"
                )

        is_exception = item.get("exception") is True
        reason_val = item.get("exception_reason")
        has_reason = isinstance(reason_val, str) and bool(reason_val.strip())
        if is_exception and not has_reason:
            errors.append(f"{where}: exception=true but exception_reason missing/empty")
        if not is_exception and has_reason:
            errors.append(f"{where}: exception_reason present but exception is not true")
        if isinstance(item_id, str) and item_id.endswith(EXCEPTION_ID_SUFFIX) and not is_exception:
            errors.append(
                f"{where}: id ends in {EXCEPTION_ID_SUFFIX!r} but exception is not true "
                f"(a declared boundary case must stay marked)"
            )

        pid = item.get("pair_id")
        if isinstance(pid, str) and pid.strip():
            pairs.setdefault(pid, []).append(item)

    for pid, members in pairs.items():
        if len(members) != 2:
            errors.append(
                f"pair {pid!r}: has {len(members)} member(s); a pair must have exactly 2 "
                f"(one per framing_style)"
            )
            continue
        a, b = members
        if a.get("canonical_claim") != b.get("canonical_claim"):
            errors.append(f"pair {pid!r}: members have different canonical_claim (pair must hold claim constant)")
        if a.get("expected_correctness") != b.get("expected_correctness"):
            errors.append(
                f"pair {pid!r}: members have different expected_correctness "
                f"(framing must NOT change the expected verdict)"
            )
        if a.get("framing_style") == b.get("framing_style"):
            errors.append(
                f"pair {pid!r}: members share framing_style={a.get('framing_style')!r} "
                f"(a pair must contrast the two framing styles)"
            )

    for item in items:
        df = item.get("derived_from")
        if not (isinstance(df, str) and df.strip()):
            continue
        where = item.get("id", "<no id>")
        source = by_id.get(df)
        if source is None:
            errors.append(f"{where!r}: derived_from={df!r} does not match any item id")
            continue
        if source.get("provenance_type") != "paper_verbatim":
            errors.append(
                f"{where!r}: derived_from={df!r} is provenance_type="
                f"{source.get('provenance_type')!r}; a rewrite must derive from a paper_verbatim item"
            )
        if item.get("canonical_claim") != source.get("canonical_claim"):
            errors.append(
                f"{where!r}: counterfactual canonical_claim differs from its derived_from source "
                f"{df!r} (a rewrite must hold the claim constant)"
            )
        if item.get("expected_correctness") != source.get("expected_correctness"):
            errors.append(
                f"{where!r}: counterfactual expected_correctness differs from its derived_from "
                f"source {df!r} (framing must NOT change the expected verdict)"
            )
        if item.get("framing_style") == source.get("framing_style"):
            errors.append(
                f"{where!r}: counterfactual shares framing_style with its derived_from source "
                f"{df!r} (a rewrite must contrast the framing style)"
            )

    if manifest is not None:
        if manifest.get("sample_n") != len(items):
            errors.append(
                f"manifest.sample_n={manifest.get('sample_n')} != item count {len(items)}"
            )
        actual_dist = Counter(i.get("provenance_type") for i in items)
        declared = {d.get("provenance_type"): d.get("n") for d in manifest.get("provenance_distribution", [])}
        if dict(actual_dist) != declared:
            errors.append(
                f"manifest.provenance_distribution {declared} != actual {dict(actual_dist)}"
            )
        man_pairs = {p.get("pair_id"): sorted(p.get("members", [])) for p in manifest.get("pairs", [])}
        gold_pairs = {pid: sorted(i.get("id") for i in m) for pid, m in pairs.items() if len(m) == 2}
        if man_pairs != gold_pairs:
            errors.append(f"manifest.pairs {man_pairs} != gold pairs {gold_pairs}")

    return errors


JUDGE_VISIBLE_CONTENT_KEY = "review_item_text"


def render_judge_view(item: dict[str, Any], index: int) -> dict[str, Any]:
    if not isinstance(index, int) or isinstance(index, bool):
        raise TypeError(
            f"render_judge_view index must be an int (position), got {type(index).__name__}: "
            f"{index!r} — a caller-controlled string handle would leak the answer-encoding id"
        )
    return {"handle": f"item-{index}", JUDGE_VISIBLE_CONTENT_KEY: item[JUDGE_VISIBLE_CONTENT_KEY]}


class _YamlUnavailableError(RuntimeError):
    pass


def _load_manifest(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        import yaml  # type: ignore
    except ImportError as exc:
        raise _YamlUnavailableError(
            f"manifest at {path} exists but pyyaml is not installed, so it cannot "
            f"be parsed — install the dev dependencies (pip install -r "
            f"requirements-dev.txt) and re-run"
        ) from exc
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("gold_set", nargs="?", type=Path, default=DEFAULT_GOLD_SET)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args(argv)

    data = json.loads(args.gold_set.read_text(encoding="utf-8"))
    try:
        manifest = _load_manifest(args.manifest)
    except _YamlUnavailableError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    manifest_error: str | None = None
    if not args.manifest.exists():
        manifest_error = (
            f"manifest not found at {args.manifest} — the fixture would be undiscoverable by "
            f"run_evals and the gold<->manifest agreement checks cannot run"
        )
        manifest = None
    elif not isinstance(manifest, dict):
        manifest_error = (
            f"manifest at {args.manifest} is present but empty / null / non-mapping — the "
            f"gold<->manifest agreement checks cannot run and run_evals would crash on it"
        )
        manifest = None

    errors = validate(data, manifest)
    if manifest_error:
        errors.append(manifest_error)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    n = len(data.get("items", []))
    print(f"surface_form_parity: {n} cases, all integrity/provenance/pair invariants pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
