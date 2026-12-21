"""td_experiments.py - TD-Dijkstra for the current system: checks and evaluation (ANALYSIS.md 13.13).

    python3 td_experiments.py fifo    # FIFO check of the calibrated time tables (step and linear lookup)
    python3 td_experiments.py agree   # search.td_dijkstra vs rl_router.td_dijkstra (td_exact) on the RL test trips
    python3 td_experiments.py eval    # 2,400 held-out trips, common random numbers: current A* vs TD-Dijkstra
    python3 td_experiments.py jica    # the 24 measured JICA 2019-2020 runs (REAL): snapshot vs TD prediction (in-sample)
    python3 td_experiments.py jica-loco   # the same, each corridor held out of the refit in turn (REAL, held out)
    python3 td_experiments.py all

Methods on every simulated trip (same origin, departure, day type, day factor u and street noise z):
  cur  current system: A* on the calibrated expected times at the departure minute, frozen for the trip
  td   TD-Dijkstra (search.td_dijkstra, linear interpolation between 10-minute grid points): the product
  tdx  the same search with the world's own step lookup = td_exact of section 13 (reference)
Everything from eval is SYNTHETIC (the section-13 simulated world). jica uses REAL measured run speeds.
Outputs: results/td13_*.csv / .json (new files; nothing older is overwritten). The RL is not touched.
"""
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import rl_experiments as X  # noqa: E402
import rl_router as RR  # noqa: E402
import search as SR  # noqa: E402
import ub_published as UP  # noqa: E402

RES = X.RES
N_PER_DEST = X.N_TEST_PER_DEST        # 300 x 8 destinations = 2,400 trips, the section-13 test trips
DEP_GROUPS = [((300, 360), "05:00-06:00"), ((360, 420), "06:00-07:00 (just before morning peak)"),
              ((420, 570), "07:00-09:30 (morning peak)"), ((570, 630), "09:30-10:30 (morning peak ends)"),
              ((630, 960), "10:30-16:00"), ((960, 1050), "16:00-17:30 (evening peak builds)"),
              ((1050, 1140), "17:30-19:00 (evening peak)"), ((1140, 1260), "19:00-21:00 (evening peak ends)"),
              ((1260, 1380), "21:00-23:00")]
LEN_GROUPS = list(zip(X.LEN_BINS, X.LEN_LABELS))


def tables(W):
    return {d: W.L_mean[d] for d in RR.DAYS}


def write_csv(path, rows):
    X.write_csv(path, rows)


def write_json(path, obj):
    X.write_json(path, obj)


# ----------------------------- FIFO -----------------------------
def cmd_fifo():
    import places as PL
    from graph import Graph
    from traffic import WEATHER
    out = {"note": "FIFO check of the calibrated expected-time tables (144 ten-minute grid points x streets). "
                   "step = the simulated world's lookup (constant within a slot); linear = TD-Dijkstra's lookup."}
    W = X.world()
    out["section13_world_data_osm"] = {d: {m: SR.fifo_violations(W.L_mean[d], m) for m in ("step", "linear")}
                                       for d in RR.DAYS}
    P = UP.load_params()
    for data in ("data_osm", "data_ub_full"):
        g = Graph().load(f"{data}/nodes.csv", f"{data}/edges.csv")
        S = UP.Streets(g, PL.load(data))
        res = {}
        combos = [(w, s) for w in WEATHER for s in ("term", "break")] if data == "data_osm" else [("clear", "term")]
        for w, s in combos:
            Wp = RR.World(g, P, S, weather=w, school=s, sigma_edge=0.0, sigma_day=0.0)
            for d in RR.DAYS:
                T = Wp.mean[d].tolist()
                res[f"{w}/{s}/{d}"] = {m: SR.fifo_violations(T, m) for m in ("step", "linear")}
        out[f"published_params_{data}"] = res
        lin = [v["linear"] for v in res.values()]
        stp = [v["step"] for v in res.values()]
        print(f"{data}: {len(res)} tables, {lin[0]['edges']} streets; linear violations "
              f"{sum(x['violations'] for x in lin)}, steepest fall {max(x['steepest_fall_per_grid_min'] for x in lin):.2f} "
              f"min per 10 min; step violations {min(x['violations'] for x in stp)}-{max(x['violations'] for x in stp)} "
              f"of {stp[0]['pairs']} (worst {max(x['worst_min'] for x in stp):.3f} min)")
    for d in RR.DAYS:
        print("section-13 world", d, out["section13_world_data_osm"][d])
    write_json(os.path.join(RES, "td13_fifo.json"), out)


