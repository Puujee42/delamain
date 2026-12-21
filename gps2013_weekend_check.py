"""gps2013_weekend_check.py - does the v2 model reproduce its OWN 2013 weekend cells? (ANALYSIS.md 14.11)

Nothing is fitted or changed: the default parameters (results/published_calibration.json) are only read.

    python3 gps2013_weekend_check.py          # -> results/gps2013_weekend14.json, results/gps2013_weekend14_cells.csv
                                              #    (never overwritten)
    python3 gps2013_weekend_check.py summary  # read-only: km-weighted ratios from the stored cells

REAL (2013, cars): GPS2013 Table 3 (ub_published.GPS2013; 3 cars, 3 routes, November 2013), weekday and weekend
km/h per road category (1 = main roads near markets, 4 = primary, 5 = secondary/tertiary, 6 = trunk) and window
(morning 07:30-09:30, midday 12:30-14:30, evening 18:00-20:00, night 22:00-24:00). These cells are a FIT source of
v2 (shape), so this is an in-sample check, not a held-out one.

MODEL: v2 default parameters on data_ub_full, clear weather, school term, each cell's window weighted exactly as the
fit weights it (ub_published.target_bands). Speed = total km / total hours over the category's streets.

Compared: the weekend/weekday ratio per cell, model vs GPS2013 (the level factor cancels in a ratio).
Residual = ln(model ratio) - ln(GPS2013 ratio).

Criteria (fixed here before the model side was computed):
  * the fit assumes log noise 0.35 per cell (SIGMA_GPS2013), so a ratio of two cells has noise 0.35 * sqrt(2) = 0.49;
  * "reproduces its 2013 weekend cells" = RMS residual over the 16 cells <= 0.49 AND, in each window, the
    geometric-mean ratio over the 4 categories is on the same side of 1 as GPS2013's (weekend faster / slower).
  * otherwise "does not reproduce": a fit problem to investigate (not fixed in this step).
"""
import csv
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import ub_published as UP  # noqa: E402

RES = os.path.join(HERE, "results")
OUT_JSON = os.path.join(RES, "gps2013_weekend14.json")
OUT_CSV = os.path.join(RES, "gps2013_weekend14_cells.csv")
DATA = "data_ub_full"
NOISE_RATIO = round(UP.SIGMA_GPS2013 * math.sqrt(2), 2)   # 0.49
WD, WE = "workday", "weekend_holiday"


def gps_ratios():
    """{(cat, band): weekend / weekday} from GPS2013 Table 3 (REAL, 2013, cars)."""
    return {(c, b): we / wd for c, by in UP.GPS2013.items() for b, (wd, we) in by.items()}


def geo_mean(xs, w=None):
    """Geometric mean; w: optional weights (e.g. km of street per GPS2013 category)."""
    w = np.ones(len(xs)) if w is None else np.asarray(w, float)
    return float(math.exp(float(np.dot(w, [math.log(x) for x in xs])) / w.sum()))


def weighted_ratios(rows, km, cats=None, bands=("morning", "midday", "evening")):
    """km-weighted geometric-mean weekend/weekday ratio, GPS2013 (REAL) and MODEL, per window and over the given
    windows together. km: {cat: km of street}; cats: the categories used (default all)."""
    cats = set(cats or km)
    rs = [r for r in rows if int(r["cat"]) in cats and r["band"] in bands]
    out = {}
    for key, sel in [(b, [r for r in rs if r["band"] == b]) for b in bands] + [("day", rs)]:
        w = [km[int(r["cat"])] for r in sel]
        out[key] = tuple(geo_mean([float(r[f"{src}_ratio"]) for r in sel], w) for src in ("gps", "model"))
    return out


def compare(model_sp, gps=None, level=1.0):
    """model_sp[(cat, band, day)] -> rows and summary (pure: no I/O, testable)."""
    gps = gps or gps_ratios()
    rows = []
    for (c, b), gr in sorted(gps.items()):
        wd, we = UP.GPS2013[c][b]
        mwd, mwe = model_sp[(c, b, WD)], model_sp[(c, b, WE)]
        mr = mwe / mwd
        rows.append({"cat": c, "band": b,
                     "gps_weekday_kmh": wd, "gps_weekend_kmh": we, "gps_ratio": round(gr, 3),
                     "model_weekday_kmh": round(mwd, 2), "model_weekend_kmh": round(mwe, 2),
                     "model_ratio": round(mr, 3), "ratio_residual_log": round(math.log(mr / gr), 3),
                     "weekday_cell_residual_log": round(math.log(mwd / (wd * level)), 3),
                     "weekend_cell_residual_log": round(math.log(mwe / (we * level)), 3),
                     "same_side_of_1": (mr > 1) == (gr > 1)})
    res = [r["ratio_residual_log"] for r in rows]
    by_band = {}
    for b in UP.BANDS:
        rb = [r for r in rows if r["band"] == b]
        g_gm, m_gm = geo_mean([r["gps_ratio"] for r in rb]), geo_mean([r["model_ratio"] for r in rb])
        by_band[b] = {"gps_geomean_ratio": round(g_gm, 3), "model_geomean_ratio": round(m_gm, 3),
                      "residual_log": round(math.log(m_gm / g_gm), 3), "same_side_of_1": (m_gm > 1) == (g_gm > 1),
                      "gps_cells_weekend_faster": sum(r["gps_ratio"] > 1 for r in rb),
                      "model_cells_weekend_faster": sum(r["model_ratio"] > 1 for r in rb)}
    rms = float(math.sqrt(np.mean(np.square(res))))
    wd_res = [r["weekday_cell_residual_log"] for r in rows]
    we_res = [r["weekend_cell_residual_log"] for r in rows]
    reproduced = rms <= NOISE_RATIO and all(v["same_side_of_1"] for v in by_band.values())
    summary = {"rms_ratio_residual_log": round(rms, 3), "noise_threshold_log": NOISE_RATIO,
               "max_abs_ratio_residual_log": round(max(abs(x) for x in res), 3),
               "cells_same_side_of_1": sum(r["same_side_of_1"] for r in rows), "cells": len(rows),
               "rms_weekday_cell_residual_log": round(float(math.sqrt(np.mean(np.square(wd_res)))), 3),
               "rms_weekend_cell_residual_log": round(float(math.sqrt(np.mean(np.square(we_res)))), 3),
               "by_band": by_band,
               "verdict": "reproduces its 2013 weekend cells" if reproduced else "does NOT reproduce its 2013 weekend cells"}
    return rows, summary


