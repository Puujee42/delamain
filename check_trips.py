"""check_trips.py - where is the assumed model wrong? (Week XVI follow-up)

    python3 check_trips.py trips.csv                      # real trips (see log_trip.py)
    python3 check_trips.py trips.csv --out results/trip_check.csv
    python3 check_trips.py --synthetic hidden_var --n 200 # SYNTHETIC self-test, NOT data

For every trip the model predicts E[minutes] = sum_c P(c | evidence) t(c) (the Week XVI
calendar network with its ASSUMED tables, or --model xiii / none). The residual is

    r = 100 * (observed / predicted - 1)   [%; + means the trip took LONGER than predicted]

The trips are then split by situation (day type, time, school, weather, weekday, Friday
evening, heating season Nov-Feb, near the centre, trip length, share of local streets,
congestion seen). For each group the script reports the mean residual and the difference
to all OTHER trips with a 95% CI (normal approximation, Welch standard error). A group is
FLAGGED when the difference is larger than --min-effect (default 5 %) AND stays
significant after a Holm correction over all tested groups (family-wise 5 %): the model
is systematically off there, and the advice says which knob to look at. A group that is
significant only without the correction is listed as 'possible' - collect more trips.

Why the difference to the rest and not the group mean itself: a uniform bias (all trips
8 % slow) is one problem - base speeds / base congestion - and is reported once at the
top; it should not make every group look 'wrong'.

Why Holm: ~27 groups are tested; with plain 95% CIs about one of them is 'wrong' by
chance in every run (checked on SYNTHETIC trips drawn from the assumed network itself).
Caveats printed with the result: groups overlap (a snowy Friday evening is in three
groups), and a group with fewer than --min-n trips is listed as 'too few'.
"""
import argparse
import csv
import datetime as dt
import math
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import calendar_ub as cal  # noqa: E402
import places as PL  # noqa: E402
import traffic_bn as BN  # noqa: E402
import trips as TR  # noqa: E402
from graph import Graph, haversine_km  # noqa: E402
from traffic import LEVEL, road_class  # noqa: E402

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
NEAR_KM = 2.5

# factor -> advice when a group of it is flagged
ADVICE = {
    "overall": "Every trip is off in the same direction: fix base speeds / base congestion first "
               "(measure 10-20 main roads); the network cannot repair a uniform bias.",
    "day": "The demand table P(R | T, D, S) is off for this day type: learn it (calibrate.py, EM) - no new variable needed.",
    "time": "The demand table is off for this time of day: learn it (calibrate.py, EM).",
    "school": "The school-term effect is off: learn P(R | T, D, S) (calibrate.py, EM).",
    "weather": "P(C | R, W) is off for this weather: learn it (calibrate.py, EM).",
    "weekday": "One weekday differs from the others of its day type: the network has no weekday variable - "
               "consider splitting 'workday' (e.g. Friday) in calendar_ub.py.",
    "friday_evening": "Friday evenings differ: add Friday (or 'before a weekend') as its own day type.",
    "season": "The heating / smog season differs: add a season variable (Nov-Feb) as a parent of demand or congestion.",
    "near_centre": "Trips near the centre differ: raise base congestion of central roads, or add a 'zone' variable.",
    "length": "Short and long trips differ: check base speeds and the signal delay (they dominate short / long trips).",
    "local_share": "Trips on local streets differ: the road-class sensitivity k is off (calibrate.py fits k).",
    "seen": "The congestion you saw and the predicted time disagree: the level times t(c) (SHIFT, k) are off.",
}


def node_xy(g, n):
    v = g.nodes[n]
    return v[1], v[2]


def local_share(lt, trip):
    """Share (0..1) of the medium-level route length on local streets."""
    path, _ = lt.route(trip["src"], trip["dst"], "medium")
    es = lt.edges(path, "medium")
    tot = sum(e["distance_km"] for e in es) or 1.0
    return sum(e["distance_km"] for e in es if road_class(e["speed_kmh"], e.get("highway")) == "local") / tot


