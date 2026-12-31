"""Daily lane: exchange rates (ECB reference rates) and energy spot prices (EIA's own API).

Exchange rates are restated as units of local currency per 1 US dollar, so a rise is a weaker
currency. The ECB publishes about 30 currencies on TARGET business days; currencies it does not
quote (the rouble since March 2022, for one) are simply absent, and Headwind says so on the page.
"""
from __future__ import annotations

import csv
import io
import json
import re
import statistics
import urllib.parse
import zipfile

from . import stats

ECB_HIST_ZIP = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
EIA_API = "https://api.eia.gov/v2/{route}/data/"
EIA_MAX_ROWS = 5000                                    # EIA returns at most 5,000 rows of JSON per request

# Currency -> ISO 3166-1 alpha-2 country. EUR is the euro area and gets no single country.
CURRENCY_COUNTRY = {
    "JPY": "JP", "CZK": "CZ", "DKK": "DK", "GBP": "GB", "HUF": "HU", "PLN": "PL", "RON": "RO", "SEK": "SE",
    "CHF": "CH", "ISK": "IS", "NOK": "NO", "TRY": "TR", "AUD": "AU", "BRL": "BR", "CAD": "CA", "CNY": "CN",
    "HKD": "HK", "IDR": "ID", "ILS": "IL", "INR": "IN", "KRW": "KR", "MXN": "MX", "MYR": "MY", "NZD": "NZ",
    "PHP": "PH", "SGD": "SG", "THB": "TH", "ZAR": "ZA", "BGN": "BG", "RUB": "RU", "HRK": "HR",
}

# EIA series id -> what Headwind calls it. The route is the EIA API v2 dataset the series sits in.
ENERGY_SERIES = {
    "RBRTE": {"id": "brent", "name": "Brent crude oil spot price", "unit": "US dollars per barrel",
              "route": "petroleum/pri/spt"},
    "RWTC": {"id": "wti", "name": "WTI crude oil spot price", "unit": "US dollars per barrel",
             "route": "petroleum/pri/spt"},
    "RNGWHHD": {"id": "henry-hub", "name": "Henry Hub natural gas spot price", "unit": "US dollars per million Btu",
                "route": "natural-gas/pri/fut"},
}

FX_HORIZON, FX_WINDOW, FX_FLOOR = 5, 250, 1.0          # 5 business days against a year; at least 1%

# Official exchange rates, monthly average, for the watched countries: the World Bank's Global Economic Monitor
# (WDI API source 15, indicator DPANUSSPB, local currency per US dollar). The ECB quotes only the Philippine peso of
# the 19 watched countries' currencies; GEM gives 15 of them (checked 15 Nov 2026; not Cuba, the Palestinian
# territories, Somalia or South Sudan). Monthly, so one month against five years, at least 2%.
GEM_URL = ("https://api.worldbank.org/v2/country/{iso3}/indicator/DPANUSSPB?source=15&format=json&frequency=M"
           "&mrv=120&per_page=5000")
GEM_HORIZON, GEM_WINDOW, GEM_FLOOR = 1, 60, 2.0
GEM_STALE_MONTHS = 4
GEM_RECENT = 13                                         # months of levels kept, for the market comparison
EN_HORIZON, EN_WINDOW, EN_FLOOR = 5, 250, 5.0          # 5 trading days against a year; at least 5%
KEEP_ROWS = 400


def parse_ecb_zip(body: bytes) -> dict[str, list[tuple[str, float]]]:
    """{currency: [(date, units per USD), ...]} in time order, for currencies quoted on the latest day."""
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        text = zf.read(name).decode("utf-8-sig")
    return parse_ecb_csv(text)


def parse_ecb_csv(text: str) -> dict[str, list[tuple[str, float]]]:
    rows = list(csv.reader(io.StringIO(text)))
    header = [h.strip() for h in rows[0]]
    data = [r for r in rows[1:] if r and r[0].strip()]
    data.sort(key=lambda r: r[0])
    data = data[-KEEP_ROWS:]
    usd_i = header.index("USD")

    def num(s: str) -> float | None:
        try:
            v = float(s)
            return v if v > 0 else None
        except (TypeError, ValueError):
            return None

    out: dict[str, list[tuple[str, float]]] = {}
    last = data[-1]
    for i, cur in enumerate(header):
        if i == 0 or not cur or cur == "USD" or i >= len(last) or num(last[i]) is None:
            continue
        pts = []
        for r in data:
            usd, loc = num(r[usd_i]) if usd_i < len(r) else None, num(r[i]) if i < len(r) else None
            if usd and loc:
                pts.append((r[0].strip(), loc / usd))
        out[cur] = pts
    # The euro itself: euros per US dollar.
    out["EUR"] = [(r[0].strip(), 1.0 / num(r[usd_i])) for r in data if num(r[usd_i])]
    return out


