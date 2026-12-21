"""pred_range.py - a prediction range ("typically A-B min") around the TD-Dijkstra trip time (ANALYSIS.md 14.6).

    python3 pred_range.py prereg     # write the method + target BEFORE any coverage is computed (never overwrites)
    python3 pred_range.py fit        # nested held-out refits: v2 fitted on ONE corridor's runs (3 per graph)
    python3 pred_range.py evaluate   # held-out coverage on the 24 JICA runs + the shipped band file
    python3 pred_range.py all

REAL data only: the 24 JICA2020 corridor runs (and the one trips.csv trip as a check). Nothing simulated.

METHOD (fixed before looking at coverage; the same text is in results/range14_preregistration.json):
  * target: an 80 % central range for the trip's minutes;
  * form: multiplicative and symmetric in log: [X * exp(-q), X * exp(+q)], X = the TD-Dijkstra prediction, which
    stays the "expected" number (the range does not move the prediction);
  * q (split-conformal rule): the ceil((n + 1) * 0.80)-th smallest of n held-out absolute log errors
    |log(measured / predicted minutes)| in the calibration set;
  * held-out test (nested leave-one-corridor-out): for target corridor c, the calibration set is the 16 runs of
    the other two corridors, each predicted by a v2 refit that saw NEITHER its own corridor NOR c (= fitted on the
    third corridor's 8 runs + GPS2013, start v1). n = 16 -> the 14th smallest. Corridor c's 8 runs are predicted
    by the section-13 fold that held c out (results/td13_loco_params_*_c{c}.json). Covered = |log error| <= q;
  * one pooled band, no group-specific width: no group (into the centre, morning, ...) has >= 10 calibration runs
    in a fold (the section-14 rule), so a wider centre band is not fitted; coverage per group is reported only;
  * verdict rule: k of 24 covered. "reached" if k >= 20 (>= 80 %); "consistent" if 16 <= k <= 19 (two-sided exact
    binomial p >= 0.05 under 80 %; indicative, runs are not independent); "below target" if k <= 15;
  * shipped band (app.py --range): q from all 24 runs' leave-one-corridor-out errors (n = 24 -> the 20th smallest),
    per graph.
"""
import csv
import datetime as dt
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

RES = os.path.join(HERE, "results")
TARGET = 0.80
GRAPHS = ("data_ub_full", "data_osm")
PREREG = os.path.join(RES, "range14_preregistration.json")
BAND_FILE = os.path.join(RES, "range14_band.json")
START = os.path.join(RES, "published_calibration_v1.json")      # v1 saw no JICA run (as the section-13 folds)
N_MIN_GROUP = 10
METHOD = {
    "target_coverage": TARGET,
    "form": "[X*exp(-q), X*exp(+q)], X = TD-Dijkstra minutes (unchanged)",
    "q": "ceil((n+1)*target)-th smallest |log(measured/predicted)| of the n calibration errors (split conformal)",
    "held_out_test": "nested leave-one-corridor-out: calibration = other two corridors' 16 runs, each predicted by a v2 "
                     "refit on the third corridor only (start v1); target corridor predicted by its section-13 fold",
    "groups": "one pooled band; per-group coverage reported only (no group has >= 10 calibration runs per fold)",
    "verdict_rule": "k of 24 covered: reached if k >= 20; consistent if 16..19 (exact binomial two-sided p >= 0.05 "
                    "under 0.80, indicative); below target if k <= 15",
    "shipped": "q from all 24 leave-one-corridor-out errors (n=24 -> 20th smallest), per graph",
}


def conformal_q(abs_err, target=TARGET):
    """The ceil((n+1)*target)-th smallest absolute error; inf if that rank exceeds n."""
    e = np.sort(np.asarray(abs_err, float))
    k = math.ceil((len(e) + 1) * target - 1e-12)
    return float(e[k - 1]) if 1 <= k <= len(e) else math.inf


def band(minutes, q):
    return minutes * math.exp(-q), minutes * math.exp(q)


def covered(measured, predicted, q):
    return abs(math.log(measured / predicted)) <= q + 1e-12


def binom_two_sided(k, n, p):
    """Exact two-sided binomial p (sum of outcomes no more likely than k)."""
    pr = [math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(n + 1)]
    return float(min(1.0, sum(x for x in pr if x <= pr[k] * (1 + 1e-9))))


def verdict(k, n=24):
    if n != 24:
        return "n/a"
    return "reached" if k >= 20 else ("consistent" if k >= 16 else "below target")


# ----------------------------- app side -----------------------------
def load_band(data, path=BAND_FILE):
    """The shipped band for graph folder `data` (its basename), or ValueError if there is none."""
    name = os.path.basename(os.path.normpath(data))
    with open(path, encoding="utf-8") as f:
        b = json.load(f)
    if name not in b.get("graphs", {}):
        raise ValueError(f"no prediction range for {name!r}: the range is calibrated only on "
                         f"{', '.join(sorted(b.get('graphs', {})))} (JICA corridors)")
    return {**b["graphs"][name], "graph": name}


