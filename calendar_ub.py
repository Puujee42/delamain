"""calendar_ub.py - Week XVI: turn a departure date/time into Bayesian-network evidence.

The Week XVI network (traffic_bn.py) uses three calendar variables. All of them
can be DERIVED from the departure time, so they need no new data source:

    T  time of day   off_peak / morning_peak (07:30-10:00) / evening_peak (17:00-20:30)
                     (the same buckets as traffic.py, Week XIII)
    D  day type      workday / weekend_holiday (Saturday, Sunday or a public holiday)
    S  school term   term / break (Mongolian school year: 1 Sep - 15 Jun; summer break
                     16 Jun - 31 Aug; the other breaks come from school_breaks.csv)

Built in: the fixed-date public holidays 1 Jan, 8 Mar, 1 Jun, 10-15 Jul (Naadam, per the
law as quoted by ikon.mn/n/3occ), 26 Nov, 29 Dec, and the summer break 16 Jun - 31 Aug
(school year 1 Sep - 15 Jun, ikon.mn/n/3p77).
Lunar holidays (Tsagaan Sar, Chinggis Khaan's birthday, Buddha's birthday), extra or
transferred rest days and working Saturdays change every year: they are in holidays.csv
(date,name,kind,status,source_url,note; kind = holiday | workday). The autumn / winter /
spring school breaks are set yearly by the ministry: school_breaks.csv
(start,end,name,status,source_url,note).
Rows with status 'unverified' (one secondary source, or sources disagree) are NOT used
unless CALENDAR_UNVERIFIED=1 is set; they are listed so they can be checked. If a file is
missing, empty, or has no row for the departure's year, a warning goes to stderr once.

    python3 calendar_ub.py "2026-12-03 08:15"     # prints the derived evidence
"""
import csv
import datetime as dt
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TIME_BUCKETS = ["off_peak", "morning_peak", "evening_peak"]
DAY_TYPES = ["workday", "weekend_holiday"]
SCHOOL = ["term", "break"]

# fixed-date public holidays (month, day) - ASSUMED list, see the module docstring
FIXED_HOLIDAYS = {(1, 1): "New Year", (3, 8): "Women's Day", (6, 1): "Children's Day",
                  **{(7, d): "Naadam" for d in range(10, 16)},
                  (11, 26): "Independence Day", (12, 29): "National Freedom and Independence Day"}
SUMMER_BREAK_MONTHS = (7, 8)   # plus 16-30 June (SUMMER_BREAK_START)
SUMMER_BREAK_START = (6, 16)
HOLIDAYS_FILE = os.path.join(HERE, "holidays.csv")
BREAKS_FILE = os.path.join(HERE, "school_breaks.csv")
_cache, _warned = {}, set()


def _use_unverified():
    return os.environ.get("CALENDAR_UNVERIFIED", "") not in ("", "0")


def _warn(key, msg):
    if key not in _warned:
        _warned.add(key)
        print(f"[calendar] WARNING: {msg}", file=sys.stderr)


def _read_rows(path):
    """Usable rows of a calendar CSV (cached per path and modification time); warns once if
    the file is missing or has no usable row. 'unverified' rows are skipped (see the docstring)."""
    if not os.path.exists(path):
        _warn(("missing", path), f"{os.path.basename(path)} not found: lunar holidays / school breaks are not known")
        return []
    key = (path, os.path.getmtime(path), _use_unverified())
    if key not in _cache:
        with open(path, encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if (list(r.values())[0] or "").strip()
                    and not (list(r.values())[0] or "").strip().startswith("#")]
        used = [r for r in rows if (r.get("status") or "").strip() != "unverified" or _use_unverified()]
        _cache[key] = used
        if not used:
            what = ("school term uses the built-in summer break only (autumn / winter / spring breaks count as term)"
                    if path == BREAKS_FILE else
                    "day type uses the built-in fixed dates only (Tsagaan Sar etc. count as workdays)")
            _warn(("empty", path), f"{os.path.basename(path)} has no usable rows: {what}")
    return _cache[key]


def _check_year(year):
    """Warn once if neither calendar file has a row for `year`."""
    hol = {dt.date.fromisoformat(r["date"].strip()).year for r in _read_rows(HOLIDAYS_FILE)}
    if year not in hol:
        _warn(("year", year), f"holidays.csv has no (verified) dates for {year}: lunar holidays of {year} "
                              "count as workdays")


