"""coverage.py - how much of a route lies near a MEASURED run, and what the published outer-road figures say
(ANALYSIS.md 14.14).

    python3 coverage.py build     # results/coverage14_measured.json: the measured corridor lines (refuses to overwrite)
    python3 coverage.py study     # results/coverage14_study.json + coverage14_queries.csv (refuses to overwrite)
    python3 coverage.py summary   # prints the stored study, read-only
    python3 app.py --data data_ub_full --published --td --range --coverage --from U01 --to U33 --depart "2026-12-23 07:30"

DEFINITION (fixed before any number was looked at). The measured coverage of a route is the share of its length
that lies within RADIUS_M = 300 m of a measured corridor:
  - JICA2020: the 3 corridors of the 24 GPS car runs (2019-2020, weekday peaks), both directions, as placed on the
    graph by ub_published.Corridors (REAL runs; the placement is traced from the report's schematic map);
  - JICA2012: Route-1 and Route-2 of the 2012 travel time survey, both directions, as placed by jica2012.place_routes.
GPS2013 is NOT included: the paper draws its 3 routes on an unlabelled scanned map (Figure 1) and gives speeds per
road category only, so placing them would be a guess. JICA2021 (Table 3.15, off-peak 15:00-17:00) is not in the
definition either (its routes are only drawn on a map); its Route-3 is placed here as a SENSITIVITY only.
How: corridors and routes are cut into pieces of at most STEP_M = 10 m along the street shapes (geometry.csv; a
straight line where there is none). A grid of CELL_M = 20 m cells is marked where the cell centre is within 300 m
of a corridor piece; a route piece is covered when its midpoint's cell is marked, so the radius is 300 m +- 15 m.
Direction is ignored and a parallel or crossing street within 300 m counts as covered, so the coverage is an UPPER
bound on "this street was driven in a measured run". 150 m and 500 m are reported as sensitivities.

The --coverage text (app.py) prints the covered / uncovered km and says the model speed on uncovered km is
unchecked. With --range it adds a SECOND, widened range: q' = q x (1 + (K_ASSUMED - 1) x f), f = uncovered share of
the predicted minutes, K_ASSUMED = 2 (the log half-width doubles on unchecked km). K is a round number, NOT
calibrated: no measured run exists on those km to calibrate it. The calibrated range line is printed unchanged.
"""
import csv
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DATA = "data_ub_full"
RADIUS_M = 300.0
SENS_RADII = (150.0, 300.0, 500.0)
CELL_M = 20.0
STEP_M = 10.0
K_ASSUMED = 2.0
LAT0, LON0 = 47.9189, 106.9177                 # local plane around Sukhbaatar Square
KY = 111200.0                                  # m per degree latitude
KX = KY * math.cos(math.radians(LAT0))         # m per degree longitude
OUT_MEASURED = os.path.join(HERE, "results", "coverage14_measured.json")
OUT_STUDY = os.path.join(HERE, "results", "coverage14_study.json")
OUT_QUERIES = os.path.join(HERE, "results", "coverage14_queries.csv")
AIRPORT = ("U01", "U33")
AIRPORT_DEPARTS = ["2026-12-23 07:30", "2026-12-23 12:00", "2026-12-23 18:00", "2026-12-23 21:00", "2026-12-26 12:00"]
STUDY_WORKERS = 2       # one data_ub_full TD table peaks at ~2.4 GB

# JICA2021 Route-3 (Table 3.14 map + Table 3.15: 12.4 km; East -> North 21 min, 36.3 km/h; North -> East 20 min,
# 37.2 km/h; weekday 15:00-17:00, video car, 2021). Placed from the report's map (APPROXIMATE): from the end of
# Route-2 at Chinggis Ave / Наадамчдын зам, south-west along Наадамчдын зам, then north along Сонсголонгийн зам
# to Peace Avenue west. The table calls it "East -> North"; earlier sections called it the eastern bypass, which
# the map does not support (ANALYSIS.md 14.14).
# (No waypoint on Сонсголонгийн зам itself: one there snapped to the other carriageway and made the route double back.)
JICA2021_R3_EAST_TO_NORTH = [(47.8857, 106.8641), (47.8700, 106.8300), (47.8580, 106.7880), (47.9074, 106.7860)]
JICA2021_R3 = {"km": 12.4, "east_to_north_kmh": 36.3, "north_to_east_kmh": 37.2, "window": ("15:00", "17:00")}
# Mongol TV, 2024-09-02 (first school day, Monday), news report, method not stated: Nisekh -> the 120 мянгат
# traffic light, about 12 km; 30-40 min without congestion; 2-3 hours once the morning jam starts (from 07:00).
NEWS_NISEKH = {"from": "B0056", "to": "J15890", "km": 12.0, "free_min": (30, 40), "jam_min": (120, 180),
               "date": "2024-09-02", "url": "https://mongoltv.mn/post/159489"}


