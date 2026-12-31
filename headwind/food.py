"""Monthly lane: the FAO Food Price Index, and WFP food prices by market for the watched countries.

FAO revises earlier months, so every collect keeps the latest twelve months as issued in the
snapshot ("as_issued"); a later reader can see what the number was on the day.
WFP prices are nominal, in local currency. Each country's figure is the median three-month change
across its market-and-commodity price series, judged against that country's own past medians, so
a country with chronic inflation is not flagged for being itself.
"""
from __future__ import annotations

import csv
import io
import re
import statistics
from collections import defaultdict

from . import stats

FAO_PAGE = "https://www.fao.org/worldfoodsituation/foodpricesindex/en/"
FAO_CSV_FALLBACK = ("https://www.fao.org/media/docs/worldfoodsituationlibraries/wfs-library/"
                    "food_price_indices_data.csv?download=true")
HDX_SEARCH = "https://data.humdata.org/api/3/action/package_search?fq=name:wfp-food-prices-for-*&rows=300"

FAO_COLUMNS = {
    "Food Price Index": ("ffpi", "FAO Food Price Index"),
    "Cereals": ("cereals", "FAO Cereal Price Index"),
    "Oils": ("oils", "FAO Vegetable Oil Price Index"),
    "Dairy": ("dairy", "FAO Dairy Price Index"),
    "Meat": ("meat", "FAO Meat Price Index"),
    "Sugar": ("sugar", "FAO Sugar Price Index"),
}
FAO_HORIZON, FAO_WINDOW, FAO_FLOOR = 1, 120, 2.0       # one month against ten years; at least 2%
WFP_HORIZON, WFP_WINDOW, WFP_FLOOR = 3, 60, 10.0       # three months against five years; at least 10%
WFP_MIN_SERIES = 5
RUN_COUNTS = "level"    # what rise_run counts since headwind-1.11: months the price level rose (a kept reading says so)
MARKETS_COUNT = "series"     # `markets` counts the markets behind the reading (before headwind-1.13: any the file held)
WFP_STALE_MONTHS = 4
IFPA_METHOD = "fao-sdg-2c1"   # a kept reading without fao_ifpa is from before the indicator: read its file again
# WFP's files also carry exchange rates by market ("Exchange rate" or "Exchange rate (unofficial)", local currency
# per US dollar). They are read on their own (measure_wfp_fx), never as a food price: one month against five years,
# at least 5%, from one market up (Lebanon's file has only Beirut).
WFPFX_HORIZON, WFPFX_WINDOW, WFPFX_FLOOR = 1, 60, 5.0
WFPFX_MIN_SERIES = 1
WFPFX_SPLIT = 1.5      # markets whose rates differ by more than this ratio are not one market (Yemen's two rials)


def is_fx_row(r: dict) -> bool:
    return (r.get("commodity") or "").strip().lower().startswith("exchange rate")