def features(g, lt, trip):
    """The situation labels of one trip ({factor: value})."""
    ev = trip["evidence"]
    when = cal.parse_departure(trip["departure"]) if trip.get("departure") else None
    a, b = node_xy(g, trip["src"]), node_xy(g, trip["dst"])
    centre = TR.CENTRE
    near = min(haversine_km(*a, *centre), haversine_km(*b, *centre)) <= NEAR_KM
    km = haversine_km(*a, *b)
    ls = local_share(lt, trip)
    f = {
        "day": ev.get("day"), "time": ev.get("time"), "school": ev.get("school"), "weather": ev.get("weather"),
        "near_centre": "yes" if near else "no",
        "length": "< 4 km" if km < 4 else "4-8 km" if km < 8 else ">= 8 km",
        "local_share": "< 25 %" if ls < 0.25 else "25-50 %" if ls < 0.5 else ">= 50 %",
        "seen": trip.get("level") or None,
    }
    if when:
        f["weekday"] = WEEKDAYS[when.weekday()]
        f["friday_evening"] = "yes" if (when.weekday() == 4 and ev.get("time") == "evening_peak") else "no"
        f["season"] = "Nov-Feb" if when.month in (11, 12, 1, 2) else "Mar-Oct"
    return f


def mean(xs):
    return sum(xs) / len(xs)


def diff_stats(xs, ys=None):
    """(estimate, standard error) of mean(xs), or of mean(xs) - mean(ys) (Welch)."""
    def v(z):
        m = mean(z)
        return sum((a - m) ** 2 for a in z) / max(1, len(z) - 1) / len(z)
    if ys is None:
        return mean(xs), math.sqrt(v(xs))
    return mean(xs) - mean(ys), math.sqrt(v(xs) + v(ys))


def p_value(est, se):
    """Two-sided p of est / se under N(0, 1)."""
    return 1.0 if se <= 0 else math.erfc(abs(est / se) / math.sqrt(2))


def holm(ps):
    """Holm-adjusted p-values (same order as ps)."""
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    adj, run = [0.0] * len(ps), 0.0
    for k, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - k) * ps[i]))
        adj[i] = run
    return adj


def get_model(name):
    return {"xvi": BN.CalendarBN, "xiii": BN.WeatherTimeBN, "none": BN.NoNetwork}[name]()


def analyse(g, trips, lt=None, model="xvi", min_n=10, min_effect=5.0, alpha=0.05):
    """Residuals per group. Returns dict(overall, groups, coverage, n, model)."""
    lt = lt or TR.LevelTimes(g)
    m = get_model(model)
    rows = []
    for t in trips:
        t = dict(t)
        t.setdefault("times", lt.times(t))
        pred = BN.predict_minutes(m, t)
        rows.append(dict(trip=t, pred=pred, r=100 * (t["observed"] / pred - 1), f=features(g, lt, t)))
    allr = [x["r"] for x in rows]
    est, se = diff_stats(allr)
    overall = dict(n=len(rows), mean=est, lo=est - 1.96 * se, hi=est + 1.96 * se, p=p_value(est, se),
                   flag=p_value(est, se) < alpha and abs(est) > min_effect,
                   rmse_min=math.sqrt(mean([(x["pred"] - x["trip"]["observed"]) ** 2 for x in rows])))
    groups = []
    for fac in ADVICE:
        if fac == "overall":
            continue
        vals = Counter(x["f"].get(fac) for x in rows if x["f"].get(fac) is not None)
        if len(vals) < 2:
            continue
        for v in sorted(vals, key=str):
            ins = [x["r"] for x in rows if x["f"].get(fac) == v]
            out = [x["r"] for x in rows if x["f"].get(fac) not in (None, v)]
            gr = dict(factor=fac, value=v, n=len(ins), mean=mean(ins), diff=None, lo=None, hi=None,
                      p=None, p_holm=None, flag=False, possible=False)
            if len(ins) >= min_n and len(out) >= min_n:
                d, se = diff_stats(ins, out)
                gr.update(diff=d, lo=d - 1.96 * se, hi=d + 1.96 * se, p=p_value(d, se))
            groups.append(gr)
    tested = [gr for gr in groups if gr["p"] is not None]
    for gr, pa in zip(tested, holm([gr["p"] for gr in tested])):
        big = abs(gr["diff"]) > min_effect
        gr["p_holm"] = pa
        gr["flag"] = big and pa < alpha
        gr["possible"] = big and gr["p"] < alpha and not gr["flag"]
    cov = Counter((x["trip"]["evidence"].get("time"), x["trip"]["evidence"].get("day"),
                   x["trip"]["evidence"].get("school")) for x in rows)
    label = {"xvi": "Week XVI calendar network", "xiii": "Week XIII weather x time network",
             "none": "no network"}[model]
    return dict(overall=overall, groups=groups, coverage=cov, n=len(rows), model=m.source, label=label, rows=rows,
                min_n=min_n, min_effect=min_effect)


