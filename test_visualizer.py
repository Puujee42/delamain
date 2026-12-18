"""test_visualizer.py - tests for visualizer.py (headless, matplotlib Agg; no window).

    python3 test_visualizer.py
    python3 -m pytest -v
"""
import os
import random
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def run_tests():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import visualizer as V
    import traffic as T
    from search import astar, ucs

    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"[{'PASS' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    model = V.Model()

    # 1. the expansion recorder sees exactly what search.py counts, and does not change results
    g = model.graph("city")
    same = True
    for s, t in [("N01", "N15"), ("N09", "N06"), ("N04", "N05"), ("N03", "N13")]:
        for fn in (ucs, astar):
            r = V.run_search(fn, g, s, t, "time")
            p, c, n = fn(g, s, t, "time")
            same &= r["path"] == p and r["cost"] == c and r["expanded"] == n == len(r["expanded_nodes"])
    check("Recorder: expanded node list length == search.py count, same path and cost", same)

    # 2. the summary agrees with app.py numbers (Week XIV hand case H)
    st = dict(V.default_state("city"), weather="snow", time="evening_peak", road_class=True, src="N04", dst="N05")
    res = model.compute(st)
    txt = V.summary_text(st, res)
    check("Summary: N04->N05 snow+evening road-class = 12.57 min via Bayangol, Khan-Uul, UCS == A*",
          "12.57 min" in txt and "Bayangol -> Khan-Uul District -> Zaisan" in txt and "same optimal cost: YES" in txt)

    # 3. Hand case J - diagnostic reasoning shown in the BN tab.
    #    P(W | T=morning_peak, C=high) ~ P(W) * P(high | W, morning):
    #      clear 0.70*0.40 = 0.28, snow 0.15*0.65 = 0.0975, rain 0.15*0.50 = 0.075, sum 0.4525
    #      -> clear 0.6188, snow 0.2155, rain 0.1657
    post, ev = V.bn_marginals(dict(V.default_state(), time="morning_peak", congestion="high"))
    hand = {"clear": 0.28 / 0.4525, "snow": 0.0975 / 0.4525, "rain": 0.075 / 0.4525}
    check("Hand J: P(W | morning peak, C=high) = 0.619 / 0.215 / 0.166, observed nodes one-hot",
          all(abs(post["weather"][w] - hand[w]) < 1e-12 for w in hand)
          and post["time"]["morning_peak"] == 1.0 and post["congestion"]["high"] == 1.0)

    # 4. sampling agrees with exact inference (predictive and diagnostic) and the query choice is sensible
    rng = random.Random(5)
    q1, e1 = V.query_of(dict(V.default_state(), weather="snow", time="evening_peak"))
    q2, e2 = V.query_of(dict(V.default_state(), time="morning_peak", congestion="high"))
    q3, e3 = V.query_of(dict(V.default_state(), weather="snow", time="evening_peak", congestion="high"))
    err = max(max(abs(v - T.posterior(q, e)[k]) for k, v in V.sample_dist(q, e, 20000, rng).items())
              for q, e in [(q1, e1), (q2, e2)])
    check(f"Sampling vs exact (20000 samples, predictive + diagnostic): max error {err:.4f} < 0.02",
          err < 0.02 and (q1, q2, q3) == ("congestion", "weather", "congestion") and "congestion" not in e3)

    # 5. all four views draw on all three graphs; Checks tab passes
    drawn, all_pass = 0, True
    for gname in ("ub", "ub_l", "city", "scale", "osm"):
        st = dict(V.default_state(gname), weather="rain", time="morning_peak", road_class=True, samples=500)
        res = model.compute(st)
        import viz_bayes as VBN
        import viz_drive3d as VD
        bn_, k_, ev_, folder_ = V.drive_inputs(st)
        drive = VD.build(model.graph(gname), folder_, st["src"], st["dst"], bn_, k_, ev_)
        for fn in (lambda f: V.draw_map(f, st, res), lambda f: V.draw_bn(f, st), lambda f: V.draw_cpd(f, st),
                   lambda f: VBN.draw_bn_explained(f, st, res), lambda f: VD.draw_drive3d(f, drive)):
            fig = plt.figure(); fn(fig); fig.canvas.draw(); plt.close(fig); drawn += 1
        fig = plt.figure()
        ck = V.draw_checks(fig, model, st, V.checks(model, st, pairs=60))
        fig.canvas.draw(); plt.close(fig); drawn += 1
        all_pass &= ck["bad"] == 0 and ck["sums_ok"]
    check(f"All 6 views drawn on UB small + large, city, 64-node and OSM graphs ({drawn} figures); UCS == A* in Checks",
          drawn == 30 and all_pass)

    # 6. step-by-step tracer == search.py on every pair (city graph, plain and snow+evening road-class)
    import viz_trace as VT
    import viz_tabs as VB
    gc = T.apply_conditions(g, "snow", "evening_peak", by_class=True)
    ids = list(g.nodes)
    runs = bad = 0
    for gg in (g, gc):
        for s_ in ids:
            for t_ in ids:
                if s_ == t_:
                    continue
                for cost in ("time", "dist"):
                    for algo, fn in (("ucs", ucs), ("astar", astar)):
                        p_, c_, x_ = fn(gg, s_, t_, cost)
                        tr = VT.run_trace(gg, s_, t_, cost, algo)
                        runs += 1
                        bad += not (tr.path == p_ and tr.cost == c_ and tr.expanded == x_)
    check(f"Tracer == search.py (path, cost, expanded) on {runs} runs (mismatches {bad})", runs == 1680 and bad == 0)

    # 7. the highlighted code lines are the right ones in search.py
    okl = True
    for algo in ("ucs", "astar"):
        src, first, idx = VT.code_lines(algo)
        okl &= "heappush" in src[idx["push"]] and "heappop" in src[idx["pop"]] and "nc = c + w" in src[idx["relax"]]
    check("Code view: push / pop / relax events point at the matching lines of search.py", okl)

    # 8. Hand case K - the Route tab explanation of one road.
    #    N04 -> N14 Peace Avenue, 1.757 km, 50 km/h (main, k=1), base 0.50, snow + evening [0.03, 0.22, 0.75]
    #    c(level) = 0.25 / 0.50 / 0.75;  E[c] = 0.03*0.25 + 0.22*0.50 + 0.75*0.75 = 0.0075 + 0.11 + 0.5625 = 0.68
    #    time = 1.757 / (50 * (1 - 0.7*0.68)) * 60 = 1.757 / 26.2 * 60 = 4.024 -> 4.02 min
    st = dict(V.default_state("city"), weather="snow", time="evening_peak", road_class=True, src="N04", dst="N05")
    res = model.compute(st)
    segs = VT.route_segments(res["g"], res["base"], res["astar"]["path"])
    text, used = VT.explain_edge(segs[0], st)
    check(f"Hand K: segment 1 N04->N14 E[c] = 0.68 -> 4.02 min; segment minutes add up to the route cost "
          f"({sum(x['minutes'] for x in segs):.2f})",
          "E[c] = 0.03*0.250 + 0.22*0.500 + 0.75*0.750 = 0.6800" in text and "= 4.02 min" in text
          and abs(sum(x["minutes"] for x in segs) - res["astar"]["cost"]) < 1e-9
          and used[-1] == "Graph.travel_time_min")

    # 9. pipeline shows what is used; every method has its key line found in the source
    pl = {m: act for _, m, act, _ in VT.pipeline(dict(st, expected_time=True))}
    keys_ok = all(any(k for _, k in VB.method_listing(m)[1]) for m in VT.METHODS if m in VB.KEY_LINES)
    check("Pipeline: road class + E[t] on, E[c] off; every method view highlights its key line",
          pl["traffic.edge_congestion"] and pl["traffic.expected_edge_time"]
          and not pl["traffic.expected_edge_congestion"] and keys_ok)

    # 10. route and step views draw on all three graphs
    n = 0
    for gname in ("ub", "ub_l", "ub_full", "city", "scale", "osm"):
        st2 = dict(V.default_state(gname), weather="rain", time="morning_peak", road_class=True)
        r2 = model.compute(st2)
        sg = VT.route_segments(r2["g"], r2["base"], r2["astar"]["path"])
        fig = plt.figure(); VB.draw_route(fig, st2, r2, sg, VB.default_selected(sg)); fig.canvas.draw(); plt.close(fig)
        fig = plt.figure(); fin = VB.draw_trace_final(fig, r2["g"], st2); fig.canvas.draw(); plt.close(fig)
        n += fin["astar"].cost == r2["astar"]["cost"] and fin["astar"].steps < fin["ucs"].steps
    check(f"Route + step views drawn on 6 graphs (incl. the full street graph); A* finishes in fewer steps than "
          f"UCS on {n}/6", n == 6)

    # 11. Hand case L - the "Bayes network (explained)" tab, snow, workday, morning peak, school term:
    #     P(R) = 0.05 / 0.85 / 0.10 (PRIOR_CPD_DEMAND row); P(high | R, snow) = 0.25 / 0.65 / 0.75
    #     P(high) = 0.05*0.25 + 0.85*0.65 + 0.10*0.75 = 0.0125 + 0.5525 + 0.075 = 0.64
    import viz_bayes as VBN
    import traffic_bn as BN
    stl = dict(V.default_state("city"), weather="snow", time="morning_peak", day="workday", school="term",
               src="N04", dst="N05")
    resl = model.compute(stl)
    xl = VBN.explain(stl, resl)
    exp_hand = sum(xl["pc"][c] * xl["times"][c] for c in T.LEVEL)
    check("Hand L: explained tab P(high) = 0.05*0.25 + 0.85*0.65 + 0.10*0.75 = 0.64, contributions add up, "
          "formula text, 6 what-if bars, expected route minutes = sum P(c) t(c)",
          abs(xl["pc"]["high"] - 0.64) < 1e-12 and abs(xl["contrib"]["high"]["medium"] - 0.5525) < 1e-12
          and all(abs(sum(xl["contrib"][c].values()) - xl["pc"][c]) < 1e-12 for c in T.LEVEL)
          and "0.05x0.25 + 0.85x0.65 + 0.10x0.75 = 0.64" in VBN.formula(xl) and len(xl["whatif"]) == 6
          and abs(xl["exp_min"] - exp_hand) < 1e-9 and xl["times"]["low"] < xl["times"]["high"])
    xu = VBN.explain(V.default_state("city"))
    check("Explained tab with nothing known equals the network's prior P(C) (unknown inputs averaged out)",
          all(abs(xu["pc"][c] - BN.CalendarBN().congestion_dist()[c]) < 1e-9 for c in T.LEVEL) and xu["times"] is None)
    check("Day type / school set -> routing uses the Week XVI network (summary and P(congestion) follow it)",
          V.uses_xvi(stl) and abs(resl["p"]["high"] - 0.64) < 1e-12 and "Week XVI" in V.summary_text(stl, resl)
          and not V.uses_xvi(st) and "Week XIII" in V.summary_text(st, res))

    # 11b. 3D drive tab: same routes as the browser page, the car moves along them, follow mode stays in its window
    import viz_drive3d as VD
    import city3d as C3
    std = dict(V.default_state("osm"), weather="snow", day="workday", school="term", time="morning_peak", road_class=True)
    bn_, k_, ev_, folder_ = V.drive_inputs(std)
    D = VD.build(model.graph("osm"), folder_, std["src"], std["dst"], bn_, k_, ev_)
    _, sc3 = V.export_3d(model, std, os.path.join(tempfile.gettempdir(), "viz_city3d_test.html"))
    check("3D drive tab: P(C) and the minutes of every mode equal the browser page (city3d.py)",
          D["p"] == sc3["p"] and all(abs(D["routes"][m]["minutes"] - sc3["routes"][m]["minutes"]) < 1e-9 for m in VD.MODES))
    r = D["routes"]["bayes"]
    c0, cm, c1 = VD.car_at(r, 0), VD.car_at(r, r["T"] / 2), VD.car_at(r, r["T"] + 5)
    sx, sy = r["segs"][0]["xy"][0]
    ex, ey = r["segs"][-1]["xy"][-1]
    check("car_at: starts at the start, ends at the end (clamped), half the time is part-way along",
          abs(c0["x"] - sx) < 1e-9 and abs(c0["y"] - sy) < 1e-9 and abs(c1["x"] - ex) < 1e-6
          and abs(c1["d"] - r["D"]) < 1e-6 and 0 < cm["d"] < r["D"])
    check("time_at_dist inverts the car's distance (speed profile click)",
          abs(VD.time_at_dist(r, cm["d"]) - r["T"] / 2) < 1e-6)
    sc_high = VD.street_congestion(D, "high")
    check("level colours = clip(base + k * SHIFT) (high >= Bayes >= low street by street, within [0, 0.95])",
          (sc_high >= VD.street_congestion(D, "low") - 1e-12).all() and sc_high.max() <= T.C_MAX)
    fig = plt.figure(figsize=(12, 7.5))
    A = VD.draw_drive3d(fig, D, mode="high", follow=True, t=r["T"] / 3)
    fig.canvas.draw()
    c = VD.car_at(D["routes"]["high"], r["T"] / 3)
    segs = A["clip_sets"][0][0]._segments3d if A["clip_sets"] else []  # 3D data (get_segments is projected)
    inside = all(abs(x - c["x"]) <= VD.FOLLOW_KM + 1e-9 and abs(y - c["y"]) <= VD.FOLLOW_KM + 1e-9
                 for sg in segs for x, y in np.asarray(sg)[:, :2])
    check(f"Follow car: only street pieces inside the {2 * VD.FOLLOW_KM:.1f} km window are drawn ({len(segs)} pieces)",
          inside and len(segs) > 0)
    plt.close(fig)

    # 12. snapshot mode writes the 8 PNGs
    with tempfile.TemporaryDirectory() as d:
        import io
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()):
            files = V.snapshot(dict(V.default_state("city"), weather="snow", time="morning_peak"), d)
        sizes = [os.path.getsize(f) for f in files]
    check(f"--snapshot writes 8 PNG files ({', '.join(os.path.basename(f) for f in files)})",
          len(files) == 8 and all(s > 10000 for s in sizes) and any("drive3d" in f for f in files))

    print("\nALL TESTS PASSED" if ok else "\nSOME TESTS FAILED")
    return ok


def test_visualizer():  # pytest entry point
    cwd = os.getcwd()
    os.chdir(HERE)
    try:
        assert run_tests()
    finally:
        os.chdir(cwd)


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
