"""calibrate.py - Week XV: fit the road-class sensitivities k from measured trips.

The Bayesian network gives P(congestion | weather, time); the road-class model
says how strongly each class of road reacts (ROAD_CLASS_K in traffic.py, so far
an assumption). Given a few REAL trips with measured travel times, this script
finds the k values that predict those times best (grid search, RMSE).

Trip file (CSV, one measured trip per row):
    from,to,weather,time,observed_min[,note]
    N01,N15,snow,morning_peak,33.5,phone stopwatch 2026-12-02 08:10
weather: clear|snow|rain   time: off_peak|morning_peak|evening_peak (or "morning peak")
The prediction for a trip is the fastest route time on the conditioned graph
(drivers are assumed to take a good route).

    python3 calibrate.py trips.csv              # fit k on your measured trips
    python3 calibrate.py trips.csv --save results/calibration.json
    python3 calibrate.py --demo                 # SYNTHETIC check: can it recover known k,
                                                # and how many trips are needed?
    python3 app.py ... --k-file results/calibration.json   # use the fitted k

Week XVI (new format and the calendar network, see trips.py / trips_template.csv):
    python3 calibrate.py trips.csv --data data_osm --save results/calibration.json
        reads origin,destination,departure,weather,minutes[,note][,congestion]; learns the
        CPDs of the calendar network (EM, Dirichlet prior), fits k (fast grid search on fixed
        routes, re-routing until stable) only with >= 480 trips or --fit-k yes, reports
        5-fold cross-validated RMSE / MAE against
        the baselines, saves k + CPDs (app.py --k-file FILE --cpd FILE).
    python3 calibrate.py --demo16 --data data_osm
        SYNTHETIC k-recovery study on the real OSM graph for 60 / 120 / 240 / 480 trips.

Standard library only, offline.
"""
import argparse
import csv
import itertools
import json
import math
import os
import random
import statistics

from graph import Graph
from search import astar
from traffic import ROAD_CLASS_K, TIME, WEATHER, apply_conditions, normalize

GRID = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5]
CLASSES = ["local", "main", "arterial"]


def read_trips(path):
    """Week XV trips file (from,to,weather,time,observed_min[,note]) -> trip dicts."""
    trips = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            trips.append(dict(src=r["from"].strip(), dst=r["to"].strip(),
                              weather=normalize(r["weather"], WEATHER), time=normalize(r["time"], TIME),
                              observed=float(r["observed_min"]), note=r.get("note", "")))
    return trips


def write_trips(path, trips):
    """Write trips in the Week XV format."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["from", "to", "weather", "time", "observed_min", "note"])
        for t in trips:
            w.writerow([t["src"], t["dst"], t["weather"], t["time"], t["observed"], t["note"]])


def predict(g, trips, k, cache=None):
    """Fastest-route time for every trip under the road-class model with sensitivities k."""
    cache = {} if cache is None else cache
    out = []
    for t in trips:
        key = (tuple(k[c] for c in CLASSES), t["weather"], t["time"])
        if key not in cache:
            cache[key] = apply_conditions(g, t["weather"], t["time"], k=k)
        out.append(astar(cache[key], t["src"], t["dst"])[1])
    return out


def errors(pred, trips):
    """RMSE, MAE and bias (minutes) of predictions against the trips' observed times."""
    d = [p - t["observed"] for p, t in zip(pred, trips)]
    return dict(rmse=math.sqrt(sum(x * x for x in d) / len(d)), mae=sum(abs(x) for x in d) / len(d),
                bias=sum(d) / len(d))


def fit(g, trips, grid=GRID):
    """Grid search over k_local x k_main x k_arterial (10^3 = 1000 candidates)."""
    for t in trips:
        if t["src"] not in g.nodes or t["dst"] not in g.nodes:
            raise ValueError(f"unknown node in trip {t['src']} -> {t['dst']}")
    cache, best = {}, None
    for kl, km, ka in itertools.product(grid, repeat=3):
        k = {"local": kl, "main": km, "arterial": ka}
        e = errors(predict(g, trips, k, cache), trips)
        if best is None or e["rmse"] < best[1]["rmse"] - 1e-12:
            best = (k, e)
        cache.clear()  # graphs of one k are not reused by the next k
    return best


def report(g, trips):
    """Fit + compare with: Week XIII uniform model (k = 1) and Week XIV guess."""
    k, e = fit(g, trips)
    rows = [("fitted", k, e)]
    for name, kk in [("uniform (XIII)", {c: 1.0 for c in CLASSES}), ("guess (XIV)", dict(ROAD_CLASS_K))]:
        rows.append((name, kk, errors(predict(g, trips, kk), trips)))
    return rows