def unverified_dates():
    """{date: name} of the holidays.csv rows marked 'unverified' (not used by default)."""
    path = HOLIDAYS_FILE
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return {dt.date.fromisoformat(r["date"].strip()): r.get("name", "") for r in csv.DictReader(f)
                if (r.get("status") or "").strip() == "unverified" and (r.get("date") or "").strip()}


def extra_holidays():
    """Dates from holidays.csv with kind 'holiday' (or no kind column)."""
    return {dt.date.fromisoformat(r["date"].strip()) for r in _read_rows(HOLIDAYS_FILE)
            if (r.get("kind") or "holiday").strip() == "holiday"}


def extra_workdays():
    """Dates from holidays.csv with kind 'workday': a weekend day that is a working day
    (a working day moved there from a holiday)."""
    return {dt.date.fromisoformat(r["date"].strip()) for r in _read_rows(HOLIDAYS_FILE)
            if (r.get("kind") or "").strip() == "workday"}


def extra_school_breaks():
    """(start, end) date ranges from school_breaks.csv."""
    return [(dt.date.fromisoformat(r["start"].strip()), dt.date.fromisoformat(r["end"].strip()))
            for r in _read_rows(BREAKS_FILE)]


def parse_departure(value):
    """'2026-12-03 08:15', '2026-12-03T08:15' or a datetime -> datetime."""
    if isinstance(value, dt.datetime):
        return value
    v = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return dt.datetime.strptime(v, fmt)
        except ValueError:
            pass
    raise ValueError(f"departure {value!r}: use YYYY-MM-DD HH:MM")


def time_bucket(t):
    """Clock time -> off_peak / morning_peak (07:30-10:00) / evening_peak (17:00-20:30)."""
    m = t.hour * 60 + t.minute
    if 7 * 60 + 30 <= m < 10 * 60:
        return "morning_peak"
    if 17 * 60 <= m < 20 * 60 + 30:
        return "evening_peak"
    return "off_peak"


def is_holiday(d, extra=None):
    """True on a built-in fixed-date holiday or a date listed in holidays.csv."""
    return (d.month, d.day) in FIXED_HOLIDAYS or d in (extra_holidays() if extra is None else extra)


def day_type(d, extra=None, workdays=None):
    """'weekend_holiday' on Saturday, Sunday or a public holiday, else 'workday'. A date
    listed as kind 'workday' in holidays.csv (a working Saturday) is a workday."""
    if d in (extra_workdays() if workdays is None else workdays):
        return "workday"
    return "weekend_holiday" if d.weekday() >= 5 or is_holiday(d, extra) else "workday"


def school_term(d, breaks=None):
    """'break' in the summer (16 Jun - 31 Aug) or inside a range from school_breaks.csv, else 'term'."""
    if d.month in SUMMER_BREAK_MONTHS or (d.month, d.day) >= SUMMER_BREAK_START and d.month == SUMMER_BREAK_START[0]:
        return "break"
    for a, b in (extra_school_breaks() if breaks is None else breaks):
        if a <= d <= b:
            return "break"
    return "term"


def evidence(departure):
    """Departure date/time -> {'time': ..., 'day': ..., 'school': ...} for traffic_bn."""
    t = parse_departure(departure)
    _check_year(t.year)
    if not _use_unverified():
        unv = unverified_dates()
        if t.date() in unv:
            _warn(("unverified", t.date()), f"{t.date()} is listed in holidays.csv as UNVERIFIED ({unv[t.date()]}); "
                                            "treated as a normal day (set CALENDAR_UNVERIFIED=1 to use it)")
    return {"time": time_bucket(t), "day": day_type(t.date()), "school": school_term(t.date())}


def calendar_priors(year=2026):
    """P(D) and P(S) DERIVED by counting the days of one year with the rules above
    (not guessed): the share of workdays and of school-term days."""
    hol, brk, wrk = extra_holidays(), extra_school_breaks(), extra_workdays()
    days = [dt.date(year, 1, 1) + dt.timedelta(i) for i in range((dt.date(year + 1, 1, 1) - dt.date(year, 1, 1)).days)]
    work = sum(day_type(d, hol, wrk) == "workday" for d in days) / len(days)
    term = sum(school_term(d, brk) == "term" for d in days) / len(days)
    return {"workday": work, "weekend_holiday": 1 - work}, {"term": term, "break": 1 - term}


if __name__ == "__main__":
    import sys
    when = sys.argv[1] if len(sys.argv) > 1 else dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    print(when, "->", evidence(when))
    pd_, ps = calendar_priors()
    print("P(D) =", {k: round(v, 3) for k, v in pd_.items()}, "| P(S) =", {k: round(v, 3) for k, v in ps.items()})
