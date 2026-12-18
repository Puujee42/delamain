"""log_trip.py - record one MEASURED car trip in trips.csv, checked on the spot.

Collecting 100-200 real trips is the most useful next step for the project (see
README "Calibrating with real trips"). This makes one trip a single command:

    python3 log_trip.py --from "Sukhbaatar Square" --to airport --minutes 34 --weather snow
    python3 log_trip.py --from "Нарантуул" --to n682258997 --minutes 21.5 --weather clear \\
        --depart "2026-12-10 08:15" --congestion red --note "stopwatch, door to door"
    python3 log_trip.py --summary            # what is in trips.csv, which situations still lack trips

Before writing, every field is checked the same way calibrate.py will read it later:
place names are resolved (and the chosen place is shown, with a warning if it lies far
from a road), the departure gives the time bucket / day type / school term, the weather
and the optional congestion colour are validated. Then the row is appended (the file is
created with the header if it does not exist) and the model's prediction is printed next
to your measurement - the ASSUMED network, so a big gap is information, not an error.

--depart defaults to now minus --minutes (i.e. "I just arrived"). Nothing is written with
--dry-run. A name must identify one place clearly (else the candidates are listed: pass an
id); the place id is what is stored. A time far outside the model's low..high range
(x0.7 .. x1.6) is refused unless --force: usually a wrong place or a stop on the way.
Trips are real measurements: never log made-up or synthetic numbers here.
"""
import argparse
import csv
import datetime as dt
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import calendar_ub as cal  # noqa: E402
import places as PL  # noqa: E402
import traffic_bn as BN  # noqa: E402
import trips as TR  # noqa: E402
from graph import Graph  # noqa: E402
from traffic import LEVEL, WEATHER, normalize  # noqa: E402

COLUMNS = TR.FIELDS + TR.OPTIONAL


def situation(ev):
    """'workday morning_peak term' - the CPD row a trip informs (weather separately)."""
    return f"{ev['day']} {ev['time']} {ev['school']}"


def all_situations():
    return [f"{d} {t} {s}" for d in BN.DAY for t in BN.TIME for s in BN.SCHOOL]


