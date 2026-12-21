"""airport_check.py - Sukhbaatar Square -> Buyant-Ukhaa Airport in every mode, against published speeds (ANALYSIS.md 14.13).

    python3 airport_check.py            # writes results/airport14_13.json (refuses to overwrite)
    python3 airport_check.py summary    # prints the stored file, read-only

A user got about 33 min (about 27 km/h) for this trip in the desktop GUI ("Week XIII, uniform model") and
expected 1-2 hours at peak. This script runs the same query (U01 -> U33 on data_ub_full; the desktop GUI's
default trip) in every mode, and puts the mean speeds next to the published speeds already in the project.

Labels: every time here is MODEL output. The published speeds are REAL (measured runs or city figures, as each
source says); "what if" times are arithmetic: the model's route length at a measured speed, NOT a prediction.
No fitted parameter, td_dijkstra or RL code is touched; nothing is refitted.
"""
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

OUT = os.path.join(HERE, "results", "airport14_13.json")
DATA = "data_ub_full"
S, D = "U01", "U33"
DEPARTS = ["2026-12-23 07:30", "2026-12-23 12:00", "2026-12-23 18:00", "2026-12-23 21:00", "2026-12-26 12:00"]
CENTRE_KM = 3.0          # "centre" part of the route: street pieces starting within 3 km of the square
NEW_AIRPORT_LAT = 47.75  # no graph node south of this; the new airport lies well outside the downloaded box


def _km_class(g, edges):
    km, cls = 0.0, {}
    for i in edges:
        e = g.edges[i]
        km += e["distance_km"]
        c = e.get("highway") or "?"
        cls[c] = cls.get(c, 0.0) + e["distance_km"]
    return km, {k: round(v, 2) for k, v in sorted(cls.items(), key=lambda x: -x[1])}


def _row(mode, label, depart, minutes, km, roads, cls=None, rng=None, note=""):
    return dict(mode=mode, label=label, depart=depart, minutes=round(minutes, 2), km=round(km, 2),
                kmh=round(km / minutes * 60, 1), roads=roads, km_by_class=cls, range=rng, note=note)


def modes():
    """Every CLI / GUI mode on the same trip. Returns a list of rows (MODEL)."""
    import calendar_ub as cal
    import city3d as C
    import places as PL
    import pred_range
    import search as SR
    import td_route
    import traffic as T
    import traffic_bn as BN
    import ub_published as UP
    import visualizer as V
    from app import published_params, road_names
    from graph import Graph

    out = []
    # desktop GUI (visualizer.py): default graph ub (data_ub), default trip U01 -> U33, uniform model
    M = V.Model()
    for key in ("ub", "ub_full"):
        base = V.default_state(key)
        assert (base["src"], base["dst"]) == (S, D), "the GUI's default trip changed"
        variants = [("no conditions (GUI default)", None, {}),
                    ("time = morning peak (Week XIII)", None, dict(time="morning_peak")),
                    ("time = evening peak (Week XIII)", None, dict(time="evening_peak")),
                    ("time = off-peak (Week XIII)", None, dict(time="off_peak"))]
        variants += [(f"--depart (Week XVI, assumed)", d, cal.evidence(d)) for d in DEPARTS]
        for label, dep, upd in variants:
            st = dict(base, **upd)
            r = M.compute(st)
            A = r["astar"]
            km, cls = _km_class(r["g"], td_route.edges_of(r["g"], A["path"]))
            out.append(_row(f"desktop GUI --graph {key}", label, dep, A["cost"], km, V.road_names(r["g"], A["path"]), cls,
                            note="Week XVI calendar network" if V.uses_xvi(st) else "Week XIII network, uniform model"))

    g0 = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    rows = PL.load(DATA)
    p, c, _ = SR.astar(g0, S, D)
    km, cls = _km_class(g0, td_route.edges_of(g0, p))
    out.append(_row("app.py default", "no flags (edges.csv as is)", None, c, km, road_names(g0, p), cls))

    bn = BN.CalendarBN()
    params, _ = published_params(DATA)
    band = pred_range.load_band(DATA)
    streets = UP.Streets(g0, rows)
    for dep in DEPARTS:
        ev = cal.evidence(dep)
        # app.py --depart: Week XVI calendar network, ASSUMED CPDs, uniform model, E[congestion]
        pd = bn.congestion_dist(None, ev["time"], ev["day"], ev["school"])
        g = T.apply_conditions(g0, by_class=False, dist=pd, expected="congestion")
        path, c, _ = SR.astar(g, S, D)
        km, cls = _km_class(g, td_route.edges_of(g, path))
        out.append(_row("app.py --depart", "Week XVI calendar network, ASSUMED", dep, c, km, road_names(g, path), cls))
        # web GUI (server.compute_route): same network, road-class k, E[travel time]; headline = 'bayes' route
        e2 = C.evidence_for(dep, None)
        known = {k: e2[k] for k in ("weather", "time", "day", "school") if e2.get(k)}
        pw = bn.congestion_dist(**known)
        na, nb = g0.nodes[S], g0.nodes[D]
        proj = C.Projector((na[1] + nb[1]) / 2, (na[2] + nb[2]) / 2)
        routes, _ = C.drive_routes(g0, S, D, pw, dict(T.ROAD_CLASS_K), proj, None)
        rb = routes["bayes"]
        out.append(_row("web GUI (server.py)", "headline 'expected (Bayes)', ASSUMED", dep, rb["minutes"], rb["km"],
                        road_names(g0, rb["path"]), note=f"all-high-congestion route {routes['high']['minutes']:.2f} min"))
        # --published (snapshot) and --published --td (--range)
        table, _, when = td_route.published_table(g0, dep, "clear", params, streets=streets)
        gp, _, _ = UP.apply_published(g0, dep, "clear", params, places=rows, streets=streets)
        path, c, _ = SR.astar(gp, S, D)
        km, cls = _km_class(gp, td_route.edges_of(gp, path))
        out.append(_row("app.py --published", "calibrated v2, snapshot", dep, c, km, road_names(gp, path), cls))
        m0 = when.hour * 60 + when.minute
        tr = td_route.td_vs_snapshot(gp, table, S, D, m0)
        km, cls = _km_class(gp, tr["edges"])
        out.append(_row("app.py --published --td", "calibrated v2, TD-Dijkstra", dep, tr["minutes"], km,
                        road_names(gp, tr["path"]), cls, rng=pred_range.describe(tr["minutes"], band).strip()))
    return out