def describe(minutes, b):
    lo, hi = band(minutes, b["q"])
    return (f"  Range : typically {lo:.0f}-{hi:.0f} min (expected {minutes:.0f} min) | {b['target_coverage']:.0%} range, "
            f"calibrated on 24 runs from 3 corridors on 2 days (JICA 2019-2020, weekday peaks); held-out coverage "
            f"{b['heldout_covered']}/{b['heldout_n']}. Not checked for weekends, off-peak or short trips.")


# ----------------------------- experiments -----------------------------
def cmd_prereg():
    if os.path.exists(PREREG):
        print(f"{PREREG} exists; not overwritten")
        return
    with open(PREREG, "w", encoding="utf-8") as f:
        json.dump({"written": dt.datetime.now().isoformat(timespec="seconds"),
                   "note": "written before any coverage was computed (ANALYSIS.md 14.6)", "method": METHOD}, f, indent=1)
    print(f"wrote {PREREG}")


def _single_fit(args):
    """v2 refitted on ONE corridor's 8 runs (+ GPS2013), start v1; TD minutes of all 24 runs with it."""
    data, b = args
    import places as PL
    import rl_router as RR
    import ub_published as UP
    from graph import Graph
    from td_experiments import _jica_rows
    g = Graph().load(f"{data}/nodes.csv", f"{data}/edges.csv")
    S, R = UP.Streets(g, PL.load(data)), UP.Corridors(g)
    path = os.path.join(RES, f"range14_single_params_{data}_c{b}.json")
    if os.path.exists(path):
        p = UP.load_params(path)
    else:
        p = UP.fit_v2(S, R, runs_idx=[i for i, r in enumerate(R.runs) if r["corridor"] == b], x0=UP.load_params(START))
        p.update({"graph": data, "fitted_on_corridor": b, "note": "pred_range.py nested fold; not used by the app"})
        UP.save_params(p, path)
    W = RR.World(g, p, S, sigma_edge=0.0, sigma_day=0.0)
    return [{**{k: r[k] for k in ("corridor", "dir", "season", "period", "start", "end", "measured_min_on_route_km", "td_min")},
             "graph": data, "fitted_on": b} for r in _jica_rows(W, R, f"{data}, fitted on corridor {b} only")]


def cmd_fit():
    import multiprocessing as mp
    jobs = [(d, b) for d in GRAPHS for b in (1, 2, 3)]
    with mp.get_context("fork").Pool(len(jobs)) as P:
        rows = [r for rr in P.map(_single_fit, jobs, chunksize=1) for r in rr]
    write_csv(os.path.join(RES, "range14_single_runs.csv"), rows)
    print("wrote results/range14_single_runs.csv and range14_single_params_*.json")


def _key(r):
    return (int(r["corridor"]), r["dir"], r["season"], r["start"])


def heldout_rows(data):
    """Per run: the held-out TD prediction (section-13 fold), and q of its nested calibration set."""
    with open(os.path.join(RES, "td13_jica_loco_runs.csv"), encoding="utf-8") as f:
        loco = [r for r in csv.DictReader(f) if r["graph"] == data]
    with open(os.path.join(RES, "range14_single_runs.csv"), encoding="utf-8") as f:
        single = [r for r in csv.DictReader(f) if r["graph"] == data]
    nested = {}                                    # (target c) -> abs log errors of the other two corridors' runs
    for c in (1, 2, 3):
        errs = []
        for a in (1, 2, 3):
            if a == c:
                continue
            b = ({1, 2, 3} - {a, c}).pop()        # the fit that saw neither a nor c
            for r in single:
                if int(r["corridor"]) == a and int(r["fitted_on"]) == b:
                    errs.append(abs(math.log(float(r["measured_min_on_route_km"]) / float(r["td_min"]))))
        assert len(errs) == 16, (data, c, len(errs))
        nested[c] = errs
    out = []
    for r in loco:
        c = int(r["corridor"])
        meas, pred = float(r["measured_min_on_route_km"]), float(r["td_min"])
        q = conformal_q(nested[c])
        lo, hi = band(pred, q)
        out.append({"graph": data, "corridor": c, "dir": r["dir"],
                    "direction": "into centre (out)" if r["dir"] == "out" else "from centre (home)",
                    "season": r["season"], "period": r["period"], "start": r["start"], "end": r["end"],
                    "measured_min": meas, "td_min": pred, "log_err": math.log(meas / pred), "q_fold": q,
                    "lo_min": lo, "hi_min": hi, "covered": covered(meas, pred, q),
                    "rel_width_pct": (hi - lo) / pred * 100, "nested_calibration_mean_abs_pct":
                        float(np.mean(np.exp(nested[c]) - 1) * 100)})
    return out, nested


