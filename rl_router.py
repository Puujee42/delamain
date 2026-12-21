"""rl_router.py - a reinforcement-learning router for Ulaanbaatar (v2, ANALYSIS.md section 13).

    python3 rl_experiments.py train                   # train the 8 popular destinations (results/rl13_agents/)
    python3 rl_experiments.py eval                    # RL vs current vs td_exact vs oracles, same simulated days
    python3 rl_router.py route --from "Зайсан" --to "Сүхбаатарын талбай" --depart "2026-12-23 08:15"
    python3 app.py --rl --from-place "Зайсан" --to-place "Сүхбаатарын талбай" --depart "2026-12-23 08:15"

v2 agent (GridQAgent), tabular Q-learning with a generative model, one table per destination:
  state   (node, the node the car came from, day type, clock minute); the clock is represented by 144
          values per day (10-minute slot centres) with linear interpolation in between
  action  the next street; no U-turn (back to the node the car came from) unless it is a dead end, the
          same rule in acting and in the learning target
  cost    the minutes the street took; C(a) = expected minutes to the destination after taking a
  update  synchronous rounds; per (street, day type, grid point) the mean of K = 16 simulated drives of
          t + V(next node, arrival minute); double Q-learning; warm start from the exact mean-time values
          (TDTable), so learning only has to capture the effect of the noise
  exact reference  TDTable (backward DP, no-U-turn, 1-minute grid) and td_dijkstra (time-dependent
          Dijkstra) on the world's mean times: the RL must match them on the mean-time world

The v1 agent (QAgent: 8 time bins, one sample, optimistic start) is kept for comparison only; section 13
shows why it was 12-74 % too optimistic and looped.

The world it drives in (class World) is NOT the Bayesian network. Each simulated day draws one
city-wide day factor u ~ N(0, 1) that lasts the whole trip (a jammed day is jammed everywhere); the mean
street time of each 10-minute slot comes from the calibration to PUBLISHED Ulaanbaatar speeds
(ub_published.py v2, refitted on this graph, checked against the 24 measured JICA 2019-2020 GPS runs);
the day factor scales each street's congested share (sigma_day fitted to JICA's summer / winter repeats),
plus a +/-10 % street-to-street noise (ASSUMED).

Honest limits: the agent can only be as right as the world it learns in, and that world is the v2
calibration plus assumed noise, so the RL cannot know more about real UB than v2 does. Everything it
reports is SYNTHETIC. Its real differences from the Bayesian network + A* are time-dependent routing
along the trip and an optional risk penalty (section 13).
"""
import argparse
import bisect
import datetime as dt
import heapq
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import calendar_ub as cal  # noqa: E402
import places as PL  # noqa: E402
import ub_published as UP  # noqa: E402
from graph import SIGNAL_CONGESTION_FACTOR, SIGNAL_DELAY_MIN, Graph, haversine_km  # noqa: E402
from traffic import C_MAX, C_MIN, LEVEL, SHIFT  # noqa: E402

RESULTS = os.path.join(HERE, "results")
DEFAULT_DATA = "data_osm"
BIN_EDGES = [6 * 60, 7 * 60, 9 * 60 + 30, 12 * 60, 16 * 60 + 30, 19 * 60, 21 * 60 + 30]
BIN_NAMES = ["night", "06-07", "07-09:30", "09:30-12", "12-16:30", "16:30-19", "19-21:30", "21:30-24"]
N_BINS = len(BIN_NAMES)
DAYS = ["workday", "weekend_holiday"]
POPULAR = ["Сүхбаатарын талбай", "Улсын их дэлгүүр", "Монгол Улсын Их Сургууль", "Нарантуул зах",
           "Хүннү молл", "Баянзүрх авто вокзал", "Зайсан", "Улсын драмын Эрдмийн театр"]
SIGMA_EDGE = 0.10        # street-to-street noise of one edge time (log sd): ASSUMED


def tbin(minute):
    """Clock minute (0..1439) -> time bin index."""
    return bisect.bisect_right(BIN_EDGES, minute % 1440) % N_BINS if minute % 1440 >= BIN_EDGES[0] else 0


def bin_mid(b):
    """A representative minute of bin b (its middle)."""
    lo = [0] + BIN_EDGES
    hi = BIN_EDGES + [1440]
    return (lo[b] + hi[b]) // 2


# ----------------------------- the world -----------------------------
SLOT = 10   # minutes per time slot of the world's street-time table


def jica_repeat_sd():
    """Day-to-day spread of one run, from JICA's summer / winter repeats of the same corridor, period
    and direction: sd of log(summer / winter) over the 12 pairs, / sqrt(2) (the seasons' mean shift removed)."""
    d = []
    by = {}
    for c, km, season, out, home in UP.JICA2020:
        per = "am" if out[0] < "12" else "pm"
        by.setdefault((c, per), {})[season] = (out[2], home[2])
    for v in by.values():
        for i in range(2):
            d.append(math.log(v["summer"][i] / v["winter"][i]))
    return float(np.std(d, ddof=1) / math.sqrt(2))


