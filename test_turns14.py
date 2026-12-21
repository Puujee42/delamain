"""test_turns14.py - checks of section 14.12 (turn_restrictions.py, app.py --turn-restrictions).

    python3 test_turns14.py

1. Hand-checked toy graph: a forbidden left turn forces the detour A-B-D-E-C (4 min) instead of A-B-C (2 min);
   without the restriction the new search equals search.td_dijkstra; a 3-edge forbidden sequence (via way) blocks
   only that sequence; a time window bans the turn inside the hours and not outside; only_* forbids every other exit.
2. Mapping on a hand-made junction (synthetic OSM file + 4-arm graph with geometry): no_left_turn -> one pair,
   only_straight_on -> the three other exits (U-turn included), no_u_turn -> back along the same street, a relation
   without from / to fails, a to way that is not in the graph fails with that reason.
3. Real data: the saved Overpass answer has the recorded hash; relation 14454979 (no_left_turn, Peace Avenue) maps on
   data_ub_full to J16945>J17066 then J17066>J17053, a LEFT turn by geometry; the via-way U-turn 5318069 maps to a
   3-edge sequence; the conditional relation parses to 08:00-20:00 every day; stored mapping counts.
4. Stored audit: every control query (plain route with no forbidden turn) is identical in both searches, no legal
   route breaks a restriction, the quoted totals; one violating query recomputed from scratch.
5. app.py: no flag -> no restriction text; with the flag, the plain output is unchanged and one block is added; the
   error messages; the default output of 8 cases is checked in ANALYSIS.md 14.12 (before/after copy).
6. No overwrite.
"""
import csv
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import search as SR  # noqa: E402
import turn_restrictions as TR  # noqa: E402
from graph import Graph  # noqa: E402

FAILS = []


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


