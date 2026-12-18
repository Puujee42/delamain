"""viz_bayes.py - the "Bayes network (explained)" tab of visualizer.py.

Shows the Week XVI calendar network (traffic_bn.CalendarBN) for people who have
not seen a Bayesian network before:

  top     the network as a picture: the four inputs (time, day type, school, weather;
          yellow = known, grey = unknown and averaged out), the hidden demand, the
          congestion, and what it means for the route on the map (minutes if every
          road were at low / medium / high, and the expected minutes);
  bottom  left: HOW the headline number is computed - every way to reach each
          congestion level (demand level x congestion given that demand), as stacked
          bars, plus the sum written out with the real numbers;
          right: WHAT CHANGES THE RISK - the chance of heavy traffic when one input
          is changed at a time.

explain(st, res) returns every number drawn (tested in test_visualizer.py);
draw_bn_explained(fig, st, res) draws them. All probabilities are ASSUMED.
"""
import traffic as T
import traffic_bn as BN
from graph import Graph

INPUTS = [("time", "Time of day", T.TIME), ("day", "Day type", BN.DAY), ("school", "School", BN.SCHOOL),
          ("weather", "Weather", T.WEATHER)]
NICE = {"off_peak": "off-peak", "morning_peak": "morning peak (07:30-10:00)", "evening_peak": "evening peak (17:00-20:30)",
        "workday": "workday", "weekend_holiday": "weekend / holiday", "term": "school term", "break": "school break",
        "clear": "clear", "snow": "snow", "rain": "rain", "low": "low", "medium": "medium", "high": "high"}
SHORT = {"off_peak": "off-peak", "morning_peak": "morning", "evening_peak": "evening", "workday": "workday",
         "weekend_holiday": "weekend", "term": "term", "break": "break", "clear": "clear", "snow": "snow", "rain": "rain"}
LEVEL_COL = {"low": "#1f9d62", "medium": "#f2c14e", "high": "#e5473e"}
DEMAND_COL = {"low": "#c9c5ec", "medium": "#8b83d0", "high": "#4b4396"}
PURPLE, GREY, DARK, YELLOW, MUTED = "#5b52a8", "#9aa2c0", "#1a1f3d", "#f6e985", "#5d647d"


def evidence(st):
    """The inputs of the network that are known in the visualizer state."""
    return {k: st.get(k) for k, _, _ in INPUTS if st.get(k)}


def demand_dist(bn, ev):
    """P(R | known inputs)."""
    if all(k in ev for k in ("time", "day", "school")):
        return dict(zip(BN.DEMAND, bn.cpd_demand[(ev["time"], ev["day"], ev["school"])]))
    return bn.posterior("demand", {k: v for k, v in ev.items() if k != "weather"})


def cong_given_demand(bn, weather):
    """P(C | R = r, weather) for every demand level r; unknown weather is averaged with P(W)."""
    ws = {weather: 1.0} if weather else bn.p_weather
    return {r: {c: sum(pw * bn.cpd_cong[(r, w)][j] for w, pw in ws.items()) for j, c in enumerate(T.LEVEL)}
            for r in BN.DEMAND}


def route_level_minutes(res, road_class):
    """Minutes of the route on the map if EVERY road on it were at one city level."""
    path = (res or {}).get("astar", {}).get("path")
    if not path:
        return None
    g = res["base"]
    out = {}
    for lvl in T.LEVEL:
        tot = 0.0
        for a, b in zip(path, path[1:]):
            best = None
            for e in g.adj[a]:
                if e["dst"] != b:
                    continue
                k = T.ROAD_CLASS_K[T.road_class(e["speed_kmh"], e.get("highway"))] if road_class else 1.0
                c = T.edge_congestion(e.get("base_congestion", e["congestion"]), lvl, k)
                t = Graph.travel_time_min(e["distance_km"], e["speed_kmh"], c) + Graph.signal_delay_min(e.get("signals", 0), c)
                best = t if best is None else min(best, t)
            tot += best or 0.0
        out[lvl] = tot
    return out


def explain(st, res=None, bn=None):
    """Every number of the explained tab."""
    bn = bn or BN.CalendarBN()
    ev = evidence(st)
    pr = demand_dist(bn, ev)
    pcr = cong_given_demand(bn, ev.get("weather"))
    contrib = {c: {r: pr[r] * pcr[r][c] for r in BN.DEMAND} for c in T.LEVEL}
    pc = {c: sum(contrib[c].values()) for c in T.LEVEL}
    prior = bn.congestion_dist()
    # what if one input were different (everything else as now)
    whatif = []
    for key, _, dom in INPUTS:
        for v in dom:
            if ev.get(key) == v:
                continue
            e2 = dict(ev, **{key: v})
            whatif.append(dict(var=key, value=v, p_high=bn.congestion_dist(**e2)["high"]))
    times = route_level_minutes(res, st.get("road_class"))
    exp_min = sum(pc[c] * times[c] for c in T.LEVEL) if times else None
    return dict(ev=ev, pr=pr, pcr=pcr, contrib=contrib, pc=pc, prior=prior, whatif=whatif, times=times,
                exp_min=exp_min, assumed=bn.is_assumed())


