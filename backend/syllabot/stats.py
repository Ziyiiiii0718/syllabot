"""Bootstrap confidence intervals for eval metrics.

Every metric we report is a mean of one number per question (recall@5 is a mean of 0/1 hits,
MRR a mean of 1/rank, and so on). With 30-50 questions that mean is noisy, so each one gets a
percentile bootstrap interval: resample the questions with replacement many times, recompute the
mean each time, and take the middle 95% of those means.

Read the interval as "how much this number could move with a different set of questions like
these". Two systems whose intervals overlap a lot are not clearly different. To compare two systems on
the same questions, use paired_bootstrap_diff below, which is much tighter.
"""

from __future__ import annotations

import numpy as np

DEFAULT_RESAMPLES = 2000
DEFAULT_CONFIDENCE = 0.95


def bootstrap_ci(
    values: list[float],
    n_resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int | None = 0,
) -> tuple[float, float] | None:
    """Percentile bootstrap interval for the mean of `values`.

    Returns None when there is nothing to resample (no values, or n_resamples <= 0).
    A fixed default seed keeps the numbers identical between runs of the same eval.
    """
    if not values or n_resamples <= 0:
        return None
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence must be between 0 and 1, got {confidence}")
    x = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(x), size=(n_resamples, len(x)))
    means = x[idx].mean(axis=1)
    alpha = (1.0 - confidence) / 2.0
    lo, hi = np.quantile(means, [alpha, 1.0 - alpha])
    return float(lo), float(hi)


def paired_bootstrap_diff(
    a: list[float],
    b: list[float],
    n_resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int | None = 0,
) -> tuple[float, float, float] | None:
    """Mean of (b - a) over the same questions, with a paired percentile bootstrap interval.

    a and b are per-question scores of two systems on the same questions, in the same order.
    Resampling questions (not each system separately) cancels out how hard each question is,
    so the interval is much tighter than comparing two separate intervals. If it excludes 0,
    system b is better (or worse) on questions like these.

    Returns (diff, low, high), or None when there is nothing to compare.
    """
    if len(a) != len(b):
        raise ValueError(f"paired samples need the same length, got {len(a)} and {len(b)}")
    if not a or n_resamples <= 0:
        return None
    d = np.asarray(b, dtype=float) - np.asarray(a, dtype=float)
    lo, hi = bootstrap_ci(list(d), n_resamples=n_resamples, confidence=confidence, seed=seed)
    return float(d.mean()), lo, hi