# ----------------------------- trips -----------------------------
def _trips(di, dest, W):
    return X.test_trips(W, dest, N_PER_DEST, X.TEST_SEED + 1000 * di)


def _agree_dest(args):
    di, dest = args
    W = X.world()
    T = tables(W)
    rows = []
    for j, (o, m0, day, u, z) in enumerate(_trips(di, dest, W)):
        r_ref, t_ref = RR.td_dijkstra(W, o, dest, m0, day)
        _, e_x, t_x, _ = SR.td_dijkstra(W.g, o, dest, m0, T[day], "step")
        _, e_l, t_l, _ = SR.td_dijkstra(W.g, o, dest, m0, T[day], "linear")
        r_cur, _ = RR.astar_edges(W, RR.expected_times(W, m0, day), o, dest)
        rows.append({"dest": dest, "trip": j, "origin": o, "depart_min": m0, "day": day,
                     "cur_noisy": RR.drive_crn(W, r_cur, m0, day, u, z),
                     "step_same_path": e_x == r_ref, "step_dt": t_x - t_ref,
                     "linear_same_path_as_td_exact": e_l == r_ref, "linear_minus_td_exact_min": t_l - t_ref,
                     "linear_route_on_step_world_minus_td_exact": RR.drive_mean(W, e_l, m0, day) - t_ref})
    return rows


def cmd_agree():
    dests = X.dest_list()
    with X.pool(8) as P:
        rows = [r for rr in P.map(_agree_dest, list(enumerate(dests)), chunksize=1) for r in rr]
    # the trips are regenerated from their seeds: they must be the section-13 trips exactly
    with open(os.path.join(RES, "rl13_eval_trips.csv"), encoding="utf-8") as f:
        old = list(csv.DictReader(f))
    same_trips = len(old) == len(rows) and all(
        a["origin"] == b["origin"] and abs(float(a["depart_min"]) - b["depart_min"]) < 0.006 and a["day"] == b["day"]
        and abs(float(a["cur"]) - b["cur_noisy"]) < 1e-9 for a, b in zip(old, rows))
    dt = np.array([r["step_dt"] for r in rows])
    lin = np.array([r["linear_minus_td_exact_min"] for r in rows])
    lsw = np.array([r["linear_route_on_step_world_minus_td_exact"] for r in rows])
    res = {"note": "SYNTHETIC trips (section-13 test trips, mean-time world)",
           "n_trips": len(rows), "same_trips_as_rl13_eval_trips_csv": bool(same_trips),
           "step_lookup_identical_paths": int(sum(r["step_same_path"] for r in rows)),
           "step_lookup_max_abs_time_diff_min": float(np.abs(dt).max()),
           "linear_lookup_same_path_as_td_exact": int(sum(r["linear_same_path_as_td_exact"] for r in rows)),
           "linear_minus_td_exact_min": {"mean": float(lin.mean()), "min": float(lin.min()), "max": float(lin.max())},
           "linear_route_driven_on_step_world_minus_td_exact_min": {
               "mean": float(lsw.mean()), "min": float(lsw.min()), "max": float(lsw.max()),
               "share_slower_than_1e-9": float((lsw > 1e-9).mean())}}
    print(json.dumps(res, indent=1))
    write_json(os.path.join(RES, "td13_agreement.json"), res)


