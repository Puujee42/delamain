"""test_coverage14.py - checks of section 14.14 (coverage.py, app.py --coverage, outer-road sources).

    python3 test_coverage14.py

1. Hand-checked geometry: a 2 km route parallel to a measured line at 200 m is fully covered at 300 m and not at
   150 m; at 400 m it is not covered at 300 m; a route crossing the line at right angles is covered for about
   600 m (2 x 300 m, within the 20 m grid); a route on the line itself is fully covered.
2. The ASSUMED widening rule: q' = q x (1 + f) for K = 2 (f = 0 -> q, f = 1 -> 2q); the widened range contains the
   calibrated one.
3. Stored measured lines: in the definition only JICA2020 + JICA2012; JICA2021 Route-3 placed on Наадамчдын зам +
   Сонсголонгийн зам, 13.0 / 12.9 km against 12.4 published; every corridor is fully covered by its own mask.
4. Stored study: 12,480 central query-departures; the histogram adds up; the quoted numbers; the airport trip; the
   outer-road figures equal the source entries; the widened airport range.
5. app.py: no flag -> no coverage text; with the flag the calibrated output above is unchanged and the coverage line
   and the ASSUMED widened range are added; the error messages. (Byte-identical default output of 11 cases is
   checked in ANALYSIS.md 14.14 with a copy of the old app.py.)
6. Source entries JICA2021R3 and MONGOLTV2024: once each, held-out only, mirrored in published_sources.csv.
7. No overwrite.
"""
import csv
import json
import math
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import coverage as CV  # noqa: E402

FAILS = []


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


def _ll(x, y):
    """Local metres -> (lat, lon) in coverage.py's plane."""
    return CV.LAT0 + y / CV.KY, CV.LON0 + x / CV.KX


def _line(x0, y0, x1, y1):
    return [_ll(x0, y0), _ll(x1, y1)]


def _cov(route, mask):
    mx, my, ln = CV.pieces(route)
    return float((ln * mask.covered(mx, my)).sum()), float(ln.sum())


# ----------------------------- 1. geometry -----------------------------
def test_geometry():
    meas = _line(0, 0, 2000, 0)
    mx, my, _ = CV.pieces(meas)
    m300, m150 = CV.Mask(mx, my, 300), CV.Mask(mx, my, 150)
    c, t = _cov(_line(0, 200, 2000, 200), m300)
    check(abs(c - t) < 1e-6 and abs(t - 2000) < 1e-6, "parallel route at 200 m: fully covered at 300 m (2000 of 2000 m)")
    c, _ = _cov(_line(0, 200, 2000, 200), m150)
    check(c == 0.0, "parallel route at 200 m: not covered at 150 m")
    c, _ = _cov(_line(0, 400, 2000, 400), m300)
    check(c == 0.0, "parallel route at 400 m: not covered at 300 m")
    c, t = _cov(_line(1000, -1000, 1000, 1000), m300)
    check(abs(c - 600) <= 2 * CV.CELL_M, f"crossing route: {c:.0f} m covered (2 x 300 m, +- 2 cells)")
    c, t = _cov(meas, m300)
    check(abs(c - t) < 1e-6, "the measured line itself is fully covered")
    check(CV.RADIUS_M == 300 and CV.CELL_M == 20 and CV.STEP_M == 10, "definition constants 300 m / 20 m / 10 m")


# ----------------------------- 2. widening rule -----------------------------
def test_widening():
    q = 0.2218676962392662
    check(CV.K_ASSUMED == 2.0 and CV.widened_q(q, 0) == q and abs(CV.widened_q(q, 1) - 2 * q) < 1e-12
          and abs(CV.widened_q(q, 0.5) - 1.5 * q) < 1e-12, "q' = q x (1 + f): f 0 -> q, 0.5 -> 1.5q, 1 -> 2q")
    with open(CV.OUT_STUDY, encoding="utf-8") as f:
        a = json.load(f)["airport_range_07_30"]
    m, f_ = a["minutes"], a["f"]
    qw = CV.widened_q(q, f_)
    check(abs(a["widened_assumed"][0] - m * math.exp(-qw)) < 1e-9 and abs(a["widened_assumed"][1] - m * math.exp(qw)) < 1e-9
          and a["widened_assumed"][0] < a["calibrated"][0] and a["widened_assumed"][1] > a["calibrated"][1],
          f"airport 07:30: widened {a['widened_assumed'][0]:.1f}-{a['widened_assumed'][1]:.1f} contains calibrated "
          f"{a['calibrated'][0]:.1f}-{a['calibrated'][1]:.1f} (f = {f_:.3f})")


