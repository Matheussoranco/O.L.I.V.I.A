# Attribution for the Packaged ARS-Codex Subset

This directory contains a minimal, verifiable subset of the
[academic-research-skills-codex](https://github.com/Imbad0202/academic-research-skills-codex)
snapshot that O.L.I.V.I.A. vendors at adapter version `0.1.28` (upstream
commit `94436237913091d4739870159d241660527e8338`).

## Contents

- `manifest.json` — the adapter manifest (name, version, upstream pins).
- `ars/<workflow>/WORKFLOW.md` — the five workflow recipes:
  - `deep-research`
  - `academic-paper`
  - `academic-paper-reviewer`
  - `academic-pipeline`
  - `experiment-agent`

## Licensing & Provenance

The full vendored snapshot lives under `skills/academic-research-suite/`
in the repository root. That tree (≈2.4 MB, 2371 files) is an intentional
pinned snapshot, not a live dependency, and it carries the original upstream
licenses (see `skills/academic-research-suite/LICENSE` and the upstream
NOTICE files). This `olivia/_ars/` directory is a build artifact produced
by copying the five `WORKFLOW.md` files plus the manifest into the Python
package so that a wheel installation works without the full snapshot on
disk.

The upstream source repositories are:

- `academic-research-skills` @ `94436237913091d4739870159d241660527e8338`
- `experiment-agent` @ `e291e7dc7ca268b2de7e1a9cf23bc2eef5dc0651`

See `manifest.json` for the exact paths included from each upstream.

## Reproducing the Subset

From the repository root (where the full vendored tree is present):

```bash
mkdir -p src/olivia/_ars/ars
for wf in deep-research academic-paper academic-paper-reviewer academic-pipeline experiment-agent; do
  mkdir -p "src/olivia/_ars/ars/$wf"
  cp "skills/academic-research-suite/ars/$wf/WORKFLOW.md" "src/olivia/_ars/ars/$wf/WORKFLOW.md"
done
cp skills/academic-research-suite/manifest.json src/olivia/_ars/manifest.json
```

## Why This Exists

The adapter (`src/olivia/academic_research.py`) resolves the ARS root via
`skill_root()`. In a repository checkout it prefers the full vendored
snapshot (authoritative, keeps upstream scripts/tree intact for the
quality-gate tooling). In an installed wheel the vendored tree is absent,
so the resolver falls back to this packaged subset under
`olivia._ars`. The wheel therefore works out of the box without requiring
the 2.35 GB snapshot to be present on the target machine.

This subset is *not* a live dependency; it is a static snapshot. To update
it, refresh the full vendored tree in `skills/academic-research-suite/`
(using the upstream quality-gate scripts) and re-copy the five files as
shown above, then bump the version in `manifest.json` and `VERSION`/`SKILL.md`
together.