def make_synthetic_trips(g, true_k, n=60, noise=0.05, seed=15):
    """SYNTHETIC trips for testing the calibration only: the 'observed' time is
    the model time under true_k times (1 + N(0, noise)). Not real data."""
    rng = random.Random(seed)
    ids = list(g.nodes)
    trips = []
    while len(trips) < n:
        s, d = rng.sample(ids, 2)
        w, tm = rng.choice(WEATHER), rng.choice(TIME)
        trips.append(dict(src=s, dst=d, weather=w, time=tm, observed=0.0, note="SYNTHETIC"))
    for t, p in zip(trips, predict(g, trips, true_k)):
        t["observed"] = round(p * (1 + rng.gauss(0, noise)), 2)
    return trips


TRUE_K = {"local": 1.75, "main": 1.0, "arterial": 0.5}   # used only to make synthetic trips


def recovery_study(g, sizes=(30, 60, 120, 240), seeds=(1, 2, 3), noise=0.05):
    """SYNTHETIC: fit k on trips generated from TRUE_K with `noise` relative error;
    report how close the fitted k is, per number of trips (mean over seeds)."""
    rows = []
    for n in sizes:
        errs, exact = [], 0
        for sd in seeds:
            k, _ = fit(g, make_synthetic_trips(g, TRUE_K, n=n, noise=noise, seed=sd))
            errs.append({c: abs(k[c] - TRUE_K[c]) for c in CLASSES})
            exact += all(k[c] == TRUE_K[c] for c in CLASSES)
        rows.append(dict(trips=n, noise_pct=round(100 * noise), runs=len(seeds), exact_recoveries=exact,
                         **{f"mean_abs_err_{c}": round(sum(e[c] for e in errs) / len(errs), 3) for c in CLASSES}))
    return rows


# ============================ Week XVI ============================
K_FIT_MIN_TRIPS = 480  # below this, fitting k hurt held-out accuracy in the SYNTHETIC study (E4)
import places as PL  # noqa: E402
import traffic_bn as BN  # noqa: E402
import trips as TR  # noqa: E402
from traffic import road_class  # noqa: E402


def _class_sums(lt, trips, models_p, grid):
    """For every trip, S[class][grid index] = sum_level P(level) * (minutes of the trip's
    route edges of that class at that level, if k_class = grid value). Routes are the
    level-fastest routes under lt.k (held fixed)."""
    out = []
    for t, p in zip(trips, models_p):
        s = {c: [0.0] * len(grid) for c in CLASSES}
        for lvl in TR.LEVEL:
            path, _ = lt.route(t["src"], t["dst"], lvl)
            for e in lt.edges(path, lvl):
                c = road_class(e["speed_kmh"], e.get("highway"))
                for i, v in enumerate(grid):
                    s[c][i] += p[lvl] * TR.edge_time(lt.g, e, lvl, v)
        out.append(s)
    return out


def fit_k_fast(g, trips, model, grid=GRID, start=None, rounds=5):
    """Fit k_local, k_main, k_arterial (grid^3 candidates) by RMSE of
    E[minutes] = sum_l P(l | evidence) t_l(k). Routes are held fixed while the grid is
    searched, then recomputed with the best k; repeat until k no longer changes.
    Returns (k, errors, info)."""
    k = dict(start or ROAD_CLASS_K)
    obs = [t["observed"] for t in trips]
    probs = [model.congestion_dist(**t["evidence"]) for t in trips]
    for rnd in range(1, rounds + 1):
        lt = TR.LevelTimes(g, k)
        S = _class_sums(lt, trips, probs, grid)
        best = None
        for il, im, ia in itertools.product(range(len(grid)), repeat=3):
            sse = 0.0
            for s, y in zip(S, obs):
                d = s["local"][il] + s["main"][im] + s["arterial"][ia] - y
                sse += d * d
            if best is None or sse < best[0] - 1e-12:
                best = (sse, {"local": grid[il], "main": grid[im], "arterial": grid[ia]})
        if best[1] == k:
            break
        k = best[1]
    lt = TR.LevelTimes(g, k)
    pred = [BN.predict_minutes(model, dict(t, times=lt.times(t))) for t in trips]
    return k, TR.errors(pred, obs), {"rounds": rnd}