# ----------------------------- 3. stored measured lines -----------------------------
def test_measured():
    with open(CV.OUT_MEASURED, encoding="utf-8") as f:
        m = json.load(f)
    names = list(m["lines"])
    inside = [n for n in names if CV.in_definition(n)]
    check(len(inside) == 10 and all(n.startswith(("JICA2020", "JICA2012")) for n in inside)
          and not any(CV.in_definition(n) for n in names if n.startswith("JICA2021")),
          "definition = 6 JICA2020 + 4 JICA2012 directed lines; JICA2021 Route-3 outside it")
    rk = m["jica2021_route3_routed_km"]
    roads = {r for d in m["jica2021_route3_roads"].values() for r, _ in d}
    check(rk == {"east_to_north": 13.0, "north_to_east": 12.89} and {"Наадамчдын зам", "Сонсголонгийн зам"} <= roads
          and roads <= {"Наадамчдын зам", "Сонсголонгийн зам", "Сонсголонгийн гүүр"},
          "JICA2021 Route-3 placed on Наадамчдын зам + Сонсголонгийн зам, 13.0 / 12.89 km (published 12.4)")
    mask = CV.load_mask()
    full = all(abs(_cov(m["lines"][n], mask)[0] - _cov(m["lines"][n], mask)[1]) < 1e-6 for n in inside)
    check(full, "every measured corridor is fully covered by the 300 m mask")