def split_and_overlap():
    """Published-TD route: minutes within 3 km of the square vs beyond (MODEL), and km shared with measured routes."""
    import jica2012 as J12
    import places as PL
    import search as SR
    import td_route
    import ub_published as UP
    from app import published_params
    from graph import Graph, haversine_km

    g0 = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    rows = PL.load(DATA)
    params, _ = published_params(DATA)
    streets = UP.Streets(g0, rows)
    sq = g0.nodes[S]
    split, routes = {}, {}
    p0, _, _ = SR.astar(g0, S, D)
    routes["app.py default"] = td_route.edges_of(g0, p0)
    for dep in ("2026-12-23 07:30", "2026-12-23 18:00"):
        table, _, when = td_route.published_table(g0, dep, "clear", params, streets=streets)
        gp, _, _ = UP.apply_published(g0, dep, "clear", params, places=rows, streets=streets)
        m0 = when.hour * 60 + when.minute
        tr = td_route.td_vs_snapshot(gp, table, S, D, m0)
        routes[f"--published --td {dep[-5:]}"] = tr["edges"]
        t, parts = float(m0), {"within 3 km": [0.0, 0.0], "beyond 3 km": [0.0, 0.0]}
        for i in tr["edges"]:
            ra, rb, w = SR.td_lookup(table, t, "linear", td_route.GRID_MIN, td_route.OFFSET_MIN)
            mins = (1 - w) * ra[i] + w * rb[i]
            a = gp.nodes[gp.edges[i]["src"]]
            k = "within 3 km" if haversine_km(sq[1], sq[2], a[1], a[2]) <= CENTRE_KM else "beyond 3 km"
            parts[k][0] += gp.edges[i]["distance_km"]
            parts[k][1] += mins
            t += mins
        assert abs((t - m0) - tr["minutes"]) < 0.02, "edge times do not add up to the TD time"
        split[dep] = {k: dict(km=round(v[0], 2), min=round(v[1], 2), kmh=round(v[0] / v[1] * 60, 1))
                      for k, v in parts.items()}

    def und(i):
        e = g0.edges[i]
        return frozenset((e["src"], e["dst"]))

    C = UP.Corridors(g0)
    meas = {f"JICA2020 corridor {c} {d}": r for (c, d), r in C.routes.items()}
    placed, _ = J12.place_routes(g0)
    meas.update({f"JICA2012 {rt} {d}": r for (rt, d), r in placed.items()})
    overlap = {}
    for name, r in routes.items():
        mine = {und(i): g0.edges[i]["distance_km"] for i in r}
        shared = {}
        for mname, mr in meas.items():
            ms = {und(i) for i in mr}
            v = sum(x for k, x in mine.items() if k in ms)
            if v > 0.05:
                shared[mname] = round(v, 2)
        overlap[name] = dict(km=round(sum(mine.values()), 2), shared_km=shared,
                             max_shared_km=max(shared.values()) if shared else 0.0)
    return split, overlap


