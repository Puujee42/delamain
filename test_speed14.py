"""test_speed14.py - checks of section 14 (speed_diag.py, speed_correction.py, app.py --speed-correction).

    python3 test_speed14.py

1. Hand: the busy-street definition (classes, E[c] >= 0.5, peak windows 07:00-09:30 / 17:00-19:30 incl. wrap)
   and the correction factor 1 + gamma * max(0, E[c] - 0.5): gamma 0.2, E[c] 0.8 at 18:00 on a trunk -> 1.06.
2. Hand: the exact sign test (11 of 12 -> one-sided 13 / 4096).
3. The diagnosis reproduces the held-out TD speeds of results/td13_jica_loco_runs.csv, and its bias is predicted
   minus measured (negative = too fast).
4. The correction file loads, is marked REJECTED, and matches results/diag14_correction.json; the recorded held-out
   result is the null one (corrected worse than v2).
5. gamma = 0 changes nothing (snapshot and TD minutes identical to no correction); with gamma = 0.2 the corrected
   TD table stays FIFO (linear lookup) and the app's TD minutes on a JICA route equal speed_diag's.
6. app.py: no flag -> no correction text; the flag without --published is an error; a bad file is an error.
"""
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import speed_correction as SC  # noqa: E402
import speed_diag as SD  # noqa: E402

FAILS = []


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


def test_hand():
    check(SD.in_peak(7 * 60) and not SD.in_peak(9 * 60 + 30) and SD.in_peak(17 * 60) and not SD.in_peak(19 * 60 + 30)
          and not SD.in_peak(12 * 60) and SD.in_peak(1440 + 8 * 60), "peak windows: 07:00 in, 09:30 out, 17:00 in, "
                                                                     "19:30 out, noon out, 08:00 next day in")
    c = {"gamma": 0.2}
    f = SC.factors(c, np.array([True, True, False, True]), [0.8, 0.4, 0.8, 0.5], 18 * 60)
    check(np.allclose(f, [1.06, 1.0, 1.0, 1.0]), f"factor at 18:00: trunk E[c] 0.8 -> 1.06; E[c] 0.4 or 0.5 -> 1; "
                                                 f"other class -> 1 ({f.tolist()})")
    check(np.allclose(SC.factors(c, np.array([True]), [0.8], 12 * 60), [1.0]), "off-peak (12:00): factor 1")
    from td_experiments import sign_test
    one, two = sign_test(11, 12)
    check(math.isclose(one, 13 / 4096) and math.isclose(two, 26 / 4096), f"sign test 11 of 12: one-sided {one:.5f} = 13/4096")


def test_diagnosis():
    rows = SD.run_rows()
    worst = max(abs(r["td_kmh"] / r["check_td_kmh_td13"] - 1) for r in rows)
    check(len(rows) == 24 and worst < 1e-9, f"24 runs; held-out TD speeds = td13_jica_loco_runs.csv (worst {worst:.1e})")
    check(all(math.isclose(r["bias_min"], r["predicted_min"] - r["measured_min"]) for r in rows)
          and all((r["bias_min"] < 0) == (r["td_kmh"] > r["measured_kmh"]) for r in rows),
          "bias = predicted - measured minutes; negative exactly when the model's speed is above the measured one")
    check(all(0.0 <= r["busy_share"] <= 1.0 for r in rows) and {r["busy_run"] for r in rows} == {True, False},
          "busy shares in [0, 1]; both busy and non-busy runs exist")


def test_correction_file():
    path = os.path.join(HERE, "results", "speed_correction14_busy.json")
    c = SC.load(path)
    with open(os.path.join(HERE, "results", "diag14_correction.json"), encoding="utf-8") as f:
        res = json.load(f)
    a = res["summary"][0]
    check(c["status"] == "rejected" and not res["keep"] and c["gamma"] == res["gamma_all_runs_default_params"],
          f"correction file: status rejected, gamma {c['gamma']:+.2f} = the all-run fit in diag14_correction.json")
    check(a["n_runs"] == 24 and a["corrected_mean_abs_pct"] > a["v2_mean_abs_pct"],
          f"recorded null result: held out, corrected {a['corrected_mean_abs_pct']:.1f}% vs v2 {a['v2_mean_abs_pct']:.1f}% "
          f"(closer on {a['runs_closer']} of {a['n_runs'] - a['ties']})")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({**c, "correction": "something_else"}, f)
    try:
        SC.load(f.name)
        check(False, "unknown correction kind is refused")
    except ValueError:
        check(True, "unknown correction kind is refused")
    os.unlink(f.name)


