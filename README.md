# Central Hub GIS Sync

Central Hub GIS Sync is a QGIS plugin for LGU mapping work. Staff can download
published data from Central Hub, edit it in QGIS, create new layers, and send
changes back as the next published version.

The plugin supports parcels, buildings, CLUP and zoning, hazards, and business
permit locations. QGIS never connects directly to the Central Hub database.
Central Hub checks who may view or save each dataset.

## What staff can do

After signing in, the dock has four tabs:

- **Download** — choose a dataset and published version, then load it into QGIS.
- **Save** — choose an edited Central Hub layer and publish its next version.
- **Create New** — prepare an empty layer for new records, then draw features
  with the normal QGIS editing tools.
- **Boundaries** — add the selected LGU's barangay boundaries as a read-only
  reference layer.

For authorized accounts, Central Hub validates a save and immediately publishes
it as the dataset's next version.

Some Central Hub installations allow downloads only. In that case, **Save**
stays unavailable. The server decides which datasets each account may view or
change.

## Install

1. Build the ZIP with `make package`, or obtain the ZIP from your administrator.
2. In QGIS, open **Plugins > Manage and Install Plugins > Install from ZIP**.
3. Choose `dist/gis_sync-0.5.0.zip` and enable **Central Hub GIS Sync**.
4. Open **Plugins > GIS Sync**.
5. Enter the approved Central Hub HTTPS address and your staff credentials.

Restart QGIS after replacing an installed development build so QGIS loads the
new plugin files.

## Basic workflow

### Download and edit existing data

1. Sign in.
2. Open **Download**.
3. Choose the dataset and version.
4. Select **Load**.
5. Select **Start editing** and make changes with QGIS.
6. Open **Save**, choose the layer, and select **Save**.
7. Review the confirmation before sending the changes.

### Create new data

1. Open **Create New**.
2. Choose the dataset type and year.
3. Create the empty layer.
4. Add features and complete the QGIS form.
5. Open **Save**, review the confirmation, and publish the next version.

The forms include the fields needed by each dataset. For example, parcel data
can include the parcel ID, PIN, tax declaration number, title number, owner or
administrator, barangay, land use, property class, area, assessed value, and
remarks.

## Safety and privacy

- Use an approved HTTPS Central Hub address. Plain HTTP works only for local
  development on `localhost`, `127.0.0.1`, or `::1`.
- Passwords and sign-in tokens stay in memory. They are not saved in the QGIS
  project or QGIS settings.
- Only the non-secret server address is remembered.
- The plugin checks data before sending it and asks for confirmation first.
- Central Hub validates the save and publishes the next version immediately.
- Use synthetic records in this repository. Keep real LGU, owner, parcel,
  permit, credential, and token data in the controlled LGU environment.

## Build and test

Requirements:

- QGIS 3.0 or newer, preferably the current QGIS LTR;
- Python and PyQGIS supplied by QGIS; and
- Qt through `qgis.PyQt`.

Run:

```bash
make test-core
make test-qgis
make package
```

`make package` runs all tests before creating `dist/gis_sync-0.5.0.zip`. The ZIP
contains `gis_sync/` as its top-level plugin folder.

For local development, copy or link `gis_sync/` into the active QGIS profile's
`python/plugins/` directory.

## Central Hub connection

The plugin uses Central Hub API v1 over HTTPS. Network requests go through
QGIS, so the plugin follows the proxy, certificate, and TLS settings already
configured in QGIS.

The API provides sign-in, the available dataset list, published features, and—
for authorized accounts—saving changes as new published versions. See
[User interface](docs/ui.md), [Architecture](docs/architecture.md), and
[Implementation status](docs/implementation-plan.md) for details.

## Release check

Before sharing a build:

1. Run `make test`.
2. Test sign-in and downloading against an isolated Central Hub installation.
3. Test on the current QGIS LTR and the oldest practical supported QGIS version.
4. Run `make package`.
5. Install the generated ZIP and repeat the sign-in, download, edit, and save
   checks with synthetic data.

Google sign-in is not available because Central Hub has not yet defined a safe
desktop sign-in flow. Username and password sign-in remains the supported
method.
