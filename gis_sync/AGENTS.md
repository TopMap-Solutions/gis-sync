# gis_sync plugin internals

This is the installable QGIS plugin. Read the repository-root `AGENTS.md` first;
this file adds the rules for the three layers inside `gis_sync/`.

## Layer boundaries (do not cross)

- `core/` — pure Python. No `qgis`, no `Qt`. Protocol validation, URL safety,
  capability negotiation, catalog/feature parsing, and the write (versioned
  draft submission) contract. Everything here is unit-tested without QGIS.
- `adapters/` — the only place that touches QGIS and the network.
  - `api_client.py` sends HTTP through `QgsNetworkAccessManager` so the plugin
    inherits QGIS TLS, proxy, and certificate settings. It never logs tokens.
  - `layer_loader.py` turns GeoJSON into in-memory layers and extracts features
    back out, reprojecting to EPSG:4326. No plaintext temp files.
- `ui/` — dock widget and dialogs only. UI handlers call `core` for every
  decision (URL check, capability gate, payload build) and `adapters` for I/O.
  No business rules live here.

## Read/write contract with Central Hub

- API v1, bearer JWT. Login at `POST /api/v1/auth/login/`.
- Reads: `capabilities`, `datasets`, `datasets/<id>/features/` (paged, EPSG:4326).
- Writes are **versioned draft submissions only**, gated on the server
  advertising `submissions: {mode: "versioned-draft", datasets: [...]}` in its
  capabilities. The plugin posts to `datasets/<id>/submissions/`; it never
  writes to the database and never publishes. Publication stays a server/
  operator decision. See `core/protocol.py` (`submission_datasets`,
  `build_submission`) and the matching rule in the root guide.
- Submissions strip server-managed lineage (`id`, `source_ref`) and require the
  dataset's stable identifier, unique within the batch.

## Native UI and wording

- Build the dock with native widgets and layouts from `qgis.PyQt.QtWidgets`.
- Prefer standard Qt controls and QGIS theme icons. Let QGIS control colors,
  fonts, focus states, disabled states, and platform appearance.
- Do not create web-style QSS themes, colored cards, gradients, custom button
  palettes, oversized headings, slogans, or decorative footers.
- Keep spacing compact and group labels directly with their controls.
- Use `QFormLayout` for short labeled forms and `QVBoxLayout`/`QHBoxLayout` for
  related actions. Avoid nested containers that hold only one label or control.
- Keep fields and actions in task order. Put supporting actions immediately
  before the final action when they prepare or refresh its inputs.
- Stack action buttons as full-width rows in this narrow dock. Separate buttons
  with one consistent native gap; never use a two-column action row.
- Set tab-page layouts to top alignment so spare height stays below the form,
  not between fields, counts, choices, or buttons.
- Use 1.4 times the native Qt height for full-width tab action buttons and 1.4
  times the native vertical spacing before their action group. Keep header
  actions at native size.
- Keep `Log out` in the header and use the QGIS message bar for connection,
  loading, and save results. Do not reserve a permanent status row.
- Verify the layout at the dock minimum width and with long dataset or revision
  names. Nothing may be clipped or force horizontal scrolling.
- Keep visible wording short and plain. Use one clear action per button.
- Avoid jargon in labels and messages. Protocol names may remain in `core` and
  developer documentation, but should not appear in the staff-facing UI.
- Prefer the QGIS message bar for temporary progress and results instead of
  permanent explanatory text inside the dock.
- Add visible guidance only when it prevents a real mistake. Keep it to one
  short sentence.

## Security rules

- Enforce HTTPS except explicit loopback (`is_allowed_server_url`).
- Keep the access token in memory only; clear it on disconnect. Never persist
  the password (only the server URL is remembered via `QSettings`).
- Validate every outbound payload in `core` before it reaches `adapters`.
- Confirm before any outward-facing write (the submit dialog).

## Tests

- Add `core` behavior to `tests/unit/`; it must run without QGIS.
- Add QGIS-boundary behavior to `tests/qgis/` using synthetic in-memory layers
  and the offscreen Qt platform. Run `make test` before packaging.