# ----------------------------- geometry -----------------------------
def _xy(latlon):
    a = np.asarray(latlon, float)
    return (a[:, 1] - LON0) * KX, (a[:, 0] - LAT0) * KY


def pieces(latlon):
    """Midpoints (x, y in m) and lengths (m) of the <= STEP_M pieces of a (lat, lon) polyline."""
    x, y = _xy(latlon)
    mx, my, ln = [], [], []
    for i in range(len(x) - 1):
        dx, dy = x[i + 1] - x[i], y[i + 1] - y[i]
        L = math.hypot(dx, dy)
        n = max(1, math.ceil(L / STEP_M))
        t = (np.arange(n) + 0.5) / n
        mx.append(x[i] + dx * t)
        my.append(y[i] + dy * t)
        ln.append(np.full(n, L / n))
    if not mx:
        return np.zeros(0), np.zeros(0), np.zeros(0)
    return np.concatenate(mx), np.concatenate(my), np.concatenate(ln)


class Mask:
    """Grid of CELL_M cells marked where the cell centre is within `radius` of a measured point."""

    def __init__(self, xs, ys, radius=RADIUS_M, cell=CELL_M):
        self.radius, self.cell = radius, cell
        self.x0, self.y0 = xs.min() - radius - 2 * cell, ys.min() - radius - 2 * cell
        nx = int(math.ceil((xs.max() + radius + 2 * cell - self.x0) / cell)) + 1
        ny = int(math.ceil((ys.max() + radius + 2 * cell - self.y0) / cell)) + 1
        self.grid = np.zeros((nx, ny), bool)
        r = int(math.ceil(radius / cell)) + 1
        di, dj = np.meshgrid(np.arange(-r, r + 1), np.arange(-r, r + 1), indexing="ij")
        di, dj = di.ravel(), dj.ravel()
        ci = np.floor((xs - self.x0) / cell).astype(int)
        cj = np.floor((ys - self.y0) / cell).astype(int)
        for s in range(0, len(xs), 2000):
            I = ci[s:s + 2000, None] + di[None, :]
            J = cj[s:s + 2000, None] + dj[None, :]
            cx = self.x0 + (I + 0.5) * cell
            cy = self.y0 + (J + 0.5) * cell
            ok = np.hypot(cx - xs[s:s + 2000, None], cy - ys[s:s + 2000, None]) <= radius
            self.grid[I[ok], J[ok]] = True

    def covered(self, xs, ys):
        i = np.floor((xs - self.x0) / self.cell).astype(int)
        j = np.floor((ys - self.y0) / self.cell).astype(int)
        inside = (i >= 0) & (j >= 0) & (i < self.grid.shape[0]) & (j < self.grid.shape[1])
        out = np.zeros(len(xs), bool)
        out[inside] = self.grid[i[inside], j[inside]]
        return out


def edge_shape(g, geo, i):
    import city3d as C
    e = g.edges[i]
    return C.shape(g, geo, e["src"], e["dst"])


def edge_pieces(g, geo, edges):
    """(mx, my, ln, eid, n): the pieces of every edge in `edges` (eid = position in `edges`)."""
    edges = list(edges)
    mx, my, ln, eid = [], [], [], []
    for k, i in enumerate(edges):
        a, b, c = pieces(edge_shape(g, geo, i))
        mx.append(a)
        my.append(b)
        ln.append(c)
        eid.append(np.full(len(c), k))
    if not edges:
        return None
    return (*map(np.concatenate, (mx, my, ln, eid)), len(edges))


