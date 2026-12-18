#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import jsonschema

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "shared" / "sprint_contract.schema.json"
ROLE_SETS = {
    "reviewer_full": frozenset({"eic", "methodology", "domain", "perspective", "da"}),
    "reviewer_methodology_focus": frozenset({"eic", "methodology"}),
}
_FATAL_PRIORITY_RE = re.compile(
    r"^any (?P<priority>[a-z]+) dimension has a fatal block$")
_FATAL_DIM_RE = re.compile(r"^(?P<dim>D\d+) has a fatal block$")


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def validate(contract: dict) -> list[str]:
    schema = load_schema()
    validator = jsonschema.Draft202012Validator(
        schema,
        format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER,
    )
    return [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(contract)]


def check_structural_invariants(contract: dict) -> list[str]:
    errors: list[str] = []

    dims = contract.get("acceptance_dimensions", [])
    ids = [d.get("id") for d in dims if d.get("id") is not None]
    names = [d.get("name") for d in dims if d.get("name") is not None]
    for dup_id in sorted({x for x in ids if ids.count(x) > 1}):
        errors.append(
            f"duplicate acceptance_dimensions id '{dup_id}'; "
            "downstream aggregation assumes unique ids"
        )
    for dup_name in sorted({x for x in names if names.count(x) > 1}):
        errors.append(
            f"duplicate acceptance_dimensions name '{dup_name}'; "
            "downstream lint assumes unique names"
        )

    conds = contract.get("failure_conditions", [])
    cids = [c.get("condition_id") for c in conds if c.get("condition_id") is not None]
    for dup_cid in sorted({x for x in cids if cids.count(x) > 1}):
        errors.append(
            f"duplicate failure_conditions condition_id '{dup_cid}'; "
            "precedence resolution assumes unique condition_ids"
        )

    mode = contract.get("mode", "")
    reviewer_mode = mode.startswith("reviewer_")
    role_set = ROLE_SETS.get(mode)
    if reviewer_mode and role_set is None:
        errors.append(
            f"reviewer mode '{mode}' has no published ROLE_SETS mapping"
        )
    if reviewer_mode and role_set is not None:
        covered_roles: set[str] = set()
        priorities = {d.get("id"): d.get("priority") for d in dims}
        for dim in dims:
            did = dim.get("id")
            eligible = set(dim.get("eligible_roles", []))
            owner = dim.get("owner_role")
            if owner not in eligible:
                errors.append(
                    f"{did}: owner_role '{owner}' must be in eligible_roles"
                )
            outside = eligible - role_set
            if outside:
                errors.append(
                    f"{did}: eligible_roles {sorted(outside)} are outside "
                    f"ROLE_SETS[{mode}]"
                )
            covered_roles.update(eligible)
        missing_roles = role_set - covered_roles
        if missing_roles:
            errors.append(
                f"ROLE_SETS[{mode}] roles with no eligible dimension: "
                f"{sorted(missing_roles)}"
            )

        for cond in conds:
            expr = cond.get("expression", "")
            cid = cond.get("condition_id")
            for atom in expr.split(" AND "):
                if match := _FATAL_PRIORITY_RE.fullmatch(atom):
                    if match.group("priority") != "mandatory":
                        errors.append(
                            f"{cid}: fatal atom priority must be mandatory"
                        )
                elif match := _FATAL_DIM_RE.fullmatch(atom):
                    did = match.group("dim")
                    if priorities.get(did) != "mandatory":
                        errors.append(
                            f"{cid}: fatal atom dimension {did} must be mandatory"
                        )
    elif not reviewer_mode:
        for dim in dims:
            leaked = [field for field in ("eligible_roles", "owner_role")
                      if field in dim]
            if leaked:
                errors.append(
                    f"{dim.get('id')}: reviewer-only fields {leaked} are "
                    f"forbidden for mode={mode}"
                )

    return errors


_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")

_DIM_REF_RE = re.compile(r"\bD\d+\b")

EXPECTED_PANEL_SIZE = {"reviewer_full": 5, "reviewer_methodology_focus": 2}


