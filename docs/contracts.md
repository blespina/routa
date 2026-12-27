# Transport Contracts

Routa's transport boundary lives in `src/routa/io/` and defines the external
representation of simulation inputs, schedule plans, step results, audit
records, public errors, and streamed messages. Domain schemas and solvers stay
independent of this package: no module under `routa.schemas`, `routa.solvers`,
or `routa.utils` imports `routa.io`.

The boundary is responsible for two things:

1. Validating the external representation of simulation data.
2. Explicitly translating between external DTOs and existing domain objects.

Routing feasibility, event application, replay, and connection handling are not
owned by the transport contracts.

## Package Layout

```text
src/routa/io/
  contracts/
    base.py       # ContractModel, strict scalar aliases, shared primitives
    enums.py      # Contract-owned NodeKind and StepOutcome enums
    snapshot.py   # Simulation payload and entity records
    plan.py       # Route and schedule plan contracts, plan identity
    results.py    # StepResultDTO and outcome rules
    errors.py     # Public error categories, codes, and payloads
    audit.py      # Reproducible and runtime audit groups
    envelope.py   # WsEnvelope and discriminated payload variants
    scenario.py   # Scenario local contract, loaders, and validation
    session.py    # Local session envelopes, command payloads, validation errors
    validation.py # Pure DTO relational validation with typed issues
  mapping/
    snapshot.py   # payload_to_domain
    plan.py       # plan_to_dto and plan_to_domain
    audit.py      # audit_record_to_dto and reproducible digest
    errors.py     # MappingError and safe error translation
runner/step.py    # solve_snapshot orchestration and step result mapping
  canonical.py    # Canonical JSON text, bytes, and SHA-256 digests
  schema.py       # Deterministic JSON Schema generation and drift check
```

## Versioning and Compatibility

Every root payload carries an explicit `contract_version` field. Version 1 is
represented by the literal string `"1"`:

- `SimulationPayloadDTO`
- `SchedulePlanDTO`
- `StepResultDTO`
- `ReproducibleAuditDTO`
- `WsEnvelope`

The version is required on input and output. Missing, null, or unknown versions
are rejected at structural validation; an unsupported version maps to the public
error code `unsupported_contract_version`.

All contract DTOs share the same immutable base configuration:

- `extra="forbid"` rejects unknown fields.
- Strict validation rejects wrong JSON types instead of coercing them.
- `allow_inf_nan=False` rejects `NaN`, `Infinity`, and `-Infinity`.
- Stored collections are immutable tuples; JSON encodes them as arrays.
- Models are frozen, including nested DTOs and collections.

Because clients reject unknown fields, adding even an optional field is not
automatically backward-compatible. Version 1 treats every published field as
required and explicit. A change that alters field meaning, requiredness,
constraints, or canonical identity requires a new contract version and an
explicit translation or schema for each supported version; mappers do not
accumulate version-specific compatibility branches. During migration, clients
and servers are responsible for selecting and validating the contract version
they support.

### Null, Absence, and Defaults

Absent, explicit `null`, zero, and a domain default have different meanings:

- Required fields must be present. `null` is accepted only where a field is
  explicitly nullable, and is never a substitute for "unknown".
- `StepResultDTO.plan` and `StepResultDTO.error` are required fields; the
  inapplicable one is explicit `null`.
- `WsEnvelope.correlation_id` is required and is explicit `null` when a message
  has no correlation parent.
- `SimulationPayloadDTO.solver_config` and all solver configuration values are
  required so the transport never invents domain defaults.
- `ParameterDTO.value` values are immutable scalars or nested arrays. `null` is
  accepted only where the domain explicitly represents an unbounded or unset
  value, such as ALNS `no_improvement_limit`; it does not mean "use a default".
- Nested JSON objects in parameter values are not part of the contract and fail
  structural validation.

## Record Shape, Units, and Identifiers

IDs are integers and units are seconds, matching the existing domain models.

- Entity collections are arrays of records with explicit IDs, not JSON objects
  keyed by integer IDs. Mappers rebuild domain dictionaries keyed by integer ID
  and reject duplicate IDs.
- `simulation_id`, error messages, parameter names, and host observation fields
  are non-empty strings.
- Coordinates are finite floats. Demand, capacities, durations, time horizon,
  penalties, costs, and resource bounds are non-negative finite floats.
- Time windows are ordered pairs (`earliest <= latest`); vehicle resource bounds
  are ordered (`resource_min <= resource_max`).
- Route `stops`, `arrival_times`, and `departure_times` are parallel arrays of
  equal length, with times aligned positionally to stops.
- Locked arcs and prior assignments are explicit records:
  `LockedArcDTO(from_node_id, to_node_id)` and
  `PriorAssignmentDTO(stop_id, vehicle_id)`.

## Root Contracts

