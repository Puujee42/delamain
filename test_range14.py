"""test_range14.py - checks of sections 14.6 (pred_range.py, app.py --range) and 14.7 (bottlenecks.py, --bottlenecks).

    python3 test_range14.py

1. Hand: conformal_q is the ceil((n+1)*0.8)-th smallest error (n=10 -> 9th, n=4 -> 4th, n=24 -> 20th) and inf when
   that rank exceeds n (n=3 -> rank 4); the band is symmetric in log and covered() agrees with it at the edges.
2. Hand: verdict thresholds (20 reached, 19 and 16 consistent, 15 below target) and the exact two-sided binomial p
   on values worked out by hand.
3. The stored results agree: pre-registration written before the coverage file and equal to the code's method;
   shipped q = 20th smallest of the 24 held-out errors; 21/24 and 18/24; range -19.9/+24.8 % and -27.4/+37.7 %.
4. Overlay on a toy graph with a hand-made overlay: it only CAPS (time = max(model, km / kmh)), never lowers a time,
   acts only inside the window, only on workdays, only on the listed edges; apply_table shares rows outside the
   windows and caps only rows whose slot centre is inside one.
5. The real overlay file loads on data_ub_full and data_osm; its edges carry the listed road names; toy graph refused.
6. app.py: --range prints a range that equals TD minutes * exp(+-q); default output has no range / overlay text and
   is otherwise identical; --bottlenecks on a Saturday and at noon changes nothing; on a workday at 17:45 a route
   over Peace Avenue westbound gets slower; every error case gives its message.
"""
import csv
import datetime as dt
import json
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bottlenecks as BT  # noqa: E402
import pred_range as PR  # noqa: E402
from graph import Graph  # noqa: E402

RES = os.path.join(HERE, "results")
FAILS = []


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


# ----------------------------- 1-2. hand checks -----------------------------
def test_conformal():
    e10 = [0.5, 0.1, 0.9, 0.3, 0.7, 1.0, 0.2, 0.8, 0.4, 0.6]           # unsorted on purpose
    check(math.isclose(PR.conformal_q(e10), 0.9), "n=10: rank ceil(11*0.8)=9 -> 0.9")
    check(math.isclose(PR.conformal_q([0.4, 0.1, 0.3, 0.2]), 0.4), "n=4: rank ceil(5*0.8)=4 (exactly 4.0, no float "
                                                                    "round-up to 5) -> largest = 0.4")
    check(PR.conformal_q([0.1, 0.2, 0.3]) == math.inf, "n=3: rank ceil(4*0.8)=4 > n -> inf")
    check(PR.conformal_q([]) == math.inf, "n=0 -> inf")
    e24 = [i / 100 for i in range(24, 0, -1)]
    check(math.isclose(PR.conformal_q(e24), 0.20), "n=24: rank 20 -> 0.20")
    check(math.isclose(PR.conformal_q(e10, target=0.5), 0.6), "target 0.5, n=10: rank ceil(5.5)=6 -> 0.6")

    X, q = 30.0, 0.25
    lo, hi = PR.band(X, q)
    check(math.isclose(math.log(hi / X), q) and math.isclose(math.log(lo / X), -q) and math.isclose(lo * hi, X * X),
          f"band symmetric in log: [{lo:.3f}, {hi:.3f}] = 30 * exp(-+0.25), lo * hi = X^2")
    check(PR.covered(lo, X, q) and PR.covered(hi, X, q) and PR.covered(X, X, q), "edges and centre of the band covered")
    check(not PR.covered(lo * 0.999, X, q) and not PR.covered(hi * 1.001, X, q), "just outside the band: not covered")
    check(all(PR.covered(m, X, q) == (lo - 1e-9 <= m <= hi + 1e-9) for m in [x * 0.5 for x in range(30, 100)]),
          "covered() agrees with the band on a grid of measured minutes 15-49.5")


