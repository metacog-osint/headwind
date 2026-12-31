"""One anomaly measure for every Headwind series: the latest change against the series' own past changes.

For a series of (date, value) points in time order:
- change    = value now / value `horizon` observations ago - 1
- baseline  = the same change computed at each of the `window` observations before that, none of
              which overlaps the latest change
- z         = (change - median(baseline)) / (1.4826 * MAD(baseline))

The median and the median absolute deviation (MAD) are used in place of the mean and standard
deviation because price changes have fat tails: one past spike inflates a standard deviation
enough to hide the next one. 1.4826 scales the MAD to a standard deviation for normal data.

A series is an anomaly when |z| >= Z_ANOMALY and |change| >= the lane's floor. The floor stops a
pegged or very quiet series (a large z on a 0.05% move) from being flagged. For the same reason the
scale is never allowed below floor / Z_ANOMALY, so a nearly constant baseline cannot produce a z in
the hundreds.
flag_rate is the share of the baseline's own changes that the same rule would have flagged: how
often this series trips the rule in ordinary times.
The baseline is rolling. A fixed baseline is not kept yet (see doctrine/method.md).
"""
from __future__ import annotations

import math
import statistics

Z_ANOMALY = 3.5
MIN_BASELINE = 24
# A level this many times the earlier one, or this small a part of it, is read as a new unit or currency in the
# source's file and not as a price. In WFP's files for the 18 watched countries it has (30 Dec 2026), the median
# three-month food change is 0.40 to 2.64 times in 4,456 country-months; market exchange rates move 0.50 to 1.93
# times in a month (885 country-months).
UNIT_JUMP = 5.0


def unit_fall(change: float) -> bool:
    """A fall to a fifth or less. For units of a currency per US dollar this is the mark zeros cut from a currency
    leave. The rise is not tested: an official rate can be devalued that far (Lebanon's, 9.9 times in February 2023)."""
    return 1.0 + change <= 1.0 / UNIT_JUMP


def unit_jump(change: float) -> bool:
    """A move by UNIT_JUMP either way: for food prices, whose median has never come near it."""
    return unit_fall(change) or 1.0 + change >= UNIT_JUMP


def held(change: float) -> dict:
    """What a held-back reading keeps in place of its change."""
    return {"ratio": round(1.0 + change, 6), "limit_ratio": UNIT_JUMP}


def held_score(baseline_n: int) -> dict:
    """`score` for a reading whose change is held back: nothing is scored and it is never an anomaly."""
    return {"z": None, "baseline_n": baseline_n, "flag_rate": None, "expected": None, "exceedance": None,
            "anomaly": False}


def changes(values: list[float], horizon: int) -> list[float | None]:
    """Simple change over `horizon` steps for each index (None where it can't be computed)."""
    out: list[float | None] = []
    for i, v in enumerate(values):
        if i < horizon or values[i - horizon] is None or v is None or values[i - horizon] <= 0:
            out.append(None)
        else:
            out.append(v / values[i - horizon] - 1.0)
    return out


def exceedance(value: float, base: list[float], centre: float) -> float:
    """The share of the baseline at least as far from its centre as `value`, counting this reading: (k + 1) / (n + 1),
    rounded up, so it is never finer than one in n + 1 (contract revision 2.1, `signal.exceedance`)."""
    k = sum(1 for b in base if abs(b - centre) >= abs(value - centre))
    return min(1.0, math.ceil((k + 1) / (len(base) + 1) * 10000) / 10000)


