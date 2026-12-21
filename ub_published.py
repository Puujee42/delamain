"""ub_published.py - calibrate the traffic model to PUBLISHED Ulaanbaatar speed data.

Until now every traffic number was assumed. This module fits the model's few free numbers to
speeds that were measured and published (sources in SOURCES, with links), and checks the
result on published figures that were NOT used for the fit.

    python3 ub_published.py                 # fit, print before/after and the held-out checks
    python3 ub_published.py --data data_ub_full --out results/published_fit.csv

What is fitted (everything else stays as in the Week XVI model):
  a          speed = limit * (1 - a*c). Week XVI used a = 0.7, so a street never fell below
             33.5 % of its limit; the published peak speeds (5-9 km/h on 60 km/h roads) need
             a lower floor. C_MAX stays 0.95.
  b_center   extra base congestion near the centre (full within 2 km of Sukhbaatar Square,
             fading to 0 at 5 km). The 2026 study finds congestion rises with closeness to
             the centre (r = 0.52).
  b_market   extra base congestion on main roads within 300 m of a market or mall (the GPS
             study's "category 1": roads near the biggest markets and shopping centres).
  m[t, d]    mean traffic demand (0 = low, 1 = medium, 2 = high) for each time band t and day
             type d. The demand distribution is a discretised bell around m (sigma 0.5), then
             P(C | R, W) is the Week XVI table (assumed).

Time bands (finer than Week XVI, because the sources show midday is congested and night is
not, while Week XVI put both in "off_peak"):
  night 22:00-06:00, morning 07:30-10:00, midday 10:00-17:00, evening 17:00-20:30;
  06:00-07:30 and 20:30-22:00 are shoulders: halfway between the neighbouring bands.

Targets (FIT): the 2013 GPS study's average speeds, November, weekday and weekend, road
categories 1, 4, 5, 6 x morning / afternoon / evening / night (32 numbers), multiplied by one
level factor that brings 2013 down to the 2019-2021 city figures (peak 8.9 km/h, average
13 km/h). The study's categories 2 and 3 (ger-district roads) are left out: the graph has no
land-use data to find those roads. Its December column (1 weekday) is left out too.

Held out (CHECK only, never fitted):
  - ADB / Ministry of Roads: central Peace Avenue, peak: 5-8 km/h;
  - 2026 congestion study (published findings): worst hour 18:00, weekdays more congested
    than weekends, the centre more congested than further out;
  - Week XVI's own behaviour for comparison (before).
Disagreeing source, reported, not used: UNESCAP 2024 slides say central speed rose from 10
to 25 km/h after the traffic-control system (no date or method given).

Honest limits: the sources are few, old (2013 GPS, 3 cars, one day per condition) and use
different definitions. The fit makes the model agree with published averages; it does not
make single trips exact. Mapping the GPS road categories to OSM road types is approximate.
"""
import argparse
import csv
import datetime as dt
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import calendar_ub as cal  # noqa: E402
import places as PL  # noqa: E402
import traffic_bn as BN  # noqa: E402
from graph import SIGNAL_CONGESTION_FACTOR, SIGNAL_DELAY_MIN, Graph, haversine_km  # noqa: E402
from traffic import C_MAX, C_MIN, LEVEL, ROAD_CLASS_K, SHIFT, WEATHER, normalize, road_class  # noqa: E402

PARAMS_FILE = os.path.join(HERE, "results", "published_calibration.json")
CENTER = (47.9188, 106.9176)  # Sukhbaatar Square
CENTER_FULL_KM, CENTER_ZERO_KM = 2.0, 5.0
MARKET_M = 300
BANDS = ["night", "morning", "midday", "evening"]
DAYS = ["workday", "weekend_holiday"]
MAIN_HIGHWAYS = {"trunk", "primary", "secondary", "tertiary"}

