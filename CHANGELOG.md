# Changelog

All notable changes to O.L.I.V.I.A. are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project aims to
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.0] — 2026-12-04

### Security

- Text ingestion no longer hangs on untrusted input (#34). `fetch_url` (used by
  the research agents on arbitrary pages) and the study loader now share one
  extractor that is linear by construction. Before, a hostile page of 80-160 KB
  could take from 25 s to more than 45 s, through a `<script>` regex or the
  quadratic cases of `html.parser` in CPython 3.12.10 / 3.13.5. `fetch_url` no
  longer uses BeautifulSoup when it is installed.
- The text clean-up applied to every study source no longer goes quadratic on a
  long run of spaces after `page` or `problem`.
- An HTML file with an enormous numeric character reference raised a raw
  `ValueError`; it now loads.
- Literature requests no longer carry a contact address built into the source.
  Set `OLIVIA_CONTACT_EMAIL` to send one.

### Added

- `olivia info` now reports per-backend availability for both `anthropic` and
  `ollama` alongside the configured `Ollama model`, and `OllamaClient.available`
  now requires an HTTP 200 response from `/api/tags` (#9).
- End-to-end research reports (`olivia research`) now render full IMRaD
  sections (`Introduction`, `Methods`, `Results`, `Discussion`) fed by the
  literature synthesis, request and report 95% confidence intervals alongside
  Cohen's *d* and *p*-values (with a labelled Hedges–Olkin fallback when the run
  reports a per-group count), and support a single LLM repair retry for failed
  sandbox simulations (#10).
- **Simulated or reasoned results no longer mark a hypothesis `supported` or
  `refuted`.** A report with no data says so, states that the proposed designs
  were not carried out, prints the simulation code, and writes its Methods,
  Results, Discussion and Conclusion without model prose. `AnalysisResult` gains
  `basis` and `code`.
- Equation parser for `olivia solve` (T4, #12): systems of any size separated
  by `,` `;` `and` or new lines, with or without `solve`/`the system`/`solve for
  x and y:`; caret and Unicode notation (`x²`, `−`, `×`, `÷`, `√`, `π`, `==`);
  indexed unknowns (`x1` → `x_1`); a trailing `for t` chooses the unknown.
  Square linear systems show Gaussian elimination with back-substitution,
  quadratics their discriminant, and every answer is checked by substitution.

### Fixed

- HTML study extraction preserves literal text inside textarea and title elements and continues after them.
- Refresh the PDF and backend availability checks used by the offline CLI.

- `olivia solve` no longer answers prose as algebra: `the value 2x = 4` was
  "solved" as `x = 2*exp(-2)/(a*h*l*t*u*v)` (implicit multiplication of the
  letters, with `e` read as Euler's number) at confidence 0.9; it now abstains.
- `solve v = u + a*t for t` answered for the wrong unknown
  (`a = (-u + v)/t`); a trailing `for <unknown>` is now honoured.
- `x + 1 = x + 1` reported "no solution"; identities and contradictions are now
  told apart.
- `solve 3j = 6` reported "no solution" (Python lexed `3j` as the complex
  number 3i) and `solve 0x + y = 1 and x + 0y = 2` failed (`0x` lexed as a hex
  prefix); a digit glued to a name is now always a product.
- Equations that denote enormous numbers stalled the solver (`x^1000000 = 1`
  and `2^999999999 = x` took 40 s to over 60 s in measured runs). They are now
  refused before sympy evaluates anything. The bound is computed on the
  expression's structure, so parentheses (`2^(((999999999)))`) and power
  towers (`2^3^20`, `2^2^2^2^2`) cannot get round it. Limits: a power of an
  unknown up to 64, numbers up to 1000 digits, and `factorial`/`fibonacci`/…
  arguments up to 1000.

- `MetaLearner` closes every SQLite connection, and expert routing only blends
  historical win-rates for strategies that have observed outcomes.
- Notebook search tokenises words, so punctuation no longer hides matches.
- Invalid MCP tool-name types return a JSON-RPC error instead of raising.
- `python_exec` returns the real traceback instead of an `AttributeError`.
- `symbolic_math` supports implicit multiplication and infers the actual free
  symbol; `MathExpert` recognises `d/dx` notation.
- SM-2 intervals round half-up, matching the independent eval reference.
- Research hypotheses and reports reject non-finite confidence values, and the
  critic honours only an explicit boolean `needs_revision` verdict.
- Study plans tolerate malformed LLM fields, tutor windows start on a user
  turn, and research-lab agent failures abort with the underlying error.
- Offline cloze cards and quizzes never blank a word that appears twice in the
  same sentence (case-insensitive), and they accept a final sentence that has no
  terminating punctuation. Malformed LLM quiz items (`options: null`, boolean or
  out-of-range `answer_index`) are dropped so generation falls back to that
  offline path instead of crashing.
- LLM-generated worksheets now request problem statements only and solve them
  deterministically; items no solver can handle are dropped instead of shipping
  an unverified answer key. The LLM solver fallback likewise rejects a response
  with no final answer.
- Non-object tool arguments and non-finite numeric arguments are rejected before
  dispatch, malformed URL ports and credentials are rejected without raising,
  outbound fetches require a globally routable address, and unrepresentable
  statistics no longer abort an analysis.
- `safe_sympify` now evaluates against a curated SymPy namespace with AST
  validation; `sympify(...)` and `S(...)` can no longer reach files or execute
  arbitrary code.
- Equation balancing accepts equilibrium arrows (`⇌`, `⇋`) in both the solver
  and the chemistry tool.
- Unit conversion rejects non-finite values and absurd exponents, and the solver
  parses scientific notation such as `1e3 m`.
- The solver and `MathExpert` honour `with respect to <variable>` instead of
  always differentiating with respect to the first free symbol.
- Card, quiz, and worksheet generators clamp `n` to a sane positive bound.
- Hermes tool responses are JSON-encoded as a whole, so tool names cannot break
  the response envelope.

### Changed

- Removed unused top-level packages and the duplicate MCP argument validator.
- Source distributions now contain only the package, tests, and project metadata;
  the vendored `skills/` tree is no longer bundled.
- Package metadata now declares `Apache-2.0`, matching `LICENSE`. It still said
  `CC-BY-NC-SA-4.0` after the relicensing, so a built wheel would have carried
  the wrong licence. The vendored academic research suite keeps its own
  upstream licence.

## [0.4.0] — 2026-09-03 — Security boundaries and ARS-Codex integration

### Added

- ARS-Codex academic research workflows, native project routing, and local
  Codex plugin packaging.
- Explicit offline-by-default network policy with URL and SSRF checks.
- MCP argument validation, bounded inputs, bounded outputs, and JSON-RPC errors.
- Atomic JSON persistence with preservation of corrupt prior files.

### Changed

- Restricted Python execution and symbolic parsing no longer expose system
  imports, credentials, dynamic execution, or filesystem primitives.
- Scientific conclusions now require compatible effect direction, finite values,
  and confidence intervals that do not contradict the claim.
- Research critique detects circular, immunised, contradicted, and overfit claims.
- Offline quizzes use answer-masked cloze prompts; expert telemetry no longer
  treats confidence as correctness.

### Validation

- 202 tests pass; Ruff passes; `olivia eval --check` passes.

## [0.3.0] — 2026-08-09 — The evaluation harness, and the first honest baseline

O.L.I.V.I.A. had never been benchmarked. 0.3.0 builds the harness, runs it, and
records what came back — including the parts that are bad. Nothing was fixed in
response to its own measurements; each failure became a roadmap exit criterion
instead, so this baseline describes the code as it stood rather than as the eval
prompted it to become.

### Added

- **Three held-out eval suites**, with explicit chance baselines.
  - *Symbolic solving* — 64 cases (39 `core`, 25 `reach`) across maths, chemistry,
    physics and units, scoring the symbolic-first path and the LLM fallback
    **separately**, so a regression in the former cannot hide behind the latter.
  - *Research-cycle critique* — 27 cases: 19 deliberately flawed across 6 families
    plus **8 sound controls**, scoring catch rate *and* false-alarm rate. A critic
    that rejects everything is not a good critic.
  - *Study tools* — 104 items: 24 SM-2 sequences (157 reviews) replayed against an
    independent reference implementation, 20 grading cases, and 6 source passages
    yielding 36 flashcards and 36 quiz questions.
- **`olivia eval`**, with `--check` gating on measured floors *and* ceilings.
- `tests/test_eval/` asserts the datasets' own honesty rules, so the eval cannot be
  softened one commit at a time.

### Measured — the 0.3.0 baseline

| suite | result |
|---|---|
| Symbolic solving | **62.5%** overall — core 39/39 (100%), reach 1/25 (4%) |
| | precision 97.6%, abstain 35.9%, **wrong_rate 1.6%** |
| Critique | **26.3%** catch (5/19), **0.0%** false alarm (0/8), Youden's J 0.263 |
| SM-2 | **98.7%** step-exact (155/157), **lapse branch 100%** (39/39) |
| Grading | 100% (20/20) |
| Flashcard fidelity | 100% on all four checks |
| Offline quiz | **0/36** |

Three findings worth stating plainly:

- **The Popperian critique is a schema validator.** It catches
  `unfalsifiable_structural` 3/3 and `overfit_n1_structural` 2/2, and **0/4
  circular, 0/4 contradicted-by-own-evidence, 0/4 semantically unfalsifiable,
  0/2 overgeneralised-from-n=1**. It catches exactly what it was coded for and
  nothing requiring semantic judgement. The 0% false-alarm rate is genuine, not
  the artefact of a critic that never fires — the structural families prove it fires.
- **Offline quiz generation is broken.** Every question contains its own answer
  verbatim, because the prompt quotes the source sentence and `answer_text` *is*
  that sentence.
- **`d/dx of e^x` returns `e**x*f*o*log(e)` at `confidence=0.9`** — implicit
  multiplication parses the English word "of" as `o*f`. Confidently wrong, which
  is worse than the abstention the solver manages elsewhere.

The 2/157 SM-2 divergence is banker's rounding: `425 × 1.3 = 552.5 → 552`, where
half-up gives 553.

### Fixed

- **`_load_suites()` could silently skip whole eval suites.** It guarded its lazy
  imports with `if _REGISTRY: return`, treating "non-empty" as "loaded" — so any
  module importing one suite prevented the other two from ever loading. The visible
  symptom was a `KeyError` on `--suite study`; the dangerous one was silent, with
  `run_all()` scoring only whatever happened to be imported and publishing it as a
  full run. A green "all gates hold" while two thirds of the eval never executed.
  Caught by the harness's own tests on their first run.

### CI

- **`CI / eval`** runs on every push and PR with no key required; `--check` exits
  non-zero only on a breached gate.
- **`Eval (LLM paths)`** runs weekly and on demand, never on a PR. A preflight job
  probes for `ANTHROPIC_API_KEY` and passes the answer down, because secrets cannot
  be read in a job-level `if:`. With no secret the workflow **ends green** with a
  "skipped, not failed" note.

### Docs

- `docs/ROADMAP-1.0.md`, following the I.S.A.A.C. pattern: every version-line claim
  gated behind a measured number rather than an adjective.

## [0.2.0] — 2026-07-27

A licensing and toolchain release. **No behavioural change** — the only code
touched since `0.1.0-alpha` was reformatted by `ruff format`, and the suite is
byte-for-byte the same 166 offline tests.

The minor bump reflects the licence change, not new features. SemVer governs the
public API and says nothing about licensing, but the terms you may use O.L.I.V.I.A.
under have changed materially, and that is not a patch.

### Changed

- **Relicensed from AGPL-3.0-or-later to
  [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).** Read
  this before upgrading — it is a *trade*, not a tightening:
  - **Commercial use is now prohibited** without separate written permission.
    AGPL-3.0 permitted it, subject to copyleft. If you were relying on that, stay
    on `0.1.0-alpha`: **a licence already granted cannot be retroactively
    revoked**, so anyone who received an earlier commit keeps their AGPL rights
    to that version.
  - **Copyleft is retained** via ShareAlike (§3(b)): anything you share onward,
    modified or not, must carry these same terms.
  - **No patent or trademark grant** (§2(b)(2)). This is the one place the new
    licence is genuinely weaker than AGPL-3.0.
  - GitHub reports this repository as `NOASSERTION`. That is expected and
    unfixable: its detector only recognises the licences on choosealicense.com,
    whose sole Creative Commons entry is CC0-1.0, so every NonCommercial licence
    is excluded by design. The README badge exists to compensate.
- `LICENSE` now holds the **verbatim** canonical CC BY-NC-SA 4.0 legal text and
  nothing else; the copyright line, SPDX identifier and plain-language summary
  live in the README, which is where §3(a)(1) attribution expects them.
- Whole tree normalised with `ruff format`.

### Added

- **CI** (`.github/workflows/ci.yml`) — `ruff check`, `ruff format --check`, and
  the full offline suite on Python 3.10 / 3.11 / 3.12.
- `ruff` is **pinned exactly** (`ruff==0.15.2`) in the dev extra rather than
  floated. An unpinned `ruff>=0.4` is a time bomb: ruff 0.16.0 widened its
  built-in default rule set and
  turned green pipelines red across sibling projects with no source change.
  The lint configuration selects its rules explicitly for the same reason.

## [0.1.0-alpha] — 2026-07-20

First public alpha. The whole system imports, runs, and tests **fully offline**
— no API keys, no network — with a deterministic symbolic fallback behind every
LLM consumer.

### Added — core agent

- **Cognitive cycle** (`core/graph.py`) with three modes: `ask`, `research`,
  `study`. Sequential pipeline is authoritative; compiles to a LangGraph
  `StateGraph` when `langgraph` is installed.
- **LLM layer** (`llm/`) — Anthropic / Ollama / Null backends behind a single
  `LLMClient`, resolved by tier (`default`/`fast`/`strong`); Hermes-style
  `<tool_call>` loop; tolerant JSON extraction.
- **Research cycle** (`research/`) — literature review → falsifiable hypotheses
  → powered experiment design → sandboxed analysis → Popperian critique →
  revision → IMRaD report. Sample sizes come from a symbolic power analysis,
  never the model.
- **Mixture-of-Experts** (`experts/`) — math, stats, science, code, literature,
  general; hybrid router blends `0.7·symbolic + 0.3·MetaLearner win-rate`.
- **Study tools** (`study/`) — SM-2 spaced repetition, flashcards, quizzes,
  study planner, Socratic tutor.
- **Agents** (`agents/`) — role-typed Hermes sub-agents, `AgentPool`,
  `ResearchLab` seminar (researcher → critic → writer).
- **MetaLearner** (`meta/`) — SQLite outcome ledger with Laplace-smoothed
  win-rates feeding expert routing.
- **Lab notebook** (`memory/`) — append-only JSON with keyword search.
- **MCP server** (`mcp/`) — zero-dependency JSON-RPC 2.0 stdio server for
  Claude Code / Claude Desktop co-working.
- **CLI** — `olivia ask | research | solve | study … | tutor | lab | mcp-serve
  | info` (typer + rich).

### Added — STEM / hard-science layer (GPAI + Claude-for-Science)

- **Step-by-step solver** (`study/solver.py`) — `solve_problem` returns a
  `WorkedSolution` (ordered steps + final answer + method). Symbolic-first:
  sympy for maths, the chemistry/physics/units tools for the sciences, a
  structured-JSON LLM fallback, and an honest "cannot solve offline" otherwise.
- **Practice worksheets** (`study/worksheet.py`) — problem sets with a
  worked-solution answer key; a seeded offline generator emits randomised maths
  problems (linear, quadratic, derivative, arithmetic).
- **Units tool** (`tools/units.py`) — SI/imperial/temperature conversion and
  dimensional analysis over the seven SI base dimensions, with metric prefixes.
- **Chemistry tool** (`tools/chemistry.py`) — 118-element periodic table, a
  formula parser (nested groups and hydrates), molar mass, and equation
  balancing by exact rational nullspace (conservation of atoms).
- **Physics tool** (`tools/physics.py`) — CODATA physical constants with
  natural-language, case-sensitive lookup (`G` ≠ `g`).
- **Science expert** (`experts/science_expert.py`) — routes STEM questions
  through the deterministic solver before any LLM.
- **New CLI** — `olivia solve` and `olivia study worksheet`.
- **New MCP tools** — `olivia_solve`, `olivia_worksheet`, `molar_mass`,
  `balance_equation`, `convert_units`, `physical_constant` (server now exposes
  17 tools).

### Quality

- 166 tests, all passing offline (network access is blocked in the test
  fixtures; the LLM provider is forced to `none`).
- `ruff check src tests` clean (target py310, line length 100).

[0.2.0]: https://github.com/matheussoranco/O.L.I.V.I.A/releases/tag/v0.2.0
[0.4.0]: https://github.com/Matheussoranco/O.L.I.V.I.A/releases/tag/v0.4.0
[0.1.0-alpha]: https://github.com/matheussoranco/O.L.I.V.I.A/releases/tag/v0.1.0-alpha
