"""test_sources14.py - checks of section 14.10 (published held-out checks UNCRD2018, GOGO2026, CITY2021/2022,
AIRI2024, JICA2012; jica2012.py, profile_check.py).

    python3 test_sources14.py

1. Source entries: every new id is in ub_published.SOURCES exactly once, with its caveat, is not a fit source (its
   "use" never starts with "fit", and it is not among the sources of the fitted default parameters), and
   published_sources.csv mirrors SOURCES (same ids, urls and uses). CITY2021 is marked circular (same as UB2021);
   UNCRD2018 is marked UNCONFIRMED; SUTI2021 is unchanged.
2. JICA 2012 parser on the stored annex text: 18 runs (R-1 and R-2, 3 per period), the hand-checked Route-1
   morning run (M-First, IS-2 -> IS-1, 2012-05-14, 09:17:39 -> 09:42:25, 6.72 km, 24.77 min), sheet totals equal the
   summary tables (6.72 / 6.57 / 5.37 / 5.77 km), every sheet time matches its summary hours, and the only check
   message is the known 3-second checkpoint typo on R-1 E-Third. The PDF, if present, has the recorded sha256.
3. Ratio by hand on the parsed runs: Route-1 off-peak / morning = (total km / total hours of the 3 off-peak runs)
   / (the same for the 3 morning runs) = 1.288.
4. Stored results used the current default parameters (nothing refitted); the stored per-run table matches the
   parser; profile_check's UNCRD ratios equal a hand computation.
5. No overwrite: the writers refuse when their outputs exist.
"""
import csv
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import jica2012 as J  # noqa: E402
import profile_check as PC  # noqa: E402
import ub_published as UP  # noqa: E402

FAILS = []
NEW_IDS = ["UNCRD2018", "GOGO2026", "CITY2021", "CITY2022", "AIRI2024", "JICA2012"]


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


