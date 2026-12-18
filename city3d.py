"""city3d.py - 3D city view: a car drives from A to B at the speeds the Bayesian network expects.

    python3 city3d.py --from "Sukhbaatar Square" --to airport --depart "2026-12-09 08:15" --weather snow --open
    python3 city3d.py --from МУИС --to "Нарантуул зах" --weather clear          # departure = now
    python3 city3d.py --data data_osm --from w28902695 --to r15638347 --out results/city3d_small.html

Writes ONE self-contained HTML file (no internet needed; plain WebGL, no libraries) with:
  - every street of the graph, coloured by its EXPECTED congestion under the network for
    this departure (green = free, red = jammed); optionally lifted in 3D by congestion;
  - place markers (blocks at real OSM place positions; the height shows the place TYPE,
    NOT the real building height - the graph has no building data);
  - the car's route, driven in simulated time. Five ways to drive it:
      Bayes  : every street at its expected time E[t_e] = sum_c P(c) t_e(c)  (what app.py
               routes on with --expected-time); this is "how fast you should be able to go";
      low / medium / high : the city at one congestion level (each has its own fastest route);
      random day : one level drawn from P(C | evidence), as a real day would be;
  - the network's numbers for the trip: evidence, P(demand), P(congestion), minutes per mode;
  - a speed profile (speed limit vs expected speed along the route).

All the network's tables are ASSUMED (no measured trips yet); the page says so.
Speeds are averages per street including the traffic-light wait (graph.py).
"""
import argparse
import base64
import csv
import datetime as dt
import json
import math
import os
import sys
import warnings
from array import array

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import calendar_ub as cal  # noqa: E402
import places as PL  # noqa: E402
import traffic_bn as BN  # noqa: E402
import trips as TR  # noqa: E402
from graph import Graph  # noqa: E402
from search import astar  # noqa: E402
from traffic import C_MAX, LEVEL, ROAD_CLASS_K, SHIFT, WEATHER, apply_conditions, edge_congestion, normalize, road_class  # noqa: E402

TEMPLATE = os.path.join(HERE, "city3d_template.html")
CLASS_ID = {"local": 0, "main": 1, "arterial": 2}
# place marker heights in metres - a VISUAL code for the place type, not building heights
MARKER_H = {"airport": 90, "railway_station": 70, "stadium": 70, "mall": 60, "square": 8, "university": 50,
            "hospital": 45, "hotel": 40, "market": 35, "theatre": 35, "museum": 30, "college": 30, "temple": 30,
            "school": 22, "kindergarten": 14, "supermarket": 12, "petrol_station": 8, "bus_station": 10}
LABEL_TYPES = {"airport", "railway_station", "stadium", "mall", "square", "university", "market", "theatre",
               "museum", "hospital", "temple"}
MAX_XY = 32000  # metres; int16 range


