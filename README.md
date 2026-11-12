# Central Hub GIS Sync

Central Hub GIS Sync is a QGIS Data Manager plugin for authenticated, versioned
LGU spatial data. It connects QGIS to a Central Hub installation and loads
published parcels, CLUP/zoning, buildings, and hazards without giving desktop
clients direct access to PostGIS or Django models.

## Current implementation

The plugin provides:

- Central Hub login through the versioned `/api/v1/auth/login/` JWT endpoint;
- `/api/v1/capabilities/` compatibility verification;
- authorized dataset catalog and current-revision discovery;
- cursor-paginated GeoJSON loading into in-memory EPSG:4326 QGIS layers;
- in-memory access tokens and no plaintext password persistence; and
- a versioned **draft submission** workflow: pick a loaded Central Hub layer,
  optionally restrict to selected features, add a review note, and submit the
  (reprojected, validated) features to `/api/v1/datasets/<id>/submissions/`.
  The submit controls stay disabled until Central Hub advertises
  `submissions: {mode: "versioned-draft", datasets: [...]}` in its capabilities,
  and every submission is confirmed in a dialog before it leaves QGIS.

### Write contract

Submissions validate in pure Python before any network call: geometry is
required, the dataset's stable identifier (e.g. `building_id`) is required and
must be unique within the batch, numeric fields must be non-negative, and
server-managed lineage fields (`id`, `source_ref`) are stripped so an edited
layer can never overwrite provenance. The plugin posts a draft against a known
base revision and never publishes — publication remains a server/operator
decision.

Central Hub's proposed `/api/v1/` routes are not implemented in the server yet.
Login will therefore succeed against today's server, but capability discovery
will fail clearly until the read-only v1 API is deployed. The plugin does not
fall back to session cookies or pretend browser-only GIS routes support JWT.

## Safety model

- Use the approved LAN HTTPS origin. Plain HTTP is allowed only for loopback
  development (`127.0.0.1`, `localhost`, or `::1`).
- Passwords and JWTs are kept in memory and are never stored in the QGIS project.
- Only the non-secret server URL is saved in QGIS settings.
- Dataset writes must use submissions with a base revision, idempotency key,
  server validation, and explicit publication.
- Local edits are never reported as saved to Central Hub before the server
  returns a committed revision.

## Build and test

```bash
make test-core
make test-qgis
make package
```

`make package` runs the full test gate and creates `dist/gis_sync-0.3.1.zip`
with `gis_sync/` as its top-level plugin directory.

## Install

In QGIS, open **Plugins > Manage and Install Plugins > Install from ZIP**, choose
the generated ZIP, enable **Central Hub GIS Sync**, then open **Plugins > GIS
Sync**. Enter the approved Central Hub HTTPS URL and staff credentials.

For development, copy or symlink `gis_sync/` into the active QGIS profile's
`python/plugins/` directory.

## Compatibility

The plugin imports Qt only through `qgis.PyQt` and targets QGIS 3.0+ while giving
priority to the current QGIS LTR. The HTTP adapter uses
`QgsNetworkAccessManager` so QGIS proxy and TLS configuration is respected.

Only synthetic records belong in this repository. Real parcel, owner, building,
planning, hazard, credential, and token data must remain inside the controlled
LGU environment.