# A day when this many currencies are unusual against the US dollar in the same direction is one common move,
# reported once, not a move of each currency: on 17 Mar 2020 23 of today's 29 currencies were flagged weaker at once,
# and on 14 Apr 2025 11 stronger. Back-test on the ECB's file, 2 Jan 2019 to 26 Nov 2026 (2,025 days): 11 days reach
# 10 in one direction, 7 reach 15, 38 reach 5. The count does not say whose move it is: 11 of the 29 are the euro and
# the currencies of other EU and EFTA countries and the UK (EUROPEAN), which can move together against the dollar on
# their own. On those 11 days 4 to 12 of the flagged currencies were from outside that group (fewest on 14 and
# 15 Apr 2025: 7 of 11 European).
FX_BROAD_MIN = 10
EUROPEAN = frozenset({"EUR", "BGN", "CZK", "DKK", "HRK", "HUF", "PLN", "RON", "SEK", "CHF", "ISK", "NOK", "GBP"})


def measure_fx(series: dict[str, list[tuple[str, float]]]) -> list[dict]:
    """Each currency against the US dollar, measured on its own history. On a day when FX_BROAD_MIN or more of them
    are anomalies in the same direction, each of those carries `common_move` (see broad_move)."""
    out = []
    for cur, pts in sorted(series.items()):
        m = stats.measure(pts, FX_HORIZON, FX_WINDOW, FX_FLOOR)
        if not m:
            continue
        out.append({
            "currency": cur,
            "country": CURRENCY_COUNTRY.get(cur),
            "per_usd": round(m["value"], 6),
            "prior_per_usd": round(m["prior_value"], 6),
            **{k: m[k] for k in ("date", "prior_date", "change_pct", "z", "baseline_n", "flag_rate", "expected", "exceedance", "anomaly")},
            "direction": "weaker" if m["change_pct"] > 0 else "stronger" if m["change_pct"] < 0 else "unchanged",
        })
    latest = max((r["date"] for r in out), default=None)
    for direction in ("weaker", "stronger"):
        same = [r for r in out if r["date"] == latest and r["anomaly"] and r["direction"] == direction]
        if len(same) >= FX_BROAD_MIN:
            for r in same:
                r["common_move"] = True
    return out


def broad_move(fx: list[dict]) -> dict | None:
    """The US dollar against every currency quoted on the latest day: how many were unusual in each direction (each
    against its own history, `measure_fx`), the median currency's change per US dollar, and, on a dollar-wide day,
    the currencies that moved together (`common_move`) and how many of those are EUROPEAN. A positive median is a
    stronger dollar. None without rates."""
    latest = max((r["date"] for r in fx or []), default=None)
    rows = [r for r in fx or [] if r["date"] == latest]
    if not rows:
        return None
    common = sorted(r["currency"] for r in rows if r.get("common_move"))
    weaker = sum(1 for r in rows if r.get("anomaly") and r["direction"] == "weaker")
    stronger = sum(1 for r in rows if r.get("anomaly") and r["direction"] == "stronger")
    median = statistics.median(r["change_pct"] for r in rows)
    dollar = None
    if common:
        dollar = "stronger" if next(r for r in rows if r.get("common_move"))["direction"] == "weaker" else "weaker"
    return {"date": latest, "prior_date": min(r["prior_date"] for r in rows), "quoted": len(rows),
            "flagged_weaker": weaker, "flagged_stronger": stronger, "median_change_pct": round(median, 2),
            "broad": bool(common), "dollar": dollar, "currencies": common,
            "european": sum(1 for c in common if c in EUROPEAN)}


def gem_url(iso3s) -> str:
    return GEM_URL.format(iso3=";".join(sorted(iso3s)))


def parse_gem(body: bytes | str) -> tuple[dict[str, list[tuple[str, float]]], str | None]:
    """({ISO3: [(YYYY-MM, units per USD), ...]}, the World Bank's lastupdated date). A reply with no rows, or one
    cut into pages, is an error."""
    doc = json.loads(body)
    if not isinstance(doc, list) or len(doc) < 2 or not isinstance(doc[1], list) or not isinstance(doc[0], dict):
        raise ValueError(f"World Bank GEM reply has no data rows: {str(doc)[:120]}")
    meta = doc[0]
    if int(meta.get("pages") or 1) > 1:
        raise ValueError(f"World Bank GEM reply cut into {meta.get('pages')} pages")
    out: dict[str, list[tuple[str, float]]] = {}
    for r in doc[1]:
        iso3 = (r.get("country") or {}).get("id")
        m = re.fullmatch(r"(\d{4})M(\d{2})", str(r.get("date") or ""))
        v = r.get("value")
        if not iso3 or not m or v is None:
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if v > 0:
            out.setdefault(iso3, []).append((f"{m.group(1)}-{m.group(2)}", v))
    if not out:
        raise ValueError("World Bank GEM reply has no values")
    for pts in out.values():
        pts.sort()
    return out, meta.get("lastupdated")


