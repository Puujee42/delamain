"""test_suti14.py - checks of section 14.9 (UNESCAP SUTI 2021 as a held-out ratio check; suti_check.py).

    python3 test_suti14.py

1. The source entry SUTI2021 exists in ub_published.SOURCES with its URL and caveats (bus speeds incl. stops,
   Public Transport Department / AIRI, method not stated, approximate image values), is marked held-out only, and is
   not among the sources of the fitted parameters; published_sources.csv has the same row.
2. Hand: the ratio helper on the published numbers (midday/morning 16.4/16.6 = 0.988, weekend/weekday morning
   27.0/16.6 = 1.627, Fig 1-60 15.66/11.35 = 1.380).
3. The stored result was made with the current default parameters (nothing refitted), its model speeds reproduce
   (one window recomputed), and the JICA2021 15-17 h model speed equals the section-12 number (12.0 km/h).
"""
import csv
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import suti_check as SC  # noqa: E402
import ub_published as UP  # noqa: E402

FAILS = []


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


def test_source():
    hits = [s for s in UP.SOURCES if s["id"] == "SUTI2021"]
    check(len(hits) == 1, "SUTI2021 is in ub_published.SOURCES exactly once")
    s = hits[0]
    check(s["url"] == "https://www.unescap.org/sites/default/d8files/knowledge-products/"
                     "SUTIMobilityAssessmentReport_Ulaanbaatar.pdf" and s["year"] == 2021, "URL and year")
    text = (s["kind"] + " " + s["cite"]).lower()
    check(all(w in text for w in ("bus", "stops", "public transport department", "airi", "method not stated",
                                  "approximate", "not car speed")),
          "caveats stated: bus speeds incl. stops, Public Transport Department / AIRI, method not stated, approximate")
    check(s["use"].startswith("held-out") and not s["use"].startswith("fit"), "marked held-out check only")
    P = UP.load_params()
    check("SUTI2021" not in P.get("sources", []), "not among the sources of the fitted default parameters")
    with open(os.path.join(HERE, "published_sources.csv"), encoding="utf-8") as f:
        rows = {r["id"]: r for r in csv.DictReader(f)}
    check("SUTI2021" in rows and rows["SUTI2021"]["url"] == s["url"] and rows["SUTI2021"]["use"] == s["use"],
          "published_sources.csv has the same SUTI2021 row")


def test_hand():
    r = SC.ratios(SC.FIG163["citywide"])
    check(math.isclose(r["weekday midday / morning"], 16.4 / 16.6) and round(r["weekday midday / morning"], 2) == 0.99,
          "midday / morning = 16.4 / 16.6 = 0.99")
    check(round(r["weekday evening / morning"], 2) == 0.89 and round(r["weekend / weekday, morning"], 2) == 1.63
          and round(r["weekend / weekday, midday"], 2) == 1.10 and round(r["weekend / weekday, evening"], 2) == 1.20,
          "evening/morning 0.89; weekend/weekday 1.63 / 1.10 / 1.20 (as quoted from the image count)")
    check(round(SC.BUS_2018["weekend"] / SC.BUS_2018["weekday"], 2) == 1.38, "Fig 1-60: 15.66 / 11.35 = 1.38")
    c = SC.COUNTS_2017["West 4-way"]
    check(math.isclose(c[1] / c[0], 7413 / 6232), "Table 1-16 West 4-way midday / morning = 7413 / 6232")


def test_result():
    res = json.load(open(SC.OUT_JSON, encoding="utf-8"))
    P = UP.load_params()
    check(res["model_params"]["m"] == P["m"], "stored result used the current default parameters (demand unchanged)")
    with open(SC.OUT_CSV, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    check(len(rows) == 18, "18 model rows (2 days x 3 windows x 3 street sets)")
    import places as PL
    from graph import Graph
    g = Graph().load("data_ub_full/nodes.csv", "data_ub_full/edges.csv")
    S = UP.Streets(g, PL.load("data_ub_full"))
    hw = np.array([(e.get("highway") or "").replace("_link", "") for e in g.edges])
    m = np.isin(hw, ["trunk", "primary", "secondary"]) & (S.dcen <= 2.0)
    pc = UP.p_congestion(P, UP.run_band_weights("12:30", "14:30", "smooth"), "workday", "term", "clear")
    v = S.avg_speed(S.expected_time(P, pc), m)
    stored = [float(r["kmh_total_km_over_hours"]) for r in rows
              if r["day"] == "weekday" and r["window"] == "midday" and r["streets"] == "central"][0]
    check(math.isclose(v, stored, rel_tol=1e-9), f"central weekday midday recomputed: {v:.2f} km/h")
    j = res["jica2021_offpeak"]
    check(round(j["model_15_17_on_jica2020_routes_kmh"], 1) == 12.0 and round(j["published_jica2021_central_kmh"], 1) == 14.7,
          "JICA2021 check reproduces section 12: model 12.0 vs published 14.7 km/h")


if __name__ == "__main__":
    os.chdir(HERE)
    for t in (test_source, test_hand, test_result):
        print(f"--- {t.__name__}")
        t()
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)
