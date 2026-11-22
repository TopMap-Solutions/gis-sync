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
- upload-ready digitizing workspaces for parcels, buildings, CLUP/zoning, and
  hazards, each with dataset-specific columns, a required data year, readable
  labels, required/unique constraints, choices, and numeric controls;
- a login-first portal followed by dedicated **Download**, **Upload**, and
  **Create / Entry** tabs;
- in-memory access tokens and no plaintext password persistence; and
- a capability-gated versioned **draft submission** workflow: pick a loaded Central Hub layer,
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

Parcel drafts use `parcel_id` as the stable identifier and include ready
columns for PIN, ARP/tax declaration number, title number, owner/administrator,
barangay, land use, property classification, area, assessed value, and remarks.
In the dock, use **New parcel layer**, then **Add parcel** to digitize a polygon
and complete the QGIS data-entry form before creating a versioned draft. The
same Create / Entry tab also prepares buildings, CLUP/zoning, and hazards with
their own stable identifiers and data-year field.

Central Hub currently implements the JWT-authenticated read surface at
`/api/v1/`: login, capabilities, dataset catalog, and paginated GeoJSON feature
reads. Its capabilities response currently advertises `supports_submissions:
false`, so this plugin loads published datasets but keeps all submission controls
disabled. If Central Hub later advertises the `versioned-draft` contract, the
same controls become available without bypassing server-side review. The plugin
does not fall back to session cookies or treat browser-only GIS routes as JWT
APIs.

## Safety model

- Use the approved LAN HTTPS origin. Plain HTTP is allowed only for loopback
  development (`127.0.0.1`, `localhost`, or `::1`).
- Passwords and JWTs are kept in memory and are never stored in the QGIS project.
- Only the non-secret server URL is saved in QGIS settings.
- Dataset writes must use capability-advertised draft submissions with a base
  revision and server validation; publication remains an operator decision.
- Local edits are never reported as saved to Central Hub before the server
  returns a committed revision.

## Build and test

```bash
make test-core
make test-qgis
make package
```

`make package` runs the full test gate and creates `dist/gis_sync-0.4.0.zip`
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

## Production readiness checklist

1. Serve Central Hub only from an approved HTTPS origin with a valid certificate.
2. Configure API v1 JWT login, short-lived access tokens, role claims, rate
   limiting, audit logs, and capability-advertised dataset permissions.
3. Advertise parcel uploads only as
   `submissions: {mode: "versioned-draft", datasets: ["parcels"]}` and validate
   the same parcel columns server-side. Keep publication operator-controlled.
4. Test the plugin against the oldest supported QGIS release and the current
   QGIS LTR, then run `make test` before `make package`.
5. Pilot with synthetic records, verify draft review/rollback, then train LGU
   staff on Download → Create / Entry → Upload.

Google sign-in is intentionally unavailable until Central Hub defines and
advertises a desktop-safe OAuth authorization-code flow with PKCE, a loopback or
custom-URI callback, and a server-side code-to-JWT exchange. The plugin must not
accept browser cookies, persist Google tokens, or guess an OAuth endpoint. Once
that server contract exists, the disabled **Continue with Google** control can
be connected without weakening the existing bearer-JWT boundary.
