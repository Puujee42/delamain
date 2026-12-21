"""app.py - Week XII prototype + Week XIII Bayesian traffic conditions (CLI).

Examples:
  python3 app.py                               # interactive menu
  python3 app.py --from N01 --to N15           # A*, fastest route
  python3 app.py --from N01 --to N08 --algo ucs --cost dist
  python3 app.py --from N01 --to N15 --compare # UCS vs A* side by side
  python3 app.py --list                        # show place ids
  python3 app.py --from N01 --to N15 --compare --weather snow --time morning peak
  python3 app.py --from N01 --to N08 --weather rain            # time unknown
  python3 app.py --from N01 --to N15 --weather snow --time evening peak --road-class
  python3 app.py --from N01 --to N15 --weather snow --time evening peak --road-class --expected-time
  python3 app.py --data data_osm --from N0101 --to N1500 --weather snow --time evening peak --road-class

Week XVI (places + calendar network):
  python3 app.py --data data_ub_full --places                 # place types and counts
  python3 app.py --data data_ub_full --places hospital        # every hospital
  python3 app.py --data data_ub_full --search "naran tuul"    # fuzzy name search (MN / EN)
  python3 app.py --data data_ub_full --from-place "Sukhbaatar Square" --to-place "airport" \
                 --weather snow --depart "2026-12-03 08:15" --road-class
  python3 app.py --from N01 --to N15 --weather clear --time morning peak --day weekend --school term

--weather clear|snow|rain and --time off-peak|morning peak|evening peak feed the
Bayesian network in traffic.py; edges then use the expected congestion.
--depart "YYYY-MM-DD HH:MM", --day workday|weekend, --school term|break or --cpd FILE
switch to the Week XVI calendar network (traffic_bn.py): the time bucket, day type and
school term are derived from the departure time. Its CPDs are ASSUMPTIONS unless --cpd
points to CPDs learned from real trips (calibrate.py); a warning is printed on stderr.
With neither option the output is exactly the Week XII output.
--road-class (Week XIV) lets narrow central streets react more than bypasses.
--expected-time (Week XV) uses E[travel time] instead of time at E[congestion];
--k-file FILE (Week XV) uses road-class sensitivities fitted by calibrate.py.
--published --td (section 13.13) routes with time-dependent Dijkstra: each street is timed at the clock
minute the car reaches it instead of at the departure minute (needs --depart), e.g.
  python3 app.py --data data_osm --published --td --from-place "Зайсан" --to-place "Сүхбаатарын талбай" \
                 --depart "2026-12-23 08:15"
--range (section 14.6) adds "typically A-B min": an 80 % range around the TD time, calibrated on 24 JICA runs
(3 corridors, 2 weekdays); needs --published --td. --bottlenecks (section 14.7, UNVALIDATED) caps the speed on
the 5 JICA-measured slow sections during their measured windows on workdays.
--turn-restrictions (section 14.12, NOT VALIDATED) adds the route that obeys the OpenStreetMap turn restrictions
(turn_restrictions.py) after the plain --td output; needs --published --td.
--coverage (section 14.14) prints how many km of the route lie within 300 m of a measured run (JICA 2019-2020 /
JICA 2012) and says the model speed on the other km is unchecked; with --range it adds a widened range on those km
by an ASSUMED rule (not calibrated). Needs --published --depart.
"""
import argparse
import json
import os
import re
import sys
import time

import calendar_ub
import places as PL
import traffic_bn as BN
from graph import Graph
from search import ucs, astar
from traffic import (apply_conditions, congestion_dist, expected_congestion,
                     normalize, WEATHER, TIME, LEVEL, LEVEL_VALUE)

ALGOS = {"ucs": ucs, "astar": astar}


def names(g, path):
    """Route as text: node names, or on the full street graph the stations passed plus junction counts."""
    st = getattr(g, "stations", None)
    if not st or len(st) == len(g.nodes):
        return " -> ".join(g.nodes[i][0] for i in path)
    # full street graph (data_ub_full): name the stations passed, count the street junctions between
    out, skipped = [], 0
    for k, i in enumerate(path):
        if i in st or k in (0, len(path) - 1):
            if skipped:
                out.append(f"({skipped} junctions)")
                skipped = 0
            out.append(g.nodes[i][0])
        else:
            skipped += 1
    return " -> ".join(out)


def load_stations(g, folder):
    """Station ids from <folder>/stations.csv (the full street graph also has plain junctions)."""
    import csv
    import os
    f = os.path.join(folder, "stations.csv")
    if os.path.exists(f):
        with open(f, encoding="utf-8") as fh:
            g.stations = {r["id"] for r in csv.DictReader(fh)}


