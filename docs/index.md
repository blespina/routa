# Routa

Technical documentation, API reference, and UML architecture diagrams.

## Architecture Overview

```mermaid
classDiagram
    class BaseSolver {
        +solve()
    }
    class GreedyHeuristicSolver
    class BranchAndCutSolver
    class GreedyThenExactSolver
    class ALNSSolver
    BaseSolver <|-- GreedyHeuristicSolver
    BaseSolver <|-- BranchAndCutSolver
    BaseSolver <|-- GreedyThenExactSolver
    BaseSolver <|-- ALNSSolver
```

The shared rolling-horizon runner in `routa.runner` is file-I/O-free and
emits step, plan, and audit records through a `ResultSink`. The local track in
`routa.sim` adds strict scenario loading, a canonical local file sink, and the
`routa sim` command. Domain packages (`schemas`, `solvers`, `utils`) remain
independent of the transport I/O, runner, and sim layers.

See [ALNS](alns.md) for the adaptive large neighborhood search solver, its
operators, configuration, and diagnostics.

See [Transport Contracts](contracts.md) for the immutable snapshot, plan, step
result, audit, error, and envelope contracts, canonical digests, and published
JSON Schema policy.

See [Simulation Runner](sim.md) for `scenario.json`, the rolling epoch loop,
the fixed greedy to branch-and-cut pipeline, `ResultSink`, local output files,
and `routa sim` exit codes.

See [Stateless Server](serve.md) for `routa serve`, the strict server-local
session envelope, dual `validation_error` / `public_error` frames, offloaded
worker execution, cancellation semantics, and statelessness limits.

See [NiceGUI HMI](ui.md) for the Structured Form and JSON editor workflow,
the shared validation pipeline, the WebSocket client, and the fixed-axis
route visualization.

See [Solver Benchmark](benchmark.md) for the deterministic benchmark suite,
measurement protocol, metric definitions, and report artifacts.
