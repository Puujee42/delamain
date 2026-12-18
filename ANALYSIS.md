# Week XVI analysis: Ulaanbaatar route search

Written on 2026-12-03, before any Week XVI change. Section 6 records what was done afterwards.

## 1. What exists

| Group | Files | What they do |
| --- | --- | --- |
| Graph + search | `graph.py`, `search.py` | Loads `nodes.csv` / `edges.csv` into a directed graph. Edge time is `dist / (speed · (1 − 0.7c)) · 60`, plus a traffic-light wait if the data has a `signals` column. UCS and A* are in `search.py`. A* uses h = straight line / max road speed (70 km/h on the city and OSM graphs, 80 on `data_ub_full`), plus ALT landmark bounds where `landmarks.csv` exists. |
| Bayesian network | `traffic.py` | P(W) · P(T) · P(C \| W, T): weather (clear/snow/rain), time (off-peak/morning/evening peak), city-wide congestion level (low/medium/high). Inference is exact enumeration (27 entries). The level shifts each road: `c = clip(base + k·Δ_level, 0, 0.95)`. k is per road class (local 1.5 / main 1.0 / arterial 0.5). The edge weight is t(E[c]) or E[t]. |
| CLI | `app.py` | `--from/--to` take node ids only. Also `--algo`, `--cost`, `--compare`, `--list`, `--data`, `--weather`, `--time`, `--road-class`, `--expected-time`, `--k-file`, `--roads`, and an interactive menu that takes ids only. |
| Calibration | `calibrate.py` | Grid search over k (10³ candidates) by RMSE against trips (`from,to,weather,time,observed_min`). `--demo` is a synthetic recovery study. |
| Experiments | `experiments.py` (XIV A–D), `experiments_week15.py` (E1–E3), `scale_test.py` (64-node grid) | Write to `results/`. |
| Data builders | `osm_to_graph.py`, `make_ub_graph.py`, `fetch_osm_ub.sh` | Turn the OSM files into graphs. `fetch_osm_ub.sh` is the only script that uses the network. |
| Visualizer | `visualizer.py`, `viz_tabs.py`, `viz_trace.py` | Tk/matplotlib GUI. |
| Tests | `search.py`, `traffic.py` (`run_tests()`), `test_week13/14/15.py`, `test_visualizer.py`, `test_ub_graph.py`, `run_tests.py` | 7 suites. |
| Reports | `make_progress_week13/14/15.py` → `UBT_progress_week1X.pptx` + `progress_week1X.pdf` | Each fills the Week XII deck template (XML editing) and exports with LibreOffice. |
| Data | `nodes.csv`/`edges.csv` (15-node demo city), `data_scale/` (64-node synthetic grid), `data_osm/` (1852 nodes, main roads), `data_osm_wide/`, `data_osm_all/` (all streets), `data_ub/`, `data_ub_m/`, `data_ub_l/` (53/130/257 stations), `data_ub_full/` (25 810 junctions, 535 stations), `data_osm_raw/` (raw OSM downloads) | See section 3. |

## 2. Baseline (2026-12-03, before any change)

- **Tests:** `python3 run_tests.py` gives 7/7 suites passed (54 s, `/usr/bin/python3` 3.14.10).
- **E1, UCS vs A\* on `data_osm`** (500 random pairs, seed 15, road-class model):

  | Condition | Time: UCS / A* nodes | Dist: UCS / A* nodes | Same optimal cost |
  | --- | --- | --- | --- |
  | default | 924.4 / 586.8 (−36.5%) | 924.1 / 263.6 (−71.5%) | 1000/1000 |
  | clear + off-peak | 924.5 / 547.6 (−40.8%) | 924.1 / 263.6 (−71.5%) | 1000/1000 |
  | snow + evening peak | 924.5 / 639.0 (−30.9%) | 924.1 / 263.6 (−71.5%) | 1000/1000 |

- **E3, E[t] vs t(E[c])** (road-class model): E[t] is on average +1.92% to +4.6% higher, at most +11.65%. The route differs for 0% (city), up to 8.4% (64 nodes) and up to 10.2% (OSM) of pairs. UCS == A* everywhere.
- **E2, routes changed vs clear + off-peak (OSM):** 10.2–16.6% with the uniform model, 33.4–40.8% with the road-class model.
- The run reproduced the Week XV numbers exactly; only the ms timings changed. `results/` was copied to `results_before_week16/` first.

## 3. Which data is real and which is synthetic