SHOW_ROADS = False  # --roads
PLACE_LABEL = {}    # node id -> place name, for routes started / ended at a place (--from-place)


def node_name(g, i):
    """Name printed for a route end: the chosen place's name, else the node's name."""
    return PLACE_LABEL.get(i) or g.nodes[i][0]


def road_names(g, path):
    """Named roads along a path, consecutive duplicates removed (unnamed OSM
    pieces like 'tertiary 123' are skipped)."""
    out = []
    for a, b in zip(path, path[1:]):
        r = next(e["road"] for e in g.adj[a] if e["dst"] == b)
        if re.match(r"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential)(_link)? \d+$", r):
            continue
        if not out or out[-1] != r:
            out.append(r)
    return out


def run_one(g, algo, s, t, cost):
    """Run one search; returns (path, cost, expanded nodes, milliseconds)."""
    t0 = time.perf_counter()
    path, c, exp = ALGOS[algo](g, s, t, cost)
    ms = (time.perf_counter() - t0) * 1000
    return path, c, exp, ms


def show(g, algo, s, t, cost):
    """Print one search result."""
    path, c, exp, ms = run_one(g, algo, s, t, cost)
    unit = "min" if cost == "time" else "km"
    print(f"[{algo.upper()}] {node_name(g, s)} -> {node_name(g, t)} (optimize: {cost})")
    if path is None:
        print("  No route found (closed road or one-way street).")
        return
    print(f"  Route : {names(g, path)}")
    if SHOW_ROADS:
        print(f"  Roads : {' -> '.join(road_names(g, path))} ({len(path)} stops)")
    print(f"  Cost  : {c:.2f} {unit} | expanded {exp} nodes | {ms:.2f} ms")


def compare(g, s, t, cost):
    """Run UCS and A* on the same query and print both plus the comparison."""
    print(f"--- Compare on {node_name(g, s)} -> {node_name(g, t)} ({cost}) ---")
    res = {}
    for a in ("ucs", "astar"):
        res[a] = run_one(g, a, s, t, cost)
        show(g, a, s, t, cost)
    u, a_ = res["ucs"], res["astar"]
    same = (u[0] is None and a_[0] is None) or abs(u[1] - a_[1]) < 1e-9
    print(f"  Same optimal cost: {'yes' if same else 'NO'} | "
          f"A* expanded {u[2] - a_[2]} fewer nodes")


def list_places(g):
    """--list: the node ids and names (stations only on station graphs)."""
    st = getattr(g, "stations", None)
    for i, (n, la, lo) in g.nodes.items():
        if st is None or i in st:
            print(f"  {i}  {n}")


def pick(g, prompt):
    """Interactive: ask for a node id until a valid one is given."""
    list_places(g)
    while True:
        v = input(prompt).strip().upper()
        if v in g.nodes:
            return v
        print("  Unknown id, try again (e.g. N01).")


def list_place_types(rows, only=None, limit=None):
    """--places: counts per type, or every place of one type."""
    groups = PL.by_type(rows)
    if not only:
        print(f"{len(rows)} places (OpenStreetMap). Types (use --places TYPE to list one):")
        for t, v in groups.items():
            print(f"  {t:18} {len(v):5}  e.g. {PL.display_name(v[0])}")
        return
    if only not in groups:
        sys.exit(f"Unknown place type {only!r}. Types: {', '.join(groups)}")
    for r in groups[only][:limit]:
        print(f"  {r['id']:13} {PL.label(r)}  (node {r['node_id']}, {r['snap_m']} m){PL.snap_note(r)}")


def place_node(g, rows, text, role):
    """--from-place / --to-place: place id or name -> graph node (prints what was chosen)."""
    try:
        r, note = PL.resolve(rows, text)
    except ValueError as err:
        sys.exit(f"{role}: {err}")
    if r["node_id"] not in g.nodes:
        sys.exit(f"{role}: place {r['id']} snaps to {r['node_id']}, which is not in this graph (rebuild places.csv)")
    far = PL.snap_note(r)
    print(f"{role}: {PL.label(r)} = {r['id']} -> node {r['node_id']} ({r['snap_m']} m){far}")
    if note:
        print(f"      note: {note}")
    PLACE_LABEL[r["node_id"]] = PL.display_name(r)
    return r["node_id"]


