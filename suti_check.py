"""suti_check.py - held-out check of the v2 model's time-of-day and weekend RATIOS against UNESCAP SUTI 2021
(ANALYSIS.md 14.9). Nothing is fitted or changed; the default parameters (results/published_calibration.json) are
only read.

    python3 suti_check.py          # -> results/suti14_ratios.json, results/suti14_speeds.csv (never overwritten)

Published side (source id SUTI2021 in ub_published.SOURCES):
  * REAL: Fig 1-60 (2018) average bus speed 11.35 km/h weekdays, 15.66 km/h weekends (ratio 1.38);
  * REAL: Table 1-16 (2017) vehicles/hour at 6 Enkhtaivan (Peace) Avenue junctions, 08-09, 12-13, 17:30-18:30;
  * IMAGE-DERIVED (APPROXIMATE, the user's pixel count of Fig 1-63, October 2019 bus speed maps): mean class-midpoint
    speed, route-length weighted, for weekday and weekend 07:30-09:30 / 12:30-14:30 / 17:30-19:30.
  All are BUS speeds (stops included), method not stated: only ratios are compared, never absolute speeds.

Model side (MODEL, v2 default parameters, data_ub_full, clear weather, school term): each window is time-averaged
like the JICA runs (P(C) averaged minute by minute over the window with the smooth profile, then E[t] per street).
Streets: trunk / primary / secondary (incl. _link) city-wide, and those within 2 km of Sukhbaatar Square.
Two averages: length-weighted arithmetic mean of street speeds (closest to the image method) and total km / total
hours (harmonic; what the rest of the project reports).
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
OUT_JSON = os.path.join(RES, "suti14_ratios.json")
OUT_CSV = os.path.join(RES, "suti14_speeds.csv")
DATA = "data_ub_full"
WINDOWS = {"morning": ("07:30", "09:30"), "midday": ("12:30", "14:30"), "evening": ("17:30", "19:30")}
DAYS = {"weekday": "workday", "weekend": "weekend_holiday"}
CLASSES = {"trunk", "primary", "secondary"}

# ---- published (SUTI2021) ----
BUS_2018 = {"weekday": 11.35, "weekend": 15.66}                         # REAL, Fig 1-60
FIG163 = {                                                               # IMAGE-DERIVED (APPROXIMATE), Fig 1-63
    "citywide": {"weekday": {"morning": 16.6, "midday": 16.4, "evening": 14.8},
                 "weekend": {"morning": 27.0, "midday": 18.0, "evening": 17.7}},
    "central": {"weekday": {"morning": 13.9, "midday": 13.7, "evening": 11.2}},
}
# REAL, Table 1-16 (Traffic Control Center, 2017): vehicles/hour at 08-09, 12-13, 17:30-18:30
COUNTS_2017 = {"East 4-way": (6498, 6475, 6738), "Wrestling Center": (4924, 5062, 4898),
               "Central Post Office": (6694, 6975, 7119), "West 4-way": (6232, 7413, 6301),
               "25 Pharmacy": (6456, 6970, 6582), "Sapporo Center": (7351, 7922, 7741)}


def ratios(sp):
    """sp[day][window] -> the published set of ratios (missing days skipped)."""
    out = {}
    if "weekday" in sp:
        w = sp["weekday"]
        out["weekday midday / morning"] = w["midday"] / w["morning"]
        out["weekday evening / morning"] = w["evening"] / w["morning"]
    if "weekend" in sp and "weekday" in sp:
        for b in WINDOWS:
            out[f"weekend / weekday, {b}"] = sp["weekend"][b] / sp["weekday"][b]
    if "weekend" in sp:
        we = sp["weekend"]
        out["weekend midday / morning"] = we["midday"] / we["morning"]
        out["weekend evening / morning"] = we["evening"] / we["morning"]
    return out


def model_side():
    import places as PL
    from graph import Graph
    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    S = UP.Streets(g, PL.load(DATA))
    P = UP.load_params()
    hw = np.array([(e.get("highway") or "").replace("_link", "") for e in g.edges])
    cls = np.isin(hw, list(CLASSES))
    masks = {"citywide": cls, "central": cls & (S.dcen <= 2.0),
             "Peace Ave within 3 km (Table 1-16 stand-in)": np.array([e["road"] == "Peace Avenue" for e in g.edges])
             & (S.dcen <= 3.0)}
    base, k = S.edge_params(P)
    rows, sp = [], {}
    for dname, day in DAYS.items():
        for b, (st, en) in WINDOWS.items():
            pc = UP.p_congestion(P, UP.run_band_weights(st, en, P.get("profile", "flat")), day, "term", "clear")
            t = S.expected_time(P, pc)
            ec = sum(pc[l] * np.clip(base + k * UP.SHIFT[l], UP.C_MIN, UP.C_MAX) for l in UP.LEVEL)
            for mname, m in masks.items():
                v = S.dist[m] / t[m] * 60
                r = {"day": dname, "window": b, "streets": mname, "edges": int(m.sum()), "km": float(S.dist[m].sum()),
                     "kmh_length_weighted_mean": float(np.average(v, weights=S.dist[m])),
                     "kmh_total_km_over_hours": S.avg_speed(t, m),
                     "mean_expected_congestion": float(np.average(ec[m], weights=S.dist[m])),
                     "p_low": pc["low"], "p_medium": pc["medium"], "p_high": pc["high"]}
                rows.append(r)
                for kind in ("kmh_length_weighted_mean", "kmh_total_km_over_hours"):
                    sp.setdefault((mname, kind), {}).setdefault(dname, {})[b] = r[kind]
    # all-day weekday vs weekend (Fig 1-60 is a whole-day bus average): hourly windows 07:00-21:00
    allday = {}
    for dname, day in DAYS.items():
        hrs = []
        for h in range(7, 21):
            pc = UP.p_congestion(P, UP.run_band_weights(f"{h:02d}:00", f"{h + 1:02d}:00", "smooth"), day, "term", "clear")
            hrs.append(S.avg_speed(S.expected_time(P, pc), masks["citywide"]))
        allday[dname] = {"mean_of_hourly_kmh": float(np.mean(hrs)), "hourly_kmh": [round(x, 2) for x in hrs]}
    return rows, sp, allday, P


def jica2021_side(P):
    """Section-12 style check, recomputed with the current default parameters: model speed on the three JICA2020
    corridor routes (fixed) at 15:00-17:00 weekday vs the published JICA2021 central-corridor runs; plus the
    off-peak / peak ratio on the same model routes vs the published JICA2021 / JICA2020 ratio (different corridors)."""
    import places as PL
    from graph import Graph
    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    S, R = UP.Streets(g, PL.load(DATA)), UP.Corridors(g)
    lt = S.level_times(P)

    def speed(st, en, keys=None):
        pc = UP.p_congestion(P, UP.run_band_weights(st, en, "smooth"), "workday", "term", "clear")
        keys = keys or list(R.routes)
        mins = sum(float(np.dot([pc[l] for l in UP.LEVEL], lt[:, R.routes[k]].sum(axis=1))) for k in keys)
        return sum(R.km[k] for k in keys) / mins * 60

    central = [(km, mn) for i, (km, mn) in enumerate(UP.JICA2021_OFFPEAK) if i not in (4, 5)]
    pub_off = sum(km for km, _ in central) / sum(mn for _, mn in central) * 60
    runs = [km / mn * 60 for km, mn in central]
    # published JICA2020 peak runs: total published km / total minutes (REAL)
    km20 = mins20 = 0.0
    for corr, km, _, out, home in UP.JICA2020:
        for st, en, v in (out, home):
            km20 += km
            mins20 += km / v * 60
    pub_peak = km20 / mins20 * 60
    model_runs = R.speeds(S, P, lt=lt)
    model_peak = sum(R.km[(r["corridor"], r["dir"])] for r in R.runs) / \
        sum(R.km[(r["corridor"], r["dir"])] / v * 60 for r, v in zip(R.runs, model_runs)) * 60
    m15 = speed("15:00", "17:00")
    m_mid = speed("12:30", "14:30")
    m_morn = speed("07:30", "09:30")
    return {"published_jica2021_central_kmh": pub_off, "published_jica2021_runs_kmh": [round(x, 1) for x in runs],
            "model_15_17_on_jica2020_routes_kmh": m15,
            "model_12_30_14_30_on_jica2020_routes_kmh": m_mid, "model_07_30_09_30_on_jica2020_routes_kmh": m_morn,
            "model_minus_published_pct": (m15 / pub_off - 1) * 100,
            "inside_published_run_range": min(runs) <= m15 <= max(runs),
            "published_jica2020_peak_runs_kmh": pub_peak, "model_jica2020_peak_runs_kmh": model_peak,
            "published_offpeak_over_peak": pub_off / pub_peak, "model_offpeak_over_peak": m15 / model_peak,
            "note": "JICA2021 corridors are not placed on the graph: the model is driven on the JICA2020 corridor routes "
                    "(as in section 12). Published ratio mixes different corridors and years (2021 vs 2019/2020)."}


def main():
    if os.path.exists(OUT_JSON) or os.path.exists(OUT_CSV):
        print(f"{OUT_JSON} / {OUT_CSV} exist; not overwritten")
        return 0
    rows, sp, allday, P = model_side()
    pub = {"citywide": ratios(FIG163["citywide"]), "central": ratios(FIG163["central"])}
    comp = []
    for area in ("citywide", "central"):
        for kind in ("kmh_length_weighted_mean", "kmh_total_km_over_hours"):
            mr = ratios(sp[(area, kind)])
            for name, pv in pub[area].items():
                comp.append({"area": area, "model_average": kind, "ratio": name, "published_image_derived": pv,
                             "model": mr[name], "gap_model_minus_published": mr[name] - pv,
                             "gap_pct": (mr[name] / pv - 1) * 100})
    wdwe = {"published_REAL_fig1_60": BUS_2018["weekend"] / BUS_2018["weekday"],
            "model_allday_07_21": allday["weekend"]["mean_of_hourly_kmh"] / allday["weekday"]["mean_of_hourly_kmh"],
            "model_mean_of_3_windows": float(np.mean([sp[("citywide", "kmh_total_km_over_hours")]["weekend"][b]
                                                      for b in WINDOWS]) /
                                             np.mean([sp[("citywide", "kmh_total_km_over_hours")]["weekday"][b]
                                                      for b in WINDOWS]))}
    counts = {j: {"midday/morning": v[1] / v[0], "evening/morning": v[2] / v[0]} for j, v in COUNTS_2017.items()}
    counts["mean"] = {k: float(np.mean([counts[j][k] for j in COUNTS_2017])) for k in ("midday/morning", "evening/morning")}
    peace = {(r["day"], r["window"]): r for r in rows if r["streets"].startswith("Peace")}
    j21 = jica2021_side(P)
    res = {"note": "MODEL ratios vs UNESCAP SUTI 2021 (source SUTI2021): Fig 1-60 and Table 1-16 REAL; Fig 1-63 values "
                   "IMAGE-DERIVED (APPROXIMATE). Published speeds are BUS speeds incl. stops (method not stated); only "
                   "ratios are compared. Nothing fitted. ANALYSIS.md 14.9.",
           "model_params": {"file": "results/published_calibration.json", "m": P["m"], "profile": P.get("profile")},
           "fig1_63_ratio_comparison": comp, "weekend_over_weekday_allday": wdwe, "allday_hourly": allday,
           "table1_16_count_ratios_REAL": counts,
           "model_peace_ave_by_window": {f"{d} {b}": {"kmh": r["kmh_total_km_over_hours"],
                                                       "E_c": r["mean_expected_congestion"], "p_high": r["p_high"]}
                                         for (d, b), r in peace.items()},
           "jica2021_offpeak": j21}
    os.makedirs(RES, exist_ok=True)
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    report(rows, comp, wdwe, counts, peace, j21)
    print(f"wrote {os.path.relpath(OUT_JSON, HERE)}, {os.path.relpath(OUT_CSV, HERE)}")
    return 0


def report(rows, comp, wdwe, counts, peace, j21):
    print("MODEL speeds (km/h; length-weighted mean | total km / hours), v2 default parameters, data_ub_full:")
    for r in rows:
        print(f"  {r['streets'][:26]:26} {r['day']:7} {r['window']:7} {r['kmh_length_weighted_mean']:5.1f} | "
              f"{r['kmh_total_km_over_hours']:5.1f}   E[c] {r['mean_expected_congestion']:.2f}  P(high) {r['p_high']:.2f}")
    print("\nRatios: published (Fig 1-63, IMAGE-DERIVED, APPROXIMATE) vs MODEL:")
    for c in comp:
        print(f"  {c['area']:8} {c['model_average'][:12]:12} {c['ratio']:28} pub {c['published_image_derived']:.2f}  "
              f"model {c['model']:.2f}  gap {c['gap_model_minus_published']:+.2f} ({c['gap_pct']:+.0f}%)")
    print(f"\nWeekend / weekday all day: REAL Fig 1-60 {wdwe['published_REAL_fig1_60']:.2f}; model 07-21 h "
          f"{wdwe['model_allday_07_21']:.2f}; model mean of 3 windows {wdwe['model_mean_of_3_windows']:.2f}")
    print(f"Table 1-16 (REAL) volumes: midday/morning {counts['mean']['midday/morning']:.3f}, evening/morning "
          f"{counts['mean']['evening/morning']:.3f}")
    print("MODEL Peace Ave within 3 km: " + "; ".join(f"{d} {b} {r['kmh_total_km_over_hours']:.1f} km/h E[c] "
                                                      f"{r['mean_expected_congestion']:.2f}" for (d, b), r in peace.items()))
    print(f"\nJICA2021 (REAL) central 15-17 h {j21['published_jica2021_central_kmh']:.1f} km/h (runs "
          f"{min(j21['published_jica2021_runs_kmh'])}-{max(j21['published_jica2021_runs_kmh'])}); MODEL on JICA2020 routes "
          f"15-17 h {j21['model_15_17_on_jica2020_routes_kmh']:.1f} ({j21['model_minus_published_pct']:+.0f}%), "
          f"12:30-14:30 {j21['model_12_30_14_30_on_jica2020_routes_kmh']:.1f}, 07:30-09:30 "
          f"{j21['model_07_30_09_30_on_jica2020_routes_kmh']:.1f}")
    print(f"  off-peak / peak: published (JICA2021 / JICA2020 runs) {j21['published_offpeak_over_peak']:.2f}; "
          f"model (same routes) {j21['model_offpeak_over_peak']:.2f}")


if __name__ == "__main__":
    sys.exit(main())