def calibrate16(g, trips, alpha=10.0, rounds=2, fit_k=True, grid=GRID):
    """Full Week XVI calibration: alternate (fit k with the current network) and
    (learn the calendar-network CPDs by EM with that k). Trips need departure times.
    Returns (k, CalendarBN, info)."""
    bn, k, info = BN.CalendarBN(), dict(ROAD_CLASS_K), {}
    for _ in range(rounds):
        if fit_k:
            k, _, info["k_fit"] = fit_k_fast(g, trips, bn, grid=grid, start=k)
        data = TR.LevelTimes(g, k).attach(trips)
        bn, info["em"] = BN.learn(data, alpha=alpha)
    return k, bn, info


def model_zoo(g, train, alpha=10.0, fit_k=True):
    """The compared models, trained on `train`: name -> (model, k)."""
    lt = TR.LevelTimes(g)
    data = lt.attach(train)
    zoo = {"no network (base congestion)": (BN.NoNetwork(), dict(ROAD_CLASS_K)),
           "Week XIII network, assumed CPD": (BN.WeatherTimeBN(), dict(ROAD_CLASS_K)),
           "Week XIII network, learned": (BN.learn_weather_time(data, alpha=alpha)[0], dict(ROAD_CLASS_K)),
           "Week XVI network, assumed CPD": (BN.CalendarBN(), dict(ROAD_CLASS_K)),
           "Week XVI network, learned": (BN.learn(data, alpha=alpha)[0], dict(ROAD_CLASS_K))}
    if fit_k:
        k, bn, _ = calibrate16(g, train, alpha=alpha)
        zoo["Week XVI network, learned + k fitted"] = (bn, k)
    return zoo


def cross_validate(g, trips, folds=5, seed=16, alpha=10.0, fit_k=True, truth=None, details=False):
    """k-fold cross-validation (trips shuffled with `seed`). Every model is trained on
    the other folds and predicts the held-out fold. Returns {model: errors} over all
    held-out predictions, plus the same for two subsets (workday / weekend-holiday trips).
    `truth` (SYNTHETIC studies only) adds the true model as the best achievable bound.
    details=True also returns the per-trip predictions and observations."""
    idx = list(range(len(trips)))
    random.Random(seed).shuffle(idx)
    pred, obs, subset = {}, [], []
    for f in range(folds):
        test = [trips[i] for i in idx[f::folds]]
        train = [trips[i] for i in idx if i not in set(idx[f::folds])]
        zoo = model_zoo(g, train, alpha, fit_k)
        if truth is not None:
            zoo["SYNTHETIC truth (best possible)"] = (truth[0], truth[1])
        cache = {}
        for name, (m, k) in zoo.items():
            key = tuple(sorted(k.items()))
            if key not in cache:
                cache[key] = TR.LevelTimes(g, k).attach(test)
            pred.setdefault(name, []).extend(BN.predict_minutes(m, t) for t in cache[key])
        obs.extend(t["observed"] for t in test)
        subset.extend(t["evidence"].get("day", "?") for t in test)
    out = {}
    for name, p in pred.items():
        row = TR.errors(p, obs)
        for d in BN.DAY:
            sel = [i for i, s in enumerate(subset) if s == d]
            if sel:
                row[f"rmse_{d}"] = TR.errors([p[i] for i in sel], [obs[i] for i in sel])["rmse"]
        out[name] = row
    return (out, pred, obs) if details else out


def bootstrap_rmse_diff(pred_a, pred_b, obs, n=2000, seed=16):
    """Paired bootstrap of RMSE(a) - RMSE(b) over trips: (mean difference, 2.5%, 97.5%).
    A 95% interval that excludes 0 means the difference is unlikely to be sampling luck."""
    rng = random.Random(seed)
    m = len(obs)
    sa = [(p - y) ** 2 for p, y in zip(pred_a, obs)]
    sb = [(p - y) ** 2 for p, y in zip(pred_b, obs)]
    diffs = []
    for _ in range(n):
        idx = [rng.randrange(m) for _ in range(m)]
        diffs.append(math.sqrt(sum(sa[i] for i in idx) / m) - math.sqrt(sum(sb[i] for i in idx) / m))
    diffs.sort()
    full = math.sqrt(sum(sa) / m) - math.sqrt(sum(sb) / m)
    return full, diffs[int(0.025 * n)], diffs[int(0.975 * n) - 1]