def pick_place(g, rows, prompt):
    """Interactive choice: a node id, a place id, a name (fuzzy), or '?' to browse by type."""
    groups = PL.by_type(rows)
    while True:
        v = input(prompt + "(name / id, ? = list by type): ").strip()
        if not v:
            continue
        if v.upper() in g.nodes:
            return v.upper()
        if v == "?":
            types = list(groups)
            for i, t in enumerate(types, 1):
                print(f"  {i:2}. {t} ({len(groups[t])})")
            k = input("  type number: ").strip()
            if not k.isdigit() or not 1 <= int(k) <= len(types):
                continue
            cand = groups[types[int(k) - 1]][:60]
        else:
            cand = [r for _, r in PL.search(rows, v, limit=10)]
            if not cand:
                print("  nothing found, try another spelling or ?")
                continue
        for i, r in enumerate(cand, 1):
            print(f"  {i:2}. {PL.label(r)}")
        k = input("  number (Enter = 1): ").strip() or "1"
        if k.isdigit() and 1 <= int(k) <= len(cand):
            r = cand[int(k) - 1]
            print(f"  -> {PL.display_name(r)} (node {r['node_id']}, {r['snap_m']} m)")
            PLACE_LABEL[r["node_id"]] = PL.display_name(r)
            return r["node_id"]


# Graph-specific refits of the published-speed calibration (ANALYSIS.md 13.16). The default parameters
# (results/published_calibration.json) were fitted on data_ub_full; on data_osm they come out ~23 % too fast on the
# JICA corridors, so data_osm uses the v2 refit made on data_osm itself.
GRAPH_PARAMS = {"data_osm": "results/rl_world_params_data_osm.json"}
# --bottlenecks with no FILE: the 5 JICA-measured slow sections (bottlenecks.py, ANALYSIS.md 14.7; UNVALIDATED).
DEFAULT_BOTTLENECKS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", "bottlenecks14_jica.json")


def published_params(data):
    """(parameters, note) for --published on graph folder `data`: the graph's own refit if there is one
    (note says which file), else the default parameters (note None: the output stays as before)."""
    import os
    import ub_published as UP
    name = os.path.basename(os.path.normpath(data))
    if name in GRAPH_PARAMS:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), GRAPH_PARAMS[name])
        p = UP.load_params(path)
        if p.get("graph") != name:
            raise ValueError(f"{GRAPH_PARAMS[name]} was fitted on {p.get('graph')}, not {name}")
        return p, f"parameters: {GRAPH_PARAMS[name]} (v2 refitted on {name})"
    return UP.load_params(), None


def interactive(g, rows=None):
    """Interactive menu (by place name / type when the graph has places.csv)."""
    print("=== UBT route finder ===")
    while True:
        if rows:
            s = pick_place(g, rows, "From ")
            t = pick_place(g, rows, "To   ")
        else:
            s = pick(g, "From id: ")
            t = pick(g, "To id  : ")
        cost = input("Optimize [time/dist] (time): ").strip() or "time"
        compare(g, s, t, cost if cost in ("time", "dist") else "time")
        if input("Another? [y/N]: ").strip().lower() != "y":
            break


