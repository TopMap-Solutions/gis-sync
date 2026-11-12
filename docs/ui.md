# User interface specification

The plugin uses one narrow **Central Hub GIS Sync** dock while keeping the QGIS
map visible.

```text
+----------------------------------+
| Central Hub GIS Sync             |
| Server   [https://...]           |
| Username [...........]           |
| Password [...........]           |
| [Connect] [Disconnect]           |
| Connected as gis-user (GIS)      |
| Dataset  [Parcels          v]    |
| Revision [Current · ...     v]   |
| [Load dataset into QGIS]         |
| [Submit local edits]             |
+----------------------------------+
```

Connection rejects non-HTTPS origins, never persists the password or token, and
shows compatibility failures plainly. The dataset list is server-authoritative
and contains only resources available to the current user. Parcels, buildings,
CLUP by published year/revision, and hazards load as separate named layers.

Submission controls are enabled only when the server advertises the supported
draft/validate/publish workflow and the user's server-side permissions allow the
action. The UI must distinguish local changes, uploaded drafts, validated drafts,
and published revisions. It must never label a local edit as saved remotely.
