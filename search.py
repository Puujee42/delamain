"""search.py - Week XI: Uniform-Cost Search (Dijkstra) and A* on a graph.Graph.

    ucs(g, start, goal, cost="time")    -> (path, cost, nodes expanded)
    astar(g, start, goal, cost="time")  -> (path, cost, nodes expanded)

cost="time" uses edge minutes with the admissible heuristic g.heuristic_time_min
(straight line / fastest road speed, plus ALT landmark bounds where available);
cost="dist" uses km with the straight-line distance. Both return (None, inf, n)
if the goal cannot be reached.

    td_dijkstra(g, start, goal, depart_min, table)  -> (path, edges, minutes, labels expanded)

Time-dependent Dijkstra (ANALYSIS.md 13.13): every street is timed at the clock minute the car
reaches it, from a table of expected minutes per street on a 10-minute grid (linear interpolation
between grid points, wrapping at midnight). No U-turn unless the street is a dead end, no waiting.
fifo_violations(table) checks whether that table is FIFO, which is what makes it exact.

    python3 search.py      # tests (PASS/FAIL, exit code)
"""
import heapq
import itertools
import math

from graph import Graph


def _cost_index(cost):
    if cost not in ("time", "dist"):
        raise ValueError("cost must be 'time' or 'dist'")
    return 2 if cost == "time" else 1  # index into graph.neighbors() tuple


def _rebuild(parent, goal):
    path = [goal]
    while parent[path[-1]] is not None:
        path.append(parent[path[-1]])
    return path[::-1]


def ucs(g, start, goal, cost="time"):
    """Uniform-Cost Search (Dijkstra)."""
    ci = _cost_index(cost)
    tie = itertools.count()
    pq = [(0.0, next(tie), start)]
    best = {start: 0.0}
    parent = {start: None}
    done, expanded = set(), 0
    while pq:
        c, _, u = heapq.heappop(pq)
        if u in done:
            continue
        done.add(u)
        expanded += 1
        if u == goal:
            return _rebuild(parent, goal), c, expanded
        for nb in g.neighbors(u):
            v, w = nb[0], nb[ci]
            nc = c + w
            if nc < best.get(v, float("inf")):
                best[v] = nc
                parent[v] = u
                heapq.heappush(pq, (nc, next(tie), v))
    return None, float("inf"), expanded


def astar(g, start, goal, cost="time"):
    """A* with admissible straight-line heuristic."""
    ci = _cost_index(cost)

    def h(n):
        if cost == "time":
            return g.heuristic_time_min(n, goal)
        from graph import haversine_km
        _, la, lo = g.nodes[n]
        _, lb, lob = g.nodes[goal]
        return haversine_km(la, lo, lb, lob)  # <= road dist (detour >= 1)

    tie = itertools.count()
    pq = [(h(start), next(tie), 0.0, start)]
    best = {start: 0.0}
    parent = {start: None}
    done, expanded = set(), 0
    while pq:
        _, _, c, u = heapq.heappop(pq)
        if u in done:
            continue
        done.add(u)
        expanded += 1
        if u == goal:
            return _rebuild(parent, goal), c, expanded
        for nb in g.neighbors(u):
            v, w = nb[0], nb[ci]
            nc = c + w
            if nc < best.get(v, float("inf")):
                best[v] = nc
                parent[v] = u
                heapq.heappush(pq, (nc + h(v), next(tie), nc, v))
    return None, float("inf"), expanded


