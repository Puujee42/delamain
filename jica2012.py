"""jica2012.py - JICA 2012 travel time survey (Ajilchin flyover preparatory survey): parse the annex sheets and
compare the time-of-day RATIOS with the v2 model (ANALYSIS.md 14.10). A held-out check only: nothing is fitted
or changed; the default parameters (results/published_calibration.json) are only read.

    python3 jica2012.py extract [PDF]   # PDF pages 182-205 (annex AN-176..AN-199) -> published/jica2012_annex_AN176-199.txt
    python3 jica2012.py parse           # -> results/jica2012_runs.csv          (never overwritten)
    python3 jica2012.py model           # -> results/jica2012_model.json, results/jica2012_model_runs.csv
    python3 jica2012.py summary         # per-direction ratios + bootstrap intervals from the stored CSV (no writes)

Source (REAL, 2012): JICA / CTI Engineering International et al., Preparatory survey for the Ajilchin flyover
construction project in Ulaanbaatar, final report (summary), annex (June 2013),
https://openjicareport.jica.go.jp/pdf/1000011319_01.pdf; annex "Final report for Traffic Count Survey" (MCPC),
section 1.3 Travel Time Survey; sheets AN-176..AN-184 (Route-1) and AN-189..AN-197 (Route-2), summary tables
AN-185/186 and AN-198/199 (AN-187/188/200 are maps). The vehicle type is NOT stated in the travel time pages.

Each sheet is one one-way run: checkpoints with the SEGMENT distance (km, from the previous checkpoint) and the
clock time passed. The "Time Period" / "Sample No" tick boxes do not survive text extraction; the period and
sample of every run come from the published summary tables (column labels such as "M-First", "I-Second"), which
list the runs of each route and direction in time order. The clock times are checked against those labels.
"""
import csv
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

URL = "https://openjicareport.jica.go.jp/pdf/1000011319_01.pdf"
PDF = os.path.join(HERE, "published", "jica2012_1000011319_01.pdf")
PDF_SHA256 = "df08ad493db33e41d2187ad0a571b69f56964d38beafcbd96ec88a0e87e63e6e"
PAGES = (182, 205)                       # PDF page = annex number + 6
TEXT = os.path.join(HERE, "published", "jica2012_annex_AN176-199.txt")
RES = os.path.join(HERE, "results")
OUT_RUNS = os.path.join(RES, "jica2012_runs.csv")
OUT_MODEL = os.path.join(RES, "jica2012_model.json")
OUT_MODEL_RUNS = os.path.join(RES, "jica2012_model_runs.csv")
DATA = "data_ub_full"
PERIOD = {"M": "morning", "I": "off-peak", "E": "evening"}
SAMPLE = {"First": 1, "Second": 2, "Third": 3}
# survey text (AN-9): morning 09:00-11:00, off-peak 13:00-15:00, evening 18:00-20:00. Checked against the clock
# with a looser window (the runs overran: see check_periods).
CLOCK = {"morning": (8 * 60, 12 * 60), "off-peak": (12 * 60, 17 * 60), "evening": (17 * 60, 22 * 60)}

# Route placement on the graph (ASSUMED from the checkpoint names on the sheets; see ANALYSIS.md 14.10).
# Direction A = IS-2 (3-leg junction Ikh Toiruu / Narni St) -> IS-1 (4-leg junction Ajilchin St / Chinggis Ave);
# B = back. Waypoints in driving order (lat, lon); between them the path follows the named streets
# (other streets count 3x their length).
IS2 = (47.90895, 106.89540)   # Narny road where the ring-road link (Undsen khuuliin st) meets it
IS1 = (47.893314, 106.876496)  # Chinggis Avenue / Ажилчны гудамж, node J12639
ROUTES = {
    1: {"names": {"Нарны зам", "Narny road", "Peace Avenue", "Ажилчны гудамж", "Chinggis Avenue",
                  "Чингисийн өргөн чөлөө"},
        # IS-2 -> railway-station junction -> Peace Ave / Narni St -> Sapporo roundabout (Peace Ave / Ajilchin St)
        # -> Ajilchin St south (Gurvaljin bridge, Gobi) -> IS-1
        "A": [IS2, (47.90913, 106.88462), (47.913924, 106.871445), (47.912768, 106.855003), (47.9050, 106.8556),
              (47.8965, 106.8720), IS1]},
    2: {"names": {"Нарны зам", "Narny road", "Chinggis Avenue", "Чингисийн өргөн чөлөө", "Peace Bridge"},
        # IS-2 -> Narny road east (Urbanek, Road Dept) -> Chinggis Ave south over Peace Bridge -> 120 bus stop and
        # roundabout -> Chinggis Ave west (APU, Tsagaan Khaalga) -> IS-1
        # (no waypoint at the 120 bus stop / roundabout: they snap to the other carriageway and force a 1.5 km lap;
        # from the Peace Bridge, Chinggis Ave south then west is already the shortest way on the named streets)
        "A": [IS2, (47.90820, 106.91170), (47.9093, 106.9137), (47.8989, 106.8931), IS1]},
}
OFF_ROUTE = 3.0

