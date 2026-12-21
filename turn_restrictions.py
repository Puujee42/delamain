"""turn_restrictions.py - OpenStreetMap turn restrictions on the project graphs (ANALYSIS.md 14.12).

    python3 turn_restrictions.py map      # map the restrictions to graph edge pairs -> results/turns14_mapping*.{json,csv}
    python3 turn_restrictions.py audit    # 14.7 central query set: plain TD routes vs restriction-aware TD routes
                                          #   -> results/turns14_audit.json, results/turns14_queries.csv
    python3 app.py --data data_ub_full --published --td --turn-restrictions --from-place ... --to-place ... --depart ...

Every writer refuses to overwrite its outputs.

SOURCE (REAL, crowd-sourced): OpenStreetMap contributors, relations type=restriction*, read-only Overpass query of
2026-12-20 (osm_base 2026-12-20T12:51:58Z) over 47.77-48.08 N, 106.60-107.17 E, saved unchanged in RAW below.
The downloaded street files (data_osm_raw/*.osm) contain no relations, so no graph had restrictions before.

Kept types: no_left_turn, no_right_turn, no_straight_on, no_u_turn, only_left_turn, only_right_turn,
only_straight_on. A time-limited restriction (restriction:conditional, or hour_on/day_on) is applied only when its
tags give hours that parse here; otherwise it is ignored and counted. Exceptions (except=...) that name motorcar are
ignored for cars; other exceptions (psv, bicycle, ...) do not affect cars.

How a restriction becomes graph turns:
  * via node: the graph node at the via node's coordinates (rounded to 6 decimals, as make_ub_graph / osm_to_graph
    place junctions). FROM edges = edges into that node whose last street piece lies on the from way; TO edges = edges
    out of it whose first piece lies on the to way. data_ub_full: the piece is read from geometry.csv (every OSM shape
    point); data_osm: the edge's osm_way_id.
  * no_*: the pairs (FROM edge, TO edge) are forbidden. only_*: every (FROM edge, other edge out of the node) is
    forbidden, U-turn included.
  * via way: FROM edge, then the edges along the via way, then the TO edge: a forbidden sequence of 3+ edges.
  The turn's label (left / right / straight) is OSM's; it is not re-checked against the geometry.

The restriction-aware search (td_dijkstra_turns) is search.td_dijkstra with one change: a move is skipped when it
would complete a forbidden sequence. search.td_dijkstra itself is not modified. Labels are the street just driven,
extended by the previous streets only while they are the start of a forbidden sequence of 3+ edges, so with no
such sequence the search is the same as td_dijkstra on the allowed moves.
"""
import csv
import hashlib
import heapq
import itertools
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

RES = os.path.join(HERE, "results")
RAW = os.path.join(HERE, "data_osm_raw", "restrictions_2026-12-20", "ub_restrictions_all.osm")
RAW_SHA256 = "618673433d1d787b8db4e02d47450cba06ac4b49c0a94584b6da2cd0fc033555"
OSM_BASE = "2026-12-20T12:51:58Z"
KEEP = ("no_left_turn", "no_right_turn", "no_straight_on", "no_u_turn", "only_left_turn", "only_right_turn",
        "only_straight_on")
GRAPHS = ("data_ub_full", "data_osm")
OUT_MAP_JSON = os.path.join(RES, "turns14_mapping.json")
OUT_MAP_CSV = os.path.join(RES, "turns14_mapping_{data}.csv")
OUT_AUDIT = os.path.join(RES, "turns14_audit.json")
OUT_QUERIES = os.path.join(RES, "turns14_queries.csv")
DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]


WAY_TAGS = {}


def key6(lat, lon):
    return (round(float(lat), 6), round(float(lon), 6))


