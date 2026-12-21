"""rl_experiments.py - the studies of ANALYSIS.md section 13 (RL router v2). Every number is SYNTHETIC:
simulated in rl_router.World (built from the ub_published v2 calibration), never measured UB data.

    python3 rl_experiments.py ref         # exact reference: DP vs time-dependent Dijkstra, FIFO check
    python3 rl_experiments.py alias       # time representation: 8 bins / 144 slots / 144 + 288 interpolated
    python3 rl_experiments.py converge    # 200/400/700-round trial on N1263, convergence curves
    python3 rl_experiments.py train       # final agents, 8 destinations
    python3 rl_experiments.py eval        # >= 2000 held-out test trips, common random numbers (+ part A)
    python3 rl_experiments.py risk        # part B: mean + lambda * sd, Pareto table
    python3 rl_experiments.py sigma       # part C: sigma_day 0.15 / 0.30 / 0.50 (ASSUMED values)
    python3 rl_experiments.py realfix     # part D: residual correction on the 24 real JICA runs

Outputs: results/rl13_*.csv / .json / .png (new files; nothing older is overwritten).
"""
import csv
import json
import math
import multiprocessing as mp
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import rl_router as RR  # noqa: E402

RES = os.path.join(HERE, "results")
AGENT_DIR = os.path.join(RES, "rl13_agents")
MAIN_DEST = "N1263"          # Sukhbaatar Square on data_osm
TRAIN_SEED = 1000            # training seeds: TRAIN_SEED + destination index (+ config offsets)
TEST_SEED = 777_000          # test trips: a different seed family, never used in training
_G = {}


def world():
    if "W" not in _G:
        g, rows, S, W, p = RR.load_world()
        _G.update(g=g, rows=rows, W=W, dests=RR.destinations(rows))
    return _G["W"]


def pool(n):
    world()                                    # load once, then fork: workers share it
    return mp.get_context("fork").Pool(n)


def write_csv(path, rows):
    keys = list(rows[0].keys())
    for r in rows[1:]:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {path}")


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    print(f"wrote {path}")


class _Reach:
    """Minimal stand-in for RR.sample_trip (origins that reach dest, >= 2 km away)."""

    def __init__(self, W, dest):
        self.W, self.dest = W, dest
        self.reach = _reach_set(W, dest)


def _reach_set(W, dest):
    radj = {}
    for i, e in enumerate(W.g.edges):
        radj.setdefault(e["dst"], []).append(i)
    seen, st = {dest}, [dest]
    while st:
        v = st.pop()
        for i in radj.get(v, []):
            u = W.src[i]
            if u not in seen:
                seen.add(u)
                st.append(u)
    return seen


def sample_states(W, dest, n, seed):
    """n (origin, minute, day) states drawn like test trips, with their exact V* (time-dependent Dijkstra
    on the mean times)."""
    rng = np.random.default_rng(seed)
    R = _Reach(W, dest)
    out = []
    for _ in range(n):
        o, m0, day, _u = RR.sample_trip(rng, R)
        out.append((o, m0, day, RR.td_dijkstra(W, o, dest, m0, day)[1]))
    return out


# ----------------------------- 1. reference -----------------------------
def cmd_ref():
    W = world()
    out = {"note": "SYNTHETIC world (rl_router.World on data_osm, v2 calibration)."}
    for day in RR.DAYS:
        m = W.mean[day]
        d = m[:-1] - m[1:]
        out[f"fifo_{day}"] = {"max_drop_min": float(d.max()), "share_edge_slots_with_drop": float((d > 0).mean())}
    rows = []
    for dest in list(_G["dests"])[:3]:
        for day in RR.DAYS:
            t0 = time.time()
            T = RR.TDTable(W, dest, day, h=1.0)
            dt_ = time.time() - t0
            rng = np.random.default_rng(5)
            R = _Reach(W, dest)
            ev, er = [], []
            for _ in range(200):
                o, m0, _d, _u = RR.sample_trip(rng, R)
                _, tt = RR.td_dijkstra(W, o, dest, m0, day)
                _, tm, ok, lp = T.route(o, m0)
                ev.append((T.value(o, m0) - tt) / tt * 100)
                er.append((tm - tt) / tt * 100)
            ev, er = np.array(ev), np.array(er)
            rows.append({"dest": dest, "day": day, "dp_iters": T.iters, "dp_seconds": round(dt_, 1), "n": 200,
                         "V_dp_minus_dijkstra_mean_pct": ev.mean(), "V_dp_minus_dijkstra_maxabs_pct": np.abs(ev).max(),
                         "dp_route_minus_dijkstra_mean_pct": er.mean(), "dp_route_minus_dijkstra_min_pct": er.min(),
                         "dp_route_minus_dijkstra_max_pct": er.max()})
            print(rows[-1])
    out["dp_vs_dijkstra"] = rows
    write_json(os.path.join(RES, "rl13_reference.json"), out)


