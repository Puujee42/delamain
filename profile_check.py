"""profile_check.py - held-out checks of the v2 model's LEVEL and TIME-OF-DAY shape against published city-level
figures (ANALYSIS.md 14.10). Nothing is fitted or changed; the default parameters
(results/published_calibration.json) are only read.

    python3 profile_check.py      # -> results/profile14_checks.json, results/profile14_hourly.csv (never overwritten)

Published side (ub_published.SOURCES; none is street-level car speed):
  CITY2021  average 13 km/h, peak 8-9 (8.9)   - the SAME figures as UB2021, which set the fit's level: circular
  CITY2022  8.9-10.8 km/h in rush hours (2020/2022)            - held-out
  AIRI2024  12 km/h average (AIRI slide, Nov 2024)             - held-out
  UNCRD2018 hourly BUS speed 06-23 h (series UNCONFIRMED)      - held-out, shape only
  GOGO2026  peak congestion lasts until 10:30-11:30, 13:30-14:30, 20:30-21:30 (search snippet) - held-out, timing
  SUTI2021  weekend / weekday ratios (bus): taken from results/suti14_ratios.json (section 14.9), not recomputed

Model side (MODEL): v2 default parameters, data_ub_full, workday (or weekend), school term, clear weather; each
window time-averaged minute by minute with the smooth profile, as for the JICA runs. Streets: trunk / primary /
secondary (incl. _link) city-wide ("main roads", as in 14.9) and those within 2 km of Sukhbaatar Square.
Speeds are total km / total hours over the streets. Definitions follow section 11 (level_factor): "peak" = the
weekday evening, "average" = the mean of the weekday morning, midday and evening windows; an all-day variant
(mean of the hourly speeds 07-21 h) is also given.
"""
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import ub_published as UP  # noqa: E402

RES = os.path.join(HERE, "results")
OUT_JSON = os.path.join(RES, "profile14_checks.json")
OUT_CSV = os.path.join(RES, "profile14_hourly.csv")
SUTI_JSON = os.path.join(RES, "suti14_ratios.json")
DATA = "data_ub_full"
CLASSES = {"trunk", "primary", "secondary"}
WINDOWS = {"morning": ("07:30", "09:30"), "midday": ("12:30", "14:30"), "evening": ("17:30", "19:30")}
# GOGO2026: "peak congestion lasts until ..." windows, and the hour after each
GOGO_WINDOWS = {"10:30-11:30": ("10:30", "11:30"), "13:30-14:30": ("13:30", "14:30"),
                "20:30-21:30": ("20:30", "21:30")}
AFTER_WINDOWS = {"11:30-12:30": ("11:30", "12:30"), "14:30-15:30": ("14:30", "15:30"),
                 "21:30-22:30": ("21:30", "22:30")}

# REAL (published, method not stated)
CITY2021 = {"average": 13.0, "peak": 8.9}
CITY2022_PEAK = (8.9, 10.8)
AIRI2024_AVG = 12.0
# UNCRD2018, as extracted (UNCONFIRMED: series merged, PDF not read), hour 06..23
UNCRD_HOURS = list(range(6, 24))
UNCRD_KMH = [31.0, 14.6, 10.9, 11.0, 11.2, 11.4, 11.1, 11.0, 11.1, 11.0, 11.0, 11.0, 11.2, 11.8, 13.4, 17.4, 29.6,
             31.5]
# hour labels inside each comparison window (the chart's hour convention is unknown: label h read as h:00-h+1:00)
HOUR_SETS = {"morning": (8, 9), "midday": (12, 13), "evening": (18, 19)}


def uncrd_ratios():
    v = dict(zip(UNCRD_HOURS, UNCRD_KMH))
    w = {k: float(np.mean([v[h] for h in hs])) for k, hs in HOUR_SETS.items()}
    return {"window_kmh": w, "midday / morning": w["midday"] / w["morning"],
            "evening / morning": w["evening"] / w["morning"],
            "midday / evening": w["midday"] / w["evening"],
            "06h / 08h": v[6] / v[8], "22h / 18h": v[22] / v[18]}


def setup():
    import places as PL
    from graph import Graph
    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    S = UP.Streets(g, PL.load(DATA))
    P = UP.load_params()
    hw = np.array([(e.get("highway") or "").replace("_link", "") for e in g.edges])
    cls = np.isin(hw, list(CLASSES))
    masks = {"citywide": cls, "central": cls & (S.dcen <= 2.0)}
    return S, P, masks