def headline(x):
    ev = x["ev"]
    parts = [NICE[ev[k]] for k in ("weather", "day", "time", "school") if k in ev]
    when = ", ".join(parts) if parts else "nothing known about the trip"
    return f"{when}  ->  chance of HEAVY traffic: {100 * x['pc']['high']:.0f}%  (on a random moment: {100 * x['prior']['high']:.0f}%)"


def formula(x, level="high"):
    """The sum for one congestion level, with the real numbers."""
    terms = [f"{x['pr'][r]:.2f}x{x['pcr'][r][level]:.2f}" for r in BN.DEMAND]
    return f"P({level}) = " + " + ".join(terms) + f" = {x['pc'][level]:.2f}"


# ----------------------------------------------------------------- drawing
def _box(fig, x, y, w, h, face, edge, lw=1.8):
    from matplotlib.patches import FancyBboxPatch
    fig.patches.append(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.004,rounding_size=0.012",
                                      transform=fig.transFigure, facecolor=face, edgecolor=edge, lw=lw, zorder=-5))


def _arrow(fig, a, b, color=DARK, lw=1.6):
    from matplotlib.patches import FancyArrowPatch
    fig.patches.append(FancyArrowPatch(a, b, transform=fig.transFigure, arrowstyle="-|>", mutation_scale=16,
                                       lw=lw, color=color, zorder=-4))


def _bars(fig, rect, dist, colors, prior=None, fmt="{:.0%}", xmax=1.0):
    ax = fig.add_axes(rect)
    ax.patch.set_alpha(0)
    dom = list(dist)
    ys = list(range(len(dom)))[::-1]
    if prior:
        ax.barh(ys, [prior[d] for d in dom], color="none", edgecolor=GREY, lw=1.1, height=0.78)
    ax.barh(ys, [dist[d] for d in dom], color=[colors[d] for d in dom], height=0.5)
    for yy, d in zip(ys, dom):
        ax.text(min(dist[d], xmax * 0.78) + xmax * 0.03, yy, fmt.format(dist[d]), va="center", fontsize=8.5, color=DARK)
    ax.set_yticks(ys)
    ax.set_yticklabels(dom, fontsize=8.5)
    ax.set_xlim(0, xmax)
    ax.set_xticks([])
    ax.spines[["top", "right", "bottom"]].set_visible(False)
    return ax


