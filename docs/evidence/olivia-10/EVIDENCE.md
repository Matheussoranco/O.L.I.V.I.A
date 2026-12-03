# Evidence Pack — O.L.I.V.I.A. `#9` (`olivia info`) & `#10` (`T2: Research Cycle IMRaD & 95% CI`)

- **Pack ID:** `olivia-10-imrad`
- **Task references:** `Matheussoranco/O.L.I.V.I.A#9`, `Matheussoranco/O.L.I.V.I.A#10` (plus Bandit re-audit of `#17`)
- **Branch:** `feat/10-research-cycle-imrad` (based on `origin/main` @ `85632b1`)
- **Producer:** Gemini (`gemini`)

## 1. Summary of Changes
1. **Backend Status Reporting (`#9` — `src/olivia/llm/client.py`, `src/olivia/__main__.py`):**
   - `OllamaClient.available` now requires HTTP `200` from `/api/tags`.
   - Added `backend_availability()` and updated `olivia info` to display `Ollama model`, `Available backends`, and per-backend `Backend (anthropic)` / `Backend (ollama)` statuses.
   - Switched `research` and `lab` Rich spinners to ASCII `spinner="line"` for Windows `cp1252` terminal safety.
2. **End-to-End Research Cycle & IMRaD Report (`#10` — `src/olivia/core/state.py`, `src/olivia/core/graph.py`, `src/olivia/research/*.py`):**
   - Propagated `literature_synthesis` through `OliviaState` into `write_report()`.
   - Updated `report.py` to emit populated IMRaD sections (`## Introduction`, `## Methods`, `## Results`, `## Discussion`) alongside all existing headings (`## Literature`, `## Hypotheses`, `## Experiments`, `## Limitations`, `## Conclusion`, `## Open Questions`), with `_as_prose()` coercion preventing nested LLM JSON objects from leaking Python dict reprs.
   - Updated `experiment.py` and `analysis.py` to request stdlib-only deterministic simulation code (explicitly avoiding `_`-prefixed names blocked by `python_exec`'s `_CodePolicy`), extract/report 95% CIs (`ci_low`/`ci_high`, `ci` list fallback, and analytical Hedges–Olkin fallback when sample size `n >= 2` is present), render `95% CI [...]` in both `AnalysisResult.summary` and `## Results`, and allow one LLM repair retry when sandboxed simulation execution fails.

## 2. Verification Scope & Honesty Boundary
- **Verified offline + scripted E2E (real sandboxed `python_exec`):**
  - `ruff check src/ tests/` — `All checks passed!`
  - `ruff format --check src/ tests/` — `100 files already formatted`
  - `mypy src/olivia` — `Success: no issues found in 69 source files`
  - `pytest tests/ -q` — `754 passed, 2 skipped` (including `test_info_cli_lists_backend_availability`, `test_ollama_available_requires_http_200`, `test_run_analysis_extracts_ci_and_derives_hedges_olkin_fallback`, `test_run_analysis_repairs_broken_simulation_once_with_llm`, `test_write_report_renders_imrad_and_ci`, `test_write_report_flattens_nested_llm_section_dicts`, and `test_full_research_cycle_with_scripted_llm_meets_t2_criteria`).
  - `olivia eval --check` — `All gates hold.`
  - `bandit==1.8.6 -r src/olivia -f json -q` — `0 HIGH`, `0 MEDIUM`, `6 LOW`, `0 errors`.
- **Verified live against local Ollama (`llama3.1:8b`) + `--network`:**
  - `olivia info` with `ollama serve` running: `Active backend: ollama`, `Backend available: True`, `Available backends: ollama`, `Backend (ollama): available`.
  - `olivia research "Does spaced repetition beat massed practice?" --network`: retrieved live Crossref literature records and ran full cycle end-to-end; exposed nested-object prose serialization on 8B models, which was fixed by `_as_prose()` and covered by regression test `test_write_report_flattens_nested_llm_section_dicts`.
- **NOT verified (blocked on credentials):**
  - Live Anthropic API execution (`ANTHROPIC_API_KEY` and `OLIVIA_ANTHROPIC_API_KEY` in local `.env` are currently placeholder strings; no real Anthropic API key was present in the environment). Re-run `olivia info` and `olivia research "Does spaced repetition beat massed practice?" --network` once a valid `ANTHROPIC_API_KEY` is placed in `.env`.

## Review follow-up (2026-12-03): simulations are not evidence

Found by the independent reviews (Claude, Engineering Lead):

- A hypothesis was marked supported or refuted from code the model wrote itself,
  whose constants decided the outcome, and the report called the design a
  randomised controlled trial. Model-reasoned verdicts also set the status.
- The derived interval could treat a total or a planned `n` as the observed size
  of each group.

Now only `basis="data"` analyses can change a hypothesis's status, and reports
without data say so in every section. The interval is derived only from a
reported `n_per_group`.

**Consequence for #10:** "every hypothesis `supported` or `refuted`, never
`inconclusive`" cannot be met without real data, and is not met. The criterion
needs the owner's decision.