def window(S, P, masks, st, en, day="workday"):
    """{mask: {kmh, E_c, p_high}} for a time window."""
    pc = UP.p_congestion(P, UP.run_band_weights(st, en, P.get("profile", "flat")), day, "term", "clear")
    t = S.expected_time(P, pc)
    base, k = S.edge_params(P)
    ec = sum(pc[l] * np.clip(base + k * UP.SHIFT[l], UP.C_MIN, UP.C_MAX) for l in UP.LEVEL)
    return {m: {"kmh": S.avg_speed(t, mk), "E_c": float(np.average(ec[mk], weights=S.dist[mk])),
                "p_high": pc["high"]} for m, mk in masks.items()}


def main():
    if os.path.exists(OUT_JSON) or os.path.exists(OUT_CSV):
        print(f"{OUT_JSON} / {OUT_CSV} exist; not overwritten")
        return 0
    S, P, masks = setup()
    # (b) weekday hourly 06-23
    hourly = {}
    for h in range(6, 24):
        hourly[h] = window(S, P, masks, f"{h:02d}:00", f"{h + 1:02d}:00")
    win = {b: window(S, P, masks, *se) for b, se in WINDOWS.items()}
    hv = {m: {h: hourly[h][m]["kmh"] for h in hourly} for m in masks}
    model_hour_ratios = {}
    for m in masks:
        w = {k: float(np.mean([hv[m][h] for h in hs])) for k, hs in HOUR_SETS.items()}
        model_hour_ratios[m] = {"window_kmh": w, "midday / morning": w["midday"] / w["morning"],
                                "evening / morning": w["evening"] / w["morning"],
                                "midday / evening": w["midday"] / w["evening"],
                                "06h / 08h": hv[m][6] / hv[m][8], "22h / 18h": hv[m][22] / hv[m][18]}
    model_win_ratios = {m: {"midday / morning": win["midday"][m]["kmh"] / win["morning"][m]["kmh"],
                            "evening / morning": win["evening"][m]["kmh"] / win["morning"][m]["kmh"],
                            "midday / evening": win["midday"][m]["kmh"] / win["evening"][m]["kmh"]} for m in masks}
    # (a) level
    level = {}
    for m in masks:
        avg3 = float(np.mean([win[b][m]["kmh"] for b in WINDOWS]))
        allday = float(np.mean([hv[m][h] for h in range(7, 21)]))
        peak_ev = win["evening"][m]["kmh"]
        worst_h = min(range(7, 21), key=lambda h: hv[m][h])
        level[m] = {"average_mean_of_3_windows": avg3, "average_hourly_07_21": allday,
                    "peak_evening_17_30_19_30": peak_ev, "peak_morning_07_30_09_30": win["morning"][m]["kmh"],
                    "worst_hour": f"{worst_h:02d}:00", "worst_hour_kmh": hv[m][worst_h],
                    "gap_avg_vs_CITY2021_13": avg3 - CITY2021["average"],
                    "gap_peak_vs_CITY2021_8.9": peak_ev - CITY2021["peak"],
                    "gap_avg_vs_AIRI2024_12": avg3 - AIRI2024_AVG,
                    "gap_allday_vs_AIRI2024_12": allday - AIRI2024_AVG,
                    "peak_evening_inside_CITY2022_8.9_10.8": CITY2022_PEAK[0] <= peak_ev <= CITY2022_PEAK[1],
                    "peak_morning_inside_CITY2022_8.9_10.8":
                        CITY2022_PEAK[0] <= win["morning"][m]["kmh"] <= CITY2022_PEAK[1]}
    # (c) GOGO2026 windows vs the peak windows
    gogo = {}
    for name, se in {**GOGO_WINDOWS, **AFTER_WINDOWS}.items():
        r = window(S, P, masks, *se)
        gogo[name] = {m: {**r[m], "kmh_over_morning_peak": r[m]["kmh"] / win["morning"][m]["kmh"],
                          "kmh_over_evening_peak": r[m]["kmh"] / win["evening"][m]["kmh"],
                          "E_c_over_evening_peak": r[m]["E_c"] / win["evening"][m]["E_c"]} for m in masks}
    # (d) weekend / weekday: from section 14.9's stored result (not recomputed)
    with open(SUTI_JSON, encoding="utf-8") as f:
        suti = json.load(f)
    wk = [c for c in suti["fig1_63_ratio_comparison"] if c["area"] == "citywide"
          and c["model_average"] == "kmh_total_km_over_hours" and c["ratio"].startswith("weekend / weekday")]
    res = {"note": "MODEL (v2 default parameters, data_ub_full) vs published city-level figures. CITY2021 = UB2021 "
                   "(a fit source): circular. CITY2022, AIRI2024, UNCRD2018 (UNCONFIRMED series), GOGO2026 (search "
                   "snippet): held-out. None of the published figures is street-level car speed; UNCRD2018 and "
                   "SUTI2021 are bus speeds. ANALYSIS.md 14.10.",
           "model_params": {"file": "results/published_calibration.json", "m": P["m"], "profile": P.get("profile")},
           "a_level": level,
           "b_hourly_weekday_kmh": {m: {f"{h:02d}": hv[m][h] for h in hv[m]} for m in masks},
           "b_model_ratios_hour_sets": model_hour_ratios, "b_model_ratios_windows": model_win_ratios,
           "b_uncrd2018_ratios_UNCONFIRMED": uncrd_ratios(),
           "b_suti2021_image_derived": {"midday / morning": 0.99, "evening / morning": 0.89},
           "c_windows": {"peaks": {b: win[b] for b in WINDOWS}, "gogo_and_after": gogo},
           "d_weekend_weekday_from_14_9": {c["ratio"]: {"published_image_derived": c["published_image_derived"],
                                                        "model": c["model"],
                                                        "gap": c["gap_model_minus_published"]} for c in wk}
           | {"whole day (REAL Fig 1-60)": {"published": suti["weekend_over_weekday_allday"]["published_REAL_fig1_60"],
                                            "model": suti["weekend_over_weekday_allday"]["model_allday_07_21"]}}}
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["hour", "uncrd2018_bus_kmh_UNCONFIRMED", "model_citywide_kmh", "model_central_kmh",
                    "model_citywide_E_c", "model_p_high"])
        for h in range(6, 24):
            w.writerow([f"{h:02d}:00-{h + 1:02d}:00", UNCRD_KMH[h - 6], round(hv["citywide"][h], 3),
                        round(hv["central"][h], 3), round(hourly[h]["citywide"]["E_c"], 4),
                        round(hourly[h]["citywide"]["p_high"], 4)])
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    report(res, hv)
    print(f"wrote {os.path.relpath(OUT_JSON, HERE)}, {os.path.relpath(OUT_CSV, HERE)}")
    return 0