def fractions_from(pc, mask):
    if pc is None:
        return np.zeros(0)
    mx, my, ln, eid, n = pc
    cov = mask.covered(mx, my)
    tot = np.bincount(eid, ln, minlength=n)
    got = np.bincount(eid, ln * cov, minlength=n)
    return np.where(tot > 0, got / np.maximum(tot, 1e-12), 0.0)


def edge_fractions(g, geo, edges, mask):
    """Covered share (0..1) of each edge in `edges`, by length along its shape."""
    return fractions_from(edge_pieces(g, geo, edges), mask)


# ----------------------------- measured corridors -----------------------------
def measured_lines(g, geo):
    """{name: [(lat, lon), ...]} of every measured corridor in the definition, plus the JICA2021 Route-3
    sensitivity (both directions)."""
    import jica2012 as J12
    import ub_published as UP
    Cor = UP.Corridors(g)
    out = {}
    for (c, d), r in Cor.routes.items():
        out[f"JICA2020 corridor {c} {d}"] = [p for i in r for p in edge_shape(g, geo, i)]
    placed, _ = J12.place_routes(g)
    for (rt, d), r in placed.items():
        out[f"JICA2012 {rt} {d}"] = [p for i in r for p in edge_shape(g, geo, i)]
    r3 = jica2021_route3(g, Cor)
    for d, r in r3.items():
        out[f"JICA2021 Route-3 {d}"] = [p for i in r for p in edge_shape(g, geo, i)]
    return out, r3


def jica2021_route3(g, Cor=None):
    """Edge indices of the placed JICA2021 Route-3, {'east_to_north': [...], 'north_to_east': [...]}."""
    import ub_published as UP
    Cor = Cor or UP.Corridors(g)
    return {"east_to_north": Cor._route(JICA2021_R3_EAST_TO_NORTH),
            "north_to_east": Cor._route(JICA2021_R3_EAST_TO_NORTH[::-1])}


def in_definition(name):
    return name.startswith(("JICA2020", "JICA2012"))


_MASKS = {}


def load_mask(radius=RADIUS_M, with_r3=False, path=OUT_MEASURED):
    key = (radius, with_r3, path)
    if key not in _MASKS:
        with open(path, encoding="utf-8") as f:
            lines = json.load(f)["lines"]
        xs, ys = [], []
        for name, pts in lines.items():
            if in_definition(name) or (with_r3 and name.startswith("JICA2021 Route-3")):
                a, b, _ = pieces(pts)
                xs.append(a)
                ys.append(b)
        _MASKS[key] = Mask(np.concatenate(xs), np.concatenate(ys), radius)
    return _MASKS[key]


# ----------------------------- app side -----------------------------
def widened_q(q, f, k=K_ASSUMED):
    """ASSUMED rule: the log half-width grows by (k - 1) x f, f = uncovered share of the predicted minutes."""
    return q * (1.0 + (k - 1.0) * f)


def route_lines(g, data, edges, edge_min, minutes=None, band=None):
    """The --coverage text for a route: list of lines."""
    import city3d as C
    geo = C.load_geometry(data)
    frac = edge_fractions(g, geo, edges, load_mask())
    dist = np.array([g.edges[i]["distance_km"] for i in edges])
    em = np.asarray(edge_min, float)
    km, cov = float(dist.sum()), float((frac * dist).sum())
    f = float(((1 - frac) * em).sum() / em.sum()) if em.sum() > 0 else 0.0
    out = [f"  Coverage: {cov:.1f} of {km:.1f} km ({cov / km:.0%}) lie within {RADIUS_M:.0f} m of a measured run "
           f"(JICA 2019-2020 / JICA 2012 car runs); the model speed on the other {km - cov:.1f} km "
           f"({f:.0%} of the predicted minutes) is UNCHECKED: no measured run there. ANALYSIS.md 14.14"]
    if band is not None and minutes is not None:
        q = widened_q(band["q"], f)
        out.append(f"  Range, widened on unchecked km: typically {minutes * math.exp(-q):.0f}-{minutes * math.exp(q):.0f} min"
                   f" | ASSUMED rule (log half-width x (1 + {K_ASSUMED - 1:g} x {f:.0%})), NOT calibrated: no measured run "
                   "on those km")
    return out


