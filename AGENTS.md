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
  - `GET /api/v1/capabilities/` — API version, auth mode, dataset + write flags.
  - `GET /api/v1/datasets/` — catalog with per-dataset current revision.
  - `GET /api/v1/datasets/<id>/features/` — cursor-paginated GeoJSON (EPSG:4326).
- Writes: `POST /api/v1/datasets/<id>/submissions/` — **versioned draft only**,
  gated on the server advertising
  `submissions: {mode: "versioned-draft", datasets: [...]}` in capabilities.
  The plugin never writes to the database and never publishes. Publication is a
  server/operator decision.

Dataset ids are exactly `buildings`, `parcels`, `clup`, `hazards`.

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
- Any of the four datasets loads as an EPSG:4326 layer and zooms/renders.
- Edited/new features validate client-side and submit as a versioned draft when
  the server advertises the write workflow; the submit UI stays disabled and
  explains why when it does not.
- Tokens stay in memory, passwords are never persisted, and no plaintext temp
  files are written.
- `make test` passes and README installation steps have been verified.
