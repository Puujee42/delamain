"""test_tools.py - tests of the real-trip tools log_trip.py and check_trips.py.

    python3 test_tools.py       # exit code 0 = all passed

Uses the small OSM graph data_osm (fast). Trips in the check_trips tests are SYNTHETIC:
drawn from the assumed network itself (a null case: nothing may be flagged), then with a
planted error (+25 % in Nov-Feb, or +15 % everywhere) that must be flagged.
"""
import csv
import io
import os
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
DATA = "data_osm"


def run(*args):
    r = subprocess.run([sys.executable, *args], cwd=HERE, capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def run_tests():
    import warnings
    warnings.simplefilter("ignore")
    import check_trips as CT
    import log_trip as LT
    import places as PL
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

    # ---------------- log_trip.py ----------------
    def refused(q):
        try:
            LT.confident_place(rows, q)
            return False
        except ValueError:
            return True

    check("confident_place: exact names, an id and the only place of a type are accepted",
          LT.confident_place(rows, "Sukhbaatar Square")["id"] == "r15638347"
          and LT.confident_place(rows, "МУИС")["id"] == "r21094827"
          and LT.confident_place(rows, "airport")["id"] == "w28902695"
          and LT.confident_place(rows, "w28902695")["id"] == "w28902695")
    check("confident_place: vague text ('school', 'x') is refused, not guessed", refused("school") and refused("x"))

    def args(**kw):
        base = dict(src="Sukhbaatar Square", dst="airport", minutes=30.0, weather="snow", depart="2026-12-09 08:15",
                    congestion=None, note=None)
        base.update(kw)
        return SimpleNamespace(**base)

    row, trip, _ = LT.make_row(g, rows, args(congestion="red"))
    check("make_row stores place ids and derives the calendar evidence",
          row["origin"] == "r15638347" and row["destination"] == "w28902695" and row["congestion"] == "high"
          and trip["evidence"] == {"weather": "snow", "time": "morning_peak", "day": "workday", "school": "term"})
    bad = []
    for kw in (dict(minutes=0), dict(minutes=300), dict(weather="fog"), dict(depart="2999-01-01 08:00"),
               dict(dst="Sukhbaatar Square"), dict(congestion="purple")):
        try:
            LT.make_row(g, rows, args(**kw))
            bad.append(kw)
        except ValueError:
            pass
    check("make_row refuses zero / huge minutes, unknown weather, future departure, same ends, bad congestion",
          not bad)

    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "trips.csv")
        LT.append_row(f, row)
        LT.append_row(f, LT.make_row(g, rows, args(depart="2026-12-05 18:00", weather="clear", minutes=25))[0])
        back = TR.read_trips(f, g, rows)
        check("append_row writes a header once and the file reads back with trips.read_trips",
              len(back) == 2 and back[0]["level"] == "high" and back[1]["evidence"]["day"] == "weekend_holiday"
              and open(f, encoding="utf-8").read().count("origin,") == 1)
        old = os.path.join(d, "old.csv")
        with open(old, "w", encoding="utf-8") as h:
            h.write(",".join(TR.FIELDS) + "\n")
        try:
            LT.append_row(old, row)
            lost = True
        except ValueError:
            lost = False
        check("append_row refuses to drop --congestion into a file without that column", not lost)

        common = ["log_trip.py", "--data", DATA, "--file", f, "--from", "Sukhbaatar Square", "--to", "airport",
                  "--weather", "clear", "--depart", "2026-12-08 11:00"]
        rc, out, err = run(*common, "--minutes", "1")
        rc2, out2, _ = run(*common, "--minutes", "1", "--force")
        rc3, out3, err3 = run(*common[:5], "--from", "school", *common[7:], "--minutes", "20")
        n_rows = len(list(csv.reader(open(f, encoding="utf-8")))) - 1
        check("CLI: an implausible time is refused (exit 3), recorded with --force; a vague place exits 2",
              rc == 3 and "NOT recorded" in (out + err) and rc2 == 0 and rc3 == 2 and "Candidates" in err3
              and n_rows == 3)
        rc4, out4, _ = run("log_trip.py", "--summary", "--file", f)
        check("CLI --summary counts trips per situation", rc4 == 0 and "3 measured trips" in out4)

    # ---------------- check_trips.py ----------------
    d_, se = CT.diff_stats([1, 2, 3, 4], [0, 0, 0, 0])
    check("diff_stats: Welch difference and standard error by hand (2.5, sqrt(5/12))",
          abs(d_ - 2.5) < 1e-12 and abs(se - (5 / 12) ** 0.5) < 1e-12)
    check("holm: adjusted p by hand ([0.01, 0.04, 0.03] -> [0.03, 0.06, 0.06])",
          [round(x, 6) for x in CT.holm([0.01, 0.04, 0.03])] == [0.03, 0.06, 0.06])

    lt = TR.LevelTimes(g)
    base = TR.make_synthetic(g, rows, 160, BN.CalendarBN(), seed=31, lt=lt)
    null = CT.analyse(g, base, lt=lt)
    check(f"SYNTHETIC null (trips drawn from the assumed network): nothing flagged "
          f"(overall {null['overall']['mean']:+.1f} %)",
          not null["overall"]["flag"] and not any(x["flag"] for x in null["groups"]))

    def planted(f):
        return [dict(t, observed=t["observed"] * f(t)) for t in base]

    season = CT.analyse(g, planted(lambda t: 1.25 if int(t["departure"][5:7]) in (11, 12, 1, 2) else 1.0), lt=lt)
    fl = {(x["factor"], x["value"]) for x in season["groups"] if x["flag"]}
    check("SYNTHETIC +25 % in Nov-Feb: season is flagged, with the season advice",
          ("season", "Nov-Feb") in fl and {f for f, _ in fl} <= {"season", "weekday", "school", "weather", "time"})
    uni = CT.analyse(g, planted(lambda t: 1.15), lt=lt)
    check("SYNTHETIC +15 % everywhere: the overall bias is flagged, no situation is",
          uni["overall"]["flag"] and uni["overall"]["mean"] > 10 and not any(x["flag"] for x in uni["groups"]))

    buf = io.StringIO()
    with redirect_stdout(buf):
        CT.report(season, synthetic=True)
    txt = buf.getvalue()
    check("report: marks SYNTHETIC input, prints FLAGGED, the advice and the Holm note",
          txt.startswith("SYNTHETIC") and "FLAGGED" in txt and "season variable" in txt and "Holm" in txt)

    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "t.csv")
        TR.write_trips(f, planted(lambda t: 1.15))
        rc, out, err = run("check_trips.py", f, "--data", DATA, "--out", os.path.join(d, "r.csv"))
        tab = list(csv.DictReader(open(os.path.join(d, "r.csv"), encoding="utf-8")))
        check("CLI: reads a trips file, prints the table and writes the CSV",
              rc == 0 and "Overall" in out and tab[0]["factor"] == "overall" and tab[0]["flagged"] == "True")
        rc2, _, err2 = run("check_trips.py", os.path.join(d, "missing.csv"), "--data", DATA)
        check("CLI: a missing file is an error (exit 2), not a crash", rc2 == 2 and "error" in err2)

    # ---------------- compare_google.py ----------------
    # Google numbers below are TEST VALUES for the arithmetic, not real Google estimates.
    import compare_google as CG

    class StubModel:
        def route(self, o, d, depart, weather):
            peak = depart.endswith("08:15")
            return {"model_min": 20.0, "model_km": 8.0, "p_high": 0.3,
                    "time": "morning_peak" if peak else "off_peak",
                    "day": "workday" if peak else "weekend_holiday", "school": "term"}

    rows = [{"origin": "A", "destination": "B", "depart": "2026-12-23 08:15", "weather": "clear",
             "google_min": "18", "google_max": "26"},
            {"origin": "A", "destination": "B", "depart": "2026-12-26 12:00", "weather": "clear",
             "google_min": "12", "google_max": "16"},
            {"origin": "A", "destination": "B", "depart": "2026-12-26 12:00", "weather": "clear",
             "google_min": "", "google_max": ""}]
    res = CG.compare(rows, StubModel())
    check("compare_google: gap = model - middle of Google's range, inside flag",
          res[0]["gap_min"] == -2.0 and res[0]["inside_range"] == "yes"
          and res[1]["gap_min"] == 6.0 and res[1]["inside_range"] == "no" and res[1]["gap_pct"] == 42.9)
    s = CG.summary(res)
    check("compare_google: summary skips empty rows and splits peak / off-peak",
          s["n"] == 2 and s["inside"] == 1 and s["mean_gap_min"] == 2.0 and s["mean_abs_gap_min"] == 4.0
          and s["peak_gap_pct"] == (-9.1, 1) and s["offpeak_gap_pct"] == (42.9, 1))
    check("compare_google: no Google numbers yet -> no summary", CG.summary(res[2:]) is None)

    print("\nALL TESTS PASSED" if ok else "\nSOME TESTS FAILED")
    return ok


def test_tools():  # pytest entry point
    cwd = os.getcwd()
    os.chdir(HERE)
    try:
        assert run_tests()
    finally:
        os.chdir(cwd)


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
