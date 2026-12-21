"""server.py - the route finder as a website (Flask).

    python3 -m pip install -r requirements-web.txt
    python3 server.py                       # development: http://127.0.0.1:8000
    gunicorn -c gunicorn.conf.py server:app # production (what the Dockerfile runs)

Environment:
    UBT_DATA   graph folder (default data_ub_full)
    PORT       port to listen on (default 8000)

Endpoints:
    GET /                  the web page (web/index.html)
    GET /api/places?q=     fuzzy place search (Mongolian or English)
    GET /api/route?from=&to=&depart=&weather=[&time=&day=&school=]
                           P(congestion) and the four routes (Bayes, low, medium, high) as lat/lon
    GET /drive?<same>      the 3D drive page (city3d_template.html) for that trip
    GET /healthz           liveness check

The network's tables are ASSUMPTIONS (no measured trips); every response says so.
"""
import datetime as dt
import gzip
import json
import os
import sys
import threading
import warnings
from collections import OrderedDict

from flask import Flask, Response, jsonify, request, send_from_directory

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import calendar_ub as cal  # noqa: E402
import city3d as C  # noqa: E402
import log_trip as LT  # noqa: E402
import places as PL  # noqa: E402
import traffic_bn as BN  # noqa: E402
from app import road_names  # noqa: E402
from graph import Graph  # noqa: E402
from traffic import LEVEL, ROAD_CLASS_K, TIME, WEATHER  # noqa: E402

DATA = os.path.join(HERE, os.environ.get("UBT_DATA", "data_ub_full"))
WEB = os.path.join(HERE, "web")
UB_TZ = dt.timezone(dt.timedelta(hours=8))  # Mongolia: UTC+8, no daylight saving since 2017
MODES = ("bayes", *LEVEL)

warnings.simplefilter("ignore")  # the "assumed CPDs" warning is shown on the page instead

# ---------- data, loaded once (gunicorn --preload shares it between workers) ----------
G = Graph().load(os.path.join(DATA, "nodes.csv"), os.path.join(DATA, "edges.csv"))
ROWS = PL.load(DATA)
BY_ID = {r["id"]: r for r in ROWS}
GEO = C.load_geometry(DATA)
BNET = BN.CalendarBN()
SOURCE = os.path.basename(os.path.normpath(DATA))


class LRU:
    """Small thread-safe cache: the same trip asked twice (map, then 3D page) is computed once."""

    def __init__(self, size):
        self.size, self.d, self.lock = size, OrderedDict(), threading.Lock()

    def get(self, key, make):
        with self.lock:
            if key in self.d:
                self.d.move_to_end(key)
                return self.d[key]
        val = make()
        with self.lock:
            self.d[key] = val
            while len(self.d) > self.size:
                self.d.popitem(last=False)
        return val


ROUTE_CACHE = LRU(64)
PAGE_CACHE = LRU(6)  # 3D pages are ~3 MB each (≈0.6 MB gzipped)

app = Flask(__name__, static_folder=None)
app.json.ensure_ascii = False


class BadRequest(ValueError):
    pass


@app.errorhandler(BadRequest)
def bad_request(err):
    return jsonify(error=str(err)), 400


# ---------- helpers ----------
def place_json(r, score=None):
    out = dict(id=r["id"], name_mn=r["name_mn"], name_en=r["name_en"], type=r["type"], area=r.get("area", ""),
               lat=r["lat"], lon=r["lon"], snap_m=r["snap_m"], far=r.get("snap_warning") == "yes")
    if score is not None:
        out["score"] = score
    return out


def resolve(text, role):
    """Place id (from the autocomplete) or free text -> (node id, label, place row or None)."""
    t = (text or "").strip()
    if not t:
        raise BadRequest(f"'{role}' is missing")
    if t in G.nodes:
        return t, f"node {t} ({G.nodes[t][0]})", None
    r = BY_ID.get(t)
    if r is None:
        try:
            r = LT.confident_place(ROWS, t)
        except ValueError:
            hits = PL.search(ROWS, t, limit=1)
            if not hits:
                raise BadRequest(f"{role}: no place matches {t!r}") from None
            r = hits[0][1]
    if r["node_id"] not in G.nodes:
        raise BadRequest(f"{role}: {C.both_names(r)} is not on the {SOURCE} road graph")
    return r["node_id"], C.both_names(r), r