| Item | Status |
| --- | --- |
| OSM positions, street shapes, lengths, road class, one-way, names, traffic lights, places, bus stops (`data_osm*`, `data_ub*`) | **Real** (OpenStreetMap, ODbL, downloaded 25–26 Nov 2026) |
| Speed limits | Real where OSM has `maxspeed`, otherwise the class default (**assumed**) |
| `base_congestion` on OSM graphs | **Assumed** class defaults (`congestion_source = assumed_by_class`) |
| The 15-node city graph (`nodes.csv`, `edges.csv`) | **Unverified / synthetic**: coordinates from memory, lengths = straight line × 1.3, congestion invented |
| `data_scale/` | **Synthetic** grid |
| P(W), P(T), P(C \| W, T), Δ, k, the traffic-light wait | **Assumptions** (expert-style guesses, documented in comments) |
| Trips (`results/trips_synthetic.csv`) | **Synthetic**. No real measured trip or congestion data exists in the folder. |

## 4. Bugs, inconsistencies and gaps found

1. **The calibration study runs on the 15-node demo graph.** `calibrate.py --demo` and `make_progress_week15.py` use `Graph().load()`, the unverified 15-node graph. The Week XV statement that k_local needs ~240 trips comes from that toy graph, not from the OSM graph.
2. **Calibration predicts with t(E[c]),** because it uses the `apply_conditions` default. The app can also use E[t], so the two use different predictors.
3. **The trip format has no departure time.** Trips need a node id and a pre-bucketed time. A trip measured with a phone (date, clock time, place name) can't be entered directly.
4. **P(T) is the share of a 24 h day,** not the share of trips. When the time is unknown, a random trip is assumed to be off-peak 75% of the time, but more trips happen at peak. This is kept for backward compatibility and noted.
5. **Two assumptions pull in opposite directions.** On the OSM graphs, tertiary ("local") roads have a lower assumed base congestion (0.35) than primary roads (0.55), but the highest sensitivity (k = 1.5). This can only be resolved with measurements.
6. **There is no place search.** `data_ub_full` has 535 stations, but the CLI takes ids only. Many OSM names (shops, schools, kindergartens, hotels) are not reachable by name. Names mix Mongolian and English for the same street or place.
7. **Unstable ids.** P… and B… station ids can change on re-download (already noted in `NOTES_ub_map.md`).
8. **Housekeeping:**
   - 34 `__pycache__` files are tracked in git, and there is no `.gitignore`.
   - `README.md` is one line. There is no `requirements.txt`, only `requirements-dev.txt`.
   - `python3` in this shell is now `/usr/bin/python3` (3.14), which has no pytest, so `python3 -m pytest` fails. `run_tests.py` works.
   - `results/week15_osm_search.csv` is rewritten with new ms timings on every run, which leaves git dirty.
   - `app.py` and `calibrate.py` open JSON files without closing them.
   - Root `summary.csv`, `bayes_check.csv`, `out/` and `test.osm` are stale Week XI–XII leftovers. They are kept as they are and not deleted.
9. **Tools missing:** `pgmpy` and `python-pptx` are not installed. `scipy` is missing.

## 5. Plan and decisions

**Step 1, Bayesian network (new module `traffic_bn.py`; `traffic.py` stays as the Week XIII–XV model so every old number and test stays valid).**
- **Added variables**, each derivable from the departure date and time, with no new data source:
  - **D, day type:** workday / weekend-or-holiday (weekday + a fixed list of Mongolian public holidays, extensible by file).
  - **S, school term:** in term / school break (Mongolian school year Sep–May; break dates are editable).
  - **T:** stays the same peak bucket as before, now derived from the clock time.
- **Structure:** demand R ∈ {low, normal, high} depends on T, D, S (12 rows), and congestion C depends on R and W (9 rows). This gives 21 hand-checkable rows instead of the 36 rows of a flat C | W, T, D, S table.
- **Rejected variables:**
  - **Season:** it acts through weather, and W is observed.
  - **Central-zone flag and road class:** road class already enters through k. A zone effect cannot be told apart from k and base congestion without measured data.
- **Prior CPDs:** the workday / term rows are fitted so that the network reproduces the old P(C | W, T) as closely as the 2-stage form allows. The remaining rows follow written rules (weekend and school break → less demand). All of them are labelled as assumptions, and a warning is printed when no real data was used.
- **Learning:** EM with Dirichlet priors (MAP), because both R and C are hidden and trips only give a travel time. Observation model: measured minutes ~ LogNormal(log t_C(route), σ).
- **No pgmpy.** It is not installed, and the existing standard-library enumeration is small and checkable by hand. That keeps the project offline and dependency-free.
- **Evaluation:** 5-fold cross-validation, RMSE and MAE in minutes. Models compared:
  - no network (base congestion);
  - old network with prior CPDs;
  - old network learned;
  - new network with prior CPDs;
  - new network learned.

  There are no real trips, so it runs on **synthetic** trips from a known "true" model. A control world without day/term effects checks that the new model does not overfit. All of this is labelled synthetic.
