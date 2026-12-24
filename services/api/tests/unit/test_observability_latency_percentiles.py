from governance.diagnostics.observability_routes import latency_percentiles


def test_even_count_median_is_the_mean_of_the_middle_two():
    assert latency_percentiles([10, 20, 30, 40])[0] == 25


def test_p95_is_nearest_rank():
    assert latency_percentiles(list(range(1, 11)))[1] == 10  # ceil(9.5) = 10th value
    assert latency_percentiles(list(range(1, 21)))[1] == 19
    assert latency_percentiles([5.0]) == (5.0, 5.0)


def test_no_samples_is_none_not_zero():
    assert latency_percentiles([]) == (None, None)