class Projector:
    """lat/lon -> local metres (x east, y north) around an origin (equirectangular, fine for ~40 km)."""

    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.kx = 111320.0 * math.cos(math.radians(lat0))
        self.ky = 110540.0

    def __call__(self, lat, lon):
        return (lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky


def b64(typecode, values):
    a = array(typecode, values)
    if sys.byteorder != "little":
        a.byteswap()
    return base64.b64encode(a.tobytes()).decode("ascii")


def load_geometry(folder):
    """(from, to) -> [(lat, lon), ...] street shapes, both directions (or {} if no geometry.csv)."""
    geo, path = {}, os.path.join(folder, "geometry.csv")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                pts = [tuple(map(float, p.split())) for p in r["points"].split(";")]
                geo[(r["from"], r["to"])] = pts
                geo.setdefault((r["to"], r["from"]), pts[::-1])
    return geo


def shape(g, geo, a, b):
    """Shape of the street a -> b as [(lat, lon), ...]; a straight line without geometry."""
    s = geo.get((a, b))
    if s:
        return s
    return [g.nodes[a][1:3], g.nodes[b][1:3]]


def resolve(g, rows, text):
    """Node id, place id or place name -> (node id, label). Names use the clear match if there
    is one (log_trip.confident_place), else the best fuzzy match (and say so)."""
    t = text.strip()
    for n in (t, t.upper()):
        if n in g.nodes:
            return n, f"node {n} ({g.nodes[n][0]})"
    if not rows:
        raise ValueError(f"{t!r} is not a node id and this graph has no places.csv")
    import log_trip as LT
    try:
        r = LT.confident_place(rows, t)
        note = ""
    except ValueError:
        r = PL.resolve(rows, t)[0]
        note = " (best guess - pass the place id to be sure)"
    return r["node_id"], f"{both_names(r)}{note}"


def both_names(r):
    """'Mongolian / English' (either alone if the other is missing or the same)."""
    names = [n for n in (r.get("name_mn"), r.get("name_en")) if n]
    return " / ".join(dict.fromkeys(names)) or r.get("id", "")


def evidence_for(depart, weather, time=None, day=None, school=None):
    ev = {"weather": normalize(weather, WEATHER) if weather else None, **cal.evidence(depart)}
    for k, v in (("time", time), ("day", day), ("school", school)):
        if v:
            ev[k] = v
    return ev


def route_record(g_lvl, path, proj, geo, g, level=None, k=None):
    """Per-street records of a path on a conditioned graph."""
    segs, cum = [], 0.0
    for a, b in zip(path, path[1:]):
        e = min((x for x in g_lvl.adj[a] if x["dst"] == b), key=lambda x: x["time_min"])
        cls = road_class(e["speed_kmh"], e.get("highway"))
        c = edge_congestion(e["base_congestion"], level, (k or ROAD_CLASS_K)[cls]) if level else e["congestion"]
        pts = [proj(la, lo) for la, lo in shape(g, geo, a, b)]
        segs.append(dict(road=e.get("road") or "(unnamed street)", cls=cls, limit=e["speed_kmh"],
                         km=round(e["distance_km"], 4), min=round(e["time_min"], 4),
                         kmh=round(e["distance_km"] / (e["time_min"] / 60), 1) if e["time_min"] > 0 else e["speed_kmh"],
                         c=round(c, 3), sig=e.get("signals", 0),
                         pts=[[round(x, 1), round(y, 1)] for x, y in pts]))
        cum += e["time_min"]
    km = sum(s["km"] for s in segs)
    free = sum(s["km"] / s["limit"] * 60 for s in segs)
    return dict(minutes=round(cum, 3), km=round(km, 3), free_minutes=round(free, 3),
                avg_kmh=round(km / (cum / 60), 1) if cum else 0.0, path=path, segs=segs)


def drive_routes(g, src, dst, p, k, proj, geo=None):
    """The four ways to drive (shared by the web page and the visualizer's 3D tab):
    'bayes' = fastest route on expected street times E[t_e] = sum_c P(c) t_e(c);
    'low' / 'medium' / 'high' = fastest route with the whole city at that level.
    Returns ({mode: route_record}, the expected-time graph)."""
    gexp = apply_conditions(g, by_class=True, k=k, dist=p, expected="time")
    graphs = {"bayes": gexp}
    graphs.update({l: apply_conditions(g, by_class=True, k=k, dist={x: float(x == l) for x in LEVEL}) for l in LEVEL})
    routes = {}
    for mode, gm in graphs.items():
        path, cost, _ = astar(gm, src, dst)
        if path is None:
            raise ValueError(f"no route {src} -> {dst}")
        routes[mode] = route_record(gm, path, proj, geo or {}, g, level=None if mode == "bayes" else mode, k=k)
        routes[mode]["cost"] = cost
    return routes, gexp


def build_scene(g, src, dst, ev, geo=None, rows=None, k=None, labels=("A", "B"), bn=None, source="", departure=""):
    """Everything the page needs, as a JSON-able dict. ev: weather/time/day/school (None = unknown)."""
    if src == dst:
        raise ValueError("start and end are the same road node")
    k = dict(k or ROAD_CLASS_K)
    geo = geo or {}
    bn = bn or BN.CalendarBN()
    known = {kk: ev[kk] for kk in ("weather", "time", "day", "school") if ev.get(kk)}
    p = bn.congestion_dist(**known)
    post_r = bn.posterior("demand", BN.evidence_dict(**known)) if hasattr(bn, "posterior") else None
    a, b = g.nodes[src], g.nodes[dst]
    lat0, lon0 = (a[1] + b[1]) / 2, (a[2] + b[2]) / 2
    proj = Projector(lat0, lon0)

    routes, gexp = drive_routes(g, src, dst, p, k, proj, geo)
    mix = sum(p[l] * routes[l]["minutes"] for l in LEVEL)

    # the street network, each two-way street once, coloured by expected congestion
    seg, col, base, cls, seen = array("h"), array("B"), array("B"), array("B"), set()
    for e in gexp.edges:
        key = (e["src"], e["dst"]) if e["src"] < e["dst"] else (e["dst"], e["src"])
        if key in seen:
            continue
        seen.add(key)
        pts = [proj(la, lo) for la, lo in shape(g, geo, e["src"], e["dst"])]
        cv = int(round(min(1.0, e["congestion"] / 0.95) * 255))
        bv = int(round(min(1.0, e["base_congestion"] / 0.95) * 255))
        ci = CLASS_ID[road_class(e["speed_kmh"], e.get("highway"))]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if max(abs(x1), abs(y1), abs(x2), abs(y2)) >= MAX_XY:
                continue
            seg.extend((int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))))
            col.extend((cv, cv))
            base.extend((bv, bv))
            cls.extend((ci, ci))

    pxy, pkind, plabels, kinds = array("h"), array("B"), [], sorted(MARKER_H)
    for r in rows or []:
        if r["type"] not in MARKER_H:
            continue
        x, y = proj(r["lat"], r["lon"])
        if max(abs(x), abs(y)) >= MAX_XY:
            continue
        pxy.extend((int(round(x)), int(round(y))))
        pkind.append(kinds.index(r["type"]))
        if r["type"] in LABEL_TYPES:
            plabels.append([(r.get("name_en") or PL.display_name(r))[:40], round(x), round(y), MARKER_H[r["type"]]])

    return dict(
        meta=dict(start=labels[0], end=labels[1], src=src, dst=dst, departure=departure,
                  evidence=known, unknown=[kk for kk in ("weather", "time", "day", "school") if not ev.get(kk)],
                  model=getattr(bn, "source", ""), assumed=bn.is_assumed() if hasattr(bn, "is_assumed") else True,
                  graph=source, k=k, generated=dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                  centre=[lat0, lon0]),
        p=p, p_demand=post_r, mix_minutes=round(mix, 3),
        routes=routes,
        net=dict(n=len(seg) // 4, seg=b64("h", seg), col=b64("B", col), base=b64("B", base), cls=b64("B", cls),
                 shift=dict(SHIFT), c_max=C_MAX),
        places=dict(n=len(pkind), xy=b64("h", pxy), kind=b64("B", pkind), kinds=kinds,
                    heights=[MARKER_H[t] for t in kinds], labels=plabels),
    )


