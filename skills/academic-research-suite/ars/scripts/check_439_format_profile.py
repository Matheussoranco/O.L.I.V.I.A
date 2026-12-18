#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from _skill_lint import check_section_literals  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = ROOT / "shared" / "contracts" / "submission" / "format_profile.schema.json"
EXAMPLE = ROOT / "shared" / "contracts" / "submission" / "format_profile.example.yaml"
FORMATTER = ROOT / "academic-paper" / "agents" / "formatter_agent.md"
INTAKE = ROOT / "academic-paper" / "agents" / "intake_agent.md"
POSITIONING = ROOT / "POSITIONING.md"
FMT_HEADING = "## Format Profile (#439) — declared layout, NOT-DECLARED → current default"

CUT_ROOT_FIELDS = ("profile_name", "heading_font")
CUT_CAPTION_FIELDS = ("bold",)
PROVENANCE_MARKERS = ("declared_by", "_inferred", "_provenance", "_source")


def check_schema_valid(schema: dict) -> list[str]:
    errors: list[str] = []
    try:
        Draft202012Validator.check_schema(schema)
    except Exception as exc:  # noqa: BLE001 - surface any schema-meta failure
        errors.append(f"format_profile schema is not a valid Draft 2020-12 schema: {exc}")
    if schema.get("additionalProperties") is not False:
        errors.append("format_profile root must set additionalProperties:false")
    if schema.get("type") != "object":
        errors.append("format_profile root type must be 'object'")
    return errors


def check_fixed_pt_conditional(schema: dict) -> list[str]:
    errors: list[str] = []
    validator = Draft202012Validator(schema)

    def valid(inst: dict) -> bool:
        return not list(validator.iter_errors(inst))

    if not valid({"line_spacing": {"mode": "fixed_pt", "fixed_pt": 20}}):
        errors.append("line_spacing fixed_pt+fixed_pt should be VALID but is rejected")
    if not valid({"line_spacing": {"mode": "double"}}):
        errors.append("line_spacing double (no fixed_pt) should be VALID but is rejected")
    if valid({"line_spacing": {"mode": "double", "fixed_pt": 20}}):
        errors.append("line_spacing double WITH fixed_pt must be INVALID (fixed_pt only with mode==fixed_pt)")
    if valid({"line_spacing": {"mode": "fixed_pt"}}):
        errors.append("line_spacing fixed_pt WITHOUT fixed_pt must be INVALID (fixed_pt required when mode==fixed_pt)")
    if valid({"line_spacing": {"fixed_pt": 20}}):
        errors.append("line_spacing WITHOUT mode must be INVALID (mode is required) — guards against dropping required:[mode]")
    return errors


def _all_property_names(schema: dict) -> set[str]:
    names: set[str] = set()
    props = schema.get("properties")
    if isinstance(props, dict):
        for name, subschema in props.items():
            names.add(name)
            if isinstance(subschema, dict):
                names |= _all_property_names(subschema)
    for branch in schema.get("allOf", []):
        if isinstance(branch, dict):
            names |= _all_property_names(branch)
    for key in ("if", "then", "else"):
        branch = schema.get(key)
        if isinstance(branch, dict):
            names |= _all_property_names(branch)
    return names


def check_no_provenance(schema: dict) -> list[str]:
    errors: list[str] = []
    for name in _all_property_names(schema):
        for marker in PROVENANCE_MARKERS:
            if name.endswith(marker):
                errors.append(
                    f"format_profile must NOT carry provenance machinery (field '{name}' "
                    f"matches '{marker}') — declared-only is downgraded to documentation, "
                    f"not an apparatus (design §3)"
                )
                break
    return errors


def check_cut_fields_stay_cut(schema: dict) -> list[str]:
    errors: list[str] = []
    props = schema.get("properties", {})
    for field in CUT_ROOT_FIELDS:
        if field in props:
            errors.append(f"cut field '{field}' reappeared at root (design §4 — no concrete use case)")
    caption_props = props.get("caption", {}).get("properties", {})
    for field in CUT_CAPTION_FIELDS:
        if field in caption_props:
            errors.append(f"cut field 'caption.{field}' reappeared (design §4 — no #436 requirement)")
    return errors