class World:
    """Simulated Ulaanbaatar traffic (see module doc).

    Mean street time at each 10 minutes of the day = the calibrated expected time (ub_published v2, which
    reproduces the measured JICA runs). On a simulated day one day factor u ~ N(0, 1) scales the
    congested share s of every street's time: t = E[t] * exp(sigma_day * s * u - ...) * street noise.
    sigma_day is set so that the corridors' day-to-day spread equals JICA's summer / winter repeats."""

    def __init__(self, g, params, streets, weather="clear", school="term", sigma_edge=SIGMA_EDGE,
                 sigma_day=None, R=None):
        self.g, self.params, self.sigma_edge = g, params, sigma_edge
        S = streets
        self.dist, self.limit = S.dist, S.limit
        prof = params.get("profile", "flat")
        lt = S.level_times(params)
        self.free = self.dist / self.limit * 60
        self.mean, self.share = {}, {}
        for day in DAYS:
            rows_m, rows_s = [], []
            for k in range(1440 // SLOT):
                m = k * SLOT + SLOT // 2
                pc = UP.p_congestion(params, UP.band_weights(dt.time(m // 60, m % 60), prof), day, school, weather)
                et = sum(pc[l] * lt[i] for i, l in enumerate(LEVEL))
                rows_m.append(et)
                rows_s.append(np.clip(1 - self.free / et, 0.0, 1.0))
            self.mean[day], self.share[day] = np.array(rows_m), np.array(rows_s)
        self._setup(R, sigma_day)

    @classmethod
    def from_tables(cls, g, mean, share, limit_kmh, sigma_day=0.0, sigma_edge=0.0):
        """A world from given tables (for tests and hand checks): mean[day] / share[day] are (144, edges)
        arrays of mean edge minutes / congested share per 10-minute slot."""
        W = cls.__new__(cls)
        W.g, W.params, W.sigma_edge = g, {}, sigma_edge
        W.dist = np.array([e["distance_km"] for e in g.edges], float)
        W.limit = np.asarray(limit_kmh, float) * np.ones(len(g.edges))
        W.free = W.dist / W.limit * 60
        W.mean = {d: np.asarray(mean[d], float) for d in DAYS}
        W.share = {d: np.asarray(share[d], float) for d in DAYS}
        W._setup(None, sigma_day)
        return W

    def _setup(self, R, sigma_day):
        g = self.g
        self.out = {n: [] for n in g.nodes}
        for i, e in enumerate(g.edges):
            self.out[e["src"]].append(i)
        self.src = [e["src"] for e in g.edges]
        self.dst = [e["dst"] for e in g.edges]
        self.vmax = float(self.limit.max())
        self.L_free = self.free.tolist()
        self.L_mean = {d: v.tolist() for d, v in self.mean.items()}
        self.L_share = {d: v.tolist() for d, v in self.share.items()}
        self.sigma_day = 0.0
        if sigma_day is None and R is not None:
            sigma_day = self.calibrate_spread(R)
        self.sigma_day = float(sigma_day if sigma_day is not None else 0.5)
        # integer indexing for the vectorised reference / agent
        self.node_list = list(g.nodes)
        self.nid = {n: i for i, n in enumerate(self.node_list)}
        self.src_i = np.array([self.nid[s] for s in self.src], int)
        self.dst_i = np.array([self.nid[d] for d in self.dst], int)

    def with_sigma(self, sigma_day=None, sigma_edge=None):
        """A copy of this world with another day-to-day spread and / or street noise (same mean times)."""
        W = World.__new__(World)
        W.__dict__.update(self.__dict__)
        if sigma_day is not None:
            W.sigma_day = float(sigma_day)
        if sigma_edge is not None:
            W.sigma_edge = float(sigma_edge)
        return W

    def edge_sd(self, day):
        """(144, edges) sd of one edge time per slot under the world's noise, edges taken one by one
        (t = mean * LogNormal with log sd sqrt((sigma_day*share)^2 + sigma_edge^2))."""
        a2 = (self.sigma_day * self.share[day]) ** 2 + self.sigma_edge ** 2
        return self.mean[day] * np.sqrt(np.expm1(a2))

    def times(self, minute, day, u):
        """Edge times (minutes) of all edges at a clock minute for day factor u, without the street noise."""
        k = (int(minute) % 1440) // SLOT
        s = self.share[day][k]
        return self.mean[day][k] * np.exp(self.sigma_day * s * u - 0.5 * (self.sigma_day * s) ** 2)

    def edge_time(self, e, minute, day, u, noise=0.0):
        k = (int(minute) % 1440) // SLOT
        s = self.L_share[day][k][e]
        a = self.sigma_day * s
        t = self.L_mean[day][k][e] * math.exp(a * u - 0.5 * a * a)
        if noise:
            t *= math.exp(self.sigma_edge * noise - 0.5 * self.sigma_edge ** 2)
        return t

    def edge_mean(self, e, minute, day):
        return self.L_mean[day][(int(minute) % 1440) // SLOT][e]

    def edge_slope(self, e, minute, day):
        """d log t / d u of edge e at that minute (used by the agent's belief)."""
        return self.sigma_day * self.L_share[day][(int(minute) % 1440) // SLOT][e]

    def drive(self, route, depart_min, day, u, rng=None):
        m = float(depart_min)
        for e in route:
            m += self.edge_time(e, m, day, u, float(rng.standard_normal()) if rng is not None else 0.0)
        return m - depart_min

    def free_time(self, e):
        return self.L_free[e]

    def corridor_spread(self, R, sigma_day, n=64):
        old, self.sigma_day = self.sigma_day, sigma_day
        us = np.random.default_rng(3).standard_normal(n)
        sds = []
        for r in R.runs:
            route = R.routes[(r["corridor"], r["dir"])]
            st = UP._minutes(r["start"])
            sds.append(np.std(np.log([self.drive(route, st, r["day"], u) for u in us])))
        self.sigma_day = old
        return float(np.mean(sds))

    def calibrate_spread(self, R):
        """sigma_day such that the JICA corridors' day-to-day log sd equals the measured repeats' sd."""
        target = jica_repeat_sd()
        lo, hi = 0.0, 3.0
        for _ in range(25):
            mid = (lo + hi) / 2
            if self.corridor_spread(R, mid) < target:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2


def world_params(g, data, S, cache=True, verbose=False):
    """Calibrated parameters for this graph: ub_published v2 refitted on it (cached in results/)."""
    path = os.path.join(RESULTS, f"rl_world_params_{os.path.basename(data)}.json")
    if cache and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    R = UP.Corridors(g)
    try:
        x0 = UP.load_params()
    except FileNotFoundError:
        x0 = None
    if verbose:
        print(f"calibrating the world on {data} (ub_published v2 fit, JICA corridors snap within "
              f"{max(R.snap_km.values()):.2f} km) ...")
    p = UP.fit_v2(S, R, x0=x0)
    p["graph"] = data
    os.makedirs(RESULTS, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)
    return p


def world_vs_jica(W, R, n_days=200, seed=1):
    """The world's mean speed on each JICA run (fixed corridor route, real start time) vs the published
    speed, averaged over simulated days; and the world's day-to-day spread of log speed."""
    rng = np.random.default_rng(seed)
    us = rng.standard_normal(n_days)
    rows = []
    for r in R.runs:
        route = R.routes[(r["corridor"], r["dir"])]
        km = R.km[(r["corridor"], r["dir"])]
        st = UP._minutes(r["start"])
        mins = np.array([W.drive(route, st, r["day"], u) for u in us])
        rows.append({"run": r, "kmh": km / mins.mean() * 60, "log_sd": float(np.std(np.log(km / mins * 60)))})
    err = [x["kmh"] / x["run"]["kmh"] - 1 for x in rows]
    return {"mean_abs_pct": float(np.mean(np.abs(err)) * 100), "bias_pct": float(np.mean(err) * 100),
            "day_spread_log_sd": float(np.mean([x["log_sd"] for x in rows])), "jica_repeat_sd": jica_repeat_sd(),
            "sigma_day": W.sigma_day, "rows": rows}


# ----------------------------- the agent -----------------------------
class QAgent:
    """Q-learning toward one destination, with a generative model (synchronous Q-learning): in every
    round, each (street junction n, next street a, day type d, time bin b) gets one freshly SIMULATED
    drive of that street at a random minute of the bin, and
        Q[n,a,d,b] += alpha_k * ( -t + max_{a' no U-turn} Q[n', a', d, bin(minute + t)] - Q[n,a,d,b] ).
    Only samples are used (never the world's formulas or expected times). Start values are optimistic:
    minus the free-flow minutes to the destination over the map."""

    def __init__(self, W, dest):
        self.W, self.dest = W, dest
        g = W.g
        radj = {}
        for i, e in enumerate(g.edges):
            radj.setdefault(e["dst"], []).append(i)
        self.h, pq = {dest: 0.0}, [(0.0, dest)]
        while pq:     # reverse Dijkstra on free-flow minutes: who can reach dest, and how fast at best
            c, v = heapq.heappop(pq)
            if c > self.h[v]:
                continue
            for i in radj.get(v, []):
                u = W.src[i]
                nc = c + W.free_time(i)
                if nc < self.h.get(u, 1e18):
                    self.h[u] = nc
                    heapq.heappush(pq, (nc, u))
        self.reach = set(self.h)
        nodes = sorted(self.reach)
        self.nidx = {n: i for i, n in enumerate(nodes)}
        self.nodes = nodes
        acts = [e for n in nodes if n != dest for e in W.out[n] if W.dst[e] in self.reach]
        self.a_edge = np.array(acts, int)
        self.a_src = np.array([self.nidx[W.src[e]] for e in acts], int)
        self.a_dst = np.array([self.nidx[W.dst[e]] for e in acts], int)
        self.acts = {}
        for k, e in enumerate(acts):
            self.acts.setdefault(W.src[e], []).append(k)
        init = -(W.free[self.a_edge] + np.array([self.h[W.dst[e]] for e in acts]))
        self.Q = np.repeat(np.repeat(init[:, None, None], len(DAYS), 1), N_BINS, 2)   # (actions, days, bins)
        self.dest_i = self.nidx[dest]
        self.rounds = 0

    # node values with the U-turn rule: best and second best move of each node, and where the best goes
    def _node_tables(self):
        A, D, B = self.Q.shape
        nn = len(self.nodes)
        best = np.full((nn, D, B), -np.inf)
        second = np.full((nn, D, B), -np.inf)
        bdst = np.full((nn, D, B), -1, int)
        for n, ks in self.acts.items():
            i = self.nidx[n]
            q = self.Q[ks]                       # (k, D, B)
            if len(ks) == 1:
                best[i], bdst[i] = q[0], self.a_dst[ks[0]]
                continue
            top = np.argsort(-q, axis=0)
            best[i] = np.take_along_axis(q, top[:1], 0)[0]
            second[i] = np.take_along_axis(q, top[1:2], 0)[0]
            bdst[i] = np.array(self.a_dst[ks])[top[0]]
        best[self.dest_i] = 0.0
        second[self.dest_i] = 0.0
        return best, second, bdst

    FULL_STEP_ROUNDS = 200   # phase 1: alpha = 1 (values travel back one street per round; trips are < 200 streets)

    def train(self, rounds, rng, verbose=False):
        """`rounds` synchronous Q-learning rounds (one simulated drive per (n, a, d, b) each).
        Learning rate: 1 for the first FULL_STEP_ROUNDS rounds, then 1 / j^0.6 (j = rounds since) so the
        estimates average over many simulated drives instead of following the last one."""
        W = self.W
        A = len(self.a_edge)
        lo = np.array([0] + BIN_EDGES, float)
        hi = np.array(BIN_EDGES + [1440], float)
        for k in range(rounds):
            best, second, bdst = self._node_tables()
            j = self.rounds - self.FULL_STEP_ROUNDS
            alpha = 1.0 if j < 0 else max(0.01, 1.0 / (j + 2) ** 0.6)
            for di, day in enumerate(DAYS):
                for b in range(N_BINS):
                    m = lo[b] + rng.random(A) * (hi[b] - lo[b])
                    slot = (m.astype(int) % 1440) // SLOT
                    mean = W.mean[day][slot, self.a_edge]
                    sh = W.share[day][slot, self.a_edge] * W.sigma_day
                    u = rng.standard_normal(A)
                    z = rng.standard_normal(A)
                    t = mean * np.exp(sh * u - 0.5 * sh * sh) * np.exp(W.sigma_edge * z - 0.5 * W.sigma_edge ** 2)
                    m2 = m + t
                    b2 = np.array([tbin(int(x)) for x in m2])
                    d2 = self.a_dst
                    v = np.where(bdst[d2, di, b2] == self.a_src, second[d2, di, b2], best[d2, di, b2])
                    v = np.where(np.isfinite(v), v, best[d2, di, b2])
                    v = np.where(d2 == self.dest_i, 0.0, v)
                    target = -t + v
                    self.Q[:, di, b] += alpha * (target - self.Q[:, di, b])
            self.rounds += 1
            if verbose and (k + 1) % 50 == 0:
                print(f"    round {k + 1}")

    def value(self, n, minute, day, bel=None):
        """Predicted minutes from node n to the destination (the agent's learned estimate)."""
        if n == self.dest:
            return 0.0
        di, b = DAYS.index(day), tbin(int(minute))
        return float(-max(self.Q[k, di, b] for k in self.acts[n]))

    def run(self, origin, depart_min, day, u, rng, max_steps=400, **_):
        """Drive greedily (no U-turn, no node twice) in the world. Returns (minutes, edges, arrived)."""
        W, dest, di = self.W, self.dest, DAYS.index(day)
        n, m, path, visited, prev = origin, float(depart_min), [], {origin}, None
        for _ in range(max_steps):
            if n == dest:
                break
            ks = self.acts[n]
            b = tbin(int(m))
            allowed = ([k for k in ks if self.nodes[self.a_dst[k]] not in visited]
                       or [k for k in ks if self.nodes[self.a_dst[k]] != prev] or ks)
            k = max(allowed, key=lambda k: self.Q[k, di, b])
            e = int(self.a_edge[k])
            t = W.edge_time(e, m, day, u, float(rng.standard_normal()))
            path.append(e)
            prev, n, m = n, W.dst[e], m + t
            visited.add(n)
        return m - depart_min, path, n == dest

    def to_dict(self):
        return {"dest": self.dest, "rounds": self.rounds, "Q": np.round(self.Q, 3).tolist()}

    def load(self, d):
        self.rounds = d["rounds"]
        self.Q = np.array(d["Q"], float)
        return self


# ----------------------------- the agent, v2 (section 13 of ANALYSIS.md) -----------------------------
# Time representations compared in section 13 (`step`: one value per cell, the car's clock minute is
# looked up in its cell; `interp`: values at grid points, linear interpolation in between).
REPRS = {
    "bins8": {"mode": "step", "edges": np.array([0] + BIN_EDGES + [1440], float)},
    "slot144": {"mode": "step", "edges": np.arange(0, 1441, SLOT, dtype=float)},
    "interp144": {"mode": "interp", "points": np.arange(144) * 10.0 + 5.0},     # slot centres
    "interp288": {"mode": "interp", "points": np.arange(288) * 5.0 + 2.5},
}


def lr_schedule(r, hold, power=0.6):
    """Learning rate of round r: 1 for `hold` rounds, then 1 / (r - hold + 2)^power."""
    return 1.0 if r < hold else 1.0 / (r - hold + 2) ** power


class GridQAgent:
    """Q-learning toward one destination with a generative model, v2.

    Cost-to-go form: C(a, d, k) = expected minutes from taking street a (at grid point / cell k of the
    clock, day type d) to the destination; the policy takes the street with the least C. The state is
    (node, the node the car came from, day type, clock minute): the street back to where the car came from
    is not allowed (no U-turn, unless it is a dead end), in acting AND in the learning target.

    One synchronous round: for every (a, d, k), K simulated drives of street a at minute m (the grid point
    for `interp`, uniform in the cell for `step`) give minutes t_i and arrival minutes m + t_i, and

        target = mean_i [ t_i + V(next node, d, m + t_i) ]  (+ lam * sd_i(t_i) for the risk variant)
        C      += alpha_r * (target - C)

    V(n', d, m') = C of the best allowed street at n' (interpolated in time for `interp`).
    double=True: two tables; the one being updated picks the best street, the other one values it
    (double Q-learning, against the optimistic bias of a min over noisy estimates).
    init='warm': start from the exact mean-time values (C*_mean from TDTable), so learning only has to
    capture the effect of noise; 'optimistic': free-flow minutes (old v1 start, a lower bound).
    The simulated drives use only the world's sampler (mean, share, sigmas), the same as World.edge_time."""

    def __init__(self, W, dest, repr_="interp144", K=16, double=True, init="warm", lam=0.0, tables=None):
        self.W, self.dest, self.repr, self.K, self.double, self.lam = W, dest, repr_, K, double, lam
        R = REPRS[repr_]
        self.mode = R["mode"]
        if self.mode == "step":
            self.cell_edges = R["edges"]
            self.G = len(self.cell_edges) - 1
        else:
            self.points = R["points"]
            self.G = len(self.points)
            self.step = float(self.points[1] - self.points[0])
        g = W.g
        # reachability + free-flow lower bound (reverse Dijkstra on free minutes)
        radj = {}
        for i, e in enumerate(g.edges):
            radj.setdefault(e["dst"], []).append(i)
        h, pq = {dest: 0.0}, [(0.0, dest)]
        while pq:
            c, v = heapq.heappop(pq)
            if c > h[v]:
                continue
            for i in radj.get(v, []):
                u = W.src[i]
                nc = c + W.free_time(i)
                if nc < h.get(u, 1e18):
                    h[u] = nc
                    heapq.heappush(pq, (nc, u))
        self.h_free, self.reach = h, set(h)
        acts = [e for n in sorted(self.reach) if n != dest for e in W.out[n] if W.dst[e] in self.reach]
        self.a_edge = np.array(acts, np.int64)
        self.a_src = W.src_i[self.a_edge]
        self.a_dst = W.dst_i[self.a_edge]
        self.A = len(acts)
        nn = len(W.node_list)
        self.dest_i = W.nid[dest]
        self.acts = {}
        for k, e in enumerate(acts):
            self.acts.setdefault(W.src[e], []).append(k)
        deg = max(len(v) for v in self.acts.values())
        self.P = np.full((nn, deg), -1, np.int64)
        for n, ks in self.acts.items():
            self.P[W.nid[n], :len(ks)] = ks
        D = len(DAYS)
        if init == "optimistic":
            c0 = W.free[self.a_edge] + np.array([h[W.dst[e]] for e in acts])
            C = np.repeat(np.repeat(c0[:, None, None], D, 1), self.G, 2)
        elif init == "warm":
            tables = tables or {d: TDTable(W, dest, d, lam=lam) for d in DAYS}
            C = np.stack([self.expected_targets(d, noise="none", value_fn=tables[d].edge_values)
                          for d in DAYS], axis=1)
        else:
            raise ValueError(init)
        self.CA = C.copy()
        self.CB = C.copy() if double else None
        self.rounds = 0
        self.history = []

    # ---- time representation ----
    def grid_index(self, m):
        """Cell index (step) or (k0, k1, w) for linear interpolation (interp) of clock minutes m."""
        m = np.asarray(m, float) % 1440
        if self.mode == "step":
            return np.searchsorted(self.cell_edges, m, side="right") - 1
        x = (m - self.points[0]) / self.step
        k0 = np.floor(x).astype(np.int64)
        return k0 % self.G, (k0 + 1) % self.G, x - k0

    def sample_minutes(self, rng, K, stratified=False):
        """(A, G, K) departure minutes of the simulated drives."""
        if self.mode == "interp":
            return np.broadcast_to(self.points[None, :, None], (self.A, self.G, K))
        lo, hi = self.cell_edges[:-1], self.cell_edges[1:]
        if stratified:
            f = (np.arange(K) + 0.5) / K
            return np.broadcast_to((lo[:, None] + f[None, :] * (hi - lo)[:, None])[None], (self.A, self.G, K))
        return lo[None, :, None] + rng.random((self.A, self.G, K)) * (hi - lo)[None, :, None]

    @property
    def C(self):
        return self.CA if self.CB is None else 0.5 * (self.CA + self.CB)

    # ---- node tables: best / second-best allowed street of every node, per (day, grid) ----
    def node_tables(self, Csel):
        A, D, G = Csel.shape
        nn = self.P.shape[0]
        Qp = np.where(self.P[:, :, None, None] >= 0, Csel[np.maximum(self.P, 0)], np.inf)   # (nn, deg, D, G)
        if Qp.shape[1] == 1:
            pos = np.zeros((nn, 1, D, G), np.int64)
        else:
            pos = np.argpartition(Qp, 1, axis=1)[:, :2]
            first = np.take_along_axis(Qp, pos[:, :1], 1) <= np.take_along_axis(Qp, pos[:, 1:2], 1)
            pos = np.concatenate([np.where(first, pos[:, :1], pos[:, 1:2]),
                                  np.where(first, pos[:, 1:2], pos[:, :1])], axis=1)
        Pb = np.broadcast_to(self.P[:, :, None, None], Qp.shape)
        best = np.take_along_axis(Pb, pos[:, :1], 1)[:, 0]
        second = (np.take_along_axis(Pb, pos[:, 1:2], 1)[:, 0] if Qp.shape[1] > 1
                  else np.full_like(best, -1))
        second = np.where(np.isfinite(np.take_along_axis(Qp, pos[:, -1:], 1)[:, 0]) & (Qp.shape[1] > 1),
                          second, -1)
        bdst = np.where(best >= 0, self.a_dst[np.maximum(best, 0)], -1)
        return best, second, bdst

    def _next_value(self, tabs, Ceval, d, a, nxt_node, k):
        """V(next node, d, grid k) for street rows a, honouring the no-U-turn rule."""
        best, second, bdst = tabs
        bi, si, bd = best[nxt_node, d, k], second[nxt_node, d, k], bdst[nxt_node, d, k]
        use = np.where((bd == self.a_src[a]) & (si >= 0), si, bi)
        v = Ceval[np.maximum(use, 0), d, k]
        v = np.where(use >= 0, v, TDTable.BIG)
        return np.where(nxt_node == self.dest_i, 0.0, v)

    def lookup_next(self, tabs, Ceval, d, m2):
        """Value at the arrival minutes m2 (A, G, K) of the next node of each street row."""
        A = self.A
        a = np.broadcast_to(np.arange(A)[:, None, None], m2.shape)
        nxt = self.a_dst[a]
        if self.mode == "step":
            return self._next_value(tabs, Ceval, d, a, nxt, self.grid_index(m2))
        k0, k1, w = self.grid_index(m2)
        return ((1 - w) * self._next_value(tabs, Ceval, d, a, nxt, k0)
                + w * self._next_value(tabs, Ceval, d, a, nxt, k1))

    def _edge_params(self, d, m):
        W = self.W
        slot = (np.floor(m).astype(np.int64) % 1440) // SLOT
        e = np.broadcast_to(self.a_edge[:, None, None], m.shape)
        mu = W.mean[DAYS[d]][slot, e]
        sig = np.sqrt((W.sigma_day * W.share[DAYS[d]][slot, e]) ** 2 + W.sigma_edge ** 2)
        return mu, sig

    def expected_targets(self, day, noise="quad", value_fn=None, tabs=None, Ceval=None, n_quad=7, M_step=60):
        """Exact expected target of every (a, k) for one day type: noise='none' (mean times) or 'quad'
        (Gauss-Hermite over the lognormal street-time factor). Next values from value_fn(street idx, arrival
        minute) (TDTable.edge_values: the no-U-turn time-to-go after that street) or from this agent's own tables (tabs, Ceval)."""
        d = DAYS.index(day)
        m = self.sample_minutes(None, M_step, stratified=True) if self.mode == "step" else \
            self.sample_minutes(None, 1)
        mu, sig = self._edge_params(d, m)
        risk = self.lam * mu * np.sqrt(np.expm1(sig * sig)) if self.lam else 0.0
        if noise == "none":
            xs, ws, s = np.array([0.0]), np.array([1.0]), 0.0 * sig
        else:
            xs, ws = np.polynomial.hermite_e.hermegauss(n_quad)
            ws, s = ws / ws.sum(), sig
        out = 0.0
        for x, wq in zip(xs, ws):
            t = mu * np.exp(s * x - 0.5 * s * s)
            m2 = m + t
            if value_fn is not None:
                nv = value_fn(np.broadcast_to(self.a_edge[:, None, None], m2.shape), m2)
            else:
                nv = self.lookup_next(tabs, Ceval, d, m2)
            out = out + wq * (t + nv)
        return (out + risk).mean(axis=2)

    def solve(self, noise="none", tol=1e-6, max_iter=3000):
        """Value iteration of this representation's own Bellman equation (no sampling): the exact fixed
        point Q-learning with this representation converges to (noise='quad') or the aliasing-only fixed
        point on mean times (noise='none'). Single table, overwrites CA / CB."""
        C = self.C.copy()
        for it in range(max_iter):
            tabs = self.node_tables(C)
            Cn = np.stack([self.expected_targets(dd, noise=noise, tabs=tabs, Ceval=C) for dd in DAYS], axis=1)
            delta = float(np.abs(Cn - C).max())
            C = Cn
            if delta < tol:
                break
        self.CA = C
        self.CB = C.copy() if self.double else None
        self.solve_iters = it + 1
        return self

    # ---- learning ----
    CHUNK = 4

    def train(self, rounds, rng, hold=0, power=0.6, callback=None, every=50):
        """`rounds` synchronous rounds of K simulated drives per (street, day, grid point)."""
        W = self.W
        for _ in range(rounds):
            r = self.rounds
            alpha = lr_schedule(r, hold, power)
            if self.double:
                X, Y = (self.CA, self.CB) if r % 2 == 0 else (self.CB, self.CA)
            else:
                X = Y = self.CA
            tabs = self.node_tables(X)
            for d in range(len(DAYS)):
                s_tot = s_t = s_t2 = 0.0
                for k0 in range(0, self.K, self.CHUNK):       # chunks of samples: bounded memory
                    m = self.sample_minutes(rng, min(self.CHUNK, self.K - k0))
                    mu, sig = self._edge_params(d, m)
                    t = mu * np.exp(sig * rng.standard_normal(m.shape) - 0.5 * sig * sig)
                    s_tot = s_tot + (t + self.lookup_next(tabs, Y, d, m + t)).sum(axis=2)
                    if self.lam:
                        s_t, s_t2 = s_t + t.sum(axis=2), s_t2 + (t * t).sum(axis=2)
                target = s_tot / self.K
                if self.lam:      # + lam * sample sd of the K drives of this street
                    target = target + self.lam * np.sqrt(np.maximum(s_t2 - s_t * s_t / self.K, 0) / (self.K - 1))
                X[:, d, :] += alpha * (target - X[:, d, :])
            self.rounds += 1
            if callback is not None and self.rounds % every == 0:
                self.history.append(callback(self))

    # ---- using the learned table ----
    def q_at(self, ks, d, m):
        """C of street rows ks at clock minute m (interpolated for `interp`)."""
        C = self.C
        if self.mode == "step":
            return C[ks, d, int(self.grid_index(m))]
        k0, k1, w = self.grid_index(m)
        return (1 - w) * C[ks, d, int(k0)] + w * C[ks, d, int(k1)]

    def allowed(self, n, prev):
        ks = self.acts[n]
        if prev is None:
            return ks
        ok = [k for k in ks if self.W.dst[self.a_edge[k]] != prev]
        return ok or ks

    def value(self, n, minute, day, prev=None):
        """Predicted minutes from node n (left at `minute`) to the destination."""
        if n == self.dest:
            return 0.0
        ks = self.allowed(n, prev)
        return float(np.min(self.q_at(ks, DAYS.index(day), minute)))

    def run(self, origin, depart_min, day, u=0.0, z=None, mean_world=False, max_steps=600):
        """Drive greedily (least C, no U-turn: the same rule as the learning target). Street noise from
        z[edge] (common random numbers across methods); mean_world=True drives the mean times.
        Returns (minutes, edges, arrived, looped)."""
        W, dest, d = self.W, self.dest, DAYS.index(day)
        n, m, path, prev, seen, looped = origin, float(depart_min), [], None, {origin}, False
        for _ in range(max_steps):
            if n == dest:
                break
            ks = self.allowed(n, prev)
            q = self.q_at(ks, d, m)
            e = int(self.a_edge[ks[int(np.argmin(q))]])
            if mean_world:
                t = W.L_mean[day][slot_of(m)][e]
            else:
                t = W.edge_time(e, m, day, u, 0.0 if z is None else float(z[e]))
            path.append(e)
            prev, n, m = n, W.dst[e], m + t
            looped |= n in seen
            seen.add(n)
        return m - depart_min, path, n == dest, looped

    def run_many(self, origin, depart_min, day, u, z, max_steps=600):
        """`run` for R simulated days at once (same origin and departure): u (R,) day factors, z (R, edges)
        street noise. Same acting rule and the same world formula as run / World.edge_time.
        Returns (minutes (R,), arrived (R,), looped (R,))."""
        W, d = self.W, DAYS.index(day)
        Rn = len(u)
        rr = np.arange(Rn)
        n = np.full(Rn, W.nid[origin])
        prev = np.full(Rn, -1)
        m = np.full(Rn, float(depart_min))
        seen = np.zeros((Rn, len(W.node_list)), bool)
        seen[rr, n] = True
        looped = np.zeros(Rn, bool)
        active = n != self.dest_i
        C = self.C
        mean, share = W.mean[day], W.share[day]
        se = W.sigma_edge
        for _ in range(max_steps):
            idx = np.flatnonzero(active)
            if not len(idx):
                break
            ni = n[idx]
            acts = self.P[ni]
            valid = acts >= 0
            ac = np.maximum(acts, 0)
            noU = valid & (self.a_dst[ac] != prev[idx][:, None])
            allowed = np.where(noU.any(1)[:, None], noU, valid)
            if self.mode == "step":
                q = C[ac, d, self.grid_index(m[idx])[:, None]]
            else:
                k0, k1, w = self.grid_index(m[idx])
                q = (1 - w)[:, None] * C[ac, d, k0[:, None]] + w[:, None] * C[ac, d, k1[:, None]]
            a = ac[np.arange(len(idx)), np.argmin(np.where(allowed, q, np.inf), axis=1)]
            e = self.a_edge[a]
            slot = (np.floor(m[idx]).astype(np.int64) % 1440) // SLOT
            s = W.sigma_day * share[slot, e]
            t = mean[slot, e] * np.exp(s * u[idx] - 0.5 * s * s) * np.exp(se * z[idx, e] - 0.5 * se * se)
            prev[idx], n[idx] = ni, self.a_dst[a]
            m[idx] += t
            looped[idx] |= seen[idx, n[idx]]
            seen[idx, n[idx]] = True
            active[idx] = n[idx] != self.dest_i
        return m - depart_min, ~active, looped

    def save(self, path):
        np.savez_compressed(path, dest=self.dest, repr=self.repr, K=self.K, double=self.double, lam=self.lam,
                            rounds=self.rounds, CA=self.CA.astype(np.float32),
                            CB=(self.CB if self.CB is not None else self.CA).astype(np.float32))

    @classmethod
    def load(cls, W, path):
        z = np.load(path, allow_pickle=False)
        ag = cls.__new__(cls)
        GridQAgent.__init__(ag, W, str(z["dest"]), repr_=str(z["repr"]), K=int(z["K"]),
                            double=bool(z["double"]), init="optimistic", lam=float(z["lam"]))
        ag.CA = z["CA"].astype(float)
        ag.CB = z["CB"].astype(float) if ag.double else None
        ag.rounds = int(z["rounds"])
        return ag


def drive_crn(W, route, m0, day, u, z):
    """Minutes of a fixed route on one simulated day: day factor u, street noise z[edge] (common random
    numbers: every method sees the same u and the same noise on the same street)."""
    m = float(m0)
    for e in route:
        m += W.edge_time(e, m, day, u, float(z[e]))
    return m - m0


def drive_many(W, route, m0, day, u, z):
    """drive_crn for R simulated days at once: u (R,), z (R, edges). Returns minutes (R,)."""
    m = np.full(len(u), float(m0))
    mean, share, se = W.mean[day], W.share[day], W.sigma_edge
    for e in route:
        slot = (np.floor(m).astype(np.int64) % 1440) // SLOT
        s = W.sigma_day * share[slot, e]
        m += mean[slot, e] * np.exp(s * u - 0.5 * s * s) * np.exp(se * z[:, e] - 0.5 * se * se)
    return m - m0


def sample_trip(rng, agent, min_km=2.0):
    """Training / test trip: origin anywhere that reaches the destination (>= 2 km away), departure
    05:00-23:00, workday 70 %, a fresh day factor u."""
    nodes = agent._nodes if hasattr(agent, "_nodes") else None
    if nodes is None:
        g, dest = agent.W.g, agent.dest
        _, la, lo = g.nodes[dest]
        # sorted: iterating a set of strings follows the per-process hash seed, so trips were not
        # reproducible across runs before 2026-12-18
        nodes = sorted(n for n in agent.reach if haversine_km(g.nodes[n][1], g.nodes[n][2], la, lo) >= min_km)
        agent._nodes = nodes
    o = nodes[int(rng.integers(len(nodes)))]
    m0 = float(rng.uniform(5 * 60, 23 * 60))
    day = "workday" if rng.random() < 0.7 else "weekend_holiday"
    return o, m0, day, float(rng.standard_normal())


# ----------------------------- the current system as baseline -----------------------------
def astar_edges(W, times, s, t):
    """A* on given edge times (straight line at the top speed as heuristic). Returns (edges, minutes)."""
    g = W.g
    _, tla, tlo = g.nodes[t]

    def h(n):
        return haversine_km(g.nodes[n][1], g.nodes[n][2], tla, tlo) / W.vmax * 60
    pq, best, par = [(h(s), 0.0, s)], {s: 0.0}, {}
    while pq:
        _, c, u = heapq.heappop(pq)
        if u == t:
            break
        if c > best[u]:
            continue
        for e in W.out[u]:
            v, nc = W.dst[e], c + times[e]
            if nc < best.get(v, 1e18):
                best[v], par[v] = nc, e
                heapq.heappush(pq, (nc + h(v), nc, v))
    if t not in best:
        return None, float("inf")
    out, v = [], t
    while v != s:
        e = par[v]
        out.append(e)
        v = W.src[e]
    return out[::-1], best[t]


def expected_times(W, minute, day):
    """The current system's view: the calibrated expected edge times at the departure minute, fixed for
    the whole trip (what the calibrated network's E[t] + A* does)."""
    return W.mean[day][(int(minute) % 1440) // SLOT]


# ----------------------------- exact time-dependent reference -----------------------------
def slot_of(minute):
    return (int(math.floor(minute)) % 1440) // SLOT


def td_dijkstra(W, o, dest, m0, day, u=None):
    """Time-dependent Dijkstra (earliest arrival): each street is timed at the clock minute the car
    ENTERS it. u=None: the world's mean times (td_exact); u given: the times of that day factor without
    the street noise (td_oracle, knows u). Exact when the times are FIFO; the 10-minute step table is not
    always FIFO (at most 0.84 min on data_osm), so td_exact is cross-checked against TDTable."""
    mean = W.L_mean[day]
    best, par = {o: float(m0)}, {}
    pq = [(float(m0), o)]
    while pq:
        t, n = heapq.heappop(pq)
        if n == dest:
            break
        if t > best[n]:
            continue
        k = slot_of(t)
        for e in W.out[n]:
            nt = t + (mean[k][e] if u is None else W.edge_time(e, t, day, u))
            v = W.dst[e]
            if nt < best.get(v, 1e18):
                best[v], par[v] = nt, e
                heapq.heappush(pq, (nt, v))
    if dest not in best:
        return None, float("inf")
    out, v = [], dest
    while v != o:
        e = par[v]
        out.append(e)
        v = W.src[e]
    return out[::-1], best[dest] - m0


class TDTable:
    """V*(node, t): the exact time-to-go to `dest` on the world's MEAN times when leaving a node at clock
    minute t (day type fixed), under the SAME rule as the agent: no U-turn (the street back to the node
    the car came from is not allowed unless it is the only one). Backward value iteration on a fine time
    grid (step h minutes, linear interpolation at the arrival minute, periodic over 24 h), over states
    (street just driven, minute):

        U(e, t) = min_{e' out of dst(e), dst(e') != src(e)}  Q(e', t),   U(e, .) = 0 if dst(e) = dest
        Q(e', t) = c_e'(t) + U(e', t + tau_e'(t))
        V(n, t)  = min_{e' out of n} Q(e', t)          (at the origin there is no previous node)

    tau_e(t) = mean minutes of street e entered at t (10-minute step table); c_e = tau_e (lam = 0) or
    tau_e + lam * sd_e (risk variant; streets taken as INDEPENDENT, time still moves by the mean).
    Values start at +BIG (Bellman-Ford from above). Every departure minute is its own state, so non-FIFO
    steps are handled; why the no-U-turn rule matters: section 13 of ANALYSIS.md (a U-turn can 'wait'
    for a faster slot, which a no-U-turn policy cannot follow)."""
    BIG = 1e7

    def __init__(self, W, dest, day, h=1.0, lam=0.0, tol=1e-7, max_iter=3000):
        self.W, self.dest, self.day, self.h, self.lam = W, dest, day, h, lam
        N = int(round(1440 / h))
        E = len(W.src_i)
        tj = np.arange(N) * h
        slot = (np.floor(tj).astype(int) % 1440) // SLOT
        tau = W.mean[day][slot].T                                   # (E, N)
        cost = tau + lam * W.edge_sd(day)[slot].T if lam else tau
        x = (tj[None, :] + tau) / h
        i0 = np.floor(x).astype(np.int64)
        w = x - i0
        i0 %= N
        rows = np.arange(E, dtype=np.int64)[:, None] * N
        f0, f1 = rows + i0, rows + (i0 + 1) % N
        order = np.argsort(W.src_i, kind="stable")                  # out-edges grouped by node
        ss = W.src_i[order]
        starts = np.r_[0, np.flatnonzero(np.diff(ss)) + 1]
        has_out = ss[starts]
        cnt = np.diff(np.r_[starts, E])
        dst_sorted = W.dst_i[order][:, None].astype(float)
        di = W.nid[dest]
        into_dest = W.dst_i == di
        nn = len(W.node_list)
        U = np.full((E, N), self.BIG)
        U[into_dest] = 0.0
        self.iters = 0
        for it in range(max_iter):
            Uf = U.ravel()
            Q = cost + (1 - w) * Uf[f0] + w * Uf[f1]               # (E, N), every street entered at t_j
            Qs = Q[order]
            b1s = np.minimum.reduceat(Qs, starts, axis=0)          # best per node
            rep = np.repeat(b1s, cnt, axis=0)
            isb = Qs <= rep
            bdst_s = np.maximum.reduceat(np.where(isb, dst_sorted, -1.0), starts, axis=0)
            b2s = np.minimum.reduceat(np.where(isb, np.inf, Qs), starts, axis=0)
            b1 = np.full((nn, N), self.BIG)
            b2 = np.full((nn, N), np.inf)
            bd = np.full((nn, N), -1.0)
            b1[has_out], b2[has_out], bd[has_out] = b1s, b2s, bdst_s
            b1[di] = 0.0
            # value after arriving by street e: the best street out of dst(e) unless it goes back to src(e)
            back = (bd[W.dst_i] == W.src_i[:, None]) & np.isfinite(b2[W.dst_i])
            Un = np.where(back, b2[W.dst_i], b1[W.dst_i])
            np.minimum(Un, self.BIG, out=Un)
            Un[into_dest] = 0.0
            delta = float(np.abs(Un - U).max())
            U = Un
            self.iters = it + 1
            if delta < tol:
                break
        self.U, self.Vn, self.N = U, b1, N

    def _interp(self, table, i, m):
        x = (np.asarray(m, float) % 1440) / self.h
        k = np.floor(x).astype(np.int64)
        w = x - k
        return (1 - w) * table[i, k % self.N] + w * table[i, (k + 1) % self.N]

    def value(self, n, m):
        """V*(n, m) at an origin (no previous node), node id or index, clock minute m."""
        i = n if isinstance(n, (int, np.integer)) else self.W.nid[n]
        return float(self._interp(self.Vn, i, m))

    def values(self, ni, m):
        """Vectorised V*(node index array, minute array) (no previous node)."""
        return self._interp(self.Vn, ni, m)

    def edge_values(self, ei, m):
        """Vectorised U(street index array, arrival minute array): time-to-go after arriving by that street."""
        return self._interp(self.U, ei, m)

    def route(self, o, m0, max_steps=2000):
        """Follow the table greedily from o at m0 (no U-turn unless forced). Returns (edges, mean minutes,
        arrived, looped)."""
        W, mean = self.W, self.W.L_mean[self.day]
        sd = W.edge_sd(self.day) if self.lam else None
        n, m, path, prev, seen, looped = o, float(m0), [], None, {o}, False
        for _ in range(max_steps):
            if n == self.dest:
                break
            k = slot_of(m)
            outs = [e for e in W.out[n] if W.dst[e] != prev] or W.out[n]
            best = None
            for e in outs:
                tau = mean[k][e]
                c = tau + (self.lam * sd[k, e] if self.lam else 0.0) + float(self._interp(self.U, e, m + tau))
                if best is None or c < best[0]:
                    best = (c, e, tau)
            _, e, tau = best
            path.append(e)
            prev, n, m = n, W.dst[e], m + tau
            looped |= n in seen
            seen.add(n)
        return path, m - m0, n == self.dest, looped


def drive_mean(W, route, m0, day):
    """Minutes of a fixed route on the world's mean times (street entered at its clock minute).
    (Not W.drive(.., u=0): that gives the median day, exp(-a^2/2) below the mean.)"""
    m, mean = float(m0), W.L_mean[day]
    for e in route:
        m += mean[slot_of(m)][e]
    return m - m0


# ----------------------------- evaluation -----------------------------
def evaluate(W, agents, n_test=200, seed=99, verbose=True):
    """Same simulated trips (origin, departure, day, day factor, street noise) for every method.
    current = expected-time A* route fixed at departure (today's system); rl = the agent;
    oracle = A* knowing the day factor u (static at departure)."""
    res = {}
    for dest, ag in agents.items():
        rng = np.random.default_rng(seed)
        rows = []
        cache = {}
        for _ in range(n_test):
            o, m0, day, u = sample_trip(rng, ag)
            noise_seed = int(rng.integers(1 << 30))
            key = (int(m0) // 15, day)
            if key not in cache:
                cache[key] = expected_times(W, m0, day)
            et = cache[key]
            r_cur, p_cur = astar_edges(W, et, o, dest)
            r_orc, _ = astar_edges(W, W.times(m0, day, u), o, dest)
            t_cur = W.drive(r_cur, m0, day, u, np.random.default_rng(noise_seed))
            t_orc = W.drive(r_orc, m0, day, u, np.random.default_rng(noise_seed))
            t_rl, _, ok = ag.run(o, m0, day, u, np.random.default_rng(noise_seed))
            rows.append({"cur": t_cur, "rl": t_rl if ok else float("nan"), "orc": t_orc, "ok": ok,
                         "pred_cur": p_cur, "pred_rl": ag.value(o, m0, day)})
        res[dest] = rows
        if verbose:
            r = summarize(rows)
            print(f"  {dest}: current {r['cur']:.2f}  RL {r['rl']:.2f}  oracle {r['orc']:.2f} min   "
                  f"RL vs current {r['gain_pct']:+.1f}% [{r['gain_lo']:+.1f}, {r['gain_hi']:+.1f}]   "
                  f"prediction RMSE current {r['rmse_cur']:.2f} / RL {r['rmse_rl']:.2f} min")
    return res


def summarize(rows):
    ok = [r for r in rows if r["ok"]]
    d = np.array([(r["rl"] - r["cur"]) / r["cur"] * 100 for r in ok])
    se = d.std(ddof=1) / math.sqrt(len(d)) if len(d) > 1 else float("nan")
    return {"n": len(rows), "reached": len(ok) / len(rows),
            "cur": float(np.mean([r["cur"] for r in ok])), "rl": float(np.mean([r["rl"] for r in ok])),
            "orc": float(np.mean([r["orc"] for r in ok])),
            "gain_pct": float(d.mean()), "gain_lo": float(d.mean() - 1.96 * se), "gain_hi": float(d.mean() + 1.96 * se),
            "rmse_cur": float(np.sqrt(np.mean([(r["pred_cur"] - r["cur"]) ** 2 for r in ok]))),
            "rmse_rl": float(np.sqrt(np.mean([(r["pred_rl"] - r["rl"]) ** 2 for r in ok]))),
            "bias_cur": float(np.mean([r["pred_cur"] - r["cur"] for r in ok])),
            "bias_rl": float(np.mean([r["pred_rl"] - r["rl"] for r in ok]))}


# ----------------------------- CLI -----------------------------
def load_world(data=DEFAULT_DATA, verbose=False):
    g = Graph().load(f"{data}/nodes.csv", f"{data}/edges.csv")
    rows = PL.load(data)
    S = UP.Streets(g, rows)
    p = world_params(g, data, S, verbose=verbose)
    return g, rows, S, World(g, p, S, R=UP.Corridors(g)), p


def destinations(rows, names=POPULAR):
    out = {}
    for q in names:
        hit = PL.search(rows, q, limit=1)
        if hit:
            out[hit[0][1]["node_id"]] = PL.display_name(hit[0][1])
    return out


def agents_path(data):
    """v1 agents (8-bin tables, JSON) - kept for reference; v2 agents are in results/rl13_agents/."""
    return os.path.join(RESULTS, f"rl_agents_{os.path.basename(data)}.json")


def v2_agent_file(dest):
    return os.path.join(RESULTS, "rl13_agents", f"{dest}_sdcal_lam0.npz")


def route_report(src_text, dst_text, depart, data=DEFAULT_DATA, out=print):
    """Route one trip with the v2 agent and compare with the current system and td_exact, all in the
    SIMULATED world. Returns 0 if done, 1 if the destination has no trained agent."""
    g, rows, S, W, p = load_world(data)
    hit_s, hit_d = PL.search(rows, src_text, limit=1), PL.search(rows, dst_text, limit=1)
    if not hit_s or not hit_d:
        out(f"place not found: {src_text if not hit_s else dst_text}")
        return 1
    src, dst = hit_s[0][1]["node_id"], hit_d[0][1]["node_id"]
    f = v2_agent_file(dst)
    if not os.path.exists(f):
        names = ", ".join(destinations(rows).values())
        out(f"no trained RL agent for {PL.display_name(hit_d[0][1])} ({dst}). Trained destinations: {names}. "
            f"Train with: python3 rl_experiments.py train")
        return 1
    ag = GridQAgent.load(W, f)
    when = cal.parse_departure(depart)
    day = cal.evidence(when)["day"]
    m0 = when.hour * 60 + when.minute
    out(f"{PL.display_name(hit_s[0][1])} ({src}) -> {PL.display_name(hit_d[0][1])} ({dst}), {when:%Y-%m-%d %H:%M} ({day})")
    out("SYNTHETIC: minutes below come from the simulated world (v2 calibration), not measured UB data.")
    r_cur, p_cur = astar_edges(W, expected_times(W, m0, day), src, dst)
    r_td, p_td = td_dijkstra(W, src, dst, m0, day)
    t_rl, path, ok, lp = ag.run(src, m0, day, mean_world=True)

    def roads(pth):
        rs = []
        for e in pth:
            r_ = g.edges[e]["road"]
            if not rs or rs[-1] != r_:
                rs.append(r_)
        return " > ".join(rs[:8]) + (" ..." if len(rs) > 8 else "")
    out(f"  current (frozen at departure): predicts {p_cur:5.1f}, drives {drive_mean(W, r_cur, m0, day):5.1f} min on "
        f"mean times, {sum(W.dist[r_cur]):.1f} km via {roads(r_cur)}")
    out(f"  td_exact (time-dependent):     {p_td:5.1f} min, {sum(W.dist[r_td]):.1f} km via {roads(r_td)}")
    out(f"  RL v2: predicts {ag.value(src, m0, day):5.1f}, drives {t_rl:5.1f} min on mean times"
        f"{'' if ok else ' (DID NOT ARRIVE)'}, {sum(W.dist[path]):.1f} km via {roads(path)}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["route"], help="route one trip (training / evaluation: rl_experiments.py)")
    ap.add_argument("--data", default=DEFAULT_DATA)
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--to", dest="dst", required=True)
    ap.add_argument("--depart", required=True)
    a = ap.parse_args(argv)
    return route_report(a.src, a.dst, a.depart, a.data)


if __name__ == "__main__":
    sys.exit(main())