def write_html(scene, path):
    with open(TEMPLATE, encoding="utf-8") as f:
        html = f.read()
    data = json.dumps(scene, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    marker = "/*__SCENE__*/null"
    if html.count(marker) != 1:
        raise RuntimeError("city3d_template.html: scene marker missing")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html.replace(marker, data))
    return path


def make(data, frm, to, depart=None, weather=None, time=None, day=None, school=None, out=None, bn=None):
    """Load the graph, build the scene and write the page. Returns (path, scene)."""
    g = Graph().load(f"{data}/nodes.csv", f"{data}/edges.csv")
    rows = PL.load(data)
    src, la = resolve(g, rows, frm)
    dst, lb = resolve(g, rows, to)
    depart = depart or dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ev = evidence_for(depart, weather, time, day, school)
    scene = build_scene(g, src, dst, ev, geo=load_geometry(data), rows=rows, labels=(la, lb), bn=bn,
                        source=os.path.basename(os.path.normpath(data)),
                        departure=cal.parse_departure(depart).strftime("%Y-%m-%d %H:%M"))
    out = out or os.path.join(HERE, "results", "city3d.html")
    return write_html(scene, out), scene


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--from", dest="frm", required=True, help="place name, place id or node id")
    ap.add_argument("--to", required=True)
    ap.add_argument("--depart", help='"YYYY-MM-DD HH:MM" (default: now); sets time, day type and school term')
    ap.add_argument("--weather", help="clear | snow | rain (default: unknown = averaged)")
    ap.add_argument("--time", choices=["off_peak", "morning_peak", "evening_peak"], help="override the time bucket")
    ap.add_argument("--day", choices=["workday", "weekend_holiday"], help="override the day type")
    ap.add_argument("--school", choices=["term", "break"], help="override the school term")
    ap.add_argument("--data", default="data_ub_full", help="graph folder (default data_ub_full)")
    ap.add_argument("--out", help="output HTML (default results/city3d.html)")
    ap.add_argument("--open", action="store_true", help="open the page in the web browser")
    a = ap.parse_args(argv)
    try:
        path, sc = make(a.data, a.frm, a.to, a.depart, a.weather, a.time, a.day, a.school, a.out)
    except (ValueError, OSError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    m, r = sc["meta"], sc["routes"]
    print(f"From: {m['start']}\nTo  : {m['end']}")
    print(f"When: {m['departure']}  evidence {m['evidence']}  unknown {m['unknown'] or '-'}")
    print("P(congestion): " + ", ".join(f"{l} {sc['p'][l]:.2f}" for l in LEVEL) + "   (ASSUMED tables)")
    for mode in ("bayes", *LEVEL):
        x = r[mode]
        print(f"  {mode:7} {x['km']:6.2f} km  {x['minutes']:6.1f} min  avg {x['avg_kmh']:5.1f} km/h")
    print(f"  speed limits only: {r['bayes']['free_minutes']:.1f} min on the Bayes route")
    print(f"wrote {path} ({os.path.getsize(path) / 1e6:.1f} MB, {sc['net']['n']} street pieces)")
    if a.open:
        import webbrowser
        webbrowser.open("file://" + os.path.abspath(path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
