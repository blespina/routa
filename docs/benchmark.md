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
| `results.csv` | One row per solver run with all raw record fields, including `outcome` and solver diagnostics (`extraction_invalid`, `mip_dual_bound`, `mip_node_count`). |
| `summary.csv` | Aggregated metrics per instance, solver, variant, and time limit. |
| `report.md` | Human-readable comparison tables, diagnostics summary, outcome tables, performance saturation visualization, and raw status counts. |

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

- `status`: backward-compatible coarse status in `ok`, `infeasible`, `timeout`,
  or `error`. Non-`ok` runs are counted separately and never imputed as
  objective `0`.
- `outcome`: diagnostic `Outcome` enum classification derived from `status`,
  `termination_condition`, `mip_gap`, `extraction_invalid` /
  `invalid_solution`, solver variant, and solver errors. It is serialized as a
  lowercase snake_case string in JSON and CSV artifacts.
- `objective`, `deferral_cost`, `travel_cost`, `reassignment_cost`.
- `gap_to_optimal_pct`: populated only for runs classified as `proven_optimal`,
  using the HiGHS proven optimal objective. Time-limited incumbents and
  heuristic runs leave it blank because no proven optimum exists for them; use
  per-run `mip_gap`, `gap_to_best_pct`, and `termination_condition` instead.
- `gap_to_best_pct`: gap to the best feasible objective across variants,
  including when exact runs hit their time limit without an optimality proof.
- `wall_clock_s`, `computation_time_s`, and `phase_timings` such as
  `model_build_s`, `highs_solve_s`, `validation_s`, `greedy_time_s`, and
  `exact_time_s`.
- `termination_condition`, `mip_gap`, `invalid_solution`, `instance_digest`,
  and `solution_digest`.
- `warm_start_used`, `fallback_to_greedy`, `greedy_feasible`,
  `mip_dual_bound`, and `mip_node_count`, extracted from solver
  `algorithm_stats` when available.

### Status vs. outcome semantics

The `outcome` field is an `Outcome` enum member serialized as a lowercase
snake_case string. Each member combines coarse `status`, solver termination,
MIP diagnostics, extraction validity, and solver variant:

| `outcome` | `status` | Meaning |
| --- | --- | --- |
| `proven_optimal` | `ok` | Feasible solution with HiGHS optimal termination or a proven MIP gap within tolerance. |
| `time_limit_incumbent` | `ok` | Feasible incumbent found before the time limit, without an optimality proof. |
| `heuristic_feasible` | `ok` | Feasible result with no MILP termination diagnostics (for example greedy or a pipeline greedy fallback). |
| `proven_infeasible` | `infeasible` | HiGHS proved the MILP infeasible. |
| `time_limit_no_incumbent` | `infeasible` | Solver stopped at its time limit before finding a feasible incumbent. |
| `invalid_extraction` | `infeasible` | Solver returned an incumbent whose route extraction failed (`extraction_invalid`) or independent validation failed (for example dropped subtour arcs); `invalid_solution` mirrors this legacy flag. |
| `watchdog_timeout` | `timeout` | Child process exceeded `time_limit + grace` and was killed. |
| `solver_error` | `error` | Child exception or validation failure. |
| `heuristic_infeasible` | `infeasible` | Constructive heuristic could not cover mandatory customers. |

Summary rows report feasible rate, best/median/mean/std objective, median/p95/max
wall time, median gaps, timeout/error/infeasible counts, outcome counts
(`outcome_<name>_count`), median MIP diagnostics (`median_mip_gap`,
`median_mip_dual_bound`, `median_mip_node_count`), median warm-start/fallback
flags, and wall-time saturation metrics. A run is saturated when it reaches its
wall-time budget (`wall_clock_s >= time_limit_s`) or is killed by the watchdog;
`saturated_count` and `saturated_time_share` measure how many runs saturated and
how much of a group's wall time is spent in such runs. The Markdown report
renders `termination_condition`, `mip_gap`, `mip_dual_bound`, and
`mip_node_count` columns, a "Diagnostics Summary" table mapping outcomes to
counts, an "Outcomes by family" table, and a "Performance Saturation" section
visualizing runtime saturation per family in addition to the summary table and
raw status counts. `outcome_invalid_solution_count` is retained as a legacy
alias mirroring `outcome_invalid_extraction_count`.

## Measurement Protocol

```mermaid
flowchart TD
    A[Warm-up subprocess] --> B[Generate deterministic suite]
    B --> C[For each instance, limit, variant, repeat]
    C --> D[Spawn child solve process]
    D --> E[Time only solve inside child]
    E --> F{Watchdog expired?}
    F -- Yes --> G[Kill process group and record WATCHDOG_TIMEOUT]
    G --> L[Write raw and aggregated artifacts]
    F -- No --> H[Verify feasibility, extraction, and objective]
    H --> I{Extraction valid?}
    I -- No --> J1[Classify INVALID_EXTRACTION]
    I -- Yes --> J2{Feasible solution?}
    J2 -- No --> J3[Classify PROVEN_INFEASIBLE, TIME_LIMIT_NO_INCUMBENT, or HEURISTIC_INFEASIBLE]
    J2 -- Yes --> K[Classify PROVEN_OPTIMAL, TIME_LIMIT_INCUMBENT, or HEURISTIC_FEASIBLE]
    J1 --> L
    J3 --> L
    K --> L
```

1. A warm-up subprocess absorbs Pyomo/HiGHS import and library initialization.
2. Each solve runs in its own subprocess with `time_limit + grace` (default
   grace `10` s) as a hard watchdog; the process group is killed on timeout.
3. The child times only `solve()` with `time.perf_counter()`. The parent checks
   feasibility, recomputes the objective breakdown, and derives solution
   digests.
4. The benchmark classifies each run into an `Outcome` enum category from
   status, termination condition, MIP gap, extraction-invalid flags, and solver
   variant; diagnostics such as `mip_dual_bound` and `mip_node_count` are
   preserved alongside the outcome.
5. Aggregation computes gaps, outcome counts, and runtime saturation after all
   records are available.

## Caveats

- Exact solver results at a hit time limit are incumbents, not proven optimal;
  inspect `termination_condition`, `mip_gap`, and `outcome` alongside objective
  values.
- HiGHS `warmstart_discrete_vars` is available in this environment, but its
  practical benefit is not assumed; compare `exact` and `exact_warm` directly.
  Both `exact_warm` and `pipeline` degenerate to cold-start `exact` when greedy
  cannot construct a feasible solution; `warm_start_used`, `greedy_feasible`,
  and `fallback_to_greedy` record which path actually ran.
- HiGHS runs with `threads=1` so that time-limited incumbents are reproducible
  across `exact`, `exact_warm`, and `pipeline`; single-threading can be slower
  than multi-threaded HiGHS on some instances, and that trade-off is accepted
  for benchmark comparability.
- The exact MILP includes single-commodity flow variables and depot-specific
  incident arcs so extracted routes cannot silently drop disconnected subtours
  or cross another vehicle's depot; invalid extraction is reported explicitly
  via `invalid_solution` / `extraction_invalid` instead of a silent infeasible
  status.
- Greedy ignores `time_limit`.
- Subprocess spawn overhead is excluded from `wall_clock_s` but included in the
  total suite runtime reported in `benchmark.json`.
- Benchmark results are deterministic across commits for fixed seeds, so
  `benchmark.json` can be archived as a regression baseline.
