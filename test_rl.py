"""test_rl.py - checks of the RL router v2 (rl_router.py, ANALYSIS.md section 13).

    python3 test_rl.py

1. A hand-checked 4-node graph (times written below, nothing calibrated):

        A --5--> B --10 before 08:00 / 2 from 08:00--> D        (D = destination)
        A --6--> C --7--> D ;  B --5--> A, C --6--> A  (back streets, for the U-turn rule)

   V*(A, 07:50) = 13 (via C: B would be reached at 07:55, still 10 min); V*(A, 07:56) = 7 (via B, reached
   08:01). The "current" system frozen at 07:56 still sees 10 min on B-D and goes via C (13 min):
   the time-dependent reference and the RL take B (7 min).
2. V* match: TDTable (backward DP) = time-dependent Dijkstra = hand values.
3. RL: exact fixed point at the grid points = V*; after Q-learning with noise (SYNTHETIC) the values
   stay within 2 %, every greedy trip arrives, no loops.
4. Leak check: on the mean-time world the RL never beats td_exact.
5. Reproducible test trips whatever the Python hash seed (sample_trip once iterated a set).
6. data_osm (real OSM graph, SYNTHETIC times): DP route = Dijkstra within 1 %, never faster; the saved
   final agent (if trained) arrives on every trip with no loop and never beats td_exact on mean times.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import rl_router as RR  # noqa: E402
from graph import Graph  # noqa: E402

FAILS = []


def check(cond, msg):
    print(f"[{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


NODES = "id,name,lat,lon\nA,A,47.900,106.900\nB,B,47.900,106.910\nC,C,47.895,106.905\nD,D,47.900,106.920\n"
EDGES = ("from,to,road,speed_limit_kmh,oneway,base_congestion,blocked\n"
         "A,B,ab,40,1,0,0\nB,D,bd,40,1,0,0\nA,C,ac,40,1,0,0\nC,D,cd,40,1,0,0\nB,A,ba,40,1,0,0\nC,A,ca,40,1,0,0\n")
TIMES = {"ab": 5.0, "bd": None, "ac": 6.0, "cd": 7.0, "ba": 5.0, "ca": 6.0}


def small_world(sigma_day=0.0, sigma_edge=0.0, share=0.0):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "nodes.csv"), "w") as f:
        f.write(NODES)
    with open(os.path.join(d, "edges.csv"), "w") as f:
        f.write(EDGES)
    g = Graph().load(os.path.join(d, "nodes.csv"), os.path.join(d, "edges.csv"))
    mean = np.zeros((144, len(g.edges)))
    for i, e in enumerate(g.edges):
        if e["road"] == "bd":
            mean[:, i] = 10.0
            mean[48:, i] = 2.0           # from 08:00 (slot 48) B-D takes 2 minutes
        else:
            mean[:, i] = TIMES[e["road"]]
    sh = np.full_like(mean, share)
    return RR.World.from_tables(g, {d_: mean for d_ in RR.DAYS}, {d_: sh for d_ in RR.DAYS}, 40.0,
                                sigma_day=sigma_day, sigma_edge=sigma_edge)


def test_hand_graph():
    W = small_world()
    for m0, want, via in ((470.0, 13.0, "C"), (476.0, 7.0, "B"), (400.0, 13.0, "C"), (600.0, 7.0, "B")):
        path, t = RR.td_dijkstra(W, "A", "D", m0, "workday")
        check(abs(t - want) < 1e-9 and W.dst[path[0]] == via,
              f"td_dijkstra A->D at {m0 / 60:.2f} h = {t:.2f} min via {W.dst[path[0]]} (hand: {want} via {via})")
        for day in RR.DAYS:
            T = RR.TDTable(W, "D", day, h=1.0)
            check(abs(T.value("A", m0) - want) < 1e-6, f"TDTable V*(A, {m0:.0f}) {day} = {T.value('A', m0):.4f} (hand {want})")
            p2, t2, ok, lp = T.route("A", m0)
            check(ok and not lp and abs(t2 - want) < 1e-9, f"TDTable route at {m0:.0f} = {t2:.2f} min, arrived, no loop")
    # the current system (frozen at departure) vs time-dependent at 07:56
    r_cur, p_cur = RR.astar_edges(W, RR.expected_times(W, 476.0, "workday"), "A", "D")
    t_cur = RR.drive_mean(W, r_cur, 476.0, "workday")
    check(abs(p_cur - 13.0) < 1e-9 and abs(t_cur - 13.0) < 1e-9 and W.dst[r_cur[0]] == "C",
          f"current at 07:56 takes C, 13 min (td_exact: 7 min) -> the time-dependent gain the hand graph shows")
    # no-U-turn edge DP: after arriving at B from A, V(B) must not use B->A
    T = RR.TDTable(W, "D", "workday")
    e_ab = [i for i, e in enumerate(W.g.edges) if e["road"] == "ab"][0]
    check(abs(T.edge_values(np.array([e_ab]), np.array([475.0]))[0] - 10.0) < 1e-6,
          "U(A->B, arrive 07:55) = 10 (B->D only; no U-turn back to A)")


def test_rl_small():
    W = small_world()
    tabs = {d: RR.TDTable(W, "D", d) for d in RR.DAYS}
    ag = RR.GridQAgent(W, "D", repr_="interp144", K=4, double=True, init="warm", tables=tabs)
    ag.solve("none")
    pts = ag.points
    # B-D jumps 10 -> 2 at 08:00 and back to 10 at midnight (the table wraps over 24 h)
    far = [m for m in pts if min(abs(m - 480), m, 1440 - m) > 30]
    errs = [abs(ag.value("A", m, "workday") - tabs["workday"].value("A", m)) for m in far]
    check(max(errs) < 1e-6, f"exact fixed point = V* at the {len(far)} grid points > 30 min from a jump "
                            f"(max diff {max(errs):.2e} min)")
    near = [abs(ag.value("A", m, "workday") - tabs["workday"].value("A", m)) for m in pts if m not in far]
    check(max(near) <= 8.0, f"at the 08:00 / midnight jumps (10 -> 2 min) the 10-minute grid aliases: max error "
                            f"{max(near):.2f} min <= the 8-minute jump (a known limit of the representation)")
    # Q-learning with noise from the warm start (SYNTHETIC noise: share 0.5, sigma_day 0.15, street 0.10)
    Wn = small_world(sigma_day=0.15, sigma_edge=0.10, share=0.5)
    agn = RR.GridQAgent(Wn, "D", repr_="interp144", K=16, double=True, init="warm", tables=tabs)
    agn.train(60, np.random.default_rng(0))
    # target: the exact fixed point with the noise integrated (near the 08:00 jump it differs from the
    # mean-time V*: arriving at B around 08:00 is a coin flip between 10 and 2 minutes)
    agq = RR.GridQAgent(Wn, "D", repr_="interp144", double=False, init="warm", tables=tabs).solve("quad")
    rel = [abs(agn.value("A", m, d) - agq.value("A", m, d)) / agq.value("A", m, d) for m in pts for d in RR.DAYS]
    check(max(rel) < 0.02, f"after 60 noisy rounds V within 2 % of the exact noisy fixed point at all grid points "
                           f"(max {max(rel) * 100:.2f} %)")
    relv = [abs(agn.value("A", m, d) - tabs[d].value("A", m)) / tabs[d].value("A", m) for m in far for d in RR.DAYS]
    check(max(relv) < 0.02, f"away from the jump (> 30 min) V within 2 % of V* (max {max(relv) * 100:.2f} %)")
    rng = np.random.default_rng(1)
    ok_all, loop_any, leak = True, False, 0
    for _ in range(300):
        m0 = float(rng.uniform(0, 1440))
        day = RR.DAYS[int(rng.integers(2))]
        z = rng.standard_normal(len(Wn.src))
        t, path, ok, lp = agn.run("A", m0, day, float(rng.standard_normal()), z)
        ok_all &= ok
        loop_any |= lp
        tm, _, okm, lpm = agn.run("A", m0, day, mean_world=True)
        _, ttd = RR.td_dijkstra(W, "A", "D", m0, day)
        ok_all &= okm
        loop_any |= lpm
        leak += tm < ttd - 1e-9
    check(ok_all and not loop_any, "300 greedy trips (noisy and mean-time): all arrive, no loop")
    check(leak == 0, f"leak check: RL faster than td_exact on the mean-time world in {leak} of 300 trips (must be 0)")
    # run_many == run, same draws
    u = rng.standard_normal(5)
    Z = rng.standard_normal((5, len(Wn.src)))
    tm, okm, lpm = agn.run_many("A", 470.0, "workday", u, Z)
    single = [agn.run("A", 470.0, "workday", float(u[i]), Z[i])[0] for i in range(5)]
    check(np.allclose(tm, single), "run_many gives the same minutes as run (common random numbers)")
    rr = RR.td_dijkstra(W, "A", "D", 470.0, "workday")[0]
    check(np.allclose(RR.drive_many(Wn, rr, 470.0, "workday", u, Z),
                      [RR.drive_crn(Wn, rr, 470.0, "workday", float(u[i]), Z[i]) for i in range(5)]),
          "drive_many == drive_crn")


def test_hash_seed():
    code = ("import sys; sys.path.insert(0, %r); import numpy as np, test_rl as T, rl_router as RR\n"
            "W = T.small_world()\n"
            "class R: pass\n"
            "a = R(); a.W, a.dest, a.reach = W, 'D', {'A', 'B', 'C', 'D'}\n"
            "rng = np.random.default_rng(3)\n"
            "print([RR.sample_trip(rng, a, min_km=0)[0] for _ in range(12)])" % HERE)
    outs = set()
    for seed in ("1", "2", "3"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        outs.add(subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=HERE).stdout)
    check(len(outs) == 1 and "A" in next(iter(outs)), "test trips are the same under 3 different hash seeds")


def test_osm():
    if not os.path.exists(os.path.join(HERE, "data_osm", "edges.csv")):
        print("[skip] data_osm not present")
        return
    g, rows, S, W, p = RR.load_world()
    dest, day = "N1263", "workday"
    T = RR.TDTable(W, dest, day)
    rng = np.random.default_rng(21)

    class Rch:
        pass
    R = Rch()
    R.W, R.dest = W, dest
    R.reach = set(RR.GridQAgent(W, dest, init="optimistic").reach)
    worst, faster = 0.0, 0
    trips = [RR.sample_trip(rng, R) for _ in range(40)]
    for o, m0, _d, _u in trips:
        _, tt = RR.td_dijkstra(W, o, dest, m0, day)
        _, tm, ok, lp = T.route(o, m0)
        worst = max(worst, (tm - tt) / tt)
        faster += tm < tt - 1e-9
    check(worst < 0.01 and faster == 0, f"data_osm: no-U-turn DP route vs Dijkstra worst +{worst * 100:.3f} %, "
                                         f"faster in {faster} of 40")
    f = os.path.join(HERE, "results", "rl13_agents", f"{dest}_sdcal_lam0.npz")
    if not os.path.exists(f):
        print("[skip] no trained final agent yet (python3 rl_experiments.py train)")
        return
    ag = RR.GridQAgent.load(W, f)
    ok_all, loop_any, leak, gaps = True, False, 0, []
    for o, m0, d, u in trips:
        tm, _, ok, lp = ag.run(o, m0, d, mean_world=True)
        _, tt = RR.td_dijkstra(W, o, dest, m0, d)
        ok_all &= ok
        loop_any |= lp
        leak += tm < tt - 1e-6
        gaps.append((tm - tt) / tt)
    check(ok_all and not loop_any, "data_osm final agent: 40 mean-time trips all arrive, no loop")
    check(leak == 0 and max(gaps) < 0.01, f"data_osm leak check: RL never faster than td_exact "
                                          f"({leak} of 40), worst gap +{max(gaps) * 100:.2f} %")


if __name__ == "__main__":
    test_hand_graph()
    test_rl_small()
    test_hash_seed()
    test_osm()
    print(f"\n{'ALL PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
    sys.exit(1 if FAILS else 0)