def summarise(rows, label):
    k, n = sum(r["covered"] for r in rows), len(rows)
    lo_miss = sum(1 for r in rows if not r["covered"] and r["measured_min"] < r["lo_min"])
    return {"group": label, "n_runs": n, "covered": k, "coverage": k / n,
            "missed_below_range (faster than range)": lo_miss, "missed_above_range (slower than range)": n - k - lo_miss,
            "mean_rel_width_pct": float(np.mean([r["rel_width_pct"] for r in rows])),
            "binom_two_sided_p_vs_80": binom_two_sided(k, n, TARGET), "too_few": n < N_MIN_GROUP}


def cmd_evaluate():
    if not os.path.exists(PREREG):
        sys.exit("run `pred_range.py prereg` first")
    res, shipped = {"note": "REAL: 24 JICA2020 runs. Nested leave-one-corridor-out (see method). Runs are not "
                            "independent (3 corridors x 2 days x 2 periods x 2 directions): binomial p values are "
                            "indicative only.", "method": METHOD, "graphs": {}}, {}
    all_rows = []
    for data in GRAPHS:
        rows, nested = heldout_rows(data)
        all_rows += rows
        groups = [("all", rows)]
        groups += [(lab, [r for r in rows if r["direction"] == lab]) for lab in ("into centre (out)", "from centre (home)")]
        groups += [(p, [r for r in rows if r["period"] == p]) for p in ("morning", "evening")]
        groups += [(f"corridor {c}", [r for r in rows if r["corridor"] == c]) for c in (1, 2, 3)]
        groups += [(f"{s} day", [r for r in rows if r["season"] == s]) for s in ("summer", "winter")]
        summ = [summarise(rr, lab) for lab, rr in groups]
        k = summ[0]["covered"]
        loco_abs = [abs(r["log_err"]) for r in rows]
        q24 = conformal_q(loco_abs)
        res["graphs"][data] = {"fold_q": {c: conformal_q(nested[c]) for c in (1, 2, 3)}, "summary": summ,
                               "verdict": verdict(k), "shipped_q": q24}
        shipped[data] = {"q": q24, "target_coverage": TARGET, "n_runs": len(rows), "heldout_covered": k,
                         "heldout_n": len(rows), "heldout_verdict": verdict(k),
                         "range_pct": [round((math.exp(-q24) - 1) * 100, 1), round((math.exp(q24) - 1) * 100, 1)]}
        print(f"\n{data}: fold q " + ", ".join(f"c{c} {conformal_q(nested[c]):.3f} (x{math.exp(conformal_q(nested[c])):.3f})"
                                             for c in (1, 2, 3)) + f"; shipped q {q24:.3f} -> range "
              f"{(math.exp(-q24) - 1) * 100:+.1f}% / {(math.exp(q24) - 1) * 100:+.1f}%")
        for s in summ:
            print(f"   {s['group']:22} n={s['n_runs']:2}  covered {s['covered']:2}/{s['n_runs']:<2} ({s['coverage']:.0%})  "
                  f"missed faster {s['missed_below_range (faster than range)']}, slower {s['missed_above_range (slower than range)']}  "
                  f"mean width {s['mean_rel_width_pct']:5.1f}% of X  binom p vs 80% {s['binom_two_sided_p_vs_80']:.3f}"
                  + ("  [too few runs]" if s["too_few"] else ""))
        print(f"   verdict (pre-registered rule): {verdict(k)}")
    res["trip_check"] = trip_check(shipped.get("data_ub_full"))
    print(f"\ntrips.csv check (REAL, 1 trip): {res['trip_check']}")
    write_csv(os.path.join(RES, "range14_coverage_runs.csv"), all_rows)
    with open(os.path.join(RES, "range14_coverage.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, default=str)
    with open(BAND_FILE, "w", encoding="utf-8") as f:
        json.dump({"note": "pred_range.py: 80 % range around the TD-Dijkstra minutes; q from the 24 JICA runs' "
                           "leave-one-corridor-out errors; REAL data, 3 corridors, 2 weekdays, peaks only. "
                           "ANALYSIS.md 14.6.", "method": METHOD, "graphs": shipped}, f, indent=1)
    print("wrote results/range14_coverage_runs.csv, range14_coverage.json, range14_band.json")


def trip_check(b):
    """The one trips.csv trip on data_ub_full: inside the shipped band around TD's prediction? (route unknown)."""
    if not b:
        return None
    import speed_diag as SD
    t = SD.trip_rows()
    return [{"departure": x["departure"], "measured_min": x["measured_min"], "td_min": x["td_min"],
             "range": [round(v, 1) for v in band(x["td_min"], b["q"])],
             "inside": covered(x["measured_min"], x["td_min"], b["q"])} for x in t]


def write_csv(path, rows):
    keys = list(rows[0])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    cmd = (argv or sys.argv[1:] or ["all"])[0]
    cmds = {"prereg": cmd_prereg, "fit": cmd_fit, "evaluate": cmd_evaluate}
    if cmd == "all":
        for f in cmds.values():
            f()
    elif cmd in cmds:
        cmds[cmd]()
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
