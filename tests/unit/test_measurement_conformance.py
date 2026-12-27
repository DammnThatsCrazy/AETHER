"""Registry-wide measurement conformance and immutable correction coordinates."""
import pytest

from repositories.measurement_results_repo import MeasurementResultsRepository
from shared.common.common import BadRequestError
from shared.measurement.compute import rate_result
from shared.measurement.contracts import MeasurementResult
from shared.measurement.registry import METRIC_REGISTRY
from shared.measurement.validators import MeasurementValidationError
from shared.measurement.value_states import ValueState, requires_value


@pytest.mark.parametrize("metric", sorted(METRIC_REGISTRY))
def test_registry_contract(metric):
    definition = METRIC_REGISTRY[metric]
    row = dict(tenant_id="t", metric_name=metric, metric_version=definition.version,
               unit=definition.unit, context_hash="context")
    for state in ValueState:
        value = 0 if requires_value(state) else None
        MeasurementResult(**row, value_state=state, value=value)
        with pytest.raises(MeasurementValidationError):
            MeasurementResult(**row, value_state=state, value=0 if value is None else None)
    invalid = [{"unit": "other"}, {"metric_version": "bogus"}, {"value": True},
               {"sufficiency": {"met": False}}, {"context_hash": " "},
               {"uncertainty": {"method": "test", "lower": 1, "upper": 0}}]
    if definition.lower is not None:
        invalid.append({"value": definition.lower - 1})
    if definition.upper is not None:
        invalid.append({"value": definition.upper + 1})
    for change in invalid:
        with pytest.raises(MeasurementValidationError):
            MeasurementResult(**{**row, "value": 0, "value_state": "observed", **change})


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), True, "no", None])
def test_invalid_rate_inputs_degrade(bad):
    for a, b in [(bad, 100), (1, bad)]:
        value, state, band, _ = rate_result(a, b, metric_name="conversion_rate")
        assert value is band is None and state == ValueState.DEGRADED


@pytest.mark.asyncio
async def test_rejected_correction_is_atomic_and_cannot_overwrite_another_tenant():
    repo = MeasurementResultsRepository()
    row = dict(tenant_id="a", metric_name="conversion_rate", metric_version="1", unit="ratio",
               context_hash="window-1", value=0.5, value_state="observed")
    prior = await repo.insert_result(row)
    other = await repo.insert_result({**row, "tenant_id": "b"})
    for change in [{"metric_name": "email_open_rate"}, {"unit": "count"}, {"context_hash": "other"},
                   {"value": 1.1}, {"metric_version": "2"}, {"id": prior["id"]}, {"id": other["id"]}]:
        with pytest.raises(BadRequestError):
            await repo.supersede("a", prior["id"], {**row, **change}, reason="late arrival")
        assert await repo.get("a", prior["id"]) == prior
        assert await repo.get("b", other["id"]) == other
    assert not await repo.list_restatements("a")