def report(res, synthetic=False, file=None):
    file = file or sys.stdout
    p = lambda *a: print(*a, file=file)  # noqa: E731
    tag = "SYNTHETIC trips - a self-test of this script, NOT measurements. " if synthetic else ""
    o = res["overall"]
    p(f"{tag}{res['n']} trips, model: {res['label']} ({res['model']})")
    p("residual r = 100*(observed/predicted - 1) %;  + = slower than predicted")
    p(f"\nOverall: mean r {o['mean']:+.1f} %  (95% CI {o['lo']:+.1f} .. {o['hi']:+.1f}),  RMSE {o['rmse_min']:.1f} min"
      + ("   <-- FLAGGED" if o["flag"] else ""))
    if o["flag"]:
        if any(g["flag"] for g in res["groups"]):
            p("  -> Part or all of this comes from the FLAGGED situations below: fix those first, then check again.")
        else:
            p("  -> " + ADVICE["overall"])
    p(f"\n{'factor':15} {'group':13} {'n':>4} {'mean r':>8} {'vs rest':>8} {'95% CI of diff':>17}")
    last = None
    for gr in res["groups"]:
        fac = gr["factor"] if gr["factor"] != last else ""
        last = gr["factor"]
        if gr["diff"] is None:
            p(f"{fac:15} {str(gr['value']):13} {gr['n']:>4} {gr['mean']:>+7.1f}%  too few (< {res['min_n']} trips)")
            continue
        p(f"{fac:15} {str(gr['value']):13} {gr['n']:>4} {gr['mean']:>+7.1f}% {gr['diff']:>+7.1f}% "
          f"{gr['lo']:>+7.1f} .. {gr['hi']:>+5.1f}"
          + ("  <-- FLAGGED" if gr["flag"] else "  (possible)" if gr["possible"] else ""))
    flagged = [g for g in res["groups"] if g["flag"]]
    p(f"\nFlagged ({len(flagged)}; |diff| > {res['min_effect']:.0f} % and significant after Holm correction):")
    if not flagged:
        p("  none - no situation differs clearly from the rest (with this many trips).")
    seen = set()
    nvals = Counter(g["factor"] for g in res["groups"])
    for gr in sorted(flagged, key=lambda g: (-abs(g["diff"]), g["diff"] < 0)):
        if nvals[gr["factor"]] == 2 and gr["factor"] in seen:
            continue  # yes/no factor: the other side is the same finding with the sign flipped
        p(f"  {gr['factor']} = {gr['value']}: {gr['diff']:+.1f} % vs the rest (n = {gr['n']})")
        if gr["factor"] not in seen:
            p(f"    -> {ADVICE[gr['factor']]}")
            seen.add(gr["factor"])
    tested = sum(g["diff"] is not None for g in res["groups"])
    poss = sorted({f"{g['factor']} = {g['value']}" for g in res["groups"] if g["possible"]})
    if poss:
        p("Possible (significant only without the correction - collect more trips before acting): " + "; ".join(poss))
    p(f"\nNotes: {tested} groups tested (Holm-corrected); groups overlap "
      "(a flag on 'Fri' and on 'friday_evening' can be the same trips).")
    miss = [k for k in cal_rows() if res["coverage"].get(k, 0) < res["min_n"]]
    p(f"Demand-table rows (time, day, school) with < {res['min_n']} trips: {len(miss)} of {len(cal_rows())}"
      + (" - " + "; ".join(f"{t}/{d}/{s} ({res['coverage'].get((t, d, s), 0)})" for t, d, s in miss) if miss else ""))