- **Sensitivity:** every CPD entry is perturbed by ±20% (systematic "worse/better" plus 30 random draws). Also k ±20% and base congestion ±20%, for comparison. The measure is how many routes change and how much the times change.

**Step 2, places (`places.py`).**
- No download is needed: the local OSM files already cover the whole city (bbox 47.80–48.00 N, 106.65–107.15 E) with every street. Network access was therefore not attempted.
- Named places come from `ub_places.json`, `ub_places_more.json` and `ub_stops.json`: bus stops, stations, amenities, tourism, malls, supermarkets, leisure and historic places.
- name:mn and name:en are both kept. Display prefers the Mongolian name and falls back to English. Duplicates (same name and type within 150 m) are merged.
- Each place is snapped to the nearest node, with the distance stored. `places.csv` is written as a **new file** next to the graph data for the real OSM graphs `data_osm/` and `data_ub_full/`. The 15-node demo graph is skipped on purpose: real places snapped to invented coordinates would mislead.
- New `app.py` options: `--places`, `--search`, `--from-place`, `--to-place`. The interactive menu lists places by type.

**Step 3, calibration.** `calibrate.py` reads the new `trips.csv` (origin, destination, departure, weather, minutes). Origin and destination can be node ids, place ids or place names. It fits k by alternating grid search with routes held fixed, then EM for the CPDs. It reports k error for 60/120/240/480 **synthetic** trips on the real OSM graph, which fixes issue 1. The old trip format and API keep working.

**Step 4.**
- `.gitignore`, `requirements.txt`, docstrings, a README (English plus a Mongolian summary) and `experiments_week16.py`.
- The final deck is built from the same template (`make_final_week16.py` → `UBT_final_week16.pptx`, `final_week16.pdf`). The written final report is `final_report_week16.pdf`, in Mongolian.
- No original data file is overwritten; new files only. Nothing is committed to git.

## 6. Outcome (end of Week XVI)

All numbers come from `results/week16_*.csv`. They are produced by `experiments_week16.py`, which is seeded and therefore reproducible.

### Before and after

| What | Before (Week XV) | After (Week XVI) |
| --- | --- | --- |
| Test suites | 7/7 pass | 9/9 pass (+ `traffic_bn.py`, `test_week16.py`) |
| UCS vs A\* on `data_osm` (500 pairs) | 924 / 587 nodes (time), 924 / 264 (dist), 1000/1000 optimal | Unchanged: search code untouched. UCS == A\* also under the new network (tested). |
| E[t] − t(E[c]) | +1.9 … +4.6% | Unchanged |
| Network | 3 variables, 9 CPD rows | 6 variables (+ day type, school term, latent demand), 21 rows. P(D), P(S) counted from the calendar. |
| Learning | k only (grid, on the 15-node demo graph) | EM / Dirichlet MAP for all CPDs, plus k (fast fixed-route grid) on the real OSM graph; optional observed level per trip |
| Places | 535 stations on `data_ub_full`, id input only | 4 936 named places (`data_ub_full`), 4 787 (`data_osm`). MN + EN names, fuzzy search, `--from-place` / `--to-place`, browse by type. |
| Trip input | `from,to,weather,time,observed_min` with node ids | `origin,destination,departure,weather,minutes[,note][,congestion]` with place names. The old format still works. |

### Held-out accuracy (E4, **SYNTHETIC**: 480 trips, 5-fold CV, RMSE in minutes)

These are the values from the rerun after the calendar correction (§7.4). The pre-correction values are kept in the note under the table.

| Model | World A: calendar effects exist | World B (control): no calendar effects |
| --- | --- | --- |
| No network | 3.25 | 3.27 |
| Week XIII network, assumed | 3.04 | 2.95 |
| Week XIII network, learned | 3.05 | 2.97 |
| **Week XVI network, assumed** | **2.95** | 3.01 |
| **Week XVI network, learned** | **2.95** | 2.99 |
| Week XVI network, learned + k fitted | 3.00 | 3.05 |
| True model (lower bound) | 2.94 | 2.94 |

Before the calendar correction, World A read: no network 3.27, XIII assumed 3.05, XIII learned 3.06, XVI assumed 2.97, XVI learned 2.96, XVI + k 3.01, truth 2.95. These were the "3.05 → 2.96" figures. The conclusions did not change.

Paired bootstrap 95% intervals (`week16_cv_bootstrap.csv`):

