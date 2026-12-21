"""test_gps2013_14.py - checks of section 14.11 and the correction to 14.10 (gps2013_weekend_check.py, the Ajilchin
bend turn-restriction check).

    python3 test_gps2013_14.py

1. compare() on toy inputs: GPS2013 ratios are weekend / weekday from Table 3; a model with exactly the GPS2013
   ratios gives residual 0 and "reproduces"; flipping one window's direction fails the same-side criterion even when
   the RMS is small; a large uniform error fails the RMS criterion (threshold 0.35 * sqrt(2) = 0.49); weighted
   geometric mean by hand.
2. Stored results: 16 cells, GPS ratios equal Table 3, the stored model speeds equal a recomputation with the
   current default parameters (nothing refitted), the verdict is "does NOT reproduce", and the evening and night
   model ratios are exactly 1.00 because the weekday and weekend demand means share a bound.
3. The km-weighted numbers quoted in ANALYSIS.md 14.11 (whole day 1.12 / 1.03; weekday midday / morning 0.90 / 0.88
   city-wide and 1.14 / 0.88 on ordinary streets).
4. Turn restrictions: the raw OSM file behind data_ub_full has no relations; the saved live-OSM answer for the bend
   has none either.
5. ANALYSIS.md: the correction is marked and the old 14.10 text is kept; 14.11 exists.
6. No overwrite: the writer refuses when its outputs exist; `summary` writes nothing.
"""
import hashlib
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gps2013_weekend_check as G  # noqa: E402
import ub_published as UP  # noqa: E402

FAILS = []


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


def toy_model(scale_we=None):
    """Model speeds whose weekend/weekday ratios equal GPS2013's, times scale_we[band] (default 1)."""
    sp = {}
    for c, by in UP.GPS2013.items():
        for b, (wd, we) in by.items():
            sp[(c, b, G.WD)] = 10.0
            sp[(c, b, G.WE)] = 10.0 * we / wd * (scale_we or {}).get(b, 1.0)
    return sp


def test_compare():
    g = G.gps_ratios()
    check(len(g) == 16, "16 GPS2013 cells (4 categories x 4 windows)")
    check(abs(g[(1, "evening")] - 15.8 / 9.1) < 1e-12, "category 1 evening ratio = 15.8 / 9.1 (Table 3)")
    check(abs(g[(6, "midday")] - 19.4 / 35.9) < 1e-12, "category 6 midday ratio = 19.4 / 35.9 (Table 3)")
    check(G.NOISE_RATIO == 0.49, "ratio noise threshold = 0.35 * sqrt(2) = 0.49")

    rows, s = G.compare(toy_model())
    check(s["rms_ratio_residual_log"] == 0.0 and s["cells_same_side_of_1"] == 16, "identical ratios: residual 0")
    check(s["verdict"] == "reproduces its 2013 weekend cells", "identical ratios: verdict reproduces")

    # evening forced to ratio 1 (like the bound): small RMS but evening geomean on the wrong side of 1
    sp = toy_model()
    for c in UP.GPS2013:
        sp[(c, "evening", G.WE)] = sp[(c, "evening", G.WD)]
    _, s = G.compare(sp)
    check(s["rms_ratio_residual_log"] <= 0.49, "evening = 1.00: RMS still within noise")
    check(not s["by_band"]["evening"]["same_side_of_1"] and s["verdict"].startswith("does NOT"),
          "evening = 1.00 against GPS 1.33: fails the same-side criterion")

    # same directions everywhere, uniform error of ln 0.6 = 0.6: RMS criterion fails
    _, s = G.compare(toy_model({b: math.exp(0.6) for b in UP.BANDS}))
    check(abs(s["rms_ratio_residual_log"] - 0.6) < 1e-3 and s["verdict"].startswith("does NOT"),
          "uniform residual 0.6 > 0.49: fails the RMS criterion")

    check(abs(G.geo_mean([2.0, 0.5]) - 1.0) < 1e-12, "geometric mean of 2 and 0.5 is 1")
    check(abs(G.geo_mean([2.0, 1.0], [3, 1]) - 2 ** 0.75) < 1e-12, "weighted geometric mean by hand")