# ------------------------------ time-dependent Dijkstra ------------------------------
# A time table is a list of n rows (n * grid_min = 1440); row k holds the expected minutes of every
# edge of g.edges (same order). interp="linear": row k is the value at clock minute offset_min + k * grid_min
# (offset 5 = the 10-minute slot centres, where ub_published / rl_router.World evaluate the calibration),
# linear in between, and the last row joins the first across midnight. interp="step": row k holds for the
# whole slot [k * grid_min, (k + 1) * grid_min), the convention of the simulated world of section 13.
def td_lookup(table, minute, interp="linear", grid_min=10, offset_min=5.0):
    """(row_a, row_b, w): edge e takes (1 - w) * row_a[e] + w * row_b[e] minutes when entered at `minute`."""
    n = len(table)
    if n * grid_min != 1440:
        raise ValueError(f"table has {n} rows; need 1440 / grid_min = {1440 // grid_min}")
    if interp == "step":
        k = (int(math.floor(minute)) % 1440) // grid_min
        return table[k], table[k], 0.0
    if interp != "linear":
        raise ValueError("interp must be 'linear' or 'step'")
    x = ((minute - offset_min) % 1440) / grid_min
    k = int(x)
    return table[k % n], table[(k + 1) % n], x - k


def td_edge_minutes(table, e, minute, interp="linear", grid_min=10, offset_min=5.0):
    """Expected minutes of edge index e entered at clock `minute`."""
    a, b, w = td_lookup(table, minute, interp, grid_min, offset_min)
    return a[e] if w == 0.0 else (1 - w) * a[e] + w * b[e]


def td_drive(edges, depart_min, table, interp="linear", grid_min=10, offset_min=5.0):
    """Minutes of a fixed edge sequence, each street timed at the minute the car reaches it."""
    m = float(depart_min)
    for e in edges:
        m += td_edge_minutes(table, e, m, interp, grid_min, offset_min)
    return m - depart_min


def _td_index(g):
    """Edge index lists (cached on g; rebuilt if the edge list changes)."""
    c = getattr(g, "_td_cache", None)
    if c is None or c[0] is not g.edges or c[1] != len(g.edges):
        src = [e["src"] for e in g.edges]
        dst = [e["dst"] for e in g.edges]
        out = {}
        for i, s in enumerate(src):
            out.setdefault(s, []).append(i)
        c = (g.edges, len(g.edges), src, dst, out)
        g._td_cache = c
    return c[2], c[3], c[4]


def td_dijkstra(g, start, goal, depart_min, table, interp="linear", grid_min=10, offset_min=5.0, no_uturn=True):
    """Time-dependent Dijkstra (earliest arrival) leaving `start` at clock minute `depart_min`.

    Each street costs its expected minutes at the clock minute the car ENTERS it (td_lookup). Labels
    are (street just driven, arrival minute), so the turn rule is the one of rl_router.TDTable (the
    exact reference of section 13): no U-turn back to the node the car came from unless it is the only
    street out (dead end). No waiting. Exact when the table is FIFO (fifo_violations); on a non-FIFO
    table it is still a valid route, but entering a street later could have been faster.
    Returns (node path, edge indices, minutes, labels expanded); (None, None, inf, n) if unreachable."""
    if start == goal:
        return [start], [], 0.0, 0
    src, dst, out = _td_index(g)
    t0 = float(depart_min)
    tie = itertools.count()
    pq = [(t0, next(tie), -1)]                 # -1: at the start, no previous street
    best, par, done, expanded = {}, {}, set(), 0
    while pq:
        t, _, s = heapq.heappop(pq)
        if s in done:
            continue
        done.add(s)
        expanded += 1
        node = start if s < 0 else dst[s]
        if node == goal:
            edges = []
            while s >= 0:
                edges.append(s)
                s = par[s]
            edges.reverse()
            return [start] + [dst[e] for e in edges], edges, t - t0, expanded
        outs = out.get(node, [])
        if no_uturn and s >= 0:
            outs = [e for e in outs if dst[e] != src[s]] or outs
        a, b, w = td_lookup(table, t, interp, grid_min, offset_min)
        for e in outs:
            nt = t + (a[e] if w == 0.0 else (1 - w) * a[e] + w * b[e])
            if nt < best.get(e, math.inf):
                best[e], par[e] = nt, s
                heapq.heappush(pq, (nt, next(tie), e))
    return None, None, math.inf, expanded


