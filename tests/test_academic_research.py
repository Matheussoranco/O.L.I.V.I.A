from olivia.academic_research import manifest, route_request, skill_root, workflow_text


def test_ars_router_infers_review_and_defaults_to_deep_research():
    assert route_request("review this manuscript").workflow == "academic-paper-reviewer"
    assert route_request("find evidence about spaced practice").workflow == "deep-research"
    assert skill_root().is_dir()


def test_skill_root_falls_back_to_packaged_subset_in_wheel(monkeypatch, tmp_path):
    # Simulate a wheel installation: no skills/ directory, but _ars next to the module.
    wheel_root = tmp_path / "olivia"
    wheel_root.mkdir()
    ars_dir = wheel_root / "_ars"
    ars_dir.mkdir()
    (ars_dir / "manifest.json").write_text('{"name": "academic-research-suite"}')
    (ars_dir / "ars").mkdir()
    wf_dir = ars_dir / "ars" / "deep-research"
    wf_dir.mkdir()
    (wf_dir / "WORKFLOW.md").write_text("# dummy")

    module_file = wheel_root / "academic_research.py"
    module_file.write_text("dummy")

    from olivia.academic_research import _resolve_skill_root

    root = _resolve_skill_root(module_file)
    assert root == ars_dir
    assert (root / "manifest.json").is_file()


def test_ars_manifest_and_all_workflow_routes_are_available():
    assert manifest()["adapter_version"] == "0.1.28"
    for alias in ("research", "paper", "review", "pipeline", "experiment"):
        route = route_request("request", workflow=alias)
        assert route.recipe.is_file()
        assert len(workflow_text(route)) > 100