- **World A, XVI against XIII:** XVI is better by −0.08 min [−0.16, −0.01] with assumed CPDs and −0.10 [−0.16, −0.04] when both are learned. Both are significant.
- **World A, gain in plain numbers:** 3.04 → 2.95 min for XIII assumed → XVI learned. That is 0.08 min, about 5 seconds or 3%.
- **Learning vs the assumed CPDs:** −0.00 min [−0.04, +0.04], not significant.
- **Fitting k:** +0.05 [+0.00, +0.10] in World A and +0.06 [+0.01, +0.12] in World B. Both are significantly *worse*.
- **World B:** the new structure is slightly worse: +0.07 min [−0.01, +0.14] (assumed) and +0.03 [−0.03, +0.08] (learned). XVI learned vs XIII assumed is +0.05 [−0.02, +0.11]. None of these is significant.
- **Circularity:** both worlds are generated by a network with the XVI structure (`trips.make_synthetic`). §7.2 repeats the test on worlds that are not.

**Reading.** Most of the error comes from the random congestion level each trip meets, which no model can know. The whole gap between "no network" and the true model is only about 0.3 min.

- **Structure:** the calendar structure gets almost all of that gap when calendar effects exist, and costs little when they don't.
- **Learning:** learning from trip times did not beat a good prior with 480 trips. The learning curve (E5) shows that it does so at about 2 000 trips.
- **Observed level:** recording the observed congestion level helps only a little.
- **k:** fitting k from a few hundred noisy trips overfits. `calibrate.py` therefore fits k only from 480 trips upward.

### Sensitivity (E6, real OSM graph, 300 pairs × 4 situations)

| Perturbation | Routes changed (mean) | Time change (mean) |
| --- | --- | --- |
| CPDs random ±20% (30 draws) | 2.1% | 0.6% |
| CPDs systematically +20% worse / −20% better | 5.8% / 7.9% | 2.3% / 2.6% |
| k (identical to Δ) ±20% | 8.6–8.7% | 2.8–3.3% |
| Base congestion ±20% | 14–19% | 10–13% |

The CPD "guess" risk is real but small. Even when a route changes, the old route is at most 0.8–1.4% slower.
Base congestion is the assumption to measure first.

### k recovery on the real OSM graph (E7, **SYNTHETIC**, mean |error| over 3 runs, grid step 0.25)

| Trips | Ideal (time = E[t] + 5% noise): local / main / arterial | Realistic (random level + 10% noise): local / main / arterial |
| --- | --- | --- |
| 60 | 0.58 / 0.08 / 0.08 | 0.92 / 0.58 / 0.75 |
| 120 | 0.00 / 0.00 / 0.17 | 0.92 / 0.25 / 0.42 |
| 240 | 0.25 / 0.00 / 0.00 | 0.58 / 0.33 / 0.25 |
| 480 | 0.00 / 0.00 / 0.00 (3/3 exact) | 0.67 / 0.08 / 0.17 (0/3 exact) |

(Rerun values after the calendar correction. Only the realistic rows at 120, 240 and 480 trips moved.)

The Week XV figure of "~240 trips" came from the 15-node demo graph (issue 1).
On the real graph, k is identifiable in the ideal setting. In the realistic setting it is not pinned down even by 480 trips.

### Places (E8)

`data_ub_full`:

- **Counts:** 5 184 named OSM elements → 4 938 after merging duplicates → 4 936 snapped.
  The biggest types are 3 297 supermarkets / kiosks, 401 bus stops, 168 schools, 145 hotels, 134 kindergartens, 121 petrol stations and 102 hospitals.
- **Snap distance:** median 38 m; 90% within 106 m.
- **Names:** 597 places have both a Mongolian and an English name.
- **Stations:** places that are stations use the station's checked serving junction (the airport goes to its access road, not to the nearest street behind the airfield).

### Not done, and why

