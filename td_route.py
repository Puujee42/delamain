"""td_route.py - time-dependent routing for the current (published-calibrated) system, ANALYSIS.md 13.13.

    python3 app.py --published --td --from-place "Зайсан" --to-place "Сүхбаатарын талбай" --depart "2026-12-23 08:15"

The current system (--published) times every street at the departure minute and keeps those times for
the whole trip. With --td, every street is timed at the clock minute the car reaches it
(search.td_dijkstra). The time table is the same calibration (ub_published v2, the parameters --published
loads), evaluated at the 144 ten-minute slot centres of the departure's day type, school term and weather,
by rl_router.World (the code that builds the section-13 simulated world's mean times, reused, not copied).
search.td_dijkstra interpolates linearly between those points and wraps at midnight.

The table is rounded like --published's edge times (g.round_time), so at a grid point TD and the snapshot
use identical street times. Between grid points the interpolation differs from the exact calibration curve by
up to ~0.08 min per street (data_osm, 07:00, where the smooth profile bends).

Limits: a trip that crosses midnight keeps the departure date's day type and school term; the table is
expected minutes (no day-to-day spread).
"""
import time

import calendar_ub as cal
import rl_router as RR
import search as SR
import ub_published as UP

GRID_MIN = 10           # table grid (minutes); rows at the slot centres k * 10 + 5
OFFSET_MIN = 5.0


def published_table(g, departure, weather="clear", params=None, places=None, streets=None):
    """144 rows x len(g.edges): calibrated expected minutes of every street at the 10-minute slot centres of
    the departure's day type and school term. Returns (table, evidence, datetime)."""
    params = params or UP.load_params()
    when = cal.parse_departure(departure) if isinstance(departure, str) else departure
    ev = cal.evidence(when)
    S = streets or UP.Streets(g, places if places is not None else [])
    W = RR.World(g, params, S, weather=weather or "clear", school=ev["school"], sigma_edge=0.0, sigma_day=0.0)
    rt = g.round_time            # the same rounding as --published's edge times (up to 0.01 min on OSM graphs)
    return [[rt(x) for x in row] for row in W.mean[ev["day"]].tolist()], ev, when


def edges_of(g, path):
    """Edge indices along a node path (the fastest parallel edge where there are several, as A* takes it)."""
    out = {}
    for i, e in enumerate(g.edges):
        out.setdefault(e["src"], []).append(i)
    return [min((i for i in out[a] if g.edges[i]["dst"] == b), key=lambda i: g.edges[i]["time_min"])
            for a, b in zip(path, path[1:])]


def clock(m):
    m = int(round(m)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def td_vs_snapshot(g, table, s, t, m0, snapshot_path=None):
    """TD-Dijkstra from s at m0, and the snapshot route (A* on the departure-time weights of g) re-timed on the
    same table. Returns a dict."""
    t0 = time.perf_counter()
    path, edges, minutes, expanded = SR.td_dijkstra(g, s, t, m0, table, "linear", GRID_MIN, OFFSET_MIN)
    ms = (time.perf_counter() - t0) * 1000
    if snapshot_path is None:
        snapshot_path, snap_pred, _ = SR.astar(g, s, t)
    else:
        snap_pred = None
    res = {"path": path, "edges": edges, "minutes": minutes, "expanded": expanded, "ms": ms,
           "snap_path": snapshot_path, "snap_pred": snap_pred}
    if snapshot_path and path:
        se = edges_of(g, snapshot_path)
        res["snap_edges"] = se
        res["snap_td_minutes"] = SR.td_drive(se, m0, table, "linear", GRID_MIN, OFFSET_MIN)
        res["same_route"] = se == edges
    return res


def show(g, table, s, t, when, ev, names, node_name, road_names=None):
    """Print the --td result (used by app.py)."""
    m0 = when.hour * 60 + when.minute
    r = td_vs_snapshot(g, table, s, t, m0)
    print(f"[TD-Dijkstra] {node_name(g, s)} -> {node_name(g, t)}, depart {when:%Y-%m-%d %H:%M} ({ev['day']}): "
          "each street timed when the car reaches it")
    if r["path"] is None:
        print("  No route found (closed road or one-way street).")
        return r
    print(f"  Route : {names(g, r['path'])}")
    if road_names:
        print(f"  Roads : {' -> '.join(road_names(g, r['path']))} ({len(r['path'])} stops)")
    print(f"  Time  : {r['minutes']:.2f} min, arrive {clock(m0 + r['minutes'])} | expanded {r['expanded']} labels | "
          f"{r['ms']:.2f} ms")
    if r.get("snap_path"):
        print(f"  Snapshot A* (speeds frozen at {when:%H:%M}): predicts {r['snap_pred']:.2f} min; its route timed as the "
              f"trip proceeds takes {r['snap_td_minutes']:.2f} min"
              + (" (same route)" if r["same_route"] else
                 f" (different route; TD saves {r['snap_td_minutes'] - r['minutes']:.2f} min)"))
    if m0 + r["minutes"] >= 1440:
        print("  note: the trip passes midnight; the table keeps the departure date's day type and school term")
    return r


def fifo_report(table):
    """FIFO check of a table for both lookups (see search.fifo_violations)."""
    return {"linear": SR.fifo_violations(table, "linear", GRID_MIN), "step": SR.fifo_violations(table, "step", GRID_MIN)}


if __name__ == "__main__":
    print(__doc__)
