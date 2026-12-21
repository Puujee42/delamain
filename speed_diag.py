"""speed_diag.py - where are the speed tables wrong? Diagnosis and one evidence-based correction (ANALYSIS.md 14).

    python3 speed_diag.py diagnose    # error of TD (data_ub_full, each corridor held out) by group, ranked
    python3 speed_diag.py correct     # the one correction for the top-ranked group, leave-one-corridor-out
    python3 speed_diag.py all

Everything here is REAL measured data, no simulation:
  * the 24 JICA2020 corridor runs. The prediction is TD-Dijkstra's speed on the corridor route with the v2
    calibration refitted WITHOUT that run's corridor (td_experiments.py jica-loco, results/td13_jica_loco_runs.csv);
  * the 5 JICA2020 slow-section speeds (the only measurements located in the centre), predicted with the same
    held-out fold parameters;
  * the valid trips of trips.csv on data_ub_full (the v2 calibration never saw them).
Sign convention (the user's): bias = predicted minus measured minutes, so NEGATIVE = the model is too FAST.
Per run d = predicted / measured minutes - 1; the error decomposition uses L = log(predicted / measured minutes).

"Busy" (fixed before looking at the errors, ANALYSIS.md 14.1): a street, at the minute the car reaches it, is busy
when ALL of: (1) road class trunk or primary (incl. _link); (2) the model's own expected congestion level there and
then, E[c] = sum_l P(l) * clip(base + k * shift_l), is >= 0.5 (the 'medium' level); (3) that minute is in a peak
window, 07:00-09:30 or 17:00-19:30. A run is "busy" when at least half of its predicted minutes are on busy streets.
Outputs: results/diag14_*.
"""
import datetime as dt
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
DATA = "data_ub_full"
CENTRE_KM = 1.0          # "crosses the centre" = the route passes within 1 km of Sukhbaatar Square
BUSY_CLASSES = {"trunk", "primary"}
BUSY_C = 0.5             # model expected congestion level (0..0.95 scale; 0.5 = 'medium')
PEAKS = [(7 * 60, 9 * 60 + 30), (17 * 60, 19 * 60 + 30)]
BUSY_RUN_SHARE = 0.5     # a run is busy when >= half its predicted minutes are on busy streets
NOISE_FLOOR = 0.11       # one JICA run's repeat noise (summer vs winter, section 12)
N_MIN_FIT = 10           # no fitting on a group with fewer real runs than this (the user's rule)
_G = {}


def graph():
    if "g" not in _G:
        import places as PL
        from graph import Graph
        g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
        rows = PL.load(DATA)
        _G.update(g=g, rows=rows, S=UP.Streets(g, rows), R=UP.Corridors(g))
    return _G["g"], _G["S"], _G["R"], _G["rows"]


def fold_params(c):
    return UP.load_params(os.path.join(RES, f"td13_loco_params_{DATA}_c{c}.json"))


def route_features(S, g, route):
    km = S.dist[route]
    tot = float(km.sum())
    dc = S.dcen[route]
    hw = {}
    for e in route:
        h = (g.edges[e].get("highway") or "?").replace("_link", "")
        hw[h] = hw.get(h, 0.0) + g.edges[e]["distance_km"]
    dom = max(hw, key=hw.get)
    return {"route_km": tot, "min_dist_centre_km": float(dc.min()), "km_within_1km": float(km[dc < 1].sum()),
            "km_within_2km": float(km[dc < 2].sum()), "dominant_road_type": f"{dom} ({hw[dom] / tot:.0%})",
            "trunk_share": hw.get("trunk", 0.0) / tot}


