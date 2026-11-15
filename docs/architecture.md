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
  -> server selectors for published datasets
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

1. Log in through `/api/v1/auth/login/`;
2. verify `/api/v1/capabilities/`, bearer-JWT authentication, and the supported
   API major version;
3. discover authorized datasets and current revisions;
4. read cursor-paginated EPSG:4326 GeoJSON;
5. deduplicate stable feature IDs and create QGIS layers without plaintext temp
   files; and
6. record the loaded revision as the base for any later edit session.

## Write workflow

The installed Central Hub v1 integration is currently read-only and advertises
`supports_submissions: false`. The plugin therefore disables submission controls
while still allowing authenticated catalog discovery and dataset loading.

The plugin contains a guarded client for the planned versioned-draft workflow at
`POST /api/v1/datasets/<id>/submissions/`. It can be enabled only by a future
capabilities document containing
`submissions: {mode: "versioned-draft", datasets: [...]}`. Draft payloads carry
stable IDs and a base revision, are validated before transport, and never publish
or write directly to the database. The current server does not expose that write
endpoint, so no write request is made.