def fifo_violations(table, interp="linear", grid_min=10):
    """FIFO check: does entering a street later ever mean leaving it earlier?
    linear: arrival t + tau(t) falls on a grid interval iff tau drops by more than grid_min minutes over it;
    step: at every slot boundary where tau drops, a car entering just before leaves later than one entering
    at the boundary, by the drop. Returns {pairs checked, violating (edge, interval) pairs, edges with any,
    worst violation in minutes, steepest fall of a street's time over one grid interval}."""
    n, E = len(table), len(table[0])
    bad, worst, steepest, edges_bad = 0, 0.0, 0.0, set()
    for k in range(n):
        a, b = table[k], table[(k + 1) % n]
        for e in range(E):
            fall = a[e] - b[e]
            steepest = max(steepest, fall)
            drop = fall - (grid_min if interp == "linear" else 0.0)
            if drop > 1e-12:
                bad += 1
                edges_bad.add(e)
                worst = max(worst, drop)
    return {"interp": interp, "pairs": n * E, "violations": bad, "edges": E, "edges_violating": len(edges_bad),
            "worst_min": worst, "steepest_fall_per_grid_min": steepest}


# ------------------------------ tests ------------------------------
def _fmt(g, path):
    return " -> ".join(g.nodes[i][0] for i in path) if path else "no path"


def run_tests():
    """Week XI search tests (PASS/FAIL lines); returns True if all pass."""
    g = Graph().load()
    ids = list(g.nodes)
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"[{'PASS' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    # 1. Known route
    p, c, _ = ucs(g, "N01", "N15")
    check("UCS finds Sukhbaatar Sq -> Buyant-Ukhaa", p and p[0] == "N01" and p[-1] == "N15")

    # 2. Start == goal
    p, c, _ = astar(g, "N01", "N01")
    check("A* start==goal gives cost 0", p == ["N01"] and c == 0)

    # 3. UCS and A* agree on optimal cost for ALL pairs, both cost types
    mismatch, a_better, total = 0, 0, 0
    for cost in ("time", "dist"):
        for s in ids:
            for t in ids:
                pu, cu, eu = ucs(g, s, t, cost)
                pa, ca, ea = astar(g, s, t, cost)
                total += 1
                if abs(cu - ca) > 1e-9 or (pu is None) != (pa is None):
                    mismatch += 1
                if ea < eu:
                    a_better += 1
    check(f"UCS == A* optimal cost on all {total} pairs (mismatches: {mismatch})", mismatch == 0)
    print(f"      A* expanded fewer nodes than UCS on {a_better}/{total} pairs")

    # 4. One-way respected: Gandan(N13)->Ard Cinema(N03) exists, reverse edge direct does not
    direct_rev = any(e["dst"] == "N13" for e in g.adj["N03"])
    check("One-way street not usable in reverse", not direct_rev)

    # 5. Blocked road ignored: N11-N04 must not be an edge
    blocked = any(e["dst"] == "N04" for e in g.adj["N11"])
    check("Blocked road (Khan-Uul Link) not used", not blocked)

    # 6. Congestion changes the route/time: compare dist vs time optimum
    _, t_time, _ = ucs(g, "N01", "N08", "time")
    pd, _, _ = ucs(g, "N01", "N08", "dist")
    pt, _, _ = ucs(g, "N01", "N08", "time")
    print(f"      Shortest by distance: {_fmt(g, pd)}")
    print(f"      Fastest by time:      {_fmt(g, pt)} ({t_time:.1f} min)")

    # 7. Unreachable node
    g.nodes["X99"] = ("Island", 0.0, 0.0)
    p, c, _ = ucs(g, "N01", "X99")
    check("Unreachable goal returns no path", p is None and c == float("inf"))

    print("\nALL TESTS PASSED" if ok else "\nSOME TESTS FAILED")
    return ok


if __name__ == "__main__":
    import sys
    sys.exit(0 if run_tests() else 1)