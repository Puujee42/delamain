"""places.py - Week XVI: named places (bus stops, stations, landmarks, POIs) for start / end points.

Source: the OpenStreetMap extracts already in data_osm_raw/ (downloaded once by
fetch_osm_ub.sh, (c) OpenStreetMap contributors, ODbL). No new download is needed:
the files cover the whole city box 47.80-48.00 N, 106.65-107.15 E.

    ub_places.json        squares, districts, stations, hospitals, universities, markets,
                          malls, museums, theatres, temples, parks, historic places, airport
    ub_places_more.json   schools, kindergartens, hotels, fuel, police, fire stations,
                          libraries, post offices, cinemas, sports centres, supermarkets
    ub_stops.json         named bus stops / platforms

Every place with a name becomes one row of <graph>/places.csv:

    id, name_mn, name_en, type, lat, lon, node_id, snap_m, area, osm_ids, merged

* id       'n123' / 'w123' / 'r123' = OSM node / way / relation id of the first source
           element (stable across rebuilds, unlike the P.../B... station ids).
* names    name:mn and name:en are both kept. name_mn falls back to `name` if that is
           Cyrillic, name_en to `name` if that is Latin. Display: name_mn, else name_en.
* type     from the OSM tags (bus_stop, railway_station, school, hospital, mall, ...).
* node_id  the nearest node of the graph, snap_m its distance (metres). Places farther
           than MAX_SNAP_M from any node are left out (outside the road network). If the
           graph has stations.csv and the place IS one of its stations (same OSM feature),
           the station's checked serving junction is used instead of the nearest node.
* snap_warning  'yes' if snap_m > SNAP_WARN_M (150 m): the graph has no road node near the place
           (a courtyard, a ger district street missing from OSM, a big area); app.py --search,
           --places and --from-place/--to-place print a warning for such places.
* area     the nearest OSM district / neighbourhood name (within 3 km), to tell apart
           places with the same name (e.g. a supermarket chain).
* alt_names other names for search only: parts after ';' in `name`, alt_name, short_name,
           official_name, old_name (';'-separated).
* dedup    the same display name and type within DEDUP_M metres (DEDUP_AREA_M if one of
           them is an area) -> one row (`merged`
           = how many OSM elements were combined, `osm_ids` lists them). This also merges
           the two platforms of a bus stop on both sides of a street.

    python3 places.py build --data data_osm           # writes data_osm/places.csv
    python3 places.py build --data data_ub_full       # writes data_ub_full/places.csv
    python3 places.py search "sukhbaatar" --data data_ub_full
"""
import argparse
import csv
import difflib
import json
import math
import os
import re
import unicodedata
from collections import defaultdict

from graph import haversine_km

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = [os.path.join(HERE, "data_osm_raw", f) for f in ("ub_places.json", "ub_places_more.json", "ub_stops.json")]
MAX_SNAP_M = 1500     # farther than this from every road node: outside the graph, dropped
DEDUP_M = 150         # same name + type closer than this: one place
SNAP_WARN_M = 150     # farther than this: snap_warning = yes, the route starts / ends at a junction this far away
FIELDS = ["id", "name_mn", "name_en", "type", "lat", "lon", "node_id", "snap_m", "snap_warning", "area", "alt_names",
          "osm_ids", "merged"]
DEDUP_AREA_M = 400    # ... or this, when one of them is an area (way / relation: its centre moves)

# search ranking: landmarks first, then everyday places, chains last (ties only)
MAJOR = {"airport", "railway_station", "bus_station", "square", "district", "university", "hospital", "mall",
         "market", "museum", "theatre", "temple", "stadium", "park", "attraction", "historic"}
TYPE_BONUS = {**{t: 0.05 for t in MAJOR}, "supermarket": -0.03}
# words for searching by kind of place ("train station", "эмнэлэг"); such a match scores at most 0.8
TYPE_WORDS = {"railway_station": "train railway station вокзал галт тэрэгний буудал",
              "airport": "airport нисэх онгоцны буудал", "bus_station": "bus terminal station автобусны вокзал",
              "bus_stop": "bus stop автобусны буудал зогсоол", "hospital": "hospital эмнэлэг",
              "university": "university их сургууль", "market": "market зах", "mall": "mall shopping center худалдааны төв",
              "museum": "museum музей", "temple": "temple monastery сүм хийд", "park": "park цэцэрлэгт хүрээлэн",
              "school": "school сургууль", "petrol_station": "petrol gas fuel station шатахуун түгээх станц",
              "hotel": "hotel зочид буудал", "police": "police цагдаа", "theatre": "theatre театр"}

