"""compare_google.py - compare the model's travel times with Google Maps estimates.

Google Maps' numbers are written down BY HAND (Directions -> "Depart at" a date and time ->
the "typically X-Y min" range). Nothing is downloaded from Google: its terms forbid scraping,
and its API terms limit storing results. A Google estimate is itself a prediction (from real
phone GPS data), not a measurement: agreement is encouraging, not proof.

    python3 compare_google.py google_compare.csv               # table + summary
    python3 compare_google.py google_compare.csv --out results/google_compare_result.csv

google_compare.csv columns:
    origin, destination, depart (YYYY-MM-DD HH:MM), weather, google_min, google_max, note
Leave google_min / google_max empty until you have looked them up: such rows show the
model's minutes only. Lines starting with '#' are ignored.

Model settings: Week XVI network (assumed CPDs), road-class k, expected street times E[t]
(the same as the 3D view's "Bayes" mode). Use weather 'clear' unless the day you compare
really had snow or rain: Google does not know a future day's weather.
"""
import argparse
import csv
import datetime as dt
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import calendar_ub as cal  # noqa: E402
import places as PL  # noqa: E402
import traffic_bn as BN  # noqa: E402
from graph import Graph  # noqa: E402
from search import astar  # noqa: E402
from traffic import WEATHER, apply_conditions, normalize  # noqa: E402

FIELDS = ["origin", "destination", "depart", "weather", "google_min", "google_max", "note"]
OUT_FIELDS = FIELDS + ["model_min", "model_km", "p_high", "time", "day", "school",
                       "google_mid", "gap_min", "gap_pct", "inside_range",
                       "published_min", "published_gap_min", "published_gap_pct", "published_inside"]