SOURCES = [
    {"id": "GPS2013", "year": 2013, "kind": "measured (GPS, 3 cars, 3 routes)",
     "cite": "Badarch B., Ganbold Ts., Omoontsoo G., Gunsentsoodol A. Research on Automobile Average "
             "Speed Running on Roads in Ulaanbaatar. Proc. EASTS Vol.9, 2013 (MUST)",
     "url": "https://easts.info/on-line/proceedings/vol9/PDF/P143.pdf", "use": "fit: shape"},
    {"id": "UB2021", "year": 2021, "kind": "municipal figures (method not stated)",
     "cite": "UB Governor at a Government session, iKon.mn 2021-05-19: average 13 km/h, peak 8.9 km/h",
     "url": "https://ikon.mn/n/282s", "use": "fit: level"},
    {"id": "WB2019", "year": 2019, "kind": "World Bank project document",
     "cite": "World Bank, Ulaanbaatar Sustainable Urban Transport Project (P174007): arterial roads "
             "about 13 km/h, about 9 km/h at peak (2019)",
     "url": "https://documents1.worldbank.org/curated/en/708891618997774951/pdf/Project-Information-"
            "Document-Ulaanbaatar-Sustainable-Urban-Transport-Project-P174007.pdf",
     "use": "agrees with UB2021 (probably the same underlying figures): not counted as a check"},
    {"id": "ADB", "year": 2010, "kind": "ADB / Ministry of Roads and Transportation",
     "cite": "ADB RRP MON 39256 and the Ministry's UNESCAP slides: central Peace Avenue 5-8 km/h at peak",
     "url": "https://www.adb.org/sites/default/files/linked-documents/39256-023-mon-ssa.pdf",
     "use": "held-out check"},
    {"id": "ISDE2026", "year": 2026, "kind": "study of 170 km of central main roads "
                                              "(built from Google's typical-traffic layer)",
     "cite": "Ganbaatar U. Spatio-temporal analysis of traffic congestion in Ulaanbaatar city, "
             "ISDE 2026: worst hour 18:00 (score 2.02), lowest 06:00, weekday 1.68 vs weekend 1.61, "
             "congestion vs closeness to centre r = 0.52",
     "url": "https://digitalearth-isde.org/uploadfile/2026/0917/20260917120645848.pdf",
     "use": "held-out check (published findings only)"},
    {"id": "JICA2020", "year": 2020, "kind": "measured (GPS car runs, 3 corridors x 2 peaks x 2 directions x 2 seasons)",
     "cite": "JICA Study Team, Basic study on strengthening Ulaanbaatar's road transport infrastructure, final report "
             "(Mongolian, 2022), Table 3.13: GPS travel speeds of the Air Pollution Reduction Project phase 3, "
             "2019-12-05 and 2020-09-17 (weekdays), runs from 07:00 and 17:00",
     "url": "https://openjicareport.jica.go.jp/pdf/12367595.pdf", "use": "fit (v2) + leave-one-corridor-out test"},
    {"id": "JICA2021", "year": 2021, "kind": "measured (video car, 7 corridors, 15:00-17:00)",
     "cite": "Same JICA report, Table 3.15: off-peak travel speeds on 7 main corridors, both directions",
     "url": "https://openjicareport.jica.go.jp/pdf/12367595.pdf", "use": "held-out check"},
    {"id": "ESCAP2024", "year": 2024, "kind": "presentation slides (no method)",
     "cite": "UB City ITS improvement proposal, UNESCAP 2024: central speed 10 -> 25 km/h after ITS",
     "url": "https://www.unescap.org/sites/default/d8files/event-documents/Session4_TserendolgorGanchimeg.pdf",
     "use": "disagrees; reported, not used"},
    {"id": "SUTI2021", "year": 2021,
     "kind": "BUS speeds incl. stops (Public Transport Department / AIRI, method not stated) + junction counts",
     "cite": "UNESCAP, Sustainable Urban Transport Index (SUTI) Mobility Assessment Report, Ulaanbaatar (2021): "
             "Fig 1-60 average bus speed 2018, 11.35 km/h weekdays vs 15.66 weekends; Table 1-16 Traffic Control "
             "Center 2017 vehicles/hour at 6 Enkhtaivan Ave junctions (heading 'Estimated', text says observed; "
             "midday as high as the peaks, VCR 2.2-3.5); Fig 1-63 October 2019 bus speed maps in km/h classes "
             "(middle maps captioned 5:30-7:30 PM but titled 12:30-14:30: read as midday). Bus speed is not car "
             "speed; Fig 1-63 values used here are approximate, read from the image",
     "url": "https://www.unescap.org/sites/default/d8files/knowledge-products/"
            "SUTIMobilityAssessmentReport_Ulaanbaatar.pdf",
     "use": "held-out check only (ratios, never fitted): suti_check.py, ANALYSIS.md 14.9"},
    # ---- added 2026-12-20 (ANALYSIS.md 14.10): held-out checks only; none is street-level car speed ----
    {"id": "UNCRD2018", "year": 2018,
     "kind": "presentation chart: hourly BUS speed 06:00-23:00 (speed source and method not stated)",
     "cite": "UNCRD 11th Regional EST Forum in Asia, 5 Oct 2018, presentation (Ulaanbaatar): hourly bus speed; values "
             "as extracted (weekday / weekend series MERGED in the extracted text): 31.0, 14.6, 10.9, 11.0, 11.2, 11.4, "
             "11.1, 11.0, 11.1, 11.0, 11.0, 11.0, 11.2, 11.8, 13.4, 17.4, 29.6, 31.5. UNCONFIRMED: the PDF could not "
             "be downloaded here (HTTP 403), so which series these are was not checked. Bus speed is not car speed",
     "url": "https://uncrd.un.org/sites/uncrd.un.org/files/11th-est_ams3-p3.pdf",
     "use": "held-out check only (hourly shape, UNCONFIRMED series): profile_check.py, ANALYSIS.md 14.10"},
    {"id": "GOGO2026", "year": 2026,
     "kind": "news report quoting the city governor's office (method not stated)",
     "cite": "gogo.mn, 30 Jan 2026: peak congestion lasts until 10:30-11:30, 13:30-14:30 and 20:30-21:30; "
             "590-610 thousand vehicles per day (UTV: about 620,000). From a search snippet: the page body was "
             "not read",
     "url": "gogo.mn (article of 2026-01-30; exact URL not recorded)",
     "use": "held-out check only (timing of congestion): profile_check.py, ANALYSIS.md 14.10"},
    {"id": "CITY2021", "year": 2021,
     "kind": "city-level speeds (method not stated)",
     "cite": "2021 city study: average 13 km/h, peak 8-9 km/h (as summarised by the user; same figures as UB2021)",
     "url": "not recorded",
     "use": "same figures as UB2021, a FIT source (level): NOT a held-out check; profile_check.py reports it as "
            "circular, ANALYSIS.md 14.10"},
    {"id": "CITY2022", "year": 2022,
     "kind": "city-level rush-hour speeds (method not stated)",
     "cite": "8.9-10.8 km/h in rush hours (2020 / 2022 figures, as summarised by the user)",
     "url": "not recorded",
     "use": "held-out check only (level): profile_check.py, ANALYSIS.md 14.10"},
    {"id": "AIRI2024", "year": 2024,
     "kind": "presentation slide (AIRI, method not stated)",
     "cite": "AIRI slide, Nov 2024: average speed 12 km/h (as summarised by the user)",
     "url": "not recorded",
     "use": "held-out check only (level): profile_check.py, ANALYSIS.md 14.10"},
    {"id": "JICA2012", "year": 2012,
     "kind": "measured travel time survey (3 runs per period x 2 routes, checkpoint clock times; vehicle type not "
             "stated)",
     "cite": "JICA / CTI Engineering International et al., Preparatory survey for the Ajilchin flyover construction "
             "project in Ulaanbaatar (2013), annex 'Final report for Traffic Count Survey' (MCPC) 1.3 Travel Time "
             "Survey: Route-1 6.72 / 6.57 km, Route-2 5.37 / 5.77 km between the Ikh Toiruu / Narni St (IS-2) and "
             "Ajilchin St / Chinggis Ave (IS-1) junctions, 2012-05-14 (R-1) and 2012-05-07 (R-2), Mondays; sheets "
             "AN-176..AN-199. 'Morning' runs were 09:17-11:54, so they miss the 07:30-09:30 peak",
     "url": "https://openjicareport.jica.go.jp/pdf/1000011319_01.pdf",
     "use": "held-out check only (ratios, 2012: not speeds): jica2012.py, ANALYSIS.md 14.10"},
    {"id": "JICA2021R3", "year": 2021,
     "kind": "measured (video car, one run per direction, weekday 15:00-17:00); route placed from the report's map "
             "(APPROXIMATE)",
     "cite": "Same JICA report as JICA2020 (English final report 'Data Collection Study on Transportation "
             "Infrastructure Development in Ulaanbaatar'), Table 3.14 map + Table 3.15, Route-3: 12.4 km, East->North "
             "21 min (36.3 km/h), North->East 20 min (37.2 km/h), off-peak. Placed on Наадамчдын зам (the airport "
             "road, from Chinggis Ave) + Сонсголонгийн зам to Peace Ave west (routed 13.0 / 12.9 km); not an eastern "
             "bypass as earlier sections said",
     "url": "https://openjicareport.jica.go.jp/pdf/12367587.pdf",
     "use": "held-out check only (outer road, off-peak): coverage.py, ANALYSIS.md 14.14"},
    {"id": "MONGOLTV2024", "year": 2024,
     "kind": "news report (method not stated): car travel TIME and distance, no measured speed",
     "cite": "Mongol TV, 2024-09-02 (first school day): Nisekh -> 120 мянгат traffic light, about 12 km; 30-40 min "
             "without congestion; 2-3 hours once the morning jam starts (from 07:00). Speeds derived here: 18-24 km/h "
             "free, 4-6 km/h jam",
     "url": "https://mongoltv.mn/post/159489",
     "use": "held-out check only (outer road, morning, REAL-approximate): coverage.py, ANALYSIS.md 14.14"},
]

# GPS2013 Table 3: November weekday, November weekend (km/h); morning 7:30-9:30,
# afternoon 12:30-14:30, evening 18:00-20:00, night 22:00-24:00.
GPS2013 = {
    1: {"morning": (34.1, 29.0), "midday": (11.4, 7.2), "evening": (9.1, 15.8), "night": (22.5, 33.0)},
    4: {"morning": (17.6, 26.7), "midday": (18.5, 16.8), "evening": (12.7, 14.7), "night": (24.4, 27.0)},
    5: {"morning": (17.1, 30.6), "midday": (20.0, 20.2), "evening": (11.8, 11.5), "night": (24.7, 25.4)},
    6: {"morning": (57.0, 45.3), "midday": (35.9, 19.4), "evening": (9.4, 15.0), "night": (55.8, 49.9)},
}
UB2021_PEAK, UB2021_AVG = 8.9, 13.0

