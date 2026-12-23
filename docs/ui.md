# NiceGUI HMI (`routa ui`)

The UI track in `src/routa/ui/` provides a NiceGUI human-machine interface
backed by the same strict scenario and transport contracts as the rest of
the engine. The structured form is shown by default; the JSON editor is
available through a mode toggle. Both modes share one scenario document, so
form edits, JSON edits, load/download, and simulation starts all observe the
same source of truth.

## Running the UI

Install the optional UI dependencies and start the HMI:

```bash
pip install -e ".[ui]"
routa ui
```

| Flag | Default | Meaning |
| --- | --- | --- |
| `--host` | `127.0.0.1` | Bind host. |
| `--port` | `8080` | Bind port. |
| `--server-url` | `ws://127.0.0.1:8765` | WebSocket server URL. |
| `--no-browser` | off | Do not open a browser. |

The UI requires NiceGUI 4.1+ (Python 3.11+). Without the `[ui]` extra the
`routa ui` command prints a concise error and exits `1`.

## Module Layout

| File | Responsibility |
| --- | --- |
| `src/routa/ui/sample_scenario.py` | Default scenario document. |
| `src/routa/ui/validation.py` | Strict validation pipeline with dotted paths and JSON line mapping. |
| `src/routa/ui/form_state.py` | Headless document helpers (get/set field, add/remove record, epoch and parameter parsing). |
| `src/routa/ui/form_view.py` | Structured Form widgets built from the scenario dict. |
| `src/routa/ui/editor_view.py` | JSON `ui.codemirror` view with line tooltip highlights. |
| `src/routa/ui/ws_client.py` | Stateless WebSocket client for `routa serve`. |
| `src/routa/ui/chart_options.py` | Scenario-derived fixed (x, y) coordinate chart options. |
| `src/routa/ui/page.py` | Mode toggle, shared state, validation pipeline, status bar, chart, cleanup. |

Headless logic is kept separate from NiceGUI widgets so core tests stay fast
and the CLI works even if the `[ui]` extra is not installed.

## Form / JSON Workflow

- One plain Python `dict` (`UiState.document`) is the single source of truth.
- The **Structured Form** tab is the default mode.
- The **JSON** tab shows the document serialized with
  `json.dumps(..., indent=2)` in `ui.codemirror`.
- Form edits update the document through the `form_state` helpers; the JSON
  editor text is re-serialized from the document after load, format, and form
  edits.
- Editing the JSON replaces the document when the text parses to a JSON
  object. On invalid JSON, the editor text is never clobbered; the issue
  panel and editor line tooltips are shown instead.
- The toolbar offers Load (`ui.upload`), Download (`ui.download`), and
  Format JSON; all operate on the shared document in either mode.

### Structured Form Sections

- Scenario: `run_id` (editable), `epochs` (comma-separated text parsed via
  `parse_epochs_text`), read-only `scenario_version: "1"`; `events` and
  `events_file` are reserved placeholders.
- Payload: `simulation_id`, `time_horizon`, `reassignment_weight`, read-only
  `contract_version: "1"`.
- Nodes: repeatable row cards with `id`, `x`, `y`, `demand`,
  `time_window.earliest`, `time_window.latest`, `service_time`, `node_kind`
  (`ui.select(NodeKind)`), `deferral_penalty`, `is_mandatory`; Add / Remove
  row.
- Vehicles: repeatable rows with `id`, `capacity`, `depot_id`,
  `max_route_duration`, `resource_min`, `resource_max`, `time_cost_rate`,
  `time_proportional_resource_rate`.
- Locked arcs: repeatable `(from_node_id, to_node_id)` rows with `ui.select`
  choices from the current node IDs.
- Prior assignments: repeatable `(stop_id, vehicle_id)` rows.
- Solver config: `max_iterations`, `time_limit`, `random_seed`,
  `mip_rel_gap`, and repeatable `(name, value)` where the value is a
  JSON-typed expression parsed by `parse_parameter_value_text`.

Numeric form fields never silently coerce strings: empty numeric fields
become `None` so strict validation flags them.

## Validation Layers

The shared pipeline (`routa.ui.validation`) runs on form edits (debounced)
and on explicit **Validate**:

1. Structural validation: `json.loads` (JSON mode) or
   `Scenario.model_validate` / `parse_scenario` (form mode) with strict
   Pydantic contracts (`extra="forbid"`, strict types).