def td_edge_minutes(edges, m0, table):
    import search as SR
    import td_route as TDR
    m, out = float(m0), []
    for e in edges:
        d = SR.td_edge_minutes(table, e, m, "linear", TDR.GRID_MIN, TDR.OFFSET_MIN)
        out.append(d)
        m += d
    return out


def show_td(g, table, r, when, data, band=None):
    m0 = when.hour * 60 + when.minute
    for line in route_lines(g, data, r["edges"], td_edge_minutes(r["edges"], m0, table), r["minutes"], band):
        print(line)


def show_path(g, path, data):
    import td_route as TDR
    edges = TDR.edges_of(g, path)
    for line in route_lines(g, data, edges, [g.edges[i]["time_min"] for i in edges]):
        print(line)


# ----------------------------- build -----------------------------
def cmd_build():
    import city3d as C
    from graph import Graph
    if os.path.exists(OUT_MEASURED):
        print(f"{OUT_MEASURED} exists; not overwritten")
        return 1
    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    geo = C.load_geometry(DATA)
    lines, r3 = measured_lines(g, geo)
    km = {}
    for name, pts in lines.items():
        _, _, ln = pieces(pts)
        km[name] = round(float(ln.sum()) / 1000, 2)
    res = {"note": "Measured corridor lines (lat, lon) placed on data_ub_full. In the coverage definition: JICA2020 + "
                   "JICA2012. JICA2021 Route-3 is a sensitivity only (off-peak, placed from the report's map). "
                   "ANALYSIS.md 14.14.",
           "radius_m": RADIUS_M, "cell_m": CELL_M, "step_m": STEP_M, "km": km,
           "jica2021_route3_routed_km": {d: round(sum(g.edges[i]["distance_km"] for i in r), 2) for d, r in r3.items()},
           "jica2021_route3_roads": {d: _roads(g, r) for d, r in r3.items()},
           "lines": {k: [[round(a, 6), round(b, 6)] for a, b in v] for k, v in lines.items()}}
    with open(OUT_MEASURED, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    print(json.dumps({k: res[k] for k in ("km", "jica2021_route3_routed_km", "jica2021_route3_roads")}, ensure_ascii=False,
                     indent=1))
    print(f"wrote {OUT_MEASURED}")
    return 0


def _roads(g, edges):
    out = []
    for i in edges:
        r = g.edges[i]["road"]
        if not out or out[-1][0] != r:
            out.append([r, 0.0])
        out[-1][1] += g.edges[i]["distance_km"]
    return [[r, round(k, 2)] for r, k in out if k >= 0.3]


# ----------------------------- study -----------------------------
_W = {}


def _study_setup():
    import bottlenecks as BN
    import city3d as C
    BN._effect_setup()
    g = BN._E["g"]
    geo = C.load_geometry(DATA)
    pc = edge_pieces(g, geo, range(len(g.edges)))      # once for all radii
    fr = {f"r{int(r)}": fractions_from(pc, load_mask(r)) for r in SENS_RADII}
    fr["r300_with_r3"] = fractions_from(pc, load_mask(RADIUS_M, True))
    _W.update(g=g, S=BN._E["S"], P=BN._E["P"], pick=BN._E["pick"], fr=fr)


def _query_row(g, fr, kind, dep, s, t, m0, T, e, minutes):
    dist = np.array([g.edges[i]["distance_km"] for i in e])
    em = np.array(td_edge_minutes(e, m0, T))
    row = {"kind": kind, "depart": dep, "from": s, "to": t, "km": float(dist.sum()), "minutes": float(minutes)}
    for k, f in fr.items():
        fe = f[e]
        row[f"cov_{k}"] = float((fe * dist).sum() / dist.sum())
        if k == "r300":
            row["uncovered_min_share_r300"] = float(((1 - fe) * em).sum() / em.sum())
    return row


def _study_one(dep):
    import search as SR
    import td_route as TDR
    g, fr = _W["g"], _W["fr"]
    T, ev, when = TDR.published_table(g, dep, "clear", _W["P"], streets=_W["S"])
    m0 = when.hour * 60 + when.minute
    out = []
    for a in _W["pick"]:
        for b in _W["pick"]:
            if a is b:
                continue
            _, e, t, _ = SR.td_dijkstra(g, a["node_id"], b["node_id"], m0, T)
            if e is not None:
                out.append(_query_row(g, fr, "central", dep, a["id"], b["id"], m0, T, e, t))
    return out


def _airport_one(dep):
    import search as SR
    import td_route as TDR
    g, fr = _W["g"], _W["fr"]
    T, ev, when = TDR.published_table(g, dep, "clear", _W["P"], streets=_W["S"])
    m0 = when.hour * 60 + when.minute
    _, e, t, _ = SR.td_dijkstra(g, AIRPORT[0], AIRPORT[1], m0, T)
    return [_query_row(g, fr, "airport", dep, *AIRPORT, m0, T, e, t)]


def distribution(rows, key="cov_r300"):
    v = np.array([r[key] for r in rows])
    bins = [0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0000001]
    hist = {f"{lo:.0%}-{min(hi, 1):.0%}": int(((v >= lo) & (v < hi)).sum()) for lo, hi in zip(bins, bins[1:])}
    return {"n": len(v), "mean": float(v.mean()), "median": float(np.median(v)), "p10": float(np.percentile(v, 10)),
            "p90": float(np.percentile(v, 90)), "under_50pct": int((v < 0.5).sum()),
            "under_50pct_share": float((v < 0.5).mean()), "zero": int((v == 0).sum()), "full": int((v >= 0.999).sum()),
            "hist": hist}


def outer_checks(g, S, P, news_rows):
    """Model speeds next to the published outer-road figures (MODEL vs REAL / REAL-approximate)."""
    import search as SR
    import td_route as TDR
    import ub_published as UP
    out = {}
    lt = S.level_times(P)
    r3 = jica2021_route3(g)
    LEVEL = UP.LEVEL
    rows = {}
    for d, r in r3.items():
        km = float(sum(g.edges[i]["distance_km"] for i in r))
        sp = {}
        for label, win in (("15:00-17:00", ("15:00", "17:00")), ("07:30-09:30", ("07:30", "09:30")),
                           ("17:30-19:30", ("17:30", "19:30"))):
            pc = UP._model_pc(P, win, "workday")
            mins = float(np.dot([pc[l] for l in LEVEL], lt[:, r].sum(axis=1)))
            sp[label] = round(km / mins * 60, 1)
        rows[d] = {"routed_km": round(km, 2), "model_kmh": sp,
                   "published_kmh": JICA2021_R3[f"{d}_kmh"], "roads": _roads(g, r)}
    out["JICA2021 Route-3 (REAL 2021 video car, weekday 15:00-17:00; route placed from the report's map)"] = rows
    # Mongol TV 2024-09-02: Nisekh -> 120 мянгат, morning; model TD route on a 2026 first school day and other times
    n = NEWS_NISEKH
    news = {"published": {"km": n["km"], "free_min": list(n["free_min"]), "jam_min": list(n["jam_min"]),
                          "free_kmh_derived": [round(n["km"] / n["free_min"][1] * 60, 1), round(n["km"] / n["free_min"][0] * 60, 1)],
                          "jam_kmh_derived": [round(n["km"] / n["jam_min"][1] * 60, 1), round(n["km"] / n["jam_min"][0] * 60, 1)],
                          "date": n["date"], "url": n["url"]}, "model": {}}
    for dep, row in news_rows:
        news["model"][dep] = row
    out["Mongol TV 2024-09-02 Nisekh -> 120 мянгат (REAL-approximate: news, method not stated)"] = news
    return out


NEWS_DEPARTS = ["2026-09-01 07:00", "2026-09-01 07:30", "2026-09-01 08:00", "2026-09-01 12:00", "2026-09-01 22:00"]


def _news_one(dep):
    """Model TD route Nisekh -> 120 мянгат at `dep` (2026-09-01: first school day, workday, term)."""
    import search as SR
    import td_route as TDR
    g, n = _W["g"], NEWS_NISEKH
    T, ev, when = TDR.published_table(g, dep, "clear", _W["P"], streets=_W["S"])
    m0 = when.hour * 60 + when.minute
    _, e, t, _ = SR.td_dijkstra(g, n["from"], n["to"], m0, T)
    km = float(sum(g.edges[i]["distance_km"] for i in e))
    return [(dep, {"minutes": round(t, 2), "km": round(km, 2), "kmh": round(km / t * 60, 1),
                   "school": ev["school"], "day": ev["day"], "roads": _roads(g, e)})]


def cmd_study():
    import multiprocessing as mp

    import bottlenecks as BN
    if any(os.path.exists(p) for p in (OUT_STUDY, OUT_QUERIES)):
        print(f"{OUT_STUDY} / {OUT_QUERIES} exist; not overwritten")
        return 1
    if not os.path.exists(OUT_MEASURED):
        print(f"run  python3 coverage.py build  first ({OUT_MEASURED} missing)")
        return 1
    _study_setup()
    deps = [d for d, _ in BN.EFFECT_DEPARTS]
    with mp.get_context("fork").Pool(STUDY_WORKERS, maxtasksperchild=1) as Pool:
        rows = [r for rr in Pool.map(_study_one, deps, chunksize=1) for r in rr]
        air = [r for rr in Pool.map(_airport_one, AIRPORT_DEPARTS, chunksize=1) for r in rr]
        news_rows = [r for rr in Pool.map(_news_one, NEWS_DEPARTS, chunksize=1) for r in rr]
    g = _W["g"]
    res = {"note": "ANALYSIS.md 14.14. Coverage = share of a TD route's length within 300 m (+-15 m) of a JICA2020 / "
                   "JICA2012 measured corridor (upper bound: direction ignored, parallel / crossing streets count). "
                   "Routes are MODEL (TD-Dijkstra, v2 default parameters, data_ub_full); the corridors are REAL runs.",
           "definition": {"radius_m": RADIUS_M, "cell_m": CELL_M, "step_m": STEP_M,
                          "in_definition": ["JICA2020 corridors 1-3, both directions", "JICA2012 Route-1, Route-2, both directions"],
                          "not_in_definition": {"GPS2013": "routes drawn on an unlabelled scanned map; speeds per road category only",
                                                "JICA2021": "off-peak only; Route-3 placed from the map as a sensitivity (cov_r300_with_r3)"},
                          "k_assumed": K_ASSUMED},
           "central": {"queries": len(rows), "departs": deps,
                       **{k: distribution(rows, k) for k in ("cov_r300", "cov_r150", "cov_r500", "cov_r300_with_r3",
                                                             "uncovered_min_share_r300")},
                       "by_depart_mean_cov_r300": {d: float(np.mean([r["cov_r300"] for r in rows if r["depart"] == d]))
                                                   for d in deps}},
           "airport": air,
           "outer": outer_checks(g, _W["S"], _W["P"], news_rows)}
    a = next(r for r in air if r["depart"] == "2026-12-23 07:30")
    bq = json.load(open(os.path.join(HERE, "results", "range14_band.json")))["graphs"][DATA]["q"]
    qw = widened_q(bq, a["uncovered_min_share_r300"])
    res["airport_range_07_30"] = {"minutes": a["minutes"], "calibrated": [a["minutes"] * math.exp(-bq), a["minutes"] * math.exp(bq)],
                                  "widened_assumed": [a["minutes"] * math.exp(-qw), a["minutes"] * math.exp(qw)],
                                  "f": a["uncovered_min_share_r300"]}
    with open(OUT_STUDY, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    with open(OUT_QUERIES, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows + air:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
    print(json.dumps({k: res[k] for k in ("central", "airport", "outer", "airport_range_07_30")}, ensure_ascii=False, indent=1))
    print(f"wrote {OUT_STUDY}, {OUT_QUERIES}")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else ""
    if cmd == "build":
        return cmd_build()
    if cmd == "study":
        return cmd_study()
    if cmd == "summary":
        with open(OUT_STUDY, encoding="utf-8") as f:
            print(f.read())
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
