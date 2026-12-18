"""viz_drive3d.py - the "3D drive" tab of visualizer.py.

A car drives the current route through a 3D view of the streets around it, at the speeds
the Bayesian network expects. Same model as city3d.py (the browser page): the routes come
from city3d.drive_routes, so the tab, the page and the tests agree.

  - Bayes  : every street at its expected time E[t_e] = sum_c P(c) t_e(c) - "how fast you
             should be able to go";  low / medium / high : the whole city at one level
             (each with its own fastest route);  Random day : one level drawn from P(C).
  - Streets are coloured by congestion (the map tab's colour scale); "3D congestion" lifts
    each street by it. Place sticks mark OSM places (height = place TYPE, not buildings).
    Heights are not to scale with the ground (km).
  - Bottom: speed profile (speed limit vs expected speed); click it to move the car.

Drawing is plain matplotlib (mplot3d), so it also works headless for --snapshot and the
tests; DriveTab adds the tkinter controls and the animation.
"""
import math
import os
import random
import time

import numpy as np
from matplotlib.colors import Normalize
from mpl_toolkits.mplot3d.art3d import Line3DCollection

import city3d as C3
import traffic as T
import traffic_bn as BN
from traffic import LEVEL

MODES = ("bayes", "low", "medium", "high")
MODE_NAME = {"bayes": "Bayes (expected)", "low": "low traffic", "medium": "medium traffic", "high": "high traffic"}
NICE = {"off_peak": "off-peak", "morning_peak": "morning peak", "evening_peak": "evening peak",
        "workday": "workday", "weekend_holiday": "weekend/holiday", "term": "school term", "break": "school break"}
NORM = Normalize(0, 0.95)
MAX_STREETS = 3500          # street pieces drawn (matplotlib 3D stays responsive)
NEAR_PLACE_M = 700          # place sticks drawn only this close to a route
NEAR_LOCAL_M = 450          # local streets are kept only this close to a route
LIFT_KM = 0.9               # height of a fully jammed street with "3D congestion"
PLACE_KM = 0.35             # height of the tallest place stick
DARK, MUTED, ACCENT = "#1a1f3d", "#6b708a", "#5b52a8"
_CACHE = {}
FOLLOW_KM = 0.9             # half-width of the window around the car in "Follow car"
# (3D artists are not clipped to the axes box; matplotlib's axlim_clip made frames 3x slower,
#  so in follow mode only the pieces inside the window are handed to the collections.)


def _cmap():
    """green (free) -> orange -> red (jammed): stronger in the middle than RdYlGn, so streets
    stay visible on the white background."""
    if "cmap" not in _CACHE:
        from matplotlib.colors import LinearSegmentedColormap
        _CACHE["cmap"] = LinearSegmentedColormap.from_list("drive", ["#1f9d62", "#9cc53b", "#f2a541", "#e5473e", "#a5162b"])
    return _CACHE["cmap"]


def _cached(key, fn):
    if key not in _CACHE:
        _CACHE[key] = fn()
    return _CACHE[key]


# ------------------------------------------------------------------ data
def prep_route(r):
    """Cumulative time / distance per street and polyline lengths (km) for the animation."""
    t = d = 0.0
    for s in r["segs"]:
        s["t0"], s["d0"] = t, d
        pts = np.asarray(s["pts"], float) / 1000.0
        s["xy"] = pts
        s["len"] = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
        t += s["min"]
        d += s["km"]
    r["T"], r["D"] = t, d
    return r


