"""test_td.py - checks of time-dependent Dijkstra (search.td_dijkstra, td_route.py, app.py --td; ANALYSIS.md 13.13).

    python3 test_td.py

1. Hand-checked graph where the snapshot route and the TD route differ (times written below):

        A --5--> B --(B-D)--> D          B-D: 10 min until 08:00, 2 min from 08:00 (slot rows)
        A --6--> C --7--> D              B --5--> A, C --6--> A (back streets)

   Linear lookup, grid points at the slot centres (07:55 = 10, 08:05 = 2): entered at t in [07:55, 08:05]
   B-D takes 10 - 0.8 (t - 07:55). Leaving A at 07:54, B is reached at 07:59: 5 + 6.8 = 11.8 min via B.
   The snapshot frozen at 07:54 sees B-D = 10 and takes C (13 min). At 07:50: 5 + 10 = 15 > 13, via C.
   Step lookup (the simulated world): at 07:56, B reached at 08:01: 5 + 2 = 7 (= test_rl's hand value).
2. No-U-turn rule (the one of rl_router.TDTable) on a non-FIFO step table where a U-turn would 'wait':
   S-G 20 min before 08:00, 1 min after; S-Y 3, Y-S 3, Y-Z 1, Z-Y 1 (Z is a dead end).
   Leaving S at 07:57: direct 20; with U-turns S-Y-S-G = 3+3+1 = 7; under the rule (no U-turn unless
   forced) S-Y-Z-Y-S-G = 3+1+1+3+1 = 9 (the U-turn at the dead end Z is forced, so allowed). With S-G
   falling only 8 min (FIFO under linear lookup), the direct street wins: 9 - 0.2 * 8 = 7.4 min.
3. FIFO check: a hand table with one jump, and the calibrated data_osm tables (0 linear violations).
4. Midnight: linear lookup between 23:55 and 00:05; a trip across midnight (hand values).
5. Agreement with td_exact (rl_router.td_dijkstra) on RL test trips: step lookup = identical paths and
   times; linear lookup is consistent and never slower than the snapshot route or td_exact's route on its
   own table (SYNTHETIC trips).
6. td_route.published_table at a slot centre = --published's edge times; app.py --td runs, needs
   --published, and plain --published output is unchanged.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import search as SR  # noqa: E402
from graph import Graph  # noqa: E402

FAILS = []


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


def close(a, b, tol=1e-9):
    return abs(a - b) <= tol


def load_graph(nodes, edges):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "nodes.csv"), "w") as f:
        f.write(nodes)
    with open(os.path.join(d, "edges.csv"), "w") as f:
        f.write(edges)
    return Graph().load(os.path.join(d, "nodes.csv"), os.path.join(d, "edges.csv"))


HEAD = "from,to,road,speed_limit_kmh,oneway,base_congestion,blocked\n"
NODES = "id,name,lat,lon\nA,A,47.900,106.900\nB,B,47.900,106.910\nC,C,47.895,106.905\nD,D,47.900,106.920\n"
EDGES = HEAD + "A,B,ab,40,1,0,0\nB,D,bd,40,1,0,0\nA,C,ac,40,1,0,0\nC,D,cd,40,1,0,0\nB,A,ba,40,1,0,0\nC,A,ca,40,1,0,0\n"
TIMES = {"ab": 5.0, "ac": 6.0, "cd": 7.0, "ba": 5.0, "ca": 6.0}


def hand_table(g, changes):
    """144 rows; changes = {road: (value before slot k0, value from k0, k0)}."""
    T = []
    for k in range(144):
        row = []
        for e in g.edges:
            if e["road"] in changes:
                a, b, k0 = changes[e["road"]]
                row.append(a if k < k0 else b)
            else:
                row.append(TIMES[e["road"]])
        T.append(row)
    return T


def first_via(g, path):
    return path[1] if path and len(path) > 1 else None


def test_hand_graph():
    g = load_graph(NODES, EDGES)
    T = hand_table(g, {"bd": (10.0, 2.0, 48)})
    # linear lookup (the product)
    for m0, want, via in ((474.0, 11.8, "B"), (470.0, 13.0, "C"), (472.5 - 0.01, 13.0, "C"), (480.0, 5 + 10 - 0.8 * 10, "B")):
        p, e, t, _ = SR.td_dijkstra(g, "A", "D", m0, T, "linear")
        check(close(t, want) and first_via(g, p) == via,
              f"linear: A->D leaving {m0:.2f} = {t:.3f} min via {first_via(g, p)} (hand {want:.3f} via {via})")
        check(close(SR.td_drive(e, m0, T, "linear"), t), f"linear: td_drive of the path = its time ({t:.3f})")
    # step lookup (the simulated world's convention), test_rl's hand values
    for m0, want, via in ((470.0, 13.0, "C"), (476.0, 7.0, "B"), (400.0, 13.0, "C"), (600.0, 7.0, "B")):
        p, e, t, _ = SR.td_dijkstra(g, "A", "D", m0, T, "step")
        check(close(t, want) and first_via(g, p) == via, f"step: A->D leaving {m0:.0f} = {t:.2f} via {first_via(g, p)} "
                                                          f"(hand {want} via {via})")
    # the snapshot (frozen at departure) differs from TD at 07:54
    gs = load_graph(NODES, EDGES)
    a, b, w = SR.td_lookup(T, 474.0)
    for i, e in enumerate(gs.edges):
        e["time_min"] = (1 - w) * a[i] + w * b[i]
    ps, cs, _ = SR.astar(gs, "A", "D")
    pt, et, tt, _ = SR.td_dijkstra(g, "A", "D", 474.0, T, "linear")
    import td_route as TR
    se = TR.edges_of(gs, ps)
    check(ps == ["A", "C", "D"] and close(cs, 13.0), f"snapshot A* frozen at 07:54: {'-'.join(ps)} predicts {cs:.2f} (hand A-C-D 13)")
    check(pt == ["A", "B", "D"] and close(tt, 11.8) and se != et,
          f"TD at 07:54: {'-'.join(pt)} {tt:.2f} min, a different route from the snapshot, 1.2 min faster")
    check(close(SR.td_drive(se, 474.0, T), 13.0), "snapshot route re-timed as the trip proceeds = 13.00 (C-D does not change)")
    # start == goal, unreachable
    p, e, t, _ = SR.td_dijkstra(g, "A", "A", 480.0, T)
    check(p == ["A"] and e == [] and t == 0.0, "start == goal: path [A], 0 min")
    p, e, t, _ = SR.td_dijkstra(g, "D", "A", 480.0, T)
    check(p is None and t == float("inf"), "unreachable goal (D has no street out): None, inf")


def test_no_uturn():
    nodes = ("id,name,lat,lon\nS,S,47.90,106.90\nY,Y,47.90,106.91\nZ,Z,47.90,106.92\nG,G,47.91,106.90\n")
    edges = HEAD + "S,G,sg,40,1,0,0\nS,Y,sy,40,1,0,0\nY,S,ys,40,1,0,0\nY,Z,yz,40,1,0,0\nZ,Y,zy,40,1,0,0\n"
    g = load_graph(nodes, edges)
    base = {"sy": 3.0, "ys": 3.0, "yz": 1.0, "zy": 1.0}
    T = [[(20.0 if k < 48 else 1.0) if e["road"] == "sg" else base[e["road"]] for e in g.edges] for k in range(144)]
    check(SR.fifo_violations(T, "step")["violations"] == 1, "this step table is not FIFO (S-G falls 19 min at 08:00)")
    p, _, t, _ = SR.td_dijkstra(g, "S", "G", 477.0, T, "step")
    check(close(t, 9.0) and p == ["S", "Y", "Z", "Y", "S", "G"],
          f"no U-turn unless forced: {'-'.join(p)} = {t:.0f} min (hand S-Y-Z-Y-S-G 9; the U-turn at dead end Z is forced)")
    p, _, t, _ = SR.td_dijkstra(g, "S", "G", 477.0, T, "step", no_uturn=False)
    check(close(t, 7.0) and p == ["S", "Y", "S", "G"], f"with U-turns allowed it would 'wait': {'-'.join(p)} = {t:.0f} min (hand 7)")
    T2 = [[(9.0 if k < 48 else 1.0) if e["road"] == "sg" else base[e["road"]] for e in g.edges] for k in range(144)]
    p, _, t, _ = SR.td_dijkstra(g, "S", "G", 477.0, T2, "linear")
    check(SR.fifo_violations(T2, "linear")["violations"] == 0 and p == ["S", "G"] and close(t, 9 - 0.2 * 8),
          f"S-G 9 -> 1 min (falls 8 in 10 minutes, FIFO with linear lookup): no detour pays, direct {t:.2f} min (hand 7.40)")


def test_fifo():
    T = [[15.0] for _ in range(144)]
    T[10][0] = 30.0                                     # 01:45 = 30 min, 01:55 = 15: falls 15 in 10 minutes
    lin, stp = SR.fifo_violations(T, "linear"), SR.fifo_violations(T, "step")
    check(lin["violations"] == 1 and close(lin["worst_min"], 5.0), f"linear: one violation of 5 min (fall 15 > 10): {lin}")
    check(stp["violations"] == 1 and close(stp["worst_min"], 15.0), f"step: one violation of 15 min: {stp}")
    T[10][0] = 24.0                                      # falls 9 in 10 minutes: FIFO with linear lookup
    check(SR.fifo_violations(T, "linear")["violations"] == 0 and SR.fifo_violations(T, "step")["violations"] == 1,
          "fall of 9 min in 10: FIFO with linear lookup, not with step lookup")
    import places as PL
    import td_route as TR
    import ub_published as UP
    g = Graph().load("data_osm/nodes.csv", "data_osm/edges.csv")
    S = UP.Streets(g, PL.load("data_osm"))
    for dep in ("2026-12-23 08:15", "2026-12-26 08:15"):
        T, ev, _ = TR.published_table(g, dep, "clear", streets=S)
        r = TR.fifo_report(T)
        check(r["linear"]["violations"] == 0, f"data_osm --published table ({ev['day']}): 0 linear FIFO violations of "
                                              f"{r['linear']['pairs']}, steepest fall {r['linear']['steepest_fall_per_grid_min']:.2f} min / 10 min; "
                                              f"step lookup has {r['step']['violations']}")


def test_midnight():
    g = load_graph(NODES, EDGES)
    T = hand_table(g, {"bd": (10.0, 2.0, 48)})          # B-D: 10 from 00:00 to 08:00, 2 after (also 23:55)
    bd = next(i for i, e in enumerate(g.edges) if e["road"] == "bd")
    for m, want in ((1435.0, 2.0), (1438.0, 0.7 * 2 + 0.3 * 10), (2.0, 0.3 * 2 + 0.7 * 10), (5.0, 10.0),
                    (1440.0 + 2.0, 0.3 * 2 + 0.7 * 10), (-3.0, 0.8 * 2 + 0.2 * 10)):
        check(close(SR.td_edge_minutes(T, bd, m), want), f"linear lookup of B-D at minute {m:g}: "
                                                         f"{SR.td_edge_minutes(T, bd, m):.3f} (hand {want:.3f})")
    check(SR.td_edge_minutes(T, bd, 1439.9, "step") == 2.0 and SR.td_edge_minutes(T, bd, 1440.1, "step") == 10.0,
          "step lookup: 23:59.9 uses the last slot, 24:00.1 the first")
    for m0, want in ((1432.0, 5 + 0.8 * 2 + 0.2 * 10), (1437.0, 5 + 0.3 * 2 + 0.7 * 10)):
        p, e, t, _ = SR.td_dijkstra(g, "A", "D", m0, T)
        check(close(t, want) and first_via(g, p) == "B", f"across midnight: leaving A at {m0:g} -> {t:.2f} min via B (hand {want:.2f})")
    p, e, t, _ = SR.td_dijkstra(g, "A", "D", 1439.0, T)
    check(close(t, 13.0) and first_via(g, p) == "C", f"leaving 23:59: B-D at 00:04 is 9.2, so via C, {t:.2f} (hand 13)")


def test_agreement():
    import rl_experiments as X
    import rl_router as RR
    W = X.world()
    T = {d: W.L_mean[d] for d in RR.DAYS}
    same = n = 0
    worst = bad_lin = 0.0
    for di, dest in enumerate(X.dest_list()[:2]):
        for o, m0, day, u, z in X.test_trips(W, dest, 50, X.TEST_SEED + 1000 * di):
            n += 1
            r_ref, t_ref = RR.td_dijkstra(W, o, dest, m0, day)
            _, e_x, t_x, _ = SR.td_dijkstra(W.g, o, dest, m0, T[day], "step")
            same += e_x == r_ref
            worst = max(worst, abs(t_x - t_ref))
            _, e_l, t_l, _ = SR.td_dijkstra(W.g, o, dest, m0, T[day], "linear")
            r_cur, _ = RR.astar_edges(W, RR.expected_times(W, m0, day), o, dest)
            own = SR.td_drive(e_l, m0, T[day])
            bad_lin = max(bad_lin, abs(own - t_l), t_l - SR.td_drive(r_cur, m0, T[day]), t_l - SR.td_drive(r_ref, m0, T[day]))
    check(same == n and worst <= 1e-9, f"step lookup = td_exact on {n} RL test trips: identical paths {same}/{n}, max |dt| {worst:.1e}")
    check(bad_lin <= 1e-9, f"linear lookup: time = its path re-driven, never slower than the snapshot route or td_exact's route "
                           f"on the same table (worst {bad_lin:+.1e} min; SYNTHETIC trips)")


def test_published_and_app():
    import numpy as np
    import places as PL
    import td_route as TR
    import ub_published as UP
    g = Graph().load("data_osm/nodes.csv", "data_osm/edges.csv")
    S = UP.Streets(g, PL.load("data_osm"))
    T, ev, when = TR.published_table(g, "2026-12-23 08:15", "snow", streets=S)
    g2, _, _ = UP.apply_published(g, "2026-12-23 08:15", "snow", streets=S)
    snap = np.array([e["time_min"] for e in g2.edges])
    row = np.array(T[(8 * 60 + 15 - 5) // 10])
    check(np.abs(row - snap).max() < 1e-9, f"TD table at 08:15 (a slot centre) = --published edge times (max diff "
                                           f"{np.abs(row - snap).max():.1e})")
    base = [sys.executable, "app.py", "--data", "data_osm", "--published", "--from-place", "Зайсан",
            "--to-place", "Нарантуул зах", "--depart", "2026-12-23 19:10"]
    r = subprocess.run(base + ["--td"], cwd=HERE, capture_output=True, text=True)
    check(r.returncode == 0 and "[TD-Dijkstra]" in r.stdout and "Snapshot A*" in r.stdout,
          "app.py --published --td runs and prints the TD route and the snapshot comparison")
    r0 = subprocess.run(base, cwd=HERE, capture_output=True, text=True)
    check(r0.returncode == 0 and "[ASTAR]" in r0.stdout and "TD-Dijkstra" not in r0.stdout,
          "app.py --published without --td: unchanged A* output")
    r1 = subprocess.run([sys.executable, "app.py", "--from", "N01", "--to", "N15", "--td"], cwd=HERE,
                        capture_output=True, text=True)
    check(r1.returncode != 0 and "--td needs --published" in r1.stderr, "app.py --td without --published: clear error")


if __name__ == "__main__":
    os.chdir(HERE)
    for t in (test_hand_graph, test_no_uturn, test_fifo, test_midnight, test_agreement, test_published_and_app):
        print(f"--- {t.__name__}")
        t()
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)
