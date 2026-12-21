"""test_published.py - tests of ub_published.py (calibration to published UB speeds).

    python3 test_published.py       # exit code 0 = all passed

v1 parts use the small OSM graph data_osm (fast). Hand-computed cases check the level factor,
the time bands and one street's time; the rest checks that the calibrated model reduces
to the Week XVI formula at its default parameters, that fitting lowers the error, and that
the calibrated graph keeps A* optimal. v2 parts (smooth profile, per-category sensitivity,
JICA2020 corridors) use the full city graph data_ub_full.
"""
import math
import os
import random
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import datetime as dt  # noqa: E402

import places as PL  # noqa: E402
import traffic_bn as BN  # noqa: E402
import ub_published as UP  # noqa: E402
from graph import Graph  # noqa: E402
from search import astar, ucs  # noqa: E402
from traffic import ROAD_CLASS_K, expected_edge_time, road_class  # noqa: E402

DATA = "data_osm"


def run_tests():
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"[{'PASS' if cond else 'FAIL'}] {name}")
        ok = ok and bool(cond)

    # 1. Hand: level factor. GPS2013 weekday, categories 1/4/5:
    #    evening mean (9.1 + 12.7 + 11.8) / 3 = 11.2;  8.9 / 11.2 = 0.7946
    #    daytime mean (34.1+11.4+9.1 + 17.6+18.5+12.7 + 17.1+20.0+11.8) / 9 = 152.3 / 9 = 16.922;  13 / 16.922 = 0.7682
    #    mean = 0.7814 -> 0.781
    check("Hand: level factor 2013 -> 2019-2021 = 0.781", UP.level_factor() == 0.781)
    tg = UP.targets()
    t1 = [x for x in tg if x["cat"] == 1 and x["band"] == "evening" and x["day"] == "workday"][0]
    check("Hand: target = GPS2013 x factor (cat 1, evening, weekday: 9.1 x 0.781 = 7.11)",
          len(tg) == 32 and t1["kmh"] == round(9.1 * 0.781, 2))

    # 2. Time bands
    def bw(h, m):
        return UP.band_weights(dt.datetime(2026, 12, 23, h, m))
    check("Bands: 08:15 morning, 13:00 midday, 18:00 evening, 23:00 and 03:00 night",
          bw(8, 15) == {"morning": 1.0} and bw(13, 0) == {"midday": 1.0} and bw(18, 0) == {"evening": 1.0}
          and bw(23, 0) == {"night": 1.0} and bw(3, 0) == {"night": 1.0})
    check("Bands: shoulders 07:00 and 21:00 mix their neighbours half and half",
          bw(7, 0) == {"night": 0.5, "morning": 0.5} and bw(21, 0) == {"evening": 0.5, "night": 0.5})

    # 3. Distributions
    d = UP.demand_dist(1.0)
    check("Demand bell: sums to 1, symmetric around medium for m = 1",
          abs(d.sum() - 1) < 1e-12 and abs(d[0] - d[2]) < 1e-12 and d[1] > d[0])
    p = UP.default_params()
    pc = UP.p_congestion(p, {"morning": 1.0}, "workday", "term", "snow")
    pcb = UP.p_congestion(p, {"morning": 1.0}, "workday", "break", "snow")
    check("P(C) sums to 1; a school break lowers P(high) on a workday morning",
          abs(sum(pc.values()) - 1) < 1e-9 and pcb["high"] < pc["high"])

    # 4. At a = 0.7 with no boosts the street time is exactly the Week XVI formula
    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    rows = PL.load(DATA)
    S = UP.Streets(g, rows)
    t = S.expected_time(p, pc)
    worst = max(abs(t[i] - expected_edge_time(e["distance_km"], e["speed_kmh"], e.get("base_congestion", e["congestion"]), pc,
                                              ROAD_CLASS_K[road_class(e["speed_kmh"], e.get("highway"))],
                                              e.get("signals", 0)))
                for i, e in enumerate(g.edges))
    check(f"Default parameters reproduce traffic.expected_edge_time (max diff {worst:.1e} min)", worst < 1e-9)

    # 5. Hand: one street with the calibrated slope. 1 km, 60 km/h, base 0.55, k 1, no lights,
    #    a = 0.95, all traffic 'high' -> c = 0.80 -> speed 60 * (1 - 0.76) = 14.4 km/h -> 4.1667 min
    one = UP.Streets.__new__(UP.Streets)
    import numpy as np
    one.dist, one.limit, one.base, one.k, one.sig = (np.array([1.0]), np.array([60.0]), np.array([0.55]),
                                                     np.array([1.0]), np.array([0.0]))
    one.center_w, one.market = np.array([0.0]), np.array([False])
    th = one.expected_time({"a": 0.95, "b_center": 0.0, "b_market": 0.0}, {"low": 0, "medium": 0, "high": 1})
    check("Hand: 1 km at 60 km/h, c = 0.80, a = 0.95 -> 14.4 km/h, 4.167 min", abs(th[0] - 1 / 14.4 * 60) < 1e-9)
    one.center_w = np.array([1.0])
    th2 = one.expected_time({"a": 0.95, "b_center": 0.1, "b_market": 0.0}, {"low": 0, "medium": 0, "high": 1})
    check("Hand: +0.10 centre boost -> c = 0.90 -> 60 * (1 - 0.855) = 8.7 km/h", abs(th2[0] - 1 / 8.7 * 60) < 1e-9)

    # 6. Fitting lowers the error against the published targets, and parameters round-trip
    l0 = UP.loss(S, UP.default_params(), tg)
    fp = UP.fit(S, rounds=2)
    l1 = UP.loss(S, fp, tg)
    check(f"Fit lowers the RMS log error on data_osm ({math.sqrt(l0):.2f} -> {math.sqrt(l1):.2f})", l1 < l0)
    with tempfile.TemporaryDirectory() as tmp:
        f = os.path.join(tmp, "p.json")
        UP.save_params(fp, f)
        check("Parameters save and load unchanged", UP.load_params(f) == fp)

    # 7. Calibrated graph: never faster than free flow (A* admissible), A* == UCS
    before = [e["time_min"] for e in g.edges]
    gp, pcp, ev = UP.apply_published(g, "2026-12-23 18:00", "snow", fp, streets=S)
    free = all(e["time_min"] >= e["distance_km"] / e["speed_kmh"] * 60 - 0.011 for e in gp.edges)
    check("Calibrated street times >= free-flow time (heuristic stays admissible)", free)
    check("apply_published reads the calendar: Wed 18:00 = evening band, workday",
          ev["bands"] == {"evening": 1.0} and ev["day"] == "workday" and abs(sum(pcp.values()) - 1) < 1e-9)
    rnd = random.Random(7)
    nodes = list(gp.nodes)
    same = 0
    for _ in range(40):
        s_, t_ = rnd.sample(nodes, 2)
        a_, u_ = astar(gp, s_, t_), ucs(gp, s_, t_)
        same += (a_[0] is None and u_[0] is None) or (a_[0] is not None and abs(a_[1] - u_[1]) < 1e-6)
    check(f"A* and UCS find the same optimal cost on the calibrated graph ({same}/40)", same == 40)
    check("Original graph untouched by apply_published", [e["time_min"] for e in g.edges] == before
          and any(e["time_min"] != b for e, b in zip(gp.edges, before)))

    # 8. Calibrated model slower at the evening peak than Week XVI on main roads (the point of it)
    mainmask = S.cat[1] | S.cat[4] | S.cat[5] | S.cat[6]
    v_cal = S.avg_speed(S.expected_time(fp, UP.p_congestion(fp, {"evening": 1.0}, "workday", "term", "clear")), mainmask)
    v_xvi = S.avg_speed(S.expected_time(UP.default_params(),
                                        BN.CalendarBN().congestion_dist("clear", "evening_peak", "workday", "term")), mainmask)
    check(f"Evening peak on main roads: calibrated {v_cal:.1f} km/h < Week XVI {v_xvi:.1f} km/h", v_cal < v_xvi)

    # ------------------------------ v2 ------------------------------
    # 9. Hand: smooth daily profile (anchors 05:00 night, 07:00 morning, 19:00 evening, 21:30 night)
    def sw(h, m):
        return {k: round(v, 6) for k, v in UP.band_weights(dt.time(h, m), "smooth").items() if v > 0}
    check("Hand: smooth profile 06:00 = half night / half morning, 07:00 = morning, 18:00 = evening",
          sw(6, 0) == {"night": 0.5, "morning": 0.5} and sw(7, 0) == {"morning": 1.0} and sw(18, 0) == {"evening": 1.0})
    check("Hand: smooth profile 19:30 = 0.8 evening + 0.2 night (ramp 19:00-21:30), 23:00 = night",
          sw(19, 30) == {"evening": 0.8, "night": 0.2} and sw(23, 0) == {"night": 1.0})
    # 10. Hand: a run's band weights are the minute average. 07:00-08:34 flat: 30 of 94 minutes are the
    #     07:00-07:30 shoulder (half night) -> night 15/94 = 0.15957
    rw = UP.run_band_weights("07:00", "08:34")
    check("Hand: run 07:00-08:34 (flat bands): night weight 15/94 = 0.1596, morning 79/94",
          abs(rw["night"] - 15 / 94) < 1e-9 and abs(rw["morning"] - 79 / 94) < 1e-9)
    # 11. Hand: per-category sensitivity and base. 1 km trunk (cat 6), 60 km/h, base 0.45, assumed k 0.5,
    #     kappa 2 -> k 1.0, beta +0.1 -> base 0.55; 'high' -> c = 0.55 + 0.25 = 0.80; a 0.95 -> 14.4 km/h
    one.k, one.base, one.center_w = np.array([0.5]), np.array([0.45]), np.array([0.0])
    one.group = np.array([6])
    th3 = one.expected_time({"a": 0.95, "b_center": 0.0, "kappa": {"6": 2.0}, "beta": {"6": 0.1}},
                            {"low": 0, "medium": 0, "high": 1})
    check("Hand: trunk edge, kappa 2 (k 0.5 -> 1.0), beta +0.1 -> c 0.80 -> 14.4 km/h", abs(th3[0] - 1 / 14.4 * 60) < 1e-9)
    one.group = np.array([0])
    th4 = one.expected_time({"a": 0.95, "b_center": 0.0, "kappa": {"6": 2.0}, "beta": {"6": 0.1}},
                            {"low": 0, "medium": 0, "high": 1})
    check("Hand: an edge outside the GPS2013 categories keeps the assumed k and base (c 0.575)",
          abs(th4[0] - 1 / (60 * (1 - 0.95 * 0.575)) * 60) < 1e-9)

    # 12. JICA2020 corridors on the full city graph
    gf = Graph().load("data_ub_full/nodes.csv", "data_ub_full/edges.csv")
    Sf = UP.Streets(gf, PL.load("data_ub_full"))
    R = UP.Corridors(gf)
    lens = {c: (R.km[(c, "out")], R.km[(c, "home")], km) for c, km, *_ in UP.JICA2020}
    check("JICA2020: 24 runs, corridors placed on the graph, both directions within 12 % of the published length",
          len(R.runs) == 24 and R.ok() and all(abs(o / k - 1) <= 0.12 and abs(h / k - 1) <= 0.12 for o, h, k in lens.values()))
    check("JICA2020: the corridor routes are connected paths", all(
        all(gf.edges[a_]["dst"] == gf.edges[b_]["src"] for a_, b_ in zip(r, r[1:])) for r in R.routes.values()))
    check("Corridors do not cover the small data_osm graph (the tools then say so instead of guessing)",
          not UP.Corridors(g).ok())

    # 13. v2 fit: better on the JICA runs than Week XVI and v1, including on a corridor it did not see
    v1 = UP.fit(Sf, rounds=2)
    tr = [i for i, r in enumerate(R.runs) if r["corridor"] != 2]
    te = [i for i, r in enumerate(R.runs) if r["corridor"] == 2]
    p2 = UP.fit_v2(Sf, R, runs_idx=tr, x0=v1)
    e_xvi = UP.run_errors(UP.xvi_run_speeds(Sf, R), R, te)["mean_abs_pct"]
    e_v1 = UP.run_errors(R.speeds(Sf, v1), R, te)["mean_abs_pct"]
    e_v2 = UP.run_errors(R.speeds(Sf, p2), R, te)["mean_abs_pct"]
    check(f"Corridor 2 held out: v2 {e_v2:.1f}% < v1 {e_v1:.1f}% < Week XVI {e_xvi:.0f}% (mean |error|)",
          e_v2 < e_v1 < e_xvi)
    check("v2 parameters stay inside their bounds and keep the prior's form",
          all(UP._bounds(n)[0] - 1e-9 <= x_ <= UP._bounds(n)[1] + 1e-9 for n, x_ in zip(UP.V2_NAMES, UP.v2_vector(p2)))
          and p2["profile"] == "smooth" and p2["version"] == 2 and set(p2["kappa"]) == {"1", "4", "5", "6"})
    with tempfile.TemporaryDirectory() as tmp:
        f = os.path.join(tmp, "p2.json")
        UP.save_params(p2, f)
        check("v2 parameters save and load unchanged", UP.load_params(f) == p2)

    # 14. v2 in routing: admissible and optimal on the full graph
    gp2, pc2, ev2 = UP.apply_published(gf, "2026-12-23 18:00", "clear", p2, streets=Sf)
    check("v2 calibrated street times >= free-flow time", all(
        e["time_min"] >= e["distance_km"] / e["speed_kmh"] * 60 - 0.011 for e in gp2.edges))
    rnd = random.Random(11)
    nodes2 = list(gp2.nodes)
    same2 = 0
    for _ in range(8):
        s_, t_ = rnd.sample(nodes2, 2)
        a_, u_ = astar(gp2, s_, t_), ucs(gp2, s_, t_)
        same2 += (a_[0] is None and u_[0] is None) or (a_[0] is not None and abs(a_[1] - u_[1]) < 1e-6)
    check(f"v2: A* and UCS find the same optimal cost on the full city graph ({same2}/8)", same2 == 8)

    # 15. Graph-specific parameters (ANALYSIS.md 13.16): data_osm uses its own v2 refit, data_ub_full the default
    import subprocess
    import app
    po, note_o = app.published_params("data_osm")
    pf, note_f = app.published_params("data_ub_full")
    check("app.published_params: data_osm -> its refit (graph data_osm, named in the note); data_ub_full -> the "
          "default file, no note", po.get("graph") == "data_osm" and "rl_world_params_data_osm.json" in note_o
          and pf == UP.load_params() and note_f is None and app.published_params("data_osm/")[1] == note_o)
    go = Graph().load("data_osm/nodes.csv", "data_osm/edges.csv")
    So, Ro = UP.Streets(go, PL.load("data_osm")), UP.Corridors(go)
    e_old = UP.run_errors(Ro.speeds(So, pf), Ro)
    e_new = UP.run_errors(Ro.speeds(So, po), Ro)
    check(f"JICA corridors on data_osm (placed approximately: a waypoint snaps 0.85 km away): default parameters "
          f"{e_old['mean_abs_pct']:.1f}% (bias {e_old['bias_pct']:+.1f}%) -> data_osm refit {e_new['mean_abs_pct']:.1f}% "
          f"(bias {e_new['bias_pct']:+.1f}%)", e_old["bias_pct"] > 15 and abs(e_new["bias_pct"]) < 5
          and e_new["mean_abs_pct"] < 15)
    base = [sys.executable, "app.py", "--published", "--from-place", "Зайсан", "--to-place", "Сүхбаатарын талбай",
            "--depart", "2026-12-23 08:15"]
    out_o = subprocess.run(base[:2] + ["--data", "data_osm"] + base[2:], cwd=HERE, capture_output=True, text=True).stdout
    out_f = subprocess.run(base[:2] + ["--data", "data_ub_full"] + base[2:], cwd=HERE, capture_output=True, text=True).stdout
    check("app.py --published names the parameter file on data_osm, and prints no extra text on data_ub_full",
          "parameters: results/rl_world_params_data_osm.json" in out_o.splitlines()[0]
          and "parameters:" not in out_f and out_f.startswith("[Published-calibrated]"))

    print("\nALL TESTS PASSED" if ok else "\nSOME TESTS FAILED")
    return ok


def test_published():  # pytest entry point
    assert run_tests()


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