# ----------------------------- 2. aliasing -----------------------------
def _alias_one(rep):
    W = world()
    dest = MAIN_DEST
    tabs, states = _G["tabs"], _G["alias_states"]
    ag = RR.GridQAgent(W, dest, repr_=rep, double=False, init="warm", tables=tabs)
    t0 = time.time()
    ag.solve("none")
    vs = np.array([s[3] for s in states])
    v = np.array([ag.value(o, m, d) for o, m, d, _ in states])
    runs = [ag.run(o, m, d, mean_world=True) for o, m, d, _ in states]
    pt = np.array([r[0] for r in runs])
    e, pe = (v - vs) / vs * 100, (pt - vs) / vs * 100
    return {"repr": rep, "grid_values_per_day": ag.G, "n_states": len(states), "solve_s": round(time.time() - t0, 1),
            "V_err_mean_pct": e.mean(), "V_err_meanabs_pct": np.abs(e).mean(),
            "V_err_p95abs_pct": np.percentile(np.abs(e), 95), "V_err_maxabs_pct": np.abs(e).max(),
            "share_within_2pct": float((np.abs(e) <= 2).mean()),
            "path_gap_mean_pct": pe.mean(), "path_gap_max_pct": pe.max(),
            "arrived": float(np.mean([r[2] for r in runs])), "looped": float(np.mean([r[3] for r in runs]))}


def cmd_alias():
    W = world()
    _G["tabs"] = {d: RR.TDTable(W, MAIN_DEST, d) for d in RR.DAYS}
    _G["alias_states"] = sample_states(W, MAIN_DEST, 600, 4242)
    with pool(4) as P:
        rows = P.map(_alias_one, ["bins8", "slot144", "interp144", "interp288"])
    for r in rows:
        print(r)
    write_csv(os.path.join(RES, "rl13_aliasing.csv"), rows)


# ----------------------------- 3. convergence -----------------------------
CONFIGS = {   # name: (kind, kwargs, hold)
    "v1_bins8_K1_single_cold": ("v1", {}, 200),
    "interp_K1_single_cold": ("v2", dict(K=1, double=False, init="optimistic"), 150),
    "interp_K16_single_cold": ("v2", dict(K=16, double=False, init="optimistic"), 150),
    "interp_K16_double_cold": ("v2", dict(K=16, double=True, init="optimistic"), 150),
    "interp_K1_single_warm": ("v2", dict(K=1, double=False, init="warm"), 0),
    "interp_K16_single_warm": ("v2", dict(K=16, double=False, init="warm"), 0),
    "interp_K16_double_warm": ("v2", dict(K=16, double=True, init="warm"), 0),
    "interp_K64_double_warm": ("v2", dict(K=64, double=True, init="warm"), 0),
}
CONV_ROUNDS = 700
CONV_ROUNDS_K64 = 200


def v1_mean_run(ag, origin, m0, day, max_steps=600):
    """The v1 agent's own acting rule (no node twice, else no U-turn) on the mean times."""
    W, dest, di = ag.W, ag.dest, RR.DAYS.index(day)
    n, m, visited, prev, looped = origin, float(m0), {origin}, None, False
    for _ in range(max_steps):
        if n == dest:
            break
        ks = ag.acts[n]
        b = RR.tbin(int(m))
        fresh = [k for k in ks if ag.nodes[ag.a_dst[k]] not in visited]
        looped |= not fresh
        allowed = fresh or [k for k in ks if ag.nodes[ag.a_dst[k]] != prev] or ks
        k = max(allowed, key=lambda k: ag.Q[k, di, b])
        e = int(ag.a_edge[k])
        prev, n, m = n, W.dst[e], m + W.L_mean[day][RR.slot_of(m)][e]
        looped |= n in visited
        visited.add(n)
    return m - m0, n == dest, looped


def part1_metrics(ag, states, kind, n_path=250):
    vs = np.array([s[3] for s in states])
    v = np.array([ag.value(o, m, d) for o, m, d, _ in states])
    e = (v - vs) / vs * 100
    sp = states[:n_path]
    if kind == "v1":
        runs = [v1_mean_run(ag, o, m, d) for o, m, d, _ in sp]
    else:
        runs = [(r[0], r[2], r[3]) for r in (ag.run(o, m, d, mean_world=True) for o, m, d, _ in sp)]
    pe = np.array([(r[0] - s[3]) / s[3] * 100 for r, s in zip(runs, sp)])
    ok = np.array([r[1] for r in runs])
    return {"V_err_mean_pct": e.mean(), "V_err_meanabs_pct": np.abs(e).mean(),
            "V_err_p95abs_pct": np.percentile(np.abs(e), 95), "share_V_within_2pct": float((np.abs(e) <= 2).mean()),
            "arrived": float(ok.mean()), "looped": float(np.mean([r[2] for r in runs])),
            "path_gap_mean_pct": float(pe[ok].mean()) if ok.any() else float("nan"),
            "path_gap_p95_pct": float(np.percentile(pe[ok], 95)) if ok.any() else float("nan"),
            "path_gap_max_pct": float(pe[ok].max()) if ok.any() else float("nan")}


