# Central Hub GIS Sync

## Goal

Build and maintain a small QGIS plugin (`gis_sync`) that connects QGIS to a
Central Hub installation so LGU staff can **load** the published, versioned
spatial datasets and **submit edits back as versioned drafts** — without giving
the desktop any direct access to PostGIS or Django models.

The four datasets are **buildings, parcels, CLUP, and hazards**. The plugin
discovers them from the server, loads the current (or a named) revision as
in-memory EPSG:4326 layers, and can stage edited/new features as a draft
revision for server-side review and publication.

## Supported environment

- QGIS 3.0 or newer, with priority given to the current QGIS LTR.
- Python and PyQGIS supplied by QGIS.
- PyQt5 through `qgis.PyQt`; do not import a system PyQt installation.
- Central Hub API v1 over HTTPS (loopback HTTP allowed for local development),
  bearer-JWT authentication.

Keep syntax compatible with the Python bundled with the oldest supported QGIS
release. Do not add Django, PostGIS clients, a basemap dependency, or other
network services to the plugin unless the user explicitly expands the scope.

## Server contract (Central Hub API v1)

- Auth: `POST /api/v1/auth/login/` returns `access` (JWT) + role claims.
- Reads (integration surface):
  - `GET /api/v1/capabilities/` — API version, LGU name, auth mode, dataset +
    write flags.
  - `GET /api/v1/datasets/` — catalog with per-dataset current revision.
  - `GET /api/v1/datasets/<id>/features/` — cursor-paginated GeoJSON (EPSG:4326).
- Writes: `POST /api/v1/datasets/<id>/submissions/` — **versioned draft only**,
  gated on the server advertising
  `submissions: {mode: "versioned-draft", datasets: [...]}` in capabilities.
  The plugin never writes to the database and never publishes. Publication is a
  server/operator decision.

Dataset ids are exactly `buildings`, `parcels`, `clup`, `hazards`, and
`business_permits`.

## Architecture rules

Three layers inside `gis_sync/` (see [`gis_sync/AGENTS.md`](gis_sync/AGENTS.md)):

- `core/` — pure Python, no `qgis`/`Qt`. URL safety, capability negotiation,
  catalog/feature parsing, and the draft-submission contract. Unit-tested
  without QGIS.
- `adapters/` — the only code that touches QGIS and the network. HTTP goes
  through `QgsNetworkAccessManager` (inherits QGIS TLS/proxy). No plaintext temp
  files; geometry is reprojected to EPSG:4326 before submission.
- `ui/` — dock widget and dialogs. UI handlers call `core` for every decision
  and `adapters` for I/O; no business rules live here.
- Keep the plugin entry point (`plugin.py`) thin.

## UI rules

- Use native QGIS and Qt controls from `qgis.PyQt`.
- Use QGIS theme icons through `QgsApplication.getThemeIcon` when available.
- Follow the active QGIS theme. Do not add web-style QSS skins, cards,
  gradients, branded button colors, oversized type, or decorative panels.
- Keep layouts compact. Group each label with its control and keep related
  actions together.
- Use Qt layout managers for placement. Prefer `QFormLayout` for labeled fields
  and standard box layouts for action rows; do not position controls manually.
- Put account actions such as `Log out` in the header. Do not create a separate
  status row when the QGIS message bar can report progress.
- Place the main action immediately after its inputs. Keep secondary actions
  beside it or directly below it, using consistent native spacing.
- In a narrow dock, stack full-width action buttons vertically. Do not place two
  long actions in columns.
- Pin each tab's content to the top. Use spacing only between field groups and
  action groups; do not let layouts distribute empty height between controls.
- Size main tab actions to about 1.4 times the native Qt button height. Keep the
  gap before an action group at about 1.4 times the native vertical spacing.
- Check the dock at its minimum supported width. Controls must not clip,
  overflow, or create horizontal scrolling.
- Use short, plain labels such as `Save`, `Refresh`, `Log out`, and `Selected`.
- Avoid user-facing protocol terms such as capability, payload, submission,
  lineage, advertised workflow, and versioned draft.
- Do not add helper paragraphs, slogans, repeated instructions, or status text
  when a short label, tooltip, or QGIS message-bar notice is enough.
- Keep required confirmation and error messages short and specific.
- Do not remove security checks merely to simplify the wording.

## Security rules

- Enforce HTTPS except explicit loopback (`is_allowed_server_url`).
- Keep the access token in memory only; clear it on disconnect. Never persist
  the password — only the non-secret server URL is saved via `QSettings`.
- Validate every outbound payload in `core` before it reaches `adapters`.
- Strip server-managed lineage fields (`id`, `source_ref`) from submissions and
  require each dataset's stable identifier, unique within the batch.
- Confirm before any outward-facing write.
- Use only synthetic records in fixtures and docs. Never commit live owner,
  parcel, permit, token, or credential data.

## Development workflow

- Preserve unrelated user changes in the working tree.
- Add/update `core` behavior tests in `tests/unit/` — they must run without QGIS.
- Put QGIS-boundary tests in `tests/qgis/` using synthetic in-memory layers and
  the offscreen Qt platform.
- Run `make test` (the full gate: core + PyQGIS) before packaging.
  `make test-core` and `make test-qgis` run the suites individually.
- Do not create a release ZIP when any test is failing. `make package` runs the
  gate, then zips `gis_sync/`.
- Verify metadata and imports on the oldest practical supported QGIS version and
  smoke-test on the current QGIS LTR before release.

## Definition of done

- The plugin installs from the ZIP or a local plugin folder.
- Login, capability verification, and dataset discovery work against a v1 server.
- Any supported dataset loads as an EPSG:4326 layer and zooms/renders.
- Edited/new features validate client-side and submit as a versioned draft when
  the server advertises the write workflow; the submit UI stays disabled and
  explains why when it does not.
- Tokens stay in memory, passwords are never persisted, and no plaintext temp
  files are written.
- `make test` passes and README installation steps have been verified.