TIME = r"(\d{1,2}:\d{2}:\d{2})"
ROW = re.compile(r"^(?:AN-\d+)?\s+([1-9])\s+(?:\S.*?\s{2,})?(\d+(?:\.\d+)?)\s+" + TIME + r"(?:\s|$)")


# ----------------------------- extraction and parsing -----------------------------
def extract(pdf=PDF, out=TEXT):
    """pdftotext -layout of the annex pages; never overwrites an existing extract."""
    if os.path.exists(out):
        print(f"{out} exists; not overwritten")
        return out
    txt = subprocess.run(["pdftotext", "-layout", "-f", str(PAGES[0]), "-l", str(PAGES[1]), pdf, "-"],
                         check=True, capture_output=True).stdout.decode("utf-8")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(txt)
    return out


def _secs(t):
    h, m, s = map(int, t.split(":"))
    return h * 3600 + m * 60 + s


def _hhmm(t):
    """'9:17:39' -> '09:17' (minute resolution, as run_band_weights takes it)."""
    s = _secs(t)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


def parse_sheets(text):
    """One dict per TRAVEL TIME SURVEY sheet, in document order."""
    chunks = text.split("TRAVEL TIME SURVEY")[1:]
    sheets = []
    for ch in chunks:
        ch = ch.split("Symbols for Delay Cause")[0]
        route = int(re.search(r"Route No:\s+R-(\d)", ch).group(1))
        date = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", ch)
        codes = re.findall(r"\b(IS-\d)\b", ch)
        frm = re.search(r"From\s+(\S.*?)(?:\s{2,}|$)", ch, re.M).group(1)
        cps = []
        for line in ch.splitlines():
            m = ROW.match(line)
            if m:
                cps.append({"no": int(m.group(1)), "seg_km": float(m.group(2)), "time": m.group(3)})
        nos = [c["no"] for c in cps]
        assert nos == list(range(1, len(cps) + 1)), (route, nos)
        a_dir = frm.startswith("3-leg")                      # from IS-2 (Ikh Toiruu / Narni) = direction A
        sheets.append({"route": route, "date": f"{date.group(1)}-{int(date.group(2)):02d}-{int(date.group(3)):02d}",
                       "dir": "A" if a_dir else "B",
                       "from": "IS-2" if a_dir else "IS-1", "to": "IS-1" if a_dir else "IS-2",
                       "codes_on_sheet": codes[:2], "checkpoints": cps,
                       "start": cps[0]["time"], "end": cps[-1]["time"],
                       "km": round(sum(c["seg_km"] for c in cps), 2),
                       "minutes": (_secs(cps[-1]["time"]) - _secs(cps[0]["time"])) / 60})
    return sheets


def parse_summaries(text):
    """{(route, 'A'|'B'): {"labels": [...], "total_km": x, "hours": [...]}} from the 'Route-n /X/' tables."""
    out = {}
    # the chart under each table repeats "Route-n /X/" as its title: a match may not run across another heading
    for m in re.finditer(r"Route-(\d) /([AB])/\s*\n((?:(?!Route-\d /).)*?)\n\s*Total\s+([\d.]+)\s+([\d.\s]+?)\n",
                         text, re.S):
        labels = re.findall(r"\b([MIE])-(First|Second|Third)\b", m.group(3))
        hours = [float(x) for x in m.group(5).split()]
        if labels and len(labels) == len(hours):
            out[(int(m.group(1)), m.group(2))] = {"labels": [f"{p}-{s}" for p, s in labels],
                                                  "total_km": float(m.group(4)), "hours": hours}
    return out