- **No real accuracy numbers.** There are no measured trips or congestion data in the folder, and none can be measured from here. All accuracy results are labelled SYNTHETIC.
- **pgmpy is not used.** It is not installed. The stdlib implementation keeps the 21 rows hand-checkable (two hand cases, K and L, are in the tests).
- **No new OSM download.** The local files already cover the city. Network access was not attempted.
- **Lunar holidays** (Tsagaan Sar, Chinggis Khaan's birthday) are not built in, because exact dates could not be verified offline. They go in `holidays.csv`.
- **`__pycache__` is still tracked in git.** `.gitignore` was added, but untracking (`git rm -r --cached __pycache__`) changes the index and is left to the owner. Nothing was committed.
- **Original data files were not modified.** New files sit next to them: `places.csv` in `data_osm/` and `data_ub_full/`, `results/week16_*`, and `results_before_week16/`, a copy of `results/` taken before the change.
- **Generated outputs were regenerated** by the final run: `results/week15_*`, Week XIV `results/*` and `data_scale/`, all from the same seeds.

## 7. Follow-up (2026-12-03): claims, circularity, places, calendar

### 7.1 Claims weakened

- **"~240 trips for k" is withdrawn.** It came from the 15-node demo graph with *idealised* synthetic trips: each trip's time is the expected value E[t] under the known model plus 5% noise, so each trip is almost an exact equation for k. Real trips each meet a *random* congestion level, and that randomness dominates the error and hides k. On the real OSM graph with such trips, k is not recovered exactly even with 480 (E7). The wording is now "k needs 480+ realistic trips", and k is fitted only from 480 trips upward. The correction is stated in `calibrate.py`'s output, the deck (k slide), the report (correction box and §5.6) and the README.
- **"Accuracy" becomes "method validated on synthetic data"** everywhere: deck slide title "АРГЫН ШАЛГАЛТ (СИНТЕТИК)", report §5.2, README.
- **The gain is stated in plain numbers:** 3.04 → 2.95 min, about 5 s or 3% (3.05 → 2.96 before the calendar correction). In the world without calendar effects the new network is slightly worse (+0.05 min) and not significantly different.
- **New Limitations slide and report section.** They list:
  - the data is synthetic;
  - the E4 generator shares the model's structure;
  - learning beats the prior only at about 2 000 trips (E5 held-out RMSE: 2.762 → 2.747 at 1 920 trips, no gain at 480 or fewer);
  - k needs 480+ realistic trips;
  - 100–200 real trips can only check the assumptions.

**Decision.** The deck and report pull every number from `results/` at build time (`make_final_week16.py`), so text and CSVs cannot drift apart.

### 7.2 Worlds not generated by the network (E9, **SYNTHETIC**)

`trips.make_synthetic_world` builds trips **without any Bayesian network**. A continuous congestion intensity x ∈ [0, 2] gives the travel time by log-linear interpolation between the low / medium / high route times. There are two worlds; all their parameters are ASSUMED and used only to make test data:

- **hidden_var:** calendar and weather effects, plus three causes the network does not have. They are a trip end within 2.5 km of the centre (+0.7), the heating / smog season Nov–Feb (+0.3), and Friday evening (+0.4).
- **smooth_form:** demand is a smooth function of the clock (peaks at 08:24 and 18:12 that the bucket edges cut through), and x = 2·logistic(·). This is a different functional form, not a mixture of three levels.

The "oracle" row is the generator's own Monte Carlo mean, the best any model could do. Results are 5-fold CV, with k fitted only in the 480-trip run (`week16_cv_independent*.csv`, chart `week16_cv_independent.png`).

| RMSE, min | hidden_var 480 | hidden_var 1920 | smooth_form 480 | smooth_form 1920 |
| --- | --- | --- | --- | --- |
| No network | 2.45 | 2.42 | 1.93 | 2.03 |
| XIII assumed | 2.50 | 2.34 | 1.98 | 1.94 |
| XIII learned | 2.38 | 2.24 | 1.67 | 1.65 |
| XVI assumed | 2.38 | 2.23 | 1.80 | 1.82 |
| XVI learned | 2.34 | 2.20 | 1.59 | 1.59 |
| Oracle (bound) | 1.77 | 1.77 | 1.34 | 1.38 |

Paired bootstrap, XVI learned minus the other model, with 95% intervals:

| Compared with | hidden_var 480 | hidden_var 1920 | smooth_form 480 | smooth_form 1920 |
| --- | --- | --- | --- | --- |
| XIII learned (structure only) | −0.04 [−0.09, +0.01], **not significant** | −0.04 [−0.07, −0.02] | −0.08 [−0.14, −0.03] | −0.06 [−0.09, −0.03] |
| XIII assumed | −0.16 [−0.25, −0.06] | −0.14 [−0.19, −0.09] | −0.40 [−0.52, −0.28] | −0.35 [−0.42, −0.29] |
| No network | −0.11 [−0.26, +0.04], **not significant** | −0.22 [−0.29, −0.15] | −0.35 [−0.50, −0.19] | −0.44 [−0.51, −0.37] |

**Reading.**
1. **Structure.** The calendar structure still helps a little when the data does not come from a network, but only by about 3–5 s. At 480 trips that gain is not significant in the hidden-variable world.
2. **Assumed tables.** The assumed CPDs are biased in these worlds. "XIII assumed" is even worse than "no network". Most of the large XVI-vs-XIII-assumed gap comes from *learning*, which removes the bias, not from the structure.
3. **Against "no network".** In the hidden-variable world, with 480 trips, XVI is not significantly better than no network at all.
4. **Missing causes.** A large gap to the oracle remains (2.34 vs 1.77). Causes the network does not have (centre, month, Friday) cannot be learned. A real-data check should look for such residual patterns.

**Decision.** The E4 claim "XVI beats XIII" survives the non-circular test, but only as a small effect. The deck and report present it that way: slide "СҮЛЖЭЭГҮЙ ҮҮСГЭСЭН ЕРТӨНЦ" and report §5.3.

### 7.3 Places audit (E8, `results/week16_places_audit.csv`)

The **4 936** places quoted in the deck and the report come from `data_ub_full/places.csv`. The same raw OSM file gives these counts on each graph:

| Graph | Nodes | Places | Median snap | p95 | Max | > 150 m (`snap_warning`) | > 500 m | Places sharing a node | Largest group |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `data_osm` (main roads) | 1 852 | 4 787 | 153 m | 724 m | 1 498 m | 2 426 | 494 | 4 486 (750 groups) | 31 (N1843) |
| `data_ub_full` (every street) | 25 810 | 4 936 | 38 m | 140 m | 1 329 m | 193 | 9 | 2 596 (950 groups) | 12 (J10555, 12 shops) |
| `data_ub_full_ls` (+ living streets) | 26 109 | 4 936 | 37 m | 127 m | 1 329 m | 156 | 9 | 2 563 (955 groups) | 10 |

By type, on `data_ub_full`:
- **Shops and stops:** supermarket / kiosk 3 297, bus stop 401.
- **Education:** school 168, kindergarten 134, university 55, college 19.
- **Services:** hotel 145, petrol station 121, hospital 102, police 30, library 15, fire station 13, post office 13.
- **Commerce and leisure:** market 56, mall 54, sports centre 44, park 32, attraction 22, museum 20, community centre 18, theatre 11, cinema 9, stadium 4, square 3.
- **Religious and historic:** temple 51, historic 44.
- **Transport and districts:** bus station 27, district 20, railway station 4, airport 1.
- **Other:** 1 each.

**Decisions.**
- **New column.** `places.csv` gains `snap_warning` (`yes` above 150 m). `app.py --search`, `--places`, `--from-place/--to-place` and `places.py search` print a warning for those places. A `places.csv` without the column still loads; the flag is computed on load.
- **Shared nodes are kept.** Most groups are kiosks in the same building. For routing they rightly start from the same junction.
- **Graph size.** `data_ub_full` already uses every drivable way of the local extract (≈ 3 980 km), except:
  - 201 `living_street` ways (26 km). These are real OSM roads, so they were added, but as an **opt-in** graph, `data_ub_full_ls` (`make_ub_graph.py --living-street`). `data_ub_full` is not overwritten because all earlier results use it. Living-street speed 20 km/h and congestion 0.15 are ASSUMED. The gain is small: `snap_warning` places go from 193 to 156.
  - 2 `motorway` ways (11 km, the Airport Expressway). Inside the extract they are one-way dead ends (the ramps and the rest of the road are outside), so they fall out of the strongly connected graph.
- **Beyond the extract.** More coverage needs a larger OSM extract: a wider box, plus `service` / `track` roads for ger districts. This is documented in the README. No roads or places were invented.

### 7.4 Calendar (`holidays.csv`, `school_breaks.csv`)

Sources were found by web search on 2026-12-03 and each row carries `status` and `source_url`. The sources are:
- **ikon.mn articles** reporting government decisions: 3kvg (Tsagaan Sar 2026), 3ohf and 3occ (Naadam 2026 and the law's 10–15 July), 3rft (10 and 26 November 2026), 3q01 and 3p77 (the 2026–2027 school year).
- **Wikipedia**, "Public holidays in Mongolia".
- **officeholidays.com** for 2027.

| What | Dates | Status |
| --- | --- | --- |
| Tsagaan Sar 2026 | 17 Feb (Bituun, by government decision) + 18–20 Feb; working Saturday 28 Feb | verified (officeholidays.com says 17–19, one day off; ikon.mn and Wikipedia agree on 18 = day 1) |
| Naadam 2026 | 10–15 Jul (law) + 16–17 Jul (extra rest days by decision) | verified; the make-up working days were not found |
| Chinggis Khaan's birthday 2026 | 10 Nov | verified (ikon.mn 3rft) |
| Fixed-date holidays 2026/2027 | 1 Jan, 8 Mar, 1 Jun, 26 Nov, 29 Dec | verified |
| Buddha's birthday 2026 | 31 May (a Sunday) | verified by two secondary sources |
| Naadam 2027 | 10–15 Jul | verified (fixed by law); extra days for 2027 not decided |
| **Tsagaan Sar 2027** | 6 Feb (Bituun), 7–9 Feb | **unverified**: one secondary source, no government decision yet |
| **Buddha's birthday 2027** | 20 May | **unverified**: one secondary source |
| **Chinggis Khaan's birthday 2027** | 29 Nov | **unverified**: officeholidays.com says 29 Nov, Wikipedia's table shows 10 Nov |
| School breaks 2026–2027 (UB) | 2–8 Nov; 21–27 Dec (independent study, no class lessons); 28 Dec – 17 Jan; 22–28 Mar; summer from 16 Jun | verified (ikon.mn 3q01, 3p77); the per-grade break table on 3q01 is an image and was not read |

**Decisions.**
- **Unverified rows are not used.** Rows marked `unverified` stay in the file so they can be checked, but they count only with `CALENDAR_UNVERIFIED=1`. The program warns when a departure falls on such a date.
- **Working Saturdays.** `kind = workday` rows (e.g. 2026-02-28) make a Saturday a workday.
- **Built-in rules changed.** Two rules now follow the sources: Naadam is 10–15 July (was 11–15), and the summer break is 16 June – 31 August (was all of June–August), because the school year ends on 15 June.
- **Runtime warning.** Calendar files that are missing, empty, or have no dates for the departure's year give one warning on stderr.
- **Gap.** The January–May 2026 school breaks (2025–2026 school year) were not searched and are not in the file. On those days the 2026 trips count as school term.
- **Consequence.** The calendar change moves the day type of 9 days of 2026 (2.5%) and the school term of 33 days (9%). Every synthetic experiment was therefore rerun, and the E4–E7 numbers in §6 and the reports are the rerun values (§7.1).

### 7.5 Cleanup

- **Python cache.** `git rm -r --cached __pycache__` was run, so the cache files are now untracked; `.gitignore` already covers `__pycache__/` and `*.pyc`.
- **Tests.** All tests pass: 9/9 suites, 170 checks. Of the 7 new checks, 6 cover the calendar (an empty-file warning, a holiday changing the day type, a break changing the school term, working Saturdays, unverified rows, and the sources present in the real files) and 1 covers `snap_warning` and the `--search` warning.
- **Experiment runtime.** `experiments_week16.py` now runs E4–E9 in about 13 minutes.
- **Not committed**, as requested.

## 8. Tools for real trips (2026-12-10): `log_trip.py`, `check_trips.py`

There are still **no measured trips**. These two tools make the first 100–200 trips quick to collect and useful to check; every number below is from **SYNTHETIC** trips.

### 8.1 `log_trip.py` (record one trip)

**Decisions.**
- **No guessing of places.** A trip log is worthless if "x" silently becomes a random school. A name is accepted only when it is a place id, the exact name of one place, the only place of a type ("airport"), or a fuzzy match that clearly beats the runner-up (score ≥ 0.95 and ≥ 0.05 ahead). Otherwise nothing is written and 5 candidates are listed.
- **Store the place id, not the typed text.** Ids survive a rebuild of `places.csv` and read back with `trips.read_trips`.
- **Plausibility check.** A time outside 0.7 × t(low) … 1.6 × t(high) for the route is refused (exit 3) unless `--force`. Such a time usually means a wrong place or a stop on the way. The bounds are wide on purpose: they catch typos, not the model being wrong.
- **Show the prediction.** The prediction under the ASSUMED tables is printed next to the measured time, so whoever logs the trip sees the gap immediately.
- **Coverage summary.** `--summary` counts trips per day × time × school situation, so the data collection can aim for ≥ 10 trips in each.

### 8.2 `check_trips.py` (where is the model wrong?)

**Method.**
- **Residual.** r = 100 (observed / predicted − 1) %, with the prediction from the assumed Week XVI network (or `--model xiii | none`).
- **Groups.** The trips are split into 11 factors and about 28 groups.
- **Test.** For each group, its mean r is compared with the mean of all other trips. The comparison uses Welch's standard error and a normal-approximation 95% CI.
- **Why "vs the rest".** A uniform bias is one problem (base speeds or base congestion). It is reported once, at the top, instead of making every group look wrong.

**Decision: a Holm correction.** The first version flagged a group whenever a bootstrap 95% CI excluded 0 and |diff| > 5%. On SYNTHETIC trips drawn from the assumed network itself (where nothing is wrong), that flagged about one group in every run (seeds 100–104: 4 of 5 runs had a false flag). The final version therefore:
- flags a group only when its Holm-adjusted p < 0.05 **and** |diff| > 5%;
- lists uncorrected hits separately as "possible";
- tests groups only when they have ≥ 10 trips.

**Self-test (SYNTHETIC, `data_ub_full`).**

| World | Trips | Runs | Result |
| --- | --- | --- | --- |
| Assumed network (null) | 200 | 10 (seeds 100–109) | 0 runs with a flag; 7 runs had ≥ 1 "possible" |
| `hidden_var` (§7.2) | 100 | 5 | near the centre flagged 5/5; Nov–Feb 1/5 |
| `hidden_var` | 200 | 5 | near the centre flagged 5/5; Nov–Feb 2/5; one weekday flag (1/5) |

What this means:
- **Large missing causes are found.** The planted +0.7 intensity near the centre, about +15% in time, is found reliably with 100 trips.
- **Medium ones are found only sometimes.** The Nov–Feb +0.3, about +6.5%, is found in a minority of runs at 200 trips.
- **Rare ones are missed.** Friday evening (+0.4) is never tested: 200 random trips contain only about 5 Friday evenings. Testing it needs targeted trips (≥ 10 on Friday evenings).
- **"Possible" is weak evidence.** It appears in most null runs, so it means "collect more trips", not "fix this".
- **A flag says *where*, not *why*.** Groups overlap (Friday ⊂ workday), so a flag on one can reflect another.

**Tests.** `test_tools.py` adds 16 checks: place matching, validation, CSV round trip, CLI exit codes, Welch and Holm by hand, a null case with no flag, a planted +25% Nov–Feb error that is flagged, and a planted +15% uniform error that is flagged as overall bias only.

## 9. 3D drive view (2026-12-11): `city3d.py`

`city3d.py` builds one HTML page in which a car drives the route through a 3D city. It runs at the speeds the network expects, and can switch to the speeds of each congestion level.

**Decisions.**
- **No libraries; offline.** The page is plain WebGL with no three.js or CDN, so a single HTML file works with no internet and from `file://` (ES-module imports from `file://` are blocked in some browsers). The data is embedded as int16 metre offsets in base64: 2.8 MB for the full UB street graph (138k street pieces).
- **"Bayes" speed = expected time per street.** The time of a street is E[t_e] = Σ_c P(c | evidence) · t_e(c), as in `apply_conditions(expected="time")`, and the route is the fastest route on those times. Its speed (length / E[t], with the traffic-light wait included) is the speed you should be able to manage on average. The page also shows the mixture Σ_c P(c) · (fastest route at level c), which is the number `calibrate.py` predicts, and the time at speed limits only.
- **Level modes are exact.** The low / medium / high routes are the `trips.LevelTimes` routes. The city's colours for a level are computed in the shader from each street's base congestion, clip(base + k_class · SHIFT[level]), using the same SHIFT, C_MAX and k as `traffic.py` (tested).
- **No invented buildings.** The graph has no building data, so the blocks are OSM places, and their height shows the place type. The page says so.
- **Same network as the visualizer.** From the visualizer, the page uses the network the map routes with (Week XIII for weather and time only, Week XVI once a day type or school is set) and its road-class toggle (off means k = 1).
- **Honesty.** Every probability is ASSUMED, and the page says so in its side panel.

**Checks.**
- **Tests.** `test_city3d.py` has 18 checks. The Bayes street times equal Σ P(c) t_e(c) after `graph.py` rounding. The level routes equal `LevelTimes`. Times add up to the A* cost. Speeds never exceed the limit. The page has no external references, and its JavaScript passes `node --check`.
- **Visual check.** Headless Firefox screenshots were taken of the overview, follow, 3D-congestion, top, low and high views. Headless screenshots leave out WebGL, so the check copied the canvas into an image first.
- **Not checked.** Smoothness of the animation on a real GPU, and mouse and touch handling, were not tested automatically. Touch gestures are not implemented.

### 9.1 The 3D drive inside the visualizer (`viz_drive3d.py`)

The visualizer has a **3D drive** tab, drawn with matplotlib 3D, so it also works in `--snapshot` and in the headless tests. It uses `city3d.drive_routes`, the same route computation as the browser page, and `visualizer.drive_inputs`, the same choice of network and k as the browser export. A test checks that P(C) and the minutes of every mode are equal in the tab and the page.

**Decisions (speed of a matplotlib 3D animation).**
- **Fewer pieces drawn.** At most 3 500 street pieces are drawn: arterial and main roads first, local streets only within 450 m of a route. Place sticks are drawn only within 700 m of a route. One frame on the full UB graph then takes about 0.18 s.
- **No `axlim_clip`.** matplotlib's clipping of 3D artists (`axlim_clip`) made frames 3× slower (0.53 s). In "Follow car" mode the tab instead hands the collections only the pieces inside the 1.8 km window around the car, at about 0.06 s per frame.
- **The clock uses real elapsed time.** At 60×, one simulated minute passes per real second even when drawing is slow; the car moves in bigger steps instead of falling behind.
- **The window stays responsive.** Each frame is drawn, and then the next tick waits at least 40 ms, so clicks and keys are handled between frames. Measured in the live window, the longest event-loop pass while playing was 0.25 s. Before this change, one pass ran for 6 s.

**Tests.** `test_visualizer.py` covers the tab:
- the tab is drawn on 5 graphs;
- the tab equals the browser page;
- `car_at` gives the start, the end, and a point part-way along at half the time;
- `time_at_dist` inverts `car_at`;
- the colour of every street is ordered low ≤ Bayes ≤ high;
- follow mode draws only pieces inside its window;
- the snapshot has 8 PNGs.

The live tkinter window was also driven on a real display: play at 300×, follow, Random day, and stopping when you leave the tab.
