# NiceGUI HMI (`routa ui`)

The UI track in `src/routa/ui/` provides a fixed-viewport, three-zone
NiceGUI cockpit backed by the same strict scenario and transport contracts
as the rest of the engine. The structured form is shown by default; the JSON
editor is available through a sub-tab in the Scenario sidebar. Both modes
share one scenario document, so form edits, JSON edits, load/download, and
simulation starts all observe the same source of truth. Status and
diagnostic detail follow a progressive-disclosure layout: a single header,
a compact KPI strip, a flex hero chart, a control bar, and a collapsed
bottom diagnostics drawer.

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
| `src/routa/ui/form_view.py` | Panel-scoped structured form builders (`build_scenario_panel`, `build_nodes_panel`, `build_vehicles_panel`, `build_events_panel`) with compact 2-column grids and per-card remove confirmations. |
| `src/routa/ui/editor_view.py` | JSON `ui.codemirror` view with line tooltip highlights. |
| `src/routa/ui/ws_client.py` | Stateless WebSocket client for `routa serve`. |
| `src/routa/ui/chart_options.py` | Scenario-derived fixed (x, y) coordinate chart options. |
| `src/routa/ui/page.py` | Fixed-viewport 3-zone cockpit layout, scoped CSS, header/KPI/hero/control bar, collapsed diagnostics drawer, shared document state, validation wiring, and single periodic refresh timer. |

Headless logic is kept separate from NiceGUI widgets so core tests stay fast
and the CLI works even if the `[ui]` extra is not installed.

## 3-Zone Cockpit Layout

The page is a fixed `100dvh` viewport with `overflow: hidden`; only the
sidebar (`aside.routa-sidebar`, 380px wide) and an expanded diagnostics
panel scroll internally. A small scoped stylesheet injected with
`ui.add_head_html` tightens NiceGUI card, tab-panel, and expansion defaults,
supplies fixed-width and 4-column-grid CSS fallbacks, and gives the hero
`ui.echart` `flex: 1; min-height: 0` so the canvas tracks the viewport.
Tailwind `h-screen` and `overflow-hidden` on the root reinforce the same
containment.

| Zone | Contents |
| --- | --- |
| Header (`h-12`, dark `bg-slate-900 text-slate-100`) | `ROUTA` wordmark; WebSocket status badge pairing icon + text + semantic color (`● WS Live` emerald, `▲ WS Error` red, `○ WS Offline` slate); monospace `schema v1`; monospace `run_id`; outlined `color=white` `Load JSON` and `Export` buttons. |
| Sidebar (380px) | `Scenario`, `Nodes`, `Vehicles`, `Events` tabs above `ui.tab_panels(animated=False, keep_alive=True)`. Scenario's Structured Form opens with the `Horizon & Solver` card (`Horizon (s)`, `Step dt (s)`, `Seed`) and nests `Structured Form` / `JSON` sub-tabs, the shared validation badge/issue list, `Validate`, `Format JSON`, `Server URL` input, and `Connect`. Nodes has a `Nodes (n)` header with `Add Node`, then compact field cards; Vehicles has a `Vehicles (n)` header and cards; Events shows `Injected Events (0)` plus locked-arc and prior-assignment cards. |
| Main workspace | 4-card `p-2.5` KPI strip (`Status` plain `RUNNING`/`IDLE`, `Objective`, `Violations`, `Step`), a flex `p-2` hero card containing only the ECharts canvas (no `aspect-square`), and the bottom control bar. The KPI `Objective` value shows a numeric objective exposed by the selected step result or its plan when available (falling back to cached plans when no step results exist); otherwise it shows `—`. The current `StepResultDTO` and `SchedulePlanDTO` contracts define no objective field, so live server frames currently show `—` unless the DTO/client contracts are extended to expose one. `Step` shows `<index> / <max cached index>`. |
| Control bar | `p-3` card with solid primary `Run` (`color=slate-900`, enabled only when the document validates), outlined destructive `Cancel` (`color=negative`, disabled while idle; opens a confirmation dialog while a run is active), an undecorated scrub slider over cached `snapshot.step_results`, and the monospace `t=<n>` readout. Scrub changes select an already-cached step result (or its attached plan) and never request new server frames; when only plans are cached, the slider stays at index 0 and the selected plan follows the follow-latest flag (latest by default). |
| Diagnostics drawer | Collapsed-by-default `ui.expansion("Diagnostics (Audit / StepResultDTO / Logs)", value=False)` at the bottom of the viewport. Its internal `audit.json`, `StepResultDTO`, and `Stream Log` tabs sit on a dark `bg-slate-950 text-slate-100` panel showing pretty-printed contract JSON (`{}` placeholders) and a bounded stream log capped at 200 lines (`(empty)` when no lines exist). |

