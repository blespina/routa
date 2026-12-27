# Stateless Server (`routa serve`)

The server track in `src/routa/server/` exposes the shared rolling-horizon
runner over a stateless WebSocket endpoint. Its session envelope and command
payload contracts live with the shared contracts in
`routa.io.contracts.session` (re-exported by `routa.server.protocol` and
`routa.server.errors` for compatibility), but they are the server-local
control-plane protocol: the published `WsEnvelope` contract in
`routa.io.contracts.envelope` and `schemas/transport-v1.schema.json` are
unchanged. The session envelope uses `schema_version` as the control-plane
version, while embedded published DTOs carry their own `contract_version: "1"`
data-plane version.

## Running the Server

Install the optional WebSocket dependency and manage the server with the
`serve` command group:

```bash
pip install -e ".[serve]"
routa serve            # prints usage
routa serve start --host 127.0.0.1 --port 8765 --max-size 1048576
routa serve status
routa serve stop
```

`routa serve` without a subcommand prints usage and exits 0. The `start`
subcommand spawns the server as a background process and records the pid
and endpoint in a JSON state file (default: the system temporary
directory, `routa-serve.pid`). `status` reports whether a daemon is
running, and `stop` terminates it. Calling `start` while a daemon is
already running prints the existing pid and port and exits 0 without
spawning a second process.

| Flag | Default | Meaning |
| --- | --- | --- |
| `--host` | `127.0.0.1` | Bind host. |
| `--port` | `8765` | Bind port. |
| `--max-size` | `1048576` | Maximum incoming WebSocket message size in bytes. |

The flags are accepted by `routa serve start`; the background child runs
`python -m routa.server --host ... --port ... --max-size ...`, which runs
the server in the foreground until interrupted.

Startup of the daemon prints
`routa serve started (pid N, port P)`. `routa serve status` prints
`routa serve is running (pid N, port P)` (exit code 0) or
`routa serve is not running` (exit code 1). `routa serve stop` prints
`routa serve stopped (pid N, port P)` (exit code 0) or
`routa serve is not running` on stderr with exit code 1.

The foreground server itself prints nothing to stdout on successful
startup. Startup failures print one concise line to stderr and exit
nonzero. `routa serve start` checks for the optional `websockets` API
before spawning and exits `1` with an `install routa[serve]` error when
it is missing. `KeyboardInterrupt` shuts down gracefully with exit code `0`.

## Session Envelope

Both directions use one strict, frozen `ContractModel` envelope
(`extra="forbid"`, strict types, finite numbers only):

```json
{
  "schema_version": "1",
  "message_id": "msg-...",
  "correlation_id": null,
  "sequence": 0,
  "kind": "schema_handshake",
  "payload": {}
}
```

| Field | Meaning |
| --- | --- |
| `schema_version` | Control-plane literal `"1"`. |
| `message_id` | Non-empty message identifier. |
| `correlation_id` | Triggering client `message_id`, or explicit `null`. |
| `sequence` | Non-negative sender sequence number. Server sequences start at `0` per connection and increase strictly. |
| `kind` | Discriminated command or frame kind. |
| `payload` | Typed payload matching `kind`. |

Server frames always carry a fresh `message_id`. Their `correlation_id` equals
the triggering client `message_id`; streamed step, plan, and audit outputs
correlate to `start_simulation`, and `cancelled` correlates to the accepted
`cancel` command.

### Client Commands

| `kind` | Payload |
| --- | --- |
| `schema_handshake` | Empty object `{}`; envelope `schema_version` must be `"1"`. |
| `start_simulation` | `{"payload": SimulationPayloadDTO, "epochs": [0.0, ...]}`; `epochs` defaults to `[0.0]`, must be non-empty, finite, non-negative, and strictly ascending. |
| `inject_event` | `{"simulation_id": "sim-1", "event_kind": "new_request", "event": {...}}`; event values are finite JSON scalars or arrays only. |
| `cancel` | `{"simulation_id": "sim-1"}`. |

### Server Frames

| `kind` | Payload |
| --- | --- |
| `schema_handshake` | `{"contract_version": "1", "supported_commands": ["start_simulation", "inject_event", "cancel"]}`. |
| `validation_error` | Server-local `ValidationErrorDTO(code, message, path)`. |
| `public_error` | Published `PublicErrorDTO(category, code, message)`. |
| `step_result` | Published `StepResultDTO`. |
| `schedule_plan` | Published `SchedulePlanDTO`. |
| `audit_record` | Published `AuditRecordDTO`. |
| `cancelled` | `{"simulation_id": "sim-1"}`. |
| `completed` | `{"simulation_id": "sim-1"}`. |

## Session Flow