# JICA2020 (Table 3.13): corridor, published km, season, (start, end, km/h) outward = start -> end of the
# corridor (outer end -> centre), then (start, end, km/h) homeward. Summer = 2020-09-17, winter = 2019-12-05
# (both Thursdays; the table gives one run per season, the weekday ones are assumed).
JICA2020 = [
    (1, 15.9, "summer", ("07:00", "08:34", 11.4), ("08:34", "09:43", 14.0)),
    (1, 15.9, "summer", ("17:00", "18:07", 14.9), ("18:07", "19:20", 12.5)),
    (1, 15.9, "winter", ("07:00", "08:26", 10.9), ("08:35", "09:29", 15.6)),
    (1, 15.9, "winter", ("17:00", "18:47", 9.8), ("19:00", "20:05", 13.4)),
    (2, 15.2, "summer", ("07:00", "08:07", 15.5), ("08:07", "09:12", 12.9)),
    (2, 15.2, "summer", ("17:00", "18:35", 9.7), ("18:35", "19:54", 11.1)),
    (2, 15.2, "winter", ("07:00", "07:45", 18.4), ("07:47", "08:48", 14.5)),
    (2, 15.2, "winter", ("17:00", "18:25", 10.7), ("18:25", "19:37", 11.8)),
    (3, 15.5, "summer", ("07:00", "08:25", 13.2), ("08:25", "10:00", 11.0)),
    (3, 15.5, "summer", ("17:00", "19:39", 8.9), ("19:39", "20:58", 13.9)),
    (3, 15.5, "winter", ("07:00", "08:03", 14.2), ("08:03", "09:25", 11.5)),
    (3, 15.5, "winter", ("17:00", "19:49", 7.2), ("19:49", "21:05", 12.2)),
]
JICA2020_DATE = {"summer": "2020-09-17", "winter": "2019-12-05"}
# Corridor shapes traced from the report's map (Table 3.12) and placed on the OSM graph; one map scale makes
# all three routed lengths come within 12 % of the published ones (13.7-15.3 km vs 15.2-15.9 km; all a little
# shorter). Approximate: the map is schematic.
# Corridor 2's last leg is placed on Narny road (length 14.3 km vs 15.2 published); routing it on Peace
# Avenue instead (16.8 km) is the alternative reading of the map: see ANALYSIS.md section 12.
JICA2020_CORRIDORS = {
    1: [(47.94876, 106.84437), (47.94400, 106.85432), (47.93947, 106.84963), (47.93690, 106.84295),
        (47.91220, 106.84421), (47.91512, 106.87643), (47.91950, 106.87618), (47.91875, 106.91161),
        (47.92414, 106.91467), (47.93067, 106.90492)],
    2: [(47.95171, 106.91445), (47.94194, 106.93220), (47.93457, 106.93225), (47.92748, 106.94099),
        (47.92685, 106.94236), (47.92384, 106.96398), (47.92309, 106.98564), (47.91850, 106.98433),
        (47.91268, 106.98930), (47.91236, 106.98347), (47.91243, 106.92985)],
    3: [(47.89597, 106.88425), (47.89714, 106.88768), (47.90453, 106.91056), (47.91680, 106.91435),
        (47.92116, 106.91865), (47.92293, 106.92861), (47.92325, 106.92953), (47.92510, 106.93530),
        (47.92386, 106.93891), (47.92157, 106.95015), (47.92536, 106.94570), (47.92357, 106.95061),
        (47.91903, 106.95223), (47.91680, 106.91435)],
}
# JICA2020 slow sections on a NAMED street (Figures 3.45-3.46, corridor 1, summer 2020-09-17): the report
# names Dilav Khutagt Jamsranjav street (with Peace Avenue at Sukhbaatar Square) as congested all day.
# (street, direction, run start, run end, km/h, published km). A held-out CHECK: fitting it (sigma 0.25)
# made the leave-one-corridor-out error worse, so v2 does not use it (use_segments=False).
# (street, direction, lon range, corridor, run start, run end, km/h, published km, role)
JICA2020_SEGMENTS = [
    ("Dilav Khutagt Jamsranjav street", "east", (106.80, 107.0), 1, "07:00", "08:34", 8.8, 2.8, "check"),
    ("Dilav Khutagt Jamsranjav street", "east", (106.80, 107.0), 1, "17:00", "18:07", 7.6, 2.8, "check"),
    ("Dilav Khutagt Jamsranjav street", "west", (106.80, 107.0), 1, "18:07", "19:20", 8.7, 3.2, "check"),
    # Peace Avenue westbound into Sukhbaatar Square (Figures 3.45 / 3.46 top, arriving runs of corridor 2)
    ("Peace Avenue", "west", (106.917, 106.960), 2, "07:00", "08:07", 6.2, 3.2, "check"),
    ("Peace Avenue", "west", (106.917, 106.960), 2, "17:00", "18:35", 5.8, 3.2, "check"),
]
# JICA2021 (Table 3.15), weekday 15:00-17:00, 7 corridors x 2 directions (km, minutes). Corridor 3 is the
# eastern bypass (36-37 km/h); the other six run through the centre (Peace Ave, Chinggis Ave).
# Correction (ANALYSIS.md 14.14): the report's map puts Route-3 in the SOUTH-WEST (Наадамчдын зам + Сонсголонгийн
# зам, the airport road), not an eastern bypass; it is still not a central corridor, so the exclusion below stands.
JICA2021_OFFPEAK = [(9.8, 48), (9.8, 40), (7.8, 28), (7.8, 52), (12.4, 21), (12.4, 20), (14.1, 61), (14.1, 62),
                    (13.5, 56), (13.5, 35), (8.3, 31), (8.3, 33), (10.9, 48), (10.9, 33)]


def level_factor():
    """2013 -> 2019-2021: the mean of two ratios, each from a city figure and the matching
    GPS2013 weekday numbers on ordinary main roads (categories 1, 4, 5)."""
    cats = (1, 4, 5)
    peak13 = np.mean([GPS2013[c]["evening"][0] for c in cats])
    day13 = np.mean([GPS2013[c][b][0] for c in cats for b in ("morning", "midday", "evening")])
    return round(float(np.mean([UB2021_PEAK / peak13, UB2021_AVG / day13])), 3)


def targets():
    f = level_factor()
    out = []
    for cat, by in GPS2013.items():
        for band, (wd, we) in by.items():
            out.append({"cat": cat, "band": band, "day": "workday", "kmh": round(wd * f, 2), "gps2013": wd})
            out.append({"cat": cat, "band": band, "day": "weekend_holiday", "kmh": round(we * f, 2), "gps2013": we})
    return out


# ----------------------------- time bands -----------------------------
# v2 daily profile: linear between anchors taken from published statements, not fitted:
# morning peak from 07:00 to 09:30 (JICA 2022 report), worst hour 18:00 and peak period to 19:00 (ISDE2026);
# night anchors keep the GPS2013 night window (22:00-24:00) night.
PROFILE_ANCHORS = [(5 * 60, "night"), (7 * 60, "morning"), (9 * 60 + 30, "morning"), (10 * 60 + 30, "midday"),
                   (16 * 60 + 30, "midday"), (17 * 60 + 30, "evening"), (19 * 60, "evening"), (21 * 60 + 30, "night")]
# GPS2013 measurement windows (the paper): morning 7:30-9:30, afternoon 12:30-14:30, evening 18:00-20:00, night 22:00-24:00
GPS_WINDOWS = {"morning": ("07:30", "09:30"), "midday": ("12:30", "14:30"), "evening": ("18:00", "20:00"),
               "night": ("22:00", "24:00")}


def _smooth_weights(m):
    pts = PROFILE_ANCHORS
    if m < pts[0][0] or m >= pts[-1][0]:
        return {"night": 1.0}
    for (a, ba), (b, bb) in zip(pts, pts[1:]):
        if a <= m < b:
            u = (m - a) / (b - a)
            if ba == bb:
                return {ba: 1.0}
            return {ba: 1 - u, bb: u}
    return {"night": 1.0}


def band_weights(t, profile="flat"):
    """Clock time -> {band: weight}. profile "flat" (v1): hard bands, shoulders mix the neighbouring
    bands half and half. profile "smooth" (v2): linear ramps between PROFILE_ANCHORS."""
    m = t.hour * 60 + t.minute
    if profile == "smooth":
        return _smooth_weights(m)
    if m >= 22 * 60 or m < 6 * 60:
        return {"night": 1.0}
    if m < 7 * 60 + 30:
        return {"night": 0.5, "morning": 0.5}
    if m < 10 * 60:
        return {"morning": 1.0}
    if m < 17 * 60:
        return {"midday": 1.0}
    if m < 20 * 60 + 30:
        return {"evening": 1.0}
    return {"evening": 0.5, "night": 0.5}


# ----------------------------- parameters -----------------------------
def default_params():
    """Week XVI-like start: a = 0.7, no boosts, demand as in Week XVI's workday rows."""
    m = {f"{b}|{d}": v for b, d, v in [
        ("night", "workday", 0.1), ("morning", "workday", 1.05), ("midday", "workday", 0.1), ("evening", "workday", 1.6),
        ("night", "weekend_holiday", 0.1), ("morning", "weekend_holiday", 0.3), ("midday", "weekend_holiday", 0.3),
        ("evening", "weekend_holiday", 0.6)]}
    return {"a": 0.7, "b_center": 0.0, "b_market": 0.0, "m": m, "school_break_shift": -0.2, "fitted": False}


def save_params(p, path=PARAMS_FILE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)


def load_params(path=PARAMS_FILE):
    if not os.path.exists(path):
        raise FileNotFoundError(f"{path} not found: run  python3 ub_published.py  first")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def demand_dist(mean, sigma=0.5):
    w = np.exp(-((np.arange(3) - min(max(mean, 0.0), 2.0)) ** 2) / (2 * sigma ** 2))
    return w / w.sum()


def p_congestion(params, band_w, day, school, weather, cpd_cong=None):
    """P(C) for a mix of time bands. Demand mean per band from params; school break on a
    workday lowers morning / midday demand by school_break_shift (ASSUMED, as in Week XVI)."""
    cpd = cpd_cong or BN.PRIOR_CPD_CONG
    w = normalize(weather or "clear", WEATHER)
    pc = np.zeros(3)
    for band, wt in band_w.items():
        m = params["m"][f"{band}|{day}"]
        if school == "break" and day == "workday" and band in ("morning", "midday"):
            m += params.get("school_break_shift", 0.0)
        pr = demand_dist(m)
        for i, r in enumerate(BN.DEMAND):
            pc += wt * pr[i] * np.array(cpd[(r, w)])
    return {l: float(pc[i]) for i, l in enumerate(LEVEL)}