def test_tables():
    import places as PL
    import search as SR
    import td_route as TDR
    import ub_published as UP
    from graph import Graph
    c0 = {**SC.load(os.path.join(HERE, "results", "speed_correction14_busy.json")), "gamma": 0.0}
    c2 = {**c0, "gamma": 0.2}
    g = Graph().load("data_osm/nodes.csv", "data_osm/edges.csv")
    S = UP.Streets(g, PL.load("data_osm"))
    P = UP.load_params()
    T, ev, _ = TDR.published_table(g, "2026-12-23 17:30", "clear", P, streets=S)
    T0 = SC.apply_table(T, g, S, P, ev["day"], ev["school"], "clear", c0)
    check(T0 == T, "gamma 0: the TD table is unchanged")
    T2 = SC.apply_table(T, g, S, P, ev["day"], ev["school"], "clear", c2)
    fv = SR.fifo_violations(T2, "linear")
    changed = sum(a != b for ra, rb in zip(T, T2) for a, b in zip(ra, rb))
    check(fv["violations"] == 0 and changed > 0, f"gamma 0.2: {changed} (slot, street) times changed; still FIFO "
                                                 f"(linear lookup, steepest fall {fv['steepest_fall_per_grid_min']:.2f} min / 10 min)")
    g2, _, _ = UP.apply_published(g, "2026-12-23 17:30", "clear", P, streets=S)
    before = [e["time_min"] for e in g2.edges]
    SC.apply_snapshot(g2, c0, 17 * 60 + 30)
    check(before == [e["time_min"] for e in g2.edges], "gamma 0: snapshot weights unchanged")
    SC.apply_snapshot(g2, c2, 17 * 60 + 30)
    check(all(a >= b - 1e-12 for a, b in zip([e["time_min"] for e in g2.edges], before)) and
          [e["time_min"] for e in g2.edges] != before, "gamma 0.2 at 17:30: snapshot weights only get slower")
    # the app's corrected table agrees with speed_diag's route-only TD (data_ub_full, a JICA route, default params)
    gf, Sf, R, _ = SD.graph()
    run = next(r for r in R.runs if r["corridor"] == 3 and r["dir"] == "out" and r["season"] == "winter" and r["start"] == "17:00")
    route = R.routes[(3, "out")]
    Tf, evf, _ = TDR.published_table(gf, f"{run['date']} {run['start']}", "clear", P, streets=Sf)
    Tf2 = SC.apply_table(Tf, gf, Sf, P, evf["day"], evf["school"], "clear", c2)
    app_min = SR.td_drive(route, 17 * 60, Tf2)
    diag_min = float(SD.td_profile(Sf, P, route, 17 * 60, run["day"], run["school"], 0.2)[1].sum())
    check(abs(app_min - diag_min) <= 0.006 * len(route), f"corridor 3 out, 17:00, gamma 0.2: app table {app_min:.2f} min vs "
                                                        f"speed_diag {diag_min:.2f} min (differ only by 0.01-min rounding)")


def test_app():
    base = [sys.executable, "app.py", "--data", "data_osm", "--published", "--td", "--from-place", "Зайсан",
            "--to-place", "Нарантуул зах", "--depart", "2026-12-23 17:30"]
    r0 = subprocess.run(base, cwd=HERE, capture_output=True, text=True)
    check(r0.returncode == 0 and "speed correction" not in r0.stdout + r0.stderr, "no flag: no correction text")
    f = os.path.join(HERE, "results", "speed_correction14_busy.json")
    r1 = subprocess.run(base + ["--speed-correction", f], cwd=HERE, capture_output=True, text=True)
    check(r1.returncode == 0 and "STATUS: REJECTED" in r1.stdout and "WARNING" in r1.stderr,
          "with the flag: the correction is named, marked REJECTED, and a warning goes to stderr")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
        json.dump({**SC.load(f), "gamma": 0.0, "status": "test"}, tf)
    r2 = subprocess.run(base + ["--speed-correction", tf.name], cwd=HERE, capture_output=True, text=True)
    os.unlink(tf.name)
    keep = [ln for ln in r0.stdout.splitlines() if "ms" not in ln]
    keep2 = [ln for ln in r2.stdout.splitlines() if "ms" not in ln and "speed correction" not in ln]
    check(r2.returncode == 0 and keep == keep2, "gamma 0 file: output identical to no flag (apart from the correction line "
                                                "and timings)")
    r3 = subprocess.run([sys.executable, "app.py", "--from", "N01", "--to", "N15", "--speed-correction", f], cwd=HERE,
                        capture_output=True, text=True)
    check(r3.returncode != 0 and "needs --published" in r3.stderr, "flag without --published: error")
    r4 = subprocess.run(base + ["--speed-correction", "no_such_file.json"], cwd=HERE, capture_output=True, text=True)
    check(r4.returncode != 0 and "--speed-correction" in r4.stderr, "missing file: error")


if __name__ == "__main__":
    os.chdir(HERE)
    for t in (test_hand, test_diagnosis, test_correction_file, test_tables, test_app):
        print(f"--- {t.__name__}")
        t()
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)
