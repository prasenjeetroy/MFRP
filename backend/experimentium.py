"""Experimentium: random experiments you can run and chart."""

import random

MAX_TRIALS = 200_000
MAX_POINTS = 400  # how many points we send back for a chart


class ExperimentError(ValueError):
    """Raised for bad experiment settings."""


def _rng(seed):
    if seed in (None, ""):
        return random.Random(), None
    try:
        seed = int(seed)
    except (TypeError, ValueError):
        raise ExperimentError("Seed must be a whole number") from None
    return random.Random(seed), seed


def _trials(n, maximum=MAX_TRIALS):
    try:
        n = int(n)
    except (TypeError, ValueError):
        raise ExperimentError("Number of trials must be a whole number") from None
    if not 1 <= n <= maximum:
        raise ExperimentError(f"Number of trials must be between 1 and {maximum:,}")
    return n


def _checkpoints(n):
    """Up to MAX_POINTS evenly spread trial numbers, always ending at n."""
    if n <= MAX_POINTS:
        return set(range(1, n + 1))
    return {max(1, round(i * n / MAX_POINTS)) for i in range(1, MAX_POINTS + 1)}


def coin_flips(n, p_heads=0.5, seed=None) -> dict:
    n = _trials(n)
    try:
        p_heads = float(p_heads)
    except (TypeError, ValueError):
        raise ExperimentError("Chance of heads must be a number") from None
    if not 0 <= p_heads <= 1:
        raise ExperimentError("Chance of heads must be between 0 and 1")
    rng, seed = _rng(seed)
    marks = _checkpoints(n)
    heads, series, longest, run, last = 0, [], 0, 0, None
    for i in range(1, n + 1):
        flip = rng.random() < p_heads
        heads += flip
        run = run + 1 if flip == last else 1
        last = flip
        longest = max(longest, run)
        if i in marks:
            series.append({"x": i, "y": heads / i})
    return {"trials": n, "heads": heads, "tails": n - heads, "proportion": heads / n,
            "expected": p_heads, "longest_streak": longest, "series": series, "seed": seed}


def dice(n, dice_count=2, seed=None) -> dict:
    n = _trials(n)
    try:
        dice_count = int(dice_count)
    except (TypeError, ValueError):
        raise ExperimentError("Number of dice must be a whole number") from None
    if not 1 <= dice_count <= 10:
        raise ExperimentError("Number of dice must be between 1 and 10")
    rng, seed = _rng(seed)
    counts = {s: 0 for s in range(dice_count, 6 * dice_count + 1)}
    for _ in range(n):
        counts[sum(rng.randint(1, 6) for _ in range(dice_count))] += 1

    # Exact probabilities of each total, built up one die at a time.
    ways = {0: 1}
    for _ in range(dice_count):
        nxt = {}
        for total, w in ways.items():
            for face in range(1, 7):
                nxt[total + face] = nxt.get(total + face, 0) + w
        ways = nxt
    outcomes = 6 ** dice_count
    bars = [{"total": s, "count": c, "observed": c / n, "expected": ways[s] / outcomes}
            for s, c in counts.items()]
    return {"trials": n, "dice": dice_count, "bars": bars, "seed": seed}


def monte_carlo_pi(n, seed=None) -> dict:
    n = _trials(n)
    rng, seed = _rng(seed)
    marks = _checkpoints(n)
    inside, series, sample = 0, [], []
    for i in range(1, n + 1):
        x, y = rng.random(), rng.random()
        hit = x * x + y * y <= 1
        inside += hit
        if len(sample) < 1500:
            sample.append([round(x, 4), round(y, 4), hit])
        if i in marks:
            series.append({"x": i, "y": 4 * inside / i})
    return {"trials": n, "inside": inside, "estimate": 4 * inside / n,
            "series": series, "sample": sample, "seed": seed}


def random_walk(steps, walkers=3, seed=None) -> dict:
    steps = _trials(steps, 20_000)
    try:
        walkers = int(walkers)
    except (TypeError, ValueError):
        raise ExperimentError("Number of walkers must be a whole number") from None
    if not 1 <= walkers <= 3:
        raise ExperimentError("Number of walkers must be between 1 and 3")
    rng, seed = _rng(seed)
    marks = _checkpoints(steps)
    paths = []
    for _ in range(walkers):
        pos, path = 0, [{"x": 0, "y": 0}]
        for i in range(1, steps + 1):
            pos += 1 if rng.random() < 0.5 else -1
            if i in marks:
                path.append({"x": i, "y": pos})
        paths.append({"final": pos, "series": path})
    return {"steps": steps, "walkers": walkers, "paths": paths,
            "expected_distance": round((2 * steps / 3.141592653589793) ** 0.5, 2),
            "seed": seed}
