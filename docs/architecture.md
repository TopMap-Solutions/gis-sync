# Architecture

GIS Sync is a QGIS client for Central Hub's versioned desktop API. Central Hub
remains authoritative for authentication, authorization, validation, CRS
transformation, revisions, lineage, and publication. The plugin never connects
directly to PostGIS or Django models.

```text
QGIS dock
  -> dataset catalog / edit-session services
  -> Central Hub API adapter (QgsNetworkAccessManager)
  -> JWT /api/v1 endpoints
  -> server selectors and versioned submission services
```

## Package boundaries

```text
gis_sync/
  core/       protocol validation and sync rules; no QGIS or Qt imports
  adapters/   Central Hub HTTP, GeoJSON/QGIS layers, styles and sync state
  ui/         connection, catalog, revision, validation and submission views
  plugin.py   thin QGIS lifecycle only
```

The access token is held in memory. The password is cleared after login. QGIS
settings may retain only the non-secret server URL; projects may retain only
server, dataset, and revision metadata. Network calls use
`QgsNetworkAccessManager` so QGIS proxy and TLS configuration is honored.

## Read workflow

1. Log in through `/api/auth/login/`.
2. verify `/api/v1/capabilities/` and supported API major version;
3. discover authorized datasets and current revisions;
4. read cursor-paginated EPSG:4326 GeoJSON;
5. deduplicate stable feature IDs and create QGIS layers without plaintext temp
   files; and
6. record the loaded revision as the base for any later edit session.

## Write workflow

Writes are versioned submissions, never direct CRUD. A submission carries an
explicit CRS, stable IDs, base revision, client version, and durable idempotency
key. The server creates a draft, validates it, reports feature/field errors, and
publishes only after an authorized explicit action. A stale base revision keeps
local edits and requires refresh/rebase; it never overwrites newer data.

The initial rebuilt client implements authentication, compatibility, catalog,
pagination, and layer loading. Submission UI remains guarded until Central Hub's
target `/api/v1/submissions/` contract is deployed.
