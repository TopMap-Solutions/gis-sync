# Implementation and release status

## Available now

- Installable QGIS plugin with a dock, menu item, and toolbar action.
- Secure HTTPS connections, with plain HTTP allowed only for local development.
- Central Hub username and password sign-in. Credentials and tokens stay in
  memory.
- Dataset discovery based on the signed-in account.
- Downloading paged EPSG:4326 GeoJSON for parcels, buildings, CLUP/zoning,
  hazards, and business permit locations.
- In-memory QGIS layers that remember their dataset and source version.
- Ready-to-edit empty layers for creating new records.
- Capability-gated saving as immediately published Central Hub versions.

Central Hub API v1 advertises writable datasets for authorized accounts and
accepts `versioned-draft` submissions. Accounts without write permission receive
an empty writable-dataset list, so the plugin keeps **Save** unavailable.

## Required for a production rollout

- Deploy the Central Hub submission models, route, permissions, and versioning
  process together.
- Confirm that capabilities list only datasets the signed-in account may change.
- Keep server coverage for access rules, bad data, version creation, and atomic
  publication.
- Smoke-test that QGIS converts geometry to EPSG:4326 and sends nothing without
  confirmation.

The API calls this workflow `versioned-draft`. That technical name remains in
the code and server response, while the QGIS interface uses **Save** and
**version**.

## Release checklist

1. Run `make test` and require both the plain Python and QGIS tests to pass.
2. Test sign-in and downloading against an isolated Central Hub API v1 server.
3. Test on the current QGIS LTR and the oldest practical supported QGIS version.
4. Run `make package`; it reruns the tests before creating the ZIP.
5. Install `dist/gis_sync-0.5.0.zip` through QGIS.
6. Repeat sign-in, download, edit, create, and save checks with synthetic data.
