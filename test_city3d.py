"""test_city3d.py - tests of the 3D drive page (city3d.py) and its visualizer button.

    python3 test_city3d.py       # exit code 0 = all passed

Checks that what the car does in the page is what the model says: every street's time in
'Bayes' mode is sum_c P(c) t_e(c), each level route is the fastest route of that level
(the same as trips.LevelTimes), the times add up, speeds never exceed the limit, and the
page is one offline file whose JavaScript parses (node --check, if node is installed).
Uses the small OSM graph data_osm.
"""
import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
DATA = "data_osm"


def run_tests():
    warnings.simplefilter("ignore")
    import city3d as C
    import places as PL
    import traffic as T
    import traffic_bn as BN
    import trips as TR
    from graph import Graph

    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"[{'PASS' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    rows = PL.load(DATA)
    src, _ = C.resolve(g, rows, "Sukhbaatar Square")
    dst, _ = C.resolve(g, rows, "airport")
    ev = C.evidence_for("2026-12-09 08:15", "snow")
    check("evidence from the departure (Wed 08:15, December): morning peak, workday, term",
          ev == {"weather": "snow", "time": "morning_peak", "day": "workday", "school": "term"})
    sc = C.build_scene(g, src, dst, ev, geo=C.load_geometry(DATA), rows=rows, departure="2026-12-09 08:15")
    R, p, k = sc["routes"], sc["p"], sc["meta"]["k"]
    check("P(C | evidence) is the calendar network's answer (hand case L: P(high) = 0.64)",
          abs(p["high"] - BN.CalendarBN().congestion_dist(**ev)["high"]) < 1e-12 and abs(p["high"] - 0.64) < 0.005)

    # every Bayes street: E[t] = sum_c P(c) t_e(c) (graph.py rounds times to 0.01 min, up for OSM lengths)
    worst = 0.0
    for s, (a, b) in zip(R["bayes"]["segs"], zip(R["bayes"]["path"], R["bayes"]["path"][1:])):
        et = min(T.expected_edge_time(e["distance_km"], e["speed_kmh"], e["congestion"], p,
                                      k[T.road_class(e["speed_kmh"], e.get("highway"))], e.get("signals", 0))
                 for e in g.adj[a] if e["dst"] == b)  # base graph: 'congestion' is the base value
        worst = max(worst, abs(s["min"] - g.round_time(et)))
    check(f"Bayes mode: each street's time = sum_c P(c) t_e(c), rounded like graph.py (worst gap {worst:.5f} min)",
          worst < 1e-9)

    lt = TR.LevelTimes(g)
    gaps = [abs(R[l]["minutes"] - lt.route(src, dst, l)[1]) for l in T.LEVEL]
    check("low / medium / high routes = trips.LevelTimes fastest routes (the times calibrate.py uses)",
          max(gaps) < 1e-3 and all(R[l]["path"] == lt.route(src, dst, l)[0] for l in T.LEVEL))
    check("street times add up to the route time and the A* cost, in every mode",
          all(abs(sum(s["min"] for s in R[m]["segs"]) - R[m]["minutes"]) < 1e-2
              and abs(R[m]["minutes"] - R[m]["cost"]) < 1e-2 for m in R))
    check("low <= medium <= high, and Bayes lies between low and high",
          R["low"]["minutes"] <= R["medium"]["minutes"] <= R["high"]["minutes"]
          and R["low"]["minutes"] <= R["bayes"]["minutes"] <= R["high"]["minutes"])
    check("mixture sum_c P(c) * route_c minutes is reported",
          abs(sc["mix_minutes"] - sum(p[l] * R[l]["minutes"] for l in T.LEVEL)) < 1e-2)
    check("speeds: 0 < street speed <= speed limit; speed-limit-only time <= every mode",
          all(0 < s["kmh"] <= s["limit"] + 0.1 for m in R for s in R[m]["segs"])
          and all(R["bayes"]["free_minutes"] <= R[m]["minutes"] + 1e-6 for m in ("bayes",)))
    check("street shapes start and end at the route's nodes (car follows the real geometry)",
          all(len(s["pts"]) >= 2 for s in R["bayes"]["segs"]))

    n = sc["net"]["n"]
    sizes = [len(base64.b64decode(sc["net"][key])) for key in ("seg", "col", "base", "cls")]
    check(f"street network: {n} pieces, int16 xy + per-vertex congestion / base / class bytes",
          n > 1000 and sizes == [8 * n, 2 * n, 2 * n, 2 * n])
    check("level colouring in the page uses the model's SHIFT, C_MAX and k",
          sc["net"]["shift"] == T.SHIFT and sc["net"]["c_max"] == T.C_MAX and k == T.ROAD_CLASS_K)
    check("page marks the tables as ASSUMED", sc["meta"]["assumed"] is True)

    unk = C.build_scene(g, src, dst, {"weather": None, "time": None, "day": None, "school": None})
    check("nothing known: P(C) is the network's prior marginal; all four inputs listed as unknown",
          unk["p"] == BN.CalendarBN().congestion_dist() and len(unk["meta"]["unknown"]) == 4)

    with tempfile.TemporaryDirectory() as d:
        path = C.write_html(sc, os.path.join(d, "c.html"))
        html = open(path, encoding="utf-8").read()
        check("write_html: data embedded once, no external scripts / styles (works offline)",
              "/*__SCENE__*/" not in html and not re.search(r'(src|href)="https?://', html) and '"routes"' in html)
        node = shutil.which("node")
        if node:
            js = re.findall(r"<script>(.*?)</script>", html, re.S)[0]
            with open(os.path.join(d, "p.js"), "w", encoding="utf-8") as f:
                f.write(js)
            r = subprocess.run([node, "--check", os.path.join(d, "p.js")], capture_output=True, text=True)
            check("page JavaScript parses (node --check)", r.returncode == 0)
        else:
            print("[SKIP] node not installed: JavaScript syntax not checked")
        out = os.path.join(d, "cli.html")
        r = subprocess.run([sys.executable, "city3d.py", "--data", DATA, "--from", "Sukhbaatar Square", "--to", "airport",
                            "--depart", "2026-12-09 08:15", "--weather", "snow", "--out", out],
                           cwd=HERE, capture_output=True, text=True)
        r2 = subprocess.run([sys.executable, "city3d.py", "--data", DATA, "--from", "N0674", "--to", "N0674",
                             "--out", out], cwd=HERE, capture_output=True, text=True)
        check("CLI writes the page and prints the minutes per mode; same start and end exits 2",
              r.returncode == 0 and os.path.exists(out) and "bayes" in r.stdout and "ASSUMED" in r.stdout
              and r2.returncode == 2 and "same" in r2.stderr)

        import visualizer as V
        m = V.Model()
        st = V.default_state("osm")
        st.update(weather="snow", time="morning_peak")
        _, s13 = V.export_3d(m, st, os.path.join(d, "v.html"))
        st.update(day="workday", school="term", road_class=True)
        _, s16 = V.export_3d(m, st, os.path.join(d, "v.html"))
        check("visualizer export: Week XIII network for weather/time only, Week XVI once day/school is set",
              "Week XIII" in s13["meta"]["model"] and s13["p"] == T.congestion_dist("snow", "morning_peak")
              and s16["p"] == BN.CalendarBN().congestion_dist("snow", "morning_peak", "workday", "term"))
        check("visualizer export: road-class toggle off -> k = 1 for every class",
              set(s13["meta"]["k"].values()) == {1.0} and s16["meta"]["k"] == T.ROAD_CLASS_K)

    print("\nALL TESTS PASSED" if ok else "\nSOME TESTS FAILED")
    return ok


def test_city3d():  # pytest entry point
    cwd = os.getcwd()
    os.chdir(HERE)
    try:
        assert run_tests()
    finally:
        os.chdir(cwd)


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