def main():
    """Command-line entry point (see the module docstring for every option)."""
    ap = argparse.ArgumentParser(description="Ulaanbaatar route search (UCS / A*, Bayesian traffic conditions, places)")
    ap.add_argument("--from", dest="s", metavar="NODE", help="start node id (see --list), e.g. N01 / N0674 / U01")
    ap.add_argument("--to", dest="t", metavar="NODE", help="destination node id")
    ap.add_argument("--algo", choices=ALGOS, default="astar", help="search algorithm (default astar)")
    ap.add_argument("--cost", choices=["time", "dist"], default="time", help="optimise minutes or km (default time)")
    ap.add_argument("--compare", action="store_true", help="run UCS and A* side by side")
    ap.add_argument("--list", action="store_true", help="list node ids (stations only on station graphs)")
    ap.add_argument("--data", default=".", help="folder with nodes.csv + edges.csv (default: current)")
    ap.add_argument("--weather", help="Bayesian network input: " + " | ".join(WEATHER))
    ap.add_argument("--time", nargs="+", metavar="TIME",
                    help="Bayesian network input: off-peak | morning peak | evening peak")
    ap.add_argument("--road-class", action="store_true",
                    help="road-class sensitivity: local x1.5, main x1.0, arterial x0.5 (with --weather/--time)")
    ap.add_argument("--expected-time", action="store_true",
                    help="edge weight = expected travel time E[t] instead of t(E[congestion]) (with --weather/--time)")
    ap.add_argument("--k-file", help="JSON from calibrate.py --save; implies --road-class with the fitted k")
    ap.add_argument("--roads", action="store_true", help="also print the named roads along the route")
    # Week XVI: places
    ap.add_argument("--places", nargs="?", const="", metavar="TYPE",
                    help="list place types with counts, or every place of TYPE (needs <data>/places.csv)")
    ap.add_argument("--search", metavar="TEXT", help="fuzzy place-name search (Mongolian or English)")
    ap.add_argument("--from-place", metavar="NAME|ID", help="start at a named place (best fuzzy match or place id)")
    ap.add_argument("--to-place", metavar="NAME|ID", help="end at a named place")
    # Week XVI: calendar network
    ap.add_argument("--depart", metavar="'YYYY-MM-DD HH:MM'",
                    help="departure time: derives time-of-day, day type and school term (Week XVI network)")
    ap.add_argument("--day", help="Week XVI network input: workday | weekend (weekend or public holiday)")
    ap.add_argument("--school", help="Week XVI network input: term | break")
    ap.add_argument("--cpd", metavar="FILE", help="CPDs learned by calibrate.py (JSON); uses the Week XVI network")
    ap.add_argument("--published", action="store_true",
                    help="use the model calibrated to PUBLISHED UB speeds (ub_published.py); needs --depart")
    ap.add_argument("--td", action="store_true",
                    help="with --published: time-dependent Dijkstra, each street timed when the car reaches it "
                         "(td_route.py); needs --depart")
    ap.add_argument("--speed-correction", metavar="FILE",
                    help="with --published: apply an optional speed-table correction (speed_correction.py, ANALYSIS.md 14); "
                         "the one tested so far was REJECTED")
    ap.add_argument("--range", action="store_true",
                    help="with --published --td: also print an 80%% range 'typically A-B min' (pred_range.py, "
                         "ANALYSIS.md 14.6); calibrated on 24 JICA runs from 3 corridors on 2 days")
    ap.add_argument("--bottlenecks", nargs="?", const=DEFAULT_BOTTLENECKS, metavar="FILE",
                    help="with --published: cap the speed on the 5 JICA-measured slow sections during their measured "
                         "windows, workdays only (bottlenecks.py, ANALYSIS.md 14.7); UNVALIDATED")
    ap.add_argument("--turn-restrictions", action="store_true",
                    help="with --published --td: also show the route that obeys the OpenStreetMap turn restrictions "
                         "(turn_restrictions.py, ANALYSIS.md 14.12); NOT VALIDATED")
    ap.add_argument("--coverage", action="store_true",
                    help="with --published: print the km within 300 m of a measured run and the unchecked km; with "
                         "--range also a range widened on unchecked km by an ASSUMED rule (coverage.py, ANALYSIS.md 14.14)")
    ap.add_argument("--rl", action="store_true",
                    help="route with the RL agent v2 (rl_router.py; data_osm, trained destinations only; SYNTHETIC "
                         "world); needs --from-place, --to-place, --depart")
    a = ap.parse_args()
    if a.rl:
        if not (a.from_place and a.to_place and a.depart):
            ap.error("--rl needs --from-place, --to-place and --depart")
        import rl_router
        sys.exit(rl_router.route_report(a.from_place, a.to_place, a.depart,
                                        rl_router.DEFAULT_DATA if a.data == "." else a.data))
    if a.speed_correction and not (a.published and a.depart):
        ap.error("--speed-correction needs --published and --depart")
    if a.bottlenecks and not (a.published and a.depart):
        ap.error("--bottlenecks needs --published and --depart")
    if a.range and not (a.published and a.td and a.depart):
        ap.error("--range needs --published --td --depart (the range is calibrated on TD-Dijkstra predictions)")
    if a.range and (a.speed_correction or a.bottlenecks):
        ap.error("--range is calibrated on plain TD predictions; leave out --speed-correction / --bottlenecks")
    if a.turn_restrictions and not (a.published and a.td and a.depart):
        ap.error("--turn-restrictions needs --published --td --depart (the restriction-aware search is TD-Dijkstra)")
    if a.turn_restrictions and a.range:
        ap.error("--range is calibrated on plain TD predictions; leave out --turn-restrictions")
    if a.coverage and not (a.published and a.depart):
        ap.error("--coverage needs --published --depart (it reports where the calibrated model's speeds are unchecked)")
    if a.coverage and a.compare:
        ap.error("--coverage reports one route; leave out --compare")
    if a.td and not (a.published and a.depart):
        ap.error("--td needs --published and --depart (the time-of-day table is the published calibration)")
    if a.td and (a.compare or a.cost != "time" or a.algo != "astar"):
        ap.error("--td optimises time with its own search; leave out --compare / --cost / --algo")
    global SHOW_ROADS
    SHOW_ROADS = a.roads
    try:
        weather = normalize(a.weather, WEATHER)
        tod = normalize(" ".join(a.time), TIME) if a.time else None
    except ValueError as err:
        ap.error(str(err))
    kmap = None
    if a.k_file:
        try:
            with open(a.k_file, encoding="utf-8") as fh:
                kmap = {c: float(v) for c, v in json.load(fh)["k"].items()}
        except (OSError, ValueError, KeyError) as err:
            ap.error(f"--k-file: {err}")
        if set(kmap) != {"local", "main", "arterial"}:
            ap.error("--k-file: k must have local, main, arterial")
    # Week XVI calendar network: any of --depart / --day / --school / --cpd selects it
    new_bn = bool(a.depart or a.day or a.school or a.cpd)
    day = school = None
    if new_bn:
        try:
            if a.depart:
                ev = calendar_ub.evidence(a.depart)
                if tod and tod != ev["time"]:
                    ap.error(f"--time {tod} contradicts --depart ({ev['time']}); give one of them")
                tod, day, school = ev["time"], ev["day"], ev["school"]
            if a.day:
                day = normalize("weekend_holiday" if a.day.strip().lower() in ("weekend", "holiday") else a.day, BN.DAY)
            if a.school:
                school = normalize(a.school, BN.SCHOOL)
        except ValueError as err:
            ap.error(str(err))
        try:
            bn = BN.CalendarBN.load(a.cpd) if a.cpd else BN.CalendarBN()
        except (OSError, ValueError, KeyError) as err:
            ap.error(f"--cpd: {err}")
    if (a.from_place or a.to_place) and (a.s if a.from_place else a.t):
        ap.error("give --from or --from-place (and --to or --to-place), not both")
    g = Graph().load(f"{a.data}/nodes.csv", f"{a.data}/edges.csv")
    load_stations(g, a.data)
    rows = PL.load(a.data)
    if (a.places is not None or a.search or a.from_place or a.to_place) and not rows:
        sys.exit(f"No places for {a.data}: run  python3 places.py build --data {a.data}  "
                 "(only real OSM graphs: data_osm, data_ub_full, ...)")
    if a.places is not None:
        return list_place_types(rows, a.places or None)
    if a.search:
        hits = PL.search(rows, a.search, limit=15)
        print(f"{len(hits)} match(es) for {a.search!r}:" if hits else f"No place matches {a.search!r}.")
        for sc, r in hits:
            print(f"  {r['id']:13} {PL.label(r)}  (node {r['node_id']}, {r['snap_m']} m, score {sc:.2f}){PL.snap_note(r)}")
        return
    if a.published:
        if not a.depart:
            ap.error("--published needs --depart (it uses finer time bands than --time)")
        import ub_published as UP
        try:
            params, params_note = published_params(a.data)
        except (FileNotFoundError, ValueError) as err:
            ap.error(str(err))
        band = None
        if a.range:
            import pred_range
            try:
                band = pred_range.load_band(a.data)
            except (OSError, ValueError) as err:
                ap.error(f"--range: {err}")
        ov = None
        if a.bottlenecks:
            import bottlenecks as BT
            try:
                ov = BT.load(a.bottlenecks, g, a.data)
            except (OSError, ValueError) as err:
                ap.error(f"--bottlenecks: {err}")
        corr = None
        if a.speed_correction:
            import speed_correction as SC
            try:
                corr = SC.load(a.speed_correction)
            except (OSError, ValueError) as err:
                ap.error(f"--speed-correction: {err}")
        streets = UP.Streets(g, rows) if (a.td or corr) else None
        if a.td:
            import td_route
            td_table, _, td_when = td_route.published_table(g, a.depart, weather or "clear", params, streets=streets)
        g, p, ev = UP.apply_published(g, a.depart, weather or "clear", params, places=rows, streets=streets)
        bands = ", ".join(f"{b}" if w == 1 else f"{w:.0%} {b}" for b, w in ev["bands"].items() if w > 0)
        print(f"[Published-calibrated] weather={weather or 'clear'}, time band={bands}, day={ev['day']}, "
              f"school={ev['school']} -> P(congestion low/medium/high) = {' / '.join(f'{p[l]:.2f}' for l in LEVEL)}"
              f" | fitted to published UB speeds (" + ("GPS 2013 study + JICA 2019-2020 GPS runs, v2"
                                                     if params.get("version") == 2 else
                                                     "GPS 2013 study + 2019-2021 city figures, v1") + "), E[travel time]"
              + (f" | {params_note}" if params_note else ""))
        if corr:
            dep = calendar_ub.parse_departure(a.depart)
            SC.apply_snapshot(g, corr, dep.hour * 60 + dep.minute)
            if a.td:
                td_table = SC.apply_table(td_table, g, streets, params, ev["day"], ev["school"], weather or "clear", corr)
            print(SC.describe(corr, a.speed_correction))
            SC.warn(corr, a.speed_correction)
        if ov:
            dep = calendar_ub.parse_departure(a.depart)
            BT.apply_snapshot(g, ov, dep.hour * 60 + dep.minute, ev["day"])
            if a.td:
                td_table = BT.apply_table(td_table, g, ov, ev["day"])
            print(BT.describe(ov))
            BT.warn()
    elif new_bn:
        if not (weather or tod or day or school):
            ap.error("the Week XVI network needs at least one of --weather / --time / --depart / --day / --school")
        p = bn.congestion_dist(weather, tod, day, school)
        g = apply_conditions(g, by_class=a.road_class or bool(kmap), k=kmap, dist=p,
                             expected="time" if a.expected_time else "congestion")
        print(f"[Bayes XVI] weather={weather or 'any'}, time={tod or 'any'}, day={day or 'any'}, "
              f"school={school or 'any'} -> P(congestion low/medium/high) = "
              f"{' / '.join(f'{p[l]:.2f}' for l in LEVEL)}, expected level {sum(p[l] * LEVEL_VALUE[l] for l in LEVEL):.2f}"
              + (" | road-class model" if a.road_class and not kmap else "")
              + (f" | fitted k {kmap['local']}/{kmap['main']}/{kmap['arterial']}" if kmap else "")
              + (" | E[travel time]" if a.expected_time else "")
              + f" | CPDs: {bn.source}")
        if bn.is_assumed():
            print(f"WARNING: {BN.ASSUMED_WARNING}", file=sys.stderr)
    elif weather or tod:
        g = apply_conditions(g, weather, tod, by_class=a.road_class or bool(kmap), k=kmap,
                             expected="time" if a.expected_time else "congestion")
        p = congestion_dist(weather, tod)
        print(f"[Bayes] weather={weather or 'any'}, time={tod or 'any'} -> "
              f"P(congestion low/medium/high) = {' / '.join(f'{p[l]:.2f}' for l in LEVEL)}, "
              f"expected level {expected_congestion(weather, tod):.2f}"
              + (" | road-class model" if a.road_class and not kmap else "")
              + (f" | fitted k {kmap['local']}/{kmap['main']}/{kmap['arterial']}" if kmap else "")
              + (" | E[travel time]" if a.expected_time else ""))
    elif a.road_class or a.expected_time or a.k_file:
        ap.error("--road-class / --expected-time / --k-file need --weather and/or --time")
    if a.list:
        return list_places(g)
    if a.from_place:
        a.s = place_node(g, rows, a.from_place, "From")
    if a.to_place:
        a.t = place_node(g, rows, a.to_place, "To  ")
    if not (a.s and a.t):
        return interactive(g, rows)
    for x in (a.s, a.t):
        if x not in g.nodes:
            sys.exit(f"Unknown node {x}. Use --list.")
    if a.td:
        r = td_route.show(g, td_table, a.s, a.t, td_when, ev, names, node_name, road_names if SHOW_ROADS else None)
        if band and r["path"]:
            print(pred_range.describe(r["minutes"], band))
        if a.coverage and r["path"]:
            import coverage as CV
            CV.show_td(g, td_table, r, td_when, a.data, band)
        if a.turn_restrictions and r["path"]:
            import turn_restrictions as TRS
            TRS.show(g, td_table, a.s, a.t, td_when, a.data, r, names, road_names if SHOW_ROADS else None)
        return
    compare(g, a.s, a.t, a.cost) if a.compare else show(g, a.algo, a.s, a.t, a.cost)
    if a.coverage:
        path = run_one(g, a.algo, a.s, a.t, a.cost)[0]
        if path:
            import coverage as CV
            CV.show_path(g, path, a.data)


if __name__ == "__main__":
    main()