# ----------------------------- 4. stored study -----------------------------
def test_study():
    with open(CV.OUT_STUDY, encoding="utf-8") as f:
        r = json.load(f)
    c = r["central"]
    d = c["cov_r300"]
    check(c["queries"] == 12480 and d["n"] == 12480 and sum(d["hist"].values()) == 12480, "12,480 query-departures; histogram adds up")
    h = list(d["hist"].values())
    check(d["under_50pct"] == sum(h[:3]) == 4437 and abs(d["under_50pct_share"] - 4437 / 12480) < 1e-12,
          "4,437 (35.6 %) central queries under 50 % covered at 300 m")
    check(round(d["mean"], 3) == 0.591 and round(d["median"], 3) == 0.641 and d["zero"] == 683,
          "mean 0.591, median 0.641, 683 with no covered km")
    check(c["cov_r150"]["under_50pct"] == 7596 and c["cov_r500"]["under_50pct"] == 2618,
          "sensitivity: under 50 % = 7,596 at 150 m, 2,618 at 500 m")
    with open(CV.OUT_QUERIES, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    cen = [x for x in rows if x["kind"] == "central"]
    v = [float(x["cov_r300"]) for x in cen]          # the CSV is rounded to 4 decimals
    check(len(cen) == 12480 and sum(a < 0.49995 for a in v) <= 4437 <= sum(a < 0.50005 for a in v),
          "queries CSV agrees with the summary (within its 4-decimal rounding)")
    air = {x["depart"]: x for x in r["airport"]}
    check(len(air) == 5 and all(round(x["cov_r300"], 3) == 0.347 and round(x["cov_r300_with_r3"], 3) == 0.824
                                for x in air.values()) and round(air["2026-12-23 07:30"]["minutes"], 2) == 43.02,
          "airport trip: 34.7 % covered (82.4 % with JICA2021 Route-3), 43.02 min at 07:30")
    o = r["outer"]
    r3 = o[next(k for k in o if k.startswith("JICA2021"))]
    check(r3["east_to_north"]["published_kmh"] == 36.3 and r3["north_to_east"]["published_kmh"] == 37.2
          and r3["east_to_north"]["model_kmh"]["15:00-17:00"] == 20.2 and r3["north_to_east"]["model_kmh"]["15:00-17:00"] == 20.8,
          "JICA2021 Route-3 15:00-17:00: published 36.3 / 37.2 km/h, model 20.2 / 20.8 km/h")
    nw = o[next(k for k in o if k.startswith("Mongol TV"))]
    check(nw["published"]["free_kmh_derived"] == [18.0, 24.0] and nw["published"]["jam_kmh_derived"] == [4.0, 6.0]
          and nw["model"]["2026-09-01 07:30"]["minutes"] == 35.5 and nw["model"]["2026-09-01 07:30"]["school"] == "term",
          "news stretch: 12 km at 30-40 / 120-180 min = 18-24 / 4-6 km/h; model 35.5 min at 07:30 (school term)")


# ----------------------------- 5. app -----------------------------
def _run(args):
    return subprocess.run([sys.executable, "app.py"] + args, cwd=HERE, capture_output=True, text=True)


def _mask_ms(t):
    import re
    return re.sub(r"[0-9]+\.[0-9]+ ms", "X ms", t)


def test_app():
    base = ["--data", "data_ub_full", "--published", "--td", "--range", "--from", "U01", "--to", "U33",
            "--depart", "2026-12-23 07:30"]
    plain, cov = _run(base), _run(base + ["--coverage"])
    pl, cl = _mask_ms(plain.stdout).splitlines(), _mask_ms(cov.stdout).splitlines()
    check(plain.returncode == 0 and "Coverage" not in plain.stdout, "no flag: no coverage text")
    check(cov.returncode == 0 and cl[:len(pl)] == pl and len(cl) == len(pl) + 2, "flag: calibrated output unchanged, 2 lines added")
    check("Coverage: 5.3 of 15.4 km (35%)" in cov.stdout and "UNCHECKED" in cov.stdout
          and "typically 30-61 min" in cov.stdout and "ASSUMED rule" in cov.stdout and "NOT calibrated" in cov.stdout
          and "typically 34-54 min" in cov.stdout,
          "airport 07:30: 5.3 of 15.4 km covered, unchecked km named, ASSUMED widened 30-61 next to calibrated 34-54")
    snap = _run(["--data", "data_ub_full", "--published", "--coverage", "--from", "U01", "--to", "U33", "--depart", "2026-12-23 18:00"])
    check(snap.returncode == 0 and "Coverage: 5.3 of 15.4 km" in snap.stdout and "widened" not in snap.stdout,
          "snapshot --published --coverage: coverage line, no range")
    for args, msg in ((["--data", "data_ub_full", "--coverage", "--from", "U01", "--to", "U33"],
                       "--coverage needs --published --depart"),
                      (["--data", "data_ub_full", "--published", "--coverage", "--compare", "--from", "U01", "--to", "U33",
                        "--depart", "2026-12-23 07:30"], "--coverage reports one route; leave out --compare")):
        r = _run(args)
        check(r.returncode == 2 and msg in r.stderr and not r.stdout, f"error: {msg}")


# ----------------------------- 6. sources -----------------------------
def test_sources():
    import ub_published as UP
    ids = [s["id"] for s in UP.SOURCES]
    S = {s["id"]: s for s in UP.SOURCES}
    for i in ("JICA2021R3", "MONGOLTV2024"):
        check(ids.count(i) == 1 and S[i]["use"].startswith("held-out check only") and "14.14" in S[i]["use"],
              f"{i}: in SOURCES once, held-out check only, points to 14.14")
    check("APPROXIMATE" in S["JICA2021R3"]["kind"] and "method not stated" in S["MONGOLTV2024"]["kind"],
          "caveats: map placement approximate; news method not stated")
    with open(os.path.join(HERE, "published_sources.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    check([r["id"] for r in rows] == ids and all(r["url"] == S[r["id"]]["url"] for r in rows),
          "published_sources.csv mirrors SOURCES")
    with open(os.path.join(HERE, "results", "published_calibration.json"), encoding="utf-8") as f:
        p = json.load(f)
    check("JICA2021R3" not in p.get("sources", []) and "MONGOLTV2024" not in p.get("sources", []),
          "neither is a fit source of the stored parameters")


# ----------------------------- 7. no overwrite -----------------------------
def test_no_overwrite():
    for cmd in ("build", "study"):
        r = subprocess.run([sys.executable, "coverage.py", cmd], cwd=HERE, capture_output=True, text=True)
        check(r.returncode == 1 and "not overwritten" in r.stdout, f"coverage.py {cmd} refuses to overwrite")


if __name__ == "__main__":
    for t in (test_geometry, test_widening, test_measured, test_study, test_app, test_sources, test_no_overwrite):
        print(f"--- {t.__name__}")
        t()
    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'all checks passed'}")
    sys.exit(1 if FAILS else 0)