# (tag key, tag value or None for "any", type) in priority order: the first match names the type
TYPE_RULES = [
    ("aeroway", "aerodrome", "airport"), ("railway", "station", "railway_station"),
    ("amenity", "bus_station", "bus_station"), ("public_transport", "station", "bus_station"),
    ("highway", "bus_stop", "bus_stop"), ("public_transport", "platform", "bus_stop"),
    ("place", "square", "square"), ("place", None, "district"),
    ("shop", "mall", "mall"), ("shop", "supermarket", "supermarket"),
    ("amenity", "marketplace", "market"), ("amenity", "indoor_market", "market"),
    ("amenity", "place_of_worship", "temple"), ("amenity", "fuel", "petrol_station"),
    ("amenity", None, None), ("tourism", None, None), ("leisure", None, None),
    ("historic", None, "historic"), ("shop", None, "shop"),
]

# Mongolian Cyrillic -> Latin, only for SEARCH matching (both spellings are kept in the data)
_CYR = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i",
        "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "ө": "o", "п": "p", "р": "r", "с": "s",
        "т": "t", "у": "u", "ү": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh",
        "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya"}


def is_cyrillic(s):
    """True if the text contains Cyrillic letters."""
    return bool(re.search(r"[Ѐ-ӿ]", s or ""))


def skeleton(s):
    """Spelling-tolerant search key: lower case, Cyrillic transliterated, 'kh' -> 'h',
    'zh' -> 'j', accents and punctuation removed, doubled letters collapsed.
    'Сүхбаатарын талбай' and 'Sukhbaatar talbai' give almost the same key."""
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(_CYR.get(ch, ch) for ch in s if not unicodedata.combining(ch))
    s = s.replace("kh", "h").replace("zh", "j").replace("ö", "o").replace("ü", "u")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"(.)\1+", r"\1", s)
    return " ".join(s.split())


def place_type(tags):
    """OSM tags -> one type string (see TYPE_RULES), or None."""
    for key, val, typ in TYPE_RULES:
        v = tags.get(key)
        if v is None or (val is not None and v != val) or v in ("yes", "no"):
            continue
        return typ or v
    return None


def names_of(tags):
    """(name_mn, name_en, alt_names) from name / name:mn / name:en / alt_name / ...
    A ';' inside a name separates alternatives: the first is kept, the rest go to alt_names."""
    first = lambda k: [x.strip() for x in (tags.get(k) or "").split(";") if x.strip()]
    n = first("name")
    mn = (first("name:mn") or [""])[0] or (n[0] if n and is_cyrillic(n[0]) else "")
    en = (first("name:en") or [""])[0] or (n[0] if n and not is_cyrillic(n[0]) else "")
    alt = n[1:] + first("name:mn")[1:] + first("name:en")[1:]
    for k in ("alt_name", "short_name", "official_name", "old_name", "alt_name:mn", "alt_name:en"):
        alt += first(k)
    alt = [a for a in dict.fromkeys(alt) if a not in (mn, en)]
    return mn, en, alt


def display_name(p):
    """Mongolian name if there is one, else English."""
    return p.get("name_mn") or p.get("name_en") or p.get("id", "")


def read_raw(paths=RAW):
    """All named OSM elements of the raw files as place dicts (before dedup / snap)."""
    out, seen = [], set()
    for path in paths:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            elements = json.load(f)["elements"]
        for e in elements:
            tags = e.get("tags", {})
            ref = e["type"][0] + str(e["id"])
            if ref in seen:
                continue
            mn, en, alt = names_of(tags)
            typ = place_type(tags)
            if not (mn or en) or typ is None:
                continue
            lat, lon = (e["lat"], e["lon"]) if "lat" in e else (e.get("center", {}).get("lat"), e.get("center", {}).get("lon"))
            if lat is None:
                continue
            seen.add(ref)
            out.append(dict(id=ref, name_mn=mn, name_en=en, alt=alt, type=typ, lat=lat, lon=lon, osm_ids=[ref]))
    return out