def read_rows(path):
    with open(path, encoding="utf-8") as f:
        lines = [ln for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    return list(csv.DictReader(lines))


def _num(x):
    x = (x or "").strip().replace(",", ".")
    return float(x) if x else None


def place_node(g, places, text):
    """Node id, place id or place name -> node id (names: the clear match, else fail)."""
    t = text.strip()
    if t in g.nodes:
        return t
    for r in places:
        if r["id"] == t:
            return r["node_id"]
    import log_trip as LT
    return LT.confident_place(places, t)["node_id"]


class Model:
    """Loads the graph once and answers one route at a time."""

    def __init__(self, data="data_ub_full", published=False):
        self.g = Graph().load(f"{data}/nodes.csv", f"{data}/edges.csv")
        self.places = PL.load(data)
        self.bn = BN.CalendarBN()
        self._cache = {}
        self.published = None
        if published:  # the model calibrated to published UB speeds (ub_published.py)
            import ub_published as UP
            self.UP, self.pub_params = UP, UP.load_params()
            self.streets = UP.Streets(self.g, self.places)
            self.published = {}

    def route_published(self, origin, destination, depart, weather):
        key = (depart.strip(), weather or "clear")
        if key not in self.published:
            self.published[key] = self.UP.apply_published(self.g, depart.strip(), weather or "clear",
                                                          self.pub_params, streets=self.streets)[0]
        gp = self.published[key]
        s, t = place_node(self.g, self.places, origin), place_node(self.g, self.places, destination)
        path, minutes, _ = astar(gp, s, t)
        return round(minutes, 1)

    def route(self, origin, destination, depart, weather):
        when = dt.datetime.fromisoformat(depart.strip())
        ev = cal.evidence(when)
        w = normalize(weather or "clear", WEATHER)
        key = (w, ev["time"], ev["day"], ev["school"])
        if key not in self._cache:
            p = self.bn.congestion_dist(w, ev["time"], ev["day"], ev["school"])
            self._cache[key] = (p, apply_conditions(self.g, by_class=True, dist=p, expected="time"))
        p, gexp = self._cache[key]
        s, t = place_node(self.g, self.places, origin), place_node(self.g, self.places, destination)
        path, minutes, _ = astar(gexp, s, t)
        if path is None:
            raise ValueError(f"no route {origin} -> {destination}")
        km = sum(min((e for e in gexp.adj[a] if e["dst"] == b), key=lambda e: e["time_min"])["distance_km"]
                 for a, b in zip(path, path[1:]))
        return {"model_min": round(minutes, 1), "model_km": round(km, 1), "p_high": round(p["high"], 2), **ev}


def compare(rows, model):
    out = []
    for r in rows:
        res = {k: (r.get(k) or "").strip() for k in FIELDS}
        res.update(model.route(r["origin"], r["destination"], r["depart"], r.get("weather")))
        if getattr(model, "published", None) is not None:
            res["published_min"] = model.route_published(r["origin"], r["destination"], r["depart"], r.get("weather"))
        lo, hi = _num(r.get("google_min")), _num(r.get("google_max"))
        if lo is not None and hi is None:
            hi = lo
        if lo is not None:
            if hi < lo:
                lo, hi = hi, lo
            mid = (lo + hi) / 2
            gap = res["model_min"] - mid
            res.update(google_mid=round(mid, 1), gap_min=round(gap, 1), gap_pct=round(100 * gap / mid, 1),
                       inside_range="yes" if lo <= res["model_min"] <= hi else "no")
            if res.get("published_min") not in (None, ""):
                pg = res["published_min"] - mid
                res.update(published_gap_min=round(pg, 1), published_gap_pct=round(100 * pg / mid, 1),
                           published_inside="yes" if lo <= res["published_min"] <= hi else "no")
        else:
            res.update(google_mid="", gap_min="", gap_pct="", inside_range="")
        out.append(res)
    return out


def summary(results):
    """Numbers for the slide; None when no Google numbers are filled in yet."""
    done = [r for r in results if r["gap_min"] != ""]
    if not done:
        return None
    gaps = [r["gap_min"] for r in done]
    pcts = [r["gap_pct"] for r in done]

    def group(pred):
        sel = [r["gap_pct"] for r in done if pred(r)]
        return (round(statistics.mean(sel), 1), len(sel)) if sel else (None, 0)

    return {
        "n": len(done),
        "inside": sum(r["inside_range"] == "yes" for r in done),
        "mean_gap_min": round(statistics.mean(gaps), 1),
        "mean_abs_gap_min": round(statistics.mean(abs(x) for x in gaps), 1),
        "mean_gap_pct": round(statistics.mean(pcts), 1),
        "mean_abs_gap_pct": round(statistics.mean(abs(x) for x in pcts), 1),
        "peak_gap_pct": group(lambda r: r["time"] != "off_peak"),
        "offpeak_gap_pct": group(lambda r: r["time"] == "off_peak"),
        "workday_gap_pct": group(lambda r: r["day"] == "workday"),
        "weekend_gap_pct": group(lambda r: r["day"] != "workday"),
    }


def report(results, file=None):
    file = file or sys.stdout
    pub = any(r.get("published_min") not in (None, "") for r in results)
    print(f"{'route':48} {'depart':16} {'model':>7}" + (f" {'publ.':>7}" if pub else "")
          + f" {'google':>11} {'gap':>8}" + (f" {'p.gap':>8}" if pub else ""), file=file)
    for r in results:
        g = f"{r['google_min']}-{r['google_max']}" if r["google_min"] else "(empty)"
        gap = f"{r['gap_min']:+.1f}" if r["gap_min"] != "" else ""
        pgap = f"{r['published_gap_min']:+.1f}" if r.get("published_gap_min") not in (None, "") else ""
        route = f"{r['origin']} -> {r['destination']}"[:48]
        print(f"{route:48} {r['depart']:16} {r['model_min']:>6.1f}m" + (f" {r['published_min']:>6.1f}m" if pub else "")
              + f" {g:>11} {gap:>8}" + (f" {pgap:>8}" if pub else ""), file=file)
    if pub:
        done = [r for r in results if r.get("published_gap_min") not in (None, "")]
        if done:
            print(f"\nPublished-calibrated model: inside Google's range {sum(r['published_inside'] == 'yes' for r in done)}"
                  f" / {len(done)}, mean |gap| {statistics.mean(abs(r['published_gap_pct']) for r in done):.1f}%", file=file)
    s = summary(results)
    if s is None:
        print("\nNo Google numbers yet: fill google_min / google_max, then run again.", file=file)
        return
    print(f"\n{s['n']} route(s) compared")
    print(f"  model inside Google's range : {s['inside']} / {s['n']}", file=file)
    print(f"  mean gap (model - Google mid): {s['mean_gap_min']:+.1f} min ({s['mean_gap_pct']:+.1f}%)"
          "   + = model slower, - = model faster", file=file)
    print(f"  mean absolute gap           : {s['mean_abs_gap_min']:.1f} min ({s['mean_abs_gap_pct']:.1f}%)", file=file)
    for name, key in (("peak", "peak_gap_pct"), ("off-peak", "offpeak_gap_pct"),
                      ("workday", "workday_gap_pct"), ("weekend/holiday", "weekend_gap_pct")):
        v, n = s[key]
        if n:
            print(f"  mean gap, {name:16}: {v:+.1f}% ({n} rows)", file=file)
    print("\nGoogle's numbers are its own prediction, not a measurement. The model's tables are"
          " ASSUMED (no measured trips).", file=file)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", help="google_compare.csv")
    ap.add_argument("--data", default="data_ub_full")
    ap.add_argument("--out", help="write the result table as CSV")
    ap.add_argument("--published", action="store_true",
                    help="also the model calibrated to published UB speeds (run ub_published.py first)")
    a = ap.parse_args(argv)
    results = compare(read_rows(a.file), Model(a.data, published=a.published))
    report(results)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=OUT_FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(results)
        print(f"\nsaved {a.out}")


if __name__ == "__main__":
    main()