def _converge_one(name):
    W = world()
    kind, kw, hold = CONFIGS[name]
    states = _G["conv_states"]
    rounds = CONV_ROUNDS_K64 if kw.get("K") == 64 else CONV_ROUNDS
    rng = np.random.default_rng(TRAIN_SEED + 17)
    rows, t0 = [], time.time()

    def rec(ag, r):
        row = {"config": name, "round": r, "samples_per_sa": r * kw.get("K", 1),
               "seconds": round(time.time() - t0, 1), **part1_metrics(ag, states, kind)}
        rows.append(row)
        print(f"  {name} round {r}: |V err| {row['V_err_meanabs_pct']:.2f}% (bias {row['V_err_mean_pct']:+.2f}%), "
              f"path gap {row['path_gap_mean_pct']:+.3f}%, arrived {row['arrived']:.3f}, looped {row['looped']:.3f}",
              flush=True)
    if kind == "v1":
        ag = RR.QAgent(W, MAIN_DEST)
        rec(ag, 0)
        for r in range(50, rounds + 1, 50):
            ag.train(50, rng)
            rec(ag, r)
    else:
        ag = RR.GridQAgent(W, MAIN_DEST, repr_="interp144", tables=_G["tabs"], **kw)
        rec(ag, 0)
        for r in range(50, rounds + 1, 50):
            ag.train(50, rng, hold=hold)
            rec(ag, r)
        if name == "interp_K16_double_warm":
            ag.save(os.path.join(RES, "rl13_conv_N1263_K16_double_warm.npz"))
    return rows


def _quad_fixed_point():
    """The exact fixed point Q-learning (interp144, iid street noise per drive) should converge to."""
    W = world()
    ag = RR.GridQAgent(W, MAIN_DEST, repr_="interp144", double=False, init="warm", tables=_G["tabs"])
    ag.solve("quad")
    r = part1_metrics(ag, _G["conv_states"], "v2")
    return [{"config": "interp144_exact_noise_fixed_point (no sampling)", "round": "", **r}]


def cmd_plot():
    """Redraw rl13_convergence.png from rl13_convergence.csv."""
    with open(os.path.join(RES, "rl13_convergence.csv"), encoding="utf-8") as f:
        plot_convergence(list(csv.DictReader(f)))


def cmd_converge():
    W = world()
    _G["tabs"] = {d: RR.TDTable(W, MAIN_DEST, d) for d in RR.DAYS}
    _G["conv_states"] = sample_states(W, MAIN_DEST, 500, 9090)
    names = list(CONFIGS)
    with pool(len(names) + 1) as P:
        res = [P.apply_async(_converge_one, (n,)) for n in names] + [P.apply_async(_quad_fixed_point)]
        rows = [r for x in res for r in x.get()]
    write_csv(os.path.join(RES, "rl13_convergence.csv"), rows)
    plot_convergence(rows)


def plot_convergence(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    show = ["interp_K16_double_warm", "v1_bins8_K1_single_cold", "interp_K1_single_cold",
            "interp_K16_double_cold", "interp_K1_single_warm"]
    labels = {"v1_bins8_K1_single_cold": "v1: 8 bins, 1 sample, single Q, optimistic start",
              "interp_K1_single_cold": "144 interp, 1 sample, single Q, optimistic",
              "interp_K16_double_cold": "144 interp, 16 samples, double Q, optimistic",
              "interp_K1_single_warm": "144 interp, 1 sample, single Q, warm start",
              "interp_K16_double_warm": "v2: 144 interp, 16 samples, double Q, warm start"}
    colors = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]   # dataviz reference slots 1-5, fixed order
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for name, c in zip(show, colors):
        rr = [r for r in rows if r["config"] == name and r["round"] != ""]
        x = [int(r["round"]) for r in rr]
        axes[0].plot(x, [float(r["V_err_mean_pct"]) for r in rr], color=c, lw=2.6 if name == show[0] else 1.6,
                     label=labels[name], zorder=3 if name == show[0] else 2)
        axes[1].plot(x, [float(r["arrived"]) * 100 for r in rr], color=c, lw=2.6 if name == show[0] else 1.6,
                     zorder=3 if name == show[0] else 2)
    for ax in axes:
        ax.axhline(0, color="#333", lw=0.8)
        ax.set_xlabel("training round")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#ececec")
        ax.tick_params(colors="#666666", labelsize=8)
    axes[0].axhspan(-2, 2, color="#257de0", alpha=0.07, lw=0)
    axes[0].text(5, 1.6, "\u00b12 % target", fontsize=7.5, color="#666666")
    axes[0].set_ylabel("learned V minus exact V*, mean %")
    axes[0].set_title("Predicted time-to-go (500 states, N1263)", fontsize=10, loc="left")
    axes[1].set_ylabel("greedy trips that reach the destination, %")
    axes[1].set_title("Arrival on the mean-time world (250 trips; the rest loop)", fontsize=10, loc="left")
    axes[1].set_ylim(0, 105)
    axes[0].annotate("both warm starts overlap here\n(0.1-0.2 % from V*)", xy=(450, 0), xytext=(330, -12),
                     fontsize=7.5, color="#666666", arrowprops=dict(arrowstyle="-", color="#999999", lw=0.8))
    axes[0].legend(fontsize=7.5, frameon=False, loc="lower right")
    fig.suptitle("SYNTHETIC: RL router convergence in the simulated world (not measured UB data)", fontsize=10)
    fig.tight_layout()
    p = os.path.join(RES, "rl13_convergence.png")
    fig.savefig(p, dpi=130)
    print(f"wrote {p}")


