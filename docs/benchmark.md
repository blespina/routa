# Solver Benchmark

The deterministic solver benchmark compares Routa's greedy, exact, and pipeline
solvers on a reproducible instance suite with both solution quality and runtime
metrics. ALNS is intentionally excluded from the benchmark; it remains covered
by the shared objective-value tests.

## Usage

```bash
make benchmark BENCH_ARGS="--suite smoke --time-limits 1 --repeats 2 --out benchmark_runs/smoke"

routa benchmark --suite full --solvers greedy,exact,exact_warm,pipeline \
    --time-limits 5,20 --repeats 3 --mip-rel-gap 1e-4 --out benchmark_runs/full

python -m routa.benchmark --suite smoke --quick --format both
```

The `benchmark` target forwards `BENCH_ARGS` to `python -m routa.benchmark`.
`--quick` selects the `smoke` suite with a 1 second time limit. Outputs are
written under `--out` (default `benchmark_runs/latest`), which is gitignored:

| File | Content |
| --- | --- |
| `benchmark.json` | Environment versions, config, suite manifest, raw records, aggregated summary, and total runtime. |
| `results.csv` | One row per solver run with all raw record fields. |
| `summary.csv` | Aggregated metrics per instance, solver, variant, and time limit. |
| `report.md` | Human-readable comparison tables and raw status counts. |

`--format` accepts `json`, `csv`, `markdown`, `both`, or `all`; `both` and
`all` write all four artifacts.

## Solver Variants

| Variant | Solver | Description |
| --- | --- | --- |
| `greedy` | `GreedyHeuristicSolver` | Deterministic constructive heuristic. |
| `exact` | `BranchAndCutSolver` | Cold-start MILP solve with HiGHS. |
| `exact_warm` | `BranchAndCutSolver` | Greedy construction followed by warm-started MILP solve. |
| `pipeline` | `GreedyThenExactSolver` | Fixed `routa sim` pipeline with greedy fallback. |

All benchmarked variants are deterministic for a fixed instance, seed, and
time limit. Three repeats by default measure wall-clock noise and warm OS
caches while checking objective stability (modulo time-limit cutoff).

## Instance Suite

Instances are generated deterministically with seeded `random.Random`, fixed
node/vehicle key order, relational validation, and feasibility-by-construction
verification using deterministic rejection sampling. Every descriptor carries
its generation parameters, feature flags, canonical instance digest, and any
rejected seeds.

| Family | Size | Purpose |
| --- | --- | --- |
| `smoke` | 2-5 customers, 1 depot, 1 vehicle | Harness correctness and quick smoke runs. |
| `small` | 8-12 customers, 1-2 depots, 2-3 vehicles | Fast exact convergence and objective calibration. |
| `medium` | 15-24 customers, 2 depots, 3-5 vehicles | Exact vs heuristic crossover. |
| `large` | 30-50 customers, 3 depots, 5-8 vehicles | Time-limit-bound exact scaling. |
| `locked_chains` | 10-20 customers, locked arcs | Locked-arc preservation cost. |
| `optional_deferral` | 10-20 customers, optional stops | Optional customers and deferral penalties. |
| `reassignment` | 10-20 customers | Prior assignments and reassignment churn. |
| `tight_tw` | 10-20 customers | Time-window pressure. |
| `tight_resource` | 10-20 customers | Resource endurance pressure. |

Three seeds per family produce the default suite. `--suite` accepts `full` or
`all`, one family name, or a comma-separated list of families.

## Metrics

The objective matches the D-MDVRPTW MILP objective:

- Deferral penalty `Σ P_i · y_i` for customers absent from all routes.
- Travel cost `Σ dist(i, j) · (1 + time_cost_rate_k)` over all route arcs.
- Reassignment churn `λ_reassign` per assigned customer whose vehicle differs
  from `prior_assignments[i]`.

Every solver result is passed through `verify_solution_feasibility` and the
shared objective helper. Record fields include:

- `status`: `ok`, `infeasible`, `timeout`, or `error`. Non-`ok` runs are counted
  separately and never imputed as objective `0`.
- `objective`, `deferral_cost`, `travel_cost`, `reassignment_cost`.
- `gap_to_optimal_pct`: gap to a HiGHS proven optimal objective when available.
- `gap_to_best_pct`: gap to the best feasible objective across variants,
  including when exact runs hit their time limit without an optimality proof.
- `wall_clock_s`, `computation_time_s`, and `phase_timings` such as
  `model_build_s`, `highs_solve_s`, `validation_s`, `greedy_time_s`, and
  `exact_time_s`.
- `termination_condition`, `mip_gap`, `instance_digest`, and `solution_digest`.

Summary rows report feasible rate, best/median/mean/std objective, median/p95/max
wall time, median gaps, timeout/error/infeasible counts, and median phase
timings per `(instance, solver, variant, time_limit)`.

## Measurement Protocol

```mermaid
flowchart TD
    A[Warm-up subprocess] --> B[Generate deterministic suite]
    B --> C[For each instance, limit, variant, repeat]
    C --> D[Spawn child solve process]
    D --> E[Time only solve inside child]
    E --> F{Watchdog expired?}
    F -- Yes --> G[Kill process group and record timeout]
    F -- No --> H[Verify feasibility and calculate objective]
    H --> I[Write raw and aggregated artifacts]
```

1. A warm-up subprocess absorbs Pyomo/HiGHS import and library initialization.
2. Each solve runs in its own subprocess with `time_limit + grace` (default
   grace `10` s) as a hard watchdog; the process group is killed on timeout.
3. The child times only `solve()` with `time.perf_counter()`. The parent checks
   feasibility, recomputes the objective breakdown, and derives solution
   digests.
4. Aggregation computes gaps after all records are available.

## Caveats

- Exact solver results at a hit time limit are incumbents, not proven optimal;
  inspect `termination_condition` and `mip_gap` alongside objective values.
- HiGHS `warmstart_discrete_vars` is available in this environment, but its
  practical benefit is not assumed; compare `exact` and `exact_warm` directly.
- Greedy ignores `time_limit`.
- Subprocess spawn overhead is excluded from `wall_clock_s` but included in the
  total suite runtime reported in `benchmark.json`.
- Benchmark results are deterministic across commits for fixed seeds, so
  `benchmark.json` can be archived as a regression baseline.