def car_at(r, t):
    """Where the car is at simulated minute t: dict(x, y (km), heading (rad), seg, i, d (km done))."""
    t = min(max(t, 0.0), r["T"])
    starts = [s["t0"] for s in r["segs"]]
    i = max(0, int(np.searchsorted(starts, t, side="right")) - 1)
    s = r["segs"][i]
    f = 0.0 if s["min"] <= 0 else min(1.0, max(0.0, (t - s["t0"]) / s["min"]))
    L = s["len"][-1]
    want = f * L
    j = int(min(max(np.searchsorted(s["len"], want), 1), len(s["len"]) - 1))
    a, b = s["xy"][j - 1], s["xy"][j]
    u = 0.0 if s["len"][j] == s["len"][j - 1] else (want - s["len"][j - 1]) / (s["len"][j] - s["len"][j - 1])
    x, y = a + (b - a) * min(1.0, max(0.0, u))
    return dict(x=float(x), y=float(y), h=math.atan2(b[1] - a[1], b[0] - a[0]), seg=s, i=i, d=s["d0"] + s["km"] * f)


def time_at_dist(r, d):
    for s in r["segs"]:
        if d <= s["d0"] + s["km"]:
            return s["t0"] + s["min"] * max(0.0, (d - s["d0"]) / (s["km"] or 1.0))
    return r["T"]