# ----------------------------- evaluation -----------------------------
def _eval_dest(args):
    di, dest = args
    W = X.world()
    T = tables(W)
    rows = []
    for j, (o, m0, day, u, z) in enumerate(_trips(di, dest, W)):
        r_cur, p_cur = RR.astar_edges(W, RR.expected_times(W, m0, day), o, dest)
        _, r_td, p_td, _ = SR.td_dijkstra(W.g, o, dest, m0, T[day], "linear")
        _, r_tx, p_tx, _ = SR.td_dijkstra(W.g, o, dest, m0, T[day], "step")
        row = {"dest": dest, "trip": j, "origin": o, "depart_min": round(m0, 3), "day": day, "u": round(u, 4),
               "same_route_cur_td": r_cur == r_td, "same_route_cur_tdx": r_cur == r_tx,
               "km_cur": round(float(W.dist[r_cur].sum()), 3), "km_td": round(float(W.dist[r_td].sum()), 3)}
        for k, r, p in (("cur", r_cur, p_cur), ("td", r_td, p_td), ("tdx", r_tx, p_tx)):
            row[k] = RR.drive_crn(W, r, m0, day, u, z)          # noisy world, common random numbers
            row["mw_" + k] = RR.drive_mean(W, r, m0, day)        # mean-time world
            row["pred_" + k] = p
        rows.append(row)
    return rows


def _summary(rows, label):
    base = np.array([r["cur"] for r in rows])
    mw_base = np.array([r["mw_cur"] for r in rows])
    out = []
    for m in ("cur", "td", "tdx"):
        t = np.array([r[m] for r in rows])
        mw = np.array([r["mw_" + m] for r in rows])
        p = np.array([r["pred_" + m] for r in rows])
        d = (t - base) / base * 100
        dm = (mw - mw_base) / mw_base * 100
        lo, hi = X.boot_ci(d)
        mlo, mhi = X.boot_ci(dm)
        err = p - t
        row = {"group": label, "method": m, "n": len(rows), "arrival_rate": 1.0,
               "mean_min": t.mean(), "p90_min": float(np.percentile(t, 90)),
               "paired_pct_vs_current": d.mean(), "ci95_lo": lo, "ci95_hi": hi,
               "share_trips_faster_than_current": float((d < -1e-9).mean()),
               "meanworld_paired_pct_vs_current": dm.mean(), "meanworld_ci95_lo": mlo, "meanworld_ci95_hi": mhi,
               "eta_rmse_min": float(np.sqrt((err ** 2).mean())), "eta_bias_min": float(err.mean()),
               "eta_meanworld_mean_abs_pct": float(np.abs((p - mw) / mw).mean() * 100),
               "eta_meanworld_bias_pct": float(((p - mw) / mw).mean() * 100)}
        if m != "cur":
            row["share_route_differs_from_current"] = float(np.mean([not r["same_route_cur_" + m] for r in rows]))
            e0 = np.array([r["pred_cur"] - r["cur"] for r in rows])
            rng = np.random.default_rng(0)
            idx = rng.integers(len(rows), size=(2000, len(rows)))
            diff = np.sqrt((err[idx] ** 2).mean(1)) - np.sqrt((e0[idx] ** 2).mean(1))
            row["eta_rmse_minus_current"] = row["eta_rmse_min"] - float(np.sqrt((e0 ** 2).mean()))
            row["eta_rmse_minus_current_ci_lo"] = float(np.percentile(diff, 2.5))
            row["eta_rmse_minus_current_ci_hi"] = float(np.percentile(diff, 97.5))
            # model error alone (mean-time world: no day factor, no street noise)
            mw0 = np.array([r["mw_cur"] for r in rows])
            a0 = np.abs((np.array([r["pred_cur"] for r in rows]) - mw0) / mw0) * 100
            dd = np.abs((p - mw) / mw) * 100 - a0
            row["eta_meanworld_abs_pct_minus_current"] = float(dd.mean())
            row["eta_meanworld_abs_pct_minus_current_ci_lo"], row["eta_meanworld_abs_pct_minus_current_ci_hi"] = X.boot_ci(dd)
        out.append(row)
    return out


