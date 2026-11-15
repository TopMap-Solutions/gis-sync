# Implementation and release status

## Available now

- Installable QGIS plugin shell with dock, menu, and toolbar action.
- HTTPS-only Central Hub origins, with loopback HTTP for local development.
- JWT login through `POST /api/v1/auth/login/` with credentials and tokens kept
  in memory.
- Capability negotiation and server-authoritative dataset discovery.
- Cursor-paginated EPSG:4326 GeoJSON loading for parcels, CLUP, buildings, and
  hazards through `QgsNetworkAccessManager`.
- In-memory QGIS layers with loaded dataset and revision metadata.
- Capability-gated draft-submission client code. The current server is read-only,
  so the UI keeps this workflow disabled.

## Required before enabling writes

- Central Hub must implement `POST /api/v1/datasets/<id>/submissions/`.
- Its capabilities response must advertise
  `submissions: {mode: "versioned-draft", datasets: [...]}`.
- Server contract tests must cover authorization, validation, version allocation,
  review state, conflict handling, and publication separation.
- QGIS smoke testing must confirm that edited/new geometries are reprojected to
  EPSG:4326 and submitted only after user confirmation.

## Release checklist

1. Run `make test` and require both core and offscreen QGIS suites to pass.
2. Smoke-test login and loading against an isolated Central Hub v1 installation.
3. Verify installation on the current QGIS LTR and the oldest practical supported
   QGIS version.
4. Run `make package`; it reruns the test gate before creating the ZIP.
5. Install `dist/gis_sync-0.4.0.zip` through QGIS and repeat the basic connection
   and dataset-loading check.