def pc_at(params, minute, day, school="term", weather="clear"):
    m = int(minute) % 1440
    return UP.p_congestion(params, UP.band_weights(dt.time(m // 60, m % 60), params.get("profile", "flat")),
                           day, school, weather)


def busy_factor(cls_mask, cong, minute, gamma):
    """The correction tested in 14.2 (one parameter gamma): on trunk / primary streets in a peak window, time is
    multiplied by 1 + gamma * max(0, E[c] - 0.5); elsewhere 1. gamma > 0 = slower when the model expects heavy
    congestion ('higher congestion sensitivity on busy classes at peak'); gamma < 0 = faster."""
    if not gamma or not in_peak(minute):
        return np.ones_like(cong)
    return np.where(cls_mask, 1 + gamma * np.maximum(0.0, cong - BUSY_C), 1.0)


def route_cong(S, params, route, minute, day, school):
    from traffic import C_MAX, C_MIN, LEVEL, SHIFT
    base, kk = S.edge_params(params)
    pc = pc_at(params, minute, day, school)
    return sum(pc[l] * np.clip(base[route] + kk[route] * SHIFT[l], C_MIN, C_MAX) for l in LEVEL)


def td_profile(S, params, route, start_min, day, school="term", gamma=0.0, g=None):
    """TD drive of a fixed route with `params`: per street the clock minute it is entered, its minutes, and the
    model's expected congestion level then. Same table as search.td_dijkstra / td_route (144 slot centres,
    linear interpolation); only the route's streets are tabulated."""
    import search as SR
    from traffic import C_MAX, C_MIN, LEVEL, SHIFT
    lt = S.level_times(params)[:, route]                       # (3, route streets)
    if gamma:
        g = g or graph()[0]
        cls = np.array([(g.edges[e].get("highway") or "").replace("_link", "") in BUSY_CLASSES for e in route])
    T = []
    for k in range(144):
        pc = pc_at(params, k * 10 + 5, day, school)
        row = sum(pc[l] * lt[i] for i, l in enumerate(LEVEL))
        if gamma:
            row = row * busy_factor(cls, route_cong(S, params, route, k * 10 + 5, day, school), k * 10 + 5, gamma)
        T.append(row)
    base, kk = S.edge_params(params)
    cl = np.array([np.clip(base[route] + kk[route] * SHIFT[l], C_MIN, C_MAX) for l in LEVEL])
    m = float(start_min)
    clock, mins, cong = [], [], []
    for j in range(len(route)):
        t = SR.td_edge_minutes(T, j, m)
        pc = pc_at(params, m, day, school)
        clock.append(m)
        mins.append(t)
        cong.append(float(sum(pc[l] * cl[i, j] for i, l in enumerate(LEVEL))))
        m += t
    return np.array(clock), np.array(mins), np.array(cong)


def in_peak(m):
    m %= 1440
    return any(a <= m < b for a, b in PEAKS)


def busy_mask(g, route, clock, cong):
    cls = np.array([(g.edges[e].get("highway") or "").replace("_link", "") in BUSY_CLASSES for e in route])
    peak = np.array([in_peak(m) for m in clock])
    return cls & (cong >= BUSY_C) & peak, cls, peak


def run_rows():
    """The 24 runs: held-out TD prediction (v2 refitted without the run's corridor), measured time, route
    features and the busy-street shares."""
    g, S, R, _ = graph()
    with open(os.path.join(RES, "td13_jica_loco_runs.csv"), encoding="utf-8") as f:
        loco = {(int(r["corridor"]), r["dir"], r["season"], r["start"]): r for r in csv.DictReader(f) if r["graph"] == DATA}
    out = []
    for r in R.runs:
        c, d = r["corridor"], r["dir"]
        route = R.routes[(c, d)]
        p = fold_params(c)
        st = UP._minutes(r["start"])
        clock, mins, cong = td_profile(S, p, route, st, r["day"], r["school"])
        busy, cls, peak = busy_mask(g, route, clock, cong)
        km = R.km[(c, d)]
        pred, meas = float(mins.sum()), km / r["kmh"] * 60
        ref = loco[(c, d, r["season"], r["start"])]
        feat = route_features(S, g, route)
        out.append({"corridor": c, "dir": d, "direction": "into centre (out)" if d == "out" else "from centre (home)",
                    "season": r["season"], "period": r["period"], "start": r["start"], "end": r["end"],
                    "start_hour": r["start"][:2], "measured_kmh": r["kmh"], "td_kmh": km / pred * 60,
                    "check_td_kmh_td13": float(ref["td_kmh"]),
                    "measured_min": meas, "predicted_min": pred, "bias_min": pred - meas, "d": pred / meas - 1,
                    "L": math.log(pred / meas),
                    "snapshot_min": km / float(ref["snapshot_kmh"]) * 60,
                    "L_snapshot": math.log(km / float(ref["snapshot_kmh"]) * 60 / meas),
                    "busy_share": float(mins[busy].sum() / pred), "trunk_primary_share": float(S.dist[route][cls].sum() / km),
                    "peak_share": float(mins[peak].sum() / pred), "mean_congestion": float((cong * mins).sum() / pred),
                    "crosses_centre": feat["min_dist_centre_km"] < CENTRE_KM, **feat})
    med = float(np.median([x["mean_congestion"] for x in out]))
    for x in out:
        x["busy_run"] = x["busy_share"] >= BUSY_RUN_SHARE
        x["congestion_group"] = "model congestion above the runs' median" if x["mean_congestion"] >= med else "below median"
    return out


FACTORS = [
    ("corridor", lambda r: f"corridor {r['corridor']}"),
    ("start hour", lambda r: f"{r['start_hour']}:00-{r['start_hour']}:59"),
    ("road class (>= half the km trunk/primary)", lambda r: "trunk/primary" if r["trunk_primary_share"] >= 0.5 else "other classes"),
    ("model congestion level (route-minute mean, median split)", lambda r: r["congestion_group"]),
    ("peak vs off-peak (>= half the minutes in a peak window)", lambda r: "peak" if r["peak_share"] >= 0.5 else "off-peak"),
    ("busy vs not busy (>= half the minutes on busy streets)", lambda r: "busy" if r["busy_run"] else "not busy"),
    ("crosses centre (within 1 km of Sukhbaatar Sq)", lambda r: "yes" if r["crosses_centre"] else "no"),
    ("period", lambda r: r["period"]),
    ("direction", lambda r: r["direction"]),
    ("survey day (season)", lambda r: r["season"]),
]


def decompose(rows, key="L", n_perm=20000, seed=14):
    """Per factor: groups (n, bias = predicted - measured in minutes and %, mean |% error|), the share of the total
    squared log error that a per-group constant would remove beyond the overall bias (the factor's 'explained
    share'), its chance level, and a permutation p (indicative: runs are not independent)."""
    e = np.array([r[key] for r in rows])
    bm = np.array([r["bias_min"] for r in rows]) if key == "L" else None
    n = len(e)
    tot = float((e ** 2).sum())
    overall = n * e.mean() ** 2
    rng = np.random.default_rng(seed)
    perms = np.array([rng.permutation(e) for _ in range(n_perm)])
    res = []
    for name, f in FACTORS:
        labels = [f(r) for r in rows]
        groups = sorted(set(labels))
        idx = {gname: np.array([i for i, lab in enumerate(labels) if lab == gname]) for gname in groups}
        between = sum(len(ix) * e[ix].mean() ** 2 for ix in idx.values())
        added = between - overall
        pb = sum(len(ix) * perms[:, ix].mean(axis=1) ** 2 for ix in idx.values()) - n * perms.mean(axis=1) ** 2
        k = len(groups)
        res.append({"factor": name, "k_groups": k, "explained_share": added / tot,
                    "chance_share": (k - 1) / (n - 1) * (tot - overall) / tot if k > 1 else 0.0,
                    "perm_p": float((pb >= added - 1e-12).mean()) if k > 1 else 1.0,
                    "groups": [{"group": gname, "n_runs": int(len(ix)),
                                "bias_pct": float(np.mean(np.exp(e[ix]) - 1) * 100),
                                "bias_min": float(bm[ix].mean()) if bm is not None else None,
                                "mean_abs_err_pct": float(np.mean(np.abs(np.exp(e[ix]) - 1)) * 100),
                                "share_of_total_sq_error": float((e[ix] ** 2).sum() / tot),
                                "too_few": bool(len(ix) < N_MIN_FIT)} for gname, ix in idx.items()]})
    res.sort(key=lambda x: -x["explained_share"])
    return {"n": n, "total_sq_log_error": tot, "overall_bias_share": overall / tot,
            "overall_bias_pct": float(np.mean(np.exp(e) - 1) * 100),
            "mean_abs_err_pct": float(np.mean(np.abs(np.exp(e) - 1)) * 100), "factors": res}


def segment_rows():
    """Busiest stretches of each corridor. (a) MEASURED: the 5 JICA slow sections, each inside its own run (same
    corridor, direction, summer day, start time); predicted by TD with the fold that held that corridor out, on the
    part of the section that lies on the routed corridor. (b) MODEL ONLY: per corridor and run, the three ~1 km
    stretches the model thinks are slowest (no measurement exists for them)."""
    g, S, R, _ = graph()
    meas, model = [], []
    for sg in R.segs:
        run = next(r for r in R.runs if r["corridor"] == sg["corridor"] and r["season"] == "summer" and r["start"] == sg["start"])
        route = R.routes[(run["corridor"], run["dir"])]
        clock, mins, cong = td_profile(S, fold_params(sg["corridor"]), route, UP._minutes(run["start"]), run["day"], run["school"])
        on = np.array([e in set(sg["idx"]) for e in route])
        km_on = float(S.dist[route][on].sum())
        j = R.segs.index(sg)
        v_win = R.seg_speeds(S, fold_params(sg["corridor"]))[j]           # section-12 measure, window-averaged
        v = km_on / float(mins[on].sum()) * 60 if on.any() else float("nan")
        meas.append({"street": sg["road"], "direction": sg["dir"], "corridor": sg["corridor"], "run": f"{run['dir']} {run['start']}-{run['end']}",
                     "km_on_route": km_on, "mean_dist_centre_km": float(np.mean(S.dcen[sg["idx"]])),
                     "measured_kmh": sg["kmh"], "td_kmh": v, "section_km": sg["km"],
                     "window_avg_kmh": v_win, "window_bias_pct_time": (sg["kmh"] / v_win - 1) * 100, "bias_pct_time": (sg["kmh"] / v - 1) * 100 if on.any() else None,
                     "model_congestion": float((cong[on] * mins[on]).sum() / mins[on].sum()) if on.any() else None})
    for c in sorted(UP.JICA2020_CORRIDORS):
        for run in [r for r in R.runs if r["corridor"] == c and r["season"] == "summer"]:
            route = R.routes[(c, run["dir"])]
            clock, mins, cong = td_profile(S, fold_params(c), route, UP._minutes(run["start"]), run["day"], run["school"])
            cum = np.cumsum(S.dist[route])
            chunk = (cum // 1.0).astype(int)
            parts = []
            for k in np.unique(chunk):
                ix = chunk == k
                roads = []
                for e in np.array(route)[ix]:
                    rd = g.edges[e]["road"]
                    if rd not in roads:
                        roads.append(rd)
                parts.append({"corridor": c, "run": f"{run['dir']} {run['start']}-{run['end']} ({run['period']})",
                              "km_from": float(cum[ix][0] - S.dist[route][ix][0]), "km": float(S.dist[route][ix].sum()),
                              "td_kmh": float(S.dist[route][ix].sum() / mins[ix].sum() * 60),
                              "model_congestion": float((cong[ix] * mins[ix]).sum() / mins[ix].sum()),
                              "dist_centre_km": float(S.dcen[route][ix].min()), "roads": " / ".join(roads[:3]),
                              "measured_kmh": None})
            parts.sort(key=lambda x: x["td_kmh"])
            model += parts[:3]
    return meas, model


def trip_rows():
    """Valid trips of trips.csv on data_ub_full: TD-Dijkstra's fastest route time with the default v2 parameters
    (which never saw trips.csv: held out by construction), for the trip's departure and weather."""
    import search as SR
    import td_route as TDR
    import trips as TRP
    g, S, R, rows = graph()
    path = os.path.join(HERE, "trips.csv")
    by_id = {r["id"]: r for r in rows}
    out = []
    P = UP.load_params()
    for t in TRP.read_trips(path, g, rows):
        w = t["evidence"]["weather"]
        T, ev, when = TDR.published_table(g, t["departure"], w, P, streets=S)
        m0 = when.hour * 60 + when.minute
        _, _, minutes, _ = SR.td_dijkstra(g, t["src"], t["dst"], m0, T)
        snaps = [int(by_id[x]["snap_m"]) for x in (t["origin"], t["destination"]) if x in by_id]
        out.append({"origin": t["origin"], "destination": t["destination"], "src_node": t["src"], "dst_node": t["dst"],
                    "departure": t["departure"], "weather": w, "day": ev["day"], "measured_min": t["observed"],
                    "td_min": minutes, "bias_min": minutes - t["observed"], "bias_pct": (minutes / t["observed"] - 1) * 100,
                    "max_snap_m": max(snaps) if snaps else None,
                    "note": "route driven unknown: compared with TD's fastest route; snow is an ASSUMED weather effect"})
    return out


def cmd_diagnose():
    rows = run_rows()
    worst = max(abs(r["td_kmh"] / r["check_td_kmh_td13"] - 1) for r in rows)
    print(f"check: TD speeds reproduce td13_jica_loco_runs.csv within {worst:.1e} (relative)")
    dec, dec_snap = decompose(rows), decompose(rows, "L_snapshot")
    meas, model = segment_rows()
    trips = trip_rows()
    print(f"\n24 JICA runs (REAL), TD on {DATA}, each corridor held out: mean |% error| {dec['mean_abs_err_pct']:.1f}%, "
          f"bias (predicted - measured) {dec['overall_bias_pct']:+.1f}% "
          f"[{np.mean([r['bias_min'] for r in rows]):+.1f} min]; the overall bias is {dec['overall_bias_share']:.1%} "
          f"of the squared log error")
    print("busy share per run:", ", ".join(f"c{r['corridor']}{r['dir'][0]}{r['season'][0]}{r['start']}:{r['busy_share']:.2f}" for r in rows))
    for f in dec["factors"]:
        print(f"\n{f['factor']}: explains {f['explained_share']:.1%} of the squared error beyond the overall bias "
              f"(chance level {f['chance_share']:.1%}, permutation p {f['perm_p']:.3f})")
        for gr in f["groups"]:
            print(f"   {gr['group']:40} n={gr['n_runs']:2}  bias {gr['bias_pct']:+6.1f}% ({gr['bias_min']:+5.1f} min)  "
                  f"mean|err| {gr['mean_abs_err_pct']:5.1f}%  share of sq. error {gr['share_of_total_sq_error']:.0%}"
                  + ("  [too few runs]" if gr["too_few"] else ""))
    print("\nMEASURED slow sections (TD, corridor held out; bias = predicted - measured time):")
    for s_ in meas:
        if not s_["km_on_route"]:
            print(f"   {s_['street'][:32]:32} {s_['direction']:4} c{s_['corridor']} run {s_['run']}: not on the routed corridor, "
                  f"so not TD-timed; {s_['section_km']:.1f} km of the street, {s_['mean_dist_centre_km']:.1f} km from the square: "
                  f"measured {s_['measured_kmh']:4.1f} vs model {s_['window_avg_kmh']:4.1f} km/h (window-averaged, fold without "
                  f"c{s_['corridor']}) -> bias {s_['window_bias_pct_time']:+.0f}% (predicted - measured time)")
            continue
        print(f"   {s_['street'][:32]:32} {s_['direction']:4} c{s_['corridor']} run {s_['run']}: {s_['km_on_route']:.1f} km on route, "
              f"{s_['mean_dist_centre_km']:.1f} km from the square, measured {s_['measured_kmh']:4.1f} vs TD {s_['td_kmh']:4.1f} km/h "
              f"-> bias {s_['bias_pct_time']:+.0f}%, model congestion {s_['model_congestion']:.2f}")
    print("\nMODEL's slowest ~1 km stretches per corridor run (summer; no measurement exists for them):")
    for s_ in model:
        print(f"   c{s_['corridor']} {s_['run'][:28]:28} km {s_['km_from']:4.1f}: TD {s_['td_kmh']:4.1f} km/h, congestion "
              f"{s_['model_congestion']:.2f}, {s_['dist_centre_km']:.1f} km from the square, {s_['roads'][:60]}")
    print("\ntrips.csv (REAL, own trip):")
    for t in trips:
        print(f"   {t}")
    write_rows(os.path.join(RES, "diag14_runs.csv"), rows)
    write_rows(os.path.join(RES, "diag14_sections.csv"), meas)
    write_rows(os.path.join(RES, "diag14_model_slowest.csv"), model)
    with open(os.path.join(RES, "diag14_diagnosis.json"), "w", encoding="utf-8") as f:
        json.dump({"note": "REAL data. bias = predicted - measured (negative = model too fast). TD on data_ub_full, "
                           "v2 refitted without the run's corridor. Groups overlap; centre, road class and corridor are "
                           "confounded (6 distinct routes).",
                   "busy_definition": {"classes": sorted(BUSY_CLASSES), "min_model_congestion": BUSY_C,
                                       "peak_windows": ["07:00-09:30", "17:00-19:30"], "busy_run_min_share": BUSY_RUN_SHARE},
                   "td": dec, "snapshot": dec_snap, "sections": meas, "model_slowest": model, "trips": trips},
                  f, ensure_ascii=False, indent=1, default=str)
    print("wrote results/diag14_runs.csv, diag14_sections.csv, diag14_model_slowest.csv, diag14_diagnosis.json")


GAMMAS = np.round(np.arange(-1.0, 3.0001, 0.05), 2)     # grid for the one correction parameter


def _pred_minutes(S, R, params, run, gamma):
    route = R.routes[(run["corridor"], run["dir"])]
    return float(td_profile(S, params, route, UP._minutes(run["start"]), run["day"], run["school"], gamma)[1].sum())


def cmd_correct():
    """Leave one corridor out: gamma fitted on the 16 training runs (with that fold's v2 refit, which also never saw
    the held-out corridor) by least squares on log(predicted / measured minutes), then the 8 held-out runs predicted
    with and without the correction."""
    from td_experiments import sign_test
    g, S, R, _ = graph()
    base_rows = {(r["corridor"], r["dir"], r["season"], r["start"]): r for r in run_rows()}
    out, fits = [], {}
    for c in sorted(UP.JICA2020_CORRIDORS):
        p = fold_params(c)
        train = [r for r in R.runs if r["corridor"] != c]
        meas = np.array([R.km[(r["corridor"], r["dir"])] / r["kmh"] * 60 for r in train])
        pred = np.array([[_pred_minutes(S, R, p, r, gm) for r in train] for gm in GAMMAS])
        sse = (np.log(pred / meas) ** 2).sum(axis=1)
        gm = float(GAMMAS[int(np.argmin(sse))])
        fits[c] = {"gamma": gm, "train_sse": float(sse.min()), "train_sse_gamma0": float(sse[list(GAMMAS).index(0.0)]),
                   "at_grid_edge": gm in (GAMMAS[0], GAMMAS[-1])}
        print(f"fold without corridor {c}: gamma = {gm:+.2f} (training sq. log error {sse.min():.4f} vs {fits[c]['train_sse_gamma0']:.4f} at 0)")
        for r in R.runs:
            if r["corridor"] != c:
                continue
            b = base_rows[(r["corridor"], r["dir"], r["season"], r["start"])]
            pm = _pred_minutes(S, R, p, r, gm)
            out.append({**{k: b[k] for k in ("corridor", "dir", "season", "period", "start", "end", "busy_run",
                                               "congestion_group", "trunk_primary_share", "crosses_centre", "busy_share")},
                        "gamma": gm, "measured_min": b["measured_min"], "v2_min": b["predicted_min"], "corrected_min": pm,
                        "v2_err_pct": (b["predicted_min"] / b["measured_min"] - 1) * 100,
                        "corrected_err_pct": (pm / b["measured_min"] - 1) * 100})
    def summ(rows, label):
        e0 = np.array([r["v2_err_pct"] for r in rows])
        e1 = np.array([r["corrected_err_pct"] for r in rows])
        diff = np.abs(e1) - np.abs(e0)
        closer, ties = int((diff < -1e-9).sum()), int((np.abs(diff) <= 1e-9).sum())
        one, two = sign_test(closer, len(rows) - ties) if len(rows) > ties else (1.0, 1.0)
        return {"group": label, "n_runs": len(rows), "v2_mean_abs_pct": float(np.abs(e0).mean()), "v2_bias_pct": float(e0.mean()),
                "corrected_mean_abs_pct": float(np.abs(e1).mean()), "corrected_bias_pct": float(e1.mean()),
                "change_pp": float(diff.mean()), "runs_closer": closer, "ties": ties,
                "sign_test_one_sided_p": one, "sign_test_two_sided_p": two}
    groups = [("all", out), ("busy runs", [r for r in out if r["busy_run"]]), ("not busy", [r for r in out if not r["busy_run"]]),
              ("model congestion above median", [r for r in out if r["congestion_group"].startswith("model")]),
              ("model congestion below median", [r for r in out if r["congestion_group"] == "below median"]),
              ("morning", [r for r in out if r["period"] == "morning"]), ("evening", [r for r in out if r["period"] == "evening"])]
    groups += [(f"corridor {c}", [r for r in out if r["corridor"] == c]) for c in sorted(UP.JICA2020_CORRIDORS)]
    summary = [summ(rr, lab) for lab, rr in groups if rr]
    for x in summary:
        print(f"   {x['group']:30} n={x['n_runs']:2}  v2 {x['v2_mean_abs_pct']:5.1f}% (bias {x['v2_bias_pct']:+5.1f})  corrected "
              f"{x['corrected_mean_abs_pct']:5.1f}% (bias {x['corrected_bias_pct']:+5.1f})  change {x['change_pp']:+5.2f} pp  "
              f"closer {x['runs_closer']}/{x['n_runs'] - x['ties']}  sign p two-sided {x['sign_test_two_sided_p']:.3f}")
    # all-run fit (what a parameter file would hold), and the trip / sections as checks
    meas = np.array([R.km[(r["corridor"], r["dir"])] / r["kmh"] * 60 for r in R.runs])
    P = UP.load_params()
    pred = np.array([[_pred_minutes(S, R, P, r, gm) for r in R.runs] for gm in GAMMAS])
    gm_all = float(GAMMAS[int(np.argmin((np.log(pred / meas) ** 2).sum(axis=1)))])
    a = summary[0]
    keep = (a["change_pp"] < 0 and a["sign_test_two_sided_p"] < 0.05 and a["corrected_mean_abs_pct"] < a["v2_mean_abs_pct"] - 1.0
            and all(x["change_pp"] <= 1.0 for x in summary[1:]))
    res = {"note": "REAL: 24 JICA2020 runs; leave one corridor out. Correction: time x (1 + gamma * max(0, E[c] - 0.5)) on "
                   "trunk/primary streets in 07:00-09:30 / 17:00-19:30. Keep rule (fixed before the run): held-out mean |error| "
                   "at least 1 pp lower, sign test two-sided p < 0.05, and no group more than 1 pp worse.",
           "folds": fits, "summary": summary, "gamma_all_runs_default_params": gm_all, "keep": bool(keep)}
    print(f"gamma fitted on all 24 runs with the default parameters: {gm_all:+.2f};  KEEP = {keep}")
    write_rows(os.path.join(RES, "diag14_correction_runs.csv"), out)
    with open(os.path.join(RES, "diag14_correction.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=str)
    print("wrote results/diag14_correction_runs.csv, diag14_correction.json")
    return res


def write_rows(path, rows):
    keys = list(rows[0])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    cmd = (argv or sys.argv[1:] or ["all"])[0]
    cmds = {"diagnose": cmd_diagnose, "correct": cmd_correct}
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
