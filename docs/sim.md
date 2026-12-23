# Simulation Runner (`routa sim`)

The local simulation track pairs the shared, file-I/O-free rolling-horizon
runner in `src/routa/runner/` with a file-based local track in `src/routa/sim/`.
`scenario.json` is a runner-local input format, not a published transport
contract. No transport contract or generated JSON Schema changes are required
to run a scenario.

## Rolling-Horizon Loop

```mermaid
flowchart TD
    A[Load and validate scenario.json] --> B{More epochs?}
    B -- No --> C[Close output files and exit 0]
    B -- Yes --> D[Map payload to domain instance]
    D --> E[Greedy heuristic]
    E --> F[Branch-and-cut with greedy warm start]
    F --> G[Emit on_step]
    G --> H{Plan and audit built?}
    H -- Yes --> I[Emit on_plan then on_audit]
    H -- No --> J[Hard failure: stop and exit 1]
    I --> B
```

`RollingHorizonRunner(solver).run(spec, sink)` solves the same unchanged
snapshot payload once per epoch:

1. Epoch times must be finite, non-negative, and strictly ascending.
2. Each epoch calls `solve_snapshot_detailed(payload, solver)`, which returns
   a public `StepResultDTO` and the solved domain solution when a solve
   succeeded.
3. Runtime observations are built with the step index, epoch time, wall-clock
   solve duration, host information, and scalar statistics (`step`,
   `epoch_time`, `objective_value`, `total_distance`, `deferred_count`,
   `is_feasible`, `used_greedy_fallback`).
4. An `AuditRecordDTO` is built with `audit_record_to_dto` **before** callbacks
   are emitted. If audit mapping fails, the step degrades to `internal_error`
   rather than emitting an unpaired plan.
5. Callbacks are emitted in order: `on_step`, then `on_plan` if present, then
   `on_audit` if built.
6. `valid_plan` and `infeasible` outcomes emit plan and audit and continue.
   `domain_rejected`, `internal_error`, and defensively `malformed_input` emit
   `on_step`, count a hard failure, and stop the run.

Reproducible audit identity depends only on the payload, solver configuration,
seed, and solver identity. Wall-clock timings, host information, and runtime
statistics change the outer audit record but never the reproducible audit
digest or plan ID.

## Fixed Solver Pipeline

`routa sim` always uses `GreedyThenExactSolver`; there is no user solver
selection:

1. Run `GreedyHeuristicSolver`.
2. Run `BranchAndCutSolver` with the greedy solution as a discrete warm start
   when greedy is feasible; otherwise pass no warm start.
3. Return the exact solution when feasible, the greedy solution as fallback
   when exact is infeasible or raises while greedy is feasible, or the
   infeasible result when both are infeasible.
4. Label the returned solution `GreedyThenExactSolver` and record pipeline
   diagnostics in `algorithm_stats`: `greedy_feasible`, `warm_start_used`, and
   `fallback_to_greedy`.

`BranchAndCutSolver.solve(instance, config, *, initial_solution=None)` validates
that a supplied warm start belongs to the same instance and is feasible before
seeding integer arc variables `x[k, i, j]` and deferral variables `y[i]`.
HiGHS discrete warm start support is enabled where available; otherwise the
solve proceeds normally.

## Scenario Format

```json
{
  "scenario_version": "1",
  "run_id": "demo-001",
  "payload": { "...SimulationPayloadDTO..." },
  "epochs": [0.0, 30.0],
  "events": [],
  "events_file": "events.jsonl"
}
```

The scenario model is strict: frozen, `extra="forbid"`, strict types, and
finite numbers.

| Field | Required | Meaning |
| --- | --- | --- |
| `scenario_version` | yes | Must be `"1"`. |
| `run_id` | yes | Non-empty, filesystem-safe directory name. |
| `payload` | yes | Strictly validated `SimulationPayloadDTO`. |
| `epochs` | no | Non-negative strictly ascending times; defaults to `[0.0]`; at least one epoch. |
| `events` | no | Reserved typed finite JSON placeholder array; preserved but not interpreted. |
| `events_file` | no | Reserved opaque placeholder path; preserved but never opened or checked. |

There is no solver selection field and no state or event option.

## ResultSink

The shared runner has no file I/O and writes only through the
runtime-checkable protocol:

```python
class ResultSink(Protocol):
    def on_step(self, step: int, epoch_time: float, result: StepResultDTO) -> None: ...
    def on_plan(self, step: int, plan: SchedulePlanDTO) -> None: ...
    def on_audit(self, step: int, audit: AuditRecordDTO) -> None: ...
```

`LocalFileSink(out_dir, run_id)` is the local context-managed implementation.
It writes under `<out_dir>/<run_id>/`:

| File | Content |
| --- | --- |
| `trace.jsonl` | One canonical JSON line per `on_step`: `{"epoch_time": ..., "result": {...}, "step": ...}`. |
| `plan.json` | Canonical JSON of the latest `SchedulePlanDTO`, atomically replaced. |
| `audit.json` | Canonical JSON of the latest `AuditRecordDTO`, atomically replaced. |

All bytes use `canonical_json_text`. Re-running the same `run_id` removes stale
owned files and truncates `trace.jsonl`; unrelated files are untouched. If no
plan or audit is emitted, those files remain absent. The sink is single-run and
not thread-safe.

## CLI and Exit Codes

```bash
routa sim <scenario.json> [--out DIR]
```

`--out` defaults to `runs`. Everything else comes from `scenario.json`; there
are no override or force flags. On success the command writes only the output
files and prints nothing to stdout. Failures print one concise line to stderr.

| Exit code | Meaning |
| --- | --- |
| `0` | Success. |
| `1` | Hard step failure. |
| `2` | Invalid scenario or I/O input. |

## Future: Local Events and Simulation State

Events and simulation-state evolution are intentionally out of scope for this
track. `events` is structurally validated as a typed finite JSON placeholder
tree (`ScenarioEventValue`), and `events_file` is preserved as an opaque path,
so scenarios can reserve those names; neither is interpreted, loaded, or
applied. Future work will add event contracts and owned state operations before
local event application is enabled.