def test_verdict_binom():
    check([PR.verdict(k) for k in (24, 20, 19, 16, 15, 0)] ==
          ["reached", "reached", "consistent", "consistent", "below target", "below target"],
          "verdict: 24, 20 reached; 19, 16 consistent; 15, 0 below target")
    check(PR.verdict(20, n=23) == "n/a", "verdict only defined for n = 24 (pre-registered)")
    check(math.isclose(PR.binom_two_sided(10, 10, 0.5), 2 / 1024), "binom: 10 of 10 at 0.5 -> 2/1024")
    check(math.isclose(PR.binom_two_sided(0, 5, 0.5), 2 / 32), "binom: 0 of 5 at 0.5 -> 2/32")
    check(math.isclose(PR.binom_two_sided(1, 2, 0.5), 1.0), "binom: 1 of 2 at 0.5 -> 1")
    # 24 of 24 at 0.8: P(24) = 0.8^24; the other tail with P(i) <= P(24) is i <= 13 (P(13) 0.0028, P(14) 0.0088)
    P = lambda i: math.comb(24, i) * 0.8 ** i * 0.2 ** (24 - i)  # noqa: E731
    check(P(13) < P(24) < P(14), "hand: P(13) < P(24) < P(14) at n=24, p=0.8")
    check(math.isclose(PR.binom_two_sided(24, 24, 0.8), 0.8 ** 24 + sum(P(i) for i in range(14))),
          f"binom: 24 of 24 at 0.8 -> 0.8^24 + P(0..13) = {PR.binom_two_sided(24, 24, 0.8):.5f}")
    p16, p15 = PR.binom_two_sided(16, 24, 0.8), PR.binom_two_sided(15, 24, 0.8)
    check(p16 >= 0.05 > p15, f"the 'consistent' bound is the p = 0.05 bound: 16 of 24 p {p16:.3f}, 15 of 24 p {p15:.3f}")


# ----------------------------- 3. stored results -----------------------------
def test_stored():
    pre = json.load(open(os.path.join(RES, "range14_preregistration.json"), encoding="utf-8"))
    cov = json.load(open(os.path.join(RES, "range14_coverage.json"), encoding="utf-8"))
    bnd = json.load(open(os.path.join(RES, "range14_band.json"), encoding="utf-8"))
    written = dt.datetime.fromisoformat(pre["written"])
    mtime = dt.datetime.fromtimestamp(os.path.getmtime(os.path.join(RES, "range14_coverage.json")))
    check(written <= mtime, f"pre-registration written {written} before the coverage file ({mtime:%Y-%m-%d %H:%M:%S})")
    check(pre["method"] == PR.METHOD == cov["method"] == bnd["method"], "pre-registered method = code = result files")
    with open(os.path.join(RES, "range14_coverage_runs.csv"), encoding="utf-8") as f:
        runs = list(csv.DictReader(f))
    want = {"data_ub_full": (21, "reached", [-19.9, 24.8]), "data_osm": (18, "consistent", [-27.4, 37.7])}
    for data, (k, v, pct) in want.items():
        rr = [r for r in runs if r["graph"] == data]
        q = PR.conformal_q([abs(float(r["log_err"])) for r in rr])
        b = bnd["graphs"][data]
        check(len(rr) == 24 and math.isclose(q, b["q"]) and math.isclose(q, sorted(abs(float(r["log_err"])) for r in rr)[19]),
              f"{data}: shipped q {b['q']:.4f} = 20th smallest of the 24 held-out |log errors|")
        kk = sum(r["covered"] == "True" for r in rr)
        check(kk == k == b["heldout_covered"] and b["heldout_verdict"] == v == PR.verdict(kk) == cov["graphs"][data]["verdict"],
              f"{data}: {kk}/24 covered -> {v}")
        recount = sum(PR.covered(float(r["measured_min"]), float(r["td_min"]), float(r["q_fold"])) for r in rr)
        check(recount == k, f"{data}: coverage recomputed from measured / predicted / fold q = {recount}")
        check(b["range_pct"] == pct, f"{data}: range {pct[0]:+.1f}% / {pct[1]:+.1f}%")
    try:
        PR.load_band(".")
        check(False, "load_band('.') should fail")
    except ValueError as err:
        check("no prediction range" in str(err), "load_band on the toy graph: ValueError")


# ----------------------------- 4. overlay on a toy graph -----------------------------
def _toy():
    g = Graph().load(os.path.join(HERE, "nodes.csv"), os.path.join(HERE, "edges.csv"))
    e0, e1, e2 = g.edges[0], g.edges[1], g.edges[2]
    ov = {"sections": [
        # slow section on edge 0: floor = km / 2 km/h, far above the model time
        {"window": ["07:00", "08:00"], "kmh": 2.0, "idx": [0], "km": [e0["distance_km"]]},
        # "fast" section on edge 1: floor below the model time -> must not lower it
        {"window": ["07:00", "08:00"], "kmh": 10000.0, "idx": [1], "km": [e1["distance_km"]]},
        # evening section on edge 2
        {"window": ["17:00", "18:30"], "kmh": 3.0, "idx": [2], "km": [e2["distance_km"]]},
    ]}
    return g, ov