def score(value: float, base: list[float], floor: float) -> dict:
    """z, anomaly flag and flag_rate for `value` against `base`; `floor` is in the same units as value."""
    z = rate = expected = rarity = None
    if len(base) >= MIN_BASELINE:
        med = statistics.median(base)
        expected, rarity = round(med * 100.0, 2), exceedance(value, base, med)
        scale = max(1.4826 * statistics.median(abs(b - med) for b in base), floor / Z_ANOMALY)
        if scale > 0:
            z = (value - med) / scale
            rate = sum(1 for b in base if abs((b - med) / scale) >= Z_ANOMALY and abs(b) >= floor) / len(base)
    return {
        "z": None if z is None else round(z, 2),
        "baseline_n": len(base),
        "flag_rate": None if rate is None else round(rate, 3),
        "expected": expected,        # the baseline's median, in percent
        "exceedance": rarity,
        "anomaly": bool(z is not None and abs(z) >= Z_ANOMALY and abs(value) >= floor),
    }


RANK_TOP = 0.05      # food lanes: a rise in the top 5% of the series' own baseline
RUN_MIN = 6          # food lanes: the price level has risen this many months in a row


def rise_runs(steps: list[float | None]) -> list[int]:
    """For each one-month step of a level (its change on the month before), how many steps in a row up to and
    including it were rises (above zero). A fall, no change or a missing month (None) starts the count over."""
    out, run = [], 0
    for s in steps:
        run = run + 1 if (s is not None and s > 0) else 0
        out.append(run)
    return out


def rank_run(value: float, base: list[float], floor: float, run: int, base_runs: list[int] | None = None) -> dict:
    """Two rules beside z for the food lanes (16 Nov 2026, from the 15 Nov suite review: Sudan's food prices rose a
    median 50% in three months, one of the highest readings in five years, and z could not flag it because the
    baseline itself trends and has fat tails).

    rank: value is above the 95th percentile of `base` and a rise of at least `floor`.
    run:  the price level rose in each of the last `run` months, `run` is RUN_MIN or more, and value is a rise of
          at least `floor`. `run` counts rises in the level (rise_runs), never in `value`: a change that grows from
          -5% to -1% is a level still falling. Until 9 Dec 2026 the count was taken over the changes themselves, so
          it counted months in which the change grew.
    flag_rate_rules is how often z, rank or run would have fired on the baseline's own readings (rank judged against
    the same baseline); `base_runs` gives the run at each of them, in the same order."""
    out = {"rank_share_above": None, "rank": False, "rise_run": run, "run": False, "flag_rate_rules": None}
    out["run"] = bool(run >= RUN_MIN and value >= floor)
    if len(base) >= MIN_BASELINE:
        cut = statistics.quantiles(base, n=20)[-1]
        out["rank_share_above"] = round(sum(1 for b in base if b > value) / len(base), 3)
        out["rank"] = bool(value > cut and value >= floor)
        med = statistics.median(base)
        scale = max(1.4826 * statistics.median(abs(b - med) for b in base), floor / Z_ANOMALY)
        fired = 0
        for j, b in enumerate(base):
            z_hit = scale > 0 and abs((b - med) / scale) >= Z_ANOMALY and abs(b) >= floor
            r_hit = b > cut and b >= floor
            n_hit = bool(base_runs) and j < len(base_runs) and base_runs[j] >= RUN_MIN and b >= floor
            fired += 1 if (z_hit or r_hit or n_hit) else 0
        out["flag_rate_rules"] = round(fired / len(base), 3)
    return out


IFPA_GAMMA = 0.4         # FAO's weight on the quarterly part; the annual part takes the rest
IFPA_MIN_YEARS = 5       # the year analysed and at least four earlier years of the same calendar month
IFPA_MODERATE, IFPA_HIGH = 0.5, 1.0


def _months_back(period: str, n: int) -> str:
    y, m = int(period[:4]), int(period[5:7]) - n
    while m < 1:
        y, m = y - 1, m + 12
    return f"{y:04d}-{m:02d}"


def weighted_mean_sd(xs: list[float]) -> tuple[float, float]:
    """Mean and standard deviation of `xs` (in time order) with weights 1, 2, ... n, so a later year counts for
    more. The standard deviation is FAO's form: sum of w(x - mean)^2 over ((n - 1) / n) times the sum of w."""
    n = len(xs)
    ws = range(1, n + 1)
    total = sum(ws)
    mean = sum(w * x for w, x in zip(ws, xs)) / total
    var = sum(w * (x - mean) ** 2 for w, x in zip(ws, xs)) / ((n - 1) / n * total)
    return mean, math.sqrt(var)