### Button Hierarchy

- **Primary:** solid `props("unelevated dense color=slate-900")` plus
  `bg-slate-900 text-white` — `Run` only.
- **Secondary:** outlined `props("outline dense size=sm")` (header buttons use
  `outline dense color=white`) — header `Load JSON` / `Export`, sidebar
  `Validate` / `Format JSON` / `Connect`, all `Add ...` actions, and dialog
  `Keep running`.
- **Destructive:** flat negative `props("flat dense color=negative size=sm")`
  with a `delete` or `stop` icon; control-bar `Cancel` uses
  `props("outline dense color=negative")` — per-card `Remove`, `Cancel`, and
  dialog `Cancel run`. Destructive actions that mutate or cancel state
  require a `ui.dialog` confirmation.

### ISA-101, ISO 9241-110, and WCAG Notes

- **Grayscale-first:** slate-100 workspace, slate-50 sidebar, white cards
  with slate-200 borders (`shadow-none`), slate-500 captions, and
  slate-600/slate-800 text carry the layout; saturated color is reserved for
  status and deviations.
- **Never color alone:** the connection and validation badges pair icon +
  text + semantic color (emerald `text-emerald-700 bg-emerald-50
  border-emerald-200`, red `text-red-700 bg-red-50 border-red-200`, slate
  `text-slate-600 bg-slate-100 border-slate-300`).
- **No decorative tab motion:** sidebar, Scenario sub-tab, and diagnostics
  tab panels pass `animated=False`; scoped CSS also disables panel
  transitions.
- **Progressive disclosure (4 levels):** L1 overview header + KPI strip;
  L2 sidebar tab navigation; L3 compact field cards; L4 collapsed
  diagnostics drawer.

## Form / JSON Workflow

- One plain Python `dict` (`UiState.document`) is the single source of truth.
- The **Structured Form** sub-tab in the Scenario sidebar is the default
  view.
- The **JSON** sub-tab shows the document serialized with
  `json.dumps(..., indent=2)` in `ui.codemirror`.
- Form edits update the document through the `form_state` helpers; the JSON
  editor text is re-serialized from the document after load, format, and form
  edits.
- Editing the JSON replaces the document when the text parses to a JSON
  object. On invalid JSON, the editor text is never clobbered; the issue
  panel and editor line tooltips are shown instead.
- The header offers `Load JSON` (`ui.upload`), `Export` (`ui.download` of raw
  scenario JSON bytes to `scenario.json`), and the sidebar offers
  `Format JSON`; all operate on the shared document in either mode.

### Structured Form Sections

The form is partitioned across the four sidebar tabs with compact 2-column
grids; short field labels keep their full contract paths in title tooltips.
Numeric fields never silently coerce strings: empty numeric fields become
`None` so strict validation flags them.

- Horizon & Solver card: `Horizon (s)` (bound to `payload.time_horizon`),
  UI-only `Step dt (s)` (default `60`), and `Seed` (bound to
  `payload.solver_config.random_seed`).
- Scenario: `run_id` (editable), `epochs` (comma-separated text parsed via
  `parse_epochs_text`), and read-only `scenario_version: "1"`.
- Payload: `simulation_id`, `reassignment_weight`, read-only
  `contract_version: "1"`.
- Solver config: `max_iterations`, `time_limit`, `mip_rel_gap`, and
  repeatable `(name, value)` algorithm parameters where the value is a
  JSON-typed expression parsed by `parse_parameter_value_text`.
- Nodes tab: `Nodes (n)` header with `Add Node`; repeatable compact cards
  with `id`, `X`, `Y`, `demand`, `time_window.earliest`,
  `time_window.latest`, `service_time`, `node_kind` (`ui.select(NodeKind)`),
  `deferral_penalty`, `is_mandatory`; each card has a confirmed `Remove`.