def _parse_version(v: str | None) -> tuple[int, int, int] | None:
    if not v:
        return None
    m = _VERSION_RE.match(v)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def warn_suspicious(contract: dict, ars_current_version: str | None) -> list[str]:
    warnings: list[str] = []

    bv = _parse_version(contract.get("baseline_version"))
    cv = _parse_version(ars_current_version)
    if bv and cv:
        bv_major, bv_minor, _ = bv
        cv_major, cv_minor, _ = cv
        if bv_major == cv_major and (cv_minor - bv_minor) > 2:
            warnings.append(
                f"SC-1 WARNING: contract baseline v{bv_major}.{bv_minor}.* lags "
                f"current ARS v{cv_major}.{cv_minor}.* by {cv_minor - bv_minor} minor; "
                "retirement candidate"
            )
        elif bv_major != cv_major:
            warnings.append(
                f"SC-1 WARNING: contract baseline major v{bv_major} differs from "
                f"current ARS v{cv_major}; retirement candidate"
            )

    dims = contract.get("acceptance_dimensions", [])
    if len(dims) == 1:
        warnings.append(
            "SC-2 WARNING: contract has only 1 acceptance dimension; "
            "consider whether this mode needs sprint contract at all"
        )

    if dims and not any(d.get("priority") == "mandatory" for d in dims):
        warnings.append(
            f"SC-3 WARNING: 0 of {len(dims)} acceptance dimensions are mandatory; "
            "failure_conditions referencing 'mandatory' will be vacuous"
        )

    dim_ids = {d.get("id") for d in dims if d.get("id") is not None}
    for fc in contract.get("failure_conditions", []):
        expr = fc.get("expression", "")
        for tok in _DIM_REF_RE.findall(expr):
            if tok not in dim_ids:
                warnings.append(
                    f"SC-4 WARNING: failure condition {fc.get('condition_id')} "
                    f"references {tok} which is not in acceptance_dimensions"
                )

    mode = contract.get("mode", "")
    mp = contract.get("measurement_procedure", {})
    if mode.startswith("reviewer_"):
        outputs = mp.get("reviewer_must_output_before_paper", [])
        required_outputs = {"contract_paraphrase", "scoring_plan"}
        missing = required_outputs - set(outputs)
        if missing:
            warnings.append(
                f"SC-5 WARNING: hard-gate protocol requires both 'contract_paraphrase' "
                f"and 'scoring_plan' in reviewer_must_output_before_paper; missing: {sorted(missing)}"
            )

    by_sev: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for fc in contract.get("failure_conditions", []):
        sev = fc.get("severity")
        if sev is not None:
            by_sev[sev].append((fc.get("condition_id"), fc.get("action")))
    for sev, pairs in by_sev.items():
        actions = {a for _, a in pairs}
        if len(pairs) > 1 and len(actions) > 1:
            ids = ", ".join(p[0] for p in pairs)
            warnings.append(
                f"SC-7 WARNING: {ids} share severity={sev} but map to different actions; "
                "precedence tie-breaking falls back to ordinal position"
            )

    if mode.startswith("reviewer_"):
        pmd = mp.get("paraphrase_minimum_dimensions")
        pmd_source = "measurement_procedure.paraphrase_minimum_dimensions"
        phase_label = "Phase 1"
    elif mode == "writer_full":
        pmd = (contract.get("pre_commitment_artifacts", {})
               .get("acceptance_criteria_paraphrase", {})
               .get("minimum_dimensions"))
        pmd_source = "pre_commitment_artifacts.acceptance_criteria_paraphrase.minimum_dimensions"
        phase_label = "Phase 4a"
    elif mode == "evaluator_full":
        pmd = contract.get("disagreement_handling", {}).get("paraphrase_minimum_dimensions")
        pmd_source = "disagreement_handling.paraphrase_minimum_dimensions"
        phase_label = "Phase 6a"
    else:
        pmd = None
        pmd_source = None
        phase_label = None
    if isinstance(pmd, int) and pmd > len(dims):
        warnings.append(
            f"SC-9 WARNING: {pmd_source}={pmd} exceeds dimension "
            f"count {len(dims)}; {phase_label} lint will always fail"
        )

    referenced: set[str] = set()
    for fc in contract.get("failure_conditions", []):
        referenced.update(_DIM_REF_RE.findall(fc.get("expression", "")))
    priority_keywords = {"mandatory": "mandatory", "high": "high-priority"}
    for d in dims:
        did = d.get("id")
        prio = d.get("priority")
        if prio not in ("mandatory", "high"):
            continue
        if did in referenced:
            continue
        pkw = priority_keywords[prio]
        priority_covered = any(
            pkw in fc.get("expression", "").lower()
            for fc in contract.get("failure_conditions", [])
        )
        if priority_covered:
            continue
        warnings.append(
            f"SC-10 WARNING: {prio} dimension {did} has no "
            "failure_condition referencing it (directly or via its priority); "
            "its score cannot influence the editorial decision"
        )

    if mode.startswith("reviewer_"):
        ps = contract.get("panel_size")
        if ps == 1:
            warnings.append(
                "SC-11 WARNING: panel_size=1 means no cross-reviewer aggregation; "
                "'any'/'all' collapse to the bare predicate and 'majority' "
                "never fires (protocol §8)"
            )
        if mode in EXPECTED_PANEL_SIZE and ps != EXPECTED_PANEL_SIZE[mode]:
            warnings.append(
                f"SC-11 WARNING: panel_size={ps} inconsistent with mode={mode}; "
                f"expected {EXPECTED_PANEL_SIZE[mode]}"
            )

        for dim in dims:
            if (dim.get("priority") == "mandatory"
                    and len(dim.get("eligible_roles", [])) == 1):
                warnings.append(
                    f"SC-12 WARNING: mandatory dimension {dim.get('id')} has "
                    "one eligible role (single-judge mandatory gate)"
                )

    return warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", type=Path, help="Path to the sprint contract JSON")
    parser.add_argument("--ars-version", type=str, default=None,
                        help="Current ARS version (e.g. v3.6.2) for SC-1 baseline lag check")
    args = parser.parse_args()

    try:
        contract = json.loads(args.contract.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"ERROR: failed to load {args.contract}: {exc}", file=sys.stderr)
        return 1

    errors = validate(contract)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        print(
            f"\n{len(errors)} schema violation(s). "
            "See shared/sprint_contract.schema.json for field definitions.",
            file=sys.stderr,
        )
        return 1

    struct_errors = check_structural_invariants(contract)
    if struct_errors:
        for e in struct_errors:
            print(f"ERROR: {e}", file=sys.stderr)
        print(
            f"\n{len(struct_errors)} structural invariant violation(s).",
            file=sys.stderr,
        )
        return 1

    for w in warn_suspicious(contract, args.ars_version):
        print(w, file=sys.stderr)

    print(f"OK: {args.contract} is a valid sprint_contract (Schema 13.2)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