# ----------------------------- 4. final agents -----------------------------
FINAL = dict(repr_="interp144", K=16, double=True, init="warm")
FINAL_ROUNDS = 300
SIGMAS = {"cal": None, "0.30": 0.30, "0.50": 0.50}     # None = calibrated (0.149); 0.30 / 0.50 ASSUMED


def agent_file(dest, tag="cal", lam=0.0):
    return os.path.join(AGENT_DIR, f"{dest}_sd{tag}_lam{lam:g}.npz")


def world_for(tag):
    W = world()
    return W if SIGMAS.get(tag) is None else W.with_sigma(sigma_day=SIGMAS[tag])


def _train_one(args):
    dest, tag, lam, rounds, seed = args
    W = world_for(tag)
    t0 = time.time()
    tabs = {d: RR.TDTable(W, dest, d, lam=lam) for d in RR.DAYS}
    ag = RR.GridQAgent(W, dest, tables=tabs, lam=lam, **FINAL)
    t1 = time.time()
    ag.train(rounds, np.random.default_rng(seed))
    ag.save(agent_file(dest, tag, lam))
    return {"dest": dest, "sigma_tag": tag, "sigma_day": W.sigma_day, "lam": lam, "rounds": rounds, "seed": seed,
            "tables_s": round(t1 - t0, 1), "train_s": round(time.time() - t1, 1)}


def train_jobs(jobs, n_proc):
    os.makedirs(AGENT_DIR, exist_ok=True)
    todo = [j for j in jobs if not os.path.exists(agent_file(j[0], j[1], j[2]))]
    print(f"training {len(todo)} agents ({len(jobs) - len(todo)} already saved)", flush=True)
    if not todo:
        return []
    with pool(n_proc) as P:
        out = P.map(_train_one, todo, chunksize=1)
    for r in out:
        print(r)
    return out


def dest_list():
    world()
    return list(_G["dests"])


def cmd_train():
    jobs = [(d, "cal", 0.0, FINAL_ROUNDS, TRAIN_SEED + 100 * i) for i, d in enumerate(dest_list())]
    log = train_jobs(jobs, int(os.environ.get("RL_PROCS", 8)))
    if log:
        write_csv(os.path.join(RES, "rl13_train_log.csv"), log)


# ----------------------------- 5. evaluation -----------------------------
N_TEST_PER_DEST = 300


def test_trips(W, dest, n, seed):
    """Held-out test trips: seed family TEST_SEED (training never uses it); departure minute continuous
    05:00-23:00 (training only uses the 144 slot centres); fresh day factor u; street noise z[edge]."""
    rng = np.random.default_rng(seed)
    R = _Reach(W, dest)
    out = []
    for _ in range(n):
        o, m0, day, u = RR.sample_trip(rng, R)
        out.append((o, m0, day, u, rng.standard_normal(len(W.src))))
    return out


def _eval_dest(args):
    di, dest, tag, n = args
    W = world_for(tag)
    ag = RR.GridQAgent.load(W, agent_file(dest, tag))
    rows = []
    for j, (o, m0, day, u, z) in enumerate(test_trips(W, dest, n, TEST_SEED + 1000 * di)):
        r_cur, p_cur = RR.astar_edges(W, RR.expected_times(W, m0, day), o, dest)
        r_orc, _ = RR.astar_edges(W, W.times(m0, day, u), o, dest)
        r_td, p_td = RR.td_dijkstra(W, o, dest, m0, day)
        r_tdo, _ = RR.td_dijkstra(W, o, dest, m0, day, u=u)
        t_rl, path, ok, lp = ag.run(o, m0, day, u, z)
        mw_rl, _, ok_mw, lp_mw = ag.run(o, m0, day, mean_world=True)
        rows.append({"dest": dest, "trip": j, "origin": o, "depart_min": round(m0, 2), "day": day, "u": round(u, 4),
                     "km_cur": round(sum(W.dist[r_cur]), 3), "km_td": round(sum(W.dist[r_td]), 3),
                     "cur": RR.drive_crn(W, r_cur, m0, day, u, z), "orc": RR.drive_crn(W, r_orc, m0, day, u, z),
                     "td": RR.drive_crn(W, r_td, m0, day, u, z), "tdo": RR.drive_crn(W, r_tdo, m0, day, u, z),
                     "rl": t_rl, "rl_ok": ok, "rl_looped": lp,
                     "pred_cur": p_cur, "pred_td": p_td, "pred_rl": ag.value(o, m0, day),
                     "mw_cur": RR.drive_mean(W, r_cur, m0, day), "mw_td": p_td, "mw_rl": mw_rl,
                     "mw_rl_ok": ok_mw, "mw_rl_looped": lp_mw,
                     "same_route_cur_td": r_cur == r_td, "same_route_td_rl": path == r_td})
    return rows