def k_recovery16(g, rows, sizes=(60, 120, 240, 480), seeds=(1, 2, 3), noise=0.10, mode="sampled", true_k=None):
    """SYNTHETIC: how close fit_k_fast gets to the true k on the real OSM graph, per number
    of trips. The network is known (= the assumed prior, so only k is unknown)."""
    true_k = dict(true_k or TRUE_K)
    truth = BN.CalendarBN()
    lt = TR.LevelTimes(g, true_k)
    res = []
    for n in sizes:
        errs, exact = [], 0
        for sd in seeds:
            tr = TR.make_synthetic(g, rows, n, truth, true_k, noise=noise, seed=1000 * n + sd, mode=mode, lt=lt)
            k, _, _ = fit_k_fast(g, tr, truth)
            errs.append({c: abs(k[c] - true_k[c]) for c in CLASSES})
            exact += all(k[c] == true_k[c] for c in CLASSES)
        res.append(dict(trips=n, mode=mode, noise_pct=round(100 * noise), runs=len(seeds), exact_recoveries=exact,
                        **{f"mean_abs_err_{c}": round(statistics.mean(e[c] for e in errs), 3) for c in CLASSES}))
    return res


def print_cv(res):
    """Print a cross-validation table."""
    print(f"{'model':40}{'RMSE':>7}{'MAE':>7}{'bias':>7}{'MAPE%':>7}{'RMSE wd':>9}{'RMSE we':>9}   (minutes, held-out)")
    for name, e in res.items():
        print(f"{name:40}{e['rmse']:7.2f}{e['mae']:7.2f}{e['bias']:+7.2f}{e['mape']:7.1f}"
              f"{e.get('rmse_workday', float('nan')):9.2f}{e.get('rmse_weekend_holiday', float('nan')):9.2f}")


