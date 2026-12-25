# Changelog

All notable changes to Routa are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-25

### Added

- Core dynamic multi-depot routing schemas (`routa.schemas`) for instances,
  routes, solutions, solver configuration, and validation.
- Shared objective helper, instance preprocessor, and feasibility validator.
- Solvers behind a common `BaseSolver` interface: deterministic greedy
  heuristic, Pyomo/HiGHS branch-and-cut MILP with optional discrete warm start,
  fixed greedy-then-exact pipeline, and Adaptive Large Neighborhood Search
  (ALNS) with destroy/repair operators, locked-arc preservation, optional-stop
  deferral, and simulated annealing acceptance.
- Symmetrical transport layer (`routa.io`) with Pydantic v2 DTOs, canonical
  digests, explicit domain mappers, stable public errors, and the published
  `schemas/transport-v1.schema.json` contract.
- File-I/O-free rolling-horizon runner and local simulation track
  (`routa.runner`, `routa.sim`) with strict `scenario.json` loading,
  `LocalFileSink`, and the `routa sim` CLI writing `plan.json`, `trace.jsonl`,
  and `audit.json`.
- Stateless WebSocket server track (`routa.server`) with strict capability
  handshake, session envelope, dual validation/public error frames, offloaded
  worker execution, cooperative epoch-boundary cancellation, and the
  `routa serve start|stop|status` CLI.
- NiceGUI HMI track (`routa.ui`) with fixed-viewport cockpit, structured form
  and JSON editor workflows sharing one validation pipeline, WebSocket client,
  diagnostics drawer, and fixed-axis route visualization.
- Deterministic solver benchmark suite (`routa.benchmark`) with generated
  instance families, subprocess watchdog isolation, outcome taxonomy
  diagnostics, wall-time saturation metrics, CSV/JSON/Markdown reports, and
  the `routa benchmark` CLI.
- MkDocs documentation site with Mermaid architecture diagrams and the
  compiled `math_formulation.pdf` specification.
- Container packaging (`Dockerfile`), Makefile workflows (`verify`, `test`,
  `lint`, `schema`, `schema-check`, `docs-build`, `pdf`, `benchmark`, `ui`,
  `clean`), CI verification, and tag-driven CD release pipeline publishing
  release assets, a container image to GHCR, and a sanitized public mirror.

### Changed

- Renamed the project and package from DRE to Routa.
- Aligned declared package dependencies and extras with source requirements.
- Expanded `make clean` to remove Python caches, build artifacts, and LaTeX
  auxiliary files.

### Fixed

- Populated `objective_value` consistently across all solvers.
- Validated WebSocket dependencies before spawning the background server
  daemon.
- Preserved `scenario.json` load/export round-tripping in the HMI.
- Made MILP route extraction consistent and surfaced invalid extraction
  explicitly in benchmark outcomes.