2. Relational checks: the contract-owned
   `validate_payload_relations(scenario.payload)` rejects duplicate entity
   IDs, unknown or non-depot vehicle references, invalid lock endpoints, lock
   conflicts, and dangling prior assignments without importing domain models.

`routa.ui` modules depend only on `routa.io.contracts` and `routa.ui.*` (plus
standard-library and NiceGUI/WebSocket dependencies), so the HMI remains
decoupled from server, simulation, runner, solver, and domain implementation
modules.

Issues are reported with dotted paths (for example
`payload.nodes.1.time_window.latest`) and, for malformed JSON text, with
JSON line and column numbers. The result is a frozen
`ScenarioValidationResult(valid, scenario, issues)`.

One shared issue panel is shown in both modes. In JSON mode, issues are
mapped to JSON line tooltips; the affected editor lines are highlighted.
The **Start** button is enabled only when the document is valid.

## WebSocket Client

`src/routa/ui/ws_client.py` adds a stateless client for `routa serve`:

1. Connect with `websockets.asyncio.client.connect` (default
   `ws://127.0.0.1:8765`, editable via the UI input).
2. Send a `schema_handshake` command; the awaited response must declare
   `contract_version == "1"` and its `supported_commands` are recorded.
3. `start_simulation` sends the scenario payload and epochs; the client
   stores `active_simulation_id` and blocks concurrent starts.
4. `cancel` sends a `CancelPayload` for the active simulation id.

Frame dispatch (one receiver task in the NiceGUI event loop):

| Server `kind` | UI effect |
| --- | --- |
| `step_result` | Outcome badge (`valid_plan`, `infeasible`, `domain_rejected`, `internal_error`, `malformed_input`) and `error.message`/`code`. |
| `schedule_plan` | Update the chart routes plus deferred highlights; show `plan_id`. |
| `audit_record` | Parse `runtime.statistics`, `runtime.wall_clock_seconds`, and `reproducible.input_digest`. |
| `validation_error` + `public_error` | Consecutive paired frames (same `correlation_id`) collapse into one entry showing the local `code` + `path` and the public `category`/`code`. |
| `cancelled` | Mark cancelled and re-enable Start. |

Malformed or non-conforming inbound frames produce a safe connection error
without crashing the receiver. On disconnect the WebSocket is closed, the
receiver task is cancelled, and run state is reset (no auto-reconnect).

Client envelopes are built by `ClientEnvelopeFactory`, mirroring the server
factory but emitting `ClientEnvelope`: monotonic `sequence` starting at
`0`, UUID `message_id`, and `correlation_id` tracking.

## Fixed (x, y) Coordinate Visualization

`src/routa/ui/chart_options.py` builds ECharts options over a fixed
Cartesian frame derived once from the scenario nodes:

- `span = max(x_span, y_span) * 1.1`, centered, so x and y share one
  equal-unit square span; explicit `xAxis.min/max` and `yAxis.min/max`
  with `type: "value"`, `scale: true`, and names `x`/`y`. No `geo`/`map`
  and no `dataZoom`.
- One `line` per route in `plan.routes` sorted by `vehicle_id`; data is
  `[[x, y], ...]` in `route.stops` order, with aligned
  `arrival_times`/`departure_times` attached for tooltips; direction is
  shown with `symbol: ["none", "arrow"]`.
- One `scatter` series per node kind (`DEPOT`, `CUSTOMER`, `STATION`)
  with node ids as labels; deferred customers get a distinct series.
- Locked arcs render as dashed segments.
- On non-`valid_plan` outcomes, route series are cleared while node scatter
  remains.

## Module Diagram

```mermaid
flowchart LR
    F[Structured Form default] -->|shared document dict| J[JSON ui.codemirror]
    J -->|valid JSON sync| F
    F --> V[validation.py<br/>Scenario + validate_payload_relations]
    J --> V
    V -->|valid Scenario| C[ws_client.py<br/>handshake → start_simulation / cancel]
    V --> B[chart_options.py<br/>scenario-derived fixed x/y bounds]
    C -->|step_result / schedule_plan / audit_record| S[State snapshot]
    S --> T[ui.timer refresh]
    B --> E[ui.echart]
    T --> E
```

## Limitations

- The server is stateless: there is no persistence of runs or results.
- Event injection is intentionally not exposed by the HMI client
  (`inject_event` is not sent).
- There is no mid-solve preemption; cancellation is checked between epochs.
- The structured form does not validate while typing; validation runs
  debounced on edits and on explicit **Validate**.