def test_overlay_toy():
    g, ov = _toy()
    t0 = [e["time_min"] for e in g.edges]
    f0 = g.round_time(g.edges[0]["distance_km"] / 2.0 * 60)
    fl = BT.floors(g, ov, 7 * 60 + 30, "workday")
    check(set(fl) == {0, 1} and math.isclose(fl[0], f0), f"07:30 workday: floors on edges 0 and 1 only (edge 0: {f0} min)")
    check(BT.floors(g, ov, 7 * 60 + 30, "weekend") == {}, "weekend: no floors")
    check(BT.floors(g, ov, 7 * 60, "workday").keys() == {0, 1} and BT.floors(g, ov, 8 * 60, "workday") == {}
          and BT.floors(g, ov, 6 * 60 + 59, "workday") == {}, "window [07:00, 08:00): 07:00 in, 08:00 and 06:59 out")
    check(BT.floors(g, ov, 12 * 60, "workday") == {} and set(BT.floors(g, ov, 17 * 60 + 45, "workday")) == {2},
          "noon: none; 17:45: edge 2 only")
    check(set(BT.floors(g, ov, 1440 + 7 * 60 + 30, "workday")) == {0, 1}, "minute past midnight wraps (07:30 next day)")

    import copy
    g1 = BT.apply_snapshot(copy.deepcopy(g), ov, 7 * 60 + 30, "workday")
    t1 = [e["time_min"] for e in g1.edges]
    check(math.isclose(t1[0], max(t0[0], f0)) and t1[0] > t0[0], f"edge 0 capped: {t0[0]} -> {t1[0]} min")
    check(t1[1] == t0[1], f"edge 1 floor below the model time: unchanged ({t0[1]} min), speed never raised")
    check(all(a == b for i, (a, b) in enumerate(zip(t0, t1)) if i not in (0, 1)), "all other edges unchanged")
    check(all(b >= a for a, b in zip(t0, t1)), "no edge time lowered")
    for minute, day, what in ((12 * 60, "workday", "noon"), (7 * 60 + 30, "weekend", "weekend 07:30"),
                              (21 * 60, "workday", "21:00")):
        gx = BT.apply_snapshot(copy.deepcopy(g), ov, minute, day)
        check([e["time_min"] for e in gx.edges] == t0, f"snapshot {what}: nothing changed")

    n = len(g.edges)
    T = [[1.0 + 0.01 * k] * n for k in range(144)]
    T[45][1] = 99.0                                              # 07:35 centre: edge 1 already very slow
    T2 = BT.apply_table(T, g, ov, "workday")
    in_win = {k for k in range(144) if 420 <= k * 10 + 5 < 480 or 1020 <= k * 10 + 5 < 1110}
    check(in_win == set(range(42, 48)) | set(range(102, 111)), "slot centres in windows: 07:05-07:55 and 17:05-18:25")
    check(all((T2[k] is T[k]) == (k not in in_win) for k in range(144)), "rows outside windows shared, inside copied")
    check(all(T[k] == [1.0 + 0.01 * k] * n or k == 45 for k in range(144)), "input table not modified")
    check(all(math.isclose(T2[k][0], max(T[k][0], f0)) for k in range(42, 48)), "morning rows: edge 0 capped")
    check(T2[45][1] == 99.0, "row 07:35: edge 1 already slower than its floor -> unchanged")
    f2 = g.round_time(g.edges[2]["distance_km"] / 3.0 * 60)
    check(all(T2[k][2] == max(T[k][2], f2) for k in range(102, 111)) and all(T2[k][2] == T[k][2] for k in range(42, 48)),
          "edge 2 capped only in its evening rows")
    check(all(T2[k][i] == T[k][i] for k in in_win for i in range(3, n)), "unlisted edges unchanged in capped rows")
    T3 = BT.apply_table(T, g, ov, "weekend")
    check(all(a is b for a, b in zip(T, T3)), "weekend: every row shared (table unchanged)")


# ----------------------------- 5. the real overlay file -----------------------------
def test_overlay_file():
    raw = json.load(open(BT.OVERLAY_FILE, encoding="utf-8"))
    check(raw["status"] == "unvalidated" and len(raw["sections"]) == 5, "file: 5 sections, status unvalidated")
    for data in ("data_ub_full", "data_osm"):
        g = Graph().load(f"{data}/nodes.csv", f"{data}/edges.csv")
        ov = BT.load(BT.OVERLAY_FILE, g, data)
        ok = all(g.edges[i]["road"] == s["road"] for s in ov["sections"] for i in s["idx"])
        km = [round(sum(s["km"]), 2) for s in ov["sections"]]
        check(ok, f"{data}: every overlay edge carries its section's road name; mapped km {km}")
        fl = BT.floors(g, ov, 17 * 60 + 45, "workday")
        want = {i for s in ov["sections"] if s["window"][0] <= "17:45" < s["window"][1] for i in s["idx"]}
        check(set(fl) == want and all(fl[i] >= g.round_time(g.edges[i]["distance_km"] / 7.6 * 60) - 0.011 for i in fl),
              f"{data} 17:45 workday: {len(fl)} edges floored (Peace Ave W + Dilav E), floor >= km / 7.6 km/h")
    try:
        BT.load(BT.OVERLAY_FILE, Graph().load("nodes.csv", "edges.csv"), ".")
        check(False, "toy graph should be refused")
    except ValueError as err:
        check("no edge mapping" in str(err), "toy graph: refused (no edge mapping)")