def build(g, folder, src, dst, bn, k, ev, labels=None):
    """Everything the tab draws. bn: the network the visualizer routes with; k: road-class
    sensitivities; ev: weather / time / day / school (None = unknown)."""
    if src == dst:
        raise ValueError("start and end are the same road node")
    import places as PL
    known = {key: ev[key] for key in ("weather", "time", "day", "school") if ev.get(key)}
    p = bn.congestion_dist(**known)
    pr = bn.posterior("demand", BN.evidence_dict(**known)) if hasattr(bn, "posterior") else None
    a, b = g.nodes[src], g.nodes[dst]
    proj = C3.Projector((a[1] + b[1]) / 2, (a[2] + b[2]) / 2)
    geo = _cached(("geo", folder), lambda: C3.load_geometry(folder))
    rows = _cached(("places", folder), lambda: PL.load(folder))
    routes, gexp = C3.drive_routes(g, src, dst, p, k, proj, geo)
    for r in routes.values():
        prep_route(r)

    allpts = np.concatenate([s["xy"] for r in routes.values() for s in r["segs"]])
    (x0, y0), (x1, y1) = allpts.min(axis=0), allpts.max(axis=0)
    pad = max(1.0, 0.12 * max(x1 - x0, y1 - y0))
    box = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    cell = NEAR_LOCAL_M / 1000.0
    near = {(int(x // cell), int(y // cell)) for x, y in allpts}

    def close(x, y):
        cx, cy = int(x // cell), int(y // cell)
        return any((cx + i, cy + j) in near for i in (-1, 0, 1) for j in (-1, 0, 1))

    segs, base, cexp, cls, seen = [], [], [], [], set()
    for e in gexp.edges:
        key = (e["src"], e["dst"]) if e["src"] < e["dst"] else (e["dst"], e["src"])
        if key in seen:
            continue
        seen.add(key)
        c = T.road_class(e["speed_kmh"], e.get("highway"))
        pts = [tuple(v / 1000.0 for v in proj(la, lo)) for la, lo in C3.shape(g, geo, e["src"], e["dst"])]
        if not any(box[0] <= x <= box[2] and box[1] <= y <= box[3] for x, y in pts):
            continue
        if c == "local" and not any(close(x, y) for x, y in pts):
            continue
        for p1, p2 in zip(pts, pts[1:]):
            segs.append((p1, p2))
            base.append(e["base_congestion"])
            cexp.append(e["congestion"])
            cls.append(c)
    order = sorted(range(len(segs)), key=lambda i: {"arterial": 0, "main": 1, "local": 2}[cls[i]])[:MAX_STREETS]
    streets = dict(xy=np.array([segs[i] for i in order]).reshape(-1, 2, 2) if order else np.zeros((0, 2, 2)),
                   base=np.array([base[i] for i in order]), cexp=np.array([cexp[i] for i in order]),
                   k=np.array([k[cls[i]] for i in order]), cls=[cls[i] for i in order], total=len(segs))

    pcell = NEAR_PLACE_M / 1000.0
    pnear = {(int(x // pcell), int(y // pcell)) for x, y in allpts}
    places = []
    for r in rows:
        if r["type"] not in C3.MARKER_H:
            continue
        x, y = (v / 1000.0 for v in proj(r["lat"], r["lon"]))
        cx, cy = int(x // pcell), int(y // pcell)
        if any((cx + i, cy + j) in pnear for i in (-1, 0, 1) for j in (-1, 0, 1)):
            places.append((x, y, C3.MARKER_H[r["type"]], r["type"], r.get("name_en") or PL.display_name(r)))
    labels = labels or tuple(f"{g.nodes[n][0]} ({n})" for n in (src, dst))
    return dict(routes=routes, p=p, p_demand=pr, ev=dict(known), unknown=[v for v in ("weather", "time", "day", "school")
                                                                            if v not in known],
                k=dict(k), box=box, streets=streets, places=places, labels=labels,
                model=getattr(bn, "source", ""), assumed=bn.is_assumed() if hasattr(bn, "is_assumed") else True,
                mix=sum(p[l] * routes[l]["minutes"] for l in LEVEL))


def street_congestion(D, mode):
    """Congestion of every drawn street in a mode (Bayes: expected; level: clip(base + k SHIFT))."""
    s = D["streets"]
    if mode == "bayes":
        return s["cexp"]
    return np.clip(s["base"] + s["k"] * T.SHIFT[mode], T.C_MIN, T.C_MAX)


# ------------------------------------------------------------------ drawing
def draw_drive3d(fig, D, mode="bayes", t=None, lift=False, places=True, follow=False, random_level=None):
    """Draw the whole tab; returns the artists the animation moves (see update_drive3d)."""
    fig.clear()
    cmap = _cmap()
    r = D["routes"][mode]
    t = r["T"] * 0.4 if t is None else t
    ax = fig.add_axes([-0.04, 0.2, 0.78, 0.8], projection="3d")
    ax.set_axis_off()
    ax.computed_zorder = False  # draw in the order below: ground, streets, places, route, car
    ax.set_facecolor("white")
    x0, y0, x1, y1 = D["box"]
    zmax = LIFT_KM * 1.2 if lift else PLACE_KM * 1.5
    ax.set_box_aspect((x1 - x0, y1 - y0, 0.22 * max(x1 - x0, y1 - y0) * zmax / (LIFT_KM * 1.2)), zoom=1.2)

    # ground
    if not follow:
        gx, gy = np.meshgrid([x0, x1], [y0, y1])
        ax.plot_surface(gx, gy, np.zeros_like(gx) - 0.002, color="#eef0f7", shade=False, zorder=0)

    clip_sets = []  # (collection, all segments, colours, widths): filtered to the window in follow mode
    sc = street_congestion(D, mode)
    xy = D["streets"]["xy"]
    if len(xy):
        z = sc * LIFT_KM / 0.95 if lift else np.zeros(len(xy))
        segs3 = np.concatenate([xy, np.repeat(z[:, None, None], 2, axis=1)], axis=2)
        lw = np.array([{"local": 0.45, "main": 0.9, "arterial": 1.5}[c] for c in D["streets"]["cls"]])
        if follow:
            lw = lw * 2.2
        scol = Line3DCollection(segs3, colors=cmap(NORM(sc)), linewidths=lw, alpha=0.8, zorder=1)
        ax.add_collection3d(scol)
        clip_sets.append((scol, segs3, cmap(NORM(sc)), lw))
    if places and D["places"]:
        P = np.array([(x, y, h) for x, y, h, _, _ in D["places"]])
        stick = np.stack([np.c_[P[:, 0], P[:, 1], np.zeros(len(P))],
                          np.c_[P[:, 0], P[:, 1], P[:, 2] / 90.0 * PLACE_KM]], axis=1)
        pcol = Line3DCollection(stick, colors="#7d86ad", linewidths=1.1 * (2.5 if follow else 1), alpha=0.4, zorder=2)
        ax.add_collection3d(pcol)
        clip_sets.append((pcol, stick, np.array([[0.49, 0.53, 0.68, 0.4]] * len(stick)), np.full(len(stick), 1.1 * (2.5 if follow else 1))))

    # route, coloured by each street's congestion
    rz = (lambda c: c * LIFT_KM / 0.95 + 0.01) if lift else (lambda c: 0.01)
    rsegs, rcol = [], []
    for s in r["segs"]:
        for a, b in zip(s["xy"], s["xy"][1:]):
            rsegs.append([(a[0], a[1], rz(s["c"])), (b[0], b[1], rz(s["c"]))])
            rcol.append(cmap(NORM(s["c"])))
    rsegs, rcol = np.array(rsegs), np.array(rcol)
    rw = np.full(len(rsegs), 9.0 if follow else 4.2)
    rcoll = Line3DCollection(rsegs, colors=rcol, linewidths=rw, zorder=5)
    ax.add_collection3d(rcoll)
    clip_sets.append((rcoll, rsegs, rcol, rw))
    done, = ax.plot([], [], [], color="#9aa0b8", lw=10 if follow else 4.6, zorder=6, solid_capstyle="round")
    (sx, sy), (ex, ey) = r["segs"][0]["xy"][0], r["segs"][-1]["xy"][-1]
    ends = []
    for (px, py), col, txt in (((sx, sy), "#1f9d62", "START"), ((ex, ey), "#e5473e", "END")):
        ln, = ax.plot([px, px], [py, py], [0, zmax * 0.8], color=col, lw=3, zorder=7)
        tx = ax.text(px, py, zmax * 0.85, txt, color=col, fontsize=9, fontweight="bold", ha="center", zorder=8)
        ends.append((px, py, ln, tx))
    car, = ax.plot([], [], [], marker="o", ms=11, color=ACCENT, mec="white", mew=1.8, zorder=10)
    stem, = ax.plot([], [], [], color=ACCENT, lw=1.5, zorder=9)
    label = ax.text(0, 0, 0, "", color=ACCENT, fontsize=10, fontweight="bold", zorder=11)
    if follow:
        ax.set_proj_type("persp", focal_length=0.35)
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_zlim(0, zmax)
    ax.view_init(elev=38, azim=-62)

    # right panel: what the network says
    fig.text(0.71, 0.955, "3D drive", fontsize=14, fontweight="bold", color=DARK)
    fig.text(0.71, 0.925, f"{D['labels'][0]}  ->  {D['labels'][1]}", fontsize=8.5, color=MUTED, wrap=True)
    chips = [f"{key}: {NICE.get(D['ev'][key], D['ev'][key])}" for key in ("time", "day", "school", "weather")
             if key in D["ev"]] + [f"{key}: unknown" for key in D["unknown"]]
    fig.text(0.71, 0.885, "  |  ".join(chips[:2]) + "\n" + "  |  ".join(chips[2:]), fontsize=8.5, color=DARK, va="top")
    axp = fig.add_axes([0.76, 0.73, 0.2, 0.09])
    vals = [D["p"][l] for l in LEVEL]
    axp.barh(range(3), vals, color=[cmap(NORM(v)) for v in (0.1, 0.5, 0.9)])
    axp.set_yticks(range(3), LEVEL, fontsize=8.5); axp.invert_yaxis(); axp.set_xlim(0, 1)
    axp.set_xticks([]); axp.spines[["top", "right", "bottom"]].set_visible(False)
    for i, v in enumerate(vals):
        axp.text(v + 0.02, i, f"{v:.0%}", va="center", fontsize=8.5)
    axp.set_title("P(congestion | evidence)", fontsize=9, loc="left", color=DARK)
    y = 0.68
    fig.text(0.71, y, f"{'mode':18}{'km':>6}{'min':>7}{'km/h':>6}", fontsize=8.5, family="monospace", color=MUTED)
    for i, md in enumerate(MODES):
        rr = D["routes"][md]
        on = md == mode
        fig.text(0.71, y - 0.03 * (i + 1),
                 f"{('> ' if on else '  ') + MODE_NAME[md]:18}{rr['km']:6.1f}{rr['minutes']:7.1f}{rr['avg_kmh']:6.0f}",
                 fontsize=8.5, family="monospace", color=ACCENT if on else DARK, fontweight="bold" if on else "normal")
    fig.text(0.71, y - 0.155, f"mixture sum P(c) x route(c): {D['mix']:.1f} min\n"
                              f"speed limits only: {D['routes']['bayes']['free_minutes']:.1f} min",
             fontsize=8, color=MUTED, va="top")
    big = fig.text(0.71, 0.385, "", fontsize=24, fontweight="bold", color=DARK)
    fig.text(0.71, 0.425, "car now (speed = street length / expected time):", fontsize=8, color=MUTED)
    live = fig.text(0.71, 0.365, "", fontsize=9.5, color=DARK, va="top", family="monospace")
    if random_level:
        fig.text(0.35, 0.975, f"Random day drawn from P(C): {random_level.upper()} traffic "
                              f"(chance {D['p'][random_level]:.0%})", ha="center", fontsize=10.5, fontweight="bold",
                 color=cmap(NORM({"low": 0.1, "medium": 0.5, "high": 0.9}[random_level])))
    fig.text(0.71, 0.13, ("Probabilities are ASSUMED (no measured trips yet).\n" if D["assumed"] else "")
             + "Place sticks: height = place type, not buildings.\nHeights not to scale.",
             fontsize=7.8, color="#c0392b" if D["assumed"] else MUTED, va="top")

    # bottom: speed profile
    axs = fig.add_axes([0.05, 0.06, 0.62, 0.16])
    d0 = [s["d0"] for s in r["segs"]]
    axs.bar(d0, [s["kmh"] for s in r["segs"]], width=[s["km"] for s in r["segs"]], align="edge",
            color=[cmap(NORM(s["c"])) for s in r["segs"]], alpha=0.9)
    axs.step(d0 + [r["D"]], [s["limit"] for s in r["segs"]] + [r["segs"][-1]["limit"]], where="post",
             color=DARK, lw=1.1, label="speed limit")
    axs.set_xlim(0, r["D"]); axs.set_ylim(0, max(s["limit"] for s in r["segs"]) * 1.15)
    axs.set_xlabel("km along the route (click to move the car)", fontsize=8.5)
    axs.set_ylabel("km/h", fontsize=8.5); axs.tick_params(labelsize=8)
    axs.legend(loc="upper right", fontsize=7.5, frameon=False)
    axs.set_title("bars = speed the model expects on each street (traffic lights included)", fontsize=8.5,
                  loc="left", color=MUTED)
    marker = axs.axvline(0, color=ACCENT, lw=2)
    A = dict(fig=fig, ax=ax, axs=axs, car=car, stem=stem, label=label, done=done, live=live, big=big, marker=marker,
             D=D, mode=mode, lift=lift, zmax=zmax, follow=follow, clip_sets=clip_sets, ends=ends)
    update_drive3d(A, t)
    return A


def update_drive3d(A, t):
    """Move the car to simulated minute t (cheap: no recolouring)."""
    D, r = A["D"], A["D"]["routes"][A["mode"]]
    c = car_at(r, t)
    s = c["seg"]
    z = (s["c"] * LIFT_KM / 0.95 if A["lift"] else 0.0) + 0.02
    h = A["zmax"] * 0.35
    A["car"].set_data_3d([c["x"]], [c["y"]], [z])
    A["stem"].set_data_3d([c["x"], c["x"]], [c["y"], c["y"]], [z, z + h])
    A["label"].set_position((c["x"], c["y"]))
    A["label"].set_3d_properties(z + h * 1.1, None)
    A["label"].set_text(f"{s['kmh']:.0f} km/h")
    pts = [p for seg in r["segs"][:c["i"]] for p in seg["xy"]]
    zz = lambda sg: (sg["c"] * LIFT_KM / 0.95 if A["lift"] else 0.0) + 0.015  # noqa: E731
    zs = [zz(seg) for seg in r["segs"][:c["i"]] for _ in seg["xy"]]
    L = s["len"]
    want = (c["d"] - s["d0"]) / (s["km"] or 1.0) * L[-1]
    pts += [p for p, l in zip(s["xy"], L) if l <= want] + [(c["x"], c["y"])]
    zs += [zz(s)] * (len(pts) - len(zs))
    P = np.array(pts)
    A["done"].set_data_3d(P[:, 0], P[:, 1], zs)
    A["marker"].set_xdata([c["d"], c["d"]])
    A["big"].set_text(f"{s['kmh']:.0f} km/h")
    A["big"].set_color(_cmap()(NORM(s["c"])))
    A["live"].set_text(f"{s['road'][:34]}\nlimit {s['limit']:.0f} km/h, {s['cls']} road\n"
                       f"congestion {s['c']:.2f}{', lights' if s.get('sig') else ''}\n"
                       f"time  {t:5.1f} / {r['T']:.1f} min\ndist  {c['d']:5.1f} / {r['D']:.1f} km")
    if A["follow"]:
        R = FOLLOW_KM
        for coll, segs, cols, lws in A["clip_sets"]:
            inside = np.all((np.abs(segs[:, :, 0] - c["x"]) <= R) & (np.abs(segs[:, :, 1] - c["y"]) <= R), axis=1)
            coll.set_segments(segs[inside])
            coll.set_color(cols[inside])
            coll.set_linewidths(lws[inside])
        for px, py, ln, tx in A["ends"]:
            vis = abs(px - c["x"]) <= R and abs(py - c["y"]) <= R
            ln.set_visible(vis); tx.set_visible(vis)
        if len(P):
            keep = (np.abs(P[:, 0] - c["x"]) <= R) & (np.abs(P[:, 1] - c["y"]) <= R)
            A["done"].set_data_3d(P[keep, 0], P[keep, 1], np.asarray(zs)[keep])
        A["ax"].set_xlim(c["x"] - R, c["x"] + R); A["ax"].set_ylim(c["y"] - R, c["y"] + R)
        A["ax"].set_zlim(0, A["zmax"])
        A["ax"].set_box_aspect((1, 1, 0.45), zoom=1.25)
        A["ax"].view_init(elev=26, azim=math.degrees(c["h"]) + 180)
    return c


# ------------------------------------------------------------------ tkinter tab
class DriveTab:
    """Controls + animation around draw_drive3d (visualizer.py window)."""
    TICK_MS = 100

    def __init__(self, nb, app):
        tk, ttk = app.tk, app.ttk
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure
        self.app, self.root = app, app.root
        self.frame = ttk.Frame(nb)
        nb.add(self.frame, text="3D drive")
        bar = ttk.Frame(self.frame, padding=(4, 4))
        bar.pack(fill="x")
        self.mode = tk.StringVar(value="bayes")
        for md in MODES:
            ttk.Radiobutton(bar, text=MODE_NAME[md], value=md, variable=self.mode,
                            command=self.on_mode).pack(side="left", padx=2)
        ttk.Button(bar, text="Random day", command=self.random_day).pack(side="left", padx=(8, 2))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
        self.play_btn = ttk.Button(bar, text="Play", width=7, command=self.toggle)
        self.play_btn.pack(side="left")
        ttk.Button(bar, text="Restart", command=self.restart).pack(side="left", padx=2)
        self.mult = tk.StringVar(value="60x")
        ttk.Combobox(bar, textvariable=self.mult, values=["30x", "60x", "120x", "300x"], width=6,
                     state="readonly").pack(side="left", padx=2)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
        self.follow, self.lift, self.places = tk.BooleanVar(value=False), tk.BooleanVar(value=False), tk.BooleanVar(value=True)
        for text, var in (("Follow car", self.follow), ("3D congestion", self.lift), ("Places", self.places)):
            ttk.Checkbutton(bar, text=text, variable=var, command=self.redraw).pack(side="left", padx=2)
        self.fig = Figure(figsize=(10, 7), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.canvas.mpl_connect("button_press_event", self.on_click)
        self.key, self.D, self.A, self.t, self.playing, self.random_level, self.job = None, None, None, 0.0, False, None, None

    def refresh(self, st, res=None):
        key = (st["graph"], st["weather"], st["time"], st.get("day"), st.get("school"), st["road_class"],
               st["src"], st["dst"])
        if key != self.key:
            self.stop()
            g = self.app.model.graph(st["graph"])
            bn, k, ev, folder = self.app.drive_inputs(st)
            self.D = build(g, folder, st["src"], st["dst"], bn, k, ev)
            self.key, self.t, self.random_level = key, 0.0, None
            self.mode.set("bayes")
            self.redraw()

    def redraw(self):
        if self.D is None:
            return
        self.A = draw_drive3d(self.fig, self.D, self.mode.get(), self.t, self.lift.get(), self.places.get(),
                              self.follow.get(), self.random_level)
        self.canvas.draw_idle()

    def on_mode(self):
        self.random_level = None
        self.t = 0.0
        self.redraw()

    def random_day(self):
        u, lv = random.random(), "high"
        for l in LEVEL:
            if u < self.D["p"][l]:
                lv = l
                break
            u -= self.D["p"][l]
        self.random_level = lv
        self.mode.set(lv)
        self.t = 0.0
        self.redraw()
        self.start()

    def toggle(self):
        self.stop() if self.playing else self.start()

    def start(self):
        if self.A is None:
            return
        if self.t >= self.D["routes"][self.mode.get()]["T"]:
            self.t = 0.0
        self.playing = True
        self.play_btn.config(text="Pause")
        self.last = time.monotonic()
        self._schedule()

    def stop(self):
        self.playing = False
        if self.job:
            self.root.after_cancel(self.job)
            self.job = None
        try:
            self.play_btn.config(text="Play")
        except Exception:
            pass

    def restart(self):
        self.t = 0.0
        if self.A:
            update_drive3d(self.A, self.t)
            self.canvas.draw_idle()

    def _schedule(self):
        self.job = self.root.after(self.TICK_MS, self._tick)

    def _tick(self):
        self.job = None
        if not self.playing or self.A is None:
            return
        r = self.D["routes"][self.mode.get()]
        now = time.monotonic()  # real elapsed time, so the simulated clock is right even if drawing is slow
        self.t += min(0.5, now - self.last) * float(self.mult.get().rstrip("x")) / 60
        self.last = now
        if self.t >= r["T"]:
            self.t = r["T"]
            self.stop()
        update_drive3d(self.A, self.t)
        self.canvas.draw()  # draw now, then leave >= 40 ms idle so clicks and keys are handled between frames
        if self.playing:
            spent = (time.monotonic() - now) * 1000
            self.job = self.root.after(int(max(40, self.TICK_MS - spent)), self._tick)

    def on_click(self, ev):
        if self.A is None or ev.inaxes is not self.A["axs"] or ev.xdata is None:
            return
        r = self.D["routes"][self.mode.get()]
        self.t = time_at_dist(r, min(max(ev.xdata, 0.0), r["D"]))
        update_drive3d(self.A, self.t)
        self.canvas.draw_idle()
