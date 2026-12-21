"""speed_correction.py - optional correction of the published-calibrated speed tables (ANALYSIS.md 14).

    python3 app.py --data data_ub_full --published --td --speed-correction results/speed_correction14_busy.json \\
                   --from-place "Зайсан" --to-place "Сүхбаатарын талбай" --depart "2026-12-23 17:30"

Without --speed-correction nothing changes. The one correction tested in section 14 ('busy_peak_congestion'):
on trunk / primary streets, when the clock is in 07:00-09:30 or 17:00-19:30, the expected street time is
multiplied by 1 + gamma * max(0, E[c] - 0.5), E[c] = the model's expected congestion level of that street then.
It applies to the snapshot weights (--published) and to the TD table (--published --td) alike.

Section 14 REJECTED it: held out by corridor it made the 24 JICA runs worse (12.4 -> 12.9 % mean |error|).
The file is kept so the test can be repeated with new real trips; loading it prints a warning.
"""
import json
import sys

import numpy as np

from speed_diag import BUSY_C, BUSY_CLASSES, in_peak

KINDS = {"busy_peak_congestion"}


def load(path):
    with open(path, encoding="utf-8") as f:
        c = json.load(f)
    if c.get("correction") not in KINDS:
        raise ValueError(f"{path}: unknown correction {c.get('correction')!r} (known: {', '.join(sorted(KINDS))})")
    if set(c.get("classes", [])) != BUSY_CLASSES or c.get("min_congestion") != BUSY_C:
        raise ValueError(f"{path}: its busy definition differs from speed_diag.py's (classes {sorted(BUSY_CLASSES)}, "
                         f"min congestion {BUSY_C})")
    return c


def describe(c, path):
    s = (f"speed correction {path}: {c['correction']}, gamma {c['gamma']:+.2f} on {'/'.join(sorted(c['classes']))} "
         f"at peak when E[c] > {c['min_congestion']}")
    return s + (f" | STATUS: {c['status'].upper()}" if c.get("status") else "")


def busy_classes(g):
    return np.array([(e.get("highway") or "").replace("_link", "") in BUSY_CLASSES for e in g.edges])


def factors(c, cls, cong, minute):
    """Time multipliers for every street, given their expected congestion levels at clock `minute`."""
    if not in_peak(minute) or not c["gamma"]:
        return np.ones(len(cong))
    return np.where(cls, 1 + c["gamma"] * np.maximum(0.0, np.asarray(cong) - BUSY_C), 1.0)


def apply_snapshot(g, c, minute):
    """--published weights (a graph from ub_published.apply_published, whose edges carry E[c] in 'congestion'):
    multiply in place, rounding like the graph's own times."""
    f = factors(c, busy_classes(g), [e["congestion"] for e in g.edges], minute)
    for e, x in zip(g.edges, f):
        if x != 1.0:
            e["time_min"] = g.round_time(e["time_min"] * x)
    return g


def apply_table(table, g, S, params, day, school, weather, c):
    """TD table (td_route.published_table, rows at the slot centres k * 10 + 5): multiply each row by the factors
    of its slot centre, rounding like the graph's times."""
    from speed_diag import pc_at
    from traffic import C_MAX, C_MIN, LEVEL, SHIFT
    base, kk = S.edge_params(params)
    cl = np.array([np.clip(base + kk * SHIFT[l], C_MIN, C_MAX) for l in LEVEL])
    cls = busy_classes(g)
    out = []
    for k, row in enumerate(table):
        m = k * 10 + 5
        if not in_peak(m) or not c["gamma"]:
            out.append(row)
            continue
        pc = pc_at(params, m, day, school, weather)
        f = factors(c, cls, sum(pc[l] * cl[i] for i, l in enumerate(LEVEL)), m)
        out.append([x if fx == 1.0 else g.round_time(x * fx) for x, fx in zip(row, f)])
    return out


def warn(c, path, out=sys.stderr):
    if c.get("status") == "rejected":
        print(f"WARNING: {path} was REJECTED in ANALYSIS.md section 14 (it made held-out real runs worse); "
              "for experiments only.", file=out)