def weekday_midday_vs_morning(rows, km=None):
    """{cat: (GPS2013 weekday midday/morning, model weekday midday/morning)} from the cell rows (REAL 2013 cars vs
    MODEL); the geometric mean over the categories (km-weighted if km is given) under key 'all'. Read from the
    stored cells: no recomputation."""
    cell = {(r["cat"], r["band"]): r for r in rows}
    out = {}
    for c in sorted({r["cat"] for r in rows}):
        md, mo = cell[(c, "midday")], cell[(c, "morning")]
        out[c] = (float(md["gps_weekday_kmh"]) / float(mo["gps_weekday_kmh"]),
                  float(md["model_weekday_kmh"]) / float(mo["model_weekday_kmh"]))
    cs = sorted(out)
    w = [km[c] for c in cs] if km else None
    out["all"] = tuple(geo_mean([out[c][i] for c in cs], w) for i in (0, 1))
    return out


def model_side():
    import places as PL
    from graph import Graph
    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    S = UP.Streets(g, PL.load(DATA))
    P = UP.load_params()
    sp = {}
    for day in (WD, WE):
        for b in UP.BANDS:
            t = S.expected_time(P, UP.p_congestion(P, UP.target_bands(b, P), day, "term", "clear"))
            for c in UP.GPS2013:
                sp[(c, b, day)] = S.avg_speed(t, S.cat[c])
    return sp, P


def main():
    for f in (OUT_JSON, OUT_CSV):
        if os.path.exists(f):
            print(f"{f} exists; not overwritten. Remove it by hand to recompute.")
            return 1
    sp, P = model_side()
    rows, summ = compare(sp, level=P["level"])
    bounds = {k: v for k, v in P["m"].items() if v in (0.0, 2.0)}
    out = {"what": "weekend/weekday ratio per GPS2013 cell: REAL (GPS2013, 2013, cars) vs MODEL (v2 default, "
                   f"{DATA}); in-sample (GPS2013 is a fit source); nothing fitted",
           "params": {"m": P["m"], "level": P["level"], "sources": P["sources"],
                      "demand_means_at_bounds_0_or_2": bounds},
           "summary": summ, "cells": rows}
    with open(OUT_JSON, "w") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    with open(OUT_CSV, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{'cat':>3} {'band':8} {'GPS ratio':>9} {'model':>7} {'resid':>7}  same side")
    for r in rows:
        print(f"{r['cat']:>3} {r['band']:8} {r['gps_ratio']:9.2f} {r['model_ratio']:7.2f} "
              f"{r['ratio_residual_log']:+7.2f}  {r['same_side_of_1']}")
    print(json.dumps(summ, indent=1))
    print(f"demand means at a bound: {bounds}")
    print(f"wrote {OUT_JSON}, {OUT_CSV}")
    return 0


def street_km():
    """{GPS2013 category: km of street on data_ub_full} (the weights of the km-weighted ratios)."""
    import places as PL
    from graph import Graph
    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    S = UP.Streets(g, PL.load(DATA))
    return {c: float(S.dist[m].sum()) for c, m in S.cat.items()}


def load_cells(path=OUT_CSV):
    with open(path) as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["cat"] = int(r["cat"])
    return rows


def summary():
    """Read-only: km-weighted ratios from the stored cells (prints only, writes nothing)."""
    rows, km = load_cells(), street_km()
    print("km of street per GPS2013 category: " + ", ".join(f"{c}: {v:.0f}" for c, v in sorted(km.items())))
    groups = [("all categories, km-weighted", None), ("ordinary primary + secondary (4, 5)", (4, 5)),
              ("market + trunk (1, 6)", (1, 6))]
    print("\nweekend / weekday, geometric mean (REAL GPS2013 2013 cars | MODEL)")
    for lab, cats in groups:
        wr = weighted_ratios(rows, km, cats)
        print(f"  {lab:38} " + "  ".join(f"{k} {v[0]:.2f}|{v[1]:.2f}" for k, v in wr.items()))
    print("\nweekday midday / morning (REAL GPS2013 2013 cars | MODEL)")
    mm = weekday_midday_vs_morning(rows, km)
    for c in sorted(k for k in mm if k != "all"):
        print(f"  category {c}: {mm[c][0]:.2f} | {mm[c][1]:.2f}")
    print(f"  all, km-weighted: {mm['all'][0]:.2f} | {mm['all'][1]:.2f}")
    o = weekday_midday_vs_morning([r for r in rows if r["cat"] in (4, 5)], km)["all"]
    print(f"  ordinary (4, 5), km-weighted: {o[0]:.2f} | {o[1]:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(summary() if sys.argv[1:] == ["summary"] else main())