def read_rows(path):
    """Raw data rows of a trips file (comment rows starting with '#' skipped)."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if (r.get("origin") or "").strip() and not r["origin"].strip().startswith("#")]


def coverage(path):
    """Counts of the trips in `path` per situation and per weather (no graph needed)."""
    sit, wx = Counter(), Counter()
    for r in read_rows(path):
        try:
            ev = cal.evidence(r["departure"])
        except (ValueError, KeyError):
            continue
        sit[situation(ev)] += 1
        wx[r.get("weather", "").strip().lower()] += 1
    return sit, wx


def print_summary(path, target=10):
    sit, wx = coverage(path)
    n = sum(sit.values())
    print(f"{path}: {n} measured trips" + ("" if n else " (none yet)"))
    print("  weather: " + (", ".join(f"{w} {wx.get(w, 0)}" for w in WEATHER)))
    print(f"  trips per situation (aim for >= {target} each before trusting the check; ★ = most traffic-relevant):")
    key = {"workday morning_peak term", "workday evening_peak term", "weekend_holiday evening_peak term",
           "workday morning_peak break"}
    for s in all_situations():
        c = sit.get(s, 0)
        print(f"    {'★' if s in key else ' '} {s:38} {c:4}  {'#' * min(c, 40)}{'  <- needs trips' if c < target else ''}")
    missing = [s for s in all_situations() if sit.get(s, 0) < target and s in key]
    if missing:
        print("  next: record trips on " + "; ".join(missing))
    if n >= 100:
        print(f"  enough to check the assumptions:  python3 check_trips.py {path}")
    return sit


def confident_place(rows, text):
    """The place `text` names, only if that is clear - a trip log must not guess.
    Accepted: a place id; an exact name / alternative name of one place; the name of a place
    type with exactly one place (e.g. 'airport'); or a best match that clearly beats the
    runner-up (score >= 0.95 and 0.05 ahead). Otherwise ValueError with suggestions."""
    by_id = {r["id"]: r for r in rows}
    if text in by_id:
        return by_id[text]
    q = PL.skeleton(text)
    typed = [r for r in rows if q and all(w in r["_type_key"].split() for w in q.split())]
    if len(typed) == 1:  # 'airport', 'railway station': the only place of that kind
        return typed[0]
    hits = PL.search(rows, text, limit=6)
    if hits:
        exact = [h for h in hits if q in h[1]["_keys"]]
        if len(exact) == 1 or (exact and exact[0] is hits[0] and (len(hits) == 1 or hits[0][0] - hits[1][0] >= 0.049)):
            return exact[0][1]
        if not exact and hits[0][0] >= 0.95 and (len(hits) == 1 or hits[0][0] - hits[1][0] >= 0.049):
            return hits[0][1]
    sug = "; ".join(f"{r['id']} {PL.label(r)}" for _, r in hits[:5]) or "none"
    raise ValueError(f"{text!r} does not name one place clearly. Candidates: {sug}. "
                     "Pass the place id (e.g. --from n123) or more of the name.")


def make_row(g, rows, a):
    """Validate the arguments exactly as trips.read_trips will; returns (row dict, trip dict, notes)."""
    notes = []
    if a.minutes is None or a.minutes <= 0:
        raise ValueError("--minutes must be a positive number (measured driving time)")
    if a.minutes > 240:
        raise ValueError("--minutes over 240: is this really one car trip inside the city?")
    weather = normalize(a.weather, WEATHER)
    depart = a.depart or (dt.datetime.now() - dt.timedelta(minutes=a.minutes)).strftime("%Y-%m-%d %H:%M")
    when = cal.parse_departure(depart)
    if when > dt.datetime.now() + dt.timedelta(minutes=5):
        raise ValueError(f"departure {depart} is in the future")
    ends = []
    for role, text in (("from", a.src), ("to", a.dst)):
        t = text.strip()
        if t in g.nodes or t.upper() in g.nodes:
            n_ = t if t in g.nodes else t.upper()
            ends.append((n_, f"node {n_}", n_))
            continue
        r = confident_place(rows, t)
        ends.append((r["node_id"], f"{PL.label(r)} = {r['id']} -> node {r['node_id']} ({r['snap_m']} m){PL.snap_note(r)}",
                     r["id"]))
    if ends[0][0] == ends[1][0]:
        raise ValueError("origin and destination snap to the same road node: pick places farther apart")
    level = TR.parse_level(a.congestion)
    # the place id is stored (stable across places.csv rebuilds), not the typed text
    row = dict(origin=ends[0][2], destination=ends[1][2], departure=when.strftime("%Y-%m-%d %H:%M"),
               weather=weather, minutes=round(a.minutes, 2), note=(a.note or "").replace("\n", " "), congestion=level or "")
    trip = dict(src=ends[0][0], dst=ends[1][0], evidence={"weather": weather, **cal.evidence(when)}, observed=a.minutes,
                level=level)
    return row, trip, [f"From: {ends[0][1]}", f"To  : {ends[1][1]}"] + notes


def append_row(path, row):
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    if not new:
        with open(path, encoding="utf-8") as f:
            header = next(csv.reader(f), [])
        if header[:len(TR.FIELDS)] != TR.FIELDS:
            raise ValueError(f"{path} does not have the trips.csv header {','.join(COLUMNS)}")
        cols = header
        if row.get("congestion") and "congestion" not in cols:
            raise ValueError(f"{path} has no 'congestion' column: add ',congestion' to its header line, "
                             "or leave out --congestion")
    else:
        cols = COLUMNS
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(cols)
        w.writerow([row.get(c, "") for c in cols])


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record one measured car trip in trips.csv (checked before writing)")
    ap.add_argument("--from", dest="src", help="place name, place id (n123/w123/r123) or node id")
    ap.add_argument("--to", dest="dst")
    ap.add_argument("--minutes", type=float, help="measured driving time, door to door by car")
    ap.add_argument("--weather", help="clear | snow | rain")
    ap.add_argument("--depart", help='"YYYY-MM-DD HH:MM" local time (default: now minus --minutes)')
    ap.add_argument("--congestion", help="optional: low|medium|high or the map colour green|orange|red")
    ap.add_argument("--note", help="optional: who measured, how, anything unusual")
    ap.add_argument("--file", default="trips.csv")
    ap.add_argument("--data", default="data_ub_full", help="graph folder with places.csv (default data_ub_full)")
    ap.add_argument("--dry-run", action="store_true", help="check and predict, write nothing")
    ap.add_argument("--force", action="store_true", help="record even if the time is far outside the model's range")
    ap.add_argument("--summary", action="store_true", help="only print what is in --file")
    a = ap.parse_args(argv)
    if a.summary:
        print_summary(a.file)
        return 0
    if not (a.src and a.dst and a.minutes is not None and a.weather):
        ap.error("--from, --to, --minutes and --weather are required (or use --summary)")
    g = Graph().load(f"{a.data}/nodes.csv", f"{a.data}/edges.csv")
    rows = PL.load(a.data)
    try:
        row, trip, lines = make_row(g, rows, a)
        times = TR.LevelTimes(g).times(trip)
    except ValueError as err:
        print(f"NOT recorded: {err}", file=sys.stderr)
        return 2
    for ln in lines:
        print(ln)
    ev = trip["evidence"]
    pred = BN.predict_minutes(BN.CalendarBN(), dict(trip, times=times))
    gap = 100 * (a.minutes / pred - 1)
    print(f"When: {row['departure']} -> {ev['time']}, {ev['day']}, {ev['school']}; weather {ev['weather']}"
          + (f"; you saw {trip['level']} traffic" if trip["level"] else ""))
    print(f"Model (ASSUMED tables): {pred:.1f} min  (all roads low {times['low']:.1f} / medium {times['medium']:.1f} / "
          f"high {times['high']:.1f})")
    print(f"You measured: {a.minutes:.1f} min  ->  {gap:+.0f}% vs the model")
    sys.stdout.flush()
    if not times["low"] * 0.7 <= a.minutes <= times["high"] * 1.6 and not a.dry_run and not a.force:
        print(f"NOT recorded: {a.minutes:.1f} min is far outside {0.7 * times['low']:.1f}-{1.6 * times['high']:.1f} min "
              "for this route. Check the places and the minutes (a stop on the way?); if it is right, add --force.",
              file=sys.stderr)
        return 3
    if a.dry_run:
        print("(dry run: nothing written)")
        return 0
    try:
        append_row(a.file, row)
    except ValueError as err:
        print(f"NOT recorded: {err}", file=sys.stderr)
        return 2
    sit, _ = coverage(a.file)
    print(f"Recorded in {a.file} ({sum(sit.values())} trips; {sit.get(situation(ev), 0)} in this situation: "
          f"{situation(ev)}).  Overview: python3 log_trip.py --summary --file {a.file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