def published():
    """Measured / published speeds in the project (REAL as each source says), for comparison."""
    import ub_published as UP
    runs = [(c, kmh, st) for c, _, _, out, home in UP.JICA2020 for st, _, kmh in (out, home)]
    jica2020 = {"all 24 peak runs": [min(r[1] for r in runs), max(r[1] for r in runs)]}
    for c in (1, 2, 3):
        v = [r[1] for r in runs if r[0] == c]
        jica2020[f"corridor {c}"] = [min(v), max(v)]
    for per, test in (("morning", lambda st: st < "12:00"), ("evening", lambda st: st >= "12:00")):
        v = [r[1] for r in runs if test(r[2])]
        jica2020[f"{per} runs"] = [min(v), max(v)]
    with open(os.path.join(HERE, "results", "jica2012_runs.csv"), encoding="utf-8") as f:
        r12 = list(csv.DictReader(f))
    jica2012 = {}
    for key, sel in (("all 18 runs", r12), ("R-2", [r for r in r12 if r["route"] == "R-2"]),
                     ("evening runs", [r for r in r12 if r["period"] == "evening"])):
        v = [float(r["kmh"]) for r in sel]
        jica2012[key] = [min(v), max(v)]
    sp21 = [km / mn * 60 for km, mn in UP.JICA2021_OFFPEAK]
    central = [v for i, v in enumerate(sp21) if i not in (4, 5)]
    return {
        "JICA2020 (REAL, GPS car runs 2019-2020, weekday peaks, 3 central corridors 15.2-15.9 km), km/h [min, max]":
            jica2020,
        "JICA2012 (REAL 2012, Chinggis Ave / Ajilchin routes, vehicle type not stated), km/h [min, max]": jica2012,
        "JICA2021 (REAL, video car, weekday 15:00-17:00), km/h [min, max]":
            {"6 central corridors": [round(min(central), 1), round(max(central), 1)],
             "eastern bypass (corridor 3)": [round(min(sp21[4:6]), 1), round(max(sp21[4:6]), 1)]},
        "GPS2013 trunk roads, category 6 (REAL 2013, 3 cars, November), km/h weekday":
            {w: UP.GPS2013[6][w][0] for w in ("morning", "midday", "evening", "night")},
        "city figures (REAL figures, method not stated), km/h": {
            "UB2021 peak / average": [UP.UB2021_PEAK, UP.UB2021_AVG],
            "WB2019 arterial roads at peak / average": [9, 13],
            "CITY2022 rush hours": [8.9, 10.8],
            "AIRI2024 average": [12, 12],
            "ADB central Peace Avenue at peak": [5, 8]},
    }


def new_airport():
    """Is there a node for the new Chinggis Khaan airport? Graph extents + aerodromes in the downloaded places."""
    import places as PL
    out = {}
    for d in ("data_ub", "data_ub_full", "data_osm"):
        with open(os.path.join(HERE, d, "nodes.csv"), encoding="utf-8") as f:
            la = [float(r["lat"]) for r in csv.DictReader(f)]
        out[d] = dict(nodes=len(la), min_lat=min(la), max_lat=max(la),
                      nodes_south_of_47_75=sum(x < NEW_AIRPORT_LAT for x in la))
    with open(os.path.join(HERE, "data_osm_raw", "ub_places.json"), encoding="utf-8") as f:
        el = json.load(f)["elements"]
    out["aerodromes_in_ub_places_json"] = [dict(id=f"{e['type']}/{e['id']}", name_en=e["tags"].get("name:en"),
                                                center=e.get("center")) for e in el
                                           if e.get("tags", {}).get("aeroway") == "aerodrome"]
    out["airport_places_data_ub_full"] = [dict(id=r["id"], name_en=r["name_en"], node=r["node_id"],
                                               snap_m=r["snap_m"]) for r in PL.load(DATA) if r["type"] == "airport"]
    out["download_box"] = "47.80,106.65,48.00,107.15 (fetch_osm_ub.sh)"
    return out


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "summary":
        with open(OUT, encoding="utf-8") as f:
            print(f.read())
        return
    if os.path.exists(OUT):
        sys.exit(f"{OUT} exists; not overwriting (delete it by hand to recompute)")
    import warnings
    warnings.simplefilter("ignore")
    split, overlap = split_and_overlap()
    res = dict(
        note="ANALYSIS.md 14.13. Times are MODEL output (no measured trip of this route exists). Published speeds "
             "are REAL as each source says. what_if = the published-TD route length at a measured speed (arithmetic, "
             "not a prediction).",
        query=dict(start="U01 Sukhbaatar Square", end="U33 Buyant-Ukhaa Airport (place snaps 1033 m to the road)",
                   graph=DATA, departs=DEPARTS),
        modes=modes(), split_published_td=split, overlap=overlap, published=published(), new_airport=new_airport())
    td_km = next(r["km"] for r in res["modes"] if r["mode"] == "app.py --published --td")
    lo, hi = res["published"][next(k for k in res["published"] if k.startswith("JICA2020"))]["all 24 peak runs"]
    res["what_if"] = {f"{td_km} km at the JICA2020 peak-run speeds {lo}-{hi} km/h, min":
                      [round(td_km / hi * 60, 1), round(td_km / lo * 60, 1)]}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    for r in res["modes"]:
        print(f"{r['mode']:28} {r['label']:38} {r['depart'] or '-':17} {r['minutes']:6.2f} min {r['km']:6.2f} km "
              f"{r['kmh']:5.1f} km/h")
    print(json.dumps({k: res[k] for k in ("split_published_td", "overlap", "what_if")}, ensure_ascii=False, indent=1))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