def boot_ci(x, n=2000, seed=0):
    x = np.asarray(x, float)
    rng = np.random.default_rng(seed)
    means = x[rng.integers(len(x), size=(n, len(x)))].mean(axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


METHOD_NAMES = {"cur": "current (BN E[t] + A*, frozen at departure)", "orc": "oracle (static A*, knows u)",
                "td": "td_exact (time-dependent, mean times)", "tdo": "td_oracle (time-dependent, knows u)",
                "rl": "RL v2"}


def summarize(rows, methods=("cur", "orc", "td", "tdo", "rl"), prefix="", label=None):
    """Arrival rate, mean minutes, paired % vs current (bootstrap 95% CI), P90, prediction RMSE / bias."""
    ok = np.array([bool(r[prefix + "rl_ok"]) for r in rows])
    out = []
    base = np.array([r[prefix + "cur"] for r in rows], float)
    for m in methods:
        t = np.array([r[prefix + m] for r in rows], float)
        arr = ok if m == "rl" else np.ones(len(rows), bool)
        sel = ok                                   # paired on trips every method finished
        d = (t[sel] - base[sel]) / base[sel] * 100
        lo, hi = boot_ci(d)
        row = {"set": label or prefix or "noisy", "method": m, "name": METHOD_NAMES.get(m, m), "n_trips": len(rows),
               "arrival_rate": float(arr.mean()), "n_paired": int(sel.sum()),
               "mean_min": float(t[sel].mean()), "p90_min": float(np.percentile(t[sel], 90)),
               "paired_pct_vs_current": float(d.mean()), "ci95_lo": lo, "ci95_hi": hi,
               "ratio_of_totals_pct": float((t[sel].sum() / base[sel].sum() - 1) * 100)}
        pk = "pred_" + m
        if pk in rows[0] and not prefix:
            p = np.array([r[pk] for r in rows], float)[sel]
            row["pred_rmse_min"] = float(np.sqrt(np.mean((p - t[sel]) ** 2)))
            row["pred_bias_min"] = float(np.mean(p - t[sel]))
        out.append(row)
    if not prefix:
        lp = np.array([bool(r["rl_looped"]) for r in rows])
        out[-1]["looped_rate"] = float(lp.mean())
    return out


def breakdown(rows, key, bins, labels, prefix=""):
    out = []
    for (lo, hi), lab in zip(bins, labels):
        rr = [r for r in rows if lo <= key(r) < hi and r[prefix + "rl_ok"]]
        if len(rr) < 5:
            continue
        cur = np.array([r[prefix + "cur"] for r in rr])
        row = {"world": "mean-time" if prefix else "noisy (SYNTHETIC day factor + street noise)", "group": lab,
               "n": len(rr), "current_mean_min": cur.mean()}
        for m in ("td", "rl", "tdo"):
            if prefix and m == "tdo":
                continue
            d = (np.array([r[prefix + m] for r in rr]) - cur) / cur * 100
            lo_, hi_ = boot_ci(d)
            row[f"{m}_pct_vs_current"], row[f"{m}_ci_lo"], row[f"{m}_ci_hi"] = d.mean(), lo_, hi_
            row[f"{m}_share_faster_1pct"] = float((d < -1).mean())
        row["share_route_differs_cur_td"] = float(np.mean([not r["same_route_cur_td"] for r in rr]))
        out.append(row)
    return out


LEN_BINS = [(0, 15), (15, 25), (25, 40), (40, 1e9)]
LEN_LABELS = ["< 15 min", "15-25 min", "25-40 min", ">= 40 min"]
DEP_BINS = [(300, 390), (390, 450), (450, 600), (600, 900), (900, 990), (990, 1140), (1140, 1260), (1260, 1380)]
DEP_LABELS = ["05:00-06:30", "06:30-07:30 (just before / into morning peak)", "07:30-10:00", "10:00-15:00",
              "15:00-16:30 (before evening peak)", "16:30-19:00", "19:00-21:00 (peak ends)", "21:00-23:00"]


def leak_and_accept(rows):
    """Part 1 acceptance on the final agents + leak check on the mean-time world."""
    pred = np.array([r["pred_rl"] for r in rows])
    vstar = np.array([r["pred_td"] for r in rows])
    e = (pred - vstar) / vstar * 100
    ok = np.array([bool(r["mw_rl_ok"]) for r in rows])
    lp = np.array([bool(r["mw_rl_looped"]) for r in rows])
    gap = (np.array([r["mw_rl"] for r in rows]) - vstar) / vstar * 100
    return {"n_states": len(rows), "V_err_mean_pct": e.mean(), "V_err_meanabs_pct": np.abs(e).mean(),
            "V_err_p95abs_pct": float(np.percentile(np.abs(e), 95)), "V_err_maxabs_pct": float(np.abs(e).max()),
            "share_V_within_2pct": float((np.abs(e) <= 2).mean()),
            "mean_world_arrived": float(ok.mean()), "mean_world_looped": float(lp.mean()),
            "mean_world_path_gap_mean_pct": float(gap[ok].mean()), "mean_world_path_gap_p99_pct": float(np.percentile(gap[ok], 99)),
            "mean_world_path_gap_max_pct": float(gap[ok].max()), "share_within_1pct": float((gap[ok] <= 1).mean()),
            "LEAK_rl_faster_than_td_exact_trips": int((gap[ok] < -1e-6).sum()),
            "rl_fastest_vs_td_exact_pct": float(gap[ok].min())}


def run_eval(tag, n):
    dests = dest_list()
    with pool(8) as P:
        res = P.map(_eval_dest, [(i, d, tag, n) for i, d in enumerate(dests)], chunksize=1)
    return [r for rr in res for r in rr]


def cmd_eval():
    rows = run_eval("cal", N_TEST_PER_DEST)
    write_csv(os.path.join(RES, "rl13_eval_trips.csv"), rows)
    summ = summarize(rows) + summarize(rows, methods=("cur", "td", "rl"), prefix="mw_", label="mean-time world")
    for s in summ:
        print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in s.items()})
    write_csv(os.path.join(RES, "rl13_eval_summary.csv"), summ)
    acc = leak_and_accept(rows)
    print(acc)
    write_json(os.path.join(RES, "rl13_acceptance.json"), {"note": "SYNTHETIC (simulated world)", **acc})
    A = []
    for pre in ("", "mw_"):
        A += [{"by": "trip length (current's predicted minutes)", **r}
              for r in breakdown(rows, lambda r: r["pred_cur"], LEN_BINS, LEN_LABELS, pre)]
        A += [{"by": "departure time", **r} for r in breakdown(rows, lambda r: r["depart_min"], DEP_BINS, DEP_LABELS, pre)]
    write_csv(os.path.join(RES, "rl13_partA_breakdown.csv"), A)
    for r in A:
        print(r["by"][:10], r["world"][:9], r["group"][:22], r["n"], f"td {r['td_pct_vs_current']:+.2f}% "
              f"[{r['td_ci_lo']:+.2f},{r['td_ci_hi']:+.2f}]  rl {r['rl_pct_vs_current']:+.2f}%")


