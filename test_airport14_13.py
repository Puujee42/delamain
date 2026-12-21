"""test_airport14_13.py - checks of section 14.13 (Sukhbaatar Square -> Buyant-Ukhaa Airport; GUI label).

    python3 test_airport14_13.py

1. Desktop GUI label (visualizer.py): the text panel starts with the NOT CALIBRATED note and the map carries the
   red label, for the Week XIII and the Week XVI network; the numbers are unchanged (30.96 min on the default
   trip, 33.71 min with time = morning peak, 12.57 min on the Week XIV hand case) and the rest of the text is
   the old text (graph title on the line after the note).
2. app.py on the same trip: default 29.08 min; --published --td --range at 07:30 gives 43.02 min, 34-54 min.
3. Stored results/airport14_13.json: every km/h = km / minutes; the quoted numbers; the published speeds and the
   new-airport check recomputed from the project files; the what-if arithmetic; the time split adds up.
4. No overwrite.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FAILS = []
OUT = os.path.join(HERE, "results", "airport14_13.json")


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


def _run(args):
    return subprocess.run([sys.executable, "app.py"] + args, cwd=HERE, capture_output=True, text=True)


# ----------------------------- 1. GUI label -----------------------------
def test_gui_label():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import visualizer as V
    M = V.Model()
    cases = [(V.default_state("ub"), "30.96 min", "Week XIII"),
             (dict(V.default_state("ub"), time="morning_peak"), "33.71 min", "Week XIII"),
             (dict(V.default_state("ub"), time="morning_peak", day="workday", school="term"), "33.51 min", "Week XVI"),
             (dict(V.default_state("city"), weather="snow", time="evening_peak", road_class=True, src="N04", dst="N05"),
              "12.57 min", "Week XIII")]
    for st, mins, net in cases:
        res = M.compute(st)
        lines = V.summary_text(st, res).splitlines()
        check(lines[0] == V.UNCALIBRATED_NOTE and lines[1] == "" and lines[2] == V.GRAPHS[st["graph"]][3]
              and any(f"A*  : {mins}" in x for x in lines) and any(net in x for x in lines),
              f"GUI text panel ({st['graph']}, {net}): NOT CALIBRATED note first, A* {mins} unchanged")
    st = dict(V.default_state("ub"), time="morning_peak")
    res = M.compute(st)
    fig = plt.figure(figsize=(6, 4), dpi=50)
    ax = V.draw_map(fig, st, res)
    texts = [t.get_text() for t in ax.texts]
    plt.close(fig)
    check(V.UNCALIBRATED_MAP in texts and "NOT CALIBRATED" in V.UNCALIBRATED_MAP, "GUI map carries the red NOT CALIBRATED label")
    check("ASSUMED" in V.UNCALIBRATED_NOTE and "--published --td" in V.UNCALIBRATED_NOTE and "14.13" in V.UNCALIBRATED_NOTE,
          "the note says the tables are assumed and how to get calibrated times")


# ----------------------------- 2. app.py on the trip -----------------------------
def test_app():
    r = _run(["--data", "data_ub_full", "--from", "U01", "--to", "U33"])
    check(r.returncode == 0 and "Cost  : 29.08 min" in r.stdout and "CALIBRATED" not in r.stdout,
          "app.py default U01 -> U33: 29.08 min, no new text")
    r = _run(["--data", "data_ub_full", "--from", "U01", "--to", "U33", "--published", "--td", "--range",
              "--depart", "2026-12-23 07:30"])
    check(r.returncode == 0 and "Time  : 43.02 min" in r.stdout and "typically 34-54 min" in r.stdout,
          "app.py --published --td --range 07:30: 43.02 min, typically 34-54 min")


# ----------------------------- 3. stored results -----------------------------
def test_stored():
    import airport_check as AC
    with open(OUT, encoding="utf-8") as f:
        r = json.load(f)
    rows = r["modes"]
    check(len(rows) == 18 + 1 + 4 * 5, f"{len(rows)} mode rows (18 GUI + app default + 4 modes x 5 departures)")
    check(all(abs(x["km"] / x["minutes"] * 60 - x["kmh"]) <= 0.06 for x in rows), "every km/h = km / minutes * 60")

    def get(mode, label=None, dep=None):
        return next(x for x in rows if x["mode"] == mode and (label is None or x["label"] == label)
                    and (dep is None or x["depart"] == dep))
    gm = get("desktop GUI --graph ub", "time = morning peak (Week XIII)")
    check((gm["minutes"], gm["km"], gm["kmh"]) == (33.71, 15.3, 27.2), "GUI, Week XIII morning peak: 33.71 min, 15.30 km, 27.2 km/h")
    check(get("desktop GUI --graph ub", "no conditions (GUI default)")["minutes"] == 30.96, "GUI default: 30.96 min")
    td = {x["depart"]: x for x in rows if x["mode"] == "app.py --published --td"}
    check([td[d]["minutes"] for d in AC.DEPARTS] == [43.02, 46.91, 55.14, 40.65, 55.14]
          and all(td[d]["km"] == 15.37 for d in AC.DEPARTS), "published TD: 43.02 / 46.91 / 55.14 / 40.65 / 55.14 min, 15.37 km")
    check(td["2026-12-23 18:00"]["kmh"] == 16.7 and td["2026-12-23 07:30"]["kmh"] == 21.4, "published TD 21.4 km/h at 07:30, 16.7 at 18:00")
    snap = {x["depart"]: x["minutes"] for x in rows if x["mode"] == "app.py --published"}
    check(all(snap[d] == td[d]["minutes"] for d in AC.DEPARTS if d != "2026-12-23 21:00") and snap["2026-12-23 21:00"] == 42.74,
          "snapshot = TD except 21:00 (42.74 vs 40.65)")
    check(max(x["minutes"] for x in rows if x["mode"].startswith(("desktop", "web", "app.py default", "app.py --depart")))
          < min(x["minutes"] for x in rows if x["mode"].startswith("app.py --published")),
          "every assumed-table time (max 35.04) is below every calibrated time (min 40.65)")
    # time split adds up to the TD time
    for dep, parts in r["split_published_td"].items():
        check(abs(sum(p["min"] for p in parts.values()) - td[dep]["minutes"]) < 0.02
              and abs(sum(p["km"] for p in parts.values()) - 15.37) < 0.02, f"{dep}: centre + outer = TD minutes and km")
    check(r["overlap"]["--published --td 07:30"]["max_shared_km"] == 4.18, "at most 4.18 km on any measured route")
    # published speeds and new-airport check recomputed from the project files
    check(r["published"] == json.loads(json.dumps(AC.published())), "published speeds recomputed from ub_published / jica2012_runs.csv")
    na = AC.new_airport()
    check(json.loads(json.dumps(na)) == r["new_airport"], "new-airport check recomputed")
    check(all(na[d]["nodes_south_of_47_75"] == 0 for d in ("data_ub", "data_ub_full", "data_osm"))
          and [a["id"] for a in na["aerodromes_in_ub_places_json"]] == ["way/28902695"]
          and [(a["node"], a["snap_m"]) for a in na["airport_places_data_ub_full"]] == [("U33", 1033)],
          "no node south of 47.75 N; the only aerodrome is Buyant-Ukhaa (U33, 1033 m snap)")
    j20 = r["published"][next(k for k in r["published"] if k.startswith("JICA2020"))]
    check(j20["all 24 peak runs"] == [7.2, 18.4], "JICA2020 peak runs 7.2-18.4 km/h")
    wi = list(r["what_if"].values())[0]
    check(wi == [round(15.37 / 18.4 * 60, 1), round(15.37 / 7.2 * 60, 1)] == [50.1, 128.1], "what-if: 15.37 km at 18.4 / 7.2 km/h = 50.1 / 128.1 min")


# ----------------------------- 4. no overwrite -----------------------------
def test_no_overwrite():
    before = os.path.getmtime(OUT)
    p = subprocess.run([sys.executable, "airport_check.py"], cwd=HERE, capture_output=True, text=True)
    check(p.returncode == 1 and "not overwriting" in p.stderr and os.path.getmtime(OUT) == before,
          "airport_check.py refuses to overwrite results/airport14_13.json")


if __name__ == "__main__":
    for t in (test_gui_label, test_app, test_stored, test_no_overwrite):
        print(f"--- {t.__name__}")
        t()
    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'all checks passed'}")
    sys.exit(1 if FAILS else 0)