- Vehicles tab: `Vehicles (n)` header with `Add vehicle`; repeatable cards
  with `id`, `capacity`, `depot_id`, `max_route_duration`, `resource_min`,
  `resource_max`, `time_cost_rate`, `time_proportional_resource_rate`; each
  card has a confirmed `Remove`.
- Events tab: `Injected Events (0)` heading, repeatable locked-arc
  `(from_node_id, to_node_id)` cards with `ui.select` choices from current
  node IDs, repeatable prior-assignment `(stop_id, vehicle_id)` cards, a note
  pointing connection status to the header WS badge, and the
  `"Event injection not exposed"` placeholder.

## Validation Layers

The shared pipeline (`routa.ui.validation`) runs on form edits (debounced
by 200 ms) and on explicit **Validate**. Document replacements from the
JSON editor, load, or format re-render the structured form panels from the
new shared document.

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

One shared issue panel is shown in both modes; in the Scenario sidebar it
updates the validation status badge and issue list. In JSON mode, issues are
mapped to JSON line tooltips; the affected editor lines are highlighted.
The primary **Run** button is enabled only when the document is valid.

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
| `step_result` | Status KPI text (`RUNNING` while a run is active, otherwise `IDLE`), Objective KPI value from the selected step result, its attached plan, or cached fallback plans when no step results exist, when a numeric objective is exposed (`—` otherwise; current `StepResultDTO`/`SchedulePlanDTO` contracts define no objective field, so live frames currently show `—` unless the DTO/client contracts are extended to expose one), step readout, and selected `StepResultDTO` diagnostics; the hero follows the plan attached to the selected step result, falling back to cached plans when no step results exist (route series clear when the selected plan is absent). |
| `schedule_plan` | Cache a plan for playback; cached plans supply the hero and Objective KPI fallback when no step results exist, without requesting new frames. |
| `audit_record` | Parse `runtime.statistics`, `runtime.wall_clock_seconds`, and `reproducible.input_digest`; show latest record under `audit.json`. |
| `validation_error` + `public_error` | Consecutive paired frames (same `correlation_id`) collapse into one entry showing the local `code` + `path` and the public `category`/`code`; violation count feeds the KPI value (red/bold when non-zero). |
| `cancelled` | Mark cancelled, clear the active simulation so the KPI Status returns to `IDLE`, and re-enable `Run`. |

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
    subgraph Cockpit["3-Zone Cockpit (fixed 100dvh, overflow hidden)"]
        H["Header: ROUTA · WS badge · schema v1 · run_id · Load JSON / Export"]
        subgraph Sidebar["Sidebar 380px (internal scroll)"]
            F["Scenario → Structured Form<br/>Nodes / Vehicles / Events tabs"]
            J["Scenario → JSON<br/>ui.codemirror"]
            F <-->|shared document dict| J
        end
        K["L1 KPI strip:<br/>Status · Objective · Violations · Step"]
        E["L2/L3 Hero: ui.echart<br/>fixed x/y route network"]
        C["Control bar: Run · Cancel · scrub slider · t=<n>"]
        D["L4 Diagnostics drawer (collapsed)<br/>audit.json · StepResultDTO · Stream Log"]
        H --> Sidebar
        Sidebar --> K --> E --> C
        C --> D
    end
    F --> V["validation.py<br/>Scenario + validate_payload_relations"]
    J --> V
    V -->|valid Scenario| W["ws_client.py<br/>handshake → start_simulation / cancel"]
    V --> B["chart_options.py<br/>scenario-derived fixed x/y bounds"]
    W -->|step_result / schedule_plan / audit_record| S["ClientSnapshot cache"]
    S --> T["ui.timer(0.2) refresh"]
    B --> E
    T --> K
    T --> E
    T --> C
    T --> D
```

## Limitations

- The server is stateless: there is no persistence of runs or results.
- Event injection is intentionally not exposed by the HMI client
  (`inject_event` is not sent).
- There is no mid-solve preemption; cancellation is checked between epochs.
- The structured form does not validate while typing; validation runs
  debounced on edits (200 ms) and on explicit **Validate**.
- The scrub slider selects an already-cached step result or its attached
  plan without requesting new frames; when only plans are cached, the
  slider stays at index 0 and the selected plan follows the follow-latest
  flag (latest by default).
- The current `StepResultDTO` and `SchedulePlanDTO` contracts expose no
  objective field, so the Objective KPI displays `—` for live server frames
  unless the DTO/client contracts are extended to expose one.