def write_graph(d, nodes, roads, geometry=True):
    with open(os.path.join(d, "nodes.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "name", "lat", "lon"])
        for n, (la, lo) in nodes.items():
            w.writerow([n, n, la, lo])
    with open(os.path.join(d, "edges.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["from", "to", "road", "speed_limit_kmh", "oneway", "base_congestion", "blocked", "highway",
                    "length_km"])
        for a, b, oneway in roads:
            w.writerow([a, b, f"{a}{b}", 60, oneway, 0.0, 0, "primary", ""])
    if geometry:
        with open(os.path.join(d, "geometry.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["from", "to", "points"])
            for a, b, _ in roads:
                w.writerow([a, b, ";".join(f"{nodes[x][0]:.6f} {nodes[x][1]:.6f}" for x in (a, b))])
    return Graph().load(os.path.join(d, "nodes.csv"), os.path.join(d, "edges.csv"))


def eidx(g, a, b):
    return next(i for i, e in enumerate(g.edges) if e["src"] == a and e["dst"] == b)


def const_table(g, minutes):
    row = [minutes[(e["src"], e["dst"])] for e in g.edges]
    return [row] * 144


def mapped(seqs, when=None, rid="x"):
    return [{"id": rid, "kind": "no_left_turn", "when": when, "status": "ok", "reason": None, "seqs": seqs,
             "via_node": None}]


# ----------------------------- 1. toy graph search -----------------------------
def test_toy_search():
    with tempfile.TemporaryDirectory() as d:
        nodes = {"A": (47.90, 106.90), "B": (47.91, 106.90), "C": (47.91, 106.89), "D": (47.92, 106.90),
                 "E": (47.92, 106.89)}
        roads = [("A", "B", 1), ("B", "C", 1), ("B", "D", 1), ("D", "E", 1), ("E", "C", 1)]
        g = write_graph(d, nodes, roads, geometry=False)
        T = const_table(g, {(a, b): 1.0 for a, b, _ in roads})
        ab, bc, bd, de, ec = (eidx(g, a, b) for a, b, _ in roads)
        p0, e0, t0, _ = SR.td_dijkstra(g, "A", "C", 480, T)
        check(p0 == ["A", "B", "C"] and t0 == 2.0, "plain TD: A-B-C, 2 min")
        none = TR.Turns([])
        p1, e1, t1, _ = TR.td_dijkstra_turns(g, "A", "C", 480, T, none, 2)
        check((p1, e1, t1) == (p0, e0, t0), "no restriction: the new search equals search.td_dijkstra")
        tr = TR.Turns(mapped([(ab, bc)]))
        p2, e2, t2, _ = TR.td_dijkstra_turns(g, "A", "C", 480, T, tr, 2)
        check(p2 == ["A", "B", "D", "E", "C"] and t2 == 4.0, "A-B then B-C forbidden: detour A-B-D-E-C, 4 min (by hand)")
        check(tr.violations(e0, TR.arrivals(e0, 480, T), 2) == [(0, "x", (ab, bc))], "the plain route has 1 violation")
        check(tr.violations(e2, TR.arrivals(e2, 480, T), 2) == [], "the legal route has none")
        tl = TR.Turns(mapped([(ab, bc, ec)]))
        check(TR.td_dijkstra_turns(g, "A", "C", 480, T, tl, 2)[2] == 2.0, "a 3-edge sequence does not block A-B-C")
        tl = TR.Turns(mapped([(ab, bd, de)]))
        p3, _, t3, _ = TR.td_dijkstra_turns(g, "A", "E", 480, T, tl, 2)
        check(p3 is None and t3 == math.inf, "A-B-D-E forbidden as a sequence: A -> E unreachable (only way)")
        check(TR.td_dijkstra_turns(g, "A", "D", 480, T, tl, 2)[0] == ["A", "B", "D"], "... but A-B-D alone is allowed")
        tw = TR.Turns(mapped([(ab, bc)], when=({0, 1, 2, 3, 4}, 8 * 60, 20 * 60)))
        check(TR.td_dijkstra_turns(g, "A", "C", 9 * 60, T, tw, 2)[2] == 4.0, "Mo-Fr 08:00-20:00 ban: Wednesday 09:00 detours")
        check(TR.td_dijkstra_turns(g, "A", "C", 21 * 60, T, tw, 2)[2] == 2.0, "... Wednesday 21:00 turns directly")
        check(TR.td_dijkstra_turns(g, "A", "C", 9 * 60, T, tw, 5)[2] == 2.0, "... Saturday 09:00 turns directly")
        _, _, t5, _ = TR.td_dijkstra_turns(g, "A", "C", 7 * 60 + 58, T, tw, 2)
        check(t5 == 2.0, "the window is checked at the via: depart 07:58, at B 07:59, before 08:00 -> direct")
        _, _, t6, _ = TR.td_dijkstra_turns(g, "A", "C", 7 * 60 + 59.5, T, tw, 2)
        check(t6 == 4.0, "depart 07:59.5, at B 08:00.5, inside the window -> detour")


def test_parse_condition():
    c = TR.parse_condition("only_straight_on @ (Mo-Su 08:00-20:00)")
    check(c == ("only_straight_on", set(range(7)), 480, 1200), "conditional parses to every day 08:00-20:00")
    check(TR.parse_condition("no_left_turn @ (Mo-Fr 07:00-10:00)")[1] == {0, 1, 2, 3, 4}, "Mo-Fr = weekdays 0..4")
    check(TR.parse_condition("no_left_turn @ (sunset-sunrise)") is None, "unparsable condition -> None (ignored)")
    check(TR.Turns.active(({0}, 1320, 120), 1380, 0) and TR.Turns.active(({0}, 1320, 120), 60, 0)
          and not TR.Turns.active(({0}, 1320, 120), 600, 0), "a window across midnight (22:00-02:00)")


# ----------------------------- 2. mapping on a hand-made junction -----------------------------
OSM = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6">
  <node id="1" lat="47.9000000" lon="106.9000000"/>
  <node id="2" lat="47.9010000" lon="106.9000000"/>
  <node id="3" lat="47.8990000" lon="106.9000000"/>
  <node id="4" lat="47.9000000" lon="106.9015000"/>
  <node id="5" lat="47.9000000" lon="106.8985000"/>
  <node id="6" lat="47.9005000" lon="106.9010000"/>
  <way id="10"><nd ref="3"/><nd ref="1"/><tag k="highway" v="primary"/></way>
  <way id="11"><nd ref="1"/><nd ref="2"/><tag k="highway" v="primary"/></way>
  <way id="12"><nd ref="1"/><nd ref="4"/><tag k="highway" v="primary"/></way>
  <way id="13"><nd ref="1"/><nd ref="5"/><tag k="highway" v="primary"/></way>
  <way id="14"><nd ref="1"/><nd ref="6"/><tag k="highway" v="service"/></way>
  <relation id="100"><member type="way" ref="10" role="from"/><member type="node" ref="1" role="via"/>
    <member type="way" ref="13" role="to"/><tag k="restriction" v="no_left_turn"/><tag k="type" v="restriction"/></relation>
  <relation id="101"><member type="way" ref="12" role="from"/><member type="node" ref="1" role="via"/>
    <member type="way" ref="13" role="to"/><tag k="restriction" v="only_straight_on"/><tag k="type" v="restriction"/></relation>
  <relation id="102"><member type="way" ref="11" role="from"/><member type="node" ref="1" role="via"/>
    <member type="way" ref="11" role="to"/><tag k="restriction" v="no_u_turn"/><tag k="type" v="restriction"/></relation>
  <relation id="103"><member type="node" ref="1" role="via"/><tag k="restriction" v="no_u_turn"/>
    <tag k="type" v="restriction"/></relation>
  <relation id="104"><member type="way" ref="10" role="from"/><member type="node" ref="1" role="via"/>
    <member type="way" ref="14" role="to"/><tag k="restriction" v="no_right_turn"/><tag k="type" v="restriction"/></relation>
</osm>
"""


def test_mapping_toy():
    with tempfile.TemporaryDirectory() as d:
        nodes = {"V": (47.90, 106.90), "N": (47.901, 106.90), "S": (47.899, 106.90), "E": (47.90, 106.9015),
                 "W": (47.90, 106.8985)}
        g = write_graph(d, nodes, [("S", "V", 0), ("V", "N", 0), ("V", "E", 0), ("V", "W", 0)])
        p = os.path.join(d, "r.osm")
        with open(p, "w", encoding="utf-8") as f:
            f.write(OSM)
        mp = {m["id"]: m for m in TR.map_graph(g, d, p)}
        E = lambda a, b: eidx(g, a, b)  # noqa: E731
        check(mp["100"]["status"] == "ok" and mp["100"]["seqs"] == [(E("S", "V"), E("V", "W"))],
              "no_left_turn S->V->W: exactly the pair (S>V, V>W)")
        check(set(mp["101"]["seqs"]) == {(E("E", "V"), E("V", x)) for x in ("N", "S", "E")},
              "only_straight_on from E to W: forbids E>V then V>N, V>S and the U-turn V>E")
        check(mp["102"]["seqs"] == [(E("N", "V"), E("V", "N"))], "no_u_turn on the north arm: (N>V, V>N)")
        check(mp["103"]["status"] == "fail" and mp["103"]["reason"] == "missing from/to/via member",
              "a relation with only a via member fails: missing from/to/via member")
        check(mp["104"]["status"] == "fail" and mp["104"]["reason"] == "to way not in the graph (highway=service)",
              "to way absent from the graph: fails with that reason")
        check(mp["100"]["via_node"] == "V", "via node found by rounded coordinates")


# ----------------------------- 3. real data -----------------------------
def test_real_mapping():
    check(TR.sha256(TR.RAW) == TR.RAW_SHA256, "saved Overpass answer has the recorded sha256")
    rels, ways, nodes = TR.parse_osm()
    rs = TR.restrictions(rels)
    check(len(rs) == 131 and sum(r["conditional"] for r in rs) == 1, "131 relations, 1 with a time condition")
    g = TR.load_graph("data_ub_full")
    mp = {m["id"]: m for m in TR.map_graph(g, "data_ub_full")}
    m = mp["14454979"]
    s = m["seqs"]
    names = [(g.edges[i]["src"], g.edges[i]["dst"]) for i in s[0]] if s else []
    check(m["status"] == "ok" and names == [("J16945", "J17066"), ("J17066", "J17053")],
          "relation 14454979 (no_left_turn) -> J16945>J17066 then J17066>J17053")
    meta = TR.graph_meta(g, "data_ub_full")
    a, b = meta["pts"][s[0][0]], meta["pts"][s[0][1]]
    br = lambda p, q: math.degrees(math.atan2((q[1] - p[1]) * math.cos(math.radians(p[0])), q[0] - p[0]))  # noqa: E731
    turn = (br(b[0], b[1]) - br(a[-2], a[-1]) + 540) % 360 - 180
    check(-150 < turn < -30, f"... and it is a LEFT turn by geometry ({turn:.0f} deg)")
    check(len(mp["5318069"]["seqs"]) == 1 and len(mp["5318069"]["seqs"][0]) == 3, "via-way U-turn 5318069: 3-edge sequence")
    check(mp["17790026"]["when"] == (set(range(7)), 480, 1200), "conditional 17790026: every day 08:00-20:00")
    with open(TR.OUT_MAP_JSON, encoding="utf-8") as f:
        st = json.load(f)
    gu, go = st["graphs"]["data_ub_full"], st["graphs"]["data_osm"]
    check((gu["mapped"], gu["failed"], go["mapped"], go["failed"]) == (103, 28, 88, 43),
          "stored mapping: data_ub_full 103 / 28 failed, data_osm 88 / 43 failed")
    check(sum(gu["fail_reasons"].values()) == 28 and sum(go["fail_reasons"].values()) == 43, "every failure has a reason")
    check(sum(1 for x in mp.values() if x["status"] == "ok") == 103, "recomputed mapping equals the stored count")


# ----------------------------- 4. stored audit -----------------------------
def test_audit():
    with open(TR.OUT_AUDIT, encoding="utf-8") as f:
        st = json.load(f)
    al = next(s for s in st["summary"] if s["depart"] == "all")
    check(all(s["controls_identical"] == s["controls"] for s in st["summary"]),
          "controls: every plain route without a forbidden turn is identical in both searches")
    check(al["controls"] == 10529 and al["queries"] == 12480, "10 529 controls of 12 480 query-departures")
    check(all(s["legal_routes_with_violations"] == 0 for s in st["summary"]), "no legal route breaks a restriction")
    check(al["plain_route_breaks_a_restriction"] == 1951 and round(al["share_pct"], 1) == 15.6,
          "1 951 plain routes (15.6 %) break a restriction")
    check((round(al["added_min_mean"], 2), round(al["added_min_median"], 2), round(al["added_min_p90"], 2),
           round(al["added_min_max"], 2)) == (1.36, 0.91, 2.86, 7.16), "added minutes: mean 1.36, median 0.91, P90 2.86, max 7.16")
    with open(TR.OUT_QUERIES, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    check(all(r["route_changed"] == ("True" if int(r["violations"]) else "False") for r in rows),
          "route changed exactly when the plain route breaks a restriction")
    check(all(float(r["added_min"]) > 0 for r in rows if int(r["violations"])), "every legal route is slower")
    # recompute one violating query from scratch (the largest relative increase)
    import bottlenecks as BN
    import td_route as TDR
    BN._effect_setup()
    g = BN._E["g"]
    w = max((r for r in rows if int(r["violations"])), key=lambda r: float(r["added_min"]) / float(r["plain_min"]))
    node = {p["id"]: p["node_id"] for p in BN._E["pick"]}
    T, _, when = TDR.published_table(g, w["depart"], "clear", BN._E["P"], streets=BN._E["S"])
    m0 = when.hour * 60 + when.minute
    tr = TR.turns_for(g, "data_ub_full")
    _, e1, t1, _ = SR.td_dijkstra(g, node[w["from"]], node[w["to"]], m0, T)
    _, e2, t2, _ = TR.td_dijkstra_turns(g, node[w["from"]], node[w["to"]], m0, T, tr, when.weekday())
    check(abs(t1 - float(w["plain_min"])) < 1e-9 and abs(t2 - float(w["legal_min"])) < 1e-9,
          f"recomputed {w['from']} -> {w['to']} {w['depart']}: {t1:.2f} -> {t2:.2f} min as stored")


# ----------------------------- 5. app.py -----------------------------
def _run(args):
    return subprocess.run([sys.executable, "app.py"] + args, cwd=HERE, capture_output=True, text=True)


def _strip(out):
    return [ln for ln in out.splitlines() if " ms" not in ln]


def test_app():
    Q = ["--data", "data_ub_full", "--published", "--td", "--from-place", "Зайсан", "--to-place", "Сүхбаатарын талбай",
         "--depart", "2026-12-23 08:15"]
    r0, r1 = _run(Q), _run(Q + ["--turn-restrictions"])
    check(r0.returncode == 0 and "Turn restrictions" not in r0.stdout, "no flag: no restriction text")
    lines = _strip(r1.stdout)
    k = next(i for i, ln in enumerate(lines) if ln.startswith("[Turn restrictions]"))
    check(r1.returncode == 0 and lines[:k] == _strip(r0.stdout), "with the flag: the plain output is unchanged above the block")
    blk = "\n".join(lines[k:])
    check("no_left_turn at J17066" in blk and "(+1.50 vs plain)" in blk and "NOT VALIDATED" in blk,
          "Zaisan -> Sukhbaatar Square 08:15: forbidden left at J17066, legal route +1.50 min, marked NOT VALIDATED")
    errs = [(Q[:3] + Q[4:] + ["--turn-restrictions"], "--turn-restrictions needs --published --td --depart", "without --td"),
            (Q + ["--turn-restrictions", "--range"], "--range is calibrated on plain TD predictions; leave out "
             "--turn-restrictions", "with --range"),
            (["--data", "data_ub_full", "--turn-restrictions", "--from-place", "Зайсан", "--to-place", "Нарантуул"],
             "--turn-restrictions needs --published --td --depart", "without --published")]
    for args, msg, what in errs:
        r = _run(args)
        check(r.returncode == 2 and msg in r.stderr and not r.stdout, f"--turn-restrictions {what}: error before any output")


# ----------------------------- 6. no overwrite -----------------------------
def test_no_overwrite():
    for cmd in ("map", "audit"):
        r = subprocess.run([sys.executable, "turn_restrictions.py", cmd], cwd=HERE, capture_output=True, text=True)
        check(r.returncode == 1 and "not overwritten" in r.stdout, f"turn_restrictions.py {cmd} refuses to overwrite")


if __name__ == "__main__":
    for t in (test_toy_search, test_parse_condition, test_mapping_toy, test_real_mapping, test_audit, test_app,
              test_no_overwrite):
        print(f"--- {t.__name__}")
        t()
    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'all checks passed'}")
    sys.exit(1 if FAILS else 0)