def cmd_eval():
    dests = X.dest_list()
    with X.pool(8) as P:
        rows = [r for rr in P.map(_eval_dest, list(enumerate(dests)), chunksize=1) for r in rr]
    write_csv(os.path.join(RES, "td13_eval_trips.csv"), rows)
    summ = _summary(rows, "all")
    for (lo, hi), lab in DEP_GROUPS:
        rr = [r for r in rows if lo <= r["depart_min"] < hi]
        summ += _summary(rr, "departure " + lab)
    for (lo, hi), lab in LEN_GROUPS:
        rr = [r for r in rows if lo <= r["pred_cur"] < hi]
        summ += _summary(rr, "trip length " + lab)
    write_csv(os.path.join(RES, "td13_eval_summary.csv"), summ)
    for s in summ:
        if s["method"] == "cur":
            print(f"{s['group'][:48]:48} n={s['n']:4}  current {s['mean_min']:6.2f} min  ETA RMSE {s['eta_rmse_min']:.2f} "
                  f"bias {s['eta_bias_min']:+.2f} | mean-world ETA |err| {s['eta_meanworld_mean_abs_pct']:.2f}% "
                  f"bias {s['eta_meanworld_bias_pct']:+.2f}%")
        else:
            print(f"{'':48} {s['method']:4} {s['paired_pct_vs_current']:+.3f}% [{s['ci95_lo']:+.3f}, {s['ci95_hi']:+.3f}]"
                  f" route differs {s['share_route_differs_from_current']:.1%}  ETA RMSE {s['eta_rmse_min']:.2f} "
                  f"({s['eta_rmse_minus_current']:+.2f} [{s['eta_rmse_minus_current_ci_lo']:+.2f}, "
                  f"{s['eta_rmse_minus_current_ci_hi']:+.2f}]) bias {s['eta_bias_min']:+.2f} | mean-world ETA |err| "
                  f"{s['eta_meanworld_mean_abs_pct']:.2f}% ({s['eta_meanworld_abs_pct_minus_current']:+.2f} pp "
                  f"[{s['eta_meanworld_abs_pct_minus_current_ci_lo']:+.2f}, {s['eta_meanworld_abs_pct_minus_current_ci_hi']:+.2f}])")


# ----------------------------- JICA (real) -----------------------------
def _jica_rows(W, R, label):
    rows = []
    for r in R.runs:
        route = R.routes[(r["corridor"], r["dir"])]
        km = R.km[(r["corridor"], r["dir"])]
        st, day = UP._minutes(r["start"]), r["day"]
        T = W.L_mean[day]
        snap = float(sum(T[RR.slot_of(st)][e] for e in route))              # frozen at the start (world lookup)
        a, b, w = SR.td_lookup(T, st)
        snap_lin = float(sum((1 - w) * a[e] + w * b[e] for e in route))     # frozen, linear lookup
        td_lin = SR.td_drive(route, st, T, "linear")
        td_step = RR.drive_mean(W, route, st, day)
        meas_min = km / r["kmh"] * 60
        row = {"params": label, "corridor": r["corridor"], "dir": r["dir"], "season": r["season"],
               "period": r["period"], "start": r["start"], "end": r["end"], "day": day, "route_km": round(km, 3),
               "measured_kmh": r["kmh"], "measured_min_on_route_km": meas_min}
        for k, v in (("snapshot", snap_lin), ("snapshot_step", snap), ("td", td_lin), ("td_step", td_step)):
            row[f"{k}_min"] = v
            row[f"{k}_kmh"] = km / v * 60
            row[f"{k}_speed_err_pct"] = (km / v * 60 / r["kmh"] - 1) * 100
        rows.append(row)
    return rows


def _jica_summary(rows, label):
    e = {k: np.array([r[f"{k}_speed_err_pct"] for r in rows]) for k in ("snapshot", "snapshot_step", "td", "td_step")}
    d = np.abs(e["td"]) - np.abs(e["snapshot"])
    lo, hi = X.boot_ci(d)
    out = {"group": label, "n_runs": len(rows)}
    for k, v in e.items():
        out[f"{k}_mean_abs_err_pct"] = float(np.abs(v).mean())
        out[f"{k}_bias_pct"] = float(v.mean())
    out["td_minus_snapshot_abs_err_pct"] = float(d.mean())
    out["ci95"] = [lo, hi]
    out["runs_where_td_closer"] = int((d < 0).sum())
    return out