def cmd_eta():
    """Part A, arrival-time side: frozen-at-departure ETA (current) vs time-dependent ETA (td_exact, RL),
    from rl13_eval_trips.csv. Mean-time world: % error of the ETA against the route's own mean-time
    minutes; noisy world: RMSE / bias against the simulated minutes, paired bootstrap 95% CI of
    RMSE(method) - RMSE(current)."""
    with open(os.path.join(RES, "rl13_eval_trips.csv"), encoding="utf-8") as f:
        R = list(csv.DictReader(f))
    col = {k: np.array([float(r[k]) for r in R]) for k in
           ("depart_min", "pred_cur", "mw_cur", "pred_td", "pred_rl", "cur", "td", "rl", "pred_cur")}
    rng = np.random.default_rng(0)
    out = []
    for (lo, hi), lab in [((0, 1e9), "all")] + list(zip(DEP_BINS, DEP_LABELS)):
        s = (col["depart_min"] >= lo) & (col["depart_min"] < hi)
        e_mw = (col["pred_cur"][s] - col["mw_cur"][s]) / col["mw_cur"][s] * 100
        row = {"departure": lab, "n": int(s.sum()),
               "meanworld_current_eta_err_mean_pct": e_mw.mean(),
               "meanworld_current_eta_err_meanabs_pct": np.abs(e_mw).mean(),
               "meanworld_current_eta_err_p95abs_pct": float(np.percentile(np.abs(e_mw), 95))}
        err = {m: col["pred_" + m][s] - col[m][s] for m in ("cur", "td", "rl")}
        idx = rng.integers(s.sum(), size=(2000, s.sum()))
        for m in ("cur", "td", "rl"):
            row[f"noisy_rmse_{m}_min"] = float(np.sqrt(np.mean(err[m] ** 2)))
            row[f"noisy_bias_{m}_min"] = float(err[m].mean())
        for m in ("td", "rl"):
            diff = np.sqrt((err[m][idx] ** 2).mean(1)) - np.sqrt((err["cur"][idx] ** 2).mean(1))
            row[f"rmse_{m}_minus_cur"] = row[f"noisy_rmse_{m}_min"] - row["noisy_rmse_cur_min"]
            row[f"rmse_{m}_minus_cur_ci_lo"], row[f"rmse_{m}_minus_cur_ci_hi"] = (float(np.percentile(diff, 2.5)),
                                                                                  float(np.percentile(diff, 97.5)))
        out.append(row)
        print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in row.items()})
    write_csv(os.path.join(RES, "rl13_partA_eta.csv"), out)


# ----------------------------- 6. part B: risk -----------------------------
LAMS = [0.0, 0.5, 1.0, 2.0, 4.0]
RISK_DESTS = 3
RISK_TRIPS = 150
RISK_DRAWS = 400
RISK_ROUNDS = 100     # warm start is flat from round 50 (rl13_convergence.csv)