# ----------------------------- the street table -----------------------------
class Streets:
    """Arrays over the graph's edges (vectorised times) plus category masks."""

    def __init__(self, g, places):
        E = g.edges
        self.g = g
        self.dist = np.array([e["distance_km"] for e in E])
        self.limit = np.array([e["speed_kmh"] for e in E], dtype=float)
        self.base = np.array([e.get("base_congestion", e["congestion"]) for e in E])
        self.k = np.array([ROAD_CLASS_K[road_class(e["speed_kmh"], e.get("highway"))] for e in E])
        self.sig = np.array([float(e.get("signals", 0) or 0) for e in E])
        hw = [(e.get("highway") or "").replace("_link", "") for e in E]
        mid = [self._mid(e) for e in E]
        dcen = np.array([haversine_km(la, lo, *CENTER) for la, lo in mid])
        self.center_w = np.clip((CENTER_ZERO_KM - dcen) / (CENTER_ZERO_KM - CENTER_FULL_KM), 0, 1)
        self.dcen = dcen
        main = np.array([h in MAIN_HIGHWAYS for h in hw])
        mk = [(float(r["lat"]), float(r["lon"])) for r in places if r["type"] in ("market", "mall")]
        near = np.zeros(len(E), bool)
        if mk:
            mla, mlo = np.radians([p[0] for p in mk]), np.radians([p[1] for p in mk])
            for i, (la, lo) in enumerate(mid):
                if main[i]:
                    la_, lo_ = math.radians(la), math.radians(lo)
                    d = 6371000 * np.sqrt(((mlo - lo_) * math.cos(la_)) ** 2 + (mla - la_) ** 2)
                    near[i] = d.min() <= MARKET_M
        self.market = near
        trunk = np.array([h == "trunk" for h in hw]) | (self.limit >= 70)
        self.cat = {1: main & near,
                    6: main & ~near & trunk,
                    4: main & ~near & ~trunk & np.array([h == "primary" for h in hw]),
                    5: main & ~near & ~trunk & np.array([h in ("secondary", "tertiary") for h in hw])}
        self.peace_central = np.array([e["road"] == "Peace Avenue" for e in E]) & (dcen <= 2.0)
        self.group = np.zeros(len(E), int)          # GPS2013 road category of each edge (0 = none)
        for c, mask in self.cat.items():
            self.group[mask] = c

    def _mid(self, e):
        _, la, lo = self.g.nodes[e["src"]]
        _, lb, lob = self.g.nodes[e["dst"]]
        return (la + lb) / 2, (lo + lob) / 2

    def edge_params(self, params):
        """(base congestion, sensitivity k) per edge. v2 parameters: kappa[cat] multiplies the assumed k of
        that road category's edges, beta[cat] adds to its base congestion; other edges keep the assumptions."""
        base = self.base + params["b_center"] * self.center_w + params.get("b_market", 0.0) * self.market
        k = self.k
        group = getattr(self, "group", None)
        if group is not None and (params.get("kappa") or params.get("beta")):
            kf, bo = np.ones(4 * 2), np.zeros(4 * 2)
            for c in GPS2013:
                kf[c] = params.get("kappa", {}).get(str(c), 1.0)
                bo[c] = params.get("beta", {}).get(str(c), 0.0)
            kf[0], bo[0] = 1.0, 0.0
            k = self.k * kf[group]
            base = base + bo[group]
        return base, k

    def level_times(self, params):
        """Edge time (minutes) at each congestion level: array (3, edges)."""
        a = params["a"]
        d0 = params.get("sig_delay", SIGNAL_DELAY_MIN)          # minutes per light at c = 0
        gam = params.get("sig_gamma", SIGNAL_CONGESTION_FACTOR)  # queues grow with congestion
        base, k = self.edge_params(params)
        out = np.empty((3, len(self.dist)))
        for i, l in enumerate(LEVEL):
            c = np.clip(base + k * SHIFT[l], C_MIN, C_MAX)
            out[i] = (self.dist / (self.limit * (1 - a * c)) * 60
                      + self.sig * d0 * (1 + gam * c))
        return out

    def expected_time(self, params, pc):
        """E[t] per edge (minutes) for P(C) = pc, with the fitted parameters."""
        lt = self.level_times(params)
        return sum(pc[l] * lt[i] for i, l in enumerate(LEVEL))

    def avg_speed(self, t, mask):
        """Length-weighted average speed (km/h) over the masked streets: total km / total hours."""
        return float(self.dist[mask].sum() / t[mask].sum() * 60) if mask.any() else float("nan")


# ----------------------------- fit -----------------------------
def model_speeds(S, params, weather="clear", school="term"):
    """{(cat, band, day): km/h} with the published-calibrated model."""
    out = {}
    for day in DAYS:
        for band in BANDS:
            t = S.expected_time(params, p_congestion(params, target_bands(band, params), day, school, weather))
            for cat, mask in S.cat.items():
                out[(cat, band, day)] = S.avg_speed(t, mask)
    return out


def target_bands(band, params):
    """Band weights of a GPS2013 cell: its measurement window under the parameters' time profile
    (flat profile: exactly the band)."""
    if params.get("profile") != "smooth":
        return {band: 1.0}
    return run_band_weights(*GPS_WINDOWS[band], profile="smooth")


XVI_BAND = {"night": "off_peak", "morning": "morning_peak", "midday": "off_peak", "evening": "evening_peak"}


def xvi_speeds(S, weather="clear", school="term"):
    """The unchanged Week XVI model on the same streets (the 'before' column)."""
    bn = BN.CalendarBN()
    p0 = {"a": 0.7, "b_center": 0.0, "b_market": 0.0}
    out = {}
    for day in DAYS:
        for band in BANDS:
            pc = bn.congestion_dist(weather, XVI_BAND[band], day, school)
            t = S.expected_time(p0, pc)
            for cat, mask in S.cat.items():
                out[(cat, band, day)] = S.avg_speed(t, mask)
    return out


def loss(S, params, tg):
    sp = model_speeds(S, params)
    return float(np.mean([(math.log(sp[(x["cat"], x["band"], x["day"])]) - math.log(x["kmh"])) ** 2 for x in tg]))


def fit(S, rounds=4, verbose=False, tg=None):
    """Coordinate descent on a grid (few parameters, smooth loss). tg: targets to fit
    (default: all)."""
    tg = tg or targets()
    p = default_params()
    grids = {"a": np.round(np.arange(0.60, 0.951, 0.025), 3),
             "b_center": np.round(np.arange(0.0, 0.501, 0.025), 3),
             "b_market": np.round(np.arange(0.0, 0.501, 0.025), 3)}
    mgrid = np.round(np.arange(0.0, 2.001, 0.1), 2)
    best = loss(S, p, tg)
    for r in range(rounds):
        for name, grid in grids.items():
            for v in grid:
                q = {**p, name: float(v)}
                lq = loss(S, q, tg)
                if lq < best - 1e-12:
                    best, p = lq, q
        for key in list(p["m"]):
            for v in mgrid:
                q = {**p, "m": {**p["m"], key: float(v)}}
                lq = loss(S, q, tg)
                if lq < best - 1e-12:
                    best, p = lq, q
        if verbose:
            print(f"  round {r + 1}: RMS log error {math.sqrt(best):.3f}")
    p["fitted"] = True
    p["rms_log_error"] = round(math.sqrt(best), 4)
    p["level_factor"] = level_factor()
    p["sources"] = [s["id"] for s in SOURCES if s["use"].startswith("fit")]
    return p


