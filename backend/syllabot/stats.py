"""Bootstrap confidence intervals for eval metrics.

Every metric we report is a mean of one number per question (recall@5 is a mean of 0/1 hits,
MRR a mean of 1/rank, and so on). With 30-50 questions that mean is noisy, so each one gets a
percentile bootstrap interval: resample the questions with replacement many times, recompute the
mean each time, and take the middle 95% of those means.

Read the interval as "how much this number could move with a different set of questions like
these". Two systems whose intervals overlap a lot are not clearly different. (For comparing two
systems on the same questions a paired bootstrap is tighter; see the stage 2 TODO in eval/README.md.)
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
