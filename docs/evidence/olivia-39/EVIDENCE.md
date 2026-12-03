# O.L.I.V.I.A #39

The scanner treats the bodies of textarea and title elements as text through their own closing tag. It decodes entities there and continues extracting the rest of the document. The existing forward scan avoids adding a parser dependency for this correction.

## Validation

- Parent revision `5cd2b9e30719dc5aca8d7a796a5c5411a611d1a0`.
- With the worktree source on `PYTHONPATH`, ran `python -m pytest -q -p no:cacheprovider tests/test_tools/test_html_text.py -k extracts_readable_text` against the parent implementation. Three new cases failed, exit 1.
- Ran the tool test suite with the existing local Python environment and an isolated `defusedxml==0.7.1` dependency. All 259 tests passed, exit 0.
- Ruff lint and format checks passed for the two touched Python files.

Software readiness is conditional on CI and independent review. The tests use local HTML fixtures.