def draw_bn_explained(fig, st, res=None, x=None):
    x = x or explain(st, res)
    fig.clear()
    ev = x["ev"]
    fig.text(0.015, 0.965, "How the Bayesian network predicts traffic (Week XVI calendar network)", fontsize=13,
             weight="bold", color=DARK)
    fig.text(0.015, 0.925, headline(x), fontsize=10, color=DARK)

    # ---- inputs
    ys = {"time": 0.795, "day": 0.705, "school": 0.615, "weather": 0.505}
    for key, title, _ in INPUTS:
        y = ys[key]
        known = key in ev
        _box(fig, 0.015, y, 0.165, 0.072, YELLOW if known else "#eef0f6", PURPLE if known else GREY)
        fig.text(0.023, y + 0.045, title, fontsize=9, weight="bold", color=DARK)
        fig.text(0.023, y + 0.014, NICE[ev[key]] if known else "unknown: averaged", fontsize=8.5,
                 color=DARK if known else MUTED, style="normal" if known else "italic")
    fig.text(0.015, 0.465, "yellow = known (from the side panel or the departure time)", fontsize=7.5, color=MUTED)

    # ---- demand (hidden)
    _box(fig, 0.245, 0.60, 0.19, 0.27, "#f4f5fa", PURPLE)
    fig.text(0.253, 0.845, "Demand  (hidden)", fontsize=10, weight="bold", color=DARK)
    fig.text(0.253, 0.815, "how many people want to drive now", fontsize=7.5, color=MUTED)
    _bars(fig, [0.30, 0.615, 0.12, 0.19], x["pr"], DEMAND_COL)
    for key in ("time", "day", "school"):
        _arrow(fig, (0.18, ys[key] + 0.036), (0.245, 0.735))
    fig.text(0.19, 0.885, "rule table P(R | T, D, S)", fontsize=7.5, color=PURPLE)

    # ---- congestion
    _box(fig, 0.50, 0.52, 0.21, 0.32, "#fff4f3", "#e5473e")
    fig.text(0.508, 0.815, "Congestion in the city", fontsize=10, weight="bold", color=DARK)
    fig.text(0.508, 0.787, "filled = now, outline = random moment", fontsize=7.5, color=MUTED)
    _bars(fig, [0.555, 0.54, 0.13, 0.23], x["pc"], LEVEL_COL, prior=x["prior"])
    _arrow(fig, (0.435, 0.735), (0.50, 0.72))
    _arrow(fig, (0.18, ys["weather"] + 0.036), (0.50, 0.585))
    fig.text(0.445, 0.765, "P(C | R, W)", fontsize=7.5, color=PURPLE)

    # ---- the trip
    _box(fig, 0.775, 0.52, 0.21, 0.32, "#f4f5fa", DARK)
    fig.text(0.783, 0.815, "Your route on the map", fontsize=10, weight="bold", color=DARK)
    _arrow(fig, (0.71, 0.68), (0.775, 0.68))
    if x["times"]:
        fig.text(0.783, 0.787, "minutes if every road were at:", fontsize=7.5, color=MUTED)
        tmax = max(x["times"].values()) * 1.25
        _bars(fig, [0.83, 0.585, 0.13, 0.18], x["times"], LEVEL_COL, fmt="{:.1f} min", xmax=tmax)
        fig.text(0.783, 0.535, f"expected: {x['exp_min']:.1f} min", fontsize=10, weight="bold", color=DARK)
    else:
        fig.text(0.783, 0.70, "pick a start and a destination\non the map", fontsize=9, color=MUTED)

    # ---- how the number is computed
    ax = fig.add_axes([0.10, 0.10, 0.36, 0.20])
    rows = T.LEVEL[::-1]
    for i, c in enumerate(rows):
        left = 0.0
        for r in BN.DEMAND:
            v = x["contrib"][c][r]
            ax.barh(i, v, left=left, color=DEMAND_COL[r], edgecolor="white", height=0.62,
                    label=f"via {r} demand" if i == 0 else None)
            if v >= 0.06:
                ax.text(left + v / 2, i, f"{v:.2f}", ha="center", va="center", fontsize=7.5,
                        color="white" if r != "low" else DARK)
            left += v
        ax.text(left + 0.01, i, f"= {x['pc'][c]:.2f}", va="center", fontsize=9, weight="bold", color=LEVEL_COL[c])
    ax.set_yticks(range(3))
    ax.set_yticklabels([f"{c} traffic" for c in rows], fontsize=9)
    ax.set_xlim(0, 1.0)
    ax.tick_params(axis="x", labelsize=7)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(fontsize=7, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.13), frameon=False)
    fig.text(0.015, 0.415, "How the number is computed", fontsize=11, weight="bold", color=DARK)
    top = max(BN.DEMAND, key=lambda r: x["pr"][r])
    fig.text(0.015, 0.385, f"1. Demand is most likely {top} ({x['pr'][top]:.0%}).", fontsize=8.5, color=DARK)
    fig.text(0.015, 0.362, f"2. {top.capitalize()} demand{' in ' + ev['weather'] if 'weather' in ev else ''} gives heavy "
             f"traffic {x['pcr'][top]['high']:.0%} of the time.", fontsize=8.5, color=DARK)
    fig.text(0.015, 0.339, f"3. Add up every way to get there:  {formula(x)}", fontsize=8.5, color=DARK)

    # ---- what changes the risk
    ax2 = fig.add_axes([0.66, 0.06, 0.32, 0.29])
    w = x["whatif"]
    labels = [f"{r['var']}: {SHORT[r['value']]}" for r in w]
    vals = [r["p_high"] for r in w]
    yy = list(range(len(w)))[::-1]
    cols = [LEVEL_COL["high"] if v > x["pc"]["high"] + 1e-9 else LEVEL_COL["low"] for v in vals]
    ax2.barh(yy, vals, color=cols, height=0.62)
    ax2.axvline(x["pc"]["high"], color=DARK, lw=1.2, ls="--")
    ax2.text(x["pc"]["high"], len(w) - 0.3, f" now {x['pc']['high']:.0%}", fontsize=8, color=DARK)
    for y_, v in zip(yy, vals):
        ax2.text(v + 0.01, y_, f"{v:.0%}", va="center", fontsize=7.5, color=DARK)
    ax2.set_yticks(yy)
    ax2.set_yticklabels(labels, fontsize=7.5)
    ax2.set_xlim(0, 1)
    ax2.tick_params(axis="x", labelsize=7)
    ax2.spines[["top", "right"]].set_visible(False)
    fig.text(0.56, 0.415, "What changes the risk?", fontsize=11, weight="bold", color=DARK)
    fig.text(0.56, 0.385, "Chance of heavy traffic if ONE input were different, everything else as now.",
             fontsize=8, color=MUTED)
    fig.text(0.56, 0.362, "red = riskier than now, green = safer", fontsize=8, color=MUTED)

    if x["assumed"]:
        fig.text(0.015, 0.012, "All probabilities are ASSUMED rule tables (no measured trips yet); the route times "
                               "follow from them.", fontsize=7.5, color="#e5473e")
    return x
