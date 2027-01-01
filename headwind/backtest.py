"""The designation-batch rule run over every dated batch of every list that gives dates: what it marks, what it misses
and what it marks that was not among the list's largest rounds.

Each batch is scored the way batches.py scores a new one, against the BATCH_WINDOW designation dates before it. Two
rules are compared: z alone, which was the whole rule until headwind-1.15, and z or rank, the rule since. There is no
outside record of which rounds were large, so the yardstick is the list itself: a list's largest rounds are the largest
LARGE_SHARE of its scored batches by size, at least LARGE_MIN of them, and every batch tied with the smallest of those.
A hit is one of these that the rule marks, a miss one that it does not, and a false alarm any other batch it marks.

Limits, printed with the result (LIMITS): the batches are counted from today's files, the yardstick looks back from
today, and the rank rule was chosen with these lists in view.
"""
from __future__ import annotations

import math
from collections import Counter

from headwind import batches, sanctions, stats

LARGE_SHARE = 0.02
LARGE_MIN = 3
MIN_SCORED = stats.MIN_BASELINE     # a list with fewer scored batches than this is counted as not tested

RULES = {"z": f"z of {stats.Z_ANOMALY:g} or more on the logarithm of the batch size",
         "z_or_rank": f"z of {stats.Z_ANOMALY:g} or more, or larger than the 95th percentile of the earlier batch sizes"}
LIMITS = [
    "Batches are counted from the lists as they stand today. An entry since removed is missing from its batch, so an "
    "older batch can look smaller than it was.",
    "The largest rounds are picked looking back from today. A batch that was the largest of its time can count as a "
    "false alarm because later rounds were larger.",
    "The rank rule was chosen after the miss of 16 December 2026 and with these lists in view, so this is a check on "
    "the past and not a test on new data.",
    "Every batch is scored as if all its entries reached the file together. A round that the publisher adds in parts is "
    "scored on each part.",
]
# What the z rule did with the largest round it met while it ran alone.
MISSED = {"change": "eu-fsf:20261216T2116", "list": "eu-fsf", "seen": "2026-12-16", "designation_date": "2026-10-12",
          "added": 1569, "batch_size": 1646, "z": 3.16, "marked": False, "method_version": "headwind-1.12"}


def test_list(dates: dict[str, str | None]) -> dict:
    """Both rules over one list's batches. `dates` is the designation date of each entry on the list now."""
    sizes = Counter(d for d in dates.values() if d)
    days = sorted(sizes)
    rows = []
    for i, day in enumerate(days):
        s = batches.score(sizes[day], [sizes[d] for d in days[max(0, i - batches.BATCH_WINDOW):i]])
        if s["z"] is not None:
            rows.append({"date": day, "size": sizes[day], "z": s["z"], "share_as_large": s["share_as_large"],
                         "marked_by": s["rules"]})
    out = {"dated_entries": sum(sizes.values()), "batches": len(days), "scored": len(rows),
           "first_scored": rows[0]["date"] if rows else None, "last_scored": rows[-1]["date"] if rows else None}
    if len(rows) < MIN_SCORED:
        return {**out, "tested": False}
    k = max(LARGE_MIN, math.ceil(len(rows) * LARGE_SHARE))
    line = sorted((r["size"] for r in rows), reverse=True)[k - 1]
    for r in rows:
        r["large"] = r["size"] >= line
    marked = {"z": [r for r in rows if "z" in r["marked_by"]], "z_or_rank": [r for r in rows if r["marked_by"]]}
    n_large = sum(r["large"] for r in rows)
    result = {}
    for rule, hit in marked.items():
        hits = sum(r["large"] for r in hit)
        result[rule] = {"marked": len(hit), "hits": hits, "misses": n_large - hits, "false_alarms": len(hit) - hits}
    return {**out, "tested": True, "large_from": line, "large": n_large, "result": result,
            "shown": [r for r in rows if r["large"] or r["marked_by"]]}


def run(sanctions_state: dict, screening_state: dict) -> dict:
    """The back-test over the run state the two lanes keep (tools/headwind.py, screening.compare)."""
    lists = []
    for list_id, st in (sanctions_state or {}).items():
        dates = {**(st.get("listing_dates") or {}), **(st.get("vessel_dates") or {})}
        # OFAC's dates are of its ships only and are the day an entry was created, so it has no dated batches.
        if list_id == "ofac-sdn" or not dates:
            continue
        lists.append({"id": list_id, "name": sanctions.LISTS[list_id]["name"], **test_list(dates)})
    for abbr, lst in sorted(((screening_state or {}).get("lists") or {}).items()):
        dates = {i: (d or [None])[0] for i, d in (lst.get("entry_dates") or {}).items()}
        if any(dates.values()):
            lists.append({"id": abbr, "name": lst.get("name"), **test_list(dates)})
    done = [l for l in lists if l["tested"]]
    total = {"lists": len(done), "scored": sum(l["scored"] for l in done), "large": sum(l["large"] for l in done),
             "result": {rule: {k: sum(l["result"][rule][k] for l in done)
                               for k in ("marked", "hits", "misses", "false_alarms")} for rule in RULES}}
    return {"rules": RULES, "floor": batches.BATCH_FLOOR, "window": batches.BATCH_WINDOW,
            "yardstick": f"A list's largest rounds are the largest {LARGE_SHARE:.0%} of its scored batches by size, at "
                         f"least {LARGE_MIN}, with every batch tied with the smallest of them.",
            "limits": LIMITS, "missed": MISSED, "total": total, "lists": lists}


def summary(result: dict) -> dict:
    """The same without the rows, for the page's snapshot."""
    return {**{k: result[k] for k in ("total", "missed", "limits", "yardstick")},
            "lists": [{k: v for k, v in l.items() if k != "shown"} for l in result["lists"]]}