def report(res, hv):
    for m, L in res["a_level"].items():
        print(f"(a) {m}: average {L['average_mean_of_3_windows']:.1f} (3 windows) / {L['average_hourly_07_21']:.1f} "
              f"(07-21 h); peak evening {L['peak_evening_17_30_19_30']:.1f}, morning {L['peak_morning_07_30_09_30']:.1f}, "
              f"worst hour {L['worst_hour']} {L['worst_hour_kmh']:.1f}")
    print("(b) hour  UNCRD(bus, UNCONFIRMED)  model city-wide  central")
    for h in range(6, 24):
        print(f"    {h:02d}   {UNCRD_KMH[h - 6]:5.1f}   {hv['citywide'][h]:5.1f}   {hv['central'][h]:5.1f}")
    u = res["b_uncrd2018_ratios_UNCONFIRMED"]
    for m, r in res["b_model_ratios_hour_sets"].items():
        print(f"    ratios {m}: " + "; ".join(f"{k} model {r[k]:.2f} UNCRD {u[k]:.2f}" for k in r if k != "window_kmh"))
    print("(c) window: model city-wide km/h, E[c], speed / evening peak")
    for b, r in res["c_windows"]["peaks"].items():
        print(f"    {b:12} {r['citywide']['kmh']:5.1f}  E[c] {r['citywide']['E_c']:.3f}  P(high) {r['citywide']['p_high']:.2f}")
    for b, r in res["c_windows"]["gogo_and_after"].items():
        c = r["citywide"]
        print(f"    {b:12} {c['kmh']:5.1f}  E[c] {c['E_c']:.3f}  P(high) {c['p_high']:.2f}  /morning {c['kmh_over_morning_peak']:.2f}"
              f"  /evening {c['kmh_over_evening_peak']:.2f}")


if __name__ == "__main__":
    sys.exit(main())