MONTHS = {m: i + 1 for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"])}


def fao_csv_url(page_html: str) -> str:
    m = re.search(r'href="([^"]*food_price_indices_data\.csv[^"]*)"', page_html)
    return m.group(1).replace("&amp;", "&") if m else FAO_CSV_FALLBACK


def fao_release_dates(page_html: str) -> list[str]:
    """ISO dates from "Monthly release dates for 2026: 9 January, 6 February, ..."."""
    text = re.sub(r"<[^>]+>", " ", page_html)
    out = []
    for m in re.finditer(r"release dates for (\d{4})\s*:\s*([^.]+)\.", text, flags=re.I):
        year = int(m.group(1))
        for d, mon in re.findall(r"(\d{1,2})\s+([A-Za-z]+)", m.group(2)):
            if mon.lower() in MONTHS:
                out.append(f"{year:04d}-{MONTHS[mon.lower()]:02d}-{int(d):02d}")
    return sorted(set(out))


def parse_fao_csv(text: str) -> dict[str, list[tuple[str, float]]]:
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    hi = next(i for i, r in enumerate(rows) if r and r[0].strip() == "Date")
    header = [h.strip() for h in rows[hi]]
    out: dict[str, list[tuple[str, float]]] = {c: [] for c in FAO_COLUMNS if c in header}
    for r in rows[hi + 1:]:
        if not r or not re.fullmatch(r"\d{4}-\d{2}", r[0].strip()):
            continue
        for col in out:
            try:
                out[col].append((r[0].strip(), float(r[header.index(col)])))
            except (ValueError, IndexError):
                pass
    return out


def _rules(z_anomaly: bool, rr: dict) -> list[str]:
    """Which rules fired: "z", "rank" (top 5% of its own history), "run" (six or more rises in a row)."""
    return [r for r, hit in (("z", z_anomaly), ("rank", rr["rank"]), ("run", rr["run"])) if hit]


def measure_fao(series: dict[str, list[tuple[str, float]]]) -> list[dict]:
    out = []
    for col, (sid, name) in FAO_COLUMNS.items():
        pts = series.get(col) or []
        m = stats.measure(pts, FAO_HORIZON, FAO_WINDOW, FAO_FLOOR)
        if not m:
            continue
        values = [v for _, v in pts]
        # The run rule counts months in which the index itself rose, whatever the horizon of the change scored.
        level_runs = stats.rise_runs(stats.changes(values, 1))
        kept = [(c, r) for c, r in zip(stats.changes(values, FAO_HORIZON), level_runs) if c is not None]
        ch, runs = [c for c, _ in kept], [r for _, r in kept]
        lo, hi = max(0, len(ch) - FAO_HORIZON - FAO_WINDOW), len(ch) - FAO_HORIZON
        base = ch[lo:hi]
        rr = stats.rank_run(ch[-1], base, FAO_FLOOR / 100.0, runs[-1], runs[lo:hi])
        ups = [1 for a, b in zip(pts[-121:-1], pts[-120:]) if b[1] > a[1]]
        out.append({
            "id": sid, "name": name, "period": m["date"], "value": m["value"], "prior_period": m["prior_date"],
            "prior_value": m["prior_value"],
            **{k: m[k] for k in ("change_pct", "z", "baseline_n", "expected", "exceedance")},
            "flag_rate": rr["flag_rate_rules"] if rr["flag_rate_rules"] is not None else m["flag_rate"],
            "rules": _rules(m["anomaly"], rr), "rise_run": rr["rise_run"],
            "rank_share_above": rr["rank_share_above"],
            "anomaly": bool(m["anomaly"] or rr["rank"] or rr["run"]),
            "rose_share_120m": round(len(ups) / max(1, min(120, len(pts) - 1)), 3),
            "as_issued": [{"period": d, "value": v} for d, v in pts[-12:]],
        })
    return out


def next_period(period: str) -> str:
    y, m = int(period[:4]), int(period[5:7])
    return f"{y + (m == 12):04d}-{(m % 12) + 1:02d}"


# ---- WFP food prices by market (HDX) ----

def hdx_resources(search_json: dict) -> dict[str, dict]:
    """{ISO3: {url, last_modified, dataset}} for every per-country WFP price file HDX lists."""
    out = {}
    for pkg in (search_json.get("result") or {}).get("results") or []:
        for res in pkg.get("resources") or []:
            m = re.fullmatch(r"wfp_food_prices_([a-z]{3})\.csv", (res.get("url") or "").rsplit("/", 1)[-1])
            if m:
                out[m.group(1).upper()] = {
                    "url": res["url"],
                    "last_modified": res.get("last_modified") or pkg.get("last_modified"),
                    "dataset": f"https://data.humdata.org/dataset/{pkg.get('name')}",
                }
    return out


def _shift(period: str, n: int) -> str:
    y, m = int(period[:4]), int(period[5:7]) - n
    while m < 1:
        y, m = y - 1, m + 12
    return f"{y:04d}-{m:02d}"


def _months_old(period: str, today_period: str) -> int:
    return (int(today_period[:4]) - int(period[:4])) * 12 + int(today_period[5:7]) - int(period[5:7])


def _monthly(csv_text: str, keep) -> tuple[dict, set, set]:
    """({series key: {month: mean price}}, markets, commodity names) for the rows `keep` accepts."""
    by_series: dict[tuple, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    markets, names = set(), set()
    for r in csv.DictReader(io.StringIO(csv_text.lstrip("﻿"))):
        if not keep(r):
            continue
        date = (r.get("date") or "")[:7]
        if not re.fullmatch(r"\d{4}-\d{2}", date) or "forecast" in (r.get("priceflag") or "").lower():
            continue
        try:
            price = float(r.get("price") or "")
        except ValueError:
            continue
        if price <= 0:
            continue
        key = (r.get("market_id") or r.get("market"), r.get("commodity_id") or r.get("commodity"),
               r.get("unit"), r.get("pricetype"), r.get("currency"))
        by_series[key][date].append(price)
        markets.add(key[0])
        names.add((r.get("commodity") or "").strip())
    monthly = {k: {d: statistics.fmean(v) for d, v in months.items()} for k, months in by_series.items()}
    return monthly, markets, names


def _level_runs(monthly: dict, periods: list[str], min_series: int) -> dict[str, int]:
    """{month: how many months in a row, up to and including it, prices rose on the month before}. A month's
    prices rose when the median one-month change across the series priced in both months is above zero; a month
    with fewer than `min_series` such series, with no month before it, or with a jump to a new unit
    (stats.unit_jump), starts the count over."""
    runs: dict[str, int] = {}
    for p in periods:
        prev = _shift(p, 1)
        ch = [m[p] / m[prev] - 1.0 for m in monthly.values() if p in m and prev in m and m[prev] > 0]
        med = statistics.median(ch) if len(ch) >= min_series else 0.0
        rose = med > 0 and not stats.unit_jump(med)
        runs[p] = runs.get(prev, 0) + 1 if rose else 0
    return runs


def _unit_jumps(monthly: dict, min_series: int) -> dict[str, float]:
    """{month: ratio to the month before} for the months in which the median price jumped to a new unit."""
    out: dict[str, float] = {}
    for p in sorted({d for m in monthly.values() for d in m}):
        prev = _shift(p, 1)
        ch = [m[p] / m[prev] - 1.0 for m in monthly.values() if p in m and prev in m and m[prev] > 0]
        if len(ch) >= min_series and stats.unit_jump(statistics.median(ch)):
            out[p] = 1.0 + statistics.median(ch)
    return out


def _median_reading(monthly: dict, horizon: int, window: int, floor_pct: float, min_series: int,
                    rank_run: bool = False, hold=None):
    """The latest month's median change across series, scored against the country's own earlier medians:
    (period, median, series, share rising, score) or None. `hold(month, median)` true means that month's median is a
    new unit in the file, not a move: it never enters the baseline, and when it is the latest the median comes back
    as None and the score carries `held`."""
    periods = sorted({d for m in monthly.values() for d in m})
    medians: list[tuple[str, float, int, float]] = []
    for p in periods:
        prev = _shift(p, horizon)
        ch = [m[p] / m[prev] - 1.0 for m in monthly.values() if p in m and prev in m and m[prev] > 0]
        if len(ch) >= min_series:
            medians.append((p, statistics.median(ch), len(ch), sum(1 for c in ch if c > 0) / len(ch)))
    if not medians:
        return None
    period, med, n, up_share = medians[-1]
    if hold:
        jumped = {p for p, m, _, _ in medians if hold(p, m)}
        medians = [x for x in medians if x[0] not in jumped]
    # Baseline: the country's own medians, ending `horizon` months before the latest, so none overlaps it.
    cutoff = _shift(period, horizon)
    base_periods = [p for p, _, _, _ in medians if p <= cutoff][-window:]
    base = [m for p, m, _, _ in medians if p <= cutoff][-window:]
    if hold and period in jumped:
        return period, None, n, None, {**stats.held_score(len(base)), "held": stats.held(med)}
    sc = stats.score(med, base, floor_pct / 100.0)
    if rank_run:  # food only: a rank and a run-length rule beside z (stats.rank_run)
        runs = _level_runs(monthly, periods, min_series)
        rr = stats.rank_run(med, base, floor_pct / 100.0, runs.get(period, 0), [runs.get(p, 0) for p in base_periods])
        sc = {**sc, "rules": _rules(sc["anomaly"], rr), "rise_run": rr["rise_run"],
              "rank_share_above": rr["rank_share_above"],
              "flag_rate": rr["flag_rate_rules"] if rr["flag_rate_rules"] is not None else sc["flag_rate"],
              "anomaly": bool(sc["anomaly"] or rr["rank"] or rr["run"])}
    return period, med, n, up_share, sc


def _pct1(change: float | None) -> float | None:
    return None if change is None else round(change * 100.0, 1)


def ifpa_summary(monthly: dict, period: str, min_series: int = WFP_MIN_SERIES) -> dict | None:
    """FAO's price-anomaly indicator (stats.ifpa) on every series priced in `period`, summed up the way FAO sums
    its own: as shares in each class, never as one averaged value. None when fewer than `min_series` series have
    the five years the indicator needs. It stands beside the range test and never sets `anomaly`."""
    jumps = _unit_jumps(monthly, min_series)
    got = [stats.ifpa(m, period, jumps) for m in monthly.values() if period in m]
    vals = [g["ifpa"] for g in got if g]
    if len(vals) < min_series:
        return None
    n = len(vals)
    return {
        "method": IFPA_METHOD, "series": n, "median": round(statistics.median(vals), 2),
        "share_high": round(sum(1 for v in vals if v >= stats.IFPA_HIGH) / n, 2),
        "share_moderate": round(sum(1 for v in vals if stats.IFPA_MODERATE <= v < stats.IFPA_HIGH) / n, 2),
    }


def _markets_behind(monthly: dict, period: str) -> int:
    """How many markets carry the series behind a reading: those priced in `period` and WFP_HORIZON months before."""
    prev = _shift(period, WFP_HORIZON)
    return len({k[0] for k, m in monthly.items() if period in m and prev in m})


def measure_wfp(csv_text: str, today_period: str) -> dict | None:
    """One country's food reading from its WFP price file, or None when it holds too few series. Exchange-rate
    rows are left out (since headwind-1.6); measure_wfp_fx reads them."""
    monthly, _, _ = _monthly(csv_text, lambda r: not is_fx_row(r))
    if not monthly:
        return None
    got = _median_reading(monthly, WFP_HORIZON, WFP_WINDOW, WFP_FLOOR, WFP_MIN_SERIES, rank_run=True,
                          hold=lambda _, change: stats.unit_jump(change))
    if not got:
        return None
    period, med, n, up_share, sc = got
    months_old = _months_old(period, today_period)
    stale = months_old > WFP_STALE_MONTHS
    return {
        "period": period, "median_change_pct": _pct1(med), "held": sc.get("held"), "series": n,
        "markets": _markets_behind(monthly, period),
        "share_rising": None if up_share is None else round(up_share, 2), "z": sc["z"], "baseline_n": sc["baseline_n"],
        "flag_rate": sc["flag_rate"], "expected": sc.get("expected"), "exceedance": sc.get("exceedance"),
        "months_old": months_old, "stale": stale,
        "rules": sc.get("rules", []), "rise_run": sc.get("rise_run"), "rank_share_above": sc.get("rank_share_above"),
        "run_counts": RUN_COUNTS, "markets_count": MARKETS_COUNT,
        "fao_ifpa": ifpa_summary(monthly, period),
        "anomaly": bool(sc["anomaly"] and not stale),
    }


def measure_wfp_fx(csv_text: str, today_period: str) -> dict | None:
    """One country's market exchange rate from its WFP price file (local currency per US dollar; a rise is a
    weaker currency): the median one-month change across markets, against the country's own earlier medians, and
    the range of rates in the latest month. None when the file has no exchange-rate rows. A fall to a fifth is held
    back as a new unit (stats.unit_fall). A rise that large is held back only when the file's food prices jump in the
    same month, because a currency can lose that much."""
    monthly, _, names = _monthly(csv_text, is_fx_row)
    if not monthly:
        return None
    food_jumps: dict[str, float] | None = None

    def hold(month: str, change: float) -> bool:
        nonlocal food_jumps
        if not stats.unit_jump(change):
            return False
        if food_jumps is None:
            food_jumps = _unit_jumps(_monthly(csv_text, lambda r: not is_fx_row(r))[0], WFP_MIN_SERIES)
        return stats.unit_fall(change) or month in food_jumps

    got = _median_reading(monthly, WFPFX_HORIZON, WFPFX_WINDOW, WFPFX_FLOOR, WFPFX_MIN_SERIES, hold=hold)
    if not got:
        return None
    period, med, n, up_share, sc = got
    levels = sorted(m[period] for m in monthly.values() if period in m)
    low, high = levels[0], levels[-1]
    months = sorted({d for m in monthly.values() for d in m})[-13:]
    recent = [[d, round(statistics.median(m[d] for m in monthly.values() if d in m), 4)] for d in months]
    # The split test month by month, so a comparison with the official rate is never made on a month whose
    # markets were two currencies, whatever the latest month shows.
    split_months = []
    for d in months:
        lv = [m[d] for m in monthly.values() if d in m and m[d] > 0]
        if len(lv) > 1 and max(lv) / min(lv) > WFPFX_SPLIT:
            split_months.append(d)
    months_old = _months_old(period, today_period)
    stale = months_old > WFP_STALE_MONTHS
    return {
        "period": period, "median_change_pct": _pct1(med), "held": sc.get("held"), "markets": n,
        "per_usd_median": round(statistics.median(levels), 4), "per_usd_low": round(low, 4),
        "per_usd_high": round(high, 4),
        # Markets far apart are separate currencies in all but name (Yemen: Aden's and Sana'a's rials), so no single
        # level, and no comparison with an official rate, is given for them.
        "split": bool(low > 0 and high / low > WFPFX_SPLIT),
        "unofficial": any("unofficial" in x.lower() for x in names), "labels": sorted(names),
        "direction": None if med is None else "weaker" if med > 0 else "stronger" if med < 0 else "unchanged",
        "share_weaker": None if up_share is None else round(up_share, 2), "z": sc["z"], "baseline_n": sc["baseline_n"],
        "flag_rate": sc["flag_rate"], "expected": sc.get("expected"), "exceedance": sc.get("exceedance"),
        "months_old": months_old, "stale": stale,
        "anomaly": bool(sc["anomaly"] and not stale),
        "recent": recent, "split_months": split_months,
    }