def test_stored():
    rows = G.load_cells()
    check(len(rows) == 16, "stored cells: 16 rows")
    g = G.gps_ratios()
    check(all(abs(float(r["gps_ratio"]) - g[(r["cat"], r["band"])]) < 0.0006 for r in rows),
          "stored GPS ratios equal Table 3")
    sp, P = G.model_side()
    check(all(abs(float(r["model_weekday_kmh"]) - sp[(r["cat"], r["band"], G.WD)]) < 0.006 and
              abs(float(r["model_weekend_kmh"]) - sp[(r["cat"], r["band"], G.WE)]) < 0.006 for r in rows),
          "stored model speeds equal a recomputation with the current default parameters")
    check(P["m"]["evening|workday"] == P["m"]["evening|weekend_holiday"] == 2.0,
          "evening demand means: both at the upper bound 2.0")
    check(P["m"]["night|workday"] == P["m"]["night|weekend_holiday"] == 0.0,
          "night demand means: both at the lower bound 0")
    check(all(float(r["model_ratio"]) == 1.0 for r in rows if r["band"] in ("evening", "night")),
          "model evening and night ratios are exactly 1.00 (shared bound)")
    import json
    with open(G.OUT_JSON, encoding="utf-8") as f:
        st = json.load(f)
    check(st["summary"]["verdict"] == "does NOT reproduce its 2013 weekend cells", "stored verdict: does NOT reproduce")
    check(st["summary"]["rms_ratio_residual_log"] == 0.311 and st["summary"]["cells_same_side_of_1"] == 7,
          "stored summary: RMS 0.311, 7 of 16 cells on the same side (as in ANALYSIS.md)")
    check(st["params"]["m"] == P["m"] and st["params"]["level"] == P["level"], "stored params are the current ones")
    _, s2 = G.compare(sp, level=P["level"])
    check(s2 == st["summary"], "recomputed summary equals the stored one")
    return rows


def test_weighted(rows):
    km = G.street_km()
    check({c: round(v) for c, v in km.items()} == {1: 141, 4: 171, 5: 619, 6: 127}, "km per category as quoted")
    wr = G.weighted_ratios(rows, km)
    check((round(wr["day"][0], 2), round(wr["day"][1], 2)) == (1.12, 1.03), "km-weighted whole day 1.12 / 1.03")
    check(tuple(round(wr["evening"][i], 2) for i in (0, 1)) == (1.15, 1.0), "km-weighted evening 1.15 / 1.00")
    o = G.weighted_ratios(rows, km, (4, 5))
    check((round(o["day"][0], 2), round(o["day"][1], 2)) == (1.2, 1.03), "ordinary streets whole day 1.20 / 1.03")
    mm = G.weekday_midday_vs_morning(rows, km)
    check(tuple(round(x, 2) for x in mm["all"]) == (0.9, 0.88), "weekday midday / morning km-weighted 0.90 / 0.88")
    check(abs(mm[1][0] - 11.4 / 34.1) < 1e-9, "category 1 midday / morning = 11.4 / 34.1 (Table 3)")
    o = G.weekday_midday_vs_morning([r for r in rows if r["cat"] in (4, 5)], km)["all"]
    check(tuple(round(x, 2) for x in o) == (1.14, 0.88), "ordinary streets midday / morning 1.14 / 0.88")


def test_restrictions():
    with open(os.path.join(HERE, "data_osm_raw", "ub_wide_all.osm"), encoding="utf-8") as f:
        txt = f.read()
    check("<relation" not in txt, "raw OSM behind data_ub_full has no relations (so no turn restrictions)")
    p = os.path.join(HERE, "data_osm_raw", "restrictions_2026-12-20", "ajilchin_bend_restrictions.osm")
    check(os.path.exists(p), "the live-OSM answer for the bend is saved")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            ans = f.read()
        check("Overpass API" in ans and "<relation" not in ans, "live OSM: no restriction relation at the bend")


def test_analysis():
    with open(os.path.join(HERE, "ANALYSIS.md"), encoding="utf-8") as f:
        a = f.read()
    check(a.count("#### Correction to 14.10") == 1, "the 14.10 correction is marked once")
    check("| **disagree**: model too slow at midday, by ≈ 10–20 %" in a and "**moderate–high on the direction**" in a,
          "the old 14.10 table rows are kept")
    check("disagrees with the bus sources; the car evidence is mixed; unresolved" in a, "new weekend wording present")
    check("10–12 % BELOW" in a and "too SLOW at midday" in a, "midday direction stated explicitly")
    check(a.count("### 14.11 ") == 1, "section 14.11 exists once")


def test_no_overwrite():
    h = {f: hashlib.sha256(open(f, "rb").read()).hexdigest() for f in (G.OUT_JSON, G.OUT_CSV)}
    out = subprocess.run([sys.executable, "gps2013_weekend_check.py"], cwd=HERE, capture_output=True, text=True).stdout
    check("not overwritten" in out, "gps2013_weekend_check.py refuses to overwrite its results")
    subprocess.run([sys.executable, "gps2013_weekend_check.py", "summary"], cwd=HERE, capture_output=True, text=True)
    check(all(hashlib.sha256(open(f, "rb").read()).hexdigest() == v for f, v in h.items()),
          "results unchanged after both commands")


if __name__ == "__main__":
    test_compare()
    rows = test_stored()
    test_weighted(rows)
    test_restrictions()
    test_analysis()
    test_no_overwrite()
    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'all checks passed'}")
    sys.exit(1 if FAILS else 0)
