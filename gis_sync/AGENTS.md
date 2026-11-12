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