```mermaid
sequenceDiagram
    participant Client
    participant Server
    participant Worker
    Client->>Server: schema_handshake
    Server-->>Client: schema_handshake contract_version "1"
    Client->>Server: start_simulation (payload, epochs)
    Server->>Worker: asyncio.to_thread(rolling-horizon run)
    Server-->>Client: step_result
    Server-->>Client: schedule_plan
    Server-->>Client: audit_record
    Note over Server,Worker: Successful completion of all epochs
    Worker-->>Server: run finished successfully
    Server-->>Client: completed
    Client->>Server: start_simulation (another run)
    Server->>Worker: asyncio.to_thread(rolling-horizon run)
    Client->>Server: cancel (simulation_id)
    Server->>Worker: set cancel_event
    Worker-->>Server: stop at next epoch boundary
    Server-->>Client: cancelled
```

## Validation Failures: Dual Frames

Every validation failure emits **two** frames through the same ordered
outbound queue, sharing the triggering `correlation_id` and using consecutive
`sequence` values:

1. `validation_error` carries the authoritative server-local
   `ServerErrorCode`, a static message, and the first Pydantic error location
   joined with dots as `path` (for example `payload.nodes.1.demand`).
2. `public_error` carries the published `PublicErrorDTO` produced by
   `ValidationErrorDTO.to_public_error()`.

Published-only clients can ignore `validation_error` frames and still receive
a valid `PublicErrorDTO`; full-protocol clients get exact local codes and
field paths. Neither frame includes exception strings, input excerpts, or
stack traces.

| Local `ServerErrorCode` | Published `ErrorCode` |
| --- | --- |
| `malformed_json` | `malformed_json` |
| `schema_violation` | `schema_violation` |
| `internal_error` | `internal_error` |
| `unsupported_schema_version` | `unsupported_contract_version` |
| `handshake_required` | `schema_violation` |
| `unexpected_handshake` | `schema_violation` |
| `unsupported_command` | `schema_violation` |
| `unsupported_event` | `schema_violation` |
| `simulation_already_running` | `schema_violation` |
| `simulation_not_running` | `schema_violation` |
| `simulation_id_mismatch` | `schema_violation` |

### Validation and Handshake Gating

1. Raw text is parsed with `json.loads`; invalid JSON maps to `malformed_json`.
2. A present `schema_version` other than `"1"` maps to
   `unsupported_schema_version` before strict envelope validation.
3. The full envelope is validated strictly; failures map to `schema_violation`
   with the first error path.
4. Commands before the handshake return `handshake_required`; a second
   handshake returns `unexpected_handshake`; an unknown `kind` returns
   `unsupported_command`.
5. A failed initial handshake emits both error frames and then closes the
   connection with WebSocket policy violation code `1008`.

### Command Semantics

- **`start_simulation`** rejects a new run with `simulation_already_running`
  when one is active on the connection. It constructs a `RunSpec` and launches
  an `asyncio.Task` around `asyncio.to_thread(_execute_run, ...)`. The worker
  runs `RollingHorizonRunner(GreedyThenExactSolver()).run(spec, sink)`, the
  same fixed pipeline as `routa sim`.
- **`inject_event`** structurally validates the command and event body, checks
  the active `simulation_id`, and then returns `unsupported_event` (both error
  frames). It performs no state mutation; no event application exists yet.
- **`cancel`** requires an active run with a matching `simulation_id` and sets
  the run's `threading.Event` from the event loop without blocking. The worker
  checks the flag between epochs and emits `cancelled`.

## Execution, Backpressure, and Cancellation

- Each connection owns one in-memory active `RunHandle` with its
  `simulation_id`, `correlation_id`, cancellation event, cancellation flag, and
  bounded `asyncio.Queue`. There are no files or database state.
- `WebSocketSink` implements `ResultSink` and is called from the worker thread.
  It never touches the WebSocket directly; it drops callbacks once the handle
  is cancelled and schedules queue insertions with
  `loop.call_soon_threadsafe`. A full bounded queue drops new frames rather
  than growing without bound.
- One sender coroutine drains the queue and writes canonical JSON frames, so a
  slow client cannot accumulate unbounded memory.
- **Cancellation limitation:** a CPU-bound solve already in progress cannot be
  preempted mid-call by a thread. Cancellation takes effect at the next epoch
  boundary. A `ProcessPoolExecutor` is the documented future upgrade for hard
  preemption.

## Statelessness and Non-Goals

The server is intentionally minimal:

- Per-connection state is in memory only; disconnecting or restarting loses
  it. There is no persistence, replay, or recovery.
- One active simulation per connection; no multi-simulation concurrency.
- `inject_event` is validated but not applied. No `EventDTO` is published and
  `schemas/transport-v1.schema.json` is not regenerated.
- No `WsEnvelope` frames are mixed onto the connection.
- No hard mid-solve preemption.