# ----------------------------- 6. app.py -----------------------------
def _run(args):
    return subprocess.run([sys.executable, "app.py"] + args, cwd=HERE, capture_output=True, text=True)


def _strip(out, drop=()):
    return [ln for ln in out.splitlines() if " ms" not in ln and not any(d in ln for d in drop)]


def test_app():
    Q = ["--data", "data_ub_full", "--published", "--td", "--from-place", "Зайсан", "--to-place", "Сүхбаатарын талбай",
         "--depart", "2026-12-23 08:15"]
    r0, r1 = _run(Q), _run(Q + ["--range"])
    check(r0.returncode == 0 and "Range" not in r0.stdout and "bottleneck" not in r0.stdout,
          "default (no flag): no range / overlay text")
    check(r1.returncode == 0 and _strip(r1.stdout, ["  Range :"]) == _strip(r0.stdout),
          "--range: the same output plus one Range line")
    tmin = float(next(ln for ln in r1.stdout.splitlines() if ln.startswith("  Time  :")).split()[2])
    rng = next(ln for ln in r1.stdout.splitlines() if ln.startswith("  Range :"))
    q = PR.load_band("data_ub_full")["q"]
    lo, hi = PR.band(tmin, q)
    check(f"typically {lo:.0f}-{hi:.0f} min" in rng and "21/24" in rng, f"range = TD minutes * exp(-+q): {rng.strip()[:48]}")

    P = ["--data", "data_ub_full", "--published", "--td", "--from-place", "n4907713705", "--to-place", "n2492565629"]
    drop = ["bottleneck overlay"]
    for dep, what in (("2026-12-26 17:45", "Saturday 17:45"), ("2026-12-23 12:00", "workday noon")):
        a, b = _run(P + ["--depart", dep]), _run(P + ["--depart", dep, "--bottlenecks"])
        check(a.returncode == 0 and b.returncode == 0 and _strip(a.stdout) == _strip(b.stdout, drop),
              f"--bottlenecks {what}: output identical to no flag (apart from the overlay line and timings)")
    a, b = _run(P + ["--depart", "2026-12-23 17:45"]), _run(P + ["--depart", "2026-12-23 17:45", "--bottlenecks"])
    ta = float(next(ln for ln in a.stdout.splitlines() if ln.startswith("  Time  :")).split()[2])
    tb = float(next(ln for ln in b.stdout.splitlines() if ln.startswith("  Time  :")).split()[2])
    check(tb > ta and "UNVALIDATED" in b.stdout and "WARNING" in b.stderr,
          f"--bottlenecks workday 17:45 over Peace Ave westbound: {ta} -> {tb} min, marked UNVALIDATED, warning on stderr")

    errs = [
        (Q[:3] + Q[4:] + ["--range"], "--range needs --published --td --depart", "--range without --td"),
        (Q + ["--range", "--bottlenecks"], "--range is calibrated on plain TD predictions", "--range with --bottlenecks"),
        (Q + ["--range", "--speed-correction", os.path.join(RES, "speed_correction14_busy.json")],
         "--range is calibrated on plain TD predictions", "--range with --speed-correction"),
        (["--data", "data_ub_full", "--from-place", "Зайсан", "--to-place", "Сүхбаатарын талбай", "--depart",
          "2026-12-23 08:15", "--bottlenecks"], "--bottlenecks needs --published and --depart", "--bottlenecks without --published"),
        (["--published", "--td", "--range", "--from", "N01", "--to", "N15", "--depart", "2026-12-23 08:15"],
         "--range: no prediction range for '.'", "--range on a graph with no band (toy)"),
        (["--published", "--bottlenecks", "--from", "N01", "--to", "N15", "--depart", "2026-12-23 08:15"],
         "has no edge mapping for '.'", "--bottlenecks on a graph with no mapping (toy)"),
        (Q + ["--bottlenecks", "no_such_file.json"], "--bottlenecks: [Errno 2]", "--bottlenecks missing file"),
    ]
    for args, msg, what in errs:
        r = _run(args)
        check(r.returncode == 2 and msg in r.stderr and "[Published-calibrated]" not in r.stdout,
              f"{what}: error '{msg}' before any output")


if __name__ == "__main__":
    os.chdir(HERE)
    for t in (test_conformal, test_verdict_binom, test_stored, test_overlay_toy, test_overlay_file, test_app):
        print(f"--- {t.__name__}")
        t()
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)