def test_sources():
    P = UP.load_params()
    ids = [s["id"] for s in UP.SOURCES]
    for i in NEW_IDS:
        check(ids.count(i) == 1, f"{i} is in ub_published.SOURCES exactly once")
    S = {s["id"]: s for s in UP.SOURCES}
    for i in NEW_IDS:
        check(not S[i]["use"].startswith("fit") and i not in P.get("sources", []),
              f"{i} is not a fit source (use: {S[i]['use'][:40]}...)")
    check("UNCONFIRMED" in S["UNCRD2018"]["cite"] and "bus" in S["UNCRD2018"]["kind"].lower(),
          "UNCRD2018 says bus speed and UNCONFIRMED")
    check("not read" in S["GOGO2026"]["cite"], "GOGO2026 says the page body was not read")
    check("UB2021" in S["CITY2021"]["use"] and "NOT a held-out" in S["CITY2021"]["use"],
          "CITY2021 is marked as the same figures as UB2021, not held-out")
    check("vehicle type not" in S["JICA2012"]["kind"] and S["JICA2012"]["url"] == J.URL,
          "JICA2012: vehicle type not stated, URL as in jica2012.py")
    check(S["SUTI2021"]["use"] == "held-out check only (ratios, never fitted): suti_check.py, ANALYSIS.md 14.9",
          "SUTI2021 entry unchanged")
    with open(os.path.join(HERE, "published_sources.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    check([r["id"] for r in rows] == ids, "published_sources.csv lists the same ids in the same order")
    check(all(r["url"] == S[r["id"]]["url"] and r["use"] == S[r["id"]]["use"] for r in rows),
          "published_sources.csv urls and uses equal SOURCES")


def test_parser():
    rs = J.runs()
    check(len(rs) == 18, f"18 runs parsed (got {len(rs)})")
    cnt = {}
    for r in rs:
        cnt[(r["route"], r["period"])] = cnt.get((r["route"], r["period"]), 0) + 1
    check(set(cnt.values()) == {3} and len(cnt) == 6, "3 runs per route and period")
    m1 = [r for r in rs if r["route"] == 1 and r["label"] == "M-First"]
    check(len(m1) == 1, "one Route-1 M-First run")
    r = m1[0]
    check((r["start"], r["end"], r["dir"], r["from"], r["to"], r["date"]) ==
          ("9:17:39", "9:42:25", "A", "IS-2", "IS-1", "2012-05-14"),
          f"Route-1 morning run = 09:17:39 -> 09:42:25, IS-2 -> IS-1, 2012-05-14 (got {r['start']} -> {r['end']})")
    check(abs(r["km"] - 6.72) < 1e-9 and abs(r["minutes"] - 24.7667) < 1e-3, "6.72 km, 24.77 min")
    check([c["seg_km"] for c in r["checkpoints"]] == [0, 0.85, 1.18, 1.27, 1.07, 1.24, 1.11],
          "Route-1 A checkpoint segment distances as on sheet AN-176")
    tot = {(x["route"], x["dir"]): x["km"] for x in rs}
    check(tot == {(1, "A"): 6.72, (1, "B"): 6.57, (2, "A"): 5.37, (2, "B"): 5.77},
          "sheet totals 6.72 / 6.57 / 5.37 / 5.77 km (= summary tables)")
    probs = J.check_periods(rs)
    check(probs == ["R-1 E-Third: checkpoint times 19:10:34 -> 19:10:37 (under 30 s)"],
          f"only the known checkpoint typo is flagged ({probs})")
    check(all(x["date"] in ("2012-05-07", "2012-05-14") for x in rs), "dates 2012-05-07 (R-2) and 2012-05-14 (R-1)")
    if os.path.exists(J.PDF):
        with open(J.PDF, "rb") as f:
            check(hashlib.sha256(f.read()).hexdigest() == J.PDF_SHA256, "stored PDF has the recorded sha256")
    # 3. hand ratio, Route-1 off-peak / morning
    km = {p: sum(x["km"] for x in rs if x["route"] == 1 and x["period"] == p) for p in ("morning", "off-peak")}
    hr = {p: sum(x["minutes"] for x in rs if x["route"] == 1 and x["period"] == p) / 60 for p in km}
    hand = (km["off-peak"] / hr["off-peak"]) / (km["morning"] / hr["morning"])
    got = J.ratios(J.period_speeds(rs))["1"]["off-peak / morning"]
    check(abs(hand - got) < 1e-12 and abs(got - 1.288) < 0.001, f"Route-1 off-peak / morning by hand = {hand:.3f}")


def test_stored():
    P = UP.load_params()
    with open(J.OUT_MODEL, encoding="utf-8") as f:
        res = json.load(f)
    check(res["model_params"]["m"] == P["m"], "jica2012_model.json used the current default parameters")
    stored = J.load_model_runs()
    rs = J.runs()
    check([(x["route"], x["label"], x["start"]) for x in stored] == [(x["route"], x["label"], x["start"]) for x in rs],
          "stored per-run table matches the parser")
    check(abs(res["real_ratios"]["both"]["off-peak / morning"] - 1.1306) < 1e-3, "stored REAL pooled ratio 1.13")
    with open(J.OUT_RUNS, encoding="utf-8") as f:
        check(len(list(csv.DictReader(f))) == 18, "results/jica2012_runs.csv has 18 runs")
    with open(PC.OUT_JSON, encoding="utf-8") as f:
        pr = json.load(f)
    check(pr["model_params"]["m"] == P["m"], "profile14_checks.json used the current default parameters")
    u = PC.uncrd_ratios()
    check(abs(u["midday / morning"] - (11.1 + 11.0) / (10.9 + 11.0)) < 1e-12, "UNCRD midday / morning by hand")
    check(pr["b_uncrd2018_ratios_UNCONFIRMED"]["midday / morning"] == u["midday / morning"],
          "stored UNCRD ratio equals the helper")
    check(len(PC.UNCRD_KMH) == len(PC.UNCRD_HOURS) == 18, "UNCRD values cover 06..23 h")


def test_no_overwrite():
    for args in (["jica2012.py", "parse"], ["jica2012.py", "model"], ["profile_check.py"]):
        out = subprocess.run([sys.executable, *args], cwd=HERE, capture_output=True, text=True).stdout
        check("not overwritten" in out, f"{' '.join(args)} refuses to overwrite its results")


if __name__ == "__main__":
    test_sources()
    test_parser()
    test_stored()
    test_no_overwrite()
    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'all checks passed'}")
    sys.exit(1 if FAILS else 0)
