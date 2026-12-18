from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _claim_audit_constants import (  # noqa: E402
    DRIFT_RULE_VERSION,
    INV6_RATIONALE_PREFIX,
    JUDGE_PROMPT_SHA256,
    RE_NC_CONSTRAINT,
    SAMPLING_STRATEGY,
    SENTINEL_MANIFEST_ID,
    UAF_RULE_VERSION,
    UNCITED_RULE_VERSION,
    is_emittable_partial_breakdown,
)

_UNSUPPORTED_NON_CONSTRAINT_DEFECTS = {
    "source_description",
    "metadata",
    "citation_anchor",
    "synthesis_overclaim",
}

_AMBIGUOUS_DEFECTS = {"source_description", "citation_anchor", "synthesis_overclaim", None}




def _stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _hash_text(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


_RATIONALE_MAX_LEN = 2000
_RATIONALE_TRUNC_MARK = "…[truncated]"
_WIDEST_FAULT_PREFIX = "retrieval_network_error: "

PDF_READ_INTEGRITY_TAG = "[pdf_read_integrity_unverified]"


def _tag_pdf_read_integrity(entry: dict[str, Any]) -> None:
    rationale = entry.get("rationale") or ""
    if PDF_READ_INTEGRITY_TAG in rationale:
        return
    if rationale:
        clamped = _clamp_to_rationale_budget(
            rationale, reserved=len(PDF_READ_INTEGRITY_TAG) + 1
        )
        entry["rationale"] = f"{clamped} {PDF_READ_INTEGRITY_TAG}"
    else:
        entry["rationale"] = PDF_READ_INTEGRITY_TAG


def _clamp_to_rationale_budget(text: str, *, reserved: int) -> str:
    budget = _RATIONALE_MAX_LEN - reserved
    if len(text) <= budget:
        return text
    keep = budget - len(_RATIONALE_TRUNC_MARK)
    return text[:keep] + _RATIONALE_TRUNC_MARK


def _bounded_failure_detail(message: str) -> str:
    return _clamp_to_rationale_budget(message, reserved=len(_WIDEST_FAULT_PREFIX))


def _bounded_judge_rationale(rationale: Any) -> str:
    if not isinstance(rationale, str):
        return ""
    return _clamp_to_rationale_budget(rationale, reserved=0)


def _active_constraints_for_claim(
    *,
    scoped_manifest_id: str,
    claim_id: str,
    claim_by_mc_id: dict[tuple[str, str], dict[str, Any]],
    mncs_by_manifest_id: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    constraints: list[dict[str, Any]] = []
    for mnc in mncs_by_manifest_id.get(scoped_manifest_id, []):
        constraints.append({"constraint_id": mnc["constraint_id"], "rule": mnc["rule"], "scope": "MNC"})
    claim = claim_by_mc_id.get((scoped_manifest_id, claim_id))
    if claim is not None:
        for nc in claim.get("negative_constraints", []) or []:
            constraints.append(
                {"constraint_id": nc["constraint_id"], "rule": nc["rule"], "scope": "NC"}
            )
    constraints.sort(key=lambda c: c["constraint_id"])
    return constraints


def _cache_key(
    *,
    claim_text: str,
    ref_slug: str,
    anchor_kind: str,
    anchor_value: str,
    retrieved_excerpt: str | None,
    active_constraints: list[dict[str, Any]],
    judge_model: str,
    prompt_version: str,
) -> str:
    payload = {
        "claim_text_hash": _hash_text(claim_text),
        "ref_slug": ref_slug,
        "anchor_kind": anchor_kind,
        "anchor_value_hash": _hash_text(anchor_value),
        "retrieved_excerpt_hash": _hash_text(retrieved_excerpt),
        "active_constraints_hash": _hash_text(
            _stable_json([{"constraint_id": c["constraint_id"], "rule": c["rule"]} for c in active_constraints])
        ),
        "judge_model": judge_model,
        "prompt_version": prompt_version,
    }
    return hashlib.sha256(_stable_json(payload).encode("utf-8")).hexdigest()



_CITED_PATH_JUDGMENTS: frozenset[str] = frozenset(
    {"SUPPORTED", "UNSUPPORTED", "AMBIGUOUS", "PARTIAL", "VIOLATED"}
)
_UNCITED_PATH_JUDGMENTS: frozenset[str] = frozenset({"VIOLATED", "NOT_VIOLATED"})


class _AuditInvocationError(Exception):

    def __init__(self, fault_class: str, detail: str) -> None:
        detail = _bounded_failure_detail(detail)
        super().__init__(f"{fault_class}: {detail}")
        self.fault_class = fault_class
        self.detail = detail


class JudgeInvocationError(_AuditInvocationError):
    pass


class RetrievalInvocationError(_AuditInvocationError):
    pass


def _validate_judge_dict(
    result: Any,
    *,
    allowed_judgments: frozenset[str],
    active_constraint_ids: frozenset[str],
    source: str = "judge_fn",
) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise JudgeInvocationError(
            "judge_parse_error",
            f"{source} returned {type(result).__name__}, expected dict",
        )
    if "judgment" not in result or "rationale" not in result:
        raise JudgeInvocationError(
            "judge_parse_error",
            f"{source} returned dict missing required key(s); got keys={sorted(result)}",
        )
    judgment = result.get("judgment")
    if not isinstance(judgment, str):
        raise JudgeInvocationError(
            "judge_parse_error",
            f"{source} returned non-string judgment={judgment!r} (type={type(judgment).__name__}); expected one of {sorted(allowed_judgments)}",
        )
    if judgment not in allowed_judgments:
        raise JudgeInvocationError(
            "judge_parse_error",
            f"{source} returned judgment={judgment!r}; expected one of {sorted(allowed_judgments)} on this path",
        )
    if judgment == "VIOLATED":
        vcid = result.get("violated_constraint_id")
        if not isinstance(vcid, str) or not vcid.strip():
            raise JudgeInvocationError(
                "judge_parse_error",
                f"{source} returned VIOLATED without a valid violated_constraint_id (got {vcid!r}); INV-7 requires non-null id",
            )
        if vcid not in active_constraint_ids:
            raise JudgeInvocationError(
                "judge_parse_error",
                f"{source} returned VIOLATED with violated_constraint_id={vcid!r} outside the active constraint set {sorted(active_constraint_ids)}; rejecting hallucinated id (Step 13 R3 codex P2 #1)",
            )
    if judgment == "PARTIAL":
        if not is_emittable_partial_breakdown(result.get("sub_claim_breakdown")):
            raise JudgeInvocationError(
                "judge_parse_error",
                f"{source} returned PARTIAL without an emittable true-partial sub_claim_breakdown "
                f"(>=2 schema-shaped items, >=1 SUPPORTED AND >=1 non-SUPPORTED, each with a "
                f"non-empty sub_claim_text); got {result.get('sub_claim_breakdown')!r}",
            )
    return result


def _invoke_judge(
    judge_fn: Callable[..., dict[str, Any]],
    *,
    allowed_judgments: frozenset[str],
    active_constraint_ids: frozenset[str],
    **call_kwargs: Any,
) -> dict[str, Any]:
    try:
        result = judge_fn(**call_kwargs)
    except TimeoutError as exc:
        raise JudgeInvocationError("judge_timeout", str(exc) or "judge timed out") from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise JudgeInvocationError("judge_parse_error", str(exc) or "judge returned malformed payload") from exc
    except Exception as exc:  # noqa: BLE001 — translation boundary; the source class is captured
        raise JudgeInvocationError("judge_api_error", f"{type(exc).__name__}: {exc}") from exc

    return _validate_judge_dict(
        result,
        allowed_judgments=allowed_judgments,
        active_constraint_ids=active_constraint_ids,
        source="judge_fn",
    )


def _invoke_retrieve(
    retrieve_fn: Callable[[dict[str, Any]], dict[str, Any]],
    citation: dict[str, Any],
) -> dict[str, Any]:
    try:
        result = retrieve_fn(citation)
    except TimeoutError as exc:
        raise RetrievalInvocationError("retrieval_timeout", str(exc) or "retrieve_fn timed out") from exc
    except (ConnectionError, OSError) as exc:
        raise RetrievalInvocationError(
            "retrieval_network_error",
            f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__,
        ) from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise RetrievalInvocationError(
            "retrieval_api_error",
            str(exc) or "retrieve_fn returned malformed payload",
        ) from exc
    except Exception as exc:  # noqa: BLE001 — translation boundary
        raise RetrievalInvocationError("retrieval_api_error", f"{type(exc).__name__}: {exc}") from exc

    if not isinstance(result, dict):
        raise RetrievalInvocationError(
            "retrieval_api_error",
            f"retrieve_fn returned {type(result).__name__}, expected dict",
        )
    method = result.get("ref_retrieval_method")
    if method is None:
        raise RetrievalInvocationError(
            "retrieval_api_error",
            f"retrieve_fn return missing ref_retrieval_method; got keys={sorted(result)}",
        )
    if not isinstance(method, str):
        raise RetrievalInvocationError(
            "retrieval_api_error",
            f"retrieve_fn returned non-string ref_retrieval_method={method!r} (type={type(method).__name__})",
        )
    if method not in {"api", "manual_pdf", "failed", "not_found", "audit_tool_failure"}:
        raise RetrievalInvocationError(
            "retrieval_api_error",
            f"retrieve_fn returned unknown ref_retrieval_method={method!r}",
        )
    if method in {"api", "manual_pdf"}:
        excerpt = result.get("retrieved_excerpt")
        if not isinstance(excerpt, str) or not excerpt.strip():
            raise RetrievalInvocationError(
                "retrieval_api_error",
                f"retrieve_fn returned ref_retrieval_method={method!r} with empty/missing retrieved_excerpt; successful retrievals must carry source text",
            )
    return result




def _anchorless_entry(citation: dict[str, Any], *, audit_run_id: str, now_iso: str, judge_model: str) -> dict[str, Any]:
    return {
        "claim_id": citation["claim_id"],
        "scoped_manifest_id": citation.get("scoped_manifest_id", SENTINEL_MANIFEST_ID),
        "claim_text": citation["claim_text"],
        "ref_slug": citation["ref_slug"],
        "anchor_kind": "none",
        "anchor_value": "",
        "judgment": "RETRIEVAL_FAILED",
        "audit_status": "inconclusive",
        "defect_stage": "not_applicable",
        "rationale": (
            f"{INV6_RATIONALE_PREFIX}: cited claim {citation['claim_id']} carries anchor=none; "
            "v3.7.3 finalizer should have gate-refused upstream — defense-in-depth row."
        ),
        "judge_model": judge_model,
        "judge_run_at": now_iso,
        "ref_retrieval_method": "not_attempted",
        "upstream_owner_agent": citation.get("upstream_owner_agent"),
        "audit_run_id": audit_run_id,
    }


def _retrieval_failure_entry(
    citation: dict[str, Any],
    *,
    method: str,
    audit_run_id: str,
    now_iso: str,
    judge_model: str,
    fault_class: str | None = None,
) -> dict[str, Any]:
    if method == "failed":
        entry = {
            "judgment": "RETRIEVAL_FAILED",
            "audit_status": "inconclusive",
            "defect_stage": "not_applicable",
            "rationale": "Reference full text not retrievable (paywall / license-restricted access).",
        }
    elif method == "not_found":
        entry = {
            "judgment": "RETRIEVAL_FAILED",
            "audit_status": "completed",
            "defect_stage": "retrieval_existence",
            "rationale": "Retrieval API reports the cited reference does not exist (suspected fabrication).",
        }
    elif method == "audit_tool_failure":
        tag = fault_class or "retrieval_api_error"
        entry = {
            "judgment": "RETRIEVAL_FAILED",
            "audit_status": "inconclusive",
            "defect_stage": "not_applicable",
            "rationale": f"{tag}: transient audit-infrastructure failure during retrieval; retry on next pipeline pass.",
        }
    else:  # pragma: no cover — should be unreachable given Step 2 caller dispatch
        raise ValueError(f"_retrieval_failure_entry called with non-failure method={method!r}")

    return {
        "claim_id": citation["claim_id"],
        "scoped_manifest_id": citation.get("scoped_manifest_id", SENTINEL_MANIFEST_ID),
        "claim_text": citation["claim_text"],
        "ref_slug": citation["ref_slug"],
        "anchor_kind": citation["anchor_kind"],
        "anchor_value": citation.get("anchor_value", ""),
        "judgment": entry["judgment"],
        "audit_status": entry["audit_status"],
        "defect_stage": entry["defect_stage"],
        "rationale": entry["rationale"],
        "judge_model": judge_model,
        "judge_run_at": now_iso,
        "ref_retrieval_method": method,
        "upstream_owner_agent": citation.get("upstream_owner_agent"),
        "audit_run_id": audit_run_id,
    }


def _judge_result_entry(
    citation: dict[str, Any],
    *,
    judge_result: dict[str, Any],
    ref_retrieval_method: str,
    audit_run_id: str,
    now_iso: str,
    judge_model: str,
) -> dict[str, Any]:
    verdict = judge_result["judgment"]
    rationale = _bounded_judge_rationale(judge_result.get("rationale", ""))

    if verdict == "SUPPORTED":
        judgment, defect_stage, violated_id = "SUPPORTED", None, None
    elif verdict == "AMBIGUOUS":
        hint = judge_result.get("defect_stage_hint")
        if hint not in _AMBIGUOUS_DEFECTS:
            hint = None
        judgment, defect_stage, violated_id = "AMBIGUOUS", hint, None
    elif verdict == "UNSUPPORTED":
        hint = judge_result.get("defect_stage_hint") or "source_description"
        if hint not in _UNSUPPORTED_NON_CONSTRAINT_DEFECTS:
            hint = "source_description"
        judgment, defect_stage, violated_id = "UNSUPPORTED", hint, None
    elif verdict == "VIOLATED":
        judgment = "UNSUPPORTED"
        defect_stage = "negative_constraint_violation"
        violated_id = judge_result.get("violated_constraint_id")
    elif verdict == "PARTIAL":
        judgment = "UNSUPPORTED"
        defect_stage = "source_description"
        violated_id = None
    else:
        raise ValueError(f"unknown judge verdict: {verdict!r}")

    entry: dict[str, Any] = {
        "claim_id": citation["claim_id"],
        "scoped_manifest_id": citation.get("scoped_manifest_id", SENTINEL_MANIFEST_ID),
        "claim_text": citation["claim_text"],
        "ref_slug": citation["ref_slug"],
        "anchor_kind": citation["anchor_kind"],
        "anchor_value": citation.get("anchor_value", ""),
        "judgment": judgment,
        "audit_status": "completed",
        "defect_stage": defect_stage,
        "rationale": rationale or "(no rationale provided)",
        "judge_model": judge_model,
        "judge_run_at": now_iso,
        "ref_retrieval_method": ref_retrieval_method,
        "upstream_owner_agent": citation.get("upstream_owner_agent"),
        "audit_run_id": audit_run_id,
    }
    if violated_id is not None:
        entry["violated_constraint_id"] = violated_id
    if verdict == "PARTIAL":
        entry["sub_claim_breakdown"] = [
            {
                "sub_claim_text": item.get("sub_claim_text"),
                "sub_verdict": item.get("sub_verdict"),
                **(
                    {"evidence_pointer": item["evidence_pointer"]}
                    if "evidence_pointer" in item
                    else {}
                ),
            }
            for item in judge_result["sub_claim_breakdown"]
            if isinstance(item, dict)
        ]
    return entry


def _uncited_audit_failure_entry(
    *,
    sentence: dict[str, Any],
    scoped_manifest_id: str,
    manifest_claim_id: str | None,
    fault_class: str,
    detail: str,
    finding_id: str,
    judge_model: str,
    now_iso: str,
) -> dict[str, Any]:
    rationale = f"{fault_class}: {detail}" if detail else f"{fault_class}:"
    return {
        "finding_id": finding_id,
        "claim_text": sentence["sentence_text"],
        "section_path": sentence.get("section_path", ""),
        "scoped_manifest_id": scoped_manifest_id,
        "manifest_claim_id": manifest_claim_id,
        "fault_class": fault_class,
        "rationale": rationale,
        "judge_model": judge_model,
        "judge_run_at": now_iso,
        "rule_version": UAF_RULE_VERSION,
        "upstream_owner_agent": sentence.get("upstream_owner_agent"),
    }


def _constraint_violation_entry(
    *,
    sentence: dict[str, Any],
    judge_result: dict[str, Any],
    scoped_manifest_id: str,
    finding_id: str,
    judge_model: str,
    now_iso: str,
) -> dict[str, Any]:
    violated_id = judge_result.get("violated_constraint_id")
    manifest_claim_id = None
    if violated_id:
        nc_match = RE_NC_CONSTRAINT.match(violated_id)
        if nc_match:
            manifest_claim_id = f"C-{nc_match.group(1)}"
    return {
        "finding_id": finding_id,
        "claim_text": sentence["sentence_text"],
        "section_path": sentence.get("section_path", ""),
        "violated_constraint_id": violated_id,
        "scoped_manifest_id": scoped_manifest_id,
        "manifest_claim_id": manifest_claim_id,
        "judge_verdict": "VIOLATED",
        "rationale": _bounded_judge_rationale(judge_result.get("rationale"))
        or "Constraint violated by uncited claim.",
        "judge_model": judge_model,
        "judge_run_at": now_iso,
        "rule_version": DRIFT_RULE_VERSION,
        "upstream_owner_agent": sentence.get("upstream_owner_agent"),
    }


def _uncited_assertion_entry(
    *,
    sentence: dict[str, Any],
    finding_id: str,
    now_iso: str,
    trigger_tokens: list[str] | None = None,
) -> dict[str, Any]:
    tokens = trigger_tokens or sentence.get("trigger_tokens")
    if not tokens:
        raise ValueError(
            f"_uncited_assertion_entry: finding_id={finding_id!r} has no "
            "trigger_tokens. Caller must pre-process draft sentences "
            "through detect_uncited_assertions (or supply trigger_tokens "
            "explicitly); the schema's U-INV-2 minItems=1 invariant is "
            "an audit-quality contract, not a placeholder slot."
        )
    manifest_claim_id = sentence.get("manifest_claim_id")
    scoped_manifest_id = (
        sentence.get("scoped_manifest_id") if manifest_claim_id is not None else None
    )
    return {
        "finding_id": finding_id,
        "sentence_text": sentence["sentence_text"],
        "section_path": sentence.get("section_path", ""),
        "trigger_tokens": tokens,
        "detected_at": now_iso,
        "rule_version": UNCITED_RULE_VERSION,
        "upstream_owner_agent": sentence.get("upstream_owner_agent"),
        "manifest_claim_id": manifest_claim_id,
        "scoped_manifest_id": scoped_manifest_id,
    }


def _claim_drift_entry(
    *,
    drift_kind: str,
    claim_text: str,
    finding_id: str,
    now_iso: str,
    manifest_claim_id: str | None = None,
    scoped_manifest_id: str | None = None,
    section_path: str | None = None,
) -> dict[str, Any]:
    entry = {
        "finding_id": finding_id,
        "drift_kind": drift_kind,
        "claim_text": claim_text,
        "detected_at": now_iso,
        "rule_version": DRIFT_RULE_VERSION,
        "manifest_claim_id": manifest_claim_id,
        "scoped_manifest_id": scoped_manifest_id,
        "section_path": section_path,
    }
    return entry




def _stratified_bucket_indices(total: int, cap: int) -> list[int]:
    if total <= 0 or cap <= 0:
        return []
    k = min(cap, total)
    width = total / k
    picks: set[int] = set()
    for i in range(k):
        picks.add(int(i * width))
    if len(picks) < k:
        for j in range(total):
            if j not in picks:
                picks.add(j)
                if len(picks) == k:
                    break
    return sorted(picks)




def _detect_drifts(
    *,
    manifests: list[dict[str, Any]],
    emitted_citations: list[dict[str, Any]],
    uncited_sentence_texts: set[str],
    constraint_absorbed_claim_ids: set[tuple[str, str]],
    constraint_absorbed_manifest_scopes: set[str],
    now_iso: str,
    next_finding_id: Callable[[], str],
) -> list[dict[str, Any]]:
    has_baseline = any((m.get("claims") or []) for m in manifests)
    if not has_baseline:
        return []
    drifts: list[dict[str, Any]] = []

    emitted_pairs: set[tuple[str, str]] = {
        (c.get("scoped_manifest_id", SENTINEL_MANIFEST_ID), c.get("claim_id", ""))
        for c in emitted_citations
    }
    emitted_texts = {c.get("claim_text", "") for c in emitted_citations}

    for m in manifests:
        mid = m.get("manifest_id")
        if mid in constraint_absorbed_manifest_scopes:
            continue
        for claim in m.get("claims", []) or []:
            cid = claim.get("claim_id")
            claim_text = claim.get("claim_text", "")
            if (mid, cid) in emitted_pairs:
                continue
            if claim_text and claim_text in emitted_texts:
                continue
            if (mid, cid) in constraint_absorbed_claim_ids:
                continue
            if claim_text in uncited_sentence_texts:
                continue
            drifts.append(
                _claim_drift_entry(
                    drift_kind="INTENDED_NOT_EMITTED",
                    claim_text=claim_text,
                    finding_id=next_finding_id(),
                    now_iso=now_iso,
                    manifest_claim_id=cid,
                    scoped_manifest_id=mid,
                    section_path=None,
                )
            )

    all_manifest_texts: set[str] = set()
    for m in manifests:
        for claim in m.get("claims", []) or []:
            text = claim.get("claim_text")
            if text:
                all_manifest_texts.add(text)

    seen_drift_texts: set[str] = set()
    for c in emitted_citations:
        text = c.get("claim_text", "")
        if text in all_manifest_texts:
            continue
        c_scope = c.get("scoped_manifest_id", SENTINEL_MANIFEST_ID)
        c_claim_id = c.get("claim_id", "")
        if c_scope in constraint_absorbed_manifest_scopes:
            continue
        if (c_scope, c_claim_id) in constraint_absorbed_claim_ids:
            continue
        if text in uncited_sentence_texts:
            continue
        if text in seen_drift_texts:
            continue
        seen_drift_texts.add(text)
        drifts.append(
            _claim_drift_entry(
                drift_kind="EMITTED_NOT_INTENDED",
                claim_text=text,
                finding_id=next_finding_id(),
                now_iso=now_iso,
                manifest_claim_id=None,
                scoped_manifest_id=None,
                section_path=c.get("section_path", "unknown"),
            )
        )

    return drifts




def run_audit_pipeline(
    *,
    citations: list[dict[str, Any]],
    manifests: list[dict[str, Any]],
    corpus: list[dict[str, Any]] | None = None,
    config: dict[str, Any],
    retrieve_fn: Callable[[dict[str, Any]], dict[str, Any]],
    judge_fn: Callable[..., dict[str, Any]],
    audit_run_id: str,
    now_iso: str,
    cache: dict[str, Any] | None = None,
    uncited_sentences: list[dict[str, Any]] | None = None,
    all_uncited_sentences: list[dict[str, Any]] | None = None,
    pdf_preflight_sidecars: dict[str, dict[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    _ = corpus

    cap = config.get("max_claims_per_paper", 100)
    if not isinstance(cap, int) or cap <= 0:
        raise ValueError(
            f"max_claims_per_paper must be positive integer; got {cap!r} "
            "(spec §4 step 3 + S-INV-2 / T-P11 cap=0 rejected)"
        )
    judge_model = config.get("judge_model", "gpt-5.5-xhigh")
    prompt_version = config.get("judge_prompt_version", JUDGE_PROMPT_SHA256)
    if prompt_version is None:
        prompt_version = f"__unknown__:{audit_run_id}"

    manifests_by_id: dict[str, dict[str, Any]] = {
        m["manifest_id"]: m for m in manifests if m.get("manifest_id")
    }
    claim_by_mc_id: dict[tuple[str, str], dict[str, Any]] = {
        (m["manifest_id"], claim["claim_id"]): claim
        for m in manifests
        if m.get("manifest_id")
        for claim in (m.get("claims") or [])
        if claim.get("claim_id")
    }
    mncs_by_manifest_id: dict[str, list[dict[str, Any]]] = {
        m["manifest_id"]: list(m.get("manifest_negative_constraints") or [])
        for m in manifests
        if m.get("manifest_id")
    }
    cache = cache if cache is not None else {}
    uncited_sentences = uncited_sentences or []
    all_uncited_sentences = (
        all_uncited_sentences if all_uncited_sentences is not None else list(uncited_sentences)
    )

    total = len(citations)
    if total > cap:
        sampled_indices = _stratified_bucket_indices(total, cap)
        audited_citations = [citations[i] for i in sampled_indices]
        sampling_summaries = [
            {
                "audit_run_id": audit_run_id,
                "max_claims_per_paper": cap,
                "total_citation_count": total,
                "audited_count": len(sampled_indices),
                "audited_indices": sampled_indices,
                "sampling_strategy": SAMPLING_STRATEGY,
                "emitted_at": now_iso,
            }
        ]
    else:
        audited_citations = list(citations)
        sampling_summaries = []

    claim_audit_results: list[dict[str, Any]] = []
    constraint_violations: list[dict[str, Any]] = []
    constraint_absorbed_claim_ids: set[tuple[str, str]] = set()
    constraint_absorbed_manifest_scopes: set[str] = set()

    def _written_scope_for(citation: dict[str, Any]) -> str:
        runtime_scope = citation.get("scoped_manifest_id", SENTINEL_MANIFEST_ID)
        cid = citation.get("claim_id")
        if runtime_scope == SENTINEL_MANIFEST_ID:
            return SENTINEL_MANIFEST_ID
        if (runtime_scope, cid) in claim_by_mc_id:
            return runtime_scope
        return SENTINEL_MANIFEST_ID

    for citation in audited_citations:
        anchor_kind = citation.get("anchor_kind")
        scoped_manifest_id = citation.get("scoped_manifest_id", SENTINEL_MANIFEST_ID)
        claim_id = citation.get("claim_id")
        written_scope = _written_scope_for(citation)

        if anchor_kind == "none":
            entry = _anchorless_entry(
                citation,
                audit_run_id=audit_run_id,
                now_iso=now_iso,
                judge_model=judge_model,
            )
            entry["scoped_manifest_id"] = written_scope
            claim_audit_results.append(entry)
            continue

        retrieval_citation = citation
        if pdf_preflight_sidecars is not None and anchor_kind == "page":
            _sc = pdf_preflight_sidecars.get(citation["ref_slug"])
            retrieval_citation = dict(citation)
            retrieval_citation["pdf_preflight_verdict"] = (
                _sc.get("verdict") if _sc else "MISSING"
            )
        try:
            retrieval = _invoke_retrieve(retrieve_fn, retrieval_citation)
        except RetrievalInvocationError as ret_err:
            entry = _retrieval_failure_entry(
                citation,
                method="audit_tool_failure",
                audit_run_id=audit_run_id,
                now_iso=now_iso,
                judge_model=judge_model,
                fault_class=ret_err.fault_class,
            )
            entry["rationale"] = f"{ret_err.fault_class}: {ret_err.detail}"
            entry["scoped_manifest_id"] = written_scope
            claim_audit_results.append(entry)
            continue
        method = retrieval["ref_retrieval_method"]
        excerpt = retrieval.get("retrieved_excerpt")

        if method in {"failed", "not_found", "audit_tool_failure"}:
            entry = _retrieval_failure_entry(
                citation,
                method=method,
                audit_run_id=audit_run_id,
                now_iso=now_iso,
                judge_model=judge_model,
                fault_class=retrieval.get("fault_class"),
            )
            entry["scoped_manifest_id"] = written_scope
            claim_audit_results.append(entry)
            continue

        if method not in {"api", "manual_pdf"}:
            raise ValueError(f"unexpected ref_retrieval_method: {method!r}")

        active_constraints = _active_constraints_for_claim(
            scoped_manifest_id=scoped_manifest_id,
            claim_id=claim_id,
            claim_by_mc_id=claim_by_mc_id,
            mncs_by_manifest_id=mncs_by_manifest_id,
        )
        key = _cache_key(
            claim_text=citation["claim_text"],
            ref_slug=citation["ref_slug"],
            anchor_kind=anchor_kind,
            anchor_value=citation.get("anchor_value", ""),
            retrieved_excerpt=excerpt,
            active_constraints=active_constraints,
            judge_model=judge_model,
            prompt_version=prompt_version,
        )
        active_ids: frozenset[str] = frozenset(
            c["constraint_id"] for c in active_constraints if c.get("constraint_id")
        )

        cached = cache.get(key)
        try:
            if cached is not None:
                judge_result = _validate_judge_dict(
                    cached,
                    allowed_judgments=_CITED_PATH_JUDGMENTS,
                    active_constraint_ids=active_ids,
                    source="cache",
                )
            else:
                judge_result = _invoke_judge(
                    judge_fn,
                    allowed_judgments=_CITED_PATH_JUDGMENTS,
                    active_constraint_ids=active_ids,
                    claim_text=citation["claim_text"],
                    retrieved_excerpt=excerpt,
                    anchor_kind=anchor_kind,
                    anchor_value=citation.get("anchor_value", ""),
                    active_constraints=active_constraints,
                    judge_model=judge_model,
                )
                cache[key] = judge_result
        except JudgeInvocationError as judge_err:
            fault_class = "cache_corruption" if cached is not None else judge_err.fault_class
            entry = _retrieval_failure_entry(
                citation,
                method="audit_tool_failure",
                audit_run_id=audit_run_id,
                now_iso=now_iso,
                judge_model=judge_model,
                fault_class=fault_class,
            )
            entry["rationale"] = f"{fault_class}: {judge_err.detail}"
            entry["scoped_manifest_id"] = written_scope
            claim_audit_results.append(entry)
            continue

        entry = _judge_result_entry(
            citation,
            judge_result=judge_result,
            ref_retrieval_method=method,
            audit_run_id=audit_run_id,
            now_iso=now_iso,
            judge_model=judge_model,
        )
        entry["scoped_manifest_id"] = written_scope
        if (
            pdf_preflight_sidecars is not None
            and method == "manual_pdf"
            and anchor_kind == "page"
        ):
            sidecar = pdf_preflight_sidecars.get(citation["ref_slug"])
            if not (sidecar and sidecar.get("verdict") == "PASS"):
                _tag_pdf_read_integrity(entry)
        claim_audit_results.append(entry)

        if entry["defect_stage"] == "negative_constraint_violation":
            manifest = manifests_by_id.get(scoped_manifest_id)
            if manifest is not None:
                for claim in manifest.get("claims", []) or []:
                    cid_in_manifest = claim.get("claim_id")
                    if cid_in_manifest:
                        constraint_absorbed_claim_ids.add(
                            (scoped_manifest_id, cid_in_manifest)
                        )
            constraint_absorbed_claim_ids.add((scoped_manifest_id, claim_id))
            constraint_absorbed_manifest_scopes.add(scoped_manifest_id)

    manifest_mncs_by_id: dict[str, list[dict[str, Any]]] = {}
    for m in manifests:
        mid = m.get("manifest_id")
        if not mid:
            continue
        mncs_for_mid: list[dict[str, Any]] = []
        for mnc in m.get("manifest_negative_constraints") or []:
            if mnc.get("constraint_id"):
                mncs_for_mid.append(
                    {"constraint_id": mnc["constraint_id"], "rule": mnc["rule"], "scope": "MNC"}
                )
        manifest_mncs_by_id[mid] = mncs_for_mid

    constraint_violation_texts: set[str] = set()
    cv_counter = 1
    uncited_audit_failures: list[dict[str, Any]] = []
    uaf_counter = 1
    for sentence in all_uncited_sentences:
        scoped_manifest_id_for_sentence = sentence.get("scoped_manifest_id")
        sentence_claim_id = sentence.get("manifest_claim_id")

        if scoped_manifest_id_for_sentence:
            target_manifest_ids = [scoped_manifest_id_for_sentence] if scoped_manifest_id_for_sentence in manifest_mncs_by_id else []
        else:
            target_manifest_ids = list(manifest_mncs_by_id.keys())

        if not target_manifest_ids:
            continue

        sentence_violation_recorded = False
        for mid in target_manifest_ids:
            per_manifest_constraints: list[dict[str, Any]] = list(manifest_mncs_by_id[mid])
            uaf_manifest_claim_id: str | None = None
            if sentence_claim_id:
                claim = claim_by_mc_id.get((mid, sentence_claim_id))
                if claim is not None:
                    for nc in claim.get("negative_constraints") or []:
                        cid = nc.get("constraint_id")
                        if cid:
                            per_manifest_constraints.append(
                                {"constraint_id": cid, "rule": nc["rule"], "scope": "NC"}
                            )
                            uaf_manifest_claim_id = sentence_claim_id

            if not per_manifest_constraints:
                continue

            applicable_ids: frozenset[str] = frozenset(
                c["constraint_id"] for c in per_manifest_constraints if c.get("constraint_id")
            )
            try:
                judge_result = _invoke_judge(
                    judge_fn,
                    allowed_judgments=_UNCITED_PATH_JUDGMENTS,
                    active_constraint_ids=applicable_ids,
                    claim_text=sentence["sentence_text"],
                    retrieved_excerpt=None,
                    anchor_kind=None,
                    anchor_value=None,
                    active_constraints=per_manifest_constraints,
                    judge_model=judge_model,
                )
            except JudgeInvocationError as judge_err:
                uncited_audit_failures.append(
                    _uncited_audit_failure_entry(
                        sentence=sentence,
                        scoped_manifest_id=mid,
                        manifest_claim_id=uaf_manifest_claim_id,
                        fault_class=judge_err.fault_class,
                        detail=judge_err.detail,
                        finding_id=f"UAF-{uaf_counter:03d}",
                        judge_model=judge_model,
                        now_iso=now_iso,
                    )
                )
                uaf_counter += 1
                continue
            if judge_result.get("judgment") == "VIOLATED":
                constraint_violations.append(
                    _constraint_violation_entry(
                        sentence=sentence,
                        judge_result=judge_result,
                        scoped_manifest_id=mid,
                        finding_id=f"CV-{cv_counter:03d}",
                        judge_model=judge_model,
                        now_iso=now_iso,
                    )
                )
                cv_counter += 1
                sentence_violation_recorded = True

        if sentence_violation_recorded:
            constraint_violation_texts.add(sentence["sentence_text"])

    uncited_assertions: list[dict[str, Any]] = []
    uncited_sentence_texts: set[str] = set()
    ua_counter = 1

    for sentence in uncited_sentences:
        uncited_sentence_texts.add(sentence["sentence_text"])
        uncited_assertions.append(
            _uncited_assertion_entry(
                sentence=sentence,
                finding_id=f"UA-{ua_counter:03d}",
                now_iso=now_iso,
            )
        )
        ua_counter += 1

    uncited_sentence_texts.update(constraint_violation_texts)

    cd_counter = 1

    def _next_cd() -> str:
        nonlocal cd_counter
        out = f"CD-{cd_counter:03d}"
        cd_counter += 1
        return out

    claim_drifts = _detect_drifts(
        manifests=manifests,
        emitted_citations=citations,
        uncited_sentence_texts=uncited_sentence_texts,
        constraint_absorbed_claim_ids=constraint_absorbed_claim_ids,
        constraint_absorbed_manifest_scopes=constraint_absorbed_manifest_scopes,
        now_iso=now_iso,
        next_finding_id=_next_cd,
    )

    return {
        "claim_intent_manifests": manifests,
        "claim_audit_results": claim_audit_results,
        "uncited_assertions": uncited_assertions,
        "claim_drifts": claim_drifts,
        "constraint_violations": constraint_violations,
        "audit_sampling_summaries": sampling_summaries,
        "uncited_audit_failures": uncited_audit_failures,
    }