def check_example_fixture(schema: dict) -> list[str]:
    if not EXAMPLE.exists():
        return [f"format_profile example fixture not found at {EXAMPLE} (design §6/§8)"]
    try:
        example = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return [f"format_profile example fixture is not valid YAML: {exc}"]
    schema_errors = list(Draft202012Validator(schema).iter_errors(example))
    return [
        f"format_profile example fixture violates the schema: {e.message}"
        for e in schema_errors
    ]


def check_formatter_wiring(text: str) -> list[str]:
    return check_section_literals(6, text, FMT_HEADING, "formatter format-profile", {
        "byte-equivalence guard (skip when no row)": "skip this entire section",
        "fail-closed before formatting": "fail closed BEFORE formatting",
        "no-inference rule": "Never infer a missing layout field",
        "venue precedence": "venue compliance wins",
        "best-effort per target": "best-effort per output target",
    })


STEP5_HEADING = "### Step 5: Output Format"
PCR_HEADING_RE = re.compile(r"^## Paper Configuration Record\s*$", re.MULTILINE)
PCR_FORMAT_ROW_RE = re.compile(r"^\|\s*\*\*Format Profile\*\*\s*\|", re.MULTILINE)


def _h2_block(text: str, heading_re: "re.Pattern[str]") -> str | None:
    m = heading_re.search(text)
    if m is None:
        return None
    nxt = re.compile(r"^## \S", re.MULTILINE).search(text, m.end())
    return text[m.start() : nxt.start()] if nxt else text[m.start():]


def _step_block(text: str, heading: str) -> str | None:
    start = text.find(heading)
    if start < 0:
        return None
    level = heading.split(" ")[0]
    pattern = re.compile(rf"^#{{2,{len(level)}}}\s", re.MULTILINE)
    m = pattern.search(text, start + len(heading))
    return text[start : m.start()] if m else text[start:]


def check_intake_wiring(text: str) -> list[str]:
    errors: list[str] = []
    step5 = _step_block(text, STEP5_HEADING)
    if step5 is None or "Format-profile follow-up (#439" not in step5:
        errors.append("intake_agent.md missing the #439 Format-profile follow-up under Step 5")
        return errors
    if "no PCR `Format Profile` row at all" not in step5:
        errors.append(
            "Step 5 follow-up must state a declined run writes NO PCR Format Profile row "
            "(Invariant 7 byte-equivalence — an explicit `absent` would perturb)"
        )
    pcr_block = _h2_block(text, PCR_HEADING_RE)
    if pcr_block is None or not PCR_FORMAT_ROW_RE.search(pcr_block):
        errors.append("production PCR block must carry a structural `| **Format Profile** |` row")
    elif "ROW OMITTED ENTIRELY" not in pcr_block:
        errors.append("PCR Format Profile row must document that it is omitted when declined")
    return errors


def check_positioning_boundary(text: str) -> list[str]:
    errors: list[str] = []
    if "format-profile content" not in text.lower():
        errors.append("POSITIONING.md missing the #439 institutional/journal format-profile boundary note")
        return errors
    if "Review criterion:" not in text or "out-of-tree" not in text:
        errors.append("POSITIONING.md #439 boundary must keep its Review criterion + out-of-tree rule")
    return errors


def main() -> int:
    if not SCHEMA.exists():
        print(f"FAIL: schema not found at {SCHEMA}", file=sys.stderr)
        return 1
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    errors: list[str] = []
    errors += check_schema_valid(schema)
    errors += check_fixed_pt_conditional(schema)
    errors += check_no_provenance(schema)
    errors += check_cut_fields_stay_cut(schema)
    errors += check_example_fixture(schema)
    errors += check_formatter_wiring(FORMATTER.read_text(encoding="utf-8"))
    errors += check_intake_wiring(INTAKE.read_text(encoding="utf-8"))
    errors += check_positioning_boundary(POSITIONING.read_text(encoding="utf-8"))

    if errors:
        print("#439 format_profile lint FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("#439 format_profile lint passed (8 invariants).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