def cmd_jica():
    W = X.world()
    R = UP.Corridors(W.g)
    import places as PL
    from graph import Graph
    P = UP.load_params()
    Wp = RR.World(W.g, P, UP.Streets(W.g, PL.load(RR.DEFAULT_DATA)), sigma_edge=0.0, sigma_day=0.0)
    gf = Graph().load("data_ub_full/nodes.csv", "data_ub_full/edges.csv")
    Wf = RR.World(gf, P, UP.Streets(gf, PL.load("data_ub_full")), sigma_edge=0.0, sigma_day=0.0)
    labs = ("section-13 world (v2 refit on data_osm)", "--published params on data_osm",
            "--published params on data_ub_full (fitted there)")
    rows = _jica_rows(W, R, labs[0]) + _jica_rows(Wp, R, labs[1]) + _jica_rows(Wf, UP.Corridors(gf), labs[2])
    write_csv(os.path.join(RES, "td13_jica_runs.csv"), rows)
    summ = []
    for lab in labs:
        rr = [r for r in rows if r["params"] == lab]
        for grp, sel in (("all", rr), ("morning runs", [r for r in rr if r["period"] == "morning"]),
                         ("evening runs", [r for r in rr if r["period"] == "evening"]),
                         ("runs starting 07:00 / 17:00 (out)", [r for r in rr if r["dir"] == "out"]),
                         ("return runs (home)", [r for r in rr if r["dir"] == "home"])):
            s = _jica_summary(sel, grp)
            s["params"] = lab
            summ.append(s)
            print(f"{lab[:30]:30} {grp:34} n={s['n_runs']:2}  |err| snapshot {s['snapshot_mean_abs_err_pct']:5.1f}%  "
                  f"TD {s['td_mean_abs_err_pct']:5.1f}%  (TD - snapshot {s['td_minus_snapshot_abs_err_pct']:+.2f} pp "
                  f"[{s['ci95'][0]:+.2f}, {s['ci95'][1]:+.2f}], TD closer on {s['runs_where_td_closer']})  bias "
                  f"{s['snapshot_bias_pct']:+.1f}% / {s['td_bias_pct']:+.1f}%")
    write_json(os.path.join(RES, "td13_jica.json"), {
        "note": "REAL: 24 measured JICA 2019-2020 GPS runs (published average speeds). Error = model speed on the "
                "routed corridor / published speed - 1. IN-SAMPLE: both parameter sets were fitted to these runs "
                "(with speeds averaged over each run's measured start-end window). One run's repeat noise is ~11 %.",
        "summary": summ})


# ----------------------------- JICA, leave one corridor out (REAL, held out) -----------------------------
LOCO_START = os.path.join(RES, "published_calibration_v1.json")    # v1: fitted without any JICA run (as in section 12)


def sign_test(k, n):
    """Exact binomial sign test: (one-sided P(X >= k), two-sided p) for k successes of n under p = 1/2."""
    from math import comb
    one = sum(comb(n, i) for i in range(k, n + 1)) / 2 ** n
    two = min(1.0, 2 * min(one, sum(comb(n, i) for i in range(0, k + 1)) / 2 ** n))
    return one, two


def _loco_fold(args):
    data, c = args
    import places as PL
    from graph import Graph
    g = Graph().load(f"{data}/nodes.csv", f"{data}/edges.csv")
    S, R = UP.Streets(g, PL.load(data)), UP.Corridors(g)
    train = [i for i, r in enumerate(R.runs) if r["corridor"] != c]
    p = UP.fit_v2(S, R, runs_idx=train, x0=UP.load_params(LOCO_START))
    p.update({"graph": data, "held_out_corridor": c, "note": "td_experiments.py jica-loco fold; not used by the app"})
    UP.save_params(p, os.path.join(RES, f"td13_loco_params_{data}_c{c}.json"))
    W = RR.World(g, p, S, sigma_edge=0.0, sigma_day=0.0)
    win = R.speeds(S, p)                          # section 12's measure: averaged over the measured start-end window
    rows = []
    for i, r in enumerate(_jica_rows(W, R, f"{data}, corridor {c} held out")):
        if r["corridor"] == c:
            r["graph"] = data
            r["window_avg_kmh"] = win[i]
            r["window_avg_speed_err_pct"] = (win[i] / r["measured_kmh"] - 1) * 100
            rows.append(r)
    return rows


