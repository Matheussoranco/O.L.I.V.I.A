# Contributor instructions

Track work in [GitHub Issues](https://github.com/Matheussoranco/O.L.I.V.I.A/issues).
For learning, research, or symbolic behavior changes, consult the [roadmap](docs/ROADMAP-1.0.md)
and the corresponding [evaluation notes](docs/eval/).

Run the offline checks from the repository root with `python -m pytest -q` and
`olivia eval --check`. Preserve the distinction between offline evaluation and
live provider runs in evidence. For ARS changes, follow the
[integration notes](docs/ARS-INTEGRATION.md) and the upstream notices in the vendored tree.

For releases, keep `pyproject.toml`, `src/olivia/__init__.py`, `uv.lock`, the
README status, and the changelog aligned. Use the verified commit on the default
branch for the release tag.