def runs(text=None):
    """The 18 runs with period and sample from the summary tables."""
    if text is None:
        with open(TEXT, encoding="utf-8") as f:
            text = f.read()
    sheets, summ = parse_sheets(text), parse_summaries(text)
    out = []
    for (route, d), s in sorted(summ.items()):
        mine = sorted((x for x in sheets if x["route"] == route and x["dir"] == d), key=lambda x: _secs(x["start"]))
        assert len(mine) == len(s["labels"]), (route, d, len(mine), s["labels"])
        for sh, lab, hrs in zip(mine, s["labels"], s["hours"]):
            p, smp = lab.split("-")
            out.append({**sh, "period": PERIOD[p], "sample": SAMPLE[smp], "label": lab,
                        "summary_hours": hrs, "summary_total_km": s["total_km"]})
    return sorted(out, key=lambda r: (r["route"], _secs(r["start"])))


def check_periods(rs):
    """Problems: clock time outside the label's period, sheet km != summary km, sheet time != summary hours."""
    probs = []
    for r in rs:
        lo, hi = CLOCK[r["period"]]
        st = _secs(r["start"]) / 60
        if not lo <= st < hi:
            probs.append(f"R-{r['route']} {r['label']} starts {r['start']}: outside {r['period']}")
        if abs(r["km"] - r["summary_total_km"]) > 0.011:
            probs.append(f"R-{r['route']} {r['label']}: sheet {r['km']} km vs summary {r['summary_total_km']} km")
        if abs(r["minutes"] / 60 - r["summary_hours"]) > 0.0051:
            probs.append(f"R-{r['route']} {r['label']}: sheet {r['minutes']:.1f} min vs summary "
                         f"{r['summary_hours']} h")
        segs = [c["time"] for c in r["checkpoints"]]
        for a, b in zip(segs, segs[1:]):
            if _secs(b) - _secs(a) < 30:
                probs.append(f"R-{r['route']} {r['label']}: checkpoint times {a} -> {b} (under 30 s)")
    return probs


def period_speeds(rs, key="minutes", km_key="km"):
    """{(route|'both', period): km/h} = total km / total hours over that period's runs."""
    acc = {}
    for r in rs:
        for rt in (r["route"], "both"):
            k = (rt, r["period"])
            a = acc.setdefault(k, [0.0, 0.0])
            a[0] += r[km_key]
            a[1] += r[key] / 60
    return {k: v[0] / v[1] for k, v in acc.items()}


def ratios(sp):
    out = {}
    for rt in (1, 2, "both"):
        out[str(rt)] = {"off-peak / morning": sp[(rt, "off-peak")] / sp[(rt, "morning")],
                        "evening / morning": sp[(rt, "evening")] / sp[(rt, "morning")]}
    return out


# ----------------------------- model side -----------------------------
def place_routes(g):
    """{(route, 'A'|'B'): [edge indices]} along the named streets through the waypoints."""
    import heapq

    import numpy as np

    import ub_published as UP
    from graph import haversine_km
    adj = {}
    for i, e in enumerate(g.edges):
        adj.setdefault(e["src"], []).append(i)
    ids = list(g.nodes)
    la = np.array([g.nodes[n][1] for n in ids])
    lo = np.array([g.nodes[n][2] for n in ids])
    main = np.array([any((e.get("highway") or "").replace("_link", "") in UP.MAIN_HIGHWAYS for e in
                         (g.edges[i] for i in adj.get(n, []))) for n in ids])

    def snap(p):
        d = np.hypot((la - p[0]) * 111.2, (lo - p[1]) * 74.6)
        d[~main] = 1e9
        i = int(d.argmin())
        return ids[i], float(d[i])

    def path(s, t, names):
        _, tla, tlo = g.nodes[t]
        pq, best, par = [(0.0, 0.0, s)], {s: 0.0}, {}
        while pq:
            _, c, u = heapq.heappop(pq)
            if u == t:
                break
            if c > best[u]:
                continue
            for i in adj.get(u, []):
                e = g.edges[i]
                on = e["road"] in names or (e.get("highway") or "").endswith("_link") or \
                    e["road"].split(" ")[0] in ("trunk", "primary", "secondary")
                nc = c + e["distance_km"] * (1.0 if on else OFF_ROUTE)
                v = e["dst"]
                if nc < best.get(v, 1e18):
                    best[v], par[v] = nc, i
                    _, vla, vlo = g.nodes[v]
                    heapq.heappush(pq, (nc + haversine_km(vla, vlo, tla, tlo), nc, v))
        out, v = [], t
        while v != s:
            out.append(par[v])
            v = g.edges[par[v]]["src"]
        return out[::-1]

    placed, snaps = {}, {}
    for rt, spec in ROUTES.items():
        for d, pts in (("A", spec["A"]), ("B", spec["A"][::-1])):
            nodes = [snap(p) for p in pts]
            snaps[(rt, d)] = max(x[1] for x in nodes)
            seq = []
            for (a, _), (b, _) in zip(nodes, nodes[1:]):
                seq += path(a, b, spec["names"])
            placed[(rt, d)] = seq
    return placed, snaps