| Contract | Purpose |
| --- | --- |
| `SimulationPayloadDTO` | Versioned snapshot input: nodes, vehicles, locked arcs, horizon, reassignment weight, prior assignments, solver configuration. |
| `SchedulePlanDTO` | Content-addressed plan with sorted route assignments and deferred customer IDs; excludes metrics and solver diagnostics. |
| `StepResultDTO` | One explicit step outcome with required `plan` and `error` fields. |
| `AuditRecordDTO` | Separate `reproducible` identity and `runtime` observations. |
| `PublicErrorDTO` | Stable public `category`, `code`, and safe `message`. |
| `WsEnvelope` | Message identity, optional correlation, sequence, and a typed payload variant. |

`WsEnvelope.payload` is a discriminated union keyed by `kind`:

- `simulation_payload` -> `SimulationPayloadDTO`
- `schedule_plan` -> `SchedulePlanDTO`
- `step_result` -> `StepResultDTO`
- `audit_record` -> `AuditRecordDTO`
- `public_error` -> `PublicErrorDTO`

Each variant carries one published payload DTO. There is no untyped payload or
open metadata dictionary.

## Validation Ownership

| Concern | Authority |
| --- | --- |
| Types, required fields, bounds, discriminators, non-finite values | DTO validation and exported JSON Schema |
| Self-contained cross-field checks within one message | Server-side DTO validation; documented in schema, not expressible in generated JSON Schema |
| Duplicate IDs, unknown depots, invalid lock endpoints, lock conflicts, dangling prior assignments | Contract DTO relation validator (`validate_payload_relations`) for UI/scenario checks; domain mapping and `validate_instance_relations` remain authoritative for domain objects |
| Capacity, time windows, resources, coverage, locked-arc feasibility | Solver and independent validator |
| Canonical ordering and formatting | Output mappers and the canonical serializer |

Relational routing-instance checks live with the domain structures they
constrain in `routa.schemas.instance`. The contract-owned
`routa.io.contracts.validation.validate_payload_relations` also exposes a pure
DTO-level validator returning typed `PayloadRelationIssue` records (with
dotted paths and no domain imports), which the UI uses for scenario validation
without mapping to domain objects. `payload_to_domain` still maps through the
domain, invokes `validate_instance_relations`, and rejects duplicate record
IDs while rebuilding domain dictionaries.

Server-side DTO checks that are not encoded as JSON Schema constraints include:

- `TimeWindowDTO.earliest <= latest` and
  `VehicleDTO.resource_min <= resource_max`.
- Equal lengths of `RouteDTO.stops`, `arrival_times`, and `departure_times`.
- Unique parameter names in `SolverConfigDTO.algorithm_params`.
- Unique route vehicle IDs and deferred customers, plus `plan_id` consistency
  with canonical plan content in `SchedulePlanDTO`.
- `StepResultDTO` outcome, plan, and error-category consistency.
- `PublicErrorDTO.category` matching the stable code's owning category.
- Unique runtime statistic names in `RuntimeObservationDTO`.

JSON Schema is a structural publication for clients and tooling. Every server
entry point validates the DTO again; client-side validation is only a
convenience.

## Canonical Ordering and Digests

`routa.io.canonical` implements one RFC 8785-style canonical JSON path:

- Object keys are sorted (UTF-16 code-unit order), with no insignificant
  whitespace.
- Numbers are formatted deterministically; non-finite values fail
  canonicalization.
- Set and mapping iteration order never affects output.
- `canonical_digest` returns `sha256:<64 lowercase hex characters>` over UTF-8
  canonical JSON bytes.

Semantic ordering is preserved:

- Route stop order.
- The aligned order of `arrival_times` and `departure_times`.

Unordered collections are sorted only when producing canonical output or a
digest, not as an input validity rule:

| Payload | Canonical ordering |
| --- | --- |
| `SimulationPayloadDTO.nodes` | by node `id` |
| `SimulationPayloadDTO.vehicles` | by vehicle `id` |
| `SimulationPayloadDTO.locked_arcs` | by `(from_node_id, to_node_id)` |
| `SimulationPayloadDTO.prior_assignments` | by `stop_id` |
| `SolverConfigDTO.algorithm_params` | by `name` |
| `SchedulePlanDTO.routes` | by `vehicle_id` |
| `SchedulePlanDTO.deferred_customers` | by ascending customer ID |
| `RuntimeObservationDTO.statistics` | by `name` |

Digest inputs are explicit:

- `input_digest`: canonical digest of the full `SimulationPayloadDTO`.
- `solver_config_digest`: canonical digest of `SolverConfigDTO`.
- `plan_id`: canonical digest of `simulation_id`, sorted route assignments, and
  sorted deferred customer IDs. Solver diagnostics, metrics, feasibility flags,
  and runtime observations are excluded.
- Reproducible audit digest: canonical digest of the `reproducible` audit group
  alone. Changing wall-clock timings, host information, or runtime statistics
  changes the outer audit record but never the plan ID or reproducible audit
  digest.

## Step Outcomes and Public Errors

`StepOutcome` keeps failure modes distinguishable:

| Outcome | Plan | Error category |
| --- | --- | --- |
| `malformed_input` | `null` | `malformed_message` |
| `domain_rejected` | `null` | `domain_rejection` |
| `infeasible` | present | `infeasible_solve` |
| `valid_plan` | present | `null` |
| `internal_error` | `null` | `internal_error` |

Public errors expose only a stable `ErrorCategory`, stable `ErrorCode`, and a
safe human-readable message generated from the code. Raw Pydantic validation
errors, exception strings, input excerpts, and stack traces are never part of
the external contract. Messages may be reworded without changing codes.

`public_error_from_validation_error` maps malformed JSON to `malformed_json`,
present unsupported versions to `unsupported_contract_version`, and other
structural failures to `schema_violation`. Domain relational violations map to
their stable codes (`unknown_depot`, `lock_conflict`, and so on). Internal
mapping or solver failures map to the safe `internal_error` category.

## Snapshot-Solving Vertical Slice

`routa.io.mapping` contains explicit DTO-to-domain and domain-to-DTO mappers
only; domain objects never serialize themselves across the boundary.
Orchestration that calls solvers lives in `routa.runner.step`, so `routa.io`
imports no solver, runner, server, or UI modules.

1. `payload_to_domain(payload)` validates record uniqueness, rebuilds domain
   `RoutingInstance` and `SolverConfig`, runs domain relational validation, and
   returns `DomainSimulation` with `simulation_id`, `contract_version`,
   `input_digest`, and `solver_config_digest` metadata.
2. Solver execution uses the existing `BaseSolver` interface and domain inputs.
3. `plan_to_dto(solution)` maps an already evaluated `RoutingSolution` to a
   `SchedulePlanDTO`. It preserves route/stop/time order, sorts unordered output
   collections, excludes diagnostics, and does not certify feasibility. Values
   without a faithful representation raise `MappingError` rather than emitting a
   partial or defaulted plan.
4. `routa.runner.step.step_result_from_solution(solution)` converts feasibility
   into `valid_plan` or `infeasible` without exposing domain objects.
5. `routa.runner.step.solve_snapshot(payload, solver)` maps, solves, and maps
   back to a public `StepResultDTO`, translating malformed/domain/internal
   failures to safe outcomes; `solve_snapshot_detailed` additionally returns the
   solved domain solution inside `StepExecution` for runner callbacks.
   `plan_to_domain(plan)` reconstructs plan-level domain fields for lossless
   representable round trips.

## JSON Schema Publication

The generated artifact is checked in at `schemas/transport-v1.schema.json` as a
JSON Schema Draft 2020-12 document containing all contract definitions,
including the discriminated `WsEnvelope` payload variants. Pydantic v2 is the
source of truth; the artifact is generated deterministically and is not used
as a runtime validation mechanism.

```bash
# Regenerate the checked-in artifact
make schema
# or
python -m routa.io.schema --output schemas/transport-v1.schema.json

# Verify the checked-in artifact is current
make schema-check
```

`tests/test_io_schema.py` verifies deterministic generation and that the
checked-in file matches regeneration, so CI can enforce drift with either
`make schema-check` or `make test`. Artifact changes must be reviewed alongside
the DTO change that produced them.

## Deferred Event Contracts

Event contracts (Milestone 3 of the transport plan) are not published yet.
The current domain has no operation that applies an event and no owned
simulation state machine, replay semantics, or transport implementation.
Adding `EventDTO` variants now would define wire semantics without backing
domain operations. Until then, `InjectEventPayload.event` is restricted to a
strict typed `EventValue` alias (finite JSON scalars or arrays only), and
`Scenario.events` is restricted to a strict typed `ScenarioEventValue` alias
(finite JSON scalars, arrays, and string-keyed mappings) for reserved local
placeholders. Both reject non-finite numbers and unsupported values. When
event operations exist, event contracts will use the same immutable base,
strict validation, canonicalization, and envelope rules, with a discriminated
union limited to supported event kinds and explicit mapping to domain
operations.

## Published Envelope and Local Session Protocol

The published streamed-message contract remains `WsEnvelope` in
`routa.io.contracts.envelope`, generated into
`schemas/transport-v1.schema.json`. It carries a `contract_version` and a
discriminated typed `payload` variant.

The stateless server in `src/routa/server/` uses a separate server-local
session protocol owned by `routa.io.contracts.session` (with compatibility
re-exports in `routa.server.protocol` and `routa.server.errors`, so UI and
server code share the same typed definitions without UI importing server
code). Its `ClientEnvelope`/`ServerEnvelope` use `schema_version`, explicit
`kind`, and typed command payloads; embedded published DTOs still carry their
own `contract_version: "1"`. This local session schema is not emitted by
`routa.io.schema` and does not modify `schemas/transport-v1.schema.json`. Its
`inject_event` command structurally validates the envelope and typed event
body, then returns an explicit `validation_error` (`unsupported_event`)
without mutating state until domain event operations exist. See
[Stateless Server](serve.md) for details.
