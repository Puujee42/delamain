# Ulaanbaatar route search · Улаанбаатарын маршрутын хайлт

A university project (weeks X–XVI): fastest and shortest car routes in Ulaanbaatar.
It has three parts:

- **Search:** Uniform-Cost Search and A* on a road graph built from OpenStreetMap.
- **Traffic model:** a small Bayesian network estimates congestion from weather, time of day, day type and school term.
- **Places:** about 4 900 real named places (bus stops, stations, landmarks and other POIs) can be used as start and end points.

> **Read this first: what is real and what is assumed.**
> These come from **real** OpenStreetMap data (© OpenStreetMap contributors, ODbL):
> road geometry, lengths, road classes, one-way rules, names, traffic lights, places and bus stops.
>
> These are **ASSUMPTIONS**, not measurements:
> - congestion levels (`base_congestion`);
> - every probability table (CPD) of both Bayesian networks;
> - the road-class sensitivities k and the level shift Δ;
> - the traffic-light wait.
>
> The project contains **no measured trips**. Every error number in `results/week16_*` comes from **SYNTHETIC** trips:
> the method is validated on synthetic data, not on real Ulaanbaatar traffic.
> The app prints a warning whenever it uses the assumed Week XVI tables.
> See [Calibrating with real trips](#calibrating-with-real-trips) to change that.

## Install

Python ≥ 3.10. The core (search, both networks, places, calibration, CLI) uses the **standard library only**, so nothing needs installing.

```sh
python3 -m pip install -r requirements.txt       # optional: matplotlib (charts, visualizer), defusedxml (OSM import)
python3 -m pip install -r requirements-dev.txt   # optional: pytest
python3 run_tests.py                              # 9 test suites, ~2 min, no pytest needed
```

Building the PDF decks needs LibreOffice (`soffice`). The visualizer window needs tkinter.

**Visualizer.** `python3 visualizer.py --depart "2026-12-03 08:15" --weather snow` opens the window. Its **Bayes network (explained)** tab shows the Week XVI network for a general audience:
- the known and unknown inputs, the hidden demand, the congestion, and the minutes of the route on the map;
- how the headline chance of heavy traffic is computed, with the sum written out;
- what changes the risk when one input is changed.

Its **3D drive** tab (second tab) drives a car along the route through a 3D view of the surrounding streets, at the speeds the network expects:
- **Modes:** Bayes (expected time on every street), low / medium / high traffic, and Random day (one level drawn from P(C)).
- **Controls:** play / pause and speed (30–300×); follow car; 3D congestion; and you can drag to rotate.
- **Speed profile:** click it to move the car.
- **Same model as the browser page:** the tab and `city3d.py` share one route computation (`city3d.drive_routes`) and the visualizer's choice of network and road-class setting.

Setting a day type, a school term or `--depart` makes the map route with the Week XVI network. `--snapshot DIR` saves every view (8 PNGs, including `viz_drive3d.png`) without opening a window.
Everything runs offline. The only network step is `fetch_osm_ub.sh`, which was run once on 25–26 Nov 2026.

## Quick start

```sh
# where can I start? (Mongolian or English, spelling-tolerant)
python3 app.py --data data_ub_full --search "naran tuul"

# Sukhbaatar Square -> airport, snowy Thursday morning, every street of the city
python3 app.py --data data_ub_full --from-place "Sukhbaatar Square" --to-place airport \
               --weather snow --depart "2026-12-03 08:15" --road-class --roads

# interactive menu: type a name, or "?" to browse places by type
python3 app.py --data data_ub_full
```

## Data layout

| Folder / file | What | Source |
| --- | --- | --- |
| `nodes.csv`, `edges.csv` | 15-place demo graph (weeks X–XIV) | **Unverified**: coordinates from memory, lengths = straight line × 1.3, congestion invented. Kept unchanged because older tests and reports depend on it. |
| `data_scale/` | 64-node synthetic grid (scale tests) | **Synthetic** |
| `data_osm/` | Main roads (trunk to tertiary): 1 852 nodes, 3 518 directed edges, ≈ 533 km | OSM (real); congestion assumed |
| `data_osm_wide/`, `data_osm_all/` | Wider main-road graph; every street | OSM |
| `data_ub/`, `data_ub_m/`, `data_ub_l/` | Station graphs: 53 / 130 / 257 stations | OSM |
| `data_ub_full/` | Every street: 25 810 junctions, 62 128 directed pieces, 535 stations, ALT landmarks | OSM |
| `data_ub_full_ls/`, `data_osm_all_ls/` | **Opt-in.** `data_ub_full` plus the 201 OSM `living_street` ways (26 km) of the same extract: 26 109 junctions, 62 823 pieces. Built by `make_ub_graph.py --living-street`; living-street speed 20 km/h and congestion 0.15 are **assumed** | OSM |
| `<graph>/places.csv` | **Week XVI.** Named places snapped to that graph: `data_osm` 4 787, `data_ub_full` 4 936 (the figure quoted in the reports), `data_ub_full_ls` 4 936 | OSM (`data_osm_raw/*.json`) |
| `data_osm_raw/` | The raw OSM downloads | OSM, ODbL |
| `holidays.csv`, `school_breaks.csv` | Public holidays, transferred working days and school breaks for 2026–2027, each row with `status` (verified / unverified) and `source_url` | ikon.mn news of government decisions, Wikipedia, officeholidays.com (see the files) |
| `trips_template.csv` | Template for measured trips | — |
| `results/` | Experiment outputs (`week15_*`, `week16_*`). `results_before_week16/` is the copy taken before Week XVI. | Generated |

Edge columns: `from,to,road,speed_limit_kmh,oneway,base_congestion,blocked[,highway,length_km,signals,...]`.
Edge time = `length / (speed · (1 − 0.7 · c)) · 60` min, plus `signals · 0.25 · (1 + 2c)` min for traffic lights.

`places.csv` columns: `id` (OSM id such as `n123` / `w123` / `r123`, stable across rebuilds), `name_mn`, `name_en`, `type`, `lat`, `lon`, `node_id`, `snap_m`, `snap_warning` (`yes` if the nearest road node is more than 150 m away; `--search`, `--places` and `--from-place/--to-place` then print a warning), `area` (nearest district), `alt_names`, `osm_ids`, `merged`.

**Road coverage and the OSM extract.** The street graph `data_ub_full` already uses every drivable way of the local extract (`data_osm_raw/tiles/`, 47.80–48.00 N, 106.65–107.15 E, ≈ 3 980 km of road). Only two kinds were left out:
- 201 `living_street` ways (26 km). `data_ub_full_ls` adds them; places with `snap_warning` drop from 193 to 156.
- 2 `motorway` ways (11 km of the Airport Expressway). Inside the extract they are one-way dead ends, because the rest of the road and its ramps lie outside, so the router keeps only the strongly connected part and drops them.

More coverage (outer ger districts, service roads, the whole expressway, Nalaikh) needs a **larger OSM extract** (`fetch_osm_ub.sh` with a wider box and `service` / `track` roads). No roads or places are invented.

## `app.py` options

| Option | Example | What it does |
| --- | --- | --- |
| `--data FOLDER` | `--data data_ub_full` | Graph folder (default `.`, the 15-node demo) |
| `--from NODE --to NODE` | `--from N01 --to N15` | Start and end by node id |
| `--list` | `--data data_ub_full --list` | Node ids (stations only, on station graphs) |
| `--algo ucs\|astar` | `--algo ucs` | Search algorithm (default A*) |
| `--cost time\|dist` | `--cost dist` | Optimise minutes or km |
| `--compare` | `--from N01 --to N15 --compare` | UCS and A* side by side (same cost, nodes expanded) |
| `--roads` | `--data data_osm ... --roads` | Also print the named streets along the route |
| `--places [TYPE]` | `--data data_ub_full --places hospital` | Place types with counts, or every place of one type |
| `--search TEXT` | `--search "Сүхбаатар"` | Fuzzy name search: Mongolian, English, alternative names and type words ("train station") |
| `--from-place`, `--to-place` | `--from-place "Гандан" --to-place n682258997` | Start or end at a place, by name (best match) or place id |
| `--weather clear\|snow\|rain` | `--weather snow` | Bayesian network input |
| `--time off-peak\|morning peak\|evening peak` | `--time evening peak` | Time-of-day bucket (morning 07:30–10:00, evening 17:00–20:30) |
| `--depart "YYYY-MM-DD HH:MM"` | `--depart "2026-12-05 18:00"` | **Week XVI network.** Derives the time bucket, day type (weekend or holiday) and school term |
| `--day workday\|weekend` | `--day weekend` | **Week XVI network**, day type given directly |
| `--school term\|break` | `--school break` | **Week XVI network**, school term given directly |
| `--cpd FILE` | `--cpd results/calibration.json` | **Week XVI network** with CPDs learned by `calibrate.py` |
| `--road-class` | | Roads react by class: local ×1.5, main ×1.0, arterial ×0.5 (assumed k) |
| `--k-file FILE` | `--k-file results/calibration.json` | Use k fitted by `calibrate.py` |
| `--expected-time` | | Edge weight = E[travel time] instead of time at E[congestion] |

Without `--weather`, `--time`, `--depart`, `--day` or `--school`, the output is exactly the Week XII output (fixture-tested).
`--weather` and `--time` alone use the Week XIII network, unchanged.
`--depart`, `--day`, `--school` and `--cpd` switch to the Week XVI network.

## Traffic models

**Week XIII** (`traffic.py`): `P(W) P(T) P(C | W, T)`, with 9 CPD rows.

**Week XVI** (`traffic_bn.py`):

```
Time T ─┐
Day  D ─┼─> Demand R ─┐
School S┘             ├─> Congestion C (low / medium / high)
Weather W ────────────┘
P = P(W) P(T) P(D) P(S) P(R | T,D,S) P(C | R,W)      (12 + 9 = 21 rows, each checkable by hand)
```

- **T, D and S are derived from the departure time** (`calendar_ub.py`), so the network needs no new data source.
  P(D) and P(S) are counted from the calendar; the other numbers are assumed.
- **On a school-term workday, the network reproduces the Week XIII table** to within 0.05.
  Weekend and school-break rows follow written rules (see the comments in `traffic_bn.py`).
- **Each road's congestion:** `c_e = clip(base_e + k_class · Δ_level, 0, 0.95)`.
- **A\* stays admissible.** Every edge still costs at least straight line / top speed. This is tested on every edge of the OSM graph.

**Learning.** Trips give a measured time, not the congestion level, so demand and congestion are hidden.
`traffic_bn.learn` runs EM with a Dirichlet prior centred on the assumed tables, worth α = 10 pseudo-trips per row (a MAP estimate).

## Week XVI results in short

The full tables are in `final_report_week16.pdf`, `ANALYSIS.md` §6 and `results/week16_*.csv`.

- **Search (real graph):** UCS and A\* return the same optimal cost on all 5 000 checks (`data_osm`). A\* expands 36% fewer nodes by time and 72% fewer by distance.
- **Method validated on synthetic data (5-fold CV, 480 SYNTHETIC trips).** In a synthetic world with calendar effects, held-out RMSE goes from 3.04 min (Week XIII network) to 2.95 min (Week XVI, learned). That is **0.08 min, about 5 seconds or 3%**. The true model reaches 2.94 and "no network" 3.25.
  In the control world without calendar effects, the new network is slightly *worse* (+0.05 min), and the difference is not significant.
  These numbers were 3.05 → 2.96 before the calendar files were filled; see ANALYSIS §7.4.
- **Not circular (E9).** The worlds above are generated by a network with the same structure as the model. In two worlds generated *without* a network, the structure-only gain (XVI vs XIII, both learned) is small:
  - a hidden cause the network lacks: −0.04 min, not significant;
  - a different functional form: −0.08 min, significant.
  Most of the gain over the assumed tables comes from learning, not from the structure (ANALYSIS §7.2).
- **Learning** beat the assumed tables only at about 2 000 trips (E5).
- **Sensitivity (real graph):** random ±20% changes to the CPDs move travel times by 0.6% on average. k ±20% moves them by about 3%, base congestion ±20% by 10–13%.
- **Places:** 4 936 named places on `data_ub_full` (`data_ub_full/places.csv`; `data_osm` has 4 787). Snap distance: median 38 m, p95 140 m, max 1 329 m. 193 places have `snap_warning` (> 150 m). Full audit: `results/week16_places_audit.csv`.

> **Correction (Week XV claim).** Week XV said k could be calibrated from about 240 trips. That figure came from the 15-node demo graph with **idealised, synthetic** trips, where each trip's time was the expected time plus 5% noise.
> Real trips each meet a random congestion level, and that randomness hides k. On the real OSM graph, with such realistic synthetic trips, k needs **480+ trips**: even 480 trips did not recover it exactly.
> 100–200 real trips are enough to *check* the assumptions (cross-validated RMSE and bias), not to fit them.

## 3D drive view

`city3d.py` writes one HTML file (plain WebGL, no libraries, works offline) in which a car drives from A to B through the 3D city at the speeds the Bayesian network expects:

```
python3 city3d.py --from "Sukhbaatar Square" --to airport --depart "2026-12-09 08:15" --weather snow --open
```

- **Streets** are coloured by congestion (green free → red jammed); "3D congestion" lifts them by it.
- **Modes** (keys 1–4): *Bayes* drives every street at its expected time Σ P(c)·t(c), "how fast you should be able to go"; *low / medium / high* recolour the city and use that level's fastest route; *Random day* draws one level from P(C).
- **Panels:** the evidence, P(demand), P(congestion), minutes per mode, the live speed and street name, and a speed profile (speed limit vs expected speed; click it to jump).
- **Cameras:** follow the car, free orbit, top view. URL options such as `city3d.html?mode=high&cam=follow&t=12` open a given view.
- **From the visualizer:** the "3D drive in the browser" button opens the same page for the current route and evidence.

The page says so too: the probabilities are ASSUMED, and the place blocks show the place *type*, not real building heights.

## Calibrating with real trips

1. **Copy the template:** `cp trips_template.csv trips.csv`.
2. **Record each car trip.** The quickest way is one command per trip:
   ```
   python3 log_trip.py --from "Sukhbaatar Square" --to airport --minutes 34 --weather snow --depart "2026-12-09 08:15" --congestion red
   ```
   It accepts a place only when the name is unambiguous (otherwise it lists candidates and records nothing), stores the place **id**, shows the model's prediction next to your time, and refuses a time far outside the route's possible range unless `--force` (usually a wrong place or a stop on the way).
   `--dry-run` checks without writing; `python3 log_trip.py --summary` shows how many trips each situation (day × time × school) has, so you can see which ones still need trips.
   Or edit the CSV by hand as `origin,destination,departure,weather,minutes,note[,congestion]`:
   - Origin and destination can be a place name (check it with `--search`), a place id or a node id.
   - Departure is local time, `2026-12-07 08:20`.
   - Minutes is the driving time, measured with a stopwatch or the phone's maps history.
   - The optional `congestion` column is `low|medium|high` or the map app's colour `green|orange|red` at departure.
3. **Check the calendar** for the years of your trips. `holidays.csv` (`date,name,kind,status,source_url,note`; kind `holiday` or `workday` for a working Saturday) and `school_breaks.csv` (`start,end,name,status,source_url,note`) cover 2026 and the 2026–2027 school year.
   Rows marked `unverified` (the 2027 lunar holidays) are ignored unless `CALENDAR_UNVERIFIED=1`. Confirm them and change the status.
   The app warns on stderr if a file is empty or has no dates for the departure's year.
4. **Find where the assumptions are wrong:** `python3 check_trips.py trips.csv --out results/trip_check.csv`.
   It compares every trip with the assumed model's prediction and splits the error by situation (day type, time, school, weather, weekday, Friday evening, Nov–Feb, near the centre, trip length, share of local streets, congestion seen).
   A situation is **FLAGGED** only when it differs from the other trips by more than 5% and stays significant after a Holm correction for testing ~28 groups; each flag comes with advice (learn a table, add a variable, or fix base congestion / k).
   `python3 check_trips.py --synthetic hidden_var` runs it on SYNTHETIC trips with known planted causes, to see what it can and cannot find (ANALYSIS.md §8).
5. **Run** `python3 calibrate.py trips.csv --data data_ub_full --save results/calibration.json`.
   It learns the CPDs (EM), prints 5-fold cross-validated RMSE and MAE against the baselines and the old network, and saves the JSON.
   k is fitted only with 480 or more trips (`--fit-k auto`; use `--fit-k yes` to force it), because with fewer trips fitting k made held-out errors worse in the synthetic study.
6. **Use the result:** `python3 app.py --data data_ub_full ... --cpd results/calibration.json --k-file results/calibration.json`.

What the synthetic studies say about measuring (`results/week16_learning_curve.csv`, `week16_k_recovery.csv`, `week16_sensitivity_summary.csv`):

- **Measure base congestion first.** It is the guess with the largest effect.
  Drive or time a few main roads per road class outside the peaks, or read the map's "typical traffic" colours.
- **Use the first 100–200 trips to *check* the assumed tables.** Compare cross-validated RMSE and bias between the assumed and the learned network.
  In the synthetic world, learning only beat a reasonable prior at about 2 000 trips, because the trips spread over many situations (36 weather × time × day × school combinations).
- **Spread trips over situations:** workday mornings and evenings, weekends, school breaks.
  Include trips on small (tertiary) streets and on ring or bypass roads, otherwise k cannot be identified.
  Even 480 trips did not pin k down when every trip meets a random congestion level.

### Comparing with Google Maps

`google_compare.csv` lists 8 route/time rows. For each, open Google Maps → Directions → "Depart at" that date and time, and write Google's "typically X-Y min" range into `google_min` / `google_max` by hand (do not download anything). Then:

```
python3 compare_google.py google_compare.csv --out results/google_compare_result.csv
```

It prints the model's minutes next to Google's range, how many rows fall inside the range, and the mean gap overall, at peak vs off-peak and on workdays vs weekends. Google's numbers are its own prediction, not a measurement: keep them out of `trips.csv`.

### Calibrated to published UB speeds (optional)

`ub_published.py` fits the model to measured, published Ulaanbaatar speeds:
- a 2013 GPS study, by road type and time of day;
- 24 GPS car runs from JICA's 2022 report, on three corridors through the centre at the 2019–2020 morning and evening peaks.

It checks the result on published figures it did not use: JICA's off-peak runs and slow sections, ADB's central Peace Avenue speed, and the 2026 congestion study's hourly pattern. Sources with links are in `published_sources.csv`. The current parameters are v2; v1 is kept in `results/published_calibration_v1.json`.

```
python3 ub_published.py                                   # fit v1 + v2, JICA run table, held-out checks, cross-validation (~1.5 min)
python3 app.py --data data_ub_full --from-place "Сүхбаатарын талбай" --to-place "Хүннү молл" --depart "2026-12-23 18:00" --published
python3 compare_google.py google_compare.csv --published  # both models next to Google's numbers
```

On the 24 measured JICA runs, the mean error is:

| Model | Mean error |
|---|---|
| Week XVI | 95 % |
| v1 | 16 % (it never saw the runs) |
| v2 | 12 % (each corridor held out in turn) |

Summer and winter repeats of the same run differ by about 11 %, so 12 % is close to the best these runs allow.

Known weak spots of v2:
- **The very centre:** v2 is too fast around Sukhbaatar Square (about 13–16 km/h where 5–8 were measured).
- **Weekends:** they come out too slow.

The default model is unchanged; `--published` is opt-in. See ANALYSIS.md §11–12. On `data_osm`, `--published` uses that graph's own refit (`results/rl_world_params_data_osm.json`) and says so on its first line. The default parameters were fitted on `data_ub_full` and came out 23 % too fast on `data_osm` (ANALYSIS.md §13.16).

### Reinforcement-learning router (experimental, simulated)

`rl_router.py` trains a Q-learning router in a traffic simulator built from the v2 calibration (on `data_osm`, for 8 popular destinations). `rl_experiments.py` reproduces every study. All of its minutes are **synthetic**. It cannot know more about real UB than v2 does.

```
python3 rl_experiments.py train      # ~30 min per destination; agents go to results/rl13_agents/ (git-ignored)
python3 app.py --rl --from-place "Зайсан" --to-place "Сүхбаатарын талбай" --depart "2026-12-23 19:10"
```

In the simulator it stays at the exact time-dependent optimum, but only because it is started there. Learning from scratch failed: after 700 rounds it was still 17–19 % too optimistic, with 70–78 % of trips looping. It picks the same routes as the current system: trip times within 0.01 % (simulated). Results and limits: ANALYSIS.md §13. It is kept as a documented negative result, not as the router.

### Time-dependent routing (`--td`)

With `--published --td`, each street is timed at the clock minute the car reaches it, not at the departure minute. This uses time-dependent Dijkstra (`search.td_dijkstra`) on the calibrated 10-minute table. It also prints the snapshot route's time for comparison.

```
python3 app.py --data data_ub_full --published --td --from-place "Зайсан" --to-place "Сүхбаатарын талбай" --depart "2026-12-23 17:00"
python3 td_experiments.py all        # FIFO check, td_exact agreement, 2,400 simulated trips, 24 JICA runs (in-sample and held out)
```

The routes are practically the same as before (simulated: trip times −0.008 %). The arrival-time estimate is better when the trip crosses a change in the daily profile. Simulated: error 3.65 → 3.52 min overall. Real: on the 24 JICA runs, with each corridor held out of the calibration (`td_experiments.py jica-loco`), the speed error falls from 14.8 % to 11.7 % on `data_ub_full`. The gain is all in the evening runs; mornings are unchanged. Results: ANALYSIS.md §13.13–13.15.

**Busy roads (§14).** On the 24 real JICA runs, with each corridor held out, the model is not too fast on busy roads: busy runs +1.6 %, slightly too slow. It is too fast only on the 5 hand-picked slowest sections. A tested busy-road slowdown made held-out predictions worse and was rejected. It stays available for re-tests only: `--speed-correction results/speed_correction14_busy.json`, which prints a warning. `python3 speed_diag.py all` reruns the diagnosis. §14.4 lists the real trips still needed, with a `log_trip.py` checklist.

## Experiments, reports, tests

```sh
python3 experiments_week15.py     # E1-E3: UCS vs A* on OSM, route changes, E[t] vs t(E[c])  (~20 s)
python3 experiments_week16.py     # E4-E9: synthetic CV, learning curve, sensitivity, k recovery, places, non-network worlds (~13 min)
python3 make_final_week16.py      # final deck UBT_final_week16.pptx/.pdf + final_report_week16.pdf
python3 run_tests.py              # all suites
python3 places.py build --data data_ub_full   # rebuild places.csv from data_osm_raw/
```

Older weekly decks: `make_progress_week13/14/15.py`. Notes per week: `NOTES_week13/14/15.md`, `NOTES_ub_map.md`.
Week XVI analysis and decisions: `ANALYSIS.md`.

## Limitations

- **No measured trips or congestion data.** All CPDs, base congestion, k, Δ and traffic-light waits are assumptions.
  The sensitivity study shows that **base congestion** is the guess that moves routes and times most (about 10–13% time change for ±20%).
  The CPDs move them far less (about 0.6% on average for random ±20% changes).
- **Synthetic validation only.** The main test worlds (E4) share the model's structure. In worlds that don't (E9), the structural gain is a few seconds and not always significant.
- **Expected gains are small.** On synthetic trips, the random congestion level each trip meets dominates the error. Even the true model only improves RMSE by about 10% over "no network". The Week XVI network gains about 5 s (3%) over Week XIII.
- **Trip counts.** Learning helps only at about 2 000 trips, and k needs 480+ realistic trips. 100–200 real trips can only check the assumptions.
- **Not modelled:** turn restrictions, turn delays, parking, and incidents.
- **Calendar:** 2026 and the 2026–2027 school year are filled from sources. The 2027 lunar holidays (Tsagaan Sar, Buddha's and Chinggis Khaan's birthdays) are marked `unverified` and not used.
  The January–May 2026 school breaks (2025–2026 school year) are not in the file, so trips on those days count as school term.
- **Place data:** OSM coverage of small places is uneven. Many "supermarkets" are small kiosks, and some names are only in Mongolian.

---

## Монгол товчлол

**Улаанбаатарын маршрутын хайлт** нь OpenStreetMap-ийн бодит замын граф дээр UCS ба A* алгоритмаар хамгийн хурдан / богино маршрут олдог. Цаг агаар, цаг, гараг (ажлын / амралтын өдөр), сургуулийн улирлаас хамаарах түгжрэлийг Байесийн сүлжээгээр тооцдог.

- **XVI долоо хоногт нэмэгдсэн:**
  - **Байесийн сүлжээ:** шинэ хувьсагчид нь гараг (D), сургуулийн улирал (S) ба далд "эрэлт" (R). 21 CPD мөрийг гараар шалгаж болно.
  - **Сургалт:** аяллын хэмжсэн хугацаанаас EM болон Дирихлегийн өмнөх тархалтаар суралцана.
  - **Аргын шалгалт (синтетик өгөгдөл):** cross-validation (RMSE, MAE) ба ±20% мэдрэмжийн шинжилгээ. Ашиг бага: 3.04 → 2.95 мин (≈ 5 секунд, 3%).
  - **Газрууд:** ≈4900 нэртэй газар (автобусны буудал, галт тэрэгний буудал, дурсгалт газар, сургууль, эмнэлэг …). Монгол, англи нэрээр нь хайж (`--search`), эхлэл / төгсгөл болгоно (`--from-place`, `--to-place`).
  - **Калибровк:** `trips.csv` файлаас тооцно (`calibrate.py`).
- **Залруулга:** XV долоо хоногийн «k-д ~240 аялал хангалттай» гэсэн дүгнэлт жишээ граф, идеал синтетик аялал дээр гарсан; бодит OSM граф дээр бодитой аялалтай k-д 480-аас олон аялал хэрэгтэй.
- **Анхаар:** CPD, суурь түгжрэл, k нь **таамаг утга** юм. Хэмжсэн аялал одоогоор байхгүй тул алдааны бүх тоо **синтетик** өгөгдөл дээр гарсан (аргын шалгалт, бодит нарийвчлал биш). Бодит аялал хэмжиж `trips.csv`-д оруулбал загварыг бодит байдалд тааруулна.
- **Суулгах:** Python 3.10+, нэмэлт сан шаардлагагүй. `python3 run_tests.py` — бүх тест.

Map data © OpenStreetMap contributors, ODbL 1.0.