# ----------------------------- parsing -----------------------------
def parse_osm(path=RAW):
    """(relations, ways {id: [node ids]}, nodes {id: (lat, lon)}) from the saved Overpass answer."""
    root = ET.parse(path).getroot()
    nodes = {n.get("id"): (float(n.get("lat")), float(n.get("lon"))) for n in root.findall("node")}
    ways = {w.get("id"): [x.get("ref") for x in w.findall("nd")] for w in root.findall("way")}
    global WAY_TAGS
    WAY_TAGS = {w.get("id"): {t.get("k"): t.get("v") for t in w.findall("tag")} for w in root.findall("way")}
    rels = []
    for r in root.findall("relation"):
        rels.append({"id": r.get("id"), "tags": {t.get("k"): t.get("v") for t in r.findall("tag")},
                     "members": [(m.get("type"), m.get("ref"), m.get("role")) for m in r.findall("member")]})
    return rels, ways, nodes


COND = re.compile(r"^\s*(\w+)\s*@\s*\(?\s*([A-Z][a-z](?:-[A-Z][a-z])?)\s+(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*\)?\s*$")


def parse_condition(s):
    """'only_straight_on @ (Mo-Su 08:00-20:00)' -> (kind, {weekday 0..6}, start minute, end minute); None if the
    form is not this simple one (days range + one time range)."""
    m = COND.match(s or "")
    if not m:
        return None
    kind, days, h1, m1, h2, m2 = m.groups()
    d = days.split("-")
    if any(x not in DAYS for x in d):
        return None
    a, b = DAYS.index(d[0]), DAYS.index(d[-1])
    wd = set(range(a, b + 1)) if a <= b else set(range(a, 7)) | set(range(0, b + 1))
    return kind, wd, int(h1) * 60 + int(m1), int(h2) * 60 + int(m2)


def restrictions(rels):
    """Normalised list: {id, kind, when (None = always, else (weekdays, start, end)), from, via (type, id), to,
    skip (reason or None)}. Counts every relation exactly once."""
    out = []
    for r in rels:
        t, mem = r["tags"], r["members"]
        d = {"id": r["id"], "kind": t.get("restriction"), "when": None, "skip": None,
             "from": [ref for ty, ref, ro in mem if ro == "from" and ty == "way"],
             "to": [ref for ty, ref, ro in mem if ro == "to" and ty == "way"],
             "via": [(ty, ref) for ty, ref, ro in mem if ro == "via"],
             "conditional": any(k.startswith("restriction:conditional") or k in ("hour_on", "hour_off", "day_on",
                                                                                 "day_off") for k in t)}
        if t.get("type") != "restriction":
            d["skip"] = f"type={t.get('type')} (not for all vehicles)"
        elif "except" in t and "motorcar" in t["except"].split(";"):
            d["skip"] = "except=motorcar"
        if d["kind"] is None and "restriction:conditional" in t:
            c = parse_condition(t["restriction:conditional"])
            if c is None:
                d["skip"] = d["skip"] or "conditional without parsable hours"
            else:
                d["kind"], d["when"] = c[0], c[1:]
        elif d["conditional"]:
            d["skip"] = d["skip"] or "time condition not parsed (restriction plus a condition, or hour_on/day_on)"
        if d["skip"] is None:
            if d["kind"] not in KEEP:
                d["skip"] = f"type {d['kind']} not kept"
            elif not d["from"] or not d["to"] or len(d["via"]) != 1:
                d["skip"] = "missing from/to/via member"
        out.append(d)
    return out


