# Central Hub GIS Sync

## Purpose

Maintain `gis_sync`, a small QGIS plugin for loading published Central Hub
datasets and, when authorized, saving edits back. A save posts to the
submissions endpoint and the **server** turns it into the dataset's next
published version (N+1), live — there is no review step. The desktop never
connects directly to PostGIS or Django models and never publishes itself.

Supported dataset IDs are `parcels`, `buildings`, `clup`, `hazards`, and
`business_permits`.

## Read the nearest guide

Read this file first, then the closest nested guide before editing:

| Area | Guide |
| --- | --- |
| Installable plugin | `gis_sync/AGENTS.md` |
| Pure protocol rules | `gis_sync/core/AGENTS.md` |
| QGIS/network boundary | `gis_sync/adapters/AGENTS.md` |
| Dock and dialogs | `gis_sync/ui/AGENTS.md` |
| User and developer docs | `docs/AGENTS.md` |

## Global contracts

- Support QGIS 3.0+ and prioritize the current QGIS LTR. Keep Python syntax
  compatible with the oldest supported QGIS runtime.
- Import Qt only through `qgis.PyQt`.
- Use Central Hub API v1 with bearer JWTs. Enforce HTTPS except explicit
  loopback development URLs.
- Reads use `capabilities`, `datasets`, and cursor-paginated dataset features.
- Writes use only `POST /api/v1/datasets/<id>/submissions/`, and only when the
  server advertises `versioned-draft` for that dataset. The plugin never
  publishes or writes to the database.
- Keep tokens and passwords in memory. Persist only the non-secret server URL.
- Use synthetic fixtures and examples; never commit live LGU or credential data.
- Preserve unrelated worktree changes.

## Verification

- Pure behavior belongs in `tests/unit/`; QGIS-boundary behavior belongs in
  `tests/qgis/` with synthetic in-memory layers and offscreen Qt.
- Run `make test` before packaging. `make package` must not create a ZIP while
  tests fail.
- Verify metadata, imports, installation, and the main workflow on the oldest
  practical QGIS version and the current LTR before release.