def model(rs):
    import numpy as np

    import places as PL
    import ub_published as UP
    from graph import Graph
    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    S = UP.Streets(g, PL.load(DATA))
    P = UP.load_params()
    lt = S.level_times(P)
    placed, snaps = place_routes(g)
    km = {k: float(sum(g.edges[i]["distance_km"] for i in v)) for k, v in placed.items()}
    prof = P.get("profile", "flat")
    out = []
    for r in rs:
        idx = placed[(r["route"], r["dir"])]
        st, en = _hhmm(r["start"]), _hhmm(r["end"])
        # 2012-05-07 and 2012-05-14 are Mondays; school term (mid-May) ASSUMED: calendar_ub has no 2012 data
        pc = UP.p_congestion(P, UP.run_band_weights(st, en, prof), "workday", "term", "clear")
        mins = float(np.dot([pc[l] for l in UP.LEVEL], lt[:, idx].sum(axis=1)))
        out.append({**{k: r[k] for k in ("route", "dir", "period", "sample", "label", "date", "start", "end", "km",
                                          "minutes")},
                    "real_kmh": r["km"] / r["minutes"] * 60, "model_route_km": km[(r["route"], r["dir"])],
                    "model_minutes": mins, "model_kmh": km[(r["route"], r["dir"])] / mins * 60,
                    "model_p_high": pc["high"]})
    return out, km, snaps, P


def cmd_parse():
    if os.path.exists(OUT_RUNS):
        print(f"{OUT_RUNS} exists; not overwritten")
        return 0
    rs = runs()
    with open(OUT_RUNS, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["route", "direction", "from", "to", "date", "period", "sample", "label", "start", "end",
                    "km_sheet_sum", "minutes", "kmh", "summary_hours", "annex_note"])
        for r in rs:
            w.writerow([f"R-{r['route']}", r["dir"], r["from"], r["to"], r["date"], r["period"], r["sample"],
                        r["label"], r["start"], r["end"], r["km"], round(r["minutes"], 2),
                        round(r["km"] / r["minutes"] * 60, 2), r["summary_hours"], "REAL 2012"])
    for r in rs:
        print(f"R-{r['route']} {r['dir']} {r['date']} {r['label']:9} {r['start']:>8} -> {r['end']:>8}  {r['km']:.2f} km "
              f"{r['minutes']:5.1f} min  {r['km'] / r['minutes'] * 60:5.1f} km/h")
    for p in check_periods(rs):
        print("CHECK:", p)
    print(f"wrote {os.path.relpath(OUT_RUNS, HERE)}")
    return 0


