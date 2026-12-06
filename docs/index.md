# Dynamic Routing Engine

Technical documentation, API reference, and UML architecture diagrams.

## Architecture Overview

```mermaid
classDiagram
    class BaseSolver {
        +solve()
    }
    class GreedyHeuristicSolver
    class BranchAndCutSolver
    class ALNSSolver
    BaseSolver <|-- GreedyHeuristicSolver
    BaseSolver <|-- BranchAndCutSolver
    BaseSolver <|-- ALNSSolver
```

See [ALNS](alns.md) for the adaptive large neighborhood search solver, its
operators, configuration, and diagnostics.