def main16(a):
    """calibrate.py with a Week XVI trips file or --demo16."""
    g = Graph().load(f"{a.data}/nodes.csv", f"{a.data}/edges.csv")
    rows = PL.load(a.data)
    if a.demo16:
        print(f"SYNTHETIC k-recovery on {a.data} ({len(g.nodes)} nodes), true k = {TRUE_K} - NOT real data")
        out = []
        for mode, noise in (("expected", 0.05), ("sampled", 0.10)):
            out += k_recovery16(g, rows, mode=mode, noise=noise)
        for r in out:
            print(f"  {r['mode']:9} noise {r['noise_pct']:2}%  {r['trips']:4} trips: exact {r['exact_recoveries']}/{r['runs']}  "
                  f"|err| local {r['mean_abs_err_local']:.2f}  main {r['mean_abs_err_main']:.2f}  arterial {r['mean_abs_err_arterial']:.2f}")
        os.makedirs("results", exist_ok=True)
        with open("results/week16_k_recovery.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(out[0]))
            w.writeheader()
            w.writerows(out)
        return out
    trips = TR.read_trips(a.trips, g, rows)
    synthetic = all("SYNTHETIC" in (t.get("note") or "").upper() for t in trips)
    full = all(len(t["evidence"]) == 4 for t in trips)
    print(f"{len(trips)} trips from {a.trips}" + (" (ALL marked SYNTHETIC - results are not real accuracy)" if synthetic else ""))
    if not full:
        print("Some trips have no departure time (Week XV format): fitting k only, with the Week XIII network.")
        k, e, _ = fit_k_fast(g, trips, BN.WeatherTimeBN())
        print(f"fitted k = {k}, in-sample RMSE {e['rmse']:.2f} min, MAE {e['mae']:.2f} min")
        bn = None
    else:
        fit_k = a.fit_k == "yes" or (a.fit_k == "auto" and len(trips) >= K_FIT_MIN_TRIPS)
        if not fit_k:
            print(f"k is NOT fitted ({len(trips)} trips < {K_FIT_MIN_TRIPS}, or --fit-k no): in the SYNTHETIC "
                  "cross-validation (results/week16_cv_bootstrap.csv) fitting k from a few hundred trips made "
                  "held-out errors worse. The assumed k is kept; use --fit-k yes to force it.")
        k, bn, info = calibrate16(g, trips, alpha=a.alpha, fit_k=fit_k)
        print(f"{'fitted' if fit_k else 'assumed'} k = {k}; network {bn.source}; noise sigma {info['em']['sigma']:.3f}")
        if len(trips) >= 2 * a.folds:
            print(f"\n{a.folds}-fold cross-validation:")
            print_cv(cross_validate(g, trips, folds=a.folds, alpha=a.alpha))
        else:
            print(f"(too few trips for {a.folds}-fold cross-validation)")
    if len(trips) < K_FIT_MIN_TRIPS:
        print(f"Note: {len(trips)} trips. The SYNTHETIC study on the real OSM graph (experiments_week16.py E7) "
              f"needs {K_FIT_MIN_TRIPS}+ trips that each meet a random congestion level before k is reliable. "
              "(The Week XV figure of ~240 came from the 15-node demo graph with idealised trips and is withdrawn.) "
              "With 100-200 real trips, use them to CHECK the assumptions (cross-validated RMSE, bias), not to fit.")
    if a.save:
        os.makedirs(os.path.dirname(a.save) or ".", exist_ok=True)
        payload = {"k": k, "trips": len(trips), "source": a.trips, "synthetic": synthetic, "data": a.data}
        if bn is not None:
            if synthetic:
                bn.source += " [SYNTHETIC]"
            payload["bn"] = bn.to_dict()
        with open(a.save, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=1)
        print(f"saved {a.save}  (use: app.py --data {a.data} --k-file {a.save}" + (f" --cpd {a.save})" if bn else ")"))


def print_rows(rows, n):
    """Print the Week XV fit table."""
    print(f"{'model':16}{'k local':>8}{'k main':>8}{'k art.':>8}{'RMSE':>8}{'MAE':>8}{'bias':>8}   ({n} trips, minutes)")
    for name, k, e in rows:
        print(f"{name:16}{k['local']:8.2f}{k['main']:8.2f}{k['arterial']:8.2f}{e['rmse']:8.2f}{e['mae']:8.2f}{e['bias']:+8.2f}")


def _is_week16_file(path):
    with open(path, encoding="utf-8") as f:
        return "origin" in f.readline()


def main():
    """CLI entry point (Week XV formats and options; Week XVI files go to main16)."""
    ap = argparse.ArgumentParser(description="Fit road-class sensitivities k from measured trips")
    ap.add_argument("trips", nargs="?", help="CSV: origin,destination,departure,weather,minutes[,note] "
                                             "(Week XVI) or from,to,weather,time,observed_min[,note] (Week XV)")
    ap.add_argument("--data", default=".", help="folder with nodes.csv + edges.csv")
    ap.add_argument("--save", help="write the fitted k as JSON (for app.py --k-file)")
    ap.add_argument("--demo", action="store_true", help="synthetic parameter-recovery check (Week XV, city graph)")
    ap.add_argument("--demo16", action="store_true", help="SYNTHETIC k recovery on --data for 60-480 trips")
    ap.add_argument("--alpha", type=float, default=10.0, help="Dirichlet prior strength (pseudo-trips per CPD row)")
    ap.add_argument("--folds", type=int, default=5, help="cross-validation folds")
    ap.add_argument("--fit-k", choices=["auto", "yes", "no"], default="auto",
                    help=f"fit k too (auto: only with >= {480} trips, see results/week16_cv_bootstrap.csv)")
    a = ap.parse_args()
    if a.demo16 or (a.trips and _is_week16_file(a.trips)):
        return main16(a)
    g = Graph().load(f"{a.data}/nodes.csv", f"{a.data}/edges.csv")
    if a.demo:
        study = recovery_study(g)
        os.makedirs("results", exist_ok=True)
        with open("results/calibration_recovery.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(study[0]))
            w.writeheader(); w.writerows(study)
        print(f"SYNTHETIC recovery study (not real data): true k = {TRUE_K}, 5% noise, 3 seeds")
        print(f"{'trips':>6}{'exact':>8}{'|err| local':>13}{'|err| main':>12}{'|err| art.':>12}")
        for r in study:
            print(f"{r['trips']:>6}{str(r['exact_recoveries']) + '/' + str(r['runs']):>8}{r['mean_abs_err_local']:>13.3f}"
                  f"{r['mean_abs_err_main']:>12.3f}{r['mean_abs_err_arterial']:>12.3f}")
        trips = make_synthetic_trips(g, TRUE_K)
        write_trips("results/trips_synthetic.csv", trips)
        print(f"\nOne run in detail: {len(trips)} SYNTHETIC trips (results/trips_synthetic.csv)")
    elif a.trips:
        trips = read_trips(a.trips)
    else:
        ap.error("give a trips CSV or --demo")
    rows = report(g, trips)
    print_rows(rows, len(trips))
    if a.save:
        os.makedirs(os.path.dirname(a.save) or ".", exist_ok=True)
        with open(a.save, "w", encoding="utf-8") as f:
            json.dump({"k": rows[0][1], "rmse_min": round(rows[0][2]["rmse"], 3), "trips": len(trips),
                       "source": "synthetic" if a.demo else a.trips}, f, indent=1)
        print(f"saved {a.save}")
    return rows


if __name__ == "__main__":
    main()
