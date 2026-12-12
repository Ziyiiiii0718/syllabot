import pytest

from syllabot.stats import bootstrap_ci


def test_bootstrap_ci_brackets_the_mean():
    values = [1.0] * 14 + [0.0] * 6  # mean 0.7
    lo, hi = bootstrap_ci(values, n_resamples=2000, seed=1)
    assert 0.0 <= lo < 0.7 < hi <= 1.0
    # with n=20 a 95% interval for a proportion near 0.7 is roughly +/- 0.2
    assert 0.3 < hi - lo < 0.55


def test_bootstrap_ci_is_reproducible_and_seed_dependent():
    values = [0.0, 0.5, 1.0, 1.0, 0.0, 1.0, 0.5, 1.0]
    assert bootstrap_ci(values, seed=3) == bootstrap_ci(values, seed=3)
    assert bootstrap_ci(values, seed=3) != bootstrap_ci(values, seed=4)


def test_bootstrap_ci_edge_cases():
    assert bootstrap_ci([]) is None
    assert bootstrap_ci([1.0, 0.0], n_resamples=0) is None
    assert bootstrap_ci([1.0, 1.0, 1.0]) == (1.0, 1.0)  # no spread, zero-width interval
    with pytest.raises(ValueError):
        bootstrap_ci([1.0, 0.0], confidence=95)


def test_wider_confidence_gives_wider_interval():
    values = [1.0] * 10 + [0.0] * 10
    lo90, hi90 = bootstrap_ci(values, confidence=0.90)
    lo99, hi99 = bootstrap_ci(values, confidence=0.99)
    assert lo99 <= lo90 and hi99 >= hi90
