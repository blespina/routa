# Routa

A modular, production-structured Python engine for **Dynamic Multi-Depot Vehicle Routing and Scheduling with Time Windows, Resource/Capacity Bounds, and Reassignment Control (`D-MDVRPTW`)**.

Built to pair **Operations Research rigor** (exact / bounded-gap MILP with tightened big-$M$ bounds, warm-starting, and optimality-gap certification) with **clean software engineering**.

---

## Problem Formulation & Literature Scope

At rolling-horizon epochs $t_e \in \{t_1, t_2, \dots\}$ over planning horizon $\mathcal{T} = [0, T_{\max}]$, available vehicles $V_k(t_e)$ operate over a directed graph $G = (N, E)$ subject to dynamic stop requests $N_{\text{new}}(t_e)$, edge travel-time/cost perturbations, vehicle outages, and locked arcs $\mathcal{L}(t_e)$.

### Decision Variables
- $x_{ijk} \in \{0, 1\}$: $1$ if vehicle $k$ traverses directed edge $(i, j) \in E$, $0$ otherwise.
- $y_i \in \{0, 1\}$: $1$ if stop $i \in N(t_e)$ is deferred/unassigned (with $y_i = 0$ enforced for mandatory stops), $0$ otherwise.
- $t_{ik} \ge 0$: Service start time at node $i \in N$ by vehicle $k$.
- $r_{ik} \in [r_{\min,k}, R_k(t_e)]$: Remaining resource/endurance level of vehicle $k$ upon arrival at node $i$.

### Objective Function
$$\min Z = \sum_{i \in N(t_e)} P_i y_i + \sum_{k} \sum_{(i,j) \in E} c_{ijk} x_{ijk} + \lambda_{\text{reassign}} \sum_{k} \sum_{i \in N_{\text{prev}}} \mathbb{I}(z_{ik} \neq \bar{z}_{ik})$$

### Core Constraints
1. **Stop Coverage or Penalized Deferral:**
   $$\sum_{k} \sum_{j \in \delta^+(i)} x_{ijk} + y_i = 1 \quad \forall i \in N(t_e)$$
2. **Flow Conservation & Fleet Availability:**
   $$\sum_{j \in \delta^+(o_k)} x_{o_k j k} \le 1, \quad \sum_{i \in \delta^-(j)} x_{ijk} - \sum_{l \in \delta^+(j)} x_{jlk} = 0 \quad \forall k, \; \forall j \in N(t_e)$$
3. **Time-Window Propagation & Service Bounds:**
   $$t_{ik} + s_i + \tau_{ijk}(t_e) - M_{ijk}^t (1 - x_{ijk}) \le t_{jk}, \quad e_i \le t_{ik} \le l_i \quad \forall k, \; \forall (i,j) \in E$$
4. **Capacity & Resource / Endurance Consumption:**
   $$\sum_{i} d_i \sum_{j \in \delta^+(i)} x_{ijk} \le Q_k, \quad r_{jk} - r_{ik} \le M_{ijk}^r (1 - x_{ijk}) - \gamma_{ijk} \quad \forall k, \; \forall (i,j) \in E$$
5. **Locked Horizon Arcs:**
   $$x_{ijk} = 1 \quad \forall (i, j, k) \in \mathcal{L}(t_e)$$

Complete mathematical derivations, valid inequalities, big-$M$ tightening, and ALNS operator mechanics live in [`docs/math_formulation.tex`](docs/math_formulation.tex).

---

## Project Structure

```text
.
├── src/             # Source code modules (business logic, models)
├── tests/           # Targeted unit tests (pytest)
├── docs/            # Technical documentation, API references and UML diagrams (MkDocs + Mermaid)
├── AGENTS.md        # Operational directives for the autonomous agent
├── pyproject.toml   # Ruff configuration (linter, NumPy docstrings) and metadata
├── opencode.json    # Inference configuration for the local agent
├── mkdocs.yml       # MkDocs documentation configuration with mkdocstrings & Mermaid.js
├── Dockerfile       # Isolated Ubuntu container environment
└── Makefile         # Utility project commands
```

## System Architecture & Component Interaction

The following high-level diagram illustrates how the User Interface (UI), Input/Output (I/O), and Core Models interact within the engine:

```mermaid
flowchart TD
    subgraph UI [UI / Client Layer]
        CLI[Command Line / Client Interface]
        HMI[NiceGUI HMI<br/>routa ui]
    end

    subgraph IO [I/O Layer]
        Loader[Data Loaders / Instance Parsers]
        Exporter[Results Exporter / Reports]
    end

    subgraph Models [Models & Core Engine]
        Pydantic[Pydantic Config & Schemas]
        Solver[D-MDVRPTW Optimization Solver]
        ALNS[ALNS / Exact Heuristics]
    end

    CLI -->|Triggers Run & Config| Pydantic
    HMI -->|Renders scenario & plans| Exporter
    CLI -->|Requests Data| Loader
    Loader -->|Parsed Instances| Solver
    Pydantic -->|Parameters| Solver
    Solver <-->|Iterative Search| ALNS
    Solver -->|Solution & Metrics| Exporter
    Exporter -->|Rendered Output / Files| CLI
```