# ----------------------------- JICA corridor runs (v2) -----------------------------
def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def run_band_weights(start, end, profile="flat"):
    """Band weights averaged minute by minute over a run from start to end ("HH:MM")."""
    acc = {}
    a, b = _minutes(start), _minutes(end)
    for m in range(a, b):
        for band, w in band_weights(dt.time(m // 60 % 24, m % 60), profile).items():
            acc[band] = acc.get(band, 0.0) + w / (b - a)
    return acc


class Corridors:
    """The three JICA2020 corridors placed on the graph, and the 24 published runs on them.
    A run's model speed is its route length over the sum of its edges' expected times (the
    driver followed the corridor, so the route is fixed, not re-optimised)."""
    MAIN_PREF = 1.6   # routing: a non-main street counts 1.6x its length (survey cars kept to main roads)

    def __init__(self, g):
        import heapq
        self.g = g
        self.heapq = heapq
        self.adj = {}
        for i, e in enumerate(g.edges):
            self.adj.setdefault(e["src"], []).append(i)
        mainn = {e["src"] for e in g.edges if (e.get("highway") or "").replace("_link", "") in MAIN_HIGHWAYS}
        self.mainn = list(mainn)
        self.mla = np.array([g.nodes[n][1] for n in self.mainn])
        self.mlo = np.array([g.nodes[n][2] for n in self.mainn])
        self.routes, self.snap_km = {}, {}
        for c, pts in JICA2020_CORRIDORS.items():
            for d, seq in (("out", pts), ("home", pts[::-1])):
                self.routes[(c, d)] = self._route(seq)
            self.snap_km[c] = max(self._snap(la, lo)[1] for la, lo in pts)
        self.km = {k: float(sum(g.edges[i]["distance_km"] for i in r)) for k, r in self.routes.items()}
        self.runs = []
        for c, km, season, out, home in JICA2020:
            for d, (st, en, v) in (("out", out), ("home", home)):
                self.runs.append({"corridor": c, "season": season, "dir": d, "start": st, "end": en,
                                  "period": "morning" if _minutes(st) < 12 * 60 else "evening",
                                  "kmh": v, "published_km": km, "bands": run_band_weights(st, en),
                                  "bands_smooth": run_band_weights(st, en, "smooth"),
                                  "date": JICA2020_DATE[season]})
        for r in self.runs:
            ev = cal.evidence(dt.datetime.fromisoformat(r["date"] + " " + r["start"]))
            r["day"], r["school"] = ev["day"], ev["school"]
        self.segs = []
        for road, d, (lo0, lo1), corr, st, en, v, km, role in JICA2020_SEGMENTS:
            idx = [i for i, e in enumerate(g.edges) if e["road"] == road and
                   ((g.nodes[e["dst"]][2] > g.nodes[e["src"]][2]) == (d == "east")) and
                   lo0 <= (g.nodes[e["src"]][2] + g.nodes[e["dst"]][2]) / 2 <= lo1]
            if idx:
                ev = cal.evidence(dt.datetime.fromisoformat(JICA2020_DATE["summer"] + " " + st))
                self.segs.append({"road": road, "dir": d, "start": st, "end": en, "kmh": v, "idx": idx,
                                  "corridor": corr, "role": role,
                                  "km": float(sum(g.edges[i]["distance_km"] for i in idx)),
                                  "bands": run_band_weights(st, en), "bands_smooth": run_band_weights(st, en, "smooth"),
                                  "day": ev["day"], "school": ev["school"]})

    def seg_speeds(self, S, params, lt=None, weather="clear"):
        lt = S.level_times(params) if lt is None else lt
        key = "bands_smooth" if params.get("profile") == "smooth" else "bands"
        out = []
        for sg in self.segs:
            pc = p_congestion(params, sg[key], sg["day"], sg["school"], weather)
            mins = float(np.dot([pc[l] for l in LEVEL], lt[:, sg["idx"]].sum(axis=1)))
            out.append(sg["km"] / mins * 60)
        return out

    def ok(self):
        """True when the graph covers the corridors (waypoints snap within 0.5 km)."""
        return max(self.snap_km.values()) <= 0.5

    def _snap(self, la, lo):
        d = np.hypot((self.mla - la) * 111.2, (self.mlo - lo) * 111.2 * math.cos(math.radians(la)))
        i = int(d.argmin())
        return self.mainn[i], float(d[i])

    def _path(self, s, t):
        g, hq = self.g, self.heapq
        _, tla, tlo = g.nodes[t]
        pq, best, par = [(0.0, 0.0, s)], {s: 0.0}, {}
        while pq:
            _, c, u = hq.heappop(pq)
            if u == t:
                break
            if c > best[u]:
                continue
            for i in self.adj.get(u, []):
                e = g.edges[i]
                w = e["distance_km"] * (1.0 if (e.get("highway") or "").replace("_link", "") in MAIN_HIGHWAYS
                                        else self.MAIN_PREF)
                v, nc = e["dst"], c + w
                if nc < best.get(v, 1e18):
                    best[v], par[v] = nc, i
                    _, vla, vlo = g.nodes[v]
                    hq.heappush(pq, (nc + haversine_km(vla, vlo, tla, tlo), nc, v))
        if t not in par and s != t:
            return []
        out, v = [], t
        while v != s:
            i = par[v]
            out.append(i)
            v = g.edges[i]["src"]
        return out[::-1]

    def _route(self, pts):
        nodes = [self._snap(la, lo)[0] for la, lo in pts]
        E = []
        for a, b in zip(nodes, nodes[1:]):
            if a != b:
                E += self._path(a, b)
        stack = []   # drop immediate U-turns left by snapping
        for i in E:
            if stack:
                p = self.g.edges[stack[-1]]
                if p["src"] == self.g.edges[i]["dst"] and p["dst"] == self.g.edges[i]["src"]:
                    stack.pop()
                    continue
            stack.append(i)
        return stack

    def speeds(self, S, params, lt=None, weather="clear"):
        """Model speed (km/h) of every run, in self.runs order."""
        lt = S.level_times(params) if lt is None else lt
        sums = {k: lt[:, r].sum(axis=1) for k, r in self.routes.items()}
        out = []
        key = "bands_smooth" if params.get("profile") == "smooth" else "bands"
        for r in self.runs:
            pc = p_congestion(params, r[key], r["day"], r["school"], weather)
            mins = sum(pc[l] * sums[(r["corridor"], r["dir"])][i] for i, l in enumerate(LEVEL))
            out.append(self.km[(r["corridor"], r["dir"])] / mins * 60)
        return out


def xvi_run_speeds(S, R):
    """Week XVI (unchanged) on the JICA runs: its own time buckets, mixed over the run like the bands."""
    bn = BN.CalendarBN()
    p0 = {"a": 0.7, "b_center": 0.0, "b_market": 0.0}
    lt = S.level_times(p0)
    out = []
    for r in R.runs:
        a, b = _minutes(r["start"]), _minutes(r["end"])
        pc = np.zeros(3)
        day0 = dt.date.fromisoformat(r["date"])
        for m in range(a, b):
            bucket = cal.time_bucket(dt.datetime.combine(day0, dt.time(m // 60, m % 60)))
            d = bn.congestion_dist("clear", bucket, r["day"], r["school"])
            pc += np.array([d[l] for l in LEVEL]) / (b - a)
        route = R.routes[(r["corridor"], r["dir"])]
        mins = float(pc @ lt[:, route].sum(axis=1))
        out.append(R.km[(r["corridor"], r["dir"])] / mins * 60)
    return out


# ----------------------------- v2 fit -----------------------------
SIGMA_GPS2013 = 0.35   # log noise of one GPS2013 cell (one car, one day): assumed
SIGMA_JICA = 0.15      # log noise of one JICA run: summer vs winter repeats differ by ~0.16 (sd of log ratio)
SIGMA_SEGMENT = 0.25   # one highlighted section: shorter, located from a map label, chosen because slow
PRIOR_KAPPA_SD, PRIOR_BETA_SD, PRIOR_LEVEL_SD = 0.5, 0.15, 0.10
V2_NAMES = (["a", "b_center", "level"] + [f"kappa{c}" for c in GPS2013] + [f"beta{c}" for c in GPS2013]
            + [f"m:{b}|{d}" for d in DAYS for b in BANDS])
V2_BOUNDS = {"a": (0.5, 0.97), "b_center": (0.0, 0.5), "level": (0.5, 1.1), "sig_delay": (0.1, 1.5),
             "sig_gamma": (0.0, 10.0)}
V2_STEP = {"a": 0.05, "b_center": 0.05, "level": 0.05, "sig_delay": 0.1, "sig_gamma": 1.0}


def _bounds(n):
    if n.startswith("kappa"):
        return (0.3, 3.0)
    if n.startswith("beta"):
        return (-0.3, 0.4)
    if n.startswith("m:"):
        return (0.0, 2.0)
    return V2_BOUNDS[n]


def _step(n):
    return 0.2 if n.startswith(("kappa", "m:")) else V2_STEP.get(n, 0.05)


def v2_params(x, extra=None):
    """Vector -> parameter dict (the format load_params / apply_published use)."""
    v = dict(zip(V2_NAMES, x))
    p = {"a": round(v["a"], 4), "b_center": round(v["b_center"], 4), "b_market": 0.0,
         "kappa": {str(c): round(v[f"kappa{c}"], 4) for c in GPS2013},
         "beta": {str(c): round(v[f"beta{c}"], 4) for c in GPS2013},
         "m": {f"{b}|{d}": round(v[f"m:{b}|{d}"], 4) for d in DAYS for b in BANDS},
         "level": round(v["level"], 4), "school_break_shift": -0.2, "fitted": True, "version": 2,
         "profile": "smooth"}
    p.update(extra or {})
    return p


def v2_vector(p):
    x = []
    for n in V2_NAMES:
        if n.startswith("kappa"):
            x.append(p.get("kappa", {}).get(n[5:], 1.0))
        elif n.startswith("beta"):
            x.append(p.get("beta", {}).get(n[4:], 0.0))
        elif n.startswith("m:"):
            x.append(p["m"][n[2:]])
        elif n == "level":
            x.append(p.get("level", level_factor()))
        elif n == "sig_delay":
            x.append(p.get("sig_delay", SIGNAL_DELAY_MIN))
        elif n == "sig_gamma":
            x.append(p.get("sig_gamma", SIGNAL_CONGESTION_FACTOR))
        else:
            x.append(p[n])
    return np.array(x, float)


def v2_objective(S, R, gps_tg, runs_idx, freeze=(), level_free=True, profile="smooth", use_segments=False):
    """Penalised loss: GPS2013 cells (shape; x level) + JICA runs (absolute) + priors pulling the
    per-category numbers to the Week XVI assumptions. freeze: names held at their prior."""
    gps = [(x["cat"], x["band"], x["day"], math.log(x["gps2013"])) for x in gps_tg]
    obs = np.array([math.log(R.runs[i]["kmh"]) for i in runs_idx]) if runs_idx else None
    lf0 = level_factor()
    corrs = {R.runs[i]["corridor"] for i in runs_idx}
    seg_use = [j for j, sg in enumerate(R.segs) if (use_segments or sg["role"] == "fit") and sg["corridor"] in corrs]
    seg_obs = np.array([math.log(R.segs[j]["kmh"]) for j in seg_use])

    def f(x):
        p = v2_params(x, {"profile": profile})
        if not level_free:
            p["level"] = lf0
        lt = S.level_times(p)
        loss = 0.0
        if gps:
            cache = {}
            for cat, band, day, lv in gps:
                if (band, day) not in cache:
                    pc = p_congestion(p, target_bands(band, p), day, "term", "clear")
                    cache[(band, day)] = sum(pc[l] * lt[i] for i, l in enumerate(LEVEL))
                sp = S.avg_speed(cache[(band, day)], S.cat[cat])
                loss += ((math.log(sp) - lv - math.log(p["level"])) / SIGMA_GPS2013) ** 2
        if runs_idx:
            sp = np.array(R.speeds(S, p, lt))[runs_idx]
            loss += float((((np.log(sp) - obs) / SIGMA_JICA) ** 2).sum())
        if seg_use:
            sp = np.array(R.seg_speeds(S, p, lt))[seg_use]
            loss += float((((np.log(sp) - seg_obs) / SIGMA_SEGMENT) ** 2).sum())
        v = dict(zip(V2_NAMES, x))
        for c in GPS2013:
            loss += ((v[f"kappa{c}"] - 1.0) / PRIOR_KAPPA_SD) ** 2 + (v[f"beta{c}"] / PRIOR_BETA_SD) ** 2
        if level_free:
            loss += ((v["level"] - lf0) / PRIOR_LEVEL_SD) ** 2
        return loss
    return f


def pattern_search(f, x0, names, freeze=(), tol=1 / 64, max_sweeps=200):
    """Hooke-Jeeves style coordinate pattern search with bounds (no scipy needed)."""
    x = np.array(x0, float)
    for i, n in enumerate(names):
        lo, hi = _bounds(n)
        x[i] = min(max(x[i], lo), hi)
    best = f(x)
    steps = np.array([_step(n) for n in names])
    free = [i for i, n in enumerate(names) if n not in freeze]
    for _ in range(max_sweeps):
        improved = False
        for i in free:
            lo, hi = _bounds(names[i])
            for sgn in (+1, -1):
                y = x.copy()
                y[i] = min(max(x[i] + sgn * steps[i], lo), hi)
                if y[i] == x[i]:
                    continue
                fy = f(y)
                if fy < best - 1e-10:
                    x, best, improved = y, fy, True
                    break
        if not improved:
            steps[free] /= 2
            if all(steps[i] < _step(names[i]) * tol for i in free):
                break
    return x, best


def fit_v2(S, R, gps_tg=None, runs_idx=None, freeze_cats=(), level_free=True, x0=None, profile="smooth",
           use_segments=False):
    """Fit the v2 parameters. gps_tg: GPS2013 targets used (default all 32). runs_idx: JICA runs used
    (default all 24; [] = none). freeze_cats: road categories whose kappa/beta stay at the prior
    (they have no data in this fit). level_free=False keeps the 2013 -> 2019-21 level at 0.781."""
    gps_tg = targets() if gps_tg is None else gps_tg
    runs_idx = list(range(len(R.runs))) if runs_idx is None else list(runs_idx)
    freeze = {f"{k}{c}" for c in freeze_cats for k in ("kappa", "beta")}
    if not level_free:
        freeze.add("level")
    x0 = v2_vector(x0 or {**default_params(), "level": level_factor()})
    for i, n in enumerate(V2_NAMES):
        if n in freeze:
            x0[i] = {"kappa": 1.0, "beta": 0.0}.get(n.rstrip("0123456789"), x0[i])
    f = v2_objective(S, R, gps_tg, runs_idx, freeze, level_free, profile, use_segments)
    x, best = pattern_search(f, x0, V2_NAMES, freeze)
    p = v2_params(x, {"objective": round(best, 3), "profile": profile,
                      "sources": ["GPS2013", "UB2021"] + (["JICA2020"] if runs_idx else [])})
    if not level_free:
        p["level"] = level_factor()
    return p


def run_errors(pred, R, idx=None):
    idx = range(len(R.runs)) if idx is None else idx
    e = [pred[i] / R.runs[i]["kmh"] - 1 for i in idx]
    return {"mean_abs_pct": float(np.mean(np.abs(e)) * 100), "bias_pct": float(np.mean(e) * 100),
            "rms_log": float(np.sqrt(np.mean([math.log(1 + x) ** 2 for x in e])))}


# ----------------------------- checks -----------------------------
def rms_log(sp, tg):
    return math.sqrt(np.mean([(math.log(sp[(x["cat"], x["band"], x["day"])]) - math.log(x["kmh"])) ** 2 for x in tg]))


def mean_abs_pct(sp, tg):
    return float(np.mean([abs(sp[(x["cat"], x["band"], x["day"])] / x["kmh"] - 1) * 100 for x in tg]))


def held_out(S, params):
    """Checks on published figures that were NOT used in the fit. Returns a list of dicts."""
    res = []
    for name, prm, speeds_fn in (("before (Week XVI)", None, None), ("after (calibrated)", params, None)):
        if prm is None:
            bn = BN.CalendarBN()
            p0 = {"a": 0.7, "b_center": 0.0, "b_market": 0.0}

            def t_for(band, day, bn=bn, p0=p0):
                return S.expected_time(p0, bn.congestion_dist("clear", XVI_BAND[band], day, "term"))
        else:
            def t_for(band, day, prm=prm):
                return S.expected_time(prm, p_congestion(prm, {band: 1.0}, day, "term", "clear"))
        ev = {b: S.avg_speed(t_for(b, "workday"), S.peace_central) for b in ("morning", "evening")}
        peace = min(ev.values())
        res.append({"model": name, "check": "ADB: central Peace Avenue at peak 5-8 km/h",
                    "value": f"{peace:.1f} km/h", "pass": 5.0 <= peace <= 8.0,
                    "near": 5.0 * 0.85 <= peace <= 8.0 * 1.15})
        main = S.cat[1] | S.cat[4] | S.cat[5] | S.cat[6]
        sp = {b: S.avg_speed(t_for(b, "workday"), main) for b in BANDS}
        worst = min(sp, key=sp.get)
        res.append({"model": name, "check": "ISDE2026: the evening (18:00) is the most congested time of a weekday",
                    "value": f"slowest band: {worst} ({sp[worst]:.1f} km/h)", "pass": worst == "evening"})
        wd = np.mean([S.avg_speed(t_for(b, "workday"), main) for b in ("morning", "midday", "evening")])
        we = np.mean([S.avg_speed(t_for(b, "weekend_holiday"), main) for b in ("morning", "midday", "evening")])
        res.append({"model": name, "check": "ISDE2026: weekdays more congested than weekends (daytime)",
                    "value": f"weekday {wd:.1f} vs weekend {we:.1f} km/h", "pass": wd < we})
        t = t_for("evening", "workday")
        inner = S.avg_speed(t, main & (S.dcen <= 2.0))
        outer = S.avg_speed(t, main & (S.dcen > 5.0))
        res.append({"model": name, "check": "ISDE2026: the centre more congested than further out (evening)",
                    "value": f"within 2 km {inner:.1f} vs beyond 5 km {outer:.1f} km/h", "pass": inner < outer})
    return res


def cross_validate(S, verbose=False):
    """Leave one road category out: fit on the other three, test on the unseen one.
    Returns {cat: (before %, after-in-fit %, held-out %)} mean |error|."""
    tg = targets()
    before = xvi_speeds(S)
    out = {}
    for cat in GPS2013:
        train = [x for x in tg if x["cat"] != cat]
        test = [x for x in tg if x["cat"] == cat]
        p = fit(S, rounds=3, tg=train)
        sp = model_speeds(S, p)
        out[cat] = (round(mean_abs_pct(before, test)), round(mean_abs_pct(sp, train)), round(mean_abs_pct(sp, test)))
        if verbose:
            print(f"  category {cat} held out: before {out[cat][0]}%  ->  held-out {out[cat][2]}%"
                  f"  (fit on the other three: {out[cat][1]}%)")
    return out


def report(S, params, out=None):
    tg = targets()
    before, after = xvi_speeds(S), model_speeds(S, params)
    print(f"Level factor 2013 -> 2019-2021: x{level_factor()} (from {UB2021_PEAK} km/h peak and {UB2021_AVG} km/h average)")
    print(f"Fitted: a = {params['a']}, b_center = {params['b_center']}, b_market = {params['b_market']}")
    print("Demand mean m (0 low .. 2 high):  " + ", ".join(f"{k} {v}" for k, v in params["m"].items()))
    print(f"\n{'cat':>3} {'band':8} {'day':16} {'target':>7} {'before':>7} {'after':>7}")
    rows = []
    for x in tg:
        key = (x["cat"], x["band"], x["day"])
        rows.append({**x, "before": round(before[key], 1), "after": round(after[key], 1)})
        print(f"{x['cat']:>3} {x['band']:8} {x['day']:16} {x['kmh']:7.1f} {before[key]:7.1f} {after[key]:7.1f}")
    print(f"\nFit to published speeds: mean |error| {mean_abs_pct(before, tg):.0f}% before -> "
          f"{mean_abs_pct(after, tg):.0f}% after;  RMS log error {rms_log(before, tg):.2f} -> {rms_log(after, tg):.2f}")
    print("\nHeld-out checks (published figures NOT used in the fit):")
    for h in held_out(S, params):
        mark = "PASS" if h["pass"] else ("NEAR" if h.get("near") else "FAIL")
        print(f"  [{mark}] {h['model']:20} {h['check']}: {h['value']}")
    print("\nNot used: ESCAP2024 says central speed rose 10 -> 25 km/h after the ITS (no date or method);"
          " it disagrees with the 2019-2021 figures.")
    if out:
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"saved {out}")
    return rows


# ----------------------------- use in routing -----------------------------
def apply_published(g, departure, weather="clear", params=None, places=None, streets=None):
    """A COPY of g whose edge times are the calibrated E[t] for this departure and weather.
    Returns (graph, P(C), evidence)."""
    import copy
    params = params or load_params()
    when = cal.parse_departure(departure) if isinstance(departure, str) else departure
    ev = cal.evidence(when)
    S = streets or Streets(g, places if places is not None else [])
    bw = band_weights(when, params.get("profile", "flat"))
    pc = p_congestion(params, bw, ev["day"], ev["school"], weather)
    t = S.expected_time(params, pc)
    g2 = copy.deepcopy(g)
    base, k = S.edge_params(params)
    for e, ti, b, ke in zip(g2.edges, t, base, k):
        e["time_min"] = g2.round_time(float(ti))
        e["base_congestion"] = float(b)
        e["congestion"] = round(float(sum(pc[l] * min(max(b + ke * SHIFT[l], C_MIN), C_MAX) for l in LEVEL)), 4)
    ev["bands"] = bw
    return g2, pc, ev


def _model_pc(prm, bands_or_clock, day, school="term", weather="clear", date=None):
    """P(C) for a model: prm None = Week XVI (its own time buckets), else the calibrated parameters.
    bands_or_clock: (start, end) clock window."""
    st, en = bands_or_clock
    if prm is None:
        bn = BN.CalendarBN()
        a, b = _minutes(st), _minutes(en)
        acc = np.zeros(3)
        for m in range(a, b):
            d = bn.congestion_dist(weather, cal.time_bucket(dt.time(m // 60 % 24, m % 60)), day, school)
            acc += np.array([d[l] for l in LEVEL]) / (b - a)
        return {l: float(acc[i]) for i, l in enumerate(LEVEL)}
    return p_congestion(prm, run_band_weights(st, en, prm.get("profile", "flat")), day, school, weather)


P_XVI = {"a": 0.7, "b_center": 0.0, "b_market": 0.0}


def held_out_checks(S, models, R=None):
    """Published figures NOT used in any fit, for each model in models [(name, params or None)]."""
    main = S.cat[1] | S.cat[4] | S.cat[5] | S.cat[6]
    res = []
    for name, prm in models:
        p_ = prm or P_XVI

        def t_at(st, en, day, p_=p_, prm=prm):
            return S.expected_time(p_, _model_pc(prm, (st, en), day))
        peak = {"morning": t_at("07:30", "09:30", "workday"), "evening": t_at("18:00", "20:00", "workday")}
        peace = min(S.avg_speed(t, S.peace_central) for t in peak.values())
        res.append({"model": name, "check": "ADB: central Peace Avenue at peak 5-8 km/h",
                    "value": f"{peace:.1f} km/h", "pass": 5.0 <= peace <= 8.0, "near": 4.25 <= peace <= 9.2})
        win = {"morning": ("07:30", "09:30"), "midday": ("12:30", "14:30"), "evening": ("18:00", "20:00"),
               "night": ("22:00", "24:00")}
        sp = {b: S.avg_speed(t_at(*w, "workday"), main) for b, w in win.items()}
        worst = min(sp, key=sp.get)
        res.append({"model": name, "check": "ISDE2026: the evening (18:00) is the most congested time of a weekday",
                    "value": f"slowest: {worst} ({sp[worst]:.1f} km/h)", "pass": worst == "evening"})
        day3 = [w for b, w in win.items() if b != "night"]
        wd = np.mean([S.avg_speed(t_at(*w, "workday"), main) for w in day3])
        we = np.mean([S.avg_speed(t_at(*w, "weekend_holiday"), main) for w in day3])
        res.append({"model": name, "check": "ISDE2026: weekdays more congested than weekends (daytime)",
                    "value": f"weekday {wd:.1f} vs weekend {we:.1f} km/h", "pass": wd < we})
        t = peak["evening"]
        inner, outer = S.avg_speed(t, main & (S.dcen <= 2.0)), S.avg_speed(t, main & (S.dcen > 5.0))
        res.append({"model": name, "check": "ISDE2026: the centre more congested than further out (evening)",
                    "value": f"within 2 km {inner:.1f} vs beyond 5 km {outer:.1f} km/h", "pass": inner < outer})
        if R is not None and R.segs:
            for road, label in (("Dilav Khutagt Jamsranjav street", "Dilav Khutagt Jamsranjav street (3 runs)"),
                                ("Peace Avenue", "Peace Avenue westbound into Sukhbaatar Square (2 runs)")):
                chk = [j for j, sg in enumerate(R.segs) if sg["road"] == road and sg["role"] == "check"]
                if not chk:
                    continue
                sp = [R.seg_speeds(S, p_)[j] for j in chk] if prm else [
                    R.segs[j]["km"] / float(np.dot([_model_pc(None, (R.segs[j]["start"], R.segs[j]["end"]),
                                                              R.segs[j]["day"])[l] for l in LEVEL],
                                                   S.level_times(P_XVI)[:, R.segs[j]["idx"]].sum(axis=1))) * 60
                    for j in chk]
                e = float(np.mean([abs(v / R.segs[j]["kmh"] - 1) for v, j in zip(sp, chk)]))
                pub = " / ".join(f"{R.segs[j]['kmh']}" for j in chk)
                res.append({"model": name, "check": f"JICA2020: {label}, published {pub} km/h",
                            "value": " / ".join(f"{v:.1f}" for v in sp) + f" km/h (mean |error| {e * 100:.0f}%)",
                            "pass": e <= 0.25, "near": e <= 0.40})
        if R is not None:
            pc = _model_pc(prm, ("15:00", "17:00"), "workday")
            lt = S.level_times(p_)
            mins = sum(float(np.dot([pc[l] for l in LEVEL], lt[:, r].sum(axis=1))) for r in R.routes.values())
            v = sum(R.km.values()) / mins * 60
            pub = [km / mn * 60 for i, (km, mn) in enumerate(JICA2021_OFFPEAK) if i not in (4, 5)]
            avg = sum(km for i, (km, _) in enumerate(JICA2021_OFFPEAK) if i not in (4, 5)) / \
                sum(mn for i, (_, mn) in enumerate(JICA2021_OFFPEAK) if i not in (4, 5)) * 60
            res.append({"model": name, "check": f"JICA2021: central corridors, weekday 15-17 h, {avg:.1f} km/h "
                                                f"(runs {min(pub):.1f}-{max(pub):.1f})",
                        "value": f"{v:.1f} km/h on the three JICA2020 corridors",
                        "pass": min(pub) <= v <= max(pub) and abs(v / avg - 1) <= 0.25})
    return res


def cross_validate_v2(S, R, p_init, verbose=False):
    """Three held-out tests of v2. Returns a dict of results."""
    out = {}
    # (1) source held out: fit on GPS2013 + UB2021 only, predict the JICA2020 runs
    pA = fit_v2(S, R, runs_idx=[], level_free=False, x0=p_init)
    out["no_jica_fit"] = run_errors(R.speeds(S, pA), R)
    # (2) leave one JICA corridor out
    pred = [None] * len(R.runs)
    for c in JICA2020_CORRIDORS:
        tr = [i for i, r in enumerate(R.runs) if r["corridor"] != c]
        p = fit_v2(S, R, runs_idx=tr, x0=p_init)
        sp = R.speeds(S, p)
        for i, r in enumerate(R.runs):
            if r["corridor"] == c:
                pred[i] = sp[i]
        if verbose:
            print(f"  corridor {c} held out: {run_errors(sp, R, [i for i, r in enumerate(R.runs) if r['corridor'] == c])['mean_abs_pct']:.1f}%")
    out["loco_pred"] = pred
    out["loco"] = run_errors(pred, R)
    # (3) leave one GPS2013 road category out (its kappa/beta stay at the prior)
    tg = targets()
    lcco = {}
    for cat in GPS2013:
        p = fit_v2(S, R, gps_tg=[x for x in tg if x["cat"] != cat], freeze_cats=(cat,), x0=p_init)
        sp = model_speeds(S, p)
        test = [dict(x, kmh=x["gps2013"] * p["level"]) for x in tg if x["cat"] == cat]
        lcco[cat] = round(mean_abs_pct(sp, test), 1)
        if verbose:
            print(f"  GPS2013 category {cat} held out: {lcco[cat]}%")
    out["lcco"] = lcco
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data_ub_full")
    ap.add_argument("--out", default=os.path.join("results", "published_fit.csv"))
    ap.add_argument("--params", default=PARAMS_FILE)
    ap.add_argument("--no-cv", action="store_true", help="skip the held-out refits (faster)")
    a = ap.parse_args(argv)
    g = Graph().load(f"{a.data}/nodes.csv", f"{a.data}/edges.csv")
    S = Streets(g, PL.load(a.data))
    R = Corridors(g)
    print("Streets per GPS2013 category: " + ", ".join(f"{c}: {int(m.sum())} ({S.dist[m].sum():.0f} km)" for c, m in S.cat.items()))
    if not R.ok():
        sys.exit("This graph does not cover the JICA2020 corridors: use --data data_ub_full")
    print("JICA2020 corridors on the graph (km, published in brackets): " + ", ".join(
        f"{c}: {R.km[(c, 'out')]:.1f}/{R.km[(c, 'home')]:.1f} ({km})" for c, km in
        sorted({(r[0], r[1]) for r in JICA2020})))

    print("\nv1: fit to GPS2013 x UB2021 level (as before) ...")
    p1 = fit(S)
    p1["version"] = 1
    save_params(p1, os.path.join(os.path.dirname(a.params), "published_calibration_v1.json"))
    print("v2: per-road-type sensitivity and base, smooth daily profile, GPS2013 + JICA2020 runs ...")
    p2 = fit_v2(S, R, x0=p1)
    save_params(p2, a.params)
    print(f"saved {a.params}")
    print(f"  a = {p2['a']}, b_center = {p2['b_center']}, level 2013 -> 2019-21 = {p2['level']} (prior {level_factor()})")
    print("  kappa (x assumed sensitivity): " + ", ".join(f"cat {c} {v}" for c, v in p2["kappa"].items()))
    print("  beta (+ base congestion):      " + ", ".join(f"cat {c} {v:+}" for c, v in p2["beta"].items()))
    print("  demand m: " + ", ".join(f"{k} {v}" for k, v in p2["m"].items()))

    tg = targets()
    xvi, s1, s2 = xvi_speeds(S), model_speeds(S, p1), model_speeds(S, p2)
    rows = []
    for x in tg:
        k = (x["cat"], x["band"], x["day"])
        rows.append({**x, "kmh_v2_level": round(x["gps2013"] * p2["level"], 2), "xvi": round(xvi[k], 1),
                     "v1": round(s1[k], 1), "v2": round(s2[k], 1)})
    tg2 = [dict(x, kmh=x["gps2013"] * p2["level"]) for x in tg]
    print(f"\nGPS2013 cells (in the fit): mean |error| Week XVI {mean_abs_pct(xvi, tg):.0f}%  v1 {mean_abs_pct(s1, tg):.0f}%"
          f"  v2 {mean_abs_pct(s2, tg2):.0f}%")

    sx, r1, r2 = xvi_run_speeds(S, R), R.speeds(S, p1), R.speeds(S, p2)
    cv = cross_validate_v2(S, R, p1, verbose=True) if not a.no_cv else None
    print("\nJICA2020 GPS runs, 2019-2020 (24 runs; v1 never saw them):")
    print(f"  Week XVI {run_errors(sx, R)['mean_abs_pct']:.0f}% (bias {run_errors(sx, R)['bias_pct']:+.0f}%)   "
          f"v1 {run_errors(r1, R)['mean_abs_pct']:.1f}% (bias {run_errors(r1, R)['bias_pct']:+.1f}%)")
    if cv:
        print(f"  v2 fitted WITHOUT JICA: {cv['no_jica_fit']['mean_abs_pct']:.1f}%   "
              f"v2 leave-one-corridor-out: {cv['loco']['mean_abs_pct']:.1f}% (bias {cv['loco']['bias_pct']:+.1f}%)   "
              f"v2 in-fit: {run_errors(r2, R)['mean_abs_pct']:.1f}%")
        print("  noise floor: summer and winter repeats of the same run differ by about 11 %")
        print(f"GPS2013 leave-one-category-out (v2): {cv['lcco']}  mean {np.mean(list(cv['lcco'].values())):.0f}%")
    runrows = []
    for i, r in enumerate(R.runs):
        runrows.append({"corridor": r["corridor"], "season": r["season"], "date": r["date"], "period": r["period"],
                         "direction": "outer->centre" if r["dir"] == "out" else "centre->outer",
                         "start": r["start"], "end": r["end"], "published_kmh": r["kmh"],
                         "week16": round(sx[i], 1), "v1": round(r1[i], 1),
                         "v2_held_out": round(cv["loco_pred"][i], 1) if cv else "", "v2_in_fit": round(r2[i], 1)})

    print("\nHeld-out checks (published figures used in NO fit):")
    checks = held_out_checks(S, [("Week XVI", None), ("v1", p1), ("v2", p2)], R)
    for h in checks:
        mark = "PASS" if h["pass"] else ("NEAR" if h.get("near") else "FAIL")
        print(f"  [{mark}] {h['model']:9} {h['check']}: {h['value']}")
    print("\nNot used: ESCAP2024 says central speed rose 10 -> 25 km/h after the ITS (no date or method).")

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    for path, rr in ((a.out, rows), (os.path.join(os.path.dirname(a.out) or ".", "jica2020_runs.csv"), runrows)):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rr[0]))
            w.writeheader()
            w.writerows(rr)
        print(f"saved {path}")
    summary = {"gps2013_mean_abs_pct": {"week16": round(mean_abs_pct(xvi, tg), 1), "v1": round(mean_abs_pct(s1, tg), 1),
                                        "v2": round(mean_abs_pct(s2, tg2), 1)},
               "jica2020_mean_abs_pct": {"week16": round(run_errors(sx, R)["mean_abs_pct"], 1),
                                         "v1_never_saw": round(run_errors(r1, R)["mean_abs_pct"], 1),
                                         "v2_in_fit": round(run_errors(r2, R)["mean_abs_pct"], 1)},
               "checks": [{k: (bool(v) if k in ("pass", "near") else v) for k, v in c.items()} for c in checks]}
    if cv:
        summary["jica2020_mean_abs_pct"].update({"v2_fit_without_jica": round(cv["no_jica_fit"]["mean_abs_pct"], 1),
                                                 "v2_leave_one_corridor_out": round(cv["loco"]["mean_abs_pct"], 1),
                                                 "v2_loco_bias": round(cv["loco"]["bias_pct"], 1)})
        summary["gps2013_leave_one_category_out_v2"] = cv["lcco"]
    vpath = os.path.join(os.path.dirname(a.out) or ".", "published_validation.json")
    with open(vpath, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(f"saved {vpath}")


if __name__ == "__main__":
    main()