def cal_rows():
    return [(t, d, s) for t in cal.TIME_BUCKETS for d in cal.DAY_TYPES for s in cal.SCHOOL]


def write_csv(res, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["factor", "group", "n", "mean_r_pct", "diff_vs_rest_pct", "ci_lo", "ci_hi", "p", "p_holm",
                    "flagged", "possible"])
        o = res["overall"]
        w.writerow(["overall", "all", o["n"], round(o["mean"], 2), "", round(o["lo"], 2), round(o["hi"], 2),
                    f"{o['p']:.4g}", "", o["flag"], ""])
        r2 = lambda x: "" if x is None else round(x, 2)  # noqa: E731
        for g in res["groups"]:
            w.writerow([g["factor"], g["value"], g["n"], round(g["mean"], 2), r2(g["diff"]), r2(g["lo"]), r2(g["hi"]),
                        "" if g["p"] is None else f"{g['p']:.4g}", "" if g["p_holm"] is None else f"{g['p_holm']:.4g}",
                        g["flag"], g["possible"]])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("trips", nargs="?", help="trips.csv (log_trip.py / trips_template.csv format)")
    ap.add_argument("--data", default="data_ub_full", help="graph folder (default data_ub_full)")
    ap.add_argument("--model", choices=["xvi", "xiii", "none"], default="xvi",
                    help="xvi: calendar network (default); xiii: weather x time; none: base congestion")
    ap.add_argument("--min-n", type=int, default=10, help="smallest group that is tested (default 10)")
    ap.add_argument("--min-effect", type=float, default=5.0, help="smallest |difference| in %% to flag (default 5)")
    ap.add_argument("--out", help="also write the table as CSV")
    ap.add_argument("--synthetic", choices=TR.INDEPENDENT_WORLDS,
                    help="self-test on SYNTHETIC trips from a world the network does not model")
    ap.add_argument("--n", type=int, default=200, help="number of SYNTHETIC trips (default 200)")
    a = ap.parse_args(argv)
    if not a.trips and not a.synthetic:
        ap.error("give a trips.csv or --synthetic WORLD")
    g = Graph().load(f"{a.data}/nodes.csv", f"{a.data}/edges.csv")
    rows = PL.load(a.data)
    lt = TR.LevelTimes(g)
    if a.synthetic:
        trips = TR.make_synthetic_world(g, rows, a.n, a.synthetic, lt=lt, oracle_draws=20)
    else:
        try:
            trips = TR.read_trips(a.trips, g, rows)
        except (OSError, ValueError) as err:
            print(f"error: {err}", file=sys.stderr)
            return 2
        if not trips:
            print("no trips in the file - record some with log_trip.py", file=sys.stderr)
            return 2
    res = analyse(g, trips, lt=lt, model=a.model, min_n=a.min_n, min_effect=a.min_effect)
    report(res, synthetic=bool(a.synthetic))
    if res["n"] < 100:
        print(f"\n{res['n']} trips: groups are small, so only large errors can be flagged. Aim for 100-200 trips.")
    if a.out:
        write_csv(res, a.out)
        print(f"\nwrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
