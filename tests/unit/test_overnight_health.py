from __future__ import annotations

import pytest

from fx_agent.health.overnight import (
    HealthCheck,
    HealthReport,
    Severity,
    _max,
    _SEVERITY_RANK,
)


@pytest.mark.unit
def test_severity_rank_orders_correctly():
    """OK < INFO < WARNING < CRITICAL — needed so `overall` aggregates right."""
    assert _SEVERITY_RANK[Severity.OK] < _SEVERITY_RANK[Severity.INFO]
    assert _SEVERITY_RANK[Severity.INFO] < _SEVERITY_RANK[Severity.WARNING]
    assert _SEVERITY_RANK[Severity.WARNING] < _SEVERITY_RANK[Severity.CRITICAL]


@pytest.mark.unit
@pytest.mark.parametrize(
    "a, b, expected",
    [
        (Severity.OK, Severity.INFO, Severity.INFO),
        (Severity.WARNING, Severity.INFO, Severity.WARNING),
        (Severity.WARNING, Severity.CRITICAL, Severity.CRITICAL),
        (Severity.OK, Severity.OK, Severity.OK),
        (Severity.CRITICAL, Severity.WARNING, Severity.CRITICAL),
    ],
)
def test_max_severity(a: Severity, b: Severity, expected: Severity):
    assert _max(a, b) == expected


@pytest.mark.unit
def test_health_check_serialises_with_str_enum():
    c = HealthCheck(name="x", severity=Severity.WARNING, message="m", details={"k": 1})
    # StrEnum coerces cleanly into JSON / dict
    assert str(c.severity) == "warning"


@pytest.mark.unit
def test_health_report_overall_aggregates():
    """The driver sets `overall` by max-ing every check."""
    checks = [
        HealthCheck("a", Severity.OK, "ok"),
        HealthCheck("b", Severity.WARNING, "warn"),
        HealthCheck("c", Severity.INFO, "info"),
    ]
    overall = Severity.OK
    for c in checks:
        overall = _max(overall, c.severity)
    assert overall == Severity.WARNING

    checks.append(HealthCheck("d", Severity.CRITICAL, "bad"))
    overall = Severity.OK
    for c in checks:
        overall = _max(overall, c.severity)
    assert overall == Severity.CRITICAL


@pytest.mark.unit
def test_health_report_as_dict_round_trip():
    r = HealthReport(
        started_at="2026-05-31T03:00:00+00:00",
        finished_at="2026-05-31T03:00:05+00:00",
        duration_s=5.1,
        overall=Severity.WARNING,
        summary="OVERNIGHT WARN: 1 warning",
        checks=[
            HealthCheck("loop_heartbeat", Severity.OK, "fresh", {"age_s": 30}),
            HealthCheck("fred_divergence", Severity.WARNING, "drifted", {"per_pair": {"EUR_USD": 60.0}}),
        ],
    )
    d = r.as_dict()
    assert d["overall"] == "warning"
    assert d["summary"].startswith("OVERNIGHT WARN")
    assert len(d["checks"]) == 2
    assert d["checks"][0]["severity"] == "ok"
    assert d["checks"][1]["severity"] == "warning"