def _loco_summary(rows, data, group):
    e = {k: np.array([r[f"{k}_speed_err_pct"] for r in rows]) for k in ("snapshot", "td", "window_avg")}
    closer = int((np.abs(e["td"]) < np.abs(e["snapshot"]) - 1e-9).sum())
    ties = int((np.abs(np.abs(e["td"]) - np.abs(e["snapshot"])) <= 1e-9).sum())
    n = len(rows) - ties
    one, two = sign_test(closer, n)
    return {"graph": data, "group": group, "n_runs": len(rows),
            "snapshot_mean_abs_err_pct": float(np.abs(e["snapshot"]).mean()), "snapshot_bias_pct": float(e["snapshot"].mean()),
            "td_mean_abs_err_pct": float(np.abs(e["td"]).mean()), "td_bias_pct": float(e["td"].mean()),
            "td_minus_snapshot_pp": float((np.abs(e["td"]) - np.abs(e["snapshot"])).mean()),
            "window_avg_mean_abs_err_pct": float(np.abs(e["window_avg"]).mean()),
            "runs_td_closer": closer, "ties": ties, "sign_test_one_sided_p": one, "sign_test_two_sided_p": two}


def cmd_jica_loco():
    jobs = [(d, c) for d in ("data_ub_full", "data_osm") for c in sorted(UP.JICA2020_CORRIDORS)]
    with X.pool(6) as P:
        rows = [r for rr in P.map(_loco_fold, jobs, chunksize=1) for r in rr]
    write_csv(os.path.join(RES, "td13_jica_loco_runs.csv"), rows)
    summ = []
    for data in ("data_ub_full", "data_osm"):
        rr = [r for r in rows if r["graph"] == data]
        groups = [("all", rr), ("morning runs", [r for r in rr if r["period"] == "morning"]),
                  ("evening runs", [r for r in rr if r["period"] == "evening"])]
        groups += [(f"corridor {c} (its own fold)", [r for r in rr if r["corridor"] == c]) for c in sorted(UP.JICA2020_CORRIDORS)]
        for grp, sel in groups:
            s = _loco_summary(sel, data, grp)
            summ.append(s)
            print(f"{data:12} {grp:26} n={s['n_runs']:2}  |err| snapshot {s['snapshot_mean_abs_err_pct']:5.1f}% "
                  f"(bias {s['snapshot_bias_pct']:+5.1f})  TD {s['td_mean_abs_err_pct']:5.1f}% (bias {s['td_bias_pct']:+5.1f})  "
                  f"TD-snap {s['td_minus_snapshot_pp']:+5.2f} pp  TD closer {s['runs_td_closer']}/{s['n_runs'] - s['ties']}"
                  f" (sign test p one-sided {s['sign_test_one_sided_p']:.3f}, two-sided {s['sign_test_two_sided_p']:.3f})"
                  f"  [window-avg {s['window_avg_mean_abs_err_pct']:.1f}%]")
    write_json(os.path.join(RES, "td13_jica_loco.json"), {
        "note": "REAL: 24 measured JICA 2019-2020 runs. Each corridor held out in turn: v2 refitted (ub_published.fit_v2, "
                "start v1, which saw no JICA run) on the GPS2013 cells + the other two corridors' 16 runs; the held-out "
                "corridor's 8 runs predicted by the snapshot (speeds frozen at the run's start) and by TD (each street "
                "timed when reached). Error = model speed / published speed - 1. Runs are not independent (3 corridors x "
                "2 days x 2 periods x 2 directions): the sign test counts runs and is indicative only. "
                "data_osm places the corridors approximately (a corridor-2 waypoint snaps 0.85 km away).",
        "summary": summ})


def main(argv=None):
    cmd = (argv or sys.argv[1:] or ["all"])[0]
    cmds = {"fifo": cmd_fifo, "agree": cmd_agree, "eval": cmd_eval, "jica": cmd_jica, "jica-loco": cmd_jica_loco}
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