def cmd_model():
    if os.path.exists(OUT_MODEL) or os.path.exists(OUT_MODEL_RUNS):
        print(f"{OUT_MODEL} / {OUT_MODEL_RUNS} exist; not overwritten")
        return 0
    rs = runs()
    mr, km, snaps, P = model(rs)
    real = period_speeds(rs)
    mod = period_speeds(mr, key="model_minutes", km_key="model_route_km")
    rr, rm = ratios(real), ratios(mod)
    res = {"note": "JICA 2012 travel time survey (REAL, 2012; vehicle type not stated) vs MODEL (v2 default "
                   "parameters, data_ub_full, workday, school term assumed, clear). Each model run is time-averaged "
                   "over the run's own clock times. 2012 data: compare RATIOS only, not speeds. ANALYSIS.md 14.10.",
           "model_params": {"file": "results/published_calibration.json", "m": P["m"], "profile": P.get("profile")},
           "routed_km": {f"R-{k[0]} {k[1]}": v for k, v in km.items()},
           "published_km": {"R-1 A": 6.72, "R-1 B": 6.57, "R-2 A": 5.37, "R-2 B": 5.77},
           "max_waypoint_snap_km": {f"R-{k[0]} {k[1]}": v for k, v in snaps.items()},
           "real_period_kmh": {f"{k[0]} {k[1]}": v for k, v in real.items()},
           "model_period_kmh": {f"{k[0]} {k[1]}": v for k, v in mod.items()},
           "real_ratios": rr, "model_ratios": rm,
           "gaps_model_minus_real": {rt: {k: rm[rt][k] - rr[rt][k] for k in rr[rt]} for rt in rr},
           "checks": check_periods(rs)}
    os.makedirs(RES, exist_ok=True)
    with open(OUT_MODEL_RUNS, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(mr[0]))
        w.writeheader()
        w.writerows(mr)
    with open(OUT_MODEL, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    print("routed km (model graph) vs published:", {k: round(v, 2) for k, v in res["routed_km"].items()},
          res["published_km"])
    for r in mr:
        print(f"R-{r['route']} {r['dir']} {r['label']:9} {_hhmm(r['start'])}-{_hhmm(r['end'])}  REAL {r['real_kmh']:5.1f}  "
              f"MODEL {r['model_kmh']:5.1f} km/h  P(high) {r['model_p_high']:.2f}")
    for rt in rr:
        print(f"route {rt}: " + "; ".join(f"{k} REAL {rr[rt][k]:.2f} MODEL {rm[rt][k]:.2f} gap "
                                           f"{rm[rt][k] - rr[rt][k]:+.2f}" for k in rr[rt]))
    print(f"wrote {os.path.relpath(OUT_MODEL, HERE)}, {os.path.relpath(OUT_MODEL_RUNS, HERE)}")
    return 0


def load_model_runs(path=OUT_MODEL_RUNS):
    """The stored per-run REAL and MODEL table (written by `model`)."""
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["route"] = int(r["route"])
        for k in ("km", "minutes", "model_route_km", "model_minutes"):
            r[k] = float(r[k])
    return rows


def by_direction(rows):
    """{'R-n X': {ratio: (REAL, MODEL)}} for each route and direction that has runs in all three periods."""
    out = {}
    for rt in (1, 2):
        for d in ("A", "B"):
            sub = [r for r in rows if r["route"] == rt and r["dir"] == d]
            if {r["period"] for r in sub} != set(CLOCK):
                continue
            re_ = period_speeds(sub)
            mo = period_speeds(sub, key="model_minutes", km_key="model_route_km")
            out[f"R-{rt} {d}"] = {k: (ratios_one(re_, rt)[k], ratios_one(mo, rt)[k]) for k in ratios_one(re_, rt)}
    return out


def ratios_one(sp, rt):
    return {"off-peak / morning": sp[(rt, "off-peak")] / sp[(rt, "morning")],
            "evening / morning": sp[(rt, "evening")] / sp[(rt, "morning")]}


def bootstrap(rows, n=4000, seed=0):
    """90 % intervals of the pooled REAL ratio and of the gap MODEL - REAL, resampling runs (with their model twin)
    within each route x period cell. Only run-to-run spread; the 2 days and 2 routes are not resampled."""
    import numpy as np
    rng = np.random.default_rng(seed)
    cells = {}
    for r in rows:
        cells.setdefault((r["route"], r["period"]), []).append(r)
    keys = ("off-peak / morning", "evening / morning")
    acc = {k: {"real": [], "gap": []} for k in keys}
    for _ in range(n):
        smp = [c[i] for c in cells.values() for i in rng.integers(0, len(c), len(c))]
        re_ = ratios(period_speeds(smp))["both"]
        mo = ratios(period_speeds(smp, key="model_minutes", km_key="model_route_km"))["both"]
        for k in keys:
            acc[k]["real"].append(re_[k])
            acc[k]["gap"].append(mo[k] - re_[k])
    return {k: {q: [float(np.percentile(v[q], 5)), float(np.percentile(v[q], 95))] for q in v} for k, v in acc.items()}


def cmd_summary():
    """Print per-direction ratios and bootstrap intervals from the stored CSV (writes nothing)."""
    rows = load_model_runs()
    for k, v in by_direction(rows).items():
        print(k + ": " + "; ".join(f"{q} REAL {a:.2f} MODEL {b:.2f}" for q, (a, b) in v.items()))
    for k, v in bootstrap(rows).items():
        print(f"pooled {k}: REAL 90% {v['real'][0]:.2f}-{v['real'][1]:.2f}; gap MODEL-REAL 90% "
              f"{v['gap'][0]:+.2f} to {v['gap'][1]:+.2f}")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "parse"
    if cmd == "extract":
        print(extract(sys.argv[2] if len(sys.argv) > 2 else PDF))
        sys.exit(0)
    sys.exit({"parse": cmd_parse, "model": cmd_model, "summary": cmd_summary}[cmd]())
