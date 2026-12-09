import main as pipeline
from metric_definitions import MetricDefinition


def _definition(
    metric_id: str,
    *,
    kind: str,
    layer_id: str | None = None,
) -> MetricDefinition:
    return MetricDefinition(
        metric_id=metric_id,
        metric_number=999,
        label_key=f"metrics.{metric_id}",
        english_label=metric_id,
        spanish_label=metric_id,
        unit="count",
        format_hint="number",
        source_note="Test metric.",
        kind=kind,
        layer_id=layer_id,
    )


def test_exception_requires_partial_species_and_ready_layer_metrics(monkeypatch):
    definitions = (
        _definition("layer_metric", kind="binary_overlap_area", layer_id="layer"),
        _definition("species_metric", kind="species_group_coverage"),
    )
    monkeypatch.setattr(pipeline, "computable_metrics", lambda: definitions)
    geographies = {
        "national": {
            "colombia": {
                "metrics": [
                    {"metricId": "layer_metric", "status": "ready"},
                    {"metricId": "species_metric", "status": "partial"},
                ]
            }
        }
    }

    assert pipeline._has_complete_required_input_metrics(
        geographies,
        domain="land",
        skip_species=False,
        species_exception_binding={"excluded": 2},
    )


def test_required_metric_issues_report_every_exact_failure(monkeypatch):
    definitions = (
        _definition("layer_metric", kind="binary_overlap_area", layer_id="layer"),
        _definition("species_metric", kind="species_threatened_secured"),
    )
    monkeypatch.setattr(pipeline, "computable_metrics", lambda: definitions)
    geographies = {
        "national": {
            "colombia": {
                "metrics": [
                    {
                        "metricId": "layer_metric",
                        "status": "blocked",
                        "notes": "Layer unavailable.",
                    },
                    {
                        "metricId": "species_metric",
                        "status": "derivation_needed",
                        "notes": "Species target unavailable.",
                    },
                ]
            }
        }
    }

    assert pipeline._required_input_metric_issues(
        geographies,
        domain="land",
        skip_species=False,
        species_exception_binding={"excluded": 2},
    ) == [
        {
            "geography": "national/colombia",
            "metricId": "layer_metric",
            "expectedStatus": "ready",
            "actualStatus": "blocked",
            "reason": "Layer unavailable.",
        },
        {
            "geography": "national/colombia",
            "metricId": "species_metric",
            "expectedStatus": "partial",
            "actualStatus": "derivation_needed",
            "reason": "Species target unavailable.",
        },
    ]


def test_dual_reference_policy_requires_target_dependent_metrics_partial(
    monkeypatch,
):
    definitions = (
        _definition("groups", kind="species_group_coverage"),
        _definition("secured", kind="species_threatened_secured"),
        _definition("richness", kind="species_richness"),
    )
    monkeypatch.setattr(pipeline, "computable_metrics", lambda: definitions)
    geographies = {
        "national": {
            "colombia": {
                "metrics": [
                    {"metricId": "groups", "status": "partial"},
                    {"metricId": "secured", "status": "partial"},
                    {"metricId": "richness", "status": "partial"},
                ]
            }
        }
    }

    assert pipeline._has_complete_required_input_metrics(
        geographies,
        domain="land",
        skip_species=False,
        species_exception_binding={"excluded": 2},
        species_target_policy_kind="dual_reference",
    )


def test_zero_exclusion_exception_keeps_species_ready(monkeypatch):
    """UCS-410: a bound contract that excludes no species is not a caveat.

    Catalog 3.8.0 binds a zero-exclusion contract (8300 of 8300 species).
    Marking every species row partial made the app show a coverage caveat
    3.7.1 never had, so species rows stay ready and partial would be wrong.
    """

    from metric_definitions import computable_metrics as real_definitions
    from metrics_contract import partial_species_exception

    zero = {"catalogTotal": 8300, "availableExpected": 8300, "excluded": 0}
    assert partial_species_exception(zero) is None
    assert partial_species_exception({**zero, "excluded": 2}) is not None
    assert partial_species_exception(None) is None

    definitions = (
        _definition("layer_metric", kind="binary_overlap_area", layer_id="layer"),
        _definition("species_metric", kind="species_group_coverage"),
    )
    monkeypatch.setattr(pipeline, "computable_metrics", lambda: definitions)

    def geographies(species_status):
        return {
            "national": {
                "colombia": {
                    "metrics": [
                        {"metricId": "layer_metric", "status": "ready"},
                        {"metricId": "species_metric", "status": species_status},
                    ]
                }
            }
        }

    assert pipeline._has_complete_required_input_metrics(
        geographies("ready"),
        domain="land",
        skip_species=False,
        species_exception_binding=zero,
    )
    assert not pipeline._has_complete_required_input_metrics(
        geographies("partial"),
        domain="land",
        skip_species=False,
        species_exception_binding=zero,
    )

    species_metric = next(
        d for d in real_definitions() if d.kind == "species_group_coverage"
    )
    from species_target_policy import SpeciesTargetPolicy

    rendered = pipeline.render_national_species_metric(
        species_metric, None, SpeciesTargetPolicy("scalar", 17.0, {}, None), zero
    )
    assert "speciesException" not in (rendered.get("details") or {})
    assert "Partial:" not in (rendered.get("notes") or "")