## Solvers

All solvers implement the common `BaseSolver` interface defined in
`src/routa/solvers/base.py`.

| Solver | Strategy |
| --- | --- |
| `GreedyHeuristicSolver` | Fast constructive greedy heuristic. |
| `BranchAndCutSolver` | Exact / bounded-gap MILP using Pyomo and HiGHS, with optional discrete warm start. |
| `GreedyThenExactSolver` | Fixed pipeline: greedy construction then branch-and-cut warm-started with the greedy solution, falling back to greedy when exact fails and greedy is feasible. |
| `ALNSSolver` | Adaptive Large Neighborhood Search with destroy/repair operators, locked-arc preservation, optional-customer deferral, and simulated annealing acceptance. |

## Simulation Runner

The shared rolling-horizon runner in `src/routa/runner/` is file-I/O-free and
emits public step, plan, and audit records through a `ResultSink` protocol.
The local track in `src/routa/sim/` adds strict `scenario.json` loading, a
canonical `LocalFileSink`, and the `routa sim` command:

```bash
routa sim scenario.json --out runs
```

`routa sim` always uses the fixed greedy-then-exact pipeline, writes
`trace.jsonl`, `plan.json`, and `audit.json` under `<out>/<run_id>/`, and
returns exit codes `0` (success), `1` (hard step failure), or `2` (invalid
scenario/IO input). Scenario `events` and `events_file` fields are reserved
typed placeholders (finite JSON values for `events`) and are not applied yet. See [`docs/sim.md`](docs/sim.md)
for the scenario schema, runner semantics, and output format.

### Stateless Server

The optional WebSocket server track in `src/routa/server/` streams the same
fixed rolling-horizon pipeline over a stateless per-connection session:

```bash
pip install -e ".[serve]"
routa serve start --host 127.0.0.1 --port 8765 --max-size 1048576
```

Clients complete a strict `schema_handshake`, then send `start_simulation`,
`inject_event`, or `cancel` envelopes on the server-local protocol. Execution
is offloaded to a worker thread with bounded outbound queuing and cooperative
epoch-boundary cancellation. Validation failures emit paired
`validation_error` (server-local) and `public_error` (published) frames.
No files or database state are written, and event application remains
deferred. See [`docs/serve.md`](docs/serve.md) for the wire protocol, mapping
table, cancellation semantics, and limitations.

### ALNS Example

```python
from routa.schemas.solution import SolverConfig
from routa.solvers import ALNSSolver

solution = ALNSSolver().solve(
    instance,
    SolverConfig(
        max_iterations=500,
        time_limit=30.0,
        random_seed=7,
        algorithm_params={
            "destroy_operators": ["random", "worst", "shaw", "route"],
            "repair_operators": ["greedy", "regret2"],
            "max_removal_fraction": 0.3,
            "segment_length": 25,
        },
    ),
)

print(solution.metrics.objective_value)
print(solution.deferred_customers)
print(solution.algorithm_stats["iterations"])
```

See [`docs/alns.md`](docs/alns.md) for the algorithm specification, operator
table, configuration keys, and diagnostics.

See [`docs/contracts.md`](docs/contracts.md) for the transport DTOs,
validation ownership, canonical digests, and JSON Schema publication rules.

See [`docs/sim.md`](docs/sim.md) for the local simulation runner, scenario
format, `ResultSink`, output files, and CLI behavior.

See [`docs/serve.md`](docs/serve.md) for the stateless WebSocket server,
strict session envelopes, dual validation frames, and cancellation limits.

See [`docs/ui.md`](docs/ui.md) for the NiceGUI HMI, the Structured Form and
JSON editor workflow, the shared validation pipeline, the WebSocket client,
and the fixed-axis route visualization.

See [`docs/benchmark.md`](docs/benchmark.md) for the deterministic solver
benchmark suite, measurement protocol, metric definitions, and report format.

## Key Commands

The project uses `Make` to simplify running common tasks:

- **Run unit tests:**
  ```bash
  make test
  ```
- **Check linting (Ruff & NumPy style):**
  ```bash
  make lint
  ```
- **Build documentation (strict validation):**
  ```bash
  make docs-build
  ```
- **Serve documentation locally:**
  ```bash
  make docs-serve
  ```
- **Run the NiceGUI HMI:**
  ```bash
  pip install -e ".[ui]"
  routa ui
  ```
- **Run the stateless WebSocket simulation server:**
  ```bash
  pip install -e ".[serve]"
  routa serve start --host 127.0.0.1 --port 8765 --max-size 1048576
  ```
- **Run the solver benchmark suite:**
  ```bash
  make benchmark BENCH_ARGS="--suite smoke --quick --format both"
  routa benchmark --suite full --solvers greedy,exact,exact_warm,pipeline \
      --time-limits 5,20 --repeats 3 --mip-rel-gap 1e-4 --out benchmark_runs/full
  ```
- **Regenerate or check the transport JSON Schema artifact:**
  ```bash
  make schema
  make schema-check
  ```
- **Clean temporary compilation files:**
  ```bash
  make clean
  ```




