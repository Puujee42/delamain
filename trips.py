"""trips.py - Week XVI: measured trips for calibration and evaluation.

trips.csv format (see trips_template.csv), one measured trip per row:

    origin,destination,departure,weather,minutes,note
    Сүхбаатарын талбай,n682258997,2026-12-03 08:10,snow,24.5,phone stopwatch, door to door by car

* origin / destination  a graph node id (N0123, U01, ...), a place id from places.csv
                        (n123 / w123 / r123), or a place NAME (fuzzy matched, see places.py)
* departure             YYYY-MM-DD HH:MM (local time) -> time bucket, day type and school
                        term are derived (calendar_ub.py)
* weather               clear | snow | rain (what it was during the trip)
* minutes               measured travel time, driving (not waiting / parking)
* note                  optional (who measured, how, anything unusual)
* congestion            OPTIONAL low | medium | high (or green | orange | red): the traffic level
                        seen on the trip, e.g. the map app's colour at departure. It makes the
                        CPDs much easier to learn (experiments_week16.py E5) - record it if you can.

The Week XV format (from,to,weather,time,observed_min) is still accepted; such
trips have no day / school, so only k can be fitted from them.

The model for one trip (used by calibrate.py and experiments_week16.py):
  t(c)       = fastest-route minutes when every road is at congestion level c
               (c_e = clip(base_e + k_class * SHIFT[c]); road-class model)
  prediction = E[minutes] = sum_c P(c | weather, time, day, school) * t(c)
"""
import csv
import datetime as dt
import math
import os
import random

import calendar_ub as cal
import places as PL
import traffic_bn as BN
from graph import Graph, haversine_km
from search import astar
from traffic import LEVEL, ROAD_CLASS_K, TIME, WEATHER, apply_conditions, edge_congestion, normalize

FIELDS = ["origin", "destination", "departure", "weather", "minutes", "note"]
OPTIONAL = ["congestion"]  # low | medium | high as seen on the trip (e.g. map traffic colour green/orange/red)
CLASSES = ["local", "main", "arterial"]


def resolve_point(g, rows, text):
    """Node id, place id or place name -> node id (ValueError if unknown)."""
    t = text.strip()
    if t in g.nodes:
        return t
    if t.upper() in g.nodes:
        return t.upper()
    if not rows:
        raise ValueError(f"{t!r} is not a node id and this graph has no places.csv")
    return PL.resolve(rows, t)[0]["node_id"]


def read_trips(path, g, rows=None):
    """Read trips.csv (Week XVI format, or the Week XV format). Lines whose origin starts
    with '#' are skipped. Returns trip dicts: src, dst, evidence, observed, departure, note."""
    out = []
    with open(path, encoding="utf-8") as f:
        rd = csv.DictReader(f)
        new = "origin" in (rd.fieldnames or [])
        for n, r in enumerate(rd, start=2):
            o = (r.get("origin") if new else r.get("from")) or ""
            if not o.strip() or o.strip().startswith("#"):
                continue
            try:
                d = r["destination"] if new else r["to"]
                weather = normalize(r["weather"], WEATHER)
                if new:
                    ev = {"weather": weather, **cal.evidence(r["departure"])}
                    minutes = float(r["minutes"])
                else:
                    ev = {"weather": weather, "time": normalize(r["time"], TIME)}
                    minutes = float(r["observed_min"])
                if minutes <= 0:
                    raise ValueError("minutes must be > 0")
                src, dst = resolve_point(g, rows, o), resolve_point(g, rows, d)
                if src == dst:
                    raise ValueError("origin and destination are the same road node")
                level = parse_level(r.get("congestion"))
            except (ValueError, KeyError) as err:
                raise ValueError(f"{path} line {n}: {err}") from None
            out.append(dict(src=src, dst=dst, origin=o.strip(), destination=d.strip(), evidence=ev, level=level,
                            observed=minutes, departure=(r.get("departure") or "").strip(), note=r.get("note", "")))
    return out


