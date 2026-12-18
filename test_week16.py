"""test_week16.py - Week XVI tests (same PASS/FAIL style as the other suites).

    python3 test_week16.py       # exit code 0 = all passed

Covers: the calendar network (traffic_bn.run_tests: CPDs, hand calculations, EM), the
calendar rules, places.csv (snapping, dedup, ids), the fuzzy name search, the new CLI
options (--places, --search, --from-place/--to-place, --depart/--day/--school, --cpd),
UCS == A* and heuristic consistency under the new network on the real OSM graph,
trips.csv reading and the Week XVI calibration (k recovery without noise, saved JSON).
"""
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def app(*args):
    r = subprocess.run([sys.executable, "app.py", *args], cwd=HERE, capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def cost_of(out):
    return float(re.search(r"Cost  : ([\d.]+) min", out).group(1))


def run_tests():
    import datetime as dt

    import calendar_ub as cal
    import calibrate as C
    import places as PL
    import traffic as T
    import traffic_bn as BN
    import trips as TR
    from experiments_week15 import sample_pairs
    from graph import Graph, haversine_km
    from search import astar, ucs

    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"[{'PASS' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    # 1. the network's own tests (hand cases K, L, EM recovery, ...)
    buf = io.StringIO()
    with redirect_stdout(buf):
        res = BN.run_tests()
    check(f"traffic_bn.py run_tests() all green ({buf.getvalue().count('[PASS]')} PASS)", res and "[FAIL]" not in buf.getvalue())

    # 2. calendar rules
    tb = lambda s: cal.time_bucket(dt.datetime.strptime(s, "%H:%M"))
    check("Time buckets: 07:29 off, 07:30 morning, 09:59 morning, 10:00 off, 17:00 evening, 20:29 evening, 20:30 off",
          [tb(x) for x in ("07:29", "07:30", "09:59", "10:00", "17:00", "20:29", "20:30")]
          == ["off_peak", "morning_peak", "morning_peak", "off_peak", "evening_peak", "evening_peak", "off_peak"])
    check("Day type: Thu 2026-12-03 workday, Sat 2026-12-05 weekend, Thu 2026-11-26 (Republic Day) holiday",
          cal.day_type(dt.date(2026, 12, 3)) == "workday" and cal.day_type(dt.date(2026, 12, 5)) == "weekend_holiday"
          and cal.day_type(dt.date(2026, 11, 26)) == "weekend_holiday")
    check("School: July = break, 3 Dec = term; evidence('2026-07-13 08:00') = morning, holiday (Naadam), break",
          cal.school_term(dt.date(2026, 7, 1)) == "break" and cal.school_term(dt.date(2026, 12, 3)) == "term"
          and cal.evidence("2026-07-13 08:00") == {"time": "morning_peak", "day": "weekend_holiday", "school": "break"})
    pd_, ps = cal.calendar_priors(2026)
    # 2026: 365 days, 104 weekend days. Weekday holidays (built-in + verified holidays.csv rows): 1 Jan Thu,
    # Tsagaan Sar 17-20 Feb Tue..Fri (4), 1 Jun Mon, Naadam 10 Jul Fri + 13-17 Jul Mon..Fri (6), 10 Nov Tue,
    # 26 Nov Thu, 29 Dec Tue -> 15; working Saturday 28 Feb +1 -> workdays 365 - 104 - 15 + 1 = 247.
    # Breaks: summer 16 Jun - 31 Aug (77) + 2-8 Nov (7) + 21-31 Dec (11) = 95 -> term 270
    check(f"P(workday) counted from the 2026 calendar = 247/365 (got {pd_['workday']:.4f}); P(term) = 270/365 "
          f"(got {ps['term']:.4f})", abs(pd_["workday"] - 247 / 365) < 1e-12 and abs(ps["term"] - 270 / 365) < 1e-12)

    # 2b. the calendar files change the evidence (temporary copies; the real files are restored)
    import contextlib
    saved = (cal.HOLIDAYS_FILE, cal.BREAKS_FILE)
    try:
        with tempfile.TemporaryDirectory() as d:
            def use(hol_rows, brk_rows):
                cal.HOLIDAYS_FILE, cal.BREAKS_FILE = f"{d}/h{len(cal._cache)}.csv", f"{d}/b{len(cal._cache)}.csv"
                with open(cal.HOLIDAYS_FILE, "w", encoding="utf-8") as f:
                    f.write("date,name,kind,status,source_url,note\n" + "".join(r + "\n" for r in hol_rows))
                with open(cal.BREAKS_FILE, "w", encoding="utf-8") as f:
                    f.write("start,end,name,status,source_url,note\n" + "".join(r + "\n" for r in brk_rows))
                cal._warned.clear()

            use([], [])
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                ev0 = cal.evidence("2026-02-18 08:15")
                ev1 = cal.evidence("2026-11-04 08:15")
            warned = err.getvalue().count("has no usable rows") == 2 and "count as workdays" in err.getvalue()
            use(["2026-02-18,Tsagaan Sar day 1,holiday,verified,x,", "2026-02-28,Working Saturday,workday,verified,x,",
                 "2026-03-04,Test,holiday,unverified,x,"], ["2026-11-02,2026-11-08,Term 1 break,verified,x,"])
            with contextlib.redirect_stderr(io.StringIO()) as err2:
                ev2 = cal.evidence("2026-02-18 08:15")
                ev3 = cal.evidence("2026-11-04 08:15")
                sat = cal.day_type(dt.date(2026, 2, 28))
                unv = cal.day_type(dt.date(2026, 3, 4))
            os.environ["CALENDAR_UNVERIFIED"] = "1"
            unv_on = cal.day_type(dt.date(2026, 3, 4))
            del os.environ["CALENDAR_UNVERIFIED"]
    finally:
        cal.HOLIDAYS_FILE, cal.BREAKS_FILE = saved
        cal._warned.clear()
    check("Empty holidays.csv / school_breaks.csv: a WARNING on stderr at runtime", warned)
    check(f"A holiday in holidays.csv changes the day type: Wed 2026-02-18 workday -> weekend_holiday "
          f"({ev0['day']} -> {ev2['day']})", ev0["day"] == "workday" and ev2["day"] == "weekend_holiday")
    check(f"A school break in school_breaks.csv changes the school term: Wed 2026-11-04 term -> break "
          f"({ev1['school']} -> {ev3['school']})", ev1["school"] == "term" and ev3["school"] == "break")
    check("A 'workday' row makes a Saturday a workday (2026-02-28); 'unverified' rows are ignored unless "
          "CALENDAR_UNVERIFIED=1", sat == "workday" and unv == "workday" and unv_on == "weekend_holiday")
    check("Real calendar files: Tsagaan Sar 2026-02-18 holiday, 2026-11-04 school break, 2026-06-10 term, "
          "2026-06-16 summer break, 2027-03-23 break",
          cal.evidence("2026-02-18 08:15")["day"] == "weekend_holiday" and cal.school_term(dt.date(2026, 11, 4)) == "break"
          and cal.school_term(dt.date(2026, 6, 10)) == "term" and cal.school_term(dt.date(2026, 6, 16)) == "break"
          and cal.school_term(dt.date(2027, 3, 23)) == "break")
    with open("holidays.csv", encoding="utf-8") as f:
        hrows = list(csv.DictReader(f))
    with open("school_breaks.csv", encoding="utf-8") as f:
        brows = list(csv.DictReader(f))
    check(f"Calendar files: every row has source_url and status verified/unverified ({len(hrows)} holidays, "
          f"{len(brows)} breaks)", all(r["source_url"].startswith("http") and r["status"] in ("verified", "unverified")
                                       for r in hrows + brows) and hrows and brows)

    # 2c. snap_warning: column consistent with snap_m; --search warns for far places
    with open("data_ub_full/places.csv", encoding="utf-8") as f:
        prow = list(csv.DictReader(f))
    rc, out, _ = app("--data", "data_ub_full", "--search", "157-р сургууль")  # w1334559874, 266 m from a road node
    line = lambda o, pid: next((ln for ln in o.splitlines() if pid in ln), "")
    check(f"places.csv snap_warning = yes exactly when snap_m > {PL.SNAP_WARN_M} m "
          f"({sum(r['snap_warning'] == 'yes' for r in prow)} places); --search warns for a far place, not for a near one",
          all((r["snap_warning"] == "yes") == (int(r["snap_m"]) > PL.SNAP_WARN_M) for r in prow)
          and rc == 0 and "[! 266 m" in line(out, "w1334559874") and "[!" not in line(out, "n4184452965"))

    # 3. places.csv on both real graphs
    for folder in ("data_osm", "data_ub_full"):
        g = Graph().load(f"{folder}/nodes.csv", f"{folder}/edges.csv")
        rows = PL.load(folder)
        bad_node = [r for r in rows if r["node_id"] not in g.nodes]
        bad_snap = [r for r in rows if abs(haversine_km(r["lat"], r["lon"], *g.nodes[r["node_id"]][1:]) * 1000 - r["snap_m"]) > 1]
        ids = [r["id"] for r in rows]
        groups = {}
        for r in rows:
            groups.setdefault((PL.skeleton(PL.display_name(r)), r["type"]), []).append(r)
        dup = sum(1 for grp in groups.values() for i, a in enumerate(grp) for b in grp[i + 1:]
                  if haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) * 1000 <= PL.DEDUP_M)
        check(f"{folder}/places.csv: {len(rows)} places, all on graph nodes ({len(bad_node)} bad), snap_m = real distance "
              f"({len(bad_snap)} bad), unique ids, no duplicates within {PL.DEDUP_M} m ({dup}), all <= {PL.MAX_SNAP_M} m",
              len(rows) > 4000 and not bad_node and not bad_snap and len(set(ids)) == len(ids) and dup == 0
              and max(r["snap_m"] for r in rows) <= PL.MAX_SNAP_M and all(r["name_mn"] or r["name_en"] for r in rows))
        if folder == "data_ub_full":
            gfull, rfull = g, rows
    st = {r["id"]: r for r in rfull}
    check("Places that are stations use the station's serving junction (airport w28902695 -> U33, square -> U01)",
          st["w28902695"]["node_id"] == "U33" and st["r15638347"]["node_id"] == "U01")
    check("Both names kept: Sukhbaatar Square has name_mn 'Сүхбаатарын талбай' and name_en 'Sukhbaatar Square'",
          st["r15638347"]["name_mn"] == "Сүхбаатарын талбай" and st["r15638347"]["name_en"] == "Sukhbaatar Square")

    # 4. fuzzy name search
    top = lambda q: PL.search(rfull, q)[0][1]
    check("skeleton: 'Сүхбаатар' == 'Sukhbaatar' == 'Suhbaatar'",
          PL.skeleton("Сүхбаатар") == PL.skeleton("Sukhbaatar") == PL.skeleton("Suhbaatar"))
    check("Search: 'sukhbaatar square' and 'Сүхбаатарын талбай' find the square; 'airport' finds the airport first",
          top("sukhbaatar square")["id"] == "r15638347" and top("Сүхбаатарын талбай")["id"] == "r15638347"
          and top("airport")["type"] == "airport")
    check("Search: 'naran tuul' (spaces, Latin) finds a Нарантуул place; 'МУИС' (alt name) finds the university; "
          "'train station' finds a railway station",
          "нарантуул" in PL.display_name(top("naran tuul")).lower() and top("МУИС")["type"] == "university"
          and top("train station")["type"] == "railway_station")
    try:
        PL.resolve(rfull, "qqqxxzzz")
        unknown = False
    except ValueError:
        unknown = True
    check("resolve(): place id works, nonsense text raises ValueError",
          PL.resolve(rfull, "w28902695")[0]["node_id"] == "U33" and unknown)

    # 5. CLI
    rc, out, _ = app("--data", "data_ub_full", "--search", "gandan")
    check("CLI --search lists matches with ids and nodes", rc == 0 and "Гандан" in out and "node " in out)
    rc, out, _ = app("--data", "data_ub_full", "--places")
    rc2, out2, _ = app("--data", "data_ub_full", "--places", "railway_station")
    check("CLI --places shows types with counts; --places railway_station lists the stations",
          rc == 0 and "bus_stop" in out and rc2 == 0 and "Улаанбаатар" in out2)
    rc, out, err = app("--data", "data_ub_full", "--from-place", "Sukhbaatar Square", "--to-place", "airport",
                       "--weather", "snow", "--depart", "2026-12-03 08:15", "--road-class")
    p = BN.CalendarBN().congestion_dist("snow", "morning_peak", "workday", "term")
    gc = T.apply_conditions(gfull, dist=p, by_class=True)
    _, c_lib, _ = astar(gc, "U01", "U33")
    check(f"CLI --from-place/--to-place + --depart: square -> airport, cost = library A* ({c_lib:.2f} min), "
          f"warning on stderr", rc == 0 and abs(cost_of(out) - c_lib) < 0.005 and "school=term" in out
          and "ASSUMPTIONS" in err)
    rc, _, err = app("--from", "N01", "--to", "N15", "--time", "evening", "peak", "--depart", "2026-12-03 08:15")
    check("CLI: --time contradicting --depart is a usage error", rc == 2 and "contradicts" in err)
    rc, _, err = app("--data", "data_ub_full", "--from-place", "qqqxxzzz", "--to", "U01")
    check("CLI: unknown place gives a clear error", rc != 0 and "no place matches" in err)
    rc, _, err = app("--from-place", "x", "--to", "N15")
    check("CLI: places on a graph without places.csv (15-node demo) explain how to build them",
          rc != 0 and "places.py build" in err)
    _, o_old, e_old = app("--from", "N01", "--to", "N15", "--weather", "snow", "--time", "morning", "peak")
    check("Week XIII path unchanged (no XVI warning, old [Bayes] line, 31.44 min)",
          o_old.startswith("[Bayes] weather=snow") and cost_of(o_old) == 31.44 and "ASSUMPTIONS" not in e_old)
    _, o_we, _ = app("--from", "N01", "--to", "N15", "--weather", "clear", "--time", "morning", "peak", "--day", "weekend")
    _, o_wd, _ = app("--from", "N01", "--to", "N15", "--weather", "clear", "--time", "morning", "peak", "--day", "workday")
    check(f"--day weekend is faster than --day workday in the morning ({cost_of(o_we)} < {cost_of(o_wd)} min)",
          cost_of(o_we) < cost_of(o_wd))

    # 6. optimality and admissibility under the new network (real OSM graph)
    g = Graph().load("data_osm/nodes.csv", "data_osm/edges.csv")
    pairs = sample_pairs(g, 100, seed=16)
    bad, slack = 0, float("inf")
    for ev in [("snow", "evening_peak", "workday", "term"), ("clear", "morning_peak", "weekend_holiday", "break")]:
        for expected in ("congestion", "time"):
            gc = T.apply_conditions(g, dist=BN.CalendarBN().congestion_dist(*ev), by_class=True, expected=expected)
            slack = min(slack, min(e["time_min"] - gc.heuristic_time_min(e["src"], e["dst"]) for e in gc.edges))
            for s, d in pairs:
                for cost in ("time", "dist"):
                    bad += abs(ucs(gc, s, d, cost)[1] - astar(gc, s, d, cost)[1]) > 1e-9
    check(f"OSM graph, Week XVI network: UCS == A* on 100 pairs x 2 scenarios x E[c]/E[t] x time/dist "
          f"(mismatches {bad}); heuristic consistent on every edge (min slack {slack:.4f} min)", bad == 0 and slack >= 0)

    # 7. k and Δ enter only as k·Δ (why the sensitivity study has one k/Δ row)
    e0 = g.edges[0]
    old = dict(T.SHIFT)
    try:
        T.SHIFT.update({k: v * 1.2 for k, v in old.items()})
        a = T.edge_congestion(0.45, "high", 1.0)
    finally:
        T.SHIFT.update(old)
    check("k x1.2 == level shift x1.2 (c = base + k·Δ)", abs(a - T.edge_congestion(0.45, "high", 1.2)) < 1e-12 and e0)

    # 8. trips.csv and the Week XVI calibration
    rows = PL.load("data_osm")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "trips.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(TR.FIELDS)
            w.writerow(["# comment row", "", "", "", "", ""])
            w.writerow(["Гандан", "Нарантуул зах", "2026-12-07 08:20", "snow", "21.5", "test"])
            w.writerow(["N0674", "w28902695", "2026-07-11 18:00", "rain", "30", "test"])
        tr = TR.read_trips(path, g, rows)
    check("read_trips: '#' rows skipped, place names / ids / node ids resolved, evidence derived from the departure",
          len(tr) == 2 and tr[0]["evidence"] == {"weather": "snow", "time": "morning_peak", "day": "workday", "school": "term"}
          and tr[1]["evidence"]["day"] == "weekend_holiday" and tr[1]["src"] == "N0674")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "trips.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(TR.FIELDS + TR.OPTIONAL)
            w.writerow(["Гандан", "Нарантуул зах", "2026-12-07 08:20", "snow", "21.5", "", "red"])
            w.writerow(["Гандан", "Нарантуул зах", "2026-12-07 14:20", "clear", "12", "", ""])
        lv = [t["level"] for t in TR.read_trips(path, g, rows)]
    check("Optional congestion column: map colour 'red' -> high, empty -> unknown", lv == ["high", None])
    tr_lv = [dict(evidence={"weather": "clear", "time": "morning_peak", "day": "workday", "school": "term"},
                  times={"low": 10.0, "medium": 13.0, "high": 18.0}, observed=13.0, level="high")] * 50
    m_lv, _ = BN.learn(tr_lv)
    check("EM with an observed level: 50 trips seen as 'high' push P(high | that situation) up although the time fits 'medium'",
          m_lv.congestion_dist("clear", "morning_peak", "workday", "term")["high"]
          > BN.CalendarBN().congestion_dist("clear", "morning_peak", "workday", "term")["high"] + 0.2)
    tmpl = TR.read_trips(os.path.join(HERE, "trips_template.csv"), g, rows)
    check("trips_template.csv parses (only '#' example rows -> 0 trips)", tmpl == [])
    true_k = {"local": 1.75, "main": 1.0, "arterial": 0.5}
    syn = TR.make_synthetic(g, rows, 60, BN.CalendarBN(), true_k, noise=0.0, seed=3, mode="expected")
    k, e, _ = C.fit_k_fast(g, syn, BN.CalendarBN())
    check(f"fit_k_fast recovers k exactly from 60 noise-free SYNTHETIC trips (got {k}, RMSE {e['rmse']:.4f})",
          k == true_k and e["rmse"] < 0.01 and all(t["note"] == "SYNTHETIC" for t in syn))
    with tempfile.TemporaryDirectory() as d:
        TR.write_trips(f"{d}/syn.csv", TR.make_synthetic(g, rows, 30, BN.CalendarBN(), noise=0.05, seed=4))
        r = subprocess.run([sys.executable, "calibrate.py", f"{d}/syn.csv", "--data", "data_osm", "--save", f"{d}/cal.json",
                            "--folds", "3"], cwd=HERE, capture_output=True, text=True)
        cal_json = json.load(open(f"{d}/cal.json", encoding="utf-8")) if r.returncode == 0 else {}
        rc, out, err = app("--data", "data_osm", "--from", "N0674", "--to", "N1275", "--depart", "2026-12-03 08:15",
                           "--weather", "snow", "--cpd", f"{d}/cal.json", "--k-file", f"{d}/cal.json")
    check("calibrate.py on a Week XVI trips file: saves k + learned CPDs, marks SYNTHETIC input; app.py --cpd/--k-file "
          "use it and still warn", r.returncode == 0 and cal_json.get("synthetic") is True and "bn" in cal_json
          and "SYNTHETIC" in cal_json["bn"]["source"] and rc == 0 and "learned from" in out and "ASSUMPTIONS" in err)
    check("calibrate.py keeps the assumed k with < 480 trips (--fit-k auto) and says why",
          "k is NOT fitted" in r.stdout and cal_json.get("k") == T.ROAD_CLASS_K)

    print("\nALL TESTS PASSED" if ok else "\nSOME TESTS FAILED")
    return ok


def test_week16():  # pytest entry point
    cwd = os.getcwd()
    os.chdir(HERE)
    try:
        assert run_tests()
    finally:
        os.chdir(cwd)


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