def _risk_dest(args):
    di, dest = args
    W = world()
    tabs = {lam: {d: RR.TDTable(W, dest, d, lam=lam) for d in RR.DAYS} for lam in LAMS}
    agents = {lam: RR.GridQAgent.load(W, agent_file(dest, "cal", lam)) for lam in LAMS}
    rng = np.random.default_rng(TEST_SEED + 50_000 + di)
    R = _Reach(W, dest)
    rows = []
    for j in range(RISK_TRIPS):
        o, m0, day, _u = RR.sample_trip(rng, R)
        U = rng.standard_normal(RISK_DRAWS)                       # shared day factor of each simulated day
        Z = rng.standard_normal((RISK_DRAWS, len(W.src)))         # street noise
        sd_tab = W.edge_sd(day)
        routes = {"cur": RR.astar_edges(W, RR.expected_times(W, m0, day), o, dest)[0]}
        for lam in LAMS:
            routes[f"td_lam{lam:g}"] = (RR.td_dijkstra(W, o, dest, m0, day)[0] if lam == 0
                                        else tabs[lam][day].route(o, m0)[0])
        row = {"dest": dest, "trip": j, "origin": o, "depart_min": round(m0, 2), "day": day}
        for name, r in routes.items():
            t = RR.drive_many(W, r, m0, day, U, Z)
            # independence prediction of the route's sd (each street's sd at its mean entry minute)
            m, var, sds = float(m0), 0.0, 0.0
            for e in r:
                k = RR.slot_of(m)
                var += sd_tab[k, e] ** 2
                sds += sd_tab[k, e]
                m += W.L_mean[day][k][e]
            row.update({f"{name}_mean": t.mean(), f"{name}_p90": np.percentile(t, 90), f"{name}_p95": np.percentile(t, 95),
                        f"{name}_sd": t.std(), f"{name}_sd_indep": math.sqrt(var), f"{name}_sd_sum": sds})
        for lam, ag in agents.items():
            t, ok, lp = ag.run_many(o, m0, day, U, Z)
            row.update({f"rl_lam{lam:g}_mean": t[ok].mean() if ok.any() else float("nan"),
                        f"rl_lam{lam:g}_p90": np.percentile(t[ok], 90) if ok.any() else float("nan"),
                        f"rl_lam{lam:g}_p95": np.percentile(t[ok], 95) if ok.any() else float("nan"),
                        f"rl_lam{lam:g}_sd": t[ok].std() if ok.any() else float("nan"),
                        f"rl_lam{lam:g}_arrived": float(ok.mean()), f"rl_lam{lam:g}_looped": float(lp.mean())})
        rows.append(row)
    return rows


def cmd_risk():
    dests = dest_list()[:RISK_DESTS]
    jobs = [(d, "cal", lam, RISK_ROUNDS, TRAIN_SEED + 100 * i + 1 + LAMS.index(lam))
            for i, d in enumerate(dests) for lam in LAMS if lam > 0]
    log = train_jobs(jobs, int(os.environ.get("RL_PROCS", 6)))
    if log:
        write_csv(os.path.join(RES, "rl13_train_log_risk.csv"), log)
    with pool(len(dests)) as P:
        res = P.map(_risk_dest, list(enumerate(dests)), chunksize=1)
    rows = [r for rr in res for r in rr]
    write_csv(os.path.join(RES, "rl13_risk_trips.csv"), rows)
    names = ["cur"] + [f"td_lam{l:g}" for l in LAMS] + [f"rl_lam{l:g}" for l in LAMS]
    pareto = []
    base = {s: np.array([r[f"cur_{s}"] for r in rows]) for s in ("mean", "p90", "p95")}
    for nme in names:
        row = {"method": nme, "n_trips": len(rows), "draws_per_trip": RISK_DRAWS}
        for s in ("mean", "p90", "p95", "sd"):
            row[f"{s}_min"] = float(np.nanmean([r[f"{nme}_{s}"] for r in rows]))
        for s in ("mean", "p90", "p95"):
            x = np.array([r[f"{nme}_{s}"] for r in rows])
            d = (x - base[s]) / base[s] * 100
            d = d[np.isfinite(d)]
            lo, hi = boot_ci(d)
            row[f"{s}_pct_vs_current"], row[f"{s}_ci_lo"], row[f"{s}_ci_hi"] = float(d.mean()), lo, hi
        if nme.startswith("rl"):
            row["arrived"] = float(np.mean([r[f"{nme}_arrived"] for r in rows]))
            row["looped"] = float(np.mean([r[f"{nme}_looped"] for r in rows]))
        else:
            sim = np.array([r[f"{nme}_sd"] for r in rows])
            row["sd_pred_independent_over_sim"] = float(np.mean(np.array([r[f"{nme}_sd_indep"] for r in rows]) / sim))
            row["sd_pred_sum_over_sim"] = float(np.mean(np.array([r[f"{nme}_sd_sum"] for r in rows]) / sim))
        pareto.append(row)
        print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in row.items()})
    write_csv(os.path.join(RES, "rl13_risk_pareto.csv"), pareto)