class Grid:
    """Simple spatial hash for nearest-point queries (cell ~ 250 m)."""

    def __init__(self, items, cell=0.0025):
        self.cell, self.cells = cell, defaultdict(list)
        for it in items:
            self.cells[self._key(it[1], it[2])].append(it)

    def _key(self, la, lo):
        return int(la // self.cell), int(lo // (self.cell * 1.5))

    def nearest(self, la, lo, max_km):
        """(item, km) of the nearest item within max_km, or (None, inf)."""
        ky, kx = self._key(la, lo)
        r = int(max_km / (self.cell * 111)) + 1
        best, bd = None, float("inf")
        for ring in range(r + 1):
            for dy in range(-ring, ring + 1):
                for dx in range(-ring, ring + 1):
                    if max(abs(dy), abs(dx)) != ring:
                        continue
                    for it in self.cells.get((ky + dy, kx + dx), ()):
                        d = haversine_km(la, lo, it[1], it[2])
                        if d < bd:
                            best, bd = it, d
            if best is not None and bd < ring * self.cell * 111 * 0.9:
                break  # nothing in a farther ring can be closer
        return (best, bd) if bd <= max_km else (None, float("inf"))


def dedup(places, dist_m=DEDUP_M, area_m=DEDUP_AREA_M):
    """Merge places with the same display-name skeleton and type closer than dist_m
    (area_m if one of the two is an OSM way / relation)."""
    groups = defaultdict(list)
    for p in places:
        groups[(skeleton(display_name(p)), p["type"])].append(p)
    out = []
    for grp in groups.values():
        clusters = []
        for p in grp:
            for c in clusters:
                lim = dist_m if p["id"][0] == "n" and c[0]["id"][0] == "n" else area_m
                if haversine_km(p["lat"], p["lon"], c[0]["lat"], c[0]["lon"]) * 1000 <= lim:
                    c.append(p)
                    break
            else:
                clusters.append([p])
        for c in clusters:
            m = dict(c[0])
            m["lat"] = sum(p["lat"] for p in c) / len(c)
            m["lon"] = sum(p["lon"] for p in c) / len(c)
            m["name_mn"] = next((p["name_mn"] for p in c if p["name_mn"]), "")
            m["name_en"] = next((p["name_en"] for p in c if p["name_en"]), "")
            m["alt"] = list(dict.fromkeys(a for p in c for a in p["alt"] if a not in (m["name_mn"], m["name_en"])))
            m["osm_ids"] = [r for p in c for r in p["osm_ids"]]
            m["merged"] = len(c)
            out.append(m)
    return out


def serving_junctions(folder):
    """{place id: station node id} from folder/stations.csv (make_ub_graph.py), whose stations
    are snapped to the junction that SERVES them (e.g. the airport's access road, not the
    nearest street behind the airfield). Empty if the graph has no stations.csv."""
    path = os.path.join(folder, "stations.csv")
    if not os.path.exists(path):
        return {}
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            for ref in (r.get("osm_feature") or "").split("+"):
                if "/" in ref:
                    kind, num = ref.split("/", 1)
                    out[kind[0] + num] = r["id"]
    return out


def build(folder, raw=RAW, max_snap_m=MAX_SNAP_M):
    """Read the raw OSM places, dedup, snap to the graph in `folder`, write folder/places.csv.
    Returns (rows, stats)."""
    with open(os.path.join(folder, "nodes.csv"), encoding="utf-8") as f:
        nodes = [(r["id"], float(r["lat"]), float(r["lon"])) for r in csv.DictReader(f)]
    grid = Grid(nodes)
    raw_places = read_raw(raw)
    places = dedup(raw_places)
    districts = [p for p in places if p["type"] == "district"]
    dgrid = Grid([(display_name(p), p["lat"], p["lon"]) for p in districts])
    station_node = serving_junctions(folder)
    pos = {n[0]: n for n in nodes}
    rows, dropped = [], 0
    for p in places:
        sid = next((station_node[r] for r in p["osm_ids"] if r in station_node), None)
        if sid in pos:  # the same OSM feature is a station: use its checked serving junction
            node, km = pos[sid], haversine_km(p["lat"], p["lon"], pos[sid][1], pos[sid][2])
        else:
            node, km = grid.nearest(p["lat"], p["lon"], max_snap_m / 1000)
        if node is None:
            dropped += 1
            continue
        area, _ = dgrid.nearest(p["lat"], p["lon"], 3.0)
        rows.append(dict(id=p["id"], name_mn=p["name_mn"], name_en=p["name_en"], type=p["type"],
                         lat=round(p["lat"], 6), lon=round(p["lon"], 6), node_id=node[0], snap_m=round(km * 1000),
                         snap_warning="yes" if round(km * 1000) > SNAP_WARN_M else "",
                         area=area[0] if area and p["type"] != "district" else "", alt_names=";".join(p["alt"]),
                         osm_ids=" ".join(p["osm_ids"]), merged=p["merged"]))
    rows.sort(key=lambda r: (r["type"], skeleton(display_name(r)), r["id"]))
    with open(os.path.join(folder, "places.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    stats = dict(raw=len(raw_places), after_dedup=len(places), kept=len(rows), dropped_far=dropped, **audit(rows))
    return rows, stats


def _pct(sorted_vals, q):
    """Nearest-rank percentile (q in 0..1) of an already sorted list."""
    return sorted_vals[max(0, min(len(sorted_vals) - 1, math.ceil(q * len(sorted_vals)) - 1))] if sorted_vals else 0


def audit(rows):
    """Quality numbers of a places table: snap distance (median, p90, p95, max), how many
    places have snap_warning, how many share a graph node with another place (and the
    largest such group), names, and counts by type."""
    snaps = sorted(int(r["snap_m"]) for r in rows)
    per_node = _count(r["node_id"] for r in rows)
    big = max(per_node.items(), key=lambda kv: kv[1]) if per_node else ("", 0)
    return dict(places=len(rows), median_snap_m=_pct(snaps, 0.5), p90_snap_m=_pct(snaps, 0.9),
                p95_snap_m=_pct(snaps, 0.95), max_snap_m=snaps[-1] if snaps else 0,
                snap_warning=sum(1 for v in snaps if v > SNAP_WARN_M), over_500_m=sum(1 for v in snaps if v > 500),
                nodes_used=len(per_node), places_sharing_node=sum(c for c in per_node.values() if c > 1),
                shared_groups=sum(1 for c in per_node.values() if c > 1), largest_group=big[1], largest_group_node=big[0],
                both_names=sum(1 for r in rows if r["name_mn"] and r["name_en"]),
                types=dict(sorted(_count(r["type"] for r in rows).items(), key=lambda kv: -kv[1])))


def snap_note(r):
    """' [! 312 m from the nearest road node]' for places with snap_warning, else ''."""
    return f"  [! {r['snap_m']} m from the nearest road node: the route starts/ends there]" if r.get("snap_warning") == "yes" else ""


def _count(it):
    c = defaultdict(int)
    for x in it:
        c[x] += 1
    return dict(c)


def load(folder):
    """Rows of folder/places.csv (snap_m as int), or [] if the graph has no places file."""
    path = os.path.join(folder, "places.csv")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["snap_m"] = int(r["snap_m"])
        if "snap_warning" not in r:  # places.csv written before the column existed
            r["snap_warning"] = "yes" if r["snap_m"] > SNAP_WARN_M else ""
        r["lat"], r["lon"] = float(r["lat"]), float(r["lon"])
        r["_keys"] = [k for k in dict.fromkeys([skeleton(r["name_mn"]), skeleton(r["name_en"])]
                                               + [skeleton(a) for a in r.get("alt_names", "").split(";")]) if k]
        r["_type_key"] = skeleton(TYPE_WORDS.get(r["type"], r["type"].replace("_", " ")))
    return rows


def score(query_key, keys):
    """Similarity 0..1 of a query skeleton to a place's name skeletons:
    exact 1.0, prefix 0.95, whole-word / substring 0.85-0.9, otherwise difflib ratio.
    Spaces are also ignored ('naran tuul' finds 'Нарантуул')."""
    best = 0.0
    qw = query_key.split()
    qn = query_key.replace(" ", "")
    for k in keys:
        kn = k.replace(" ", "")
        if k == query_key or kn == qn:
            return 1.0
        extra = min(0.08, 0.002 * max(0, len(kn) - len(qn)))  # longer names match a short query less well
        if k.startswith(query_key) or kn.startswith(qn):
            s = 0.95 - extra
        elif all(any(w.startswith(q) for w in k.split()) for q in qw):
            s = 0.9  # every query word starts a word of the name: no length penalty
        elif query_key in k or qn in kn:
            s = 0.85 - extra
        else:
            s = difflib.SequenceMatcher(None, query_key, k).ratio() * 0.9
        best = max(best, s)
    return best


def search(rows, text, limit=10, types=None, min_score=0.6):
    """Fuzzy name search over Mongolian, English and alternative names. Returns
    [(score, row)], best first. A small type bonus (TYPE_BONUS) puts landmarks before
    bus stops and chain supermarkets; ties prefer well-snapped places, then short names."""
    q = skeleton(text)
    if not q:
        return []
    hits = []
    for r in rows:
        if types and r["type"] not in types:
            continue
        s = score(q, r["_keys"])
        if s < 0.8 and all(w in r["_type_key"].split() for w in q.split()):
            s = 0.8  # the query names the kind of place
        if s >= min_score:
            hits.append((round(s + TYPE_BONUS.get(r["type"], 0.0), 3), r))
    hits.sort(key=lambda h: (-h[0], h[1]["snap_m"], len(display_name(h[1]))))
    return hits[:limit]


def resolve(rows, text):
    """Place id ('n123') or name text -> (row, note). Raises ValueError with suggestions
    when nothing matches."""
    by_id = {r["id"]: r for r in rows}
    if text in by_id:
        return by_id[text], ""
    hits = search(rows, text, limit=6)
    if not hits:
        raise ValueError(f"no place matches {text!r} (try --search)")
    best = hits[0]
    same = [h for h in hits[1:] if h[0] == best[0]]
    note = ""
    if same:
        note = (f"{len(same)} more place(s) match equally well, e.g. "
                + "; ".join(f"{h[1]['id']} {label(h[1])}" for h in same[:3]) + " - pass an id to choose")
    return best[1], note


def label(r):
    """'Name / English name [type, area]' for printing."""
    nm = r["name_mn"] or r["name_en"]
    if r["name_mn"] and r["name_en"] and skeleton(r["name_mn"]) != skeleton(r["name_en"]):
        nm += f" / {r['name_en']}"
    extra = r["type"] + (f", {r['area']}" if r.get("area") else "")
    return f"{nm} [{extra}]"


def by_type(rows):
    """{type: [rows sorted by name]} sorted by number of places."""
    g = defaultdict(list)
    for r in rows:
        g[r["type"]].append(r)
    return dict(sorted(((t, sorted(v, key=lambda r: skeleton(display_name(r)))) for t, v in g.items()),
                       key=lambda kv: (-len(kv[1]), kv[0])))


def main():
    """CLI: build / search."""
    ap = argparse.ArgumentParser(description="Named places of Ulaanbaatar (OpenStreetMap)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write <data>/places.csv from data_osm_raw/*.json")
    b.add_argument("--data", required=True)
    s = sub.add_parser("search", help="fuzzy name search")
    s.add_argument("text")
    s.add_argument("--data", default="data_ub_full")
    a = ap.parse_args()
    if a.cmd == "build":
        rows, st = build(a.data)
        print(f"{a.data}/places.csv: {st['kept']} places (raw {st['raw']}, after dedup {st['after_dedup']}, "
              f"dropped {st['dropped_far']} farther than {MAX_SNAP_M} m from the graph); "
              f"snap median {st['median_snap_m']} m, p95 {st['p95_snap_m']} m, max {st['max_snap_m']} m; "
              f"snap_warning (> {SNAP_WARN_M} m) {st['snap_warning']}; {st['places_sharing_node']} places share a node with "
              f"another ({st['shared_groups']} groups, largest {st['largest_group']} at {st['largest_group_node']}); "
              f"both names {st['both_names']}")
        print("types:", ", ".join(f"{t} {n}" for t, n in st["types"].items()))
    else:
        for sc, r in search(load(a.data), a.text):
            print(f"{sc:4.2f}  {r['id']:12} {label(r)}  -> node {r['node_id']} ({r['snap_m']} m){snap_note(r)}")


if __name__ == "__main__":
    main()