# ----------------------------- graph side -----------------------------
def graph_meta(g, data):
    """Per g.edges index: shape points (data_ub_full) and OSM way id (data_osm); node by rounded coordinates."""
    at = {key6(la, lo): n for n, (_, la, lo) in g.nodes.items()}
    pts, way = [None] * len(g.edges), [None] * len(g.edges)
    gp = os.path.join(HERE, data, "geometry.csv")
    if os.path.exists(gp):
        geo = {}
        with open(gp, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                geo[(r["from"], r["to"])] = [key6(*p.split()) for p in r["points"].split(";")]
        for i, e in enumerate(g.edges):
            p = geo.get((e["src"], e["dst"]))
            pts[i] = p if p is not None else (geo[(e["dst"], e["src"])][::-1] if (e["dst"], e["src"]) in geo else None)
    with open(os.path.join(HERE, data, "edges.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if rows and "osm_way_id" in rows[0]:
        i = 0
        for r in rows:            # the same order as Graph._add_road pushes edges
            if int(r["blocked"]) == 1:
                continue
            for a, b in ((r["from"], r["to"]),) + (((r["to"], r["from"]),) if int(r["oneway"]) == 0 else ()):
                assert (g.edges[i]["src"], g.edges[i]["dst"]) == (a, b)
                way[i] = r["osm_way_id"]
                i += 1
    out_idx, in_idx = {}, {}
    for i, e in enumerate(g.edges):
        out_idx.setdefault(e["src"], []).append(i)
        in_idx.setdefault(e["dst"], []).append(i)
    return {"at": at, "pts": pts, "way": way, "out": out_idx, "in": in_idx}


def _pairs(wnodes, nodes):
    ks = [key6(*nodes[n]) for n in wnodes if n in nodes]
    return {(a, b) for a, b in zip(ks, ks[1:])} | {(b, a) for a, b in zip(ks, ks[1:])}


def _on_way(meta, i, wid, wpairs, piece):
    """Does edge i lie on way wid at its 'last' / 'first' piece ('all' = every piece)?"""
    if meta["pts"][i] is not None:
        p = meta["pts"][i]
        segs = {"last": [(p[-2], p[-1])], "first": [(p[0], p[1])], "all": list(zip(p, p[1:]))}[piece]
        return all(s in wpairs for s in segs)
    return meta["way"][i] == wid


def _why(g, meta, wid, wpairs, v, role, ways, nodes):
    """Why the from / to way has no usable edge at the via node v."""
    if not any(_on_way(meta, i, wid, wpairs, "first") or _on_way(meta, i, wid, wpairs, "last")
               for i in range(len(g.edges))):
        return f"{role} way not in the graph (highway={WAY_TAGS.get(wid, {}).get('highway')})"
    if v not in {meta["at"].get(key6(*nodes[n])) for n in ways[wid] if n in nodes}:
        return f"via is not on the {role} way (OSM relation error)"
    other = "out of" if role == "from" else "into"
    return f"{role} way only runs {other} the via in the graph (oneway against the restriction: OSM inconsistency)"


def map_one(g, meta, r, ways, nodes):
    """Mapped restriction: {id, kind, when, status 'ok'|'fail', reason, seqs [[edge, ...], ...], via node id}."""
    res = {"id": r["id"], "kind": r["kind"], "when": r["when"], "status": "fail", "reason": r["skip"], "seqs": [],
           "via_node": None}
    if r["skip"]:
        return res
    fw, tw = r["from"][0], r["to"][0]
    if fw not in ways or tw not in ways:
        res["reason"] = "member way missing from the download"
        return res
    vt, vid = r["via"][0]
    if vt == "node":
        if vid not in nodes or key6(*nodes[vid]) not in meta["at"]:
            res["reason"] = "via node is not a graph node"
            return res
        v = meta["at"][key6(*nodes[vid])]
        chains = [[]]
        start = end = v
    else:
        vw = ways.get(vid)
        if not vw:
            res["reason"] = "via way missing from the download"
            return res
        ends = [vw[0], vw[-1]]
        # the from way touches one end of the via way, the to way the other
        fe = [n for n in ends if n in ways[fw]]
        te = [n for n in ends if n in ways[tw]]
        if not fe or not te or any(key6(*nodes[n]) not in meta["at"] for n in fe[:1] + te[:1]):
            res["reason"] = "via way ends are not graph nodes on the from / to ways"
            return res
        start, end = meta["at"][key6(*nodes[fe[0]])], meta["at"][key6(*nodes[te[0]])]
        vp = _pairs(vw, nodes)
        chain, u, seen = [], start, {start}
        while u != end:
            nxt = [i for i in meta["out"].get(u, []) if _on_way(meta, i, vid, vp, "all") and g.edges[i]["dst"] not in seen]
            if len(nxt) != 1:
                res["reason"] = "via way does not map to one chain of graph edges"
                return res
            chain.append(nxt[0])
            u = g.edges[nxt[0]]["dst"]
            seen.add(u)
        chains = [chain]
        v = end
    fp, tp = _pairs(ways[fw], nodes), _pairs(ways[tw], nodes)
    frm = [i for i in meta["in"].get(start, []) if _on_way(meta, i, fw, fp, "last")]
    to = [i for i in meta["out"].get(end, []) if _on_way(meta, i, tw, tp, "first")]
    if not frm:
        res["reason"] = _why(g, meta, fw, fp, start, "from", ways, nodes)
        return res
    if not to:
        res["reason"] = _why(g, meta, tw, tp, end, "to", ways, nodes)
        return res
    if r["kind"].startswith("only_"):
        to = [i for i in meta["out"].get(end, []) if i not in set(to)]
    res["seqs"] = sorted({tuple([a] + c + [b]) for a in frm for c in chains for b in to})
    res["status"], res["reason"], res["via_node"] = "ok", None, v
    if not res["seqs"]:
        res["status"], res["reason"] = "ok", "only_* with no other exit: nothing to forbid"
    return res


def map_graph(g, data, path=RAW):
    rels, ways, nodes = parse_osm(path)
    meta = graph_meta(g, data)
    return [map_one(g, meta, r, ways, nodes) for r in restrictions(rels)]


# ----------------------------- the forbidden turns -----------------------------
class Turns:
    """Forbidden edge sequences, each with an optional time window (weekdays, start minute, end minute) that is
    checked at the clock minute the car reaches the via (the end of the sequence's first edge)."""

    def __init__(self, mapped):
        self.pair, self.pair_when, self.long = {}, {}, []
        for m in mapped:
            if m["status"] != "ok":
                continue
            for s in m["seqs"]:
                s = tuple(s)
                if len(s) == 2 and m["when"] is None:
                    self.pair.setdefault(s[0], set()).add(s[1])
                elif len(s) == 2:
                    self.pair_when.setdefault(s[0], []).append((s[1], tuple(m["when"]), m["id"]))
                else:
                    self.long.append((s, None if m["when"] is None else tuple(m["when"]), m["id"]))
        self.prefixes = {s[:k] for s, _, _ in self.long for k in range(2, len(s))}
        self.ids = {}
        for m in mapped:
            for s in m["seqs"] if m["status"] == "ok" else []:
                self.ids.setdefault(tuple(s), m["id"])

    @staticmethod
    def active(when, minute, weekday):
        if when is None:
            return True
        wd, a, b = when
        m = minute % 1440
        return weekday in wd and (a <= m < b if a <= b else m >= a or m < b)

    def forbidden_pair(self, e_in, e_out, minute, weekday):
        if e_out in self.pair.get(e_in, ()):
            return True
        return any(o == e_out and self.active(w, minute, weekday) for o, w, _ in self.pair_when.get(e_in, ()))

    def violations(self, edges, arrive, weekday):
        """[(position, relation id, sequence)] of forbidden sequences on a route; arrive[k] = clock minute at the end
        of edges[k]."""
        out = []
        for k in range(len(edges) - 1):
            if self.forbidden_pair(edges[k], edges[k + 1], arrive[k], weekday):
                s = (edges[k], edges[k + 1])
                rid = self.ids.get(s) or next(r for o, w, r in self.pair_when.get(edges[k], ()) if o == edges[k + 1])
                out.append((k, rid, s))
        for s, w, rid in self.long:
            L = len(s)
            for k in range(len(edges) - L + 1):
                if tuple(edges[k:k + L]) == s and self.active(w, arrive[k], weekday):
                    out.append((k, rid, s))
        return out


def arrivals(edges, depart_min, table, **kw):
    """Clock minute at the end of each edge of a fixed route (search.td_drive, step by step)."""
    import search as SR
    m, out = float(depart_min), []
    for e in edges:
        m += SR.td_edge_minutes(table, e, m, **kw)
        out.append(m)
    return out


# ----------------------------- restriction-aware TD search -----------------------------
def td_dijkstra_turns(g, start, goal, depart_min, table, turns, weekday, interp="linear", grid_min=10, offset_min=5.0,
                      no_uturn=True):
    """search.td_dijkstra over (street just driven [+ the streets before it while they start a forbidden sequence])
    with every forbidden sequence of `turns` skipped. Same return value: (node path, edge indices, minutes, labels
    expanded); (None, None, inf, n) if no legal route exists."""
    import search as SR
    if start == goal:
        return [start], [], 0.0, 0
    src, dst, out = SR._td_index(g)
    t0 = float(depart_min)
    tie = itertools.count()
    pq = [(t0, next(tie), -1)]
    best, par, done, expanded = {}, {}, set(), 0
    long_ = bool(turns.long)
    while pq:
        t, _, s = heapq.heappop(pq)
        if s in done:
            continue
        done.add(s)
        expanded += 1
        last = s[-1] if isinstance(s, tuple) else s
        node = start if last < 0 else dst[last]
        if node == goal:
            edges = []
            while s != -1:
                edges.append(s[-1] if isinstance(s, tuple) else s)
                s = par[s]
            edges.reverse()
            return [start] + [dst[e] for e in edges], edges, t - t0, expanded
        outs = out.get(node, [])
        if no_uturn and last >= 0:
            outs = [e for e in outs if dst[e] != src[last]] or outs
        if last >= 0:
            ban = turns.pair.get(last)
            if ban:
                outs = [e for e in outs if e not in ban]
            if last in turns.pair_when:
                outs = [e for e in outs if not turns.forbidden_pair(last, e, t, weekday)]
        a, b, w = SR.td_lookup(table, t, interp, grid_min, offset_min)
        hist = s if isinstance(s, tuple) else ((s,) if s >= 0 else ())
        for e in outs:
            ns = e
            if long_:
                h = hist + (e,)
                if any(h[-len(q):] == q and Turns.active(wh, _arr(par, s, t, h, q, best), weekday)
                       for q, wh, _ in turns.long if len(h) >= len(q)):
                    continue
                for k in range(min(len(h), max(len(q) for q, _, _ in turns.long) - 1), 1, -1):
                    if h[-k:] in turns.prefixes:
                        ns = h[-k:]
                        break
            nt = t + (a[e] if w == 0.0 else (1 - w) * a[e] + w * b[e])
            if nt < best.get(ns, math.inf):
                best[ns], par[ns] = nt, s
                heapq.heappush(pq, (nt, next(tie), ns))
    return None, None, math.inf, expanded


def _arr(par, s, t, h, q, best):
    """Clock minute at the end of the first edge of the forbidden sequence q that ends with the move from state s:
    walk back len(q) - 2 states from s (t is the minute at the end of s)."""
    k, m, cur = len(q) - 2, t, s
    while k > 0 and cur in par:
        cur = par[cur]
        m = best.get(cur, m)
        k -= 1
    return m


# ----------------------------- app.py --turn-restrictions -----------------------------
WARNING = ("NOT VALIDATED: OpenStreetMap restrictions are crowd-sourced and incomplete; turns and U-turns OSM says "
           "nothing about are allowed; this shows the route IF the mapped restrictions are right, not a more accurate "
           "time.")


def show(g, table, s, t, when, data, plain, names, road_names=None):
    """Print the restriction-aware TD route after app.py's plain --td output (which stays unchanged)."""
    import td_route as TDR
    mapped = map_graph(g, data)
    turns = Turns(mapped)
    n_ok = sum(m["status"] == "ok" for m in mapped)
    m0, wd = when.hour * 60 + when.minute, when.weekday()
    print(f"[Turn restrictions] OpenStreetMap (osm_base {OSM_BASE}): {n_ok} of {len(mapped)} restrictions mapped on "
          f"this graph ({sum(len(m['seqs']) for m in mapped if m['status'] == 'ok')} forbidden turns)")
    viol = turns.violations(plain["edges"], arrivals(plain["edges"], m0, table), wd)
    by = {m["id"]: m for m in mapped}
    if not viol:
        print("  Plain route: no forbidden turn -> the legal route is the same")
    else:
        print(f"  Plain route makes {len(viol)} forbidden turn(s): " + "; ".join(
            f"{by[rid]['kind']} at {g.edges[sq[0]]['dst']} ({g.edges[sq[0]]['road']} -> {g.edges[sq[-1]]['road']}, "
            f"relation {rid})" for _, rid, sq in viol))
        path, edges, minutes, _ = td_dijkstra_turns(g, s, t, m0, table, turns, wd, "linear", TDR.GRID_MIN, TDR.OFFSET_MIN)
        if path is None:
            print("  No legal route found.")
        else:
            km0 = sum(g.edges[i]["distance_km"] for i in plain["edges"])
            km = sum(g.edges[i]["distance_km"] for i in edges)
            print(f"  Legal route : {names(g, path)}")
            if road_names:
                print(f"  Roads : {' -> '.join(road_names(g, path))} ({len(path)} stops)")
            print(f"  Time  : {minutes:.2f} min ({minutes - plain['minutes']:+.2f} vs plain), arrive "
                  f"{TDR.clock(m0 + minutes)} | {km:.2f} km ({km - km0:+.2f} km)")
    print(f"  {WARNING}")
    return viol


# ----------------------------- commands -----------------------------
def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def load_graph(data):
    from graph import Graph
    return Graph().load(os.path.join(HERE, data, "nodes.csv"), os.path.join(HERE, data, "edges.csv"))


def turns_for(g, data):
    """Turns object for a loaded graph (the app flag and the audit use this)."""
    return Turns(map_graph(g, data))


def cmd_map():
    outs = [OUT_MAP_JSON] + [OUT_MAP_CSV.format(data=d) for d in GRAPHS]
    if any(os.path.exists(p) for p in outs):
        print(f"{' / '.join(outs)} exist; not overwritten")
        return 1
    assert sha256(RAW) == RAW_SHA256, "the saved Overpass answer changed"
    rels, _, _ = parse_osm()
    rs = restrictions(rels)
    summ = {"source": f"OpenStreetMap contributors (ODbL), Overpass, osm_base {OSM_BASE}; {os.path.relpath(RAW, HERE)}",
            "relations": len(rs),
            "by_type": {k: sum(r["kind"] == k for r in rs) for k in sorted({str(r["kind"]) for r in rs})},
            "conditional": sum(r["conditional"] for r in rs),
            "conditional_with_hours_applied": sum(r["conditional"] and r["when"] is not None and not r["skip"] for r in rs),
            "via_way": sum(1 for r in rs if r["via"] and r["via"][0][0] == "way"),
            "skipped_before_mapping": {}, "graphs": {}}
    for r in rs:
        if r["skip"]:
            summ["skipped_before_mapping"][r["skip"]] = summ["skipped_before_mapping"].get(r["skip"], 0) + 1
    for data in GRAPHS:
        g = load_graph(data)
        mp = map_graph(g, data)
        ok = [m for m in mp if m["status"] == "ok"]
        reasons = {}
        for m in mp:
            if m["status"] != "ok":
                reasons[m["reason"]] = reasons.get(m["reason"], 0) + 1
        summ["graphs"][data] = {"mapped": len(ok), "failed": len(mp) - len(ok), "fail_reasons": reasons,
                                "forbidden_sequences": sum(len(m["seqs"]) for m in ok),
                                "mapped_by_type": {k: sum(m["kind"] == k for m in ok) for k in KEEP},
                                "mapped_conditional": sum(m["when"] is not None for m in ok)}
        with open(OUT_MAP_CSV.format(data=data), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["relation", "kind", "when", "status", "reason", "via_node", "forbidden_sequences"])
            for m in mp:
                seqs = ";".join("-".join(f"{g.edges[i]['src']}>{g.edges[i]['dst']}" for i in s) for s in m["seqs"])
                w.writerow([m["id"], m["kind"], m["when"] and f"days {sorted(m['when'][0])} {m['when'][1]}-{m['when'][2]}",
                            m["status"], m["reason"] or "", m["via_node"] or "", seqs])
        print(f"{data}: mapped {len(ok)} / {len(mp)}; failed: {reasons}")
    with open(OUT_MAP_JSON, "w", encoding="utf-8") as f:
        json.dump(summ, f, indent=1, ensure_ascii=False)
    print(json.dumps(summ, indent=1, ensure_ascii=False))
    return 0


# audit: the 14.7 effect study's queries (bottlenecks._effect_setup: 40 places, seed 14, within 4 km of the square,
# all ordered pairs) at the same 8 departures
_A = {}
AUDIT_WORKERS = 2      # one data_ub_full TD table peaks at ~2.4 GB (as in bottlenecks.EFFECT_WORKERS)


def _audit_setup():
    import bottlenecks as BN
    BN._effect_setup()
    g = BN._E["g"]
    _A.update(g=g, S=BN._E["S"], P=BN._E["P"], pick=BN._E["pick"], turns=turns_for(g, BN.EFFECT_DATA))


def _audit_one(dep):
    import search as SR
    import td_route as TDR
    g, T_ = _A["g"], _A["turns"]
    T, ev, when = TDR.published_table(g, dep, "clear", _A["P"], streets=_A["S"])
    m0, wd = when.hour * 60 + when.minute, when.weekday()
    out = []
    for a in _A["pick"]:
        for b in _A["pick"]:
            if a is b:
                continue
            _, e1, t1, _ = SR.td_dijkstra(g, a["node_id"], b["node_id"], m0, T)
            if e1 is None:
                continue
            viol = T_.violations(e1, arrivals(e1, m0, T), wd)
            _, e2, t2, _ = td_dijkstra_turns(g, a["node_id"], b["node_id"], m0, T, T_, wd)
            out.append({"depart": dep, "day": ev["day"], "from": a["id"], "to": b["id"],
                        "plain_min": t1, "plain_km": sum(g.edges[i]["distance_km"] for i in e1),
                        "violations": len(viol), "violated_relations": ";".join(sorted({v[1] for v in viol})),
                        "violated_vias": ";".join(sorted({g.edges[v[2][0]]["dst"] for v in viol})),
                        "legal_found": e2 is not None,
                        "legal_min": t2, "legal_km": sum(g.edges[i]["distance_km"] for i in e2) if e2 else math.nan,
                        "legal_violations": len(T_.violations(e2, arrivals(e2, m0, T), wd)) if e2 else -1,
                        "route_changed": e1 != e2, "added_min": t2 - t1,
                        "identical": e1 == e2 and t1 == t2})
    return out


def _pct(x, q):
    import numpy as np
    return float(np.percentile(x, q)) if len(x) else 0.0


def cmd_audit():
    import multiprocessing as mp

    import numpy as np

    import bottlenecks as BN
    if any(os.path.exists(p) for p in (OUT_AUDIT, OUT_QUERIES)):
        print(f"{OUT_AUDIT} / {OUT_QUERIES} exist; not overwritten")
        return 1
    _audit_setup()
    deps = [d for d, _ in BN.EFFECT_DEPARTS]
    with mp.get_context("fork").Pool(AUDIT_WORKERS, maxtasksperchild=1) as P:
        rows = [r for rr in P.map(_audit_one, deps, chunksize=1) for r in rr]
    g = _A["g"]
    summ = []
    for dep in deps + ["all"]:
        rr = [r for r in rows if dep == "all" or r["depart"] == dep]
        v = [r for r in rr if r["violations"] > 0]
        c = [r for r in rr if r["violations"] == 0]
        add = np.array([r["added_min"] for r in v if r["legal_found"]])
        pct = np.array([r["added_min"] / r["plain_min"] * 100 for r in v if r["legal_found"]])
        dkm = np.array([r["legal_km"] - r["plain_km"] for r in v if r["legal_found"]])
        s = {"depart": dep, "queries": len(rr), "plain_route_breaks_a_restriction": len(v),
             "share_pct": 100 * len(v) / len(rr), "legal_route_found": int(sum(r["legal_found"] for r in v)),
             "route_changed": int(sum(r["route_changed"] for r in rr)),
             "added_min_mean": float(add.mean()) if len(add) else 0.0, "added_min_median": _pct(add, 50),
             "added_min_p90": _pct(add, 90), "added_min_max": float(add.max()) if len(add) else 0.0,
             "added_pct_mean": float(pct.mean()) if len(pct) else 0.0,
             "added_km_mean": float(dkm.mean()) if len(dkm) else 0.0, "added_km_max": float(dkm.max()) if len(dkm) else 0.0,
             "added_min_mean_over_all_queries": float(np.mean([r["added_min"] for r in rr if r["legal_found"]])),
             "controls": len(c), "controls_identical": int(sum(r["identical"] for r in c)),
             "legal_routes_with_violations": int(sum(r["legal_violations"] > 0 for r in rr))}
        summ.append(s)
        print(f"{dep:17} {s['queries']} queries: breaks a restriction {s['plain_route_breaks_a_restriction']} "
              f"({s['share_pct']:.1f}%), added min mean {s['added_min_mean']:.2f} median {s['added_min_median']:.2f} "
              f"P90 {s['added_min_p90']:.2f} max {s['added_min_max']:.2f}; controls identical "
              f"{s['controls_identical']}/{s['controls']}")
    rel_n, via_n = {}, {}
    for r in rows:
        for x in filter(None, r["violated_relations"].split(";")):
            rel_n[x] = rel_n.get(x, 0) + 1
        for x in filter(None, r["violated_vias"].split(";")):
            via_n[x] = via_n.get(x, 0) + 1
    mp_ = {m["id"]: m for m in map_graph(g, BN.EFFECT_DATA)}
    top = []
    for rid, n in sorted(rel_n.items(), key=lambda kv: -kv[1])[:15]:
        m = mp_[rid]
        v = m["via_node"]
        _, la, lo = g.nodes[v]
        roads = sorted({g.edges[s[0]]["road"] for s in m["seqs"]} | {g.edges[s[-1]]["road"] for s in m["seqs"]})
        top.append({"relation": rid, "kind": m["kind"], "via_node": v, "lat": la, "lon": lo, "queries": n,
                    "roads": roads})
    with open(OUT_QUERIES, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(OUT_AUDIT, "w", encoding="utf-8") as f:
        json.dump({"note": "IF the OSM restrictions are right and complete: how many plain TD routes (data_ub_full, the "
                           "14.7 central query set) make a forbidden turn, and how much longer the legal routes are. "
                           "Not an accuracy claim: no real trip checks it.",
                   "source": f"OpenStreetMap, osm_base {OSM_BASE}", "places": [p["id"] for p in _A["pick"]],
                   "summary": summ, "top_relations": top}, f, indent=1, ensure_ascii=False)
    for t in top:
        print(f"  relation {t['relation']} {t['kind']:16} at {t['via_node']} ({t['lat']:.5f}, {t['lon']:.5f}) "
              f"{t['queries']} query-departures: {', '.join(t['roads'])}")
    print(f"wrote {OUT_AUDIT}, {OUT_QUERIES}")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["map"]:
        return cmd_map()
    if argv == ["audit"]:
        return cmd_audit()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
