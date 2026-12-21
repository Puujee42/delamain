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

## 10. Comparing with Google Maps (`compare_google.py`)

- **Purpose:** a quick outside check of the assumed model while no measured trips exist. Google Maps' travel-time estimates are learned from real phone GPS data, so they are the closest available stand-in for real UB traffic.
- **Decision: by hand only.** The user writes Google's "typically X-Y min" range (Directions → "Depart at") into `google_compare.csv`. Nothing is downloaded from Google: their terms forbid scraping, and the API terms limit storing results.
- **Decision: a separate file, never `trips.csv`.** Google's numbers are a prediction, not a measurement, so they must not be used to train the network.
- **Model settings:** Week XVI network (assumed CPDs), road-class k, expected street times E[t] (the 3D view's "Bayes" mode), weather `clear` by default because Google does not know a future day's weather.
- **Routes:** 4 routes whose places snap within 150 m of a road (the airport, 1 033 m away, was left out on purpose), each on Wed 2026-12-23 08:15 (workday, morning peak; school break by our calendar) and Sat 2026-12-26 12:00 (weekend, off-peak).
- **Output:** model minutes and km, Google's middle, gap (model − middle, minutes and %), inside-range flag, and mean gaps for peak / off-peak and workday / weekend.
- **Status:** the Google columns are empty: no Google numbers have been collected yet. The deck's "Google Maps" slide shows the model's minutes with [__] placeholders for Google's.
- **Tests:** 3 checks in `test_tools.py` use a stub model and test values (not real Google estimates) for the arithmetic.

## 11. Calibration to published Ulaanbaatar speeds (`ub_published.py`)

**Why.** All traffic numbers were assumed, and the simulation looked too fast. A web search found published, measured UB speeds (sources with links in `published_sources.csv`). They show two errors in the Week XVI model:
1. **Too fast.** speed = limit × (1 − 0.7c) never falls below 33.5 % of the limit (about 20 km/h on a 60 km/h road). The published peak speeds are 8.9 km/h city-wide (2021) and 5–8 km/h on central Peace Avenue.
2. **Wrong time pattern.** Week XVI makes the morning the worst time and lumps midday with night as "off-peak". The GPS study and the 2026 congestion study show the evening worst, midday heavy and night light.

**Decisions.**
- **Opt-in, nothing overwritten.** The Week XVI model stays the default; `app.py --published` and `compare_google.py --published` use the calibrated model. Parameters are in `results/published_calibration.json`.
- **Targets = shape from the 2013 GPS study, level from the 2019–2021 city figures.** GPS2013 Table 3 (November weekday + weekend, road categories 1, 4, 5, 6, four time windows = 32 numbers) × level factor 0.781 (mean of 8.9 / 11.2 and 13 / 16.9). Categories 2–3 (ger-district roads) and the one-day December column are left out.
- **GPS categories → OSM:** 1 = main road within 300 m of a market or mall; 6 = trunk or ≥ 70 km/h; 4 = primary; 5 = secondary / tertiary. Lanes are not in the data, so this is approximate.
- **Fitted (11 numbers):** speed slope a, centre boost (full within 2 km of Sukhbaatar Square, 0 beyond 5 km), market boost, and a demand mean for 4 time bands × 2 day types. Finer time bands: night 22–06, morning 07:30–10, midday 10–17, evening 17–20:30, with half-and-half shoulders. P(C | R, W) stays the Week XVI table (assumed). The school-break shift (−0.2) is assumed.
- **Not training on Google.** The 2026 study's data came from Google's typical-traffic layer; only its published findings are used, as held-out checks. ESCAP 2024 ("central speed 10 → 25 km/h after ITS", no method) disagrees with the 2019–2021 figures and is reported, not used.

**Result (data_ub_full).**
- **Fitted:** a = 0.95 (the grid's top: minimum speed about 10 % of the limit), centre boost 0.30, market boost 0.00. Demand: morning workday 0.3, midday 1.4, evening 2.0, night 0.0; weekend midday and evening 2.0.
- **Fit:** mean |error| against the 32 targets 117 % (Week XVI) → 38 %; RMS log error 0.80 → 0.42.
- **Cross-validation, one road category held out:** 117 % → 42 % on the unseen category (cat 1: 39 %, cat 4: 14 %, cat 5: 46 %, cat 6: 71 %). The model generalises across road types, poorly to trunk roads (cat 6, whose GPS numbers swing from 57 to 9 km/h).
- **Held-out checks:**
  - Central Peace Avenue at peak: 18.5 km/h before → 8.9 km/h after (published 5–8): NEAR, not inside.
  - Evening slowest band, weekdays slower than weekends, centre slower than beyond 5 km: pass after (and before).

**Limits.**
- The sources are few and old: GPS2013 is 3 cars, one day per condition, before car numbers tripled.
- The level factor assumes the 2013 pattern scaled uniformly to 2019–2021.
- The weekend demand (2.0 at midday) comes mainly from market roads on one Saturday and may be too high for the whole city.
- Night speeds are scaled by the same factor, although the 2021 average is probably a daytime figure.
- Nothing here is trip-level truth. It makes the model agree with published averages, and single routes can still be far off. Google's numbers (`compare_google.py --published`) or measured trips are the next check.

## 12. Calibration v2: modern GPS runs, per-road-type learning, daily profile

**Why.** v1 (§11) fitted 2013 GPS averages scaled to 2019–2021 city figures. It had no route-level test, and its largest errors were structural: trunk roads were assumed to swing least (k = 0.5), while the GPS data shows they swing most (57 → 9 km/h).

**New data (web search).**
- **JICA2020 runs.** JICA Study Team, *basic study on strengthening UB's road transport infrastructure*, final report (Mongolian, 2022), Table 3.13: GPS car runs on 3 corridors of 15–16 km through the centre, 2019-12-05 and 2020-09-17 (Thursdays), from 07:00 and 17:00, both directions. That makes 24 route-level measurements, 7.2–18.4 km/h.
- **JICA2021 off-peak runs.** The same report, Table 3.15: off-peak runs at 15:00–17:00 on 7 corridors.
- **Highlighted slow sections.** Figures 3.45–3.46 mark the slowest sections, among them Dilav Khutagt Jamsranjav Street and Peace Avenue into Sukhbaatar Square.
- **Older JICA survey (2009).** A route survey found central Peace Avenue sections at 6–14 km/h. It was not used.

**Placing the corridors on the graph.**
- **Tracing.** The corridors were traced from the report's map (Table 3.12), placed by two road junctions, and routed on main roads, with non-main streets counted at 1.6× their length.
- **Map scale.** One map scale was chosen so that the routed lengths match the published ones: they come out 13.7–15.3 km against 15.2–15.9, within 12 %.
- **Uncertain leg.** Corridor 2's last leg is ambiguous on the map: Narny road, as used, or Peace Avenue into the square. On Peace Avenue it routes 16.8 km against 15.2, and the held-out error becomes 14.1 % instead of 11.9 %. That range is the reconstruction uncertainty.

**Model v2 (everything else as v1).**
- **Per road type (GPS2013 categories 1/4/5/6):**
  - a sensitivity multiplier κ (prior 1, sd 0.5);
  - a base-congestion offset β (prior 0, sd 0.15).
  Other streets keep the assumptions.
- **Level 2013 → 2019–21 is learned,** with prior 0.781 and sd 0.10. The JICA runs pin the absolute level.
- **Smooth daily profile instead of hard bands:** linear between anchors taken from published statements:
  - JICA's report: morning peak from 07:00;
  - ISDE2026: worst hour 18:00, peak period to 19:00.
  GPS2013 cells are evaluated as averages over their real measurement windows.
  Note: this change was made after seeing that runs starting at 07:00 came out too fast and runs after 19:30 too slow. The anchors are from the sources, but the decision was not blind.
- **Loss:** squared log errors weighted by noise, plus the priors:
  - GPS2013 cells: σ 0.35 (one car, one day);
  - JICA runs: σ 0.15 (summer vs winter repeats of the same run differ by sd 0.16 in log).
- **Optimiser:** a bounded pattern search (no scipy), started from v1.

**Tests (all on data_ub_full; `results/published_validation.json`, `results/jica2020_runs.csv`).**

| Mean \|error\| | Week XVI | v1 | v2 |
|---|---|---|---|
| 24 JICA2020 runs | 95 % (bias +95 %) | **16.2 %, never saw them** (bias +0 %) | **11.9 % leave-one-corridor-out** (bias −1 %); 11.1 % in fit |
| 32 GPS2013 cells (in fit) | 117 % | 38 % | 29 % |
| GPS2013, one road type held out | — | 42 % | 47 % |

- **Noise floor.** Summer and winter repeats differ by about 11 %, so v2's held-out 11.9 % is about as good as these runs allow.
- **v2 fitted on GPS2013 only** gives 17.8 % on the JICA runs, worse than v1. On the old one-car data alone the extra freedom overfits. The modern runs are what make v2 better.
- **Learned values:**
  - κ: trunk 1.53 and market roads 1.42 (more sensitive than assumed); primary 1.13; secondary 1.08.
  - Level: 0.798.
  - a: 0.969.
  - Centre boost: 0.11 (v1: 0.30).

**Held-out checks (published figures in no fit).**

| Check | Week XVI | v1 | v2 |
|---|---|---|---|
| JICA2021: central corridors, weekday 15–17 h, 14.7 km/h (runs 9.0–23.1) | 26.8 FAIL | 10.4 FAIL | **12.0 PASS** |
| JICA2020: Dilav Khutagt Jamsranjav St, 8.8 / 7.6 / 8.7 km/h | 235 % FAIL | 96 % FAIL | 67 % FAIL |
| JICA2020: Peace Ave into Sukhbaatar Sq, 6.2 / 5.8 km/h | 300 % FAIL | **100 % FAIL** | 151 % FAIL |
| ADB: central Peace Ave at peak 5–8 km/h | 18.5 FAIL | **8.9 NEAR** | 13.1 FAIL |
| ISDE2026: evening worst; weekday slower than weekend; centre slower than outskirts | pass | pass | pass |

**Tried and rejected (each made the leave-one-corridor-out error worse).**

| Experiment | Held-out error | What else happened |
|---|---|---|
| Learning the traffic-light delay and its growth with congestion | 11.9 → 14.0 % | |
| Fitting the Dilav Khutagt Jamsranjav sections (σ 0.25) | 11.9 → 13.5 % | Peace Avenue only to 11.8 km/h |
| A separate "core" term (full within 1.2 km of the square), fitted on the Peace Avenue sections | 16.1 % | The term stayed at 0 |

**Conclusion and limits.**
- **v2 is the better model for whole trips across the city** (the JICA runs, both held-out tests).
- **It is worse than v1 in the very centre.** Around Sukhbaatar Square it predicts about 13–16 km/h where JICA and ADB measured 5–8. Corridor averages cannot tell a slow core from moderately slow outskirts, and with these corridors a slower core makes corridors 1 and 3 too slow. Fixing this needs street-level speeds in the centre, for example GPS tracks.
- **Weekends.** Weekend demand still comes from one 2013 Saturday near the markets: Saturday midday comes out slower than a Wednesday morning, likely wrong for most of the city. There is no weekend JICA run to correct it.
- **Survey days.** Only two survey days. 2020-09-17 fell in the COVID-19 period, when school attendance may have been reduced. Weather on both days is unknown and taken as clear.
- **Not reinforcement learning.** The "learning" is penalised least-squares fitting of 19 numbers to 56 published measurements, checked on data held out of the fit.

## 13. RL router v2 (2026-12-18): exact reference, convergence fix, and what is really different

**Status of the numbers.** Everything in 13.1–13.8 is **SYNTHETIC**: it is simulated in `rl_router.World`, which is built from the v2 calibration (§12) on `data_osm`, plus ASSUMED noise. None of it is measured UB data. Real measurements (the 24 JICA2020 runs) are used only in 13.9, in the JICA checks of 13.13 and in 13.16; each such number is marked REAL. The RL world is built from v2, so the RL cannot know more about real UB than v2 does. Nothing here supports "more accurate than the Bayesian network" for real trips.

**Files.**
- Code: `rl_router.py` (World, `td_dijkstra`, `TDTable`, `GridQAgent`; the v1 `QAgent` is kept for comparison) and `rl_experiments.py` (one subcommand per study).
- Tests: `test_rl.py`, added to `run_tests.py`. 13/13 suites passed then; 14/14 after `test_td.py` (13.13).
- Results: `results/rl13_*` (all new files). The trained agents (239 MB) are in `results/rl13_agents/`, which is git-ignored.
- `app.py --rl` and `rl_router.py route` print one trip.

### 13.1 Exact reference: `td_exact` and V*

- **`td_exact` = time-dependent Dijkstra on the world's mean times.** Each street is timed at the minute the car enters it. `TDTable` is a backward DP on a 1-minute grid for each (destination, day type): it gives V*(node, day, minute) for every node at once, and the warm start uses it.
- **The world is not FIFO.** At some 10-minute slot boundaries a street gets faster, so leaving a little later can mean arriving earlier. This happens at 11–14 % of (street, slot) pairs, by at most 0.84 min. Dijkstra is exact only under FIFO, so it was checked against the DP.
- **Bug found in the first DP: U-turn "waiting".** The first DP allowed U-turns. Its values then relied on "drive one block, U-turn, and enter the next slot when it is faster", which a no-U-turn policy cannot follow. Following that table, routes came out up to 73 % slower than Dijkstra (departures 19:13–20:35, when the evening peak ends; development check, not saved as a results file).
  - **Fix:** the DP now runs over (street just driven, minute) with the same no-U-turn rule as the agent.
  - **Result:** over 12 000 trips (2 destinations × 2 day types × 3 000; development check, not saved), the DP route is never faster than Dijkstra and is at most +0.77 % slower (mean +0.0006 %). In `rl13_reference.json` (3 destinations × 2 day types × 200 trips) the largest gap is +0.23 %. The DP's interpolated value is within 0.01 % of Dijkstra on average (worst 1.7 %, interpolation at slot jumps).
  - **Decision:** V* on sampled states is Dijkstra's exact path time; the DP table is used only for warm starts and route-following.
- **Second bug: test trips were not reproducible.** `sample_trip` drew origins from a Python set of node-id strings. Set order follows the per-process hash seed, so "the same seed" gave different trips in different runs. This also affects the earlier v1 evaluation. Fixed by sorting; `test_rl.py` checks three hash seeds.

### 13.2 Part 1: why v1 was wrong, and the fix (N1263, Sukhbaatar Square)

**Time representation** (`rl13_aliasing.csv`). Each representation's exact fixed point on mean times, i.e. aliasing only, no sampling. Errors against exact V* on 600 random states:

| Representation | Mean \|V − V*\| | P95 | Max | Within 2 % | Greedy route vs td_exact |
|---|---|---|---|---|---|
| 8 bins (v1) | 3.31 % | 15.7 % | 41.5 % | 63.5 % | +0.013 % (max +2.7 %) |
| 144 slots, step | 0.24 % | 1.17 % | 3.5 % | 99.3 % | +0.000 % |
| **144 slot centres + linear interpolation (chosen)** | **0.12 %** | **0.60 %** | 2.0 % | 99.8 % | +0.001 % (max +0.31 %) |
| 288 points + interpolation | 0.07 % | 0.34 % | 1.5 % | 100 % | +0.000 % |

- **Interpolation choice:** the next state's value is interpolated at the arrival minute.
- **interp144** meets the 2 % target with margin, at half the cost of 288 points. The 144-slot step version took 20× longer to solve.
- **8 bins:** they pick nearly the right routes but get the time-to-go wrong.

**Convergence trial** (`rl13_convergence.csv`, `rl13_convergence.png`). 500 states and 250 mean-time trips. One round = one synchronous sweep over every (street, day type, time point) with K simulated drives each:

| Configuration | Round | Mean \|V − V*\| | Bias | Arrive (mean-time world) | Loop |
|---|---|---|---|---|---|
| v1: 8 bins, K=1, single Q, optimistic start | 200 / 400 / 700 | 17.4 / 14.3 / 13.3 % | −16.4 / −12.7 / −11.3 % | 53 / 59 / 61 % | 82 / 57 / 54 % |
| interp, K=1, single, optimistic | 200 / 400 / 700 | 20.7 / 18.7 / 17.4 % | −20.7 / −18.7 / −17.3 % | 20 / 23 / 31 % | 84 / 77 / 70 % |
| interp, K=16, single, optimistic | 200 / 400 / 700 | 20.4 / 18.5 / 17.2 % | −20.4 / −18.5 / −17.1 % | 18 / 23 / 32 % | 83 / 77 / 70 % |
| interp, K=16, double, optimistic | 200 / 400 / 700 | 20.2 / 19.3 / 18.6 % | −20.2 / −19.2 / −18.5 % | 18 / 20 / 22 % | 82 / 81 / 78 % |
| interp, K=1, single, warm | 200 / 400 / 700 | 0.22 / 0.21 / 0.21 % | −0.00 / +0.03 / +0.01 % | 100 % | 0 |
| interp, K=16, single, warm | 200 / 400 / 700 | 0.14 / 0.15 / 0.15 % | +0.01 / +0.01 / +0.02 % | 100 % | 0 |
| **interp, K=16, double, warm (v2)** | 200 / 400 / 700 | **0.11 / 0.12 / 0.12 %** | +0.01 % | **100 %** | **0** |
| interp, K=64, double, warm | 200 | 0.11 % | +0.01 % | 100 % | 0 |
| Exact noisy fixed point of interp144 (no sampling; Gauss–Hermite) | — | 0.14 % | +0.02 % | 100 % | 0 |

**Diagnosis.**
- **Maximisation bias was not the main cause.**
  - With a warm start, even K=1 single Q ends with bias +0.01 %.
  - K=16 and double Q only reduce the noise floor: 0.21 → 0.12 %.
  - With an optimistic start, double Q does not help (18.6 % vs 17.2 %).
- **The main cause is the optimistic (free-flow) start.** The data is consistent with the "count to infinity" problem:
  - From a lower bound, a node's value rises by about one short cycle's cost per round, and the city has street pieces of 0.003–0.1 min.
  - The greedy policy loops among nodes whose values are still too low: at round 700, 70–78 % of trips still loop (up to 84 % at round 200).
  - After the α = 1 phase, the decaying step size slows this to a crawl. At 700 rounds every optimistic start is still 17–19 % too optimistic. That matches the earlier "6 min learned vs 21 min true".
- **The 8 bins add aliasing on top** (table above).
- **The fix (v2):** 144 interpolated time points; K = 16 drives averaged per update; double Q; warm start from the exact mean-time values (`TDTable`, no-U-turn); the same no-U-turn rule in acting and in the target. The learner then only has to capture the effect of noise. Learning-rate schedule: 1 / (r + 2)^0.6.
- **What remains after the fix:** 0.12 % against V*, equal to the representation's exact noisy fixed point (0.14 %). It is aliasing plus the true effect of noise, not learning error.
- **Rounds:** warm-start curves are flat from round 50. The final agents use 300 rounds; the risk and σ agents 100 (decided from this trial).

**Acceptance** (`rl13_acceptance.json`). Final agents, 8 destinations, 2 400 held-out states and trips:

| Criterion | Target | Result |
|---|---|---|
| Learned V vs V* | within 2 % | 99.96 % of states within 2 %; mean \|err\| 0.11 %, P95 0.41 %, max 2.5 %, bias +0.006 % |
| Greedy trips arrive, no loop | 100 % | 100 % arrive, 0 loops (mean-time and noisy worlds) |
| RL path vs td_exact on the mean-time world | within 1 % | 100 % of trips within 1 %; mean +0.0004 %, max +0.31 % |
| Leak check: RL faster than td_exact on mean times | 0 trips | 0 trips (fastest: exactly equal) |

**Part 1 passes.**

### 13.3 Evaluation protocol

- **Size:** 8 destinations × 300 = 2 400 test trips.
- **Held out from training:**
  - **Seeds:** the test seed family 777 000+ is never used in training.
  - **Departure minutes:** continuous 05:00–23:00; training only uses the 144 slot centres.
  - **Day factors and street noise:** drawn fresh for the test trips.
- **What cannot be held out:**
  - **Origins:** a synchronous learner sweeps every (street, time point), so test origins are always states it has updated. There are no training "trips" to keep them out of.
  - **Day types:** the table has one block per day type, so an unseen day type has no values to test.
- **Common random numbers:** every method sees the same day factor u and the same noise on the same street, `z[street]`.
- **Methods compared:**
  - `current`: E[t] + A*, frozen at the departure slot;
  - `oracle`: static A*, knows u;
  - `td_exact`;
  - `td_oracle`: time-dependent, knows u;
  - RL v2.
- **Statistics:** paired % differences vs current with bootstrap 95 % CIs (2 000 resamples).

### 13.4 Main result (`rl13_eval_summary.csv`, SYNTHETIC, calibrated σ_day = 0.149)

| Method | Arrive | Mean min | Paired % vs current [95 % CI] | P90 min | Prediction RMSE / bias (min) |
|---|---|---|---|---|---|
| current | 100 % | 29.185 | — | 46.38 | 3.65 / +0.06 |
| oracle (static, knows u) | 100 % | 29.184 | +0.000 [−0.009, +0.009] | 46.38 | — |
| td_exact | 100 % | 29.182 | −0.007 [−0.014, +0.000] | 46.38 | 3.52 / +0.03 |
| td_oracle | 100 % | 29.182 | −0.004 [−0.015, +0.006] | 46.38 | — |
| **RL v2** | **100 %**, 0 loops | 29.183 | **−0.008 [−0.016, −0.001]** | 46.38 | **3.52 / +0.03** |
| mean-time world: td_exact / RL vs current | | | −0.003 [−0.005, −0.001] / −0.002 [−0.004, −0.001] | | |

Every method is within 0.01 % of every other on trip time. Current and td_exact pick different routes on only 2 % of trips.

### 13.5 Part A: time-dependent routing along the trip (`rl13_partA_breakdown.csv`, `rl13_partA_eta.csv`)

**Routes and trip time: a null result.**
- **By trip length:** td_exact vs current is 0.000 % (< 15 min), +0.001 % (15–25), −0.012 % (25–40) and −0.010 % (≥ 40 min). The route differs on 0 / 0.7 / 2.2 / 4.6 % of trips.
- **By departure time:** the largest gain is −0.018 % [−0.067, +0.011] for 19:00–21:00 departures, when the evening peak ends. Just before and into the morning peak (06:30–07:30) it is 0.000 %.
- **On the mean-time world:** at most −0.011 % in any group.
- **Why:** the calibrated world has one city-wide daily profile; every street follows the same demand curve, scaled by road type. The ranking of routes therefore rarely changes during a 30-minute trip. A world with direction-specific peaks (inbound mornings, outbound evenings) could show a gain, but no data here resolves direction, so such a world would be invented.

**Arrival-time prediction: a small but genuine gain (SYNTHETIC).** The frozen-departure ETA is biased when a trip crosses a change in the profile.

On the mean-time world, the current ETA error is:
- −1.85 % for 05:00–06:30 departures;
- −1.32 % for 07:30–10:00;
- **+4.80 %** for 19:00–21:00 (P95 9.0 %);
- overall mean |err| 1.3 %.

On the noisy world, prediction RMSE, current → RL (RL − current, 95 % CI):

| Departure | n | Current | RL | RL − current |
|---|---|---|---|---|
| all | 2 400 | 3.65 | 3.52 | −0.13 [−0.19, −0.07] |
| 07:30–10:00 | 327 | 3.50 | 3.27 | −0.23 [−0.50, −0.01] |
| 16:30–19:00 | 329 | 4.27 | 4.09 | −0.18 [−0.36, −0.01] |
| 19:00–21:00 | 276 | 3.76 | 3.25 | −0.51 [−0.80, −0.23] (bias +1.49 → −0.09 min) |
| other bins | — | — | — | not significant |

td_exact's own ETA gives the same numbers (3.52 overall). **The gain comes from time-dependence, not from RL.**

### 13.6 Part B: risk-aware objective (`rl13_risk_pareto.csv`, `rl13_risk_trips.csv`)

**Objective.** Per-street cost = mean + λ·sd. The street's sd comes from the world formula for the DP (`TDTable(lam)`) and from the sample sd of the K drives for the RL. Both use the ASSUMPTION that streets are independent: per-street penalties are added, ignoring the shared day factor. The RL λ agents start from the λ-DP and train for 100 rounds.

**Check: trajectory-level simulation with the shared day factor.**
- **Trips:** 3 destinations × 150 trips.
- **Simulated days:** each trip is driven on 400 simulated days, each with its own day factor u shared by every street of the trip.
- **Statistics:** mean, P90 and P95 per trip, averaged over trips.

| Method | Mean | P90 | P95 | Mean % vs current [CI] | P95 % vs current [CI] |
|---|---|---|---|---|---|
| current | 26.507 | 30.367 | 31.602 | — | — |
| td λ=0 / 0.5 / 1 / 2 / 4 | 26.506–26.510 | 30.365–30.368 | 31.597–31.599 | −0.003 … +0.009 | −0.008 … −0.014 (λ=2: [−0.029, −0.000]) |
| RL λ=0 / 0.5 / 1 / 2 / 4 | 26.506–26.509 | 30.366–30.368 | 31.598–31.600 | −0.004 … +0.006 | −0.010 … −0.013 |

- **There is no Pareto trade-off in this world.** No λ moves P95 by more than 0.014 %.
- **The independence assumption is far off:**
  - Independent streets predict only **0.32×** a route's simulated sd, so about 90 % of the variance is the shared day factor, which hits every alternative route alike. Route choice cannot hedge it.
  - The additive Σ sd (the fully correlated bound) over-predicts by 1.34×.
- **Street noise:** in this world each street's spread is close to proportional to its mean (coefficient of variation 0.10–0.17), so mean + λ·sd ranks routes almost like the mean.
- **Every RL λ variant arrives on 100 % of runs, with 0 loops.**

### 13.7 Part C: variability sensitivity (`rl13_sigma_summary.csv`, 2 000 trips per level, the same trips at every level)

| σ_day | Status | Oracle % vs current | td_oracle % vs current | RL % vs current | Current P90 | Current ETA RMSE |
|---|---|---|---|---|---|---|
| 0.149 | calibrated (JICA repeats) | −0.001 [−0.012, +0.010] | −0.006 [−0.018, +0.006] | −0.009 [−0.018, −0.001] | 46.2 | 3.66 |
| 0.30 | ASSUMED | −0.010 [−0.027, +0.007] | −0.014 [−0.032, +0.004] | −0.000 [−0.012, +0.013] | 48.2 | 7.05 |
| 0.50 | ASSUMED | −0.048 [−0.074, −0.022] | −0.045 [−0.072, −0.019] | −0.001 [−0.014, +0.012] | 50.5 | 11.85 |

- **Knowing the day factor in advance is worth < 0.05 % of trip time,** even at 3.3× the calibrated spread.
- **Why:** u scales the congested share of every street, so route rankings barely move.
- **The RL** (state = clock time, not u) gains nothing at any level.
- **Decision:** the discarded mid-trip belief approach stays discarded. The ceiling on its routing gain is the oracle's 0.05 %.
- **What does grow with σ_day is the ETA error** (3.7 → 7.0 → 11.8 min). Observing the day, for example from live speeds, would pay for the ETA rather than the route. That is an inference, not measured here.

### 13.8 Cost

**Training** (8 destinations, 300 rounds, 16 cores shared by several runs):
- about 25–30 min of CPU per destination;
- plus 2–5 min for the exact tables;
- 7 MB per destination.

**Answering a query:**
- Current answers any origin–destination pair at once.
- td_exact answers any pair with one time-dependent Dijkstra (milliseconds).
- The RL answers only for the 8 trained destinations.

### 13.9 Part D: real-data correction (`rl13_realfix.json`, `rl13_realfix_runs.csv`, REAL data)

**Data.**
- **JICA2020:** the only real data on this graph is the 24 runs (3 corridors).
- **trips.csv:** 1 own trip, on `data_ub_full` ids, so n = 0 on `data_osm`.
- **Weekends:** no real weekend run exists, so the "weekends too slow" weak spot cannot be corrected from real data.

**Model.** Residual log(published / world speed) against the route's centre time-share (the §11 centre weight), with leave-one-corridor-out: fit on 16 runs, test on 8.

| Model | LOCO mean \|error\| | Corridor 1 / 2 / 3 |
|---|---|---|
| none (v2 world on data_osm) | **11.7 %** | 14.6 / 8.7 / 11.8 % |
| level only | 12.4 % | 14.8 / 10.0 / 12.4 % |
| centre only | 12.5 % | 14.7 / 9.8 / 13.1 % |
| level + centre | 18.5 % | 23.9 / 9.9 / 21.8 % |

**No correction beats the uncorrected world**, and the centre coefficient changes sign between folds (−0.04 … +0.04). The world is already at the ~11 % repeat-noise floor. **Dropped.** This agrees with §12's failed "core term". Corridor averages cannot locate a slow core.

### 13.10 Decisions

1. **Reference:** `td_exact` = time-dependent Dijkstra. The DP is no-U-turn and edge-based, because the U-turn version follows plans no policy can execute.
2. **Representation:** 144 slot-centre points with interpolation.
3. **Learner:** warm start from V*, K = 16 drives per update, double Q, the same no-U-turn rule in acting and target.
4. **Loop rule:** no "no node twice" rule when acting. It hid v1's loops instead of fixing them. v2 is measured with loops counted as failures and has none.
5. **Rounds:** 300 for the final agents; 100 for the risk and σ agents (curves are flat from round 50).
6. **Belief approach:** not restarted (13.7).
7. **Part D:** dropped (13.9).
8. **Old outputs:** v1 code and results are kept; every new result has the `rl13_` prefix.

### 13.11 Negative findings and limits

- **No route-choice gain:** time-dependent routing (Part A), risk penalties (Part B) and knowing the day factor (Part C) each change trip time by < 0.05 % in this world.
  - **Cause:** the world has one city-wide daily profile and one city-wide day factor, so it leaves almost no room for route choice to matter.
  - **The data cannot change this:** making the world richer (direction-specific peaks, local incidents) would mean inventing structure that no measured data supports.
- **The RL learns the world, not UB.** Its value is bounded by v2 and by the ASSUMED noise. The street-noise sd 0.10 is assumed; σ_day is fitted to only 12 summer/winter pairs.
- **What makes v2 work is borrowed, not learned:**
  - The warm start uses the same mean times the current system uses.
  - Learning from an optimistic start did not converge in 700 rounds (13.2).
  - Learning moves the values from V* (0.07 % at round 0) to the noisy-world fixed point (0.12 %; exact: 0.14 %). Its effect on routes is nil.
- **One structural aliasing limit:** at a large jump between slots, the 10-minute representation errs by up to half the jump (`test_rl.py`, hand graph: 4 min at a 10 → 2 min jump).
- **Held-out limits:** test origins and day types cannot be held out from a tabular full-sweep learner (13.3).
- **Cost:** only 8 destinations are trained (13.8).

### 13.12 Verdict

All of 13.12 is **SYNTHETIC** (the simulated world).

**Equals.** On trip time (mean and P90), RL v2 equals the current system (Bayesian network E[t] + A*), td_exact and the oracles within 0.01 %.
- **At every tested day-to-day spread,** up to 3.3× the calibrated one (the oracles reach −0.05 % only at 3.3×).
- **For every risk weight** λ from 0 to 4.
- **For every trip length and departure time.**
- **Reliability:** 100 % arrival and 0 loops in every test.

**Beats (SYNTHETIC).** Arrival-time prediction:
- RMSE 3.65 → 3.52 min overall;
- 3.76 → 3.25 min when a trip runs into the end of the evening peak (19:00–21:00);
- bias +1.5 → −0.1 min.

This comes from being time-dependent. A time-dependent Dijkstra on the same tables does exactly as well, with no training.

**Loses.** Cost and coverage: about 30 min of training and 7 MB per destination, and only 8 destinations, against instant answers for any pair from A* or time-dependent Dijkstra.

**Recommendation.** If the time-dependent ETA is wanted, add time-dependent Dijkstra (`td_dijkstra`) to the current system. Keep the RL as a verified research result, not as the router.

### 13.13 TD-Dijkstra in the current system (2026-12-18)

**What was added.** The RL is not retrained or changed.
- `search.td_dijkstra`: a new function. UCS and A* are untouched.
- `td_route.py`: builds the time table and prints the `--td` result.
- `app.py --published --td`: needs `--depart`; without `--td` the output is unchanged.
- `td_experiments.py`: subcommands fifo / agree / eval / jica.
- `test_td.py`: added to `run_tests.py`. **14/14 suites pass.**
- Results: `results/td13_*` (new files).

**How it works.**
- **Street cost:** the calibrated expected minutes at the clock minute the car reaches the street.
- **The table:** 144 values per street at the 10-minute slot centres (00:05, 00:15, …).
  - **Context:** the departure's day type, school term and weather, with `--published`'s parameters.
  - **Built by `rl_router.World`:** the same code that makes the section-13 world's mean times, reused rather than copied.
  - **Rounding:** like `--published`'s edge times (up to 0.01 min on OSM graphs), so at a grid point TD and the snapshot use identical times.
- **Between grid points:** linear interpolation. It wraps at midnight: 23:55 joins 00:05.
- **Past midnight:** a trip keeps the departure date's day type and school term (limit).
- **Turn rule:** labels are (street just driven, minute), with the same rule as `TDTable`, section 13's exact reference: no U-turn unless the street is a dead end. No waiting.

**FIFO check** (`td13_fifo.json`). Does entering a street later ever mean leaving it earlier?

| Table | (street, interval) pairs | Linear lookup (TD-Dijkstra) | Step lookup (simulated world) |
|---|---|---|---|
| section-13 world, data_osm, both day types | 506 592 each | **0 violations**; steepest fall 0.84 min per 10 min | 56 288 violations (11.1 %, every street at 16 slot boundaries), worst 0.84 min |
| `--published` parameters, data_osm, 3 weathers × 2 school × 2 day types | 506 592 each | **0 violations**; steepest fall 1.06 min per 10 min | 56 288 in each table (41 647 after `--published`'s 0.01-min rounding), worst 1.06 min |
| `--published` parameters, data_ub_full, clear / term, both day types | 8 946 432 each | **0 violations**; steepest fall 1.25 min per 10 min | 994 048, worst 1.25 min |

- **With linear lookup the tables are FIFO, by a wide margin.** A violation needs a street to get more than 10 min faster within 10 minutes; the steepest fall found is 1.25 min.
- **So TD-Dijkstra is exact:** the earliest arrival it finds is the optimum, and waiting never helps.
- **Handling the non-FIFO step table:** the product does not use it. The step lookup is kept only to reproduce `td_exact`.
- **Why the no-U-turn rule matters there:** `test_td.py` has a hand case where, with U-turns allowed, the search would "wait" in a U-turn: 7 min instead of 9.

**Agreement with `td_exact`** (`td13_agreement.json`, the 2 400 section-13 test trips, SYNTHETIC).
- **The trips:** regenerated from their seeds, they are exactly the trips in `rl13_eval_trips.csv`.
- **Step lookup vs `rl_router.td_dijkstra`:** **2 400 / 2 400 identical paths; largest time difference 0.0 min.**
- **Linear lookup (the product):**
  - same path as `td_exact` on 2 396 / 2 400 trips;
  - its own minutes differ from `td_exact`'s by −0.25 … +0.29 min, because the two lookups differ inside a slot;
  - its route, driven in the step world, is within −0.03 … +0.04 min of `td_exact`.

**Evaluation** (`td13_eval_summary.csv`, `td13_eval_trips.csv`). Everything in this table is **SYNTHETIC**.
- **Protocol:** as in 13.3. The same 2 400 held-out trips, the same day factor and street noise for every method (common random numbers), bootstrap 95 % CIs.
- **Methods:** current = A* on expected times frozen at departure; TD = TD-Dijkstra with linear lookup.

| Departures | n | Current mean min | TD paired % vs current [95 % CI] | Route differs | ETA RMSE current → TD, min (TD − current [CI]) | ETA bias, min | ETA \|error\| on mean-time world (model error alone) |
|---|---|---|---|---|---|---|---|
| all | 2 400 | 29.18 | **−0.008 [−0.016, −0.0004]** | 2.0 % | **3.65 → 3.52 (−0.13 [−0.19, −0.07])** | +0.06 → +0.03 | 1.32 → 0.05 % (−1.27 pp [−1.37, −1.18]) |
| 06:00–07:00 (just before the morning peak) | 128 | 25.39 | −0.033 [−0.083, 0.000] | 2.3 % | 2.77 → 2.84 (+0.07 [−0.10, +0.23]) | −0.03 → +0.48 | 1.65 → 0.07 % (−1.58 pp [−1.82, −1.35]) |
| 09:30–10:30 (the morning peak ends) | 135 | 30.02 | +0.000 | 0.7 % | 4.40 → 4.10 (−0.30 [−0.68, +0.07]) | −1.26 → −0.12 | 3.20 → 0.12 % |
| 16:00–17:30 (the evening peak builds) | 178 | 33.89 | −0.000 | 1.1 % | 4.61 → 4.46 (−0.15 [−0.42, +0.12]) | −0.88 → −0.06 | 2.15 → 0.08 % |
| **19:00–21:00 (the evening peak ends)** | 276 | 28.98 | −0.022 [−0.079, +0.022] | 5.1 % | **3.76 → 3.25 (−0.51 [−0.80, −0.23])** | **+1.49 → −0.08** | 4.80 → 0.16 % (−4.65 pp [−4.94, −4.37]) |
| 10:30–16:00 (flat midday) | 750 | 31.82 | −0.000 | 0.9 % | 3.88 → 3.88 | +0.07 → +0.07 | 0.00 → 0.00 % |

P90 is 46.38 min for both methods. By trip length, the ETA gain grows with length: RMSE −0.02 (< 15 min), −0.03, −0.14, −0.22 min (≥ 40 min). The trip-time gain stays below 0.013 % in every length group.

**How to read it.**
- **Trip time: statistically non-zero, practically zero.** −0.008 % of 29 min is **0.13 seconds per trip**. On the noisy world TD is faster on 24 trips and slower on 24, because it optimises the expected time. On the mean-time world it is −0.003 % [−0.005, −0.001]. This is the same null as 13.5.
- **ETA: a genuine gain (SYNTHETIC), but only where the profile changes during the trip.** Model error alone (mean-time world) falls from 1.3 % to 0.05 % overall and from 4.8 % to 0.16 % for 19:00–21:00. On the noisy world the RMSE gain is distinguishable from zero overall and for 19:00–21:00.
- **Just before the morning peak (06:00–07:00) the noisy RMSE does not improve,** +0.07 [−0.10, +0.23]. The model error does fall (1.65 % → 0.07 %), but by chance these 128 trips drew lighter days: mean day factor −0.11, against −0.007 for all trips. TD's error there correlates −0.89 with the day factor. The current system's near-zero bias in this hour is its −1.65 % model bias cancelling the light days. In small groups the day-to-day spread (σ_day, 3.7 min RMSE) swamps a 1–2 % model error.

**Real check, in-sample: the 24 JICA 2019–2020 runs** (`td13_jica.json`, `td13_jica_runs.csv`, **REAL** published speeds). The held-out version below replaces this as evidence. The bootstrap CIs in this table treat the 24 runs as independent, which they are not; read them as indicative only.
- **Predictions:** each run's fixed corridor route is predicted twice. The snapshot uses speeds frozen at the run's start time; TD times each street when the car reaches it.
- **Error:** model speed / published speed − 1.

| Parameters, graph | Runs | Snapshot mean \|error\| | TD mean \|error\| | TD − snapshot, pp [95 % CI] | TD closer | Bias snapshot / TD |
|---|---|---|---|---|---|---|
| **`--published`, data_ub_full (the graph they were fitted on)** | 24 | 13.9 % | **11.0 %** | **−2.89 [−4.48, −1.32]** | 16 / 24 | +1.0 / +0.6 % |
| — morning runs | 12 | 11.4 % | 11.5 % | +0.04 [−0.14, +0.21] | 5 / 12 | |
| — evening runs | 12 | 16.4 % | 10.5 % | −5.83 [−7.83, −3.24] | 11 / 12 | |
| section-13 world (v2 refit on data_osm) | 24 | 14.7 % | 11.8 % | −2.95 [−4.68, −1.25] | 16 / 24 | +1.8 / +1.6 % |
| `--published`, data_osm | 24 | 26.1 % | 25.2 % | −0.89 [−3.35, +1.62] | 16 / 24 | **+23.3 / +22.6 %** |

- **The gain is all in the evening.**
  - The evening runs leave at 17:00, while the peak is still building (calibrated profile: midday until 16:30, evening level from 17:30). They last 67–169 minutes, so speeds frozen at 17:00 are badly off.
  - The morning runs start at 07:00, already on the morning plateau (07:00–09:30), and the return runs leave within it. TD and the snapshot then agree.
- **Caveats, in plain words:**
  - **In-sample.** Both parameter sets were fitted to these 24 runs.
  - **The fit already favoured a time-varying prediction.** The v2 fit (§12) averaged the model over each run's *measured* start–end window, so a frozen snapshot is not what it was tuned for. That favours TD by construction.
  - **The profile anchors were not chosen blind.** §12 notes they were set after seeing 07:00 runs come out too fast and post-19:30 runs too slow.
  - **Noise floor.** One run's repeat noise is about 11 %. TD reaches that floor; the snapshot is about 3 pp above it. Below the floor these runs cannot rank models.
  - **The runs are not independent.** They are 3 corridors × 2 days × 2 periods × 2 directions, so the bootstrap CI is too narrow. A sign count is sturdier: evening 11 of 12 runs closer (one-sided sign test p = 0.003); all runs 16 of 24 (p = 0.08); morning 5 of 12.
  - **Long runs.** The JICA runs (53–117 min on the routed length) are much longer than the simulated trips (mean 29 min), so time-dependence matters more for them.
- **Found, not caused by TD:** `--published` on data_osm was **23 % too fast** on the JICA corridors. `published_calibration.json` was fitted on data_ub_full; on data_osm the same parameters do not transfer, which is why the section-13 world refits them (+1.8 % bias). **Fixed in 13.16:** data_osm now loads its own refit.

**Real check, held out: leave one corridor out** (`td_experiments.py jica-loco`; `td13_jica_loco.json`, `td13_jica_loco_runs.csv`; fold parameters `td13_loco_params_*.json`; **REAL**).
- **Method:** for each of the 3 corridors in turn, v2 is refitted (`ub_published.fit_v2`) on the GPS2013 cells and the other two corridors' 16 runs. As in §12, the refit starts from v1, which saw no JICA run. The held-out corridor's 8 runs are then predicted by the snapshot (speeds frozen at the run's start) and by TD.
- **Main evidence: the count of runs where TD is closer, with an exact sign test.** No bootstrap interval is used; the runs are not independent. Ties (TD = snapshot exactly) are left out of the count.
- **Reproduction check:** the window-averaged held-out error on data_ub_full is 11.9 %, exactly §12's leave-one-corridor-out figure.

| Graph | Runs | Snapshot mean \|error\| (bias) | TD mean \|error\| (bias) | TD − snapshot | TD closer | Sign test p (one-sided / two-sided) |
|---|---|---|---|---|---|---|
| **data_ub_full**, all | 24 | 14.8 % (−0.3 %) | **11.7 %** (−0.7 %) | −3.0 pp | 15 / 21 (3 ties) | 0.039 / 0.078 |
| — evening runs | 12 | 17.7 % | **11.5 %** | −6.1 pp | **11 / 12** | **0.003 / 0.006** |
| — morning runs | 12 | 11.9 % | 12.0 % | +0.1 pp | 4 / 9 (3 ties) | 0.75 / 1.00 |
| — corridor 1 / 2 / 3 (each its own fold) | 8 each | 17.9 / 10.6 / 15.8 % | 16.0 / 7.6 / 11.6 % | −1.9 / −3.0 / −4.2 pp | 6/8, 4/6, 5/7 | — |
| data_osm, all | 24 | 20.4 % (+4.5 %) | 19.0 % (+4.3 %) | −1.4 pp | 14 / 22 | 0.14 / 0.29 |
| — evening runs | 12 | 18.9 % | 16.2 % | −2.7 pp | 8 / 12 | 0.19 / 0.39 |
| — morning runs | 12 | 21.9 % | 21.8 % | −0.0 pp | 6 / 10 | 0.38 / 0.75 |

- **On data_ub_full the gain does not shrink when held out.** It is −3.0 pp held out against −2.9 pp in-sample (13.9 → 11.0 %); both errors are about 0.8 pp higher, as expected out of sample. All of it is still in the evening: TD is closer on 11 of 12 evening runs (two-sided p = 0.006); mornings show no difference.
- **On data_osm it is weaker and not distinguishable from zero:** −1.4 pp, 14 of 22 runs closer (two-sided p = 0.29). The data_osm refit itself is much worse held out (window-averaged 19.6 %, against 12.0 % in-fit). There, the corridors are placed only approximately: a corridor-2 waypoint snaps 0.85 km away, and the routed lengths are 14.0–17.7 km against 15.2–15.9 published.
- **What the held-out check does not remove:**
  - The daily-profile anchors (evening level from 17:30, end 19:00–21:30) were chosen in §12 after seeing all 24 runs, including each held-out corridor. They are fixed, not fitted, so leaving a corridor out cannot take that knowledge away.
  - The refits are still fitted on window-averaged speeds.
  - The 12 evening runs come from 3 corridors on 2 days; the sign test treats them as 12 separate pieces of evidence, which overstates it.

### 13.14 Caveats on section 13, in plain words (added 2026-12-18)

1. **Part 1 shows stability, not discovery.**
   - The Part 1 pass (13.2) starts the learner from the exact values (V* from `TDTable`). It shows that training with noise does not drift away from V*.
   - It does **not** show that the RL discovered those values.
   - Every run that had to learn from the optimistic start failed. With 144 interpolated points they were 20–21 % too optimistic at round 200 and still 17–19 % at round 700, with 70–78 % of greedy trips looping. v1 (8 bins) was 13 % too optimistic with 54 % looping.
2. **Maximisation bias was tested and rejected as the cause.** With a warm start even one sample and single Q ended with +0.01 % bias. With an optimistic start, 16 samples and double Q did not help. The cause was the slow climb of values from the optimistic start ("count to infinity" through short street cycles).
3. **The nulls in Parts B and C come from the assumed simulator.** The world has one city-wide daily pattern and one shared day factor. In that world, route choice was not shown to matter. This is **not** the same as showing that route choice does not matter in Ulaanbaatar: direction-specific peaks, local incidents or street-specific day-to-day swings could change it, but no data here measures them.
4. **Part D was blocked by missing real data, not refuted.** There is no real weekend run, and the one trip in `trips.csv` is on `data_ub_full` ids, not on this graph (n = 0). With 24 runs on 3 corridors, no correction beat the ~11 % noise floor.
5. **Final recommendation:** TD-Dijkstra for the product (13.13); the RL is kept as a verified negative result. It converges only when given the answer, and adds nothing over TD-Dijkstra in this world.

### 13.15 Verdict on TD-Dijkstra

- **Trip time:** **no practical gain.**
  - **SYNTHETIC:** −0.008 % [−0.016, −0.0004] on 2 400 trips. The CI just excludes zero, but the gain is 0.13 seconds per 29-minute trip. Routes differ on 2 % of trips; P90 is unchanged.
  - **REAL:** no real data tests route choice; the JICA runs follow fixed corridors.
- **Arrival-time prediction:** **better, and distinguishable from zero where the daily profile changes during the trip.**
  - **SYNTHETIC:** RMSE 3.65 → 3.52 min overall (−0.13 [−0.19, −0.07]). For 19:00–21:00: 3.76 → 3.25 (−0.51 [−0.80, −0.23]), bias +1.49 → −0.08 min.
  - **Just before the morning peak:** the model error falls from 1.65 % to 0.07 %, but the noisy RMSE change, +0.07 [−0.10, +0.23], is not distinguishable from zero.
  - **REAL (24 JICA runs, each corridor held out of the refit), data_ub_full:** mean speed error 14.8 → 11.7 % (−3.0 pp). This is the same size as in-sample (13.9 → 11.0 %), so the gain did not shrink. All of it comes from the evening runs: TD is closer on 11 of 12 (sign test, two-sided p = 0.006). Mornings: no change. Over all runs the count, 15 of 21, is not conclusive (two-sided p = 0.08). TD reaches the ~11 % noise floor; the snapshot sits about 3 pp above it.
  - **REAL, data_osm:** weaker, −1.4 pp held out, 14 of 22 runs closer (p = 0.29), not distinguishable from zero. The corridors are placed only approximately on that graph.
  - **Still not blind:** the daily-profile anchors were set after seeing all 24 runs (§12), and the evening evidence is 12 runs from 3 corridors on 2 days.
- **Cost:** about 5 ms per query on data_osm, any origin–destination pair, no training.

### 13.16 data_osm parameter fix (2026-12-18)

**Problem** (found in 13.13). `app.py --data data_osm --published` used `results/published_calibration.json`, which was fitted on data_ub_full. On data_osm's JICA corridors it came out about 23 % too fast.

**Decision.** `app.py` now picks its `--published` parameters by graph (`GRAPH_PARAMS` / `published_params` in `app.py`):
- **data_osm** loads `results/rl_world_params_data_osm.json`: the v2 refit on data_osm that section 13's world uses. The file must say `"graph": "data_osm"`, or the app stops with an error.
- **Every other graph** keeps the default file.
- **Output:** on data_osm the first line ends with `| parameters: results/rl_world_params_data_osm.json (v2 refitted on data_osm)`.
- **data_ub_full output unchanged:** byte-for-byte identical before and after (checked on three queries, with and without `--td`, and on the toy graph; query timings in ms vary from run to run and were masked). That is why its output does not name the parameter file: naming it would have changed the output.
- No data or result file was changed. `compare_google.py --published` still loads the default parameters (not touched).

**JICA corridor error on data_osm, before → after** (REAL, 24 runs):

| Measure | Default parameters (before) | data_osm refit (after) |
|---|---|---|
| §12 measure (speeds averaged over each run's measured window), in-fit | 25.5 %, bias +22.8 % | **12.0 %, bias +1.4 %** |
| Snapshot at the start time (13.13), in-fit | 26.1 %, bias +23.3 % | 14.7 %, bias +1.8 % |
| §12 measure, each corridor held out of the refit (13.13) | — | 19.6 %, bias +4.2 % |

- **The bias is fixed:** +23 % → about +1.5 % in-fit.
- **The held-out error stays high on data_osm (about 20 %)**, against about 12 % on data_ub_full, because data_osm places the corridors only approximately (13.13). data_ub_full remains the graph to trust for city-wide times.
- **Example:** Zaisan → Sukhbaatar Square at 08:15 on data_osm goes from 12.50 to 16.56 min.
- **Test:** `test_published.py` item 15 checks the parameter choice per graph, the before/after JICA error on data_osm, and the output line on both graphs.

### 13.17 Plain-English summary of section 13 (for translation)

1. We built a reinforcement-learning (RL) route planner and an exact time-dependent reference inside a simulated Ulaanbaatar. The simulation is built from the calibration to published speeds, so all of its numbers are simulated, not measured.
2. The RL was correct only when it started from the exact answer. Learning from scratch failed: after 700 rounds it was still 17–19 % too optimistic, and 70–78 % of its trips went in loops.
3. In the simulation, the RL, the exact reference and the current system choose almost the same routes; their trip times differ by less than 0.01 %.
4. Penalising risky routes and adapting to how busy the day is changed nothing in the simulation, because the simulated city has one shared daily pattern. This does not prove the same for the real city.
5. We added time-dependent Dijkstra (TD) to the current system. It times each street when the car reaches it, not at departure. It is exact on our speed tables and answers in milliseconds.
6. In the simulation, TD predicts arrival times better (average error 3.65 → 3.52 min; 3.76 → 3.25 min for departures at 19:00–21:00), but it does not make trips shorter.
7. On the 24 real JICA GPS runs, with each corridor left out of the calibration, TD's speed error is 11.7 %, against 14.8 % for the current prediction. All of the gain is in evening runs (TD closer on 11 of 12); mornings do not change.
8. On the smaller data_osm map, the current system used parameters fitted on the other map and was 23 % too fast. It now uses its own refit: about +1.5 % bias on the data it was fitted to, but about 20 % error on a held-out corridor.
9. Not proven: whether better routes exist in the real city (needs street-level GPS data), weekend traffic (no real weekend data), and speeds in the very centre around Sukhbaatar Square.
10. Recommendation: use TD for arrival times in the product; keep the RL as a documented negative result.

## 14. Is the model too fast on busy roads? Diagnosis and one tested correction (2026-12-19)

**Question (from the user's own driving):** the system predicts times that are too short on busy roads, probably worst at peak and near the centre. Is that true in the real data, and if so, can the speed tables TD-Dijkstra uses be fixed?

**Data, all REAL:**
- the 24 JICA2020 corridor runs;
- the 5 JICA2020 measured slow sections;
- the one trip in `trips.csv`.

No simulated number appears in this section, and no Google or Yandex data was used.

**Prediction:** TD-Dijkstra on data_ub_full, with v2 refitted **without the run's corridor**. These are exactly the held-out predictions of 13.13 (`td13_jica_loco_runs.csv`, reproduced to 1.6e-14).

**Sign convention:** bias = predicted − measured minutes, so **negative = the model is too fast**.

**Code and results:**
- `speed_diag.py` (`diagnose`, `correct`) and `speed_correction.py`;
- `app.py --speed-correction FILE`;
- `test_speed14.py`, added to `run_tests.py` (**15/15 suites pass**);
- results: `results/diag14_*`, `results/speed_correction14_busy.json`.

### 14.1 Definitions (fixed in the code before any error was looked at)

- **Busy street:** a street is busy, at the minute the car reaches it, when **all three** hold:
  1. road class trunk or primary (including `_link`);
  2. the model's own expected congestion level there and then, E[c] = Σ P(level)·clip(base + k·shift), is ≥ 0.5 (the "medium" level);
  3. that minute is in a peak window, 07:00–09:30 or 17:00–19:30.
- **Busy run:** at least half of its predicted minutes are on busy streets. 14 runs are busy (all of corridor 2, and corridor 3 except its two 19:39 / 19:49 returns); 10 are not.
- **Crosses the centre:** the route passes within 1 km of Sukhbaatar Square (U01 on data_ub_full; N1263 on data_osm). Corridors 1 (0.44 km) and 3 (0.12 km) do; corridor 2 (1.27 km) does not.
- **Road class of a run:** at least half its km on trunk/primary. True for corridors 2 and 3; corridor 1 is mostly tertiary.
- **Model congestion level of a run:** the minute-weighted mean E[c] along its TD drive, split at the runs' median.
- **Share of error explained by a grouping:** the part of the total squared log error that one correction factor per group would remove, beyond the overall bias. It is reported with the level expected by chance for that many groups, and a permutation p. The p is indicative only, because the runs are not independent.
- **Too few:** a group with fewer than 10 runs is marked too few to conclude anything.

### 14.2 Diagnosis (`diag14_diagnosis.json`, `diag14_runs.csv`)

**Overall:** mean |error| 12.4 %, bias **+3.2 %** (+0.7 min). On average the model is slightly too **slow**, not too fast.

Groupings, ranked by the share of error they explain:

| Rank | Grouping | Explains (chance level, p) | Groups: n, bias (predicted − measured), mean \|error\| |
|---|---|---|---|
| 1 | start hour | 12.1 % (chance 17.1 %, p 0.63) | 07 h: 7, +3.9 %, 16.2 % · 08 h: 5, **−5.2 %** (−3.6 min), 5.4 % · 17 h: 6, +1.8 %, 15.0 % · 18 h: 3, +8.1 %, 8.6 % · 19 h: 3, +13.5 %, 13.5 % — **every group too few** |
| 2 | peak vs off-peak | 6.3 % (4.3 %, p 0.24) | peak: 21, +1.7 %, 12.2 % · off-peak: **3 (too few)**, +13.5 % |
| 3 | model congestion level | 6.2 % (4.3 %, p 0.23) | above median: 12, **+7.5 %** (+3.4 min), 14.2 % · below: 12, −1.1 % (−1.9 min), 10.5 % |
| 4 | period | 3.3 % (4.3 %, p 0.39) | evening: 12, +6.3 %, 13.0 % · morning: 12, +0.1 %, 11.7 % |
| 5 | **busy vs not busy** | **0.7 %** (4.3 %, p 0.70) | busy: 14, **+1.6 %** (−0.7 min), 9.5 % · not busy: 10, +5.5 %, 16.3 % |
| 6 | direction | 0.3 % | into the centre: 12, +3.1 %, **16.9 %** (81 % of the squared error) · from the centre: 12, +3.3 %, 7.8 % |
| 7 | survey day | 0.2 % | summer: 12, +4.2 % · winter: 12, +2.2 % |
| 8 | corridor | 0.1 % (8.6 %, p 0.99) | 1: 8, +3.4 %, 17.0 % · 2: 8, +3.1 %, 8.3 % · 3: 8, +3.1 %, 11.8 % — **each too few** |
| 9 | road class | 0.1 % | trunk/primary: 16, +3.1 %, 10.0 % · other: 8 (too few), +3.4 %, 17.0 % |
| 10 | crosses the centre | 0.1 % | yes: 16, +3.3 %, 14.4 % · no: 8 (too few), +3.1 %, 8.3 % |

The bias in % and in minutes can differ in sign within a group: long runs that are too fast weigh more in minutes.

- **The 24 runs do NOT show "too fast on busy roads."**
  - Busy runs are +1.6 % (slightly too slow) and trunk/primary runs +3.1 %.
  - Where the model itself expects heavy congestion, it is too **slow** by 7.5 %.
  - No grouping explains more than chance would.
- **Centre and road class cannot be separated from corridor** with these runs. There are only 6 distinct routes, and corridor 1 is both the "not trunk/primary" route and one of the two "centre" routes.
- **Where the error actually is:**
  - The runs *into* the centre carry 81 % of the squared error, as scatter in both directions, not as a bias.
  - The worst too-fast miss: corridor 1 into the centre at 07:00, predicted 64.5 min against measured 80.5 and 84.2. That route is mostly tertiary streets, so it is not busy by the definition.
  - The worst too-fast miss on a busy route: corridor 3 into the centre at 17:00, predicted 87.7 min against 92.5 (summer) and 114.4 (winter).
- **Day-to-day noise:** the two survey days often disagree for the same corridor, direction and start time (summer/winter ratio 0.66–1.19). Even the best model that ignores the day would be off by **6.5 %** on average. Of the 12.4 %, roughly half is therefore beyond any season-blind model.

**The busiest measured stretches** (`diag14_sections.csv`): JICA's 5 slow sections. None lies on the routed corridor, so they cannot be timed inside their runs. They are predicted with §12's measure (averaged over the run's measured window), using the fold that held their corridor out:

| Section | Class | Distance from the square | Run | Measured | Model | Bias (time) |
|---|---|---|---|---|---|---|
| Dilav Khutagt Jamsranjav St, east | secondary | 4.0 km | c1, 07:00–08:34 | 8.8 km/h | 17.1 | −49 % |
| same, east | secondary | 4.0 km | c1, 17:00–18:07 | 7.6 | 11.9 | −36 % |
| same, west | secondary | 4.0 km | c1, 18:07–19:20 | 8.7 | 12.7 | −32 % |
| Peace Ave westbound into the square | trunk | 1.5 km | c2, 07:00–08:07 | 6.2 | 16.4 | −62 % |
| same | trunk | 1.5 km | c2, 17:00–18:35 | 5.8 | 14.1 | −59 % |

- **Here the model is much too fast (32–62 %).** That matches the user's experience on the worst streets.
- **But this is weak evidence:**
  - It is 5 sections on only 2 streets, located from map labels.
  - JICA chose them *because* they were the slowest, so any model that is right on average looks too fast on them.
  - Corridor 2, which contains the Peace Avenue section, comes out +3.1 % too slow as a whole, so the model must be too slow elsewhere along it.
  - §12 found that fitting these sections made the held-out error worse.
- **The model's own slowest stretches** (`diag14_model_slowest.csv`): 6–10 km/h at peak, on Peace Avenue, Baga Toiruu, Beijing Street, Narny road and B. Dorj Street. There is no measurement for them.

**trips.csv:** 1 valid trip, Sukhbaatar Square → airport, Wednesday 2026-12-09 08:15, snow, 34 min. TD predicts 54.1 min (**+59 %, too slow**). It settles nothing:
- n = 1;
- the route driven is unknown, so it is compared with TD's fastest route;
- the snow effect is ASSUMED;
- the airport place is 1 033 m from the nearest road node.

**Conclusion of the diagnosis.** On whole real trips (24 runs) the model is not too fast on busy roads; if anything it is slightly too slow where it expects congestion. It is too fast on the 5 hand-picked worst sections, but that evidence is too thin, and too biased by how the sections were chosen, to fit on.

### 14.3 The one correction tested, and why it was dropped (`diag14_correction.json`, `diag14_correction_runs.csv`)

**Which group.** The top-ranked groupings have groups that are too few to fit (start hour: every group under 10 runs; off-peak: 3). The highest-ranked grouping where every group has at least 10 runs is **model congestion level**, the model's own measure of "busy". So the correction is the user's first option: **higher congestion sensitivity on busy road classes at peak**, with the sign left free so the data can choose.

**The correction.** On trunk/primary streets in 07:00–09:30 and 17:00–19:30, the street time is multiplied by 1 + γ·max(0, E[c] − 0.5). One parameter γ, fitted on a grid from −1 to 3.

**Protocol:**
- **Leave one corridor out:** γ is fitted on the 16 training runs, using that fold's v2 refit, which never saw the held-out corridor either. Least squares on log(predicted / measured minutes). The 8 held-out runs are then predicted.
- **Keep rule, fixed in the code before the run:** the held-out mean |error| must be at least 1 pp lower, the sign test two-sided p must be below 0.05, and no group may get more than 1 pp worse.

**Fitted γ per fold:** +0.20, +0.35 and 0.00. On its own training runs each fold improves by only 2–3 %.

| Held-out group | n | v2 mean \|error\| (bias) | Corrected (bias) | Change | Runs closer | Sign test p (two-sided) |
|---|---|---|---|---|---|---|
| **all** | 24 | **12.4 %** (+3.2 %) | **12.9 %** (+4.5 %) | **+0.54 pp (worse)** | 6 / 16 | 0.45 |
| busy runs | 14 | 9.5 % (+1.6) | 10.4 % (+3.5) | +0.83 | 2 / 8 | 0.29 |
| not busy | 10 | 16.3 % (+5.5) | 16.4 % (+5.9) | +0.13 | 4 / 8 | 1.00 |
| model congestion above median | 12 | 14.2 % (+7.5) | 14.8 % (+9.2) | +0.65 | 2 / 7 | 0.45 |
| morning | 12 | 11.7 % (+0.1) | 12.1 % (+0.9) | +0.40 | 4 / 8 | 1.00 |
| evening | 12 | 13.0 % (+6.3) | 13.7 % (+8.1) | +0.68 | 2 / 8 | 0.29 |
| corridor 2 | 8 | 8.3 % | 9.8 % | **+1.46** | 2 / 8 | 0.29 |

**Decision: dropped (null result).**
- Held out, the correction makes predictions worse overall and in every group.
- It is closer on only 6 of 16 changed runs (p = 0.45), and corridor 2 gets 1.5 pp worse.
- It does not beat v2, let alone by more than the ~11 % noise floor.
- In plain words: making busy roads at peak slower does not help on these runs, because on whole trips the model is not too fast there.

**Kept as an opt-in file for later re-tests.**
- `results/speed_correction14_busy.json` holds γ = +0.20 (fitted on all 24 runs with the default parameters) and `"status": "rejected"`.
- `app.py --published [--td] --speed-correction FILE` applies it to the snapshot weights and the TD table. It prints a line naming the file and its status, and a WARNING on stderr when the status is rejected.
- The corrected table stays FIFO (steepest fall 1.66 min per 10 min).

**Default output unchanged:** 8 queries (data_ub_full with and without `--td`, data_osm, the toy graph, Week XIII `--weather/--time`) are byte-identical before and after (ms timings masked; outputs captured before `app.py` was edited). `test_speed14.py` also checks that a γ = 0 file gives output identical to no flag.

### 14.4 What was NOT fitted, and the real trips that would settle it

**Not fitted** (the user's rule: no fitting on weekends, mornings or the centre with fewer than ~10 real runs):

| Group | Real runs now | Status |
|---|---|---|
| Weekends | 0 | nothing to fit or test |
| Off-peak (start 10:30–16:00 or after 19:30) | 3 (corridor returns after 19:30) | too few |
| Centre, street-level (busy central streets) | 5 sections, 2 streets, hand-picked as slowest | too few and biased |
| Mornings | 12 runs, but all on 2 days and all starting 07:00–08:35 | count passes, but not fitted separately: 2 days cannot separate a morning effect from those days' traffic |
| Own trips (trips.csv) | 1 | too few |

**Trips needed.** All are by car, door to door, own stopwatch. The place ids resolve on data_ub_full and lie within 0.31 km of the JICA corridor ends.

| # | Day type | Time window (departure) | Route (start → end, both directions) | How many |
|---|---|---|---|---|
| A | Saturday or Sunday | 11:00–14:00 and 17:00–19:00 | corridor 1: n4785737940 ↔ n950347012 · corridor 2: w526445238 (ЭБО Төв) ↔ w388167504 · corridor 3: w816461231 (ibis Styles Polaris) ↔ w154431812 (Төв шуудан) | ≥ 12 (6 routes × 2 windows) |
| B | Workday | 10:30–16:00 and 20:00–22:00 (off-peak) | the same 3 corridors, both directions | ≥ 12 |
| C | Workday, on days other than the two JICA days | 07:00–09:30 and 17:00–19:30 | the same 3 corridors, both directions | ≥ 12 (adds days, so day-to-day noise can be separated from model error) |
| D | Workday | 07:30–09:00 and 17:30–19:00 | centre, busy street: Peace Avenue westbound n4757944687 (Чин энх, 1.5 km east of the square) → w154431812 (Төв шуудан), and back | ≥ 10 per window |
| E | Workday, same day as D | 10:30–16:00 | the same Peace Avenue trip | ≥ 10 (the off-peak contrast for D) |

**Checklist for each trip, with `log_trip.py`:**
1. **Before leaving:** `python3 app.py --data data_ub_full --published --td --from-place <start id> --to-place <end id> --depart "<YYYY-MM-DD HH:MM>"`. Write down the TD **Time** and the snapshot **predicts** value. `log_trip.py`'s own printed prediction is the older Week XVI network, so the app's prediction goes into the note.
2. **Drive:** start the stopwatch at the start door and stop it at the end door. Note the main streets driven and any stop or detour.
3. **After arriving:** `python3 log_trip.py --from <start id> --to <end id> --minutes <M> --weather <clear|snow|rain> --depart "<YYYY-MM-DD HH:MM>" --congestion <green|orange|red> --note "app --td <P> min, snapshot <Q> min; route <streets>; stopwatch"`.
4. **Data rules:** never enter a number read from Google, Yandex or any other map app; only your own stopwatch. A trip with a stop or a detour still goes in, with the reason in `--note`.
5. **Coverage:** `python3 log_trip.py --summary` shows what is covered. `python3 speed_diag.py diagnose` then includes every trip in `trips.csv` automatically.

### 14.5 Verdict

- **Explained:** no part of the busy-road error. On whole real trips (24 runs, each corridor held out) the model is **not** too fast on busy roads, at peak, or on routes through the centre. Busy runs +1.6 %, trunk/primary +3.1 %, centre-crossing +3.3 %, all slightly too slow. No grouping explains more than chance. The tested slowdown made held-out predictions worse (12.4 → 12.9 %) and was dropped.
- **Not explained:**
  - **The scatter of runs into the centre:** 16.9 % mean error against 7.8 % for runs out of it.
  - **The 5 hand-picked worst sections,** where the model is 32–62 % too fast.
  - **Day-to-day noise:** about half of the remaining 12.4 % cannot be removed by any model that ignores the day (floor 6.5 %).
- **What the user's experience may reflect:** the worst stretches (as on the JICA sections) rather than whole trips. With these data it cannot be told apart from how the sections were chosen.
- **Missing real data:**
  - weekend trips (none);
  - off-peak trips (3);
  - more workday days than the two JICA days;
  - timed trips on central busy streets (Peace Avenue into the square) at peak and off-peak;
  - own trips with the route driven recorded.

The table in 14.4 lists them.

### 14.6 A prediction range: "typically A–B min" (`pred_range.py`, `app.py --range`, 2026-12-19/20)

**Goal:** next to the TD-Dijkstra minutes X, show a range that contains the real trip time about 80 % of the time. X itself does not change.

**Data, all REAL:**
- the 24 JICA2020 corridor runs;
- the one `trips.csv` trip, as a check only.

Nothing simulated; no Google or Yandex data.

**Pre-registration.** `results/range14_preregistration.json` was written at **2026-12-19 20:58:47**, before any coverage was computed. The coverage file is from 20:59:57, and `test_range14.py` checks that order. The method below and the verdict thresholds come from that file, unchanged. The code (`pred_range.METHOD`) and both result files hold the same text, and the test checks that too.
- **Form:** [X·e^−q, X·e^+q], symmetric in log.
- **q (split conformal):** the ⌈(n+1)·0.8⌉-th smallest of n held-out errors |log(measured / predicted)|. If that rank exceeds n, q is infinite.
- **Held-out test (nested leave-one-corridor-out):**
  - For target corridor c, the calibration set is the other two corridors' 16 runs. Each is predicted by a v2 refit made on the **third corridor only** (start v1, plus GPS2013), so it saw neither its own corridor nor c. With n = 16, q is the 14th smallest error.
  - Corridor c's 8 runs are predicted by the §13 fold that held c out.
- **Groups:** one pooled band. No group has ≥ 10 calibration runs in a fold, so per-group coverage is reported but not fitted.
- **Verdict rule, fixed before evaluation:** k of 24 covered.
  - **Reached** if k ≥ 20.
  - **Consistent** if 16 ≤ k ≤ 19: the exact two-sided binomial p against 80 % is ≥ 0.05 (16 → 0.122, 15 → 0.041). This is indicative only.
  - **Below target** if k ≤ 15.
- **Shipped band:** q from all 24 leave-one-corridor-out errors (n = 24, so the 20th smallest), one per graph.

**Fold q:**

| Graph | Corridor 1 | Corridor 2 | Corridor 3 |
|---|---|---|---|
| data_ub_full | 0.200 | 0.257 | 0.266 |
| data_osm | 0.314 | 0.255 | 0.382 |

**Held-out coverage** (`range14_coverage.json`, `range14_coverage_runs.csv`). In the tables, n = runs, k = covered; "faster" means the run was quicker than the range, "slower" means slower than it.

data_ub_full: **21 / 24 = 87.5 % → reached** (binomial p vs 80 %: 0.45). Mean width 48.7 % of X.

| Group | n | k | Coverage | Missed faster / slower | p vs 80 % |
|---|---|---|---|---|---|
| all | 24 | 21 | 88 % | 1 / 2 | 0.45 |
| into centre | 12 | 9 | 75 % | 1 / 2 | 0.72 |
| from centre | 12 | 12 | 100 % | 0 / 0 | 0.14 |
| morning | 12 | 10 | 83 % | 0 / 2 | 1.00 |
| evening | 12 | 11 | 92 % | 1 / 0 | 0.48 |
| corridor 1 (too few) | 8 | 5 | 62 % | 1 / 2 | 0.20 |
| corridor 2 (too few) | 8 | 8 | 100 % | 0 / 0 | 0.37 |
| corridor 3 (too few) | 8 | 8 | 100 % | 0 / 0 | 0.37 |
| summer day | 12 | 10 | 83 % | 1 / 1 | 1.00 |
| winter day | 12 | 11 | 92 % | 0 / 1 | 0.48 |

data_osm: **18 / 24 = 75 % → consistent** (p 0.61). Mean width 64.6 % of X.

| Group | n | k | Coverage | Missed faster / slower | p vs 80 % |
|---|---|---|---|---|---|
| all | 24 | 18 | 75 % | 3 / 3 | 0.61 |
| into centre | 12 | **6** | **50 %** | 3 / 3 | **0.019** |
| from centre | 12 | 12 | 100 % | 0 / 0 | 0.14 |
| morning | 12 | 8 | 67 % | 2 / 2 | 0.27 |
| evening | 12 | 10 | 83 % | 1 / 1 | 1.00 |
| corridor 1 (too few) | 8 | 5 | 62 % | 1 / 2 | 0.20 |
| corridor 2 (too few) | 8 | 6 | 75 % | 2 / 0 | 0.66 |
| corridor 3 (too few) | 8 | 7 | 88 % | 0 / 1 | 1.00 |
| summer day | 12 | 9 | 75 % | 2 / 1 | 0.72 |
| winter day | 12 | 9 | 75 % | 1 / 2 | 0.72 |

**The misses:**
- **data_ub_full:** all 3 are corridor 1 into the centre.
  - 07:00 summer: measured 80.5 min against a range of 52.8–78.8.
  - 07:00 winter: measured 84.2 min, same range.
  - 17:00 summer: measured 61.6 min against 75.9–113.1.
- **data_osm:** all 6 are runs into the centre: corridor 1 (the same three), corridor 2 at 07:00 (both days, faster than the range) and corridor 3 at 17:00 winter (116.8 min, above 52.1–111.8).

**Shipped** (`results/range14_band.json`):

| Graph | q | Range around X | Width |
|---|---|---|---|
| data_ub_full | 0.222 | **−19.9 % / +24.8 %** | 44.7 % of X |
| data_osm | 0.320 | **−27.4 % / +37.7 %** | 65.0 % of X |

**The trips.csv check (REAL, 1 trip):** Sukhbaatar Square → airport, 2026-12-09 08:15, measured 34 min. TD predicts 54.1, so the range is 43.4–67.6 and the trip is **outside** it. This proves nothing:
- it is one trip;
- the route driven is unknown;
- the snow effect is ASSUMED;
- the airport place is 1 km from the nearest road node.

**In the app.** `python3 app.py --data data_ub_full --published --td --range ...` adds one line:

`Range : typically 14-22 min (expected 17 min) | 80% range, calibrated on 24 runs from 3 corridors on 2 days (JICA 2019-2020, weekday peaks); held-out coverage 21/24. Not checked for weekends, off-peak or short trips.`

**Errors (each before any output):**
- `--range` without `--published --td --depart`;
- `--range` together with `--bottlenecks` or `--speed-correction` (the band was calibrated on plain TD predictions only);
- `--range` on a graph without a band, such as the toy graph.

**Limits, in plain words:**
- **The band is wide.** The held-out bands average **48.7 %** (data_ub_full) and **64.6 %** (data_osm) of the prediction. For a 40-min prediction on data_ub_full that is 32–50 min. The range reaches its coverage by being wide, not by the prediction being good.
- **The calibration errors come from single-corridor refits.** Those fits are weaker than the two-corridor folds whose predictions are being tested. The intended effect is a conservative band, in which case the held-out coverage may be inflated. In the numbers this holds only partly. Measured as mean e^|log err| − 1:
  - data_ub_full: the calibration sets average 14.9 % error against 13.3 % for the tested predictions, but the corridor-1 fold is only 11.6 %. That gives the narrowest band (q 0.200), and all three data_ub_full misses are there.
  - data_osm: the calibration sets average 20.0 % against 21.2 %, so they are not conservative on average.
- **Into the centre is under-covered on data_osm:** 6 / 12 (p = 0.019). All data_ub_full misses are corridor 1 into the centre.
- **The evidence is small.**
  - Every group has fewer than 10 runs per fold.
  - The 24 runs are not independent: 3 corridors × 2 days × 2 periods × 2 directions, on 6 distinct routes.
  - There are only 2 weekdays, and all runs are at peaks (start 07:00–08:35 and 17:00–19:49).
  - Nothing is known about weekends, off-peak trips or short trips.
  - The binomial p values are indicative only.

**Decision:** shipped as an opt-in flag. The default output is unchanged (14.8).

### 14.7 Optional bottleneck overlay (`bottlenecks.py`, `app.py --bottlenecks`) — UNVALIDATED

**What it does.** It takes the 5 slow-section speeds JICA measured inside its 2020-09-17 (Thursday) runs. They are REAL, from the final report, Figs 3.45–3.46 (source id JICA2020; see 14.2). Each is applied as a **speed cap** on that section's graph edges:
- only during the window in which JICA measured it;
- only on workdays;
- each edge's time becomes max(model time, km / measured km/h). It is never lowered, so the speed is never raised;
- nothing else changes: not other streets, not other hours, not weekends.

**What it is not:**
- it is not fitted and not generalised to other streets;
- there is no independent measurement to test it on: the 5 numbers are the only measurements of these sections, JICA chose them because they were slow, and they are from one summer day;
- **no accuracy gain is claimed.**

**Mapping** (`results/bottlenecks14_jica.json`): the edges are those `ub_published.JICA2020_SEGMENTS` already places (street name + direction + longitude range).

| Section | Window(s), cap | data_ub_full | data_osm | On a modelled JICA route? |
|---|---|---|---|---|
| Dilav Khutagt Jamsranjav St, eastbound (published 2.8 km) | 07:00–08:34 ≤ 8.8 km/h; 17:00–18:07 ≤ 7.6 km/h | 11 edges, **1.61 km**, secondary, 3.2–4.7 km from the square | 3 edges, 1.61 km | **none** (measured in corridor-1 runs, but the modelled corridor-1 routes do not use it) |
| same, westbound (published 3.2 km) | 18:07–19:20 ≤ 8.7 km/h | 11 edges, 1.61 km | 3 edges, 1.61 km | none |
| Peace Avenue westbound (published 3.2 km) | 07:00–08:07 ≤ 6.2 km/h; 17:00–18:35 ≤ 5.8 km/h | 31 edges, 3.16 km in **2 chains**, trunk, 0.2–3.0 km from the square | 23 edges, 3.15 km, 2 chains | **corridor 3** routes (out and home), though it was measured in corridor-2 runs |

**Mapping limits:**
- **Dilav Khutagt Jamsranjav:** the named street covers only **1.61 km** of the published 2.8–3.2 km. The rest of JICA's section is on edges with other names, and those are not capped.
- **Peace Avenue westbound has an uncapped gap near lon 106.929–106.930.** It is one 43 m trunk edge, J18064 → J18022, named "Арслантай гүүр" (the Lion Bridge). It sits at the junction node "Peace Avenue / Арслантай гүүр". Because its road name differs, it is **left open**: it is not clearly the same street, and the rule is to cap only the named street.
- **Peace Avenue and corridor 3:** the Peace Avenue edges also lie on the JICA **corridor 3** routes, although JICA measured the section in **corridor 2** runs. The overlay therefore changes corridor 3 predictions, and those changes cannot be validated: the cap and the corridor 3 runs come from the same source and, in summer, the same day.

**What it changes** (`results/bottlenecks14_effect.json`, `bottlenecks14_effect_queries.csv`). Setup: data_ub_full, TD-Dijkstra, clear weather, default parameters. 40 places within 4 km of Sukhbaatar Square (seed 14), all 1 560 ordered pairs, each departure on Wednesday 2026-12-23 unless marked Saturday. "Uses overlay edges" counts plain routes that touch any capped edge, whether or not its window is active.

| Departure | Kind | Queries | Plain route uses overlay edges | Time changed | Route changed | Mean added min (all / changed only) | Max added | Route change saves vs keeping the plain route |
|---|---|---|---|---|---|---|---|---|
| 07:15 | in window | 1 560 | 249 | 249 | 168 | 0.22 / 1.37 | 6.28 min (51 %) | 6.43 min |
| 07:45 | in window | 1 560 | 249 | 249 | 167 | 0.22 / 1.36 | 6.28 (51 %) | 5.94 |
| 17:15 | in window | 1 560 | 371 | 371 | 289 | 0.63 / 2.66 | 12.41 (58 %) | 4.45 |
| 17:45 | in window | 1 560 | 375 | 375 | 293 | 0.64 / 2.66 | 12.45 (57 %) | 4.34 |
| 18:15 | in window | 1 560 | 375 | 316 | 163 | 0.38 / 1.90 | 6.68 (37 %) | 1.54 |
| 12:00 | control: no window | 1 560 | 308 | **0** | **0** | 0 / 0 | 0 | — |
| 21:00 | control: no window | 1 560 | 237 | **0** | **0** | 0 / 0 | 0 | — |
| Sat 17:45 | control: weekend | 1 560 | 375 | **0** | **0** | 0 / 0 | 0 | — |

- **Controls:** all three are exactly zero, as they must be, so no bug.
- **In the windows:** 16–24 % of central queries get slower, by 1.4–2.7 min on average when they change and at most 12.5 min (+58 %). Most of the changed queries also change route: the router detours around the capped Peace Avenue stretch. Where it does, the detour saves 1.5–6.4 min on average against keeping the plain route under the cap.
- **At 18:15:** fewer routes change because the Dilav eastbound window has ended (18:07) and the westbound one has begun.

**JICA corridor routes** (fixed routes, driven at the windows' starts):

| Route | 07:00 plain → overlay | 17:00 plain → overlay | Capped km on the route |
|---|---|---|---|
| corridor 3 into the centre | 62.1 → 75.5 min (**+13.4**) | 88.5 → 98.3 (+9.9) | 2.64 |
| corridor 3 from the centre | 66.3 → 67.9 (+1.5) | 93.1 → 94.7 (+1.6) | 0.24 |

Corridors 1 and 2 are unchanged: their modelled routes use no capped edge. For context only, not a validation (the default parameters were fitted on these runs, and the cap's source is the same JICA survey): corridor 3 into the centre was measured at **62.4 and 58.0 min at 07:00** and 92.5 and 114.4 min at 17:00. At 07:00 the overlay therefore moves the prediction **away** from both measured runs. That is a warning sign against using it in the morning on this route, not evidence for it.

**In the app.** `python3 app.py --data data_ub_full --published [--td] --bottlenecks [FILE] ...` does three things:
- prints the overlay line (sections, windows, caps, source, UNVALIDATED);
- writes a WARNING to stderr;
- caps the snapshot weights and, with `--td`, the TD table. Rows whose slot centre is outside every window are shared, not copied, and linear interpolation ramps the cap in and out over ≤ 10 min.

**Errors (each before any output):** `--bottlenecks` without `--published --depart`; a missing file; a graph with no edge mapping (the toy graph).

**Decision:** opt-in only, marked UNVALIDATED; the default output is unchanged. It would need to be dropped or re-tested once own timed trips on Peace Avenue westbound exist (14.4, trips D and E).

**Run note:** the first attempt at the effect study forked 8 workers. One data_ub_full TD table peaks at about 2.4 GB, so 8 at once (~19 GB) do not fit in this machine's 15 GB, and that run did not finish. The study now uses 2 workers, each exiting after one departure (5 min 13 s), and refuses to overwrite existing output.

### 14.8 Checks of this step (2026-12-20)

- **Bug found and fixed in `app.py`:**
  - The `--range` / `--bottlenecks` edit had added `DEFAULT_BOTTLENECKS = os.path.join(...)` at module level, but `import os` existed only inside two functions. **Every `app.py` call crashed with NameError** until `import os` was added once at the top.
  - The constant was also moved out from under the GRAPH_PARAMS comment.
  - The overlay file is now loaded before any output, so a bad file or graph gives a clean error, not a half-printed header.
- **Default output byte-identical:** the 8 queries of the earlier check (`cases.sh`: data_ub_full with and without `--td`, `--roads`, snow, data_osm with and without `--td`, the toy graph `--published`, Week XIII `--weather/--time`) were rerun. Outputs are identical, ms timings masked, to both baselines captured before the edits: `before15`, made just before the `--range` / `--bottlenecks` edits, and `before14`.
- **Tests:** `test_range14.py` (added to `run_tests.py`) covers:
  - conformal_q ranks and the inf case;
  - band symmetry and covered();
  - verdict thresholds and binomial p on hand values;
  - the stored results (pre-registration order, q, 21/24, 18/24, shipped %);
  - the overlay on a toy graph (caps only, never lowers, window edges, workdays only, listed edges only, apply_table row sharing);
  - the real mapping (road names);
  - the app flags and all error messages.
- **Full suite:** `python3 run_tests.py` → **16/16 suites pass** (2026-12-20).
- **Unchanged:** td_dijkstra and the RL were not changed, and no earlier result file was overwritten.

### 14.9 Time-of-day and weekend ratios against UNESCAP SUTI 2021 (`suti_check.py`, 2026-12-20) — check only, nothing fitted

**Source:** UNESCAP, *SUTI Mobility Assessment Report, Ulaanbaatar* (2021), https://www.unescap.org/sites/default/d8files/knowledge-products/SUTIMobilityAssessmentReport_Ulaanbaatar.pdf. It is added as `SUTI2021` to `ub_published.SOURCES` and `published_sources.csv`, marked **held-out check only**. No parameter was fitted, refitted or changed in this step; the default v2 parameters (`results/published_calibration.json`) were only read.

**Caveats, recorded with the source:**
- The speeds are **BUS speeds, including stops**. They come from the Public Transport Department / AIRI, and the **method is not stated**.
- **Bus speed is not car speed.** A bus also loses time at stops, and weekend dwell times may differ from weekday ones. So only **ratios** are compared, never absolute speeds.
- The Fig 1-63 values are **rough**: read from coloured map classes 10 km/h wide, by the user's own pixel count.

**Labels:** REAL = a number printed in the report. IMAGE-DERIVED = approximate, read from a figure. MODEL = v2 default parameters on data_ub_full.

**Published figures used:**
- **REAL, Fig 1-60 (2018):** average bus speed 11.35 km/h on weekdays and 15.66 on weekends, a ratio of **1.38**.
- **REAL, Table 1-16 (Traffic Control Center, 2017):** vehicles per hour at 6 Enkhtaivan (= Peace) Avenue junctions, 08:00–09:00 / 12:00–13:00 / 17:30–18:30. The table heading says "Estimated" while the text says observed.
- **IMAGE-DERIVED, Fig 1-63 (October 2019 bus speed maps, classes 4–10 … 51–70 km/h):** mean class-midpoint speed, route-length weighted. The middle maps are captioned "5:30–7:30 PM" on the page, but their titles say 12:30–14:30, so they are read as midday.
  - Weekday 16.6 / 16.4 / 14.8 km/h (central box 13.9 / 13.7 / 11.2).
  - Weekend 27.0 / 18.0 / 17.7 km/h.

**Model side (MODEL).**
- **Setup:** v2 default parameters, data_ub_full, clear weather, school term.
- **Time-averaging:** each window (07:30–09:30, 12:30–14:30, 17:30–19:30) is averaged like the JICA runs: P(C) averaged minute by minute over the window with the smooth profile, then E[t] per street.
- **Streets:** trunk / primary / secondary (including `_link`), city-wide and within 2 km of Sukhbaatar Square.
- **Averages:** two are reported. The length-weighted mean of street speeds is closest to the image method; total km / total hours is what the rest of the project reports. They give the same ratios to within 0.03.
- **Outputs:** `results/suti14_ratios.json`, `results/suti14_speeds.csv`.

**Speeds (km/h, total km / total hours; MODEL):**

| | Weekday morning | Weekday midday | Weekday evening | Weekend morning | Weekend midday | Weekend evening |
|---|---|---|---|---|---|---|
| City-wide | 18.3 | 16.4 | 14.0 | 23.1 | 13.9 | 14.0 |
| Within 2 km of the square | 11.5 | 10.1 | 8.4 | 15.2 | 8.3 | 8.4 |
| P(high congestion) | 0.27 | 0.34 | 0.48 | 0.14 | 0.49 | 0.48 |

**Ratios, published vs model.** The published column is IMAGE-DERIVED except the 1.38 (REAL). Gap = model − published.

| Ratio | Published | Model, city-wide (length-weighted / km÷hours) | Gap | Model, within 2 km | Published central box |
|---|---|---|---|---|---|
| Weekday midday / morning | 0.99 | 0.90 / 0.89 | **−0.09 to −0.10** | 0.88 | 0.99 (gap −0.11) |
| Weekday evening / morning | 0.89 | 0.78 / 0.76 | −0.11 to −0.13 | 0.74 / 0.73 | 0.81 (gap −0.07 to −0.08) |
| Weekend / weekday, morning | 1.63 | 1.24 / 1.26 | **−0.36 to −0.38** | — | — |
| Weekend / weekday, midday | 1.10 | 0.86 / 0.85 | **−0.24 to −0.25** (the model has weekend midday *slower*) | — | — |
| Weekend / weekday, evening | 1.20 | 1.00 / 1.00 | −0.20 | — | — |
| Weekend midday / morning | 0.67 | 0.62 / 0.60 | −0.04 to −0.07 | — | — |
| Weekend evening / morning | 0.66 | 0.63 / 0.61 | −0.03 to −0.05 | — | — |
| Weekend / weekday, whole day (REAL, Fig 1-60) | **1.38** | 0.98 (mean of hourly speeds 07–21 h); 1.05 (mean of the 3 windows) | **−0.33 to −0.40** | — | — |

**Junction counts (REAL, Table 1-16).** Midday / morning volume ratios:
- East 4-way 1.00; Wrestling Center 1.03; Central Post Office 1.04; West 4-way 1.19; 25 Pharmacy 1.08; Sapporo 1.08.
- Mean **1.07**; evening / morning 1.03.

Midday volumes are as high as the peaks. At volume/capacity 2.2–3.5 the junctions are saturated all day, and at saturation volume stops tracking demand, so the counts **cannot tell** whether midday speeds dip. They do argue against a large midday *recovery* in the centre.

MODEL on Peace Avenue within 3 km of the square, the stand-in for these junctions: weekday 16.0 / 15.0 / 13.8 km/h; E[c] 0.55 / 0.58 / 0.63.

**JICA2021 midday check (task 2).**
- Section 12 had already made this check, in aggregate. The JICA2021 corridors are not placed on the graph, so the model is driven on the three JICA2020 corridor routes at weekday 15:00–17:00.
- **Recomputed with the current defaults, it reproduces §12:**

| | Speed |
|---|---|
| MODEL, 15:00–17:00 | **12.0 km/h** |
| REAL, JICA2021 central-corridor average (12 video-car runs, 9.0–23.1) | **14.7 km/h** |
| Gap | **−18 %**: inside the run range, but the model is slower |

- **Off-peak against peak** (different corridors and years, so rough):
  - REAL: JICA2021 off-peak 14.7 against the JICA2020 peak runs 12.0 gives **1.22**.
  - MODEL, on the same routes: 15–17 h 12.0 against the peak runs 12.1 gives **0.99**. Its 12:30–14:30 is 12.1 and its 07:30–09:30 13.6.
- **Reading:** at the peaks, where it was fitted, the model is right on average. In the afternoon off-peak it does not speed up, while the real cars did, by about 20 %. This is the only REAL **car** evidence on midday, and it points the same way as the bus maps: the model's weekday midday is too slow.

**Why the model looks like this** (the fitted demand means `m`; read only, not changed):
- **Weekdays:** morning 0.55, midday **0.83**, evening 2.00. The fit put more demand at midday than in the morning. The midday value comes almost only from the GPS2013 midday cells (one car, November 2013; only the last minutes of the morning return runs touch the midday ramp); the morning one is pinned by the JICA runs that start at 07:00.
- **Weekends:** morning **0.00** and midday and evening **2.00**, both bounds. That comes from one 2013 Saturday near the markets (already noted in §12). As a result, weekend evening is identical to weekday evening, and from 10:00 to 19:00 the weekend is slower than a weekday (13.9 against 16.4 km/h).

**Plain findings (check only, nothing changed):**
- **Midday dip on weekdays.** The model is 10–12 % slower at midday than in the morning. The bus maps show no dip (0.99), and the only real car data (JICA2021, 15–17 h) were about 20 % *faster* than the peaks, where the model stays flat (0.99).
  - The bus-map gap (−0.09 to −0.11) is about one class-resolution step: a 1.5 km/h drop at ~16 km/h can stay inside one 10 km/h class. On the bus maps alone it is therefore not conclusive.
  - Together with JICA2021, the evidence leans towards the model being **too slow at weekday midday**. The junction counts do not decide it.
- **Weekday evening/morning:** the model's evening is 0.76–0.78 of the morning against 0.89 published (central 0.73 against 0.81). This is the same direction (evening slowest, as ISDE2026 also says), but the model's evening drop is larger.
- **Weekends are not plausible in the model.**
  - Whole day: REAL 1.38 against model 0.98–1.05.
  - Morning: 1.63 against 1.24–1.26. Midday: 1.10 against 0.85–0.86. Evening: 1.20 against 1.00.
  - The model's weekend **midday is slower than a weekday midday**; every published figure says weekends are faster.
  - Part of the bus ratio may be stop dwell (fewer passengers on weekends), so the car ratio is likely below 1.38, but not below 1.
  - The weekend within-day shape (midday/morning 0.60–0.62 against 0.67) roughly matches. **What is wrong is the weekend level from 10:00 on, not the shape.**
  - (ISDE2026, recorded in §12 as a published finding, puts weekday and weekend congestion close together, 1.68 against 1.61. That is another reason the true car ratio may be well below the bus 1.38.)
- **Not done (as instructed):** no refit, no change to `m`, td_dijkstra or the RL. A fix needs real car trips (below), not bus ratios.

**Real car trips that would settle it** (stopwatch, door to door, `log_trip.py`, the §14.4 checklist and corridor place ids):

| # | Day | Window | Route | How many | Settles |
|---|---|---|---|---|---|
| F | Workday | 12:30–14:30 | the 3 JICA corridors, both directions | ≥ 12 (6 routes × 2 days) | weekday midday dip (model 10–12 % slower than morning) |
| G | Same workdays as F | 07:30–09:30 | the same routes | ≥ 12 | the paired morning for F (same days, so day-to-day noise cancels) |
| H | Saturday and Sunday | 07:30–09:30 and 12:30–14:30 | the same routes | ≥ 12 per window | weekend morning vs midday, and the weekend level (model: weekend midday slower than weekday) |
| I | Workday, same week as H | 12:30–14:30 | Peace Avenue westbound n4757944687 → w154431812 and back | ≥ 10 | central midday on the counted street (Table 1-16) |

These overlap with §14.4 trips A–C (A: weekend; B: off-peak; C: more workdays). Running F and G on the same days as C covers both questions.

**Tests:** `test_suti14.py` (added to `run_tests.py`) checks:
- the SUTI2021 entry: URL, caveats, held-out only, not among the fitted parameters' sources, and the CSV row;
- the published ratios by hand;
- that the stored result used the current parameters and that one window reproduces;
- that the JICA2021 number equals §12's.

Full suite: **17/17 suites pass** (2026-12-20).

### 14.10 More published held-out checks: hourly bus speed, congestion timing, city speeds, JICA 2012 travel times (`profile_check.py`, `jica2012.py`, 2026-12-20) — check only, nothing fitted

*Numbering:* the request asked for a new 14.9, but 14.9 already holds source A (UNESCAP SUTI 2021, entry `SUTI2021`, added in the previous step and unchanged here), so this is 14.10. No parameter was fitted, refitted or changed; `results/published_calibration.json`, td_dijkstra and the RL were only read or not touched.

**None of these sources is street-level car speed.** SUTI2021 and UNCRD2018 are bus speeds (stops included); GOGO2026 and the city figures are city-level numbers with no method; JICA 2012 is a timed run between two junctions, vehicle type not stated, and from 2012. Only ratios (shape) are compared where the level is not comparable.

**Labels:** REAL = a number printed in a source (method usually not stated). REAL-approximate = read from an image, or from a search snippet / extracted text not checked against the original. UNCONFIRMED = the original could not be read here. MODEL = v2 default parameters on data_ub_full.

**Sources added to `ub_published.SOURCES` and `published_sources.csv`** (none has a `use` starting with "fit", so no fit can pick them up; test `test_sources14.py`):

| id | What | Label | Status |
|---|---|---|---|
| SUTI2021 (A) | bus speeds 2018, junction counts 2017, bus-speed maps 2019 | REAL / REAL-approximate | already in §14.9; unchanged |
| UNCRD2018 (B) | UNCRD 11th EST forum, 5 Oct 2018: hourly **bus** speed 06–23 h (18 values) | **UNCONFIRMED** | the PDF returned HTTP 403 here (download blocked), so which of the merged weekday/weekend series the values belong to was **not** checked. To confirm: save `11th-est_ams3-p3.pdf` into `published/` and read the chart. |
| GOGO2026 (C) | city governor's office via gogo.mn, 30 Jan 2026: peak congestion lasts until 10:30–11:30, 13:30–14:30, 20:30–21:30; 590–610 thousand vehicles/day (UTV ≈ 620,000) | REAL-approximate | search snippet only; page body not read. The vehicle counts have no model counterpart and are only recorded. |
| CITY2021 (D) | 2021 city study: 13 km/h average, 8–9 peak | REAL | **the same figures as UB2021, which set the fit's level (§11)**: circular, not a held-out check |
| CITY2022 (D) | 8.9–10.8 km/h rush hours (2020/2022) | REAL | held-out; method and streets not stated |
| AIRI2024 (D) | 12 km/h average (AIRI slide, Nov 2024) | REAL | held-out; method and streets not stated |
| JICA2012 (E) | JICA Ajilchin flyover preparatory survey, travel time survey (annex AN-176..AN-199) | REAL (2012) | parsed here (below); ratios only |

**Model setup (MODEL):** v2 default parameters, data_ub_full, workday unless stated, school term, clear weather. Each window is time-averaged minute by minute with the smooth profile, as for the JICA runs. Main roads = trunk / primary / secondary (incl. `_link`) city-wide, as in §14.9; "central" = those within 2 km of Sukhbaatar Square. Speeds are total km / total hours. Definitions follow §11: *average* = mean of the weekday morning (07:30–09:30), midday (12:30–14:30) and evening (17:30–19:30) windows; *peak* = the weekday evening window. Output: `results/profile14_checks.json`, `results/profile14_hourly.csv`.

#### (a) Level: model city speeds against the published city figures

| | MODEL city-wide main roads | MODEL central (≤ 2 km) | Published | Gap city-wide / central |
|---|---|---|---|---|
| Average (mean of 3 windows; 07–21 h hourly mean in brackets) | 16.2 (16.5) | 10.0 (10.2) | 13 (2021, **circular**) | +3.2 / −3.0 |
| | | | 12 (AIRI 2024) | **+4.2 / −2.0** |
| Peak (evening 17:30–19:30; worst hour 18:00) | 14.0 (13.9) | 8.4 (8.3) | 8.9 (2021, **circular**) | +5.1 / −0.5 |
| | | | 8.9–10.8 (2020/2022) | **above by 3.2–5.1 / below by 0.5–2.4** |
| Morning peak 07:30–09:30 | 18.3 | 11.5 | 8.9–10.8 | above by 7.5–9.4 / above by 0.7–2.6 |

- The published figures bracket the model: its **city-wide main roads are 25–60 % faster** than every city figure, its **central streets are below** them (average 17–23 % below 12–13; evening 5–22 % below 8.9–10.8). Which streets the published "city average" covers is not stated, so this check **cannot tell** whether the model's level is too fast or about right. (The fit set the level on the GPS2013 road categories scaled to 13 / 8.9 — §11 — not on "all trunk/primary/secondary streets", so the city-wide figure is a different average from the one that was fitted.)
- One thing it does show: the 2024 average (12) and the 2020/2022 rush-hour range (8.9–10.8) are close to the 2021 figures, so the level the fit used has not moved much since 2021 by these sources.

#### (b) Weekday hour by hour (06–23 h) and the midday dip

| Hour | 06 | 07 | 08 | 09 | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 | 20 | 21 | 22 | 23 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| UNCRD2018 bus (UNCONFIRMED) | 31.0 | 14.6 | 10.9 | 11.0 | 11.2 | 11.4 | 11.1 | 11.0 | 11.1 | 11.0 | 11.0 | 11.0 | 11.2 | 11.8 | 13.4 | 17.4 | 29.6 | 31.5 |
| MODEL city-wide main roads | 19.3 | 18.3 | 18.3 | 18.0 | 16.6 | 16.4 | 16.4 | 16.4 | 16.4 | 16.4 | 16.0 | 14.1 | 13.9 | 15.0 | 18.2 | 22.3 | 23.1 | 23.1 |
| MODEL central | 12.3 | 11.5 | 11.5 | 11.3 | 10.3 | 10.1 | 10.1 | 10.1 | 10.1 | 10.1 | 9.8 | 8.5 | 8.3 | 9.1 | 11.4 | 14.6 | 15.2 | 15.2 |

(Hour h = h:00–h+1:00 for the model; the chart's own hour convention is unknown.)

| Ratio | MODEL city-wide (windows / hour sets) | MODEL central | UNCRD2018 bus, UNCONFIRMED (hours 8–9, 12–13, 18–19) | SUTI2021 bus maps (REAL-approx., §14.9) | Gap, model − published |
|---|---|---|---|---|---|
| midday / morning | 0.89 / 0.90 | 0.88 / 0.89 | 1.01 | 0.99 | **−0.09 to −0.13** |
| evening / morning | 0.77 / 0.80 | 0.73 / 0.77 | 1.05 | 0.89 | −0.09 to −0.12 (SUTI), −0.25 to −0.28 (UNCRD) |
| midday / evening | 1.17 / 1.13 | 1.20 / 1.16 | 0.96 | 1.11 | +0.02 to +0.06 (SUTI), +0.17 to +0.24 (UNCRD) |
| 06 h / 08 h (night vs peak) | 1.06 | 1.07 | 2.84 | — | **−1.8** |
| 22 h / 18 h | 1.67 | 1.82 | 2.64 | — | −0.8 to −1.0 |

- **Midday dip:** the model is 10–12 % slower at weekday midday than in the 07:30–09:30 morning. Neither bus source shows a dip (UNCRD 1.01, SUTI 0.99). The UNCRD series is a flat ≈ 11 km/h plateau from 08 to 18 h: morning, midday and evening are the same, so on buses there is no distinct morning or evening peak either.
- **Day vs night:** UNCRD has buses almost 3× faster at 06 h and 22–23 h than in the day; the model's 06:00 is barely faster than its morning peak (1.06) and its night is only 1.7–1.8× its evening. Part of this is bus-specific (fewer stops and passengers at night), but the size of the difference suggests the model's **early morning (06–07 h) is too congested** — the smooth profile ramps into the morning band from 06:00.
- Because UNCRD's series is UNCONFIRMED (it may be the weekday series, the weekend one or a mix), these numbers can only support, not settle, anything.

#### (c) Congestion timing (GOGO2026, search snippet): "peak congestion lasts until 10:30–11:30, 13:30–14:30 and 20:30–21:30"

| Window (weekday) | MODEL city-wide km/h | E[c] | P(high) | speed / morning peak | speed / evening peak |
|---|---|---|---|---|---|
| 07:30–09:30 (morning peak) | 18.3 | 0.540 | 0.27 | 1.00 | 1.31 |
| 10:30–11:30 | 16.4 | 0.589 | 0.34 | 0.89 | 1.17 |
| 11:30–12:30 (after) | 16.4 | 0.589 | 0.34 | 0.89 | 1.17 |
| 13:30–14:30 | 16.4 | 0.589 | 0.34 | 0.89 | 1.17 |
| 14:30–15:30 (after) | 16.4 | 0.589 | 0.34 | 0.89 | 1.17 |
| 17:30–19:30 (evening peak) | 14.0 | 0.658 | 0.48 | 0.76 | 1.00 |
| 20:30–21:30 | 20.3 | 0.495 | 0.21 | 1.11 | **1.45** |
| 21:30–22:30 (after) | 23.1 | 0.452 | 0.14 | 1.26 | 1.65 |

- **Morning end (10:30–11:30):** the model is *more* congested then than at 07:30–09:30 (the fitted midday demand 0.83 is above the morning's 0.55), so "congestion lasts until 10:30–11:30" holds trivially — but the model has no end to it: its 10:00–17:00 band is one flat plateau, identical at 11:30–12:30, 13:30–14:30 and 14:30–15:30. The snippet implies peaks that *end* at 11:30 and 14:30; the model cannot show that.
- **Evening end (20:30–21:30):** the snippet says peak congestion lasts until then; in the model, congestion has mostly gone (speed 1.45× the evening peak, P(high) 0.21, below the morning peak's 0.27). The model's evening peak ends **about an hour earlier** than the snippet says. UNCRD's buses agree with the snippet more than with the model: 13.4 km/h at 20 h, still only 1.2× their 18 h speed, against 1.3× in the model.
- Weight: low. It is a search snippet with no method, and "lasts until" may mean the tail of a peak, not its level.

#### (d) Weekend / weekday (from §14.9, not recomputed; SUTI2021 bus, REAL-approximate except the whole-day 1.38 REAL)

| Ratio | MODEL | Published | Gap |
|---|---|---|---|
| weekend / weekday, 07:30–09:30 | 1.26 | 1.63 | −0.36 |
| weekend / weekday, 12:30–14:30 | 0.85 | 1.10 | −0.25 |
| weekend / weekday, 17:30–19:30 | 1.00 | 1.20 | −0.20 |
| weekend / weekday, whole day (REAL Fig 1-60) | 0.98 | 1.38 | −0.40 |

Bus speed is not car speed (weekend bus dwell at stops is shorter), so the true car ratio is probably below 1.38, but every published figure says weekends are faster; the model's weekend midday and evening are slower than or equal to a weekday's (§14.9: weekend demand fitted at its bounds from one 2013 Saturday).

#### JICA 2012 travel time survey (E): parsed, placed and compared (`jica2012.py`)

**Source and extraction (REAL, 2012).** `https://openjicareport.jica.go.jp/pdf/1000011319_01.pdf` (downloaded here; kept as `published/jica2012_1000011319_01.pdf`, sha256 `df08ad49…e63e6e`). It is the annex volume of the *Preparatory survey for the Ajilchin flyover construction project in Ulaanbaatar* (JICA, June 2013); the travel time survey is in the subcontractor's (MCPC) "Final report for Traffic Count Survey", §1.3. PDF pages 182–205 = annex AN-176..AN-199 were extracted with `pdftotext -layout` to `published/jica2012_annex_AN176-199.txt`, which the parser and tests read.
- Each sheet is one **one-way run**: 7 (R-1) or 8 (R-2) checkpoints, each with the segment distance from the previous checkpoint and the clock time passed, plus stop/restart times by cause (congestion, signal, left turn …).
- The "Time Period" and "Sample No" tick boxes do not survive text extraction. The period and sample of each run come from the **published summary tables** (AN-185/186, AN-198/199), whose columns are labelled "M-First", "I-Second" etc. and list each route and direction in time order. Checks: every sheet's km sum equals its summary table's total, and every sheet time equals the summary's hours (±0.005 h). One sheet error: R-1 E-Third passes checkpoint 2 three seconds after the start (19:10:34 → 19:10:37); end-to-end time is unaffected.
- **Vehicle type: not stated** in the travel time pages (the traffic counts elsewhere in the annex classify vehicles, but nothing says what drove the runs).
- **Design, as found (it differs from the summary given to me in two ways):** 9 one-way runs per route, not 3 round trips per period — 3 runs per period, alternating direction (R-1: A, B, A in the morning, B, A, B off-peak, A, B, A evening; R-2: A, B, A in each). Dates on the sheets: **R-1 2012-05-14, R-2 2012-05-07** (both Mondays; the annex text says "inbound 17 May, outbound 7 May", which does not match the sheets — the sheets are used).
- **The periods are not the usual peaks.** The survey text says morning 09:00–11:00, off-peak 13:00–15:00, evening 18:00–20:00. The "morning" runs actually ran **09:17–10:41 (R-1) and 10:09–11:54 (R-2)**, i.e. *after* the morning peak; R-2's "evening" ran **20:10–21:37**, after the evening peak. Only R-1's evening (18:00–19:53) is a real peak.

**Runs (REAL, 2012)** — `results/jica2012_runs.csv`. Direction A = IS-2 (3-leg junction Ikh Toiruu / Narni St) → IS-1 (4-leg junction Ajilchin St / Chinggis Ave); B = back.

| Route | Dir | Date | Label | Start → end | km | min | km/h |
|---|---|---|---|---|---|---|---|
| R-1 | A | 2012-05-14 | M-First | 09:17:39 → 09:42:25 | 6.72 | 24.8 | 16.3 |
| R-1 | B | | M-Second | 09:43:49 → 10:12:23 | 6.57 | 28.6 | 13.8 |
| R-1 | A | | M-Third | 10:12:59 → 10:41:11 | 6.72 | 28.2 | 14.3 |
| R-1 | B | | I-First | 13:00:01 → 13:17:56 | 6.57 | 17.9 | 22.0 |
| R-1 | A | | I-Second | 13:18:10 → 13:43:01 | 6.72 | 24.9 | 16.2 |
| R-1 | B | | I-Third | 13:43:47 → 14:03:50 | 6.57 | 20.1 | 19.7 |
| R-1 | A | | E-First | 18:00:01 → 18:45:23 | 6.72 | 45.4 | 8.9 |
| R-1 | B | | E-Second | 18:46:29 → 19:10:15 | 6.57 | 23.8 | 16.6 |
| R-1 | A | | E-Third | 19:10:34 → 19:53:27 | 6.72 | 42.9 | 9.4 |
| R-2 | A | 2012-05-07 | M-First | 10:09:15 → 10:34:30 | 5.37 | 25.2 | 12.8 |
| R-2 | B | | M-Second | 10:35:30 → 11:20:20 | 5.77 | 44.8 | 7.7 |
| R-2 | A | | M-Third | 11:24:10 → 11:54:10 | 5.37 | 30.0 | 10.7 |
| R-2 | A | | I-First | 13:55:10 → 14:17:20 | 5.37 | 22.2 | 14.5 |
| R-2 | B | | I-Second | 14:19:30 → 15:12:00 | 5.77 | 52.5 | 6.6 |
| R-2 | A | | I-Third | 15:13:40 → 15:36:10 | 5.37 | 22.5 | 14.3 |
| R-2 | A | | E-First | 20:10:50 → 20:43:50 | 5.37 | 33.0 | 9.8 |
| R-2 | B | | E-Second | 20:44:50 → 21:09:26 | 5.77 | 24.6 | 14.1 |
| R-2 | A | | E-Third | 21:12:50 → 21:37:15 | 5.37 | 24.4 | 13.2 |

Speeds are shown for checking only: **2012 speeds are not compared with the model**, only ratios.

**Placing the routes on data_ub_full (ASSUMED from the checkpoint names).** IS-1 = node J12639 (Chinggis Avenue / Ажилчны гудамж). IS-2 = Narny road where the ring-road link (Undsen khuuliin st) meets it (47.9090, 106.8954): the graph has no node shared by "Их тойруу" and Narny road; the junction was 3-leg in 2012. The path follows the named streets through ordered waypoints (other streets count 3×):
- **R-1:** Narny road west (railway-station junction) → Peace Avenue at Narni St → Peace Avenue west to the Sapporo roundabout (= Peace Ave / Ajilchin St, next to the "Саппоро" stop) → Ajilchin St south (Gurvaljin bridge, Gobi) → IS-1.
- **R-2:** Narny road east (Urbanek, Road Department) → Chinggis Avenue south over the Peace Bridge → the 120 bus stop and roundabout → Chinggis Avenue west (APU, Tsagaan Khaalga) → IS-1. (A waypoint at the 120 stop/roundabout snapped to the other carriageway and forced a 1.5 km lap, so none is used there.)

| | Routed on data_ub_full | Published | Difference |
|---|---|---|---|
| R-1 A | **7.72 km** | 6.72 | **+15 %**: at the Ajilchin bend (47.8983, 106.8587) the graph has no direct left turn from southbound Ajilchin onto its eastbound section, so the route makes a 0.69 km loop; the published Sapporo → IS-1 distance (3.42 km) shows the car turned directly. A graph limit, not changed. |
| R-1 B | 6.61 km | 6.57 | +0.6 % |
| R-2 A | 5.46 km | 5.37 | +1.7 % |
| R-2 B | 5.61 km | 5.77 | −2.8 % |

**Ratios.** Per period: total km / total hours over that period's 3 runs (same runs, same direction mix for REAL and MODEL; the model is time-averaged over each run's own clock times, workday, school term ASSUMED — calendar_ub has no 2012 data — clear weather). `results/jica2012_model.json`, `results/jica2012_model_runs.csv`.

| | off-peak / "morning" REAL (2012) | MODEL | Gap | evening / "morning" REAL | MODEL | Gap |
|---|---|---|---|---|---|---|
| R-1 (morning 09:17–10:41, evening 18:00–19:53) | 1.29 | 0.98 | **−0.30** | 0.73 | 0.82 | +0.09 |
| R-2 (morning 10:09–11:54, evening 20:10–21:37) | 1.03 | 0.99 | −0.04 | 1.22 | 1.20 | −0.02 |
| Both routes | **1.13** | **0.99** | **−0.14** | 0.94 | 0.96 | +0.03 |

- **Uncertainty** (`python3 jica2012.py summary`, bootstrap of runs within each route × period, 4000 draws): pooled REAL off-peak / morning 90 % interval **0.87–1.49**; gap model − REAL **−0.50 to +0.12**. Evening / morning REAL 0.78–1.15, gap −0.17 to +0.17. Only run-to-run spread is resampled; 2 days and 2 routes are not.
- **By direction** the ratios swing widely (R-1 A off-peak/morning 1.07, R-1 B 1.50; R-2 A 1.24, R-2 B 0.85), because each B direction has one run per period and single runs vary from 6.6 to 22 km/h.
- **Reading.** The model is flat from late morning into the early afternoon (0.98–0.99): its 09:17–11:54 and 13:00–15:36 are almost all in its midday band. The 2012 runs were 13 % faster in the off-peak than in the late morning, with an interval that includes no change. The evening ratio agrees on average; R-1's real evening peak (18:00–19:53) was deeper than the model's (0.73 against 0.82), R-2's late evening (after 20:00) agrees.
- What this adds: one more REAL timed-run source (vehicle type unknown) where the early afternoon is **not slower** than the late morning — same direction as JICA2021 (§14.9) and the bus figures — but on its own it is **not significant**, and 2012 is 14 years before the model's other data.

#### Where the model and the published checks disagree, and how confident that is

| Question | Model | Published | Agreement | Confidence |
|---|---|---|---|---|
| Weekday midday vs morning peak | 0.89–0.90 (a dip) | bus 0.99 (SUTI maps), 1.01 (UNCRD, UNCONFIRMED); cars: JICA2021 off-peak/peak ≈ 1.22 (§14.9), JICA2012 1.13 (n.s.) | **disagree**: model too slow at midday, by ≈ 10–20 % | **moderate**: four sources all point the same way — one of them cars (JICA2021), one timed runs of unknown vehicle type (JICA2012), two bus — none alone is conclusive (bus speed, unconfirmed series, image classes, 3 runs per period) |
| Weekday evening vs morning | 0.77–0.80 | bus 0.89 (SUTI), 1.05 (UNCRD); JICA2012 0.94 (agrees) | partly: all agree evening ≤ morning except UNCRD; the model's drop is larger | low |
| End of evening peak | ends ≈ 20:00 | lasts to 20:30–21:30 (GOGO snippet; UNCRD buses still slow at 20 h) | disagree, ≈ 1 h | low (snippet, bus) |
| Early morning 06–07 h | barely faster than the peak (1.06) | buses ≈ 2.8× faster at 06 h (UNCRD) | disagree | low (bus, UNCONFIRMED series) |
| Weekend vs weekday | 0.98 whole day; midday 0.85 | 1.38 (REAL, bus); 1.10–1.63 by window (maps) | **disagree** | **moderate–high on the direction** (weekends are not slower), low on the size (bus) |
| City-wide level | 16.2 average / 14.0 evening (main roads); 10.0 / 8.4 central | 12–13 average, 8.9–10.8 rush hour | bracketed | cannot tell: the published figures do not say which streets |

**Real car trips that would settle it** (stopwatch, door to door, `log_trip.py`; these are §14.9's F–I with one addition; one set of drives covers both sections):

| # | Day | Windows | Route | How many | Settles |
|---|---|---|---|---|---|
| F + G | the same workdays | 07:30–09:30 **and** 12:30–14:30 | the 3 JICA2020 corridors, or the two JICA 2012 routes IS-2 ↔ IS-1 (6.6–6.7 km and 5.4–5.8 km, both directions) | ≥ 6 pairs (≥ 12 trips) | the midday dip: model 0.89–0.90 vs published ≈ 1.0–1.2 |
| H | Saturday and Sunday | 07:30–09:30 and 12:30–14:30 | the same routes | ≥ 6 per window | the weekend level (model weekend midday slower than weekday) |
| J (new) | workday | 19:30–21:30 | the same routes | ≥ 6 | whether the evening peak lasts to 20:30–21:30 (GOGO) or ends ≈ 20:00 (model) |
| I | workday | 12:30–14:30 | Peace Avenue westbound n4757944687 → w154431812 and back | ≥ 10 | central midday on the counted street |

Re-driving the JICA 2012 routes is useful because the 2012 checkpoint times are then a same-route baseline (ratios only).

**Files (this step).** New: `profile_check.py`, `jica2012.py`, `test_sources14.py`, `published/jica2012_1000011319_01.pdf`, `published/jica2012_annex_AN176-199.txt`, `results/profile14_checks.json`, `results/profile14_hourly.csv`, `results/jica2012_runs.csv`, `results/jica2012_model.json`, `results/jica2012_model_runs.csv`. Edited: `ub_published.py` (six new `SOURCES` entries only), `published_sources.csv` (six rows appended), `run_tests.py` (one suite added), this file. Every writer refuses to overwrite its outputs.

**Tests:** `test_sources14.py` (in `run_tests.py`) checks the six source entries (present once, not fit sources, caveats, CSV mirror, SUTI2021 unchanged); that the parser gives 18 runs, 3 per route and period, and reproduces the hand-checked Route-1 morning run (M-First, IS-2 → IS-1, 2012-05-14, 09:17:39 → 09:42:25, 6.72 km, checkpoint distances of AN-176); the summary-table totals; the one known sheet typo; the PDF hash; a hand ratio; that the stored results used the current parameters; and the no-overwrite guards.

Full suite: **18/18 suites pass** (2026-12-20).

#### Correction to 14.10 (2026-12-20, added after review; the text above is kept as written)

**(a) Midday: the direction, stated explicitly.** The model's weekday midday speed is **10–12 % BELOW** its own 07:30–09:30 morning speed (midday / morning **0.89–0.90**). The published sources show midday about **equal to or faster than** the morning: UNCRD **1.01** (bus, UNCONFIRMED), SUTI maps **0.99** (bus, REAL-approximate), JICA 2012 **1.13** (REAL 2012, vehicle type unknown, not significant). So, relative to the morning, the model is **too SLOW at midday**, not too fast.
- The JICA 2012 comparison is **weak**: its "morning" runs were 09:17–11:54, after the 07:30–09:30 peak, so its ratio is off-peak against late morning, not against the peak.
- The GPS2013 car cells (§14.11, REAL 2013, cars) were not in 14.10. They do **not** point one way:
  - City-wide, weighted by km, the 2013 cars also dip at midday (0.90 against the model's 0.88).
  - That dip comes from the market roads (0.33) and trunk roads (0.63). On ordinary primary and secondary streets (75 % of the km) there is **no** dip (1.14 against the model's 0.88).
- The 14.10 table rated confidence "moderate: four sources all point the same way". That is **downgraded to low–moderate**: the car evidence is mixed.

**(b) Weekends: replace "wrong in direction" / "disagree".**
- **Every** published weekend ratio in 14.9 and 14.10 is a **BUS** speed: 1.38 (Fig 1-60), 1.10–1.63 (Fig 1-63 maps). At weekends, fewer passengers means shorter stops, so bus speed rises more than car speed.
- The project's only measured **CAR** weekend data is **GPS2013** (November 2013, 3 cars, 3 routes; REAL 2013, cars). §14.11 shows it is **mixed**: weekends are faster in the morning and the evening, but **slower at midday**. Ordinary streets are faster on weekends; market and trunk roads are slower.
- New wording, replacing "disagree" in the 14.10 table, the "Weekends are not plausible in the model" finding of 14.9 and "wrong in direction" in the chat reply: **the model's weekend behaviour disagrees with the bus sources; the car evidence is mixed; unresolved.**
- One part is **not** unresolved. The model's weekend **evening** equal to the weekday evening (ratio 1.00) contradicts both the 2013 cars (1.15) and the bus maps (1.20). It is caused by a parameter bound (§14.11), so it is a fit problem.

Corrected rows of the 14.10 disagreement table (the old rows above stay as written):

| Question | Model | Published / measured | Agreement | Confidence |
|---|---|---|---|---|
| Weekday midday vs morning peak | 0.89–0.90: midday **slower** than the morning | bus 0.99 / 1.01 (equal); JICA2021 cars off-peak/peak ≈ 1.22 (15–17 h, other years); JICA 2012 1.13 (late morning, n.s.); GPS2013 cars 0.90 city-wide but 1.14 on ordinary streets | model **too slow at midday** on ordinary main roads; reproduces the 2013 dip on market and trunk roads | **low–moderate** (car evidence mixed) |
| Weekend vs weekday | 1.03 (GPS2013 windows, km-weighted); 0.98 (14.10 windows); midday 0.83–0.85; evening 1.00 | bus 1.38, maps 1.10–1.63; GPS2013 cars 1.12 (morning 1.43, midday 0.87, evening 1.15) | **disagrees with the bus sources; the car evidence is mixed; unresolved**. Weekend evening = weekday is contradicted by both (a bound effect) | low |

**(c) The Route-1 loop at the Ajilchin bend (0.69 km): is it a real turn restriction?** Checked on 2026-12-20:
- **The project's OSM data has no turn restrictions at all.** `data_osm_raw/ub_wide_all.osm` (the source of data_ub_full) and the two other raw files contain **0 relations**: the Overpass downloads fetched ways and nodes only. So no restriction, anywhere, reached the graph, and the graph applies no turn rules.
  - The one `restriction=no_right_turn` tag in the file is on a traffic-signal node at 47.9132, 106.9152, about 4 km away. That is not the standard form (OSM turn restrictions are relations), and the graph builder ignores it.
- **Live OSM** (one read-only Overpass query, osm_base 2026-12-20T12:28Z) has **no restriction relation** in the box 47.894–47.902 N, 106.854–106.862 E. The empty answer is saved in `data_osm_raw/restrictions_2026-12-20/ajilchin_bend_restrictions.osm`.
  - As a control, the same query over central UB (47.88–47.94 N, 106.82–106.96 E) counts **118** restriction relations, so the query works.
  - None of the 118 is in the graph. Routing anywhere in the centre can take turns that are signed as banned.
- **The missing left turn comes from how the carriageways are drawn, not from a restriction.**
  - Southbound Ajilchin St (way 698737203, oneway) ends at node 8390293689. Its only continuation is primary way 908510348 (oneway, 4 lanes) south.
  - The eastbound Ajilchin St section (secondary way 104431540) starts at node 6561403459.
  - The link between those two nodes (way 898538229) is oneway in the other direction.
  - The only mapped way into the eastbound section from that direction is: south on 908510348 to node 8243845883 (47.8954, 106.8575), then back north on oneway tertiary way 523936809.
  - There are no bridge, layer or tunnel ways within 500 m, so this is an at-grade junction drawn as split oneway carriageways.
- **What this means:**
  - Today's map has **no** drawn left turn from southbound onto eastbound Ajilchin St. That is consistent with a real ban, but no restriction is tagged, so the map does not say so.
  - The loop the router takes includes a **180° U-turn at node 8243845883**. The graph allows it only because it has no turn rules. Whether that U-turn is legal or physically possible is **unknown**, so the real detour today may be longer than 0.69 km.
  - In 2012 the published Sapporo → IS-1 distance (3.42 km) suggests the survey car turned directly. The junction may have been changed since then, but these data cannot show it.
  - Conclusion: **possibly a real restriction, encoded only in the drawn layout; not confirmed.** Nothing in the graph was changed.

### 14.11 Does the model reproduce its own 2013 weekend cells? (`gps2013_weekend_check.py`, 2026-12-20) — check only, nothing fitted

**Question.** The model's weekend behaviour comes from its fit. Is it what the only car weekend data, GPS2013, actually says (then it is data-driven), or not (then it is a fit problem to investigate)?

**Data.**
- **REAL (2013, cars):** GPS2013 Table 3, November 2013, 3 cars on 3 routes. Weekday and weekend km/h for 4 road categories × 4 windows: 1 = main roads near markets, 4 = primary, 5 = secondary/tertiary, 6 = trunk; morning 07:30–09:30, midday 12:30–14:30, evening 18:00–20:00, night 22:00–24:00.
- GPS2013 is a **fit source** of v2, so this is an **in-sample** check, not a held-out one.
- **MODEL:** v2 default parameters on data_ub_full, clear weather, school term, each window weighted exactly as the fit weights it. Ratios do not depend on the level factor.
- Bus ratios from 14.9 and 14.10 (REAL, buses) are quoted only for comparison.

**Criteria (fixed in the script before the model side was computed).**
- The fit assumes log noise 0.35 per GPS2013 cell, so a ratio of two cells has noise 0.35 × √2 = **0.49**.
- "Reproduces" means both of these hold:
  - the RMS of ln(model ratio / GPS2013 ratio) over the 16 cells is ≤ 0.49;
  - in each window, the geometric-mean ratio over the 4 categories is on the same side of 1 as GPS2013's.

**Per cell, weekend / weekday** (`results/gps2013_weekend14_cells.csv`):

| Cat | Window | GPS2013 (REAL 2013 cars) | MODEL | ln residual |
|---|---|---|---|---|
| 1 market | morning / midday / evening / night | 0.85 / 0.63 / 1.74 / 1.47 | 1.34 / 0.82 / 1.00 / 1.00 | +0.45 / +0.26 / −0.55 / −0.38 |
| 4 primary | morning / midday / evening / night | 1.52 / 0.91 / 1.16 / 1.11 | 1.31 / 0.83 / 1.00 / 1.00 | −0.14 / −0.09 / −0.15 / −0.10 |
| 5 secondary | morning / midday / evening / night | 1.79 / 1.01 / 0.97 / 1.03 | 1.33 / 0.82 / 1.00 / 1.00 | −0.30 / −0.20 / +0.03 / −0.03 |
| 6 trunk | morning / midday / evening / night | 0.80 / 0.54 / 1.60 / 0.89 | 1.15 / 0.90 / 1.00 / 1.00 | +0.37 / +0.51 / −0.47 / +0.11 |

**Per window** (geometric mean over the 4 categories; `results/gps2013_weekend14.json`):

| Window | GPS2013 (REAL 2013 cars) | MODEL | Same side of 1? | Cells with weekend faster, GPS / MODEL |
|---|---|---|---|---|
| morning | 1.16 | 1.28 | yes | 2 / 4 |
| midday | 0.75 | 0.84 | yes (both: weekend **slower**) | 1 / 0 |
| evening | **1.33** | **1.00** | **no** | 3 / 0 |
| night | 1.10 | 1.00 | **no** | 3 / 0 |

Summary:
- RMS residual **0.31** (≤ 0.49) and largest 0.55.
- 7 of 16 cells are on the same side of 1.
- RMS of the weekday cells 0.40, of the weekend cells 0.29: the weekend cells fit no worse than the weekday ones.

**Verdict by the pre-set criteria: the model does NOT reproduce its 2013 weekend cells.** The overall size of the misfit is within the assumed noise, but two windows point the wrong way.

**Why** (read from the parameters; nothing changed):
- **Evening and night: ratio exactly 1.00 because of bounds.**
  - The weekday and weekend evening demand means are both at the **upper bound 2.0**. The night means are both at the lower bound 0.
  - Even at 2.0, the model's weekday evening is **faster** than GPS2013 in all 4 categories (ln residual +0.18 to +1.02; trunk 20.7 against 7.5 km/h × level).
  - So the fit cannot make the weekday evening slower, and it pushes the weekend evening to the same bound. The ratio 1.00 is that bound, **not** something in the data.
  - This is a **fit problem to investigate**: the bound on `m`, and the trunk category's speed at peak. It was not changed in this step.
- **Morning and midday: data-driven.**
  - The model has weekends faster in the morning (1.28 against GPS 1.16) and **slower at midday** (0.84 against GPS 0.75).
  - The weekend midday slowdown, which 14.9 called implausible, is **in the 2013 car data**. It is strongest on market roads (0.63) and trunk roads (0.54); primary and secondary roads are near 1 (0.91, 1.01).
- **One demand curve for all road types.**
  - The model has a single demand mean per window and day type. The categories differ only through a sensitivity and a base, not through their time pattern.
  - So it cannot give ordinary streets weekend-faster mornings (GPS 1.52–1.79) and market and trunk roads weekend-slower mornings (0.80–0.85) at the same time. It averages them (1.15–1.34 everywhere).

**Weighted by street length** (`python3 gps2013_weekend_check.py summary`; km on data_ub_full: category 1 141, 4 171, 5 619, 6 127; 07:30–20:00 windows):

| Weekend / weekday | GPS2013 (REAL 2013 cars) | MODEL | Bus (REAL, buses) |
|---|---|---|---|
| all categories, whole day | **1.12** | **1.03** | 1.38 (Fig 1-60) |
| all, morning / midday / evening | 1.43 / 0.87 / 1.15 | 1.30 / 0.83 / 1.00 | 1.63 / 1.10 / 1.20 (maps, approximate) |
| ordinary primary + secondary (75 % of km), whole day | 1.20 | 1.03 | — |
| market + trunk, whole day | 0.93 | 1.02 | — |

- **Cars in 2013 vs buses in 2018–2019.** Cars were about 12 % faster on weekends over the day, buses about 38 %. The difference fits the expectation that buses gain extra from shorter stops on weekends, but the two sources also differ by 5–6 years. The model (+3 %) sits below both.
- **The bus maps contradict the weekend midday slowdown (1.10); the 2013 cars support it (0.87).** It stays **unresolved**.

**Weekday midday / morning, from the same cells** (affects §14.10's midday question):

| | GPS2013 (REAL 2013 cars) | MODEL |
|---|---|---|
| category 1 market / 4 primary / 5 secondary / 6 trunk | 0.33 / 1.05 / 1.17 / 0.63 | 0.87 / 0.88 / 0.88 / 0.93 |
| all, km-weighted | **0.90** | **0.88** |
| ordinary primary + secondary, km-weighted | **1.14** | **0.88** |

- City-wide, the model reproduces the 2013 midday dip.
- On ordinary streets it has a dip that the 2013 cars, JICA2021 (cars) and the bus sources do not show. There the model is too slow at midday relative to the morning.
- This again comes from the single shared demand curve: the deep market and trunk dips are spread over all streets.

**Limits.**
- 3 cars, 3 routes, one November; each cell is probably one car on one day.
- Category 1 means "near markets" and category 6 is trunk; their mapping to graph streets is ASSUMED (§11).
- It is an in-sample check.
- 2013 is 7–13 years before the other sources.
- So "data-driven" here means "follows GPS2013", not "true today".

**Nothing fitted or changed** (`m`, `level`, kappa and beta, td_dijkstra and the RL untouched; `results/published_calibration.json` only read).

**Files (this step).**
- **New:**
  - `gps2013_weekend_check.py`
  - `results/gps2013_weekend14.json`
  - `results/gps2013_weekend14_cells.csv`
  - `data_osm_raw/restrictions_2026-12-20/ajilchin_bend_restrictions.osm` (the empty live-OSM answer)
  - `test_gps2013_14.py`
- **Edited:**
  - `run_tests.py` (one suite added)
  - this file: the correction to 14.10 and this section

The writer refuses to overwrite; `summary` only prints.
Full suite: **19/19 suites pass** (2026-12-20).

### 14.12 Turn restrictions from OpenStreetMap (`turn_restrictions.py`, `app.py --turn-restrictions`, 2026-12-20) — NOT VALIDATED

**Question (from §14.11):**
- No graph in the project has turn restrictions: the downloaded street files contain no OSM relations.
- Routes may therefore use turns that drivers cannot legally make, which would make predicted times too short in the centre.
- This was tested here, not assumed. Nothing in td_dijkstra, the RL or the fitted parameters was changed.

**Source (REAL, crowd-sourced):**
- OpenStreetMap contributors (ODbL): every relation `type=restriction*` in 47.77–48.08 N, 106.60–107.17 E, which covers both graphs.
- Fetched by one read-only Overpass query, osm_base 2026-12-20T12:51:58Z.
- Saved unchanged in `data_osm_raw/restrictions_2026-12-20/ub_restrictions_all.osm` (sha256 6186…3555, checked before every use).

**What OSM has:**

| | Count |
|---|---|
| Relations | **131** |
| Types | no_u_turn 46, no_left_turn 43, only_straight_on 19 (one of them time-limited), no_right_turn 12, only_right_turn 6, no_straight_on 5, only_left_turn 0 |
| With a time condition | **1**: relation 17790026, `only_straight_on @ (Mo-Su 08:00-20:00)`. The tags give hours, so it is **applied** during 08:00–20:00 |
| Via a way (not a node) | 1 (no_u_turn 5318069 through a 2-node connector of a dual carriageway, 47.9214, 106.9003); handled as a 3-edge forbidden sequence |
| Broken in OSM | 2 (only a via member, no from / to) |
| `except=motorcar`, vehicle-specific types | 0 |

**Mapping to graph edges** (`results/turns14_mapping.json`, `results/turns14_mapping_data_ub_full.csv`, `..._data_osm.csv`):
- **Via node:** the via node is the graph node at its coordinates, rounded to 6 decimals as both graph builders round them.
- **Edges at the via:**
  - FROM edges are the edges into it whose last piece lies on the from way; TO edges are the edges out of it whose first piece lies on the to way.
  - On data_ub_full, pieces come from `geometry.csv`, which keeps every OSM shape point. On data_osm, they come from the edge's `osm_way_id`.
- **What is forbidden:**
  - no_* forbids the pairs (FROM, TO).
  - only_* forbids (FROM, every other exit), U-turn included.
  - A via way forbids FROM → via-way edges → TO.

| | data_ub_full | data_osm |
|---|---|---|
| mapped | **103 / 131** (109 forbidden edge sequences) | **88 / 131** (93) |
| failed: a member way is not in the graph | 22 (service 19, living_street 3) | 30 (service 19, residential 8, living_street 2, unclassified 1) |
| failed: via node is not a graph node | 0 | 8 (data_osm is the coarse graph) |
| failed: from way only runs **out of** the via (oneway against the restriction) | 3 (14893959–61; OSM inconsistency) | 3 (the same) |
| failed: via node not on the from way | 1 (10607141; OSM relation error) | 0 |
| failed: no from / to member | 2 | 2 |

- **The failures do not matter for routing.** The 22 (data_ub_full) involve streets the graph does not contain, so its routes cannot break them. The other 6 are errors in OSM itself.
- **Check of the mapping:** the turning angle of every mapped pair on data_ub_full matches its OSM label:
  - the 27 no_left_turn pairs turn left (−55° to −163°);
  - the 10 no_right_turn pairs turn right (+40° to +156°);
  - the 41 no_u_turn pairs reverse (±142–180°);
  - the 3 no_straight_on pairs go straight (−18° to +18°).
- **Overlap with the existing U-turn rule:** 35 of the 41 mapped no_u_turn are turns straight back to the node the car came from. The plain search already forbids those (except at dead ends).
- Correction made during this step: the first mapping files had coarse failure labels ("from way has no graph edge into the via"). They were deleted and rewritten minutes later with the detailed reasons above. The mapping itself did not change: still 103 and 88 mapped. No earlier result was touched.

**Audit: do current routes break them?**
- **Query set:** the §14.7 effect study's queries, unchanged (`bottlenecks._effect_setup`): 40 places within 4 km of Sukhbaatar Square, seed 14, all 1 560 ordered pairs.
- **Departures:** the same 8 (workday 07:15, 07:45, 12:00, 17:15, 17:45, 18:15, 21:00; Saturday 17:45).
- **Graph and model:** data_ub_full, the default published TD table.
- **What was counted:** forbidden sequences on the plain `search.td_dijkstra` route, each checked at the minute the car reaches the via.
- `results/turns14_audit.json`, `results/turns14_queries.csv`.

| Departure | Queries | Plain route breaks a restriction | Legal route: minutes added, mean / median / P90 / max | Controls identical |
|---|---|---|---|---|
| workday 07:15 | 1 560 | 356 (22.8 %) | 1.10 / 0.73 / 2.27 / 5.86 | 1 204 / 1 204 |
| workday 07:45 | 1 560 | 356 (22.8 %) | 1.10 / 0.73 / 2.27 / 5.86 | 1 204 / 1 204 |
| workday 12:00 | 1 560 | 299 (19.2 %) | 1.16 / 0.86 / 2.47 / 6.27 | 1 261 / 1 261 |
| workday 17:15 | 1 560 | 151 (9.7 %) | 1.91 / 1.88 / 3.70 / 7.16 | 1 409 / 1 409 |
| workday 17:45 | 1 560 | 151 (9.7 %) | 1.89 / 1.88 / 3.69 / 7.14 | 1 409 / 1 409 |
| workday 18:15 | 1 560 | 151 (9.7 %) | 1.89 / 1.86 / 3.69 / 7.14 | 1 409 / 1 409 |
| workday 21:00 | 1 560 | 336 (21.5 %) | 1.12 / 0.89 / 2.02 / 5.67 | 1 224 / 1 224 |
| Saturday 17:45 | 1 560 | 151 (9.7 %) | 1.89 / 1.88 / 3.69 / 7.14 | 1 409 / 1 409 |
| **all** | **12 480** | **1 951 (15.6 %)** | **1.36 / 0.91 / 2.86 / 7.16** | **10 529 / 10 529** |

- **Per pair:** 379 of the 1 560 origin–destination pairs break a restriction at some departure. 1 543 violating routes have one forbidden turn, 408 have two.
- **Relative cost:** the minutes added are a median of 4.4 % of the trip (mean 7.8 %, P90 18.8 %, max 98 %). The max is a 1.7 km trip that the banned left at J16510 turns from 6.0 into 11.8 min.
- **Averaged over all queries,** including those that do not change: +0.21 min.
- **Distance:** the legal route is longer by at most 1.43 km. In 1 011 of the 1 951 cases it is *shorter* in km but slower: the plain route took a longer, faster way through the banned turn.
- **Repeated rows:** Saturday 17:45 equals workday 17:45 because the weekday and weekend evening demand sit at the same bound (§14.11). 07:15 equals 07:45 because both lie on the flat 07:00–09:30 morning part of the time profile, so the time table is the same.
- **Controls:** every query whose plain route has no forbidden turn (10 529) gave the identical route and identical minutes in both searches. Every legal route has 0 forbidden turns, and every route that changed broke a restriction.

**Where:** 12 junctions, all in the centre. The four main ones account for 1 618 of the 1 951 violating query-departures:

| Junction (graph node) | Restriction(s) | Share of violating query-departures |
|---|---|---|
| J17113 (47.9162, 106.9203): Jamyan Gun St / Olympic St | no_left_turn 14108024; no_straight_on 14108026, 14108027 | 35.5 % |
| J16449 (47.9116, 106.9147): Chinggis Avenue / residential street | no_left_turn 14108167, 14108169 | 28.1 % |
| U05 Drama Theatre (47.9154, 106.9158): Chinggis Avenue / Jamyan Gun St | no_left_turn 14108032, 14108030 | 20.6 % |
| J14640 (47.9155, 106.8986): Peace Avenue / S. Choimbol St | no_left_turn 14108061 | 14.2 % |
| then J16623 (Chinggis Ave / Seoul St) 6.8 %, J16510 (Chinggis Ave / B. Renchin St) 5.4 %, J17053 (Peace Ave) 5.1 %, J14626 (Juulchny St / Ikh Toiruu, the 08:00–20:00 one) 2.1 %, J18772, J16516, J17460, … | | |

**Restriction-aware routing:**
- **The search:** `turn_restrictions.td_dijkstra_turns` is a new function; `search.td_dijkstra` is not modified. It is the same earliest-arrival search over "street just driven" labels, with the same no-U-turn rule. One change: a move that would complete a forbidden sequence is skipped.
  - Labels are extended by the earlier streets only while those start a forbidden sequence of 3+ edges.
  - A time window is checked at the minute the car reaches the via.
  - On the audit queries it takes about 0.03 s per query, against 0.016 s for the plain search.
- **The flag:** `app.py --published --td --turn-restrictions` prints the plain `--td` output unchanged, then one block:
  - the forbidden turns of the plain route;
  - the legal route, its time and its km, with the difference from the plain route;
  - the NOT VALIDATED line.
  - Without the flag nothing changes.
  - It needs `--published --td --depart`, and it refuses `--range`, which is calibrated on plain TD predictions.
- **Example:** Zaisan → Sukhbaatar Square, workday 08:15, data_ub_full. The plain route turns left from Peace Avenue at J17066 (no_left_turn 14454979). The legal route takes 18.85 min instead of 17.35 (+1.50) and is 0.22 km longer. On data_osm the same turn is flagged: +1.97 min.
- **Default output is byte-identical:**
  - The comparison ran 8 queries with an untouched copy of `app.py` made before the edit, against the edited `app.py`, with ms timings masked:
    - data_ub_full `--published`: plain, snow with `--roads`, Saturday from the airport, and `--td`;
    - data_osm `--published` with and without `--td`;
    - the toy graph `--published`;
    - Week XIII `--weather snow --time evening peak`.
  - All 8 outputs are identical.
  - Three of them also match the outputs saved at 15:06 the same day. The other five used command lines I could not recover exactly.

**Limits, stated plainly:**
- **Incomplete map data.** OSM restrictions are crowd-sourced and incomplete. 131 relations for all of Ulaanbaatar is few, and missing ones look like allowed turns. Some present ones are wrong: 6 are inconsistent or broken in OSM.
- **Unknown U-turns.** Where OSM says nothing, U-turn legality is unknown. The search still allows a U-turn onto a different carriageway, like the Ajilchin bend loop of §14.10.
- **Labels taken as given.** The turn labels are OSM's. The geometry check above confirms the left/right/straight/U direction, not that the sign exists on the street.
- **Time limits and timing.** Time-limited bans other than the one with hours do not exist in this download. A trip keeps its departure weekday after midnight.
- **What the audit shows.** It says how often current routes break the restrictions and how much longer the legal routes are **IF the mapped restrictions are right**. It does not say the app is now more accurate. No real trip has been timed on these junctions, so **no accuracy gain is claimed**. Real trips through J17113, J16449, the Drama Theatre junction or J14640, with the route recorded, would be the first check.
- **Scope.** Only data_ub_full's central query set was audited. data_osm is mapped and supported by the flag, but not audited.

**Files (this step).**
- **New:**
  - `turn_restrictions.py`
  - `test_turns14.py`
  - `data_osm_raw/restrictions_2026-12-20/ub_restrictions_all.osm`
  - `results/turns14_mapping.json`
  - `results/turns14_mapping_data_ub_full.csv`
  - `results/turns14_mapping_data_osm.csv`
  - `results/turns14_audit.json`
  - `results/turns14_queries.csv`
- **Edited:**
  - `app.py` (docstring line, the flag, two checks, one call after the `--td` output)
  - `run_tests.py` (one suite)
  - this file

Every writer refuses to overwrite.

**Tests:** `test_turns14.py`, 46 checks, in `run_tests.py`:
- **Search on a hand-checked toy graph:**
  - a forbidden left forces A-B-D-E-C (4 min) instead of A-B-C (2 min);
  - with no restriction, the new search equals `search.td_dijkstra`;
  - a 3-edge sequence blocks only itself;
  - a Mo–Fr 08:00–20:00 ban applies at 09:00 on a Wednesday, not at 21:00 or on Saturday, and is checked when the car reaches the via.
- **Mapping on a hand-made 4-arm junction with a synthetic OSM file:**
  - no_left_turn gives one pair;
  - only_straight_on forbids the 3 other exits, U-turn included;
  - no_u_turn gives a reversal pair;
  - a broken relation and a missing to way fail with their reasons.
- **Real data:**
  - the saved file's hash;
  - 14454979 maps to J16945>J17066>J17053, a left turn by geometry;
  - the via-way and conditional relations;
  - the stored mapping counts.
- **Stored audit:**
  - every control identical;
  - no legal route breaks a restriction;
  - the quoted totals;
  - the largest relative increase recomputed from scratch.
- **app:**
  - no flag gives no text;
  - the flag leaves the plain output unchanged above its block;
  - the example's +1.50 min;
  - the three error cases.
- **No overwrite.**

Full suite: **20/20 suites pass** (2026-12-20).

### 14.13 Sukhbaatar Square → Buyant-Ukhaa Airport: why the GUI said 33 min (`airport_check.py`, `visualizer.py` label, 2026-12-20) — check only, nothing fitted

**Question.** A user ran Sukhbaatar Square → Buyant-Ukhaa Airport and got about 33 min (about 27 km/h if the route is about 14.7 km). They expect at least 1–2 hours at peak. Their screenshot showed "Week XIII, uniform model", not the calibrated model.

**Query (all times below are MODEL output; no measured trip of this route exists).**
- U01 Sukhbaatar Square → U33 Buyant-Ukhaa Airport on data_ub_full. This is also the desktop GUI's default trip on every UB graph.
- Departures: Wednesday 2026-12-23 at 07:30, 12:00, 18:00 and 21:00, and Saturday 2026-12-26 at 12:00 (the calendar marks both as school break). Clear weather for `--published`.
- U33 is the road node 1,033 m from the airport's OpenStreetMap centre. The last kilometre to the terminal is in none of the times.
- Output: `results/airport14_13.json` (`python3 airport_check.py`; it refuses to overwrite).

**Which model each mode uses**

| Mode | Graph | Model | Calibrated to published UB speeds? |
|---|---|---|---|
| Desktop GUI (`visualizer.py`), defaults | data_ub (53 landmarks), trip U01 → U33 | Week XIII (weather, time → congestion), uniform model; with no conditions: `edges.csv` base congestion | **no** (ASSUMED tables); no option to use the calibrated model |
| Desktop GUI with day / school / `--depart` | as chosen | Week XVI calendar network | **no** (ASSUMED) |
| Web GUI (`server.py`) | data_ub_full | Week XVI calendar network, road-class k, E[time] | **no** (ASSUMED); the page says so; no calibrated option |
| `app.py` default | data_ub_full | `edges.csv` as is | **no** |
| `app.py --depart` | data_ub_full | Week XVI calendar network | **no** (ASSUMED) |
| `app.py --published` / `--published --td` | data_ub_full | v2, fitted to GPS2013 + JICA2020 | **yes**: the only calibrated mode |

**Results, minutes (km/h), MODEL**

| Mode | km | Wed 07:30 | Wed 12:00 | Wed 18:00 | Wed 21:00 | Sat 12:00 |
|---|---|---|---|---|---|---|
| Desktop GUI, data_ub, no conditions (default) | 15.30 | 30.96 (29.6), any time | | | | |
| Desktop GUI, data_ub, Week XIII time = morning / evening / off-peak | 15.30 | **33.71 (27.2)** morning peak | 28.00 (32.8) off-peak | 35.04 (26.2) evening peak | 28.00 (32.8) off-peak | — |
| Desktop GUI, data_ub, `--depart` (Week XVI) | 15.30 | 32.19 (28.5) | 28.42 (32.3) | 34.23 (26.8) | 28.42 (32.3) | 28.62 (32.1) |
| Desktop GUI, data_ub_full, no conditions | 16.32 | 29.08 (33.7), any time | | | | |
| Web GUI headline "expected (Bayes)" | 16.09–16.32 | 30.59 (31.6) | 27.95 (35.0) | 31.84 (30.3) | 27.95 (35.0) | 28.12 (34.8) |
| `app.py` default | 16.32 | 29.08 (33.7), any time | | | | |
| `app.py --depart` | 16.32 | 30.25 (32.4) | 26.74 (36.6) | 32.18 (30.4) | 26.74 (36.6) | 26.93 (36.4) |
| `app.py --published` (snapshot) | 15.37 | 43.02 (21.4) | 46.91 (19.7) | 55.14 (16.7) | 42.74 (21.6) | 55.14 (16.7) |
| **`app.py --published --td`** | 15.37 | **43.02 (21.4)** | **46.91 (19.7)** | **55.14 (16.7)** | **40.65 (22.7)** | **55.14 (16.7)** |
| `--range` (80 %) | | 34–54 | 38–59 | 44–69 | 33–51 | 44–69 |

- **The user's number is reproduced.** The desktop GUI on its default graph and trip, with time = morning peak ("Week XIII, uniform model"), gives **33.71 min over 15.30 km = 27.2 km/h**. The user's 14.7 km is about 4 % short of the routed 15.30 km.
- **Every assumed-table time is shorter than every calibrated time:** 26.4–35.0 min against 40.7–55.1 min.
- **Roads used:**
  - Desktop GUI (data_ub): Peace Avenue → Chinggis Avenue → Наадамчдын зам, via Drama Theatre, Khan-Uul Hospital, Lavai, Yarmag; 13.37 of 15.30 km is trunk.
  - `app.py` default, `--depart` and the web GUI (data_ub_full): Ikh Surguulyn → Peace Avenue → С.Чоймболын → Партизаны → Seoul St → Undsen khuuliin → Нарны гүүр → Engels → Yйлдвэрийн (as spelled in the data) → Chinggis Avenue → Наадамчдын зам; 16.32 km, of which 9.11 trunk and 0.82 trunk_link.
  - `--published` and `--td`, the same route at all 5 departures: Ikh Surguulyn → Peace Avenue → Chinggis Avenue (over Peace Bridge) → Наадамчдын зам; 15.37 km, of which 11.52 trunk and 1.06 trunk_link.
- **Saturday 12:00 equals Wednesday 18:00 exactly (55.14 min).** Weekend midday demand sits at the fit's upper bound (2.0, the same as the weekday evening). §14.9–14.11 found the weekend level disagrees with the bus sources and is unresolved by car data, so the Saturday time should not be trusted.
- **`--range` prints for 12:00 and Saturday** although it was calibrated on weekday peaks only. Its own text says so.
- **At 21:00, TD (40.65) is 2.09 min shorter than the snapshot (42.74):** the evening congestion fades during the trip.

**Where the calibrated minutes go (MODEL, `--published --td`).** The route is split at street pieces that start within 3 km (straight line) of the square:

| Departure | First 3.72 km (centre) | Remaining 11.64 km |
|---|---|---|
| 07:30 | 14.44 min, 15.5 km/h | 28.58 min, 24.4 km/h |
| 18:00 | 17.72 min, 12.6 km/h | 37.41 min, 18.7 km/h |

**Measured routes on this trip.**
- At most **4.18 km** of the calibrated route lies on any measured route: JICA2020 corridor 3, homeward. Up to 3.85 km lies on JICA 2012 route R-2.
- The last shared street ends at route km **5.03** of 15.37, 4.3 km from the square.
- **The outer 10.3 km to the airport has no measured run in the project.**

**Published speeds (REAL as each source says; from `published_sources.csv` / `ub_published.py`)**

| Source | What | km/h |
|---|---|---|
| JICA2020 (REAL, GPS car runs, 2019–2020) | 24 weekday peak runs on 3 central corridors of 15.2–15.9 km, about this trip's length | **7.2–18.4** (morning 10.9–18.4, evening 7.2–14.9); corridor 3: 7.2–14.2 |
| JICA2012 (REAL 2012, vehicle type not stated) | 18 runs between Ikh Toiruu / Narny St and Ajilchin St / Chinggis Ave | 6.6–22.0 (fastest: off-peak); R-2: 6.6–14.5; evening 8.9–16.6. 2012 speeds: weak for level (§14.10 used ratios only) |
| JICA2021 (REAL, video car, weekday 15:00–17:00) | 7 corridors, both directions | 6 central corridors 9.0–23.1; eastern bypass 35.4–37.2 (off-peak, not central) |
| GPS2013 category 6, trunk (REAL 2013, 3 cars, November) | road-category average, not a whole trip | weekday morning 57.0, midday 35.9, evening 9.4, night 55.8 |
| UB2021 / CITY2021 (REAL figures, method not stated) | city | peak 8.9, average 13 |
| WB2019 (REAL figures, method not stated) | arterial roads | about 9 at peak, about 13 average |
| CITY2022 (REAL figures, method not stated) | rush hours | 8.9–10.8 |
| AIRI2024 (REAL figure, method not stated) | city average | 12 |
| ADB (REAL figure) | central Peace Avenue at peak | 5–8 |

**Plainly: 27 km/h at peak is faster than anything measured on a comparable corridor.**
- It is 47 % above the fastest of the 24 JICA2020 peak runs (18.4).
- It is above every JICA 2012 run (fastest 22.0, off-peak) and every central JICA2021 off-peak run (fastest 23.1).
- It is 2.5–3 times the city peak figures (8.9–10.8).
- Only two published numbers are faster:
  - the GPS2013 weekday-morning trunk cell (57.0 km/h): from 2013 and 3 cars, a road-category average, and the same cell is 9.4 km/h in the evening;
  - the JICA2021 eastern bypass (35–37 km/h): off-peak, and not this road.
- Neither is a comparable whole trip at peak. The comparable sources (JICA2020, JICA2012, city figures) **contradict** 27 km/h at peak; only the old GPS2013 trunk morning cell would allow it.

**The calibrated model is also faster than every measured peak run on this trip, by less.**
- Its whole-trip 21.4 km/h at 07:30 is above the morning maximum (18.4). Its 16.7 km/h at 18:00 is above the evening maximum (14.9).
- Its centre part (15.5 / 12.6 km/h) lies inside the measured ranges.
- The excess comes from the outer 11.6 km (24.4 / 18.7 km/h): the part with no measured run. The model's error on the measured central corridors is known (11.7 % held out, §13.13). On the airport road it is **unknown**.

**What-if (arithmetic, not a prediction).** 15.37 km at the JICA2020 peak-run speeds of 7.2–18.4 km/h takes 50–128 min.
- The user's 1–2 hours lies inside that span.
- The calibrated 43 min (07:30) and 55 min (18:00) lie at its fast end. Their 80 % ranges reach 54 and 69 min.
- The corridors are central and this trip is mostly on the outer airport road, so this tells us neither time is confirmed. It is not a better estimate.

**GUI.**
- **The desktop GUI's defaults are this very trip**, on data_ub, with no conditions, the Week XIII network and the uniform model.
- **It cannot be started on the calibrated model.** Neither the window, its 3D drive nor the web GUI uses `ub_published`.
- **It showed "network: Week XIII" and "model: uniform" without saying the tables are assumed and uncalibrated.** Only the Week XVI line said "ASSUMED tables".
- **Added, text only (`visualizer.py`):**
  - a first line in the text panel: "NOT CALIBRATED: times use ASSUMED congestion tables, not the model fitted to published UB speeds. Calibrated times: python3 app.py --data data_ub_full --published --td --depart … (ANALYSIS.md 14.13)";
  - a red "NOT CALIBRATED" label on the map.
- **Numbers unchanged.** The summaries of 4 states made with a copy of the old file and with the new file differ only by the two added lines.
- **The web GUI already says** "The traffic probabilities are assumptions (no measured trips yet). Times are model estimates, not measurements.", and its API returns `assumed: true` with the warning. It was not changed.
- **`app.py` was not changed in this step.** Its default output for this trip is still 29.08 min.

**New Chinggis Khaan airport.**
- **There is no node for it.** No graph has a node south of 47.75 N: data_ub spans 47.843–47.996, data_ub_full 47.778–48.078, data_osm 47.825–48.033.
- **The street download box is 47.80–48.00 N, 106.65–107.15 E** (`fetch_osm_ub.sh`). The only aerodrome in the downloaded places is Buyant-Ukhaa (way 28902695).
- **Nothing was added.** If a user means the new airport, the app cannot route that trip.

**Verdict.**
- **The 33 min is not the calibrated model.** It comes from the desktop GUI's ASSUMED Week XIII tables. The GUI now says so on screen.
- **The calibrated model (`--published --td`) gives:**
  - 43 min at 07:30 (range 34–54);
  - 47 min at 12:00;
  - 55 min at 18:00 (range 44–69);
  - 41 min at 21:00.
- **27 km/h at peak is contradicted by every comparable measured source.**
- **Even the calibrated 21.4 and 16.7 km/h are above the fastest measured peak runs.** The excess sits on the outer airport road, which no measurement covers. The calibrated 43–55 min may therefore still be too short. The user's 1–2 hours is plausible but **not confirmed**.
- **No accuracy claim:** no measured trip of this route exists.
- **Real trips needed:** at least 6 timed door-to-door trips Sukhbaatar Square → Buyant-Ukhaa Airport and back, on workdays at 07:30–09:30 and 17:30–19:30. Each should record:
  - the route driven;
  - the clock time at Peace Bridge, to separate the centre from the outer road;
  - the time for the last kilometre to the terminal.

**Files.**
- **New:** `airport_check.py`, `results/airport14_13.json`, `test_airport14_13.py` (in `run_tests.py`).
- **Edited:** `visualizer.py` (label only), `run_tests.py`, this section.

Full suite: **21/21 suites pass** (2026-12-20).

### 14.14 How much of a route has a measured run behind it, and what outer-road sources say (`coverage.py`, `app.py --coverage`, 2026-12-20) — check only, nothing fitted or tuned

**Why.** In 14.13, 11.6 of the airport trip's 15.4 km lay where no measured run exists, and the model runs that part at 24.4 / 18.7 km/h. No speed was tuned towards anyone's expected number. This section only measures how much of a route is unchecked, and looks for published outer-road speeds.

**Definition (fixed in `coverage.py` before any number was computed).** Measured coverage of a route is the share of its length within **300 m** of a measured corridor.
- **Measured corridors in the definition:**
  - JICA2020: the 3 corridors of the 24 GPS car runs, both directions, as placed by `ub_published.Corridors`;
  - JICA2012: Route-1 and Route-2, both directions, as placed by `jica2012.place_routes`.
- **GPS2013 is not in it.** The paper (Figure 1) draws its 3 routes on an unlabelled scanned map and gives speeds per road category only, so placing them would be a guess. On that map one route (III-16) leaves the frame to the south-west, so GPS2013 may touch an outer road, but neither the road nor a speed for it is given.
- **JICA2021 is not in it** (off-peak, routes only drawn). Its Route-3 is a sensitivity below.
- **Method:**
  - corridors and routes are cut into pieces of at most 10 m along `geometry.csv`;
  - a 20 m grid marks cells whose centre is within 300 m of a corridor piece;
  - a route piece counts as covered when its midpoint's cell is marked, so the radius is 300 m ± 15 m.
- **Coverage is an upper bound** on "this street was driven in a measured run". Direction is ignored, and a parallel or crossing street within 300 m counts as covered.
- **Sensitivity:** 150 m and 500 m.
- **Placement fix during the step.** The measured lines were built once with a waypoint on Сонсголонгийн зам. It snapped to the other carriageway and made Route-3 double back (18.5 km). The file was deleted and rebuilt minutes later without that waypoint, before any coverage number was computed.

**Coverage of the 14.7 central query set (MODEL routes: TD-Dijkstra, v2 default parameters, data_ub_full).** 40 places within 4 km of the square, 1,560 ordered pairs × 8 departures = 12,480 query-departures. Output: `results/coverage14_study.json`, `results/coverage14_queries.csv`.

| Radius | Mean | Median | P10–P90 | Under 50 % covered | No covered km |
|---|---|---|---|---|---|
| 150 m | 43 % | 42 % | 10–78 % | 7,596 (60.9 %) | 881 |
| **300 m** | **59 %** | **64 %** | 20–95 % | **4,437 (35.6 %)** | **683** |
| 500 m | 74 % | 83 % | 33–100 % | 2,618 (21.0 %) | 376 |

- **Distribution at 300 m:**

  | Coverage | Query-departures |
  |---|---|
  | 0–10 % | 830 |
  | 10–25 % | 810 |
  | 25–50 % | 2,797 |
  | 50–75 % | 3,911 |
  | 75–90 % | 2,118 |
  | 90–100 % | 2,014 |

- **Unchecked share of the predicted minutes (300 m):** mean 40 %, median 35 %.
- **Departure time barely matters:** mean coverage is 58–60 % at every departure.
- **Adding JICA2021 Route-3** changes the central set by almost nothing (under 50 %: 4,424 instead of 4,437).
- **Airport trip (U01 → U33):** **34.7 % covered** (5.3 of 15.4 km) at every departure. That is 33.7 % at 150 m and 36.1 % at 500 m. The unchecked km carry 55–58 % of the predicted minutes. With JICA2021 Route-3 counted, coverage is **82.4 %**.

**`app.py --coverage`** (off by default; needs `--published --depart`; not with `--compare`):
- **It prints:** "Coverage: X of Y km (Z %) lie within 300 m of a measured run …; the model speed on the other … km (… % of the predicted minutes) is UNCHECKED: no measured run there."
- **With `--range` it adds a second line:** "Range, widened on unchecked km: typically A–B min | ASSUMED rule …, NOT calibrated".
  - The rule is q' = q × (1 + (K − 1) × f), with f the unchecked share of the predicted minutes and **K = 2, ASSUMED**: the log half-width doubles on fully unchecked km.
  - K is a round number. It cannot be calibrated, because there is no measured run on those km.
  - The calibrated range line is printed unchanged above it.
- **Airport at 07:30:** calibrated 34–54 min; widened 30–61 min (f = 56 %).
- **Default output is byte-identical:** 11 cases run with a copy of the old `app.py` and the new one, timings masked, all identical. They are the 8 cases of 14.12 plus the airport trip by default, with `--published --td --range`, and with `--published --td --turn-restrictions`.
- **The GUIs are not changed.**

**Search for outer-road speeds.** Sources were found by web search and read in the original PDF or page; no Google or Yandex data was used. A source was **recorded** only if it states a car or traffic speed (or a car travel time with distance) on a named road, with time of day and year.

| Source | What it says | Recorded? |
|---|---|---|
| **JICA2021R3**: JICA *Data Collection Study on Transportation Infrastructure Development in UB*, English final report, Table 3.14 (map) + 3.15 (PDF pages 148–149) | Route-3, 12.4 km, video car, weekday 15:00–17:00, 2021: East→North 21 min = **36.3 km/h**, North→East 20 min = **37.2 km/h** | **yes**: REAL (2021, car); route placed from the map, APPROXIMATE |
| **MONGOLTV2024**: mongoltv.mn/post/159489, 2024-09-02 (first school day) | Nisekh → 120 мянгат traffic light, about 12 km: **30–40 min without congestion, 2–3 h once the morning jam starts (from 07:00)** | **yes**: REAL-approximate (news, method not stated, travel time not speed; speeds derived here: 18–24 km/h free, 4–6 km/h jam) |
| JICA UBMPS (2009), Table 6.7 | UBIS–Yarmag **bus** 2007: 21.4 E / 20.1 W km/h (1998: 35.7 / 31.9); car rows are central roads; no time of day | no: bus; no time of day |
| EASTS vol. 10 (2015), Amgalan et al. | spot speed of 100 cars over 20 m on Chinggis Ave, Central Post – Peace Bridge: mean 28.6 km/h | no: central, spot speed |
| World Bank PAD4350 (2021) | city level: 30–40 (1998) → 16–20 (2011) → 13 / 9 at peak (2019); fleet mean 12.9–14 | no: city level (WB2019 already recorded) |
| Yarmag bus-lane news (visitulaanbaatar.net / gogo.mn) | bus speeds before and after the bus lane | no: bus; the page could not be fetched |
| ADB 55279 IEE (Yarmag corridor) | — | not read: the download returned an HTML page |

**Correction to earlier sections (2026-12-20, this step; old text kept).** `ub_published.py` (comment), 14.10 and 14.13 called JICA2021 Route-3 "the eastern bypass", and 14.13 said its 35–37 km/h was "off-peak, and not this road". The report's own map (Table 3.14) contradicts that.
- **Where Route-3 actually runs:** it starts at the south-west end of Route-2 (Chinggis Ave), runs south-west, then north to Peace Avenue west.
- **On the graph:** that is **Наадамчдын зам** (the airport road) + **Сонсголонгийн зам**, 13.0 / 12.9 km against 12.4 km published. About 6.3 km of it is on this trip's own outer road.
- **The table's "East → North"** means from the eastern end to the northern end, not "eastern bypass".
- **What changes:**
  - the exclusion of Route-3 from the "central corridors" check stands (it is not central);
  - 14.13's "not this road" is wrong;
  - 14.13's statement that the outer 10.3 km "has no measured run" holds for **peak** times only. One off-peak run pair exists, placed from a map.
- `airport_check.py` and `results/airport14_13.json` still carry the old label; they are not rewritten.

**Model vs the outer-road sources (MODEL vs REAL / REAL-approximate)**

| Stretch | Source | Published | Model (v2 default) |
|---|---|---|---|
| JICA2021 Route-3, Наадамчдын зам + Сонсголонгийн зам, weekday 15:00–17:00 | REAL 2021 car, route approximate | 36.3 (E→N) / 37.2 (N→E) km/h | **20.2 / 20.8 km/h** (same method as the project's JICA2021 check: window-averaged P(C), fixed route); 07:30–09:30: 22.2 / 22.9; 17:30–19:30: 17.9 / 18.5 |
| Nisekh → 120 мянгат, about 12 km, morning from 07:00, first school day | REAL-approximate, news | 30–40 min without congestion (18–24 km/h); **2–3 h in the jam (4–6 km/h)** | TD route on 2026-09-01 (first school day, term), 13.68 km via Наадамчдын зам + Chinggis Ave: **35.5 min (23.1 km/h)** at 07:00, 07:30 and 08:00; 38.2 min at 12:00; 30.7 min at 22:00 |
| Airport trip, outer 11.64 km (14.13) | — | — | 24.4 km/h at 07:30, 18.7 at 18:00 |

**Plainly:**
- **The model's outer-road speed is NOT faster than every source.**
  - It is **about 44 % slower** than the only measured car run on this road: JICA2021 Route-3 off-peak, 20–21 against 36–37 km/h.
  - Its morning time on the news stretch (35.5 min) sits **inside the article's no-congestion range** (30–40 min).
  - It is **4–6 times faster** than the article's morning-jam figure (2–3 h).
- **At peak, the only figure is the news report.** It was the first school day, it gives no method, and its numbers are rounded, so it is weak. It says the model is far too fast in a morning jam.
- **Off-peak, the only measured run says the model is too slow.** One run per direction, on a route placed from a map.
- **The two sources do not agree with each other either.** 36–37 km/h off-peak (2021) against 18–24 km/h "without congestion" (2024). They may cover partly different stretches (the news stretch includes Chinggis Ave up to 120 мянгат), years and conditions.
- **Nothing here supports changing a speed. Nothing was tuned.**

**Limits.**
- The 300 m coverage is an upper bound and depends on the radius: under 50 % covered is 21–61 % of central queries across 150–500 m.
- "Covered" means near a measured corridor, not that the model is right there. Even on the JICA2020 corridors the held-out error is about 12 % (§13.13).
- Measured corridors are 3 + 2 routes, mostly from 2 weekdays (JICA2020) and 2 Mondays in 2012.
- The widened range uses an ASSUMED K and is not calibrated.
- The JICA2021 Route-3 placement is read from a small map.
- The news report states travel times, not measured speeds.

**Tests:** `test_coverage14.py`, 32 checks, in `run_tests.py`:
- **Hand-checked geometry:**
  - a parallel line at 200 m is covered at 300 m but not at 150 m;
  - at 400 m it is not covered;
  - a crossing line is covered for about 600 m;
  - a corridor is fully covered by its own mask.
- **The widening rule.**
- **The stored corridor lines** and Route-3's placement.
- **The stored study numbers**, and the CSV agreeing with them.
- **The app:**
  - no text without the flag;
  - with the flag, the calibrated output is unchanged and 2 lines are added;
  - the airport line;
  - snapshot mode;
  - the two error messages.
- **The two source entries:** held-out only, mirrored in the CSV, not fit sources.
- **No overwrite.**

**Files.**
- **New:** `coverage.py`, `test_coverage14.py`, `results/coverage14_measured.json`, `results/coverage14_study.json`, `results/coverage14_queries.csv`.
- **Edited:**
  - `app.py` (the `--coverage` flag only);
  - `ub_published.py` (2 SOURCES entries and a correction comment; no parameter or code path changed);
  - `published_sources.csv` (2 rows appended);
  - `run_tests.py`;
  - this section.

Full suite: **22/22 suites pass** (2026-12-20).