def choice(value, allowed, name):
    v = (value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if not v or v in ("any", "unknown", "auto"):
        return None
    if v not in allowed:
        raise BadRequest(f"{name} must be one of {', '.join(allowed)}")
    return v


def trip_args():
    """Validated query parameters shared by /api/route and /drive."""
    q = request.args
    src, la, ra = resolve(q.get("from"), "from")
    dst, lb, rb = resolve(q.get("to"), "to")
    if src == dst:
        raise BadRequest("start and end snap to the same road junction; pick places farther apart")
    depart = (q.get("depart") or "").strip() or dt.datetime.now(UB_TZ).strftime("%Y-%m-%d %H:%M")
    try:
        depart = cal.parse_departure(depart).strftime("%Y-%m-%d %H:%M")
    except ValueError as err:
        raise BadRequest(str(err)) from None
    weather = choice(q.get("weather"), WEATHER, "weather")
    tod = choice(q.get("time"), TIME, "time")
    day = choice(q.get("day"), BN.DAY, "day")
    school = choice(q.get("school"), BN.SCHOOL, "school")
    return dict(src=src, dst=dst, labels=(la, lb), places=(ra, rb), depart=depart,
                weather=weather, time=tod, day=day, school=school)


def evidence(a):
    return C.evidence_for(a["depart"], a["weather"], a["time"], a["day"], a["school"])


def trip_key(a):
    return (a["src"], a["dst"], a["depart"], a["weather"], a["time"], a["day"], a["school"])


def latlngs(path):
    """Street shapes along a path, as one [[lat, lon], ...] line per street piece."""
    return [[[round(la, 6), round(lo, 6)] for la, lo in C.shape(G, GEO, x, y)] for x, y in zip(path, path[1:])]


def compute_route(a):
    ev = evidence(a)
    known = {k: ev[k] for k in ("weather", "time", "day", "school") if ev.get(k)}
    p = BNET.congestion_dist(**known)
    p_demand = BNET.posterior("demand", BN.evidence_dict(**known))
    na, nb = G.nodes[a["src"]], G.nodes[a["dst"]]
    proj = C.Projector((na[1] + nb[1]) / 2, (na[2] + nb[2]) / 2)
    try:
        routes, _ = C.drive_routes(G, a["src"], a["dst"], p, dict(ROAD_CLASS_K), proj, GEO)
    except ValueError as err:
        raise BadRequest(str(err)) from None
    out = {}
    for mode in MODES:
        r = routes[mode]
        lines = latlngs(r["path"])
        out[mode] = dict(minutes=r["minutes"], km=r["km"], free_minutes=r["free_minutes"], avg_kmh=r["avg_kmh"],
                         roads=road_names(G, r["path"]),
                         segs=[dict(c=s["c"], kmh=s["kmh"], road=s["road"], line=ln)
                               for s, ln in zip(r["segs"], lines)])
    return dict(
        start=dict(label=a["labels"][0], node=a["src"], lat=na[1], lon=na[2],
                   place=place_json(a["places"][0]) if a["places"][0] else None),
        end=dict(label=a["labels"][1], node=a["dst"], lat=nb[1], lon=nb[2],
                 place=place_json(a["places"][1]) if a["places"][1] else None),
        departure=a["depart"], evidence=known,
        unknown=[k for k in ("weather", "time", "day", "school") if not ev.get(k)],
        p=p, p_demand=p_demand, mix_minutes=round(sum(p[l] * routes[l]["minutes"] for l in LEVEL), 2),
        routes=out, model=BNET.source, assumed=BNET.is_assumed(), warning=BN.ASSUMED_WARNING, graph=SOURCE,
    )


def compute_page(a):
    scene = C.build_scene(G, a["src"], a["dst"], evidence(a), geo=GEO, rows=ROWS, labels=a["labels"], bn=BNET,
                          source=SOURCE, departure=a["depart"])
    with open(C.TEMPLATE, encoding="utf-8") as f:
        html = f.read()
    data = json.dumps(scene, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = html.replace("/*__SCENE__*/null", data, 1).encode("utf-8")
    return html, gzip.compress(html, 6)


def cached(resp, seconds):
    resp.headers["Cache-Control"] = f"public, max-age={seconds}"
    return resp


# ---------- routes ----------
@app.get("/")
def index():
    return cached(send_from_directory(WEB, "index.html"), 300)


@app.get("/static/<path:name>")
def static_file(name):
    return cached(send_from_directory(os.path.join(WEB, "static"), name), 3600)


@app.get("/healthz")
def healthz():
    return jsonify(ok=True, graph=SOURCE, nodes=len(G.nodes), places=len(ROWS))


@app.get("/api/places")
def api_places():
    q = (request.args.get("q") or "").strip()[:80]
    try:
        limit = max(1, min(int(request.args.get("limit", 10)), 25))
    except ValueError:
        limit = 10
    if not q:
        return jsonify(results=[])
    hits = PL.search(ROWS, q, limit=limit)
    return cached(jsonify(results=[place_json(r, s) for s, r in hits]), 3600)


@app.get("/api/meta")
def api_meta():
    now = dt.datetime.now(UB_TZ).strftime("%Y-%m-%d %H:%M")
    return jsonify(graph=SOURCE, places=len(ROWS), now=now, weather=WEATHER, time=TIME, day=BN.DAY,
                   school=BN.SCHOOL, warning=BN.ASSUMED_WARNING,
                   centre=[sum(r["lat"] for r in ROWS) / len(ROWS), sum(r["lon"] for r in ROWS) / len(ROWS)])


@app.get("/api/route")
def api_route():
    a = trip_args()
    return cached(jsonify(ROUTE_CACHE.get(trip_key(a), lambda: compute_route(a))), 600)


@app.get("/drive")
def drive():
    try:
        a = trip_args()
    except BadRequest as err:
        return Response(f"Bad request: {err}", status=400, mimetype="text/plain")
    html, gz = PAGE_CACHE.get(trip_key(a), lambda: compute_page(a))
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        resp = Response(gz, mimetype="text/html")
        resp.headers["Content-Encoding"] = "gzip"
    else:
        resp = Response(html, mimetype="text/html")
    resp.headers["Vary"] = "Accept-Encoding"
    return cached(resp, 600)


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return resp


@app.errorhandler(404)
def not_found(_):
    if request.path.startswith("/api/"):
        return jsonify(error="not found"), 404
    return Response("Not found", status=404, mimetype="text/plain")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 8000)), debug=False)
