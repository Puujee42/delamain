"""run_tests.py - run every test suite of the project (no pytest needed).

    python3 run_tests.py

Suites: search.py (Week XI UCS/A*), traffic.py (Week XIII Bayesian network,
hand calculations, 210-pair optimality), test_week13.py (CLI, scale graph),
test_week14.py (road-class model, experiments C and D),
test_week15.py (OSM graph, E[t], calibration), test_visualizer.py, test_ub_graph.py
(station / street graphs), traffic_bn.py + test_week16.py (Week XVI: calendar network,
EM learning, places, name search, new CLI options, trips.csv calibration), test_tools.py (log_trip.py, check_trips.py),
test_city3d.py (3D drive page), test_published.py (published-speed calibration),
test_rl.py (RL router v2: hand-checked graph, exact V*, no-loop, leak check),
test_td.py (time-dependent Dijkstra: hand graph, no-U-turn, FIFO, midnight, td_exact agreement, app --td),
test_speed14.py (section 14: busy-street definition, diagnosis, rejected speed correction, app --speed-correction),
test_range14.py (sections 14.6-14.7: conformal range, coverage files, bottleneck overlay, app --range / --bottlenecks),
test_suti14.py (section 14.9: SUTI2021 source entry, held-out ratio check),
test_sources14.py (section 14.10: new held-out sources, JICA 2012 annex parser, stored check results),
test_gps2013_14.py (section 14.11 and the 14.10 correction: GPS2013 weekend cells, Ajilchin bend restrictions),
test_turns14.py (section 14.12: OSM turn restrictions, restriction-aware TD search, app --turn-restrictions),
test_airport14_13.py (section 14.13: Sukhbaatar Square -> Buyant-Ukhaa Airport in every mode, GUI NOT CALIBRATED label),
test_coverage14.py (section 14.14: measured coverage of routes, app --coverage, outer-road sources).
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SUITES = ["search.py", "traffic.py", "test_week13.py", "test_week14.py", "test_week15.py", "test_visualizer.py",
          "test_ub_graph.py", "traffic_bn.py", "test_week16.py", "test_tools.py", "test_city3d.py",
          "test_published.py", "test_rl.py", "test_td.py", "test_speed14.py", "test_range14.py", "test_suti14.py",
          "test_sources14.py", "test_gps2013_14.py", "test_turns14.py", "test_airport14_13.py", "test_coverage14.py"]


def main():
    results = []
    for s in SUITES:
        print(f"\n===== {s} =====", flush=True)
        r = subprocess.run([sys.executable, s], cwd=HERE)
        results.append((s, r.returncode == 0))
    print("\n===== summary =====")
    for s, ok in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {s}")
    good = all(ok for _, ok in results)
    print(f"\n{sum(ok for _, ok in results)}/{len(results)} suites passed")
    return good


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