def measure_gem(series: dict[str, list[tuple[str, float]]], iso3_to_cc: dict[str, str], today_period: str) -> list[dict]:
    out = []
    for iso3, pts in sorted(series.items()):
        cc = iso3_to_cc.get(iso3)
        # A fall to a fifth is zeros cut from the currency, never a gain: held back (stats.unit_fall). The World
        # Bank's bolivar falls from 2,061 to 37 per US dollar between June and August 2024.
        m = stats.measure(pts, GEM_HORIZON, GEM_WINDOW, GEM_FLOOR, hold=stats.unit_fall) if cc else None
        if not m:
            continue
        months_old = (int(today_period[:4]) - int(m["date"][:4])) * 12 + int(today_period[5:7]) - int(m["date"][5:7])
        stale = months_old > GEM_STALE_MONTHS
        out.append({
            "country": cc, "iso3": iso3, "per_usd": round(m["value"], 6), "prior_per_usd": round(m["prior_value"], 6),
            "period": m["date"], "prior_period": m["prior_date"],
            **{k: m[k] for k in ("change_pct", "held", "z", "baseline_n", "flag_rate", "expected", "exceedance")},
            "direction": None if m["held"] else "weaker" if m["change_pct"] > 0 else "stronger" if m["change_pct"] < 0 else "unchanged",
            "months_old": months_old, "stale": stale, "anomaly": bool(m["anomaly"] and not stale),
            "recent": [[d, round(v, 6)] for d, v in pts[-GEM_RECENT:]],
        })
    return out


def eia_routes() -> dict[str, list[str]]:
    """{route: [series id, ...]}: one request per EIA dataset."""
    out: dict[str, list[str]] = {}
    for sid, meta in ENERGY_SERIES.items():
        out.setdefault(meta["route"], []).append(sid)
    return out


def eia_url(route: str, series_ids: list[str], start: str) -> str:
    """The request without the API key. The key is added only when the request is sent, so it
    never reaches the raw-copy index, the snapshot or an error message."""
    q = [("frequency", "daily"), ("data[0]", "value"), ("start", start),
         ("sort[0][column]", "period"), ("sort[0][direction]", "asc"), ("offset", "0"), ("length", str(EIA_MAX_ROWS))]
    q += [("facets[series][]", s) for s in series_ids]
    return EIA_API.format(route=route) + "?" + urllib.parse.urlencode(q, safe="[]")


def parse_eia_json(body: bytes | str, wanted: list[str]) -> dict[str, list[tuple[str, float]]]:
    """{series id: [(date, value), ...]} in time order. EIA gives values as strings and leaves a
    missing day out or blank. A series that comes back empty, or a reply cut off at the row limit,
    is an error, never a quiet gap."""
    doc = json.loads(body)
    resp = doc.get("response")
    if not isinstance(resp, dict) or not isinstance(resp.get("data"), list):
        raise ValueError(f"EIA reply has no data rows: {str(doc.get('error') or list(doc))[:120]}")
    rows = resp["data"]
    try:
        total = int(resp.get("total") or len(rows))
    except (TypeError, ValueError):
        total = len(rows)
    if total > len(rows):
        raise ValueError(f"EIA reply cut short: {len(rows)} of {total} rows")
    out: dict[str, list[tuple[str, float]]] = {s: [] for s in wanted}
    for r in rows:
        sid = r.get("series")
        if sid not in out:
            continue
        try:
            out[sid].append((str(r["period"]), float(r["value"])))
        except (KeyError, TypeError, ValueError):
            pass
    for sid, pts in out.items():
        if not pts:
            raise ValueError(f"EIA reply has no rows for series {sid}")
        pts.sort()
    return out


def measure_energy(series: dict[str, list[tuple[str, float]]]) -> list[dict]:
    out = []
    for sid, meta in ENERGY_SERIES.items():
        m = stats.measure(series.get(sid) or [], EN_HORIZON, EN_WINDOW, EN_FLOOR)
        if not m:
            continue
        out.append({**{k: v for k, v in meta.items() if k != "route"}, "eia_series": sid,
                    "price": m["value"], "prior_price": m["prior_value"],
                    **{k: m[k] for k in ("date", "prior_date", "change_pct", "z", "baseline_n", "flag_rate", "expected", "exceedance", "anomaly")}})
    return out