# ----------------------------- 7. part C: sigma_day -----------------------------
N_TEST_SIGMA = 250
SIGMA_ROUNDS = 100    # same reason


def cmd_sigma():
    dests = dest_list()
    jobs = [(d, tag, 0.0, SIGMA_ROUNDS, TRAIN_SEED + 100 * i + 50 + j)
            for j, tag in enumerate(["0.30", "0.50"]) for i, d in enumerate(dests)]
    log = train_jobs(jobs, int(os.environ.get("RL_PROCS", 8)))
    if log:
        write_csv(os.path.join(RES, "rl13_train_log_sigma.csv"), log)
    out, allrows = [], []
    for tag in SIGMAS:
        rows = run_eval(tag, N_TEST_SIGMA)
        sd = world_for(tag).sigma_day
        for r in rows:
            r["sigma_tag"] = tag
        allrows += rows
        for s in summarize(rows, label=f"sigma_day {sd:.3f}"):
            s["sigma_day"] = sd
            s["sigma_status"] = "calibrated to JICA repeats" if tag == "cal" else "ASSUMED"
            out.append(s)
            print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in s.items()})
    write_csv(os.path.join(RES, "rl13_sigma_trips.csv"), allrows)
    write_csv(os.path.join(RES, "rl13_sigma_summary.csv"), out)


# ----------------------------- 8. part D: real-data residual -----------------------------
def cmd_realfix():
    """Residual correction of the RL world fitted to REAL measurements only: the 24 JICA2020 GPS runs
    (3 corridors; trips.csv has 1 trip, on data_ub_full ids, none on this graph). Target weak spot: the
    centre is too fast. Leave-one-corridor-out: fit on 2 corridors (16 runs), test on the third (8)."""
    import ub_published as UP
    W = world()
    g, rows_pl = _G["g"], _G["rows"]
    R = UP.Corridors(g)
    S = UP.Streets(g, rows_pl)
    chk = RR.world_vs_jica(W, R, n_days=400, seed=3)
    with open(os.path.join(HERE, "trips.csv"), encoding="utf-8") as f:
        own = list(csv.DictReader(f))
    own_on_graph = [t for t in own if t["origin"] in g.nodes and t["destination"] in g.nodes]
    data = []
    for x in chk["rows"]:
        r = x["run"]
        route = R.routes[(r["corridor"], r["dir"])]
        m, ts = float(UP._minutes(r["start"])), []
        for e in route:
            t = W.L_mean[r["day"]][RR.slot_of(m)][e]
            ts.append(t)
            m += t
        ts = np.array(ts)
        data.append({"corridor": r["corridor"], "season": r["season"], "dir": r["dir"], "start": r["start"],
                     "day": r["day"], "published_kmh": r["kmh"], "world_kmh": x["kmh"],
                     "centre_time_share": float((S.center_w[route] * ts).sum() / ts.sum()),
                     "resid_log": math.log(r["kmh"] / x["kmh"])})
    X = np.array([d["centre_time_share"] for d in data])
    y = np.array([d["resid_log"] for d in data])
    cor = np.array([d["corridor"] for d in data])
    models = {"none (v2 world)": lambda X: np.zeros((len(X), 0)),
              "level only": lambda X: np.ones((len(X), 1)),
              "centre only": lambda X: X[:, None],
              "level + centre": lambda X: np.c_[np.ones(len(X)), X]}
    out = []
    for name, F in models.items():
        pred = np.zeros(len(y))
        coefs = []
        for c in sorted(set(cor)):
            tr, te = cor != c, cor == c
            A = F(X[tr])
            b = np.linalg.lstsq(A, y[tr], rcond=None)[0] if A.shape[1] else np.zeros(0)
            coefs.append([round(v, 3) for v in b])
            pred[te] = F(X[te]) @ b if A.shape[1] else 0.0
        err = np.exp(-(y - pred)) - 1      # corrected world speed / published - 1
        row = {"model": name, "n_runs": len(y), "n_corridors": len(set(cor)),
               "loco_mean_abs_err_pct": float(np.mean(np.abs(err)) * 100), "loco_bias_pct": float(np.mean(err) * 100),
               "coefs_per_fold": json.dumps(coefs)}
        for c in sorted(set(cor)):
            row[f"corridor{c}_mean_abs_pct"] = float(np.mean(np.abs(err[cor == c])) * 100)
        out.append(row)
        print(row)
    write_csv(os.path.join(RES, "rl13_realfix_runs.csv"), data)
    write_json(os.path.join(RES, "rl13_realfix.json"),
               {"note": "REAL data: 24 JICA2020 GPS runs (published speeds); world = SYNTHETIC simulator. "
                        "Weekend correction impossible: no real weekend run exists in the data.",
                "own_trips_total": len(own), "own_trips_on_this_graph": len(own_on_graph),
                "jica_repeat_noise_floor_log_sd": RR.jica_repeat_sd(), "models": out})


if __name__ == "__main__":
    cmds = {k[4:]: v for k, v in globals().items() if k.startswith("cmd_")}
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        sys.exit(__doc__)
    cmds[sys.argv[1]]()
