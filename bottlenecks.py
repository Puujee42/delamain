"""bottlenecks.py - optional overlay of the 5 JICA-measured slow sections (ANALYSIS.md 14.7). UNVALIDATED.

    python3 bottlenecks.py build     # map the sections to graph edges -> results/bottlenecks14_jica.json
    python3 bottlenecks.py effect    # what the overlay changes on central test queries (no accuracy claim)
    python3 app.py --data data_ub_full --published --td --bottlenecks --from-place "Зайсан" \\
                   --to-place "Сүхбаатарын талбай" --depart "2026-12-23 17:30"

What it does: on the graph edges of each section (named street + direction + longitude range, exactly as
ub_published.JICA2020_SEGMENTS places them; nothing else), during the run window in which JICA measured the
section, on workdays, each edge's expected time becomes max(model time, edge km / measured km/h). The speed is
CAPPED, never raised. Outside the windows, on weekends and on every other street nothing changes.

Why UNVALIDATED: these 5 numbers are the only measurements of the sections, they were chosen by JICA because they
were slow, and they come from one summer weekday; there is no independent measurement to test the overlay on. It is
not fitted and not generalised to other streets. Report what it changes, never an accuracy gain.

REAL source: JICA Study Team, final report (Mongolian, 2022), Figures 3.45-3.46: section speeds inside the GPS
runs of 2020-09-17 (Thursday) (see ub_published.SOURCES, id JICA2020).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

RES = os.path.join(HERE, "results")
OVERLAY_FILE = os.path.join(RES, "bottlenecks14_jica.json")
GRAPHS = ("data_ub_full", "data_osm")
DAY_TYPES = ("workday",)
SOURCE = ("JICA Study Team, Basic study on strengthening Ulaanbaatar's road transport infrastructure, final report "
          "(Mongolian, 2022), Figures 3.45-3.46: section speeds within the GPS runs of 2020-09-17 (Thursday); "
          "https://openjicareport.jica.go.jp/pdf/12367595.pdf")


# ----------------------------- the overlay -----------------------------
def _window(sec):
    h0, m0 = map(int, sec["window"][0].split(":"))
    h1, m1 = map(int, sec["window"][1].split(":"))
    return h0 * 60 + m0, h1 * 60 + m1


def load(path, g, data):
    """Load the overlay for graph folder `data` and resolve its edges on g (by src, dst and road name).
    Returns {"file", "graph", "sections": [... with "idx" (edge indices) ...]}; ValueError if it does not fit g."""
    name = os.path.basename(os.path.normpath(data))
    with open(path, encoding="utf-8") as f:
        ov = json.load(f)
    if ov.get("overlay") != "jica_bottlenecks":
        raise ValueError(f"{path}: not a bottleneck overlay file")
    if name not in ov.get("graphs", {}):
        raise ValueError(f"{path} has no edge mapping for {name!r} (only {', '.join(sorted(ov.get('graphs', {})))})")
    where = {}
    for i, e in enumerate(g.edges):
        where.setdefault((e["src"], e["dst"], e["road"]), []).append(i)
    secs = []
    for sec, mapping in zip(ov["sections"], ov["graphs"][name]):
        idx = []
        for x in mapping["edges"]:
            hit = where.get((x["src"], x["dst"], x["road"]))
            if not hit:
                raise ValueError(f"{path}: edge {x['src']} -> {x['dst']} ({x['road']}) is not in {name}")
            idx += hit
        secs.append({**sec, "idx": idx, "km": [g.edges[i]["distance_km"] for i in idx]})
    return {"file": path, "graph": name, "sections": secs, "status": ov.get("status")}


def floors(g, ov, minute, day):
    """{edge index: minimum minutes} of the sections active at clock `minute` on day type `day`."""
    out = {}
    if day not in DAY_TYPES:
        return out
    m = int(minute) % 1440
    for sec in ov["sections"]:
        a, b = _window(sec)
        if a <= m < b:
            for i, km in zip(sec["idx"], sec["km"]):
                out[i] = max(out.get(i, 0.0), g.round_time(km / sec["kmh"] * 60))
    return out


def apply_snapshot(g, ov, minute, day):
    """--published weights (speeds frozen at the departure minute): cap in place."""
    for i, t in floors(g, ov, minute, day).items():
        if g.edges[i]["time_min"] < t:
            g.edges[i]["time_min"] = t
    return g


def apply_table(table, g, ov, day, grid_min=10, offset_min=5):
    """TD table (rows at slot centres k * 10 + 5): a capped copy; rows whose centre is outside every window are
    shared, not copied. Linear interpolation between slot centres ramps the cap in and out over <= 10 min."""
    out = []
    for k, row in enumerate(table):
        fl = floors(g, ov, k * grid_min + offset_min, day)
        if not fl:
            out.append(row)
            continue
        row = list(row)
        for i, t in fl.items():
            if row[i] < t:
                row[i] = t
        out.append(row)
    return out


def describe(ov):
    s = "; ".join(f"{x['road']} {x['dir']}bound {x['window'][0]}-{x['window'][1]} <= {x['kmh']} km/h" for x in ov["sections"])
    return (f"bottleneck overlay {os.path.relpath(ov['file'], HERE)} (UNVALIDATED; workdays only): {s} | source JICA2020 "
            "Figs 3.45-3.46, one summer weekday")


def warn(out=sys.stderr):
    print("WARNING: --bottlenecks is UNVALIDATED: 5 section speeds JICA chose because they were slow, from one day; it "
          "cannot be tested out of sample (ANALYSIS.md 14.7).", file=out)


# ----------------------------- build -----------------------------
def cmd_build():
    if os.path.exists(OVERLAY_FILE):
        print(f"{OVERLAY_FILE} exists; not overwritten")
        return
    import places as PL
    import ub_published as UP
    from graph import Graph
    sections = [{"road": road, "dir": d, "lon_range": list(lon), "measured_in_corridor": corr, "window": [st, en],
                 "kmh": v, "published_km": km, "date": UP.JICA2020_DATE["summer"], "day_type": "workday",
                 "source": SOURCE}
                for road, d, lon, corr, st, en, v, km, role in UP.JICA2020_SEGMENTS]
    graphs = {}
    for data in GRAPHS:
        g = Graph().load(f"{data}/nodes.csv", f"{data}/edges.csv")
        S, R = UP.Streets(g, PL.load(data)), UP.Corridors(g)
        assert len(R.segs) == len(sections)
        maps = []
        for sec, sg in zip(sections, R.segs):
            assert (sg["road"], sg["dir"], sg["start"]) == (sec["road"], sec["dir"], sec["window"][0])
            edges = [{"src": g.edges[i]["src"], "dst": g.edges[i]["dst"], "road": g.edges[i]["road"],
                      "highway": g.edges[i].get("highway"), "km": round(g.edges[i]["distance_km"], 4),
                      "dist_centre_km": round(float(S.dcen[i]), 2)} for i in sg["idx"]]
            srcs, dsts = {e["src"] for e in edges}, {e["dst"] for e in edges}
            maps.append({"edges": edges, "mapped_km": round(sum(e["km"] for e in edges), 3),
                         "chains": len(srcs - dsts), "chain_starts": sorted(srcs - dsts), "chain_ends": sorted(dsts - srcs),
                         "on_jica_routes": sorted(f"c{c} {d}" for (c, d), r in R.routes.items() if set(sg["idx"]) & set(r))})
        graphs[data] = maps
    with open(OVERLAY_FILE, "w", encoding="utf-8") as f:
        json.dump({"overlay": "jica_bottlenecks", "status": "unvalidated",
                   "note": "Section speeds JICA measured inside its 2020-09-17 runs (REAL). Applied as a speed CAP on the "
                           "listed edges during the run window, workdays only. Not fitted, not generalised, not "
                           "testable out of sample (ANALYSIS.md 14.7).",
                   "sections": sections, "graphs": graphs}, f, ensure_ascii=False, indent=1)
    print(f"wrote {OVERLAY_FILE}")
    show_mapping()


def show_mapping():
    with open(OVERLAY_FILE, encoding="utf-8") as f:
        ov = json.load(f)
    for data, maps in ov["graphs"].items():
        print(f"\n{data}:")
        for sec, m in zip(ov["sections"], maps):
            print(f"  {sec['road']} {sec['dir']}bound {sec['window'][0]}-{sec['window'][1]}, {sec['kmh']} km/h "
                  f"(published {sec['published_km']} km): {len(m['edges'])} edges, {m['mapped_km']:.2f} km, {m['chains']} "
                  f"chain(s) {list(zip(m['chain_starts'], m['chain_ends']))}, "
                  f"{min(e['dist_centre_km'] for e in m['edges']):.1f}-{max(e['dist_centre_km'] for e in m['edges']):.1f} km "
                  f"from the square, {sorted({e['highway'] for e in m['edges']})}, on JICA routes {m['on_jica_routes'] or 'none'}")


# ----------------------------- effect on central queries -----------------------------
EFFECT_DATA = "data_ub_full"
EFFECT_SEED, EFFECT_PLACES, EFFECT_RADIUS_KM = 14, 40, 4.0
EFFECT_DEPARTS = [("2026-12-23 07:15", "in window"), ("2026-12-23 07:45", "in window"), ("2026-12-23 17:15", "in window"),
                  ("2026-12-23 17:45", "in window"), ("2026-12-23 18:15", "in window"),
                  ("2026-12-23 12:00", "control: no window"), ("2026-12-23 21:00", "control: no window"),
                  ("2026-12-26 17:45", "control: Saturday")]
_E = {}


def _effect_setup():
    import places as PL
    import ub_published as UP
    from graph import Graph
    g = Graph().load(f"{EFFECT_DATA}/nodes.csv", f"{EFFECT_DATA}/edges.csv")
    rows = PL.load(EFFECT_DATA)
    near, seen = [], set()
    for r in sorted(rows, key=lambda r: r["id"]):
        if UP.haversine_km(float(r["lat"]), float(r["lon"]), *UP.CENTER) < EFFECT_RADIUS_KM and r["node_id"] not in seen:
            seen.add(r["node_id"])
            near.append(r)
    rng = np.random.default_rng(EFFECT_SEED)
    pick = [near[i] for i in sorted(rng.choice(len(near), EFFECT_PLACES, replace=False))]
    _E.update(g=g, rows=rows, S=UP.Streets(g, rows), P=UP.load_params(), pick=pick, ov=load(OVERLAY_FILE, g, EFFECT_DATA))


def _effect_one(dep):
    import search as SR
    import td_route as TDR
    g, ov = _E["g"], _E["ov"]
    T, ev, when = TDR.published_table(g, dep, "clear", _E["P"], streets=_E["S"])
    T2 = apply_table(T, g, ov, ev["day"])
    m0 = when.hour * 60 + when.minute
    capped = set(i for sec in ov["sections"] for i in sec["idx"])
    out = []
    for a in _E["pick"]:
        for b in _E["pick"]:
            if a is b:
                continue
            _, e1, t1, _ = SR.td_dijkstra(g, a["node_id"], b["node_id"], m0, T)
            _, e2, t2, _ = SR.td_dijkstra(g, a["node_id"], b["node_id"], m0, T2)
            if e1 is None:
                continue
            out.append({"depart": dep, "day": ev["day"], "from": a["id"], "to": b["id"], "plain_min": t1, "overlay_min": t2,
                        "plain_route_on_overlay_km": float(sum(g.edges[i]["distance_km"] for i in e1 if i in capped)),
                        "plain_route_timed_with_overlay_min": SR.td_drive(e1, m0, T2),
                        "route_changed": e1 != e2, "added_min": t2 - t1})
    return out


EFFECT_WORKERS = 2      # one data_ub_full TD table peaks at ~2.4 GB: 8 parallel workers do not fit in 15 GB RAM


def cmd_effect():
    import csv
    import multiprocessing as mp
    outs = [os.path.join(RES, f) for f in ("bottlenecks14_effect.json", "bottlenecks14_effect_queries.csv")]
    if any(os.path.exists(p) for p in outs):
        print(f"{' / '.join(outs)} exist; not overwritten")
        return
    _effect_setup()
    with mp.get_context("fork").Pool(EFFECT_WORKERS, maxtasksperchild=1) as P:
        rows = [r for rr in P.map(_effect_one, [d for d, _ in EFFECT_DEPARTS], chunksize=1) for r in rr]
    label = dict(EFFECT_DEPARTS)
    summ = []
    for dep, lab in EFFECT_DEPARTS:
        rr = [r for r in rows if r["depart"] == dep]
        add = np.array([r["added_min"] for r in rr])
        uses = np.array([r["plain_route_on_overlay_km"] > 0 for r in rr])
        chg = add > 1e-9
        s = {"depart": dep, "kind": lab, "queries": len(rr), "plain_route_uses_overlay_edges": int(uses.sum()),
             "time_changed": int(chg.sum()), "route_changed": int(sum(r["route_changed"] for r in rr)),
             "mean_added_min_all": float(add.mean()), "mean_added_min_changed": float(add[chg].mean()) if chg.any() else 0.0,
             "max_added_min": float(add.max()),
             "max_added_pct": float(max(r["added_min"] / r["plain_min"] for r in rr) * 100),
             "route_change_saves_min_vs_keeping_plain_route": float(np.mean(
                 [r["plain_route_timed_with_overlay_min"] - r["overlay_min"] for r in rr if r["route_changed"]] or [0.0]))}
        summ.append(s)
        print(f"{dep} ({lab:20}) {s['queries']} queries: plain route uses overlay edges {s['plain_route_uses_overlay_edges']:4}, "
              f"time changed {s['time_changed']:4}, route changed {s['route_changed']:4}; added min: mean {s['mean_added_min_all']:.2f} "
              f"(changed only {s['mean_added_min_changed']:.2f}), max {s['max_added_min']:.2f} ({s['max_added_pct']:.0f}%)")
    corr = corridor_effect()
    for c in corr:
        print(f"   JICA route c{c['corridor']} {c['dir']} {c['depart']}: {c['plain_min']:.1f} -> {c['overlay_min']:.1f} min "
              f"({c['added_min']:+.1f}); {c['overlay_km']:.2f} km of overlay edges on the route")
    with open(os.path.join(RES, "bottlenecks14_effect_queries.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(RES, "bottlenecks14_effect.json"), "w", encoding="utf-8") as f:
        json.dump({"note": "UNVALIDATED overlay: what it changes on central test queries (TD-Dijkstra, data_ub_full, "
                           f"{EFFECT_PLACES} places sampled with seed {EFFECT_SEED} within {EFFECT_RADIUS_KM} km of Sukhbaatar "
                           "Square, all ordered pairs). No accuracy claim: there is no independent measurement.",
                   "summary": summ, "jica_routes": corr, "places": [p["id"] for p in _E["pick"]]}, f, indent=1)
    print("wrote results/bottlenecks14_effect.json, bottlenecks14_effect_queries.csv")


def corridor_effect():
    """The fixed JICA corridor routes that pass an overlay street, driven at the windows' starts: minutes added."""
    import search as SR
    import td_route as TDR
    import ub_published as UP
    g, ov = _E["g"], _E["ov"]
    R = UP.Corridors(g)
    capped = set(i for sec in ov["sections"] for i in sec["idx"])
    out = []
    for dep in ("2026-12-23 07:00", "2026-12-23 17:00"):
        T, ev, when = TDR.published_table(g, dep, "clear", _E["P"], streets=_E["S"])
        T2 = apply_table(T, g, ov, ev["day"])
        m0 = when.hour * 60 + when.minute
        for (c, d), route in sorted(R.routes.items()):
            km = float(sum(g.edges[i]["distance_km"] for i in route if i in capped))
            if km:
                t1, t2 = SR.td_drive(route, m0, T), SR.td_drive(route, m0, T2)
                out.append({"corridor": c, "dir": d, "depart": dep[-5:], "overlay_km": km, "plain_min": t1,
                            "overlay_min": t2, "added_min": t2 - t1})
    return out


def main(argv=None):
    cmd = (argv or sys.argv[1:] or ["build"])[0]
    cmds = {"build": cmd_build, "show": show_mapping, "effect": cmd_effect}
    if cmd in cmds:
        cmds[cmd]()
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