def ifpa(monthly: dict[str, float], period: str, jumps: dict[str, float] | None = None) -> dict | None:
    """FAO's Indicator of Food Price Anomalies (SDG indicator 2.c.1, equations 1 to 3 of its metadata sheet of
    29 July 2024) for one monthly price series at `period` ("YYYY-MM").

    growth    = (price now / price k months before) ^ (1 / k) - 1, for k = 3 (quarterly) and k = 12 (annual)
    part      = (growth this year - weighted mean) / weighted standard deviation, both taken over the same
                calendar month in every year of the series up to and including this one
    indicator = 0.4 * quarterly part + 0.6 * annual part

    FAO reads 0.5 to under 1 as moderately high and 1 or more as abnormally high. None when the series has no
    price in a month the latest growth needs, fewer than IFPA_MIN_YEARS years of either growth rate for this
    calendar month, or no spread in them. Three choices are Headwind's, because FAO's documents leave them open or
    the data forces them: the year weights are 1, 2, ... n (FAO says "increasing time weights" and gives none);
    prices are nominal (FAO deflates them, and allows nominal prices); the volatility deflator of FAO's 2015
    paper, which the metadata sheet does not carry, is not applied.

    `jumps` ({month: ratio to the month before}) are the months the whole file changed unit. A growth rate whose two
    prices are in different units is not used."""
    def same_unit(earlier: str, later: str) -> bool:
        net = math.prod(r for m, r in (jumps or {}).items() if earlier < m <= later)
        return not unit_jump(net - 1.0)

    year, month = int(period[:4]), period[5:7]
    years = sorted({int(p[:4]) for p in monthly if p[5:7] == month and int(p[:4]) <= year})
    parts = {}
    for name, k in (("quarterly", 3), ("annual", 12)):
        rates = {}
        for y in years:
            p = f"{y:04d}-{month}"
            now, then = monthly.get(p), monthly.get(_months_back(p, k))
            if now and then and now > 0 and then > 0 and same_unit(_months_back(p, k), p):
                rates[y] = (now / then) ** (1.0 / k) - 1.0
        if year not in rates or len(rates) < IFPA_MIN_YEARS:
            return None
        mean, sd = weighted_mean_sd([rates[y] for y in sorted(rates)])
        if sd < 1e-9:
            return None
        parts[name] = (rates[year] - mean) / sd
    value = IFPA_GAMMA * parts["quarterly"] + (1.0 - IFPA_GAMMA) * parts["annual"]
    return {"ifpa": value, "quarterly": parts["quarterly"], "annual": parts["annual"]}


def measure(points: list[tuple[str, float]], horizon: int, window: int, floor_pct: float, hold=None) -> dict | None:
    """Latest change, its robust z-score against the rolling baseline, and whether it counts as an anomaly.
    `hold(change)` true means the change is a new unit, not a move: it is left out of the baseline, and when it is
    the latest, `change_pct` is None and `held` says how large it was."""
    if len(points) <= horizon:
        return None
    values = [v for _, v in points]
    ch = changes(values, horizon)
    latest = ch[-1]
    if latest is None:
        return None
    base = [c for c in ch[max(0, len(ch) - horizon - window): len(ch) - horizon]
            if c is not None and not (hold and hold(c))]
    is_held = bool(hold and hold(latest))
    return {
        "date": points[-1][0],
        "value": values[-1],
        "prior_date": points[-1 - horizon][0],
        "prior_value": values[-1 - horizon],
        "change_pct": None if is_held else round(latest * 100.0, 2),
        **(held_score(len(base)) if is_held else score(latest, base, floor_pct / 100.0)),
        "held": held(latest) if is_held else None,
    }
