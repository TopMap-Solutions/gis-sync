# Architecture

GIS Sync is a small QGIS client for Central Hub. It downloads published data
and, when the server allows it, sends edited data back as the next version.
It never connects directly to PostGIS or Django.

## Data flow

```text
QGIS dock
  -> plugin rules and data checks
  -> QGIS network manager
  -> Central Hub API v1
  -> published data or a newly published version
```

Central Hub remains responsible for sign-in, access rules, final validation,
version numbers, validation, and publication.

## Code layout

```text
gis_sync/
  core/       plain Python rules and data checks; no QGIS or Qt imports
  adapters/   Central Hub requests and conversion between GeoJSON and QGIS
  ui/         the dock, dialogs, and user actions
  plugin.py   QGIS startup and shutdown hooks
```

Keeping these parts separate allows most rules to be tested without starting
QGIS. Only `adapters/` talks to QGIS or the network.

## Sign-in and local data

- The access token is kept in memory.
- The password is cleared after sign-in.
- QGIS settings may store only the non-secret server address.
- A QGIS layer may store the server dataset ID and the version it came from.
- No plain-text temporary GeoJSON files are created.

Requests use `QgsNetworkAccessManager`, which follows the proxy, certificate,
and TLS settings in QGIS.

## Download flow

1. Sign in at `POST /api/v1/auth/login/`.
2. Check `GET /api/v1/capabilities/` to confirm the server is compatible and to
   learn what the account may do.
3. Read the available datasets from `GET /api/v1/datasets/`.
4. Download pages of EPSG:4326 GeoJSON from
   `GET /api/v1/datasets/<id>/features/`.
5. Remove duplicate feature IDs and build an in-memory QGIS layer.
6. Remember the source version so later edits can be based on the correct data.

## Save flow

Saving is available only when Central Hub lists the dataset as writable. The
plugin then:

1. reads all features from the chosen QGIS layer;
2. converts geometry to EPSG:4326;
3. checks required IDs, geometry, duplicate IDs, and numeric values;
4. removes fields managed by the server;
5. asks the user to confirm; and
6. sends the data to `POST /api/v1/datasets/<id>/submissions/`.

Central Hub validates the result and publishes it as N+1. The plugin never
writes directly to the database or performs publication itself.

In the API, this feature is named `versioned-draft`, and the source version is
still carried in the `base_revision` field. Those names are kept in code for
API compatibility; the QGIS interface uses the simpler word **version**.