def parse_level(v):
    """'low'/'medium'/'high' or the map colours 'green'/'orange'/'red' -> level; '' -> None."""
    v = (v or "").strip().lower()
    if not v:
        return None
    v = {"green": "low", "yellow": "medium", "orange": "medium", "red": "high", "dark red": "high"}.get(v, v)
    if v not in LEVEL:
        raise ValueError(f"congestion {v!r}: use low | medium | high (or green | orange | red)")
    return v


def write_trips(path, trips):
    """Write trips in the Week XVI format (plus the congestion column if any trip has it)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    lvl = any(t.get("level") for t in trips)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FIELDS + (OPTIONAL if lvl else []))
        for t in trips:
            w.writerow([t["origin"], t["destination"], t["departure"], t["evidence"]["weather"],
                        round(t["observed"], 2), t.get("note", "")] + ([t.get("level") or ""] if lvl else []))


class LevelTimes:
    """Fastest-route times of trips with every road at one congestion level (low / medium /
    high) under road-class sensitivities k. Routes are cached per (src, dst, level)."""

    def __init__(self, g, k=None):
        self.g, self.k = g, dict(k or ROAD_CLASS_K)
        self.graphs = {l: apply_conditions(g, k=self.k, by_class=True, dist={x: float(x == l) for x in LEVEL})
                       for l in LEVEL}
        self._routes = {}

    def route(self, src, dst, level):
        """(path, minutes) at `level`."""
        key = (src, dst, level)
        if key not in self._routes:
            p, c, _ = astar(self.graphs[level], src, dst)
            if p is None:
                raise ValueError(f"no route {src} -> {dst}")
            self._routes[key] = (p, c)
        return self._routes[key]

    def times(self, trip):
        """{level: minutes} for one trip."""
        return {l: self.route(trip["src"], trip["dst"], l)[1] for l in LEVEL}

    def edges(self, path, level):
        """The edges (dicts of the level graph) along a path."""
        gl = self.graphs[level]
        return [min((e for e in gl.adj[a] if e["dst"] == b), key=lambda e: e["time_min"]) for a, b in zip(path, path[1:])]

    def attach(self, trips):
        """Return copies of trips with 'times' = {level: minutes} filled in."""
        return [dict(t, times=self.times(t)) for t in trips]


def edge_time(g, e, level, k):
    """Minutes of one edge at a congestion level with sensitivity k (rounded like graph.py)."""
    c = edge_congestion(e["base_congestion"], level, k)
    return g.round_time(Graph.travel_time_min(e["distance_km"], e["speed_kmh"], c) + Graph.signal_delay_min(e["signals"], c))


def errors(pred, obs):
    """RMSE, MAE and mean bias (pred - obs) in minutes, plus MAPE in %."""
    d = [p - o for p, o in zip(pred, obs)]
    n = len(d)
    return dict(rmse=math.sqrt(sum(x * x for x in d) / n), mae=sum(map(abs, d)) / n, bias=sum(d) / n,
                mape=100 * sum(abs(x) / o for x, o in zip(d, obs)) / n, n=n)


# ----------------------------- SYNTHETIC trips -----------------------------
def synthetic_weather(month, rng):
    """SYNTHETIC climate for the generator only: snow possible Oct-Apr, rain Jun-Aug."""
    if month in (11, 12, 1, 2, 3):
        return rng.choices(WEATHER, [0.75, 0.25, 0.0])[0]
    if month in (6, 7, 8):
        return rng.choices(WEATHER, [0.70, 0.0, 0.30])[0]
    return rng.choices(WEATHER, [0.80, 0.10, 0.10])[0]


def od_points(g, rows, max_snap_m=300):
    """Places usable as synthetic trip ends: snapped within max_snap_m, one per node."""
    seen, out = set(), []
    for r in rows:
        if r["snap_m"] <= max_snap_m and r["node_id"] in g.nodes and r["node_id"] not in seen:
            seen.add(r["node_id"])
            out.append(r)
    return out


def make_synthetic(g, rows, n, truth, true_k=None, noise=0.10, seed=16, year=2026, mode="sampled", lt=None,
                   with_level=False):
    """SYNTHETIC trips for testing the method only - NOT measurements.
    OD = two random places 1.5-15 km apart; departure uniform over `year`, 06:00-22:00;
    weather from synthetic_weather(); then
      mode='sampled'   : demand and congestion level drawn from `truth` (a CalendarBN), observed =
                         t(level) * exp(N(0, noise))  (each trip meets a random congestion level);
      mode='expected'  : observed = E[t] under `truth` * exp(N(0, noise))  (Week XV style, idealised).
    Trips carry 'times' under true_k (= the true world). with_level=True (mode 'sampled') also
    records the congestion level the trip met, as the optional trips.csv column would."""
    rng = random.Random(seed)
    pts = od_points(g, rows)
    lt = lt or LevelTimes(g, true_k)
    trips = []
    while len(trips) < n:
        a, b = rng.sample(pts, 2)
        km = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        if not 1.5 <= km <= 15:
            continue
        day = dt.date(year, 1, 1) + dt.timedelta(rng.randrange(365))
        when = dt.datetime(year, day.month, day.day, rng.randrange(6, 22), rng.randrange(60))
        ev = {"weather": synthetic_weather(day.month, rng), **cal.evidence(when)}
        t = dict(src=a["node_id"], dst=b["node_id"], origin=a["id"], destination=b["id"], evidence=ev,
                 departure=when.strftime("%Y-%m-%d %H:%M"), note="SYNTHETIC")
        t["times"] = lt.times(t)
        if mode == "sampled":
            pr = truth.cpd_demand[(ev["time"], ev["day"], ev["school"])]
            r = rng.choices(BN.DEMAND, pr)[0]
            c = rng.choices(LEVEL, truth.cpd_cong[(r, ev["weather"])])[0]
            base = t["times"][c]
            if with_level:
                t["level"] = c
        else:
            base = BN.predict_minutes(truth, t)
        t["observed"] = round(base * math.exp(rng.gauss(0, noise)), 2)
        trips.append(t)
    return trips


def synthetic_truth(world="calendar"):
    """The hidden 'true' CPDs of a SYNTHETIC world (documented, chosen to differ from the prior):
    'calendar' : calendar effects stronger / different from the assumed prior -
                 workday-term mornings worse, school-break mornings and weekend evenings lighter,
                 snow worse at low demand;
    'no_calendar' (control): day type and school term have NO effect (every calendar state uses
                 the workday-term rows) - the Week XIII structure is then correct."""
    t = BN.CalendarBN(source="SYNTHETIC truth")
    if world == "calendar":
        t.cpd_demand[("morning_peak", "workday", "term")] = [0.03, 0.62, 0.35]
        t.cpd_demand[("morning_peak", "workday", "break")] = [0.50, 0.45, 0.05]
        t.cpd_demand[("evening_peak", "weekend_holiday", "term")] = [0.55, 0.35, 0.10]
        t.cpd_demand[("evening_peak", "weekend_holiday", "break")] = [0.60, 0.32, 0.08]
        t.cpd_cong[("low", "snow")] = [0.15, 0.45, 0.40]
    elif world == "no_calendar":
        for (tm, d, s) in list(t.cpd_demand):
            t.cpd_demand[(tm, d, s)] = list(t.cpd_demand[(tm, "workday", "term")])
    else:
        raise ValueError(world)
    return t


# ---------------- SYNTHETIC worlds that are NOT the Week XVI network ----------------
# Week XVI follow-up: make_synthetic() draws congestion from a CalendarBN, i.e. from the same
# structure the network has - an evaluation on such data is circular. The worlds below are
# generated WITHOUT any Bayesian network: a continuous congestion intensity x (0 = 'low',
# 1 = 'medium', 2 = 'high' everywhere) and travel time interpolated log-linearly between the
# three level times, t(x). Every number here is an ASSUMPTION used to build test data only.
CENTRE = (47.9188, 106.9176)  # Sukhbaatar Square (OSM r15638347)
INDEPENDENT_WORLDS = ("hidden_var", "smooth_form")


def time_at(times, x):
    """Minutes at continuous intensity x in [0, 2]: log-linear between low / medium / high."""
    x = min(2.0, max(0.0, x))
    a, b, f = ("low", "medium", x) if x <= 1 else ("medium", "high", x - 1)
    return math.exp((1 - f) * math.log(times[a]) + f * math.log(times[b]))


def world_intensity(world, trip, when, near_centre, z):
    """SYNTHETIC congestion intensity x for one trip; z ~ N(0, 1) is the trip's own luck.
    hidden_var : calendar + weather effects PLUS three causes the network does not have:
                 a trip end within 2.5 km of the centre (+0.7), the heating / smog season
                 Nov-Feb (+0.3) and Friday evening (+0.4); additive, x = mean + 0.35 z.
    smooth_form: no hidden cause, but a different functional form: demand is a smooth
                 function of the clock (peaks at 08:24 and 18:12, widths 0.9 h / 1.3 h, so
                 the 07:30 / 10:00 / 17:00 / 20:30 bucket edges cut through them), scaled by
                 day type and school; x = 2 * logistic(4 (demand + weather - 0.55) + 0.5 z)."""
    ev = trip["evidence"]
    work, term = ev["day"] == "workday", ev["school"] == "term"
    snow, rain = ev["weather"] == "snow", ev["weather"] == "rain"
    if world == "hidden_var":
        peak = ev["time"] != "off_peak"
        x = 0.35 + (0.6 if peak and work else 0.2 if peak else 0.0)
        x -= 0.25 if (ev["time"] == "morning_peak" and not term) else 0.0
        x += 0.4 * snow + 0.2 * rain
        x += 0.7 * near_centre + 0.3 * (when.month in (11, 12, 1, 2))
        x += 0.4 * (when.weekday() == 4 and ev["time"] == "evening_peak")
        return x + 0.35 * z
    if world == "smooth_form":
        h = when.hour + when.minute / 60
        wm = (1.0 if term else 0.6) if work else 0.25
        we = 1.0 if work else 0.55
        demand = 0.15 + 0.85 * wm * math.exp(-((h - 8.4) / 0.9) ** 2) + 0.75 * we * math.exp(-((h - 18.2) / 1.3) ** 2)
        s = 4 * (demand + 0.25 * snow + 0.12 * rain - 0.55) + 0.5 * z
        return 2 / (1 + math.exp(-s))
    raise ValueError(world)


def make_synthetic_world(g, rows, n, world, noise=0.10, seed=16, year=2026, lt=None, oracle_draws=200):
    """SYNTHETIC trips from an independent world (INDEPENDENT_WORLDS) - NOT measurements.
    The OD pairs, departures and weather are drawn as in make_synthetic(); then x from
    world_intensity() and observed = t(x) * exp(N(0, noise)). Each trip also gets 'oracle' =
    E[observed | everything the generator knows except the trip's luck] (Monte Carlo), the
    best prediction any model could make; trips carry the generator inputs in 'hidden'."""
    rng = random.Random(seed)
    mc = random.Random(seed + 7)
    zs = [mc.gauss(0, 1) for _ in range(oracle_draws)]
    pts = od_points(g, rows)
    lt = lt or LevelTimes(g)
    trips = []
    while len(trips) < n:
        a, b = rng.sample(pts, 2)
        km = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        if not 1.5 <= km <= 15:
            continue
        day = dt.date(year, 1, 1) + dt.timedelta(rng.randrange(365))
        when = dt.datetime(year, day.month, day.day, rng.randrange(6, 22), rng.randrange(60))
        ev = {"weather": synthetic_weather(day.month, rng), **cal.evidence(when)}
        t = dict(src=a["node_id"], dst=b["node_id"], origin=a["id"], destination=b["id"], evidence=ev,
                 departure=when.strftime("%Y-%m-%d %H:%M"), note=f"SYNTHETIC world {world}")
        t["times"] = lt.times(t)
        near = min(haversine_km(p["lat"], p["lon"], *CENTRE) for p in (a, b)) <= 2.5
        x = world_intensity(world, t, when, near, rng.gauss(0, 1))
        t["observed"] = round(time_at(t["times"], x) * math.exp(rng.gauss(0, noise)), 2)
        lognorm = math.exp(noise * noise / 2)
        t["oracle"] = lognorm * sum(time_at(t["times"], world_intensity(world, t, when, near, z)) for z in zs) / len(zs)
        t["hidden"] = dict(near_centre=near, month=when.month, weekday=when.weekday(), x=round(min(2, max(0, x)), 3))
        trips.append(t)
    return trips
