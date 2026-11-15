# User interface specification

The plugin starts with one focused login card. After successful authentication,
the dataset and version workflow appears in the same scrollable **Central Hub
GIS Sync** dock while keeping the QGIS map visible. Its white TopMap Solutions
theme follows a numbered workflow; each step can be expanded or collapsed
independently.

```text
+--------------------------------------+
| [TopMap mark] TopMap Solutions       |
|                CENTRAL HUB GIS SYNC  |
|                                      |
| 01  LOG IN                        v  |
|     Server / username / password     |
|     [Disconnect] [Connect]           |
|                                      |
| Connected as gis-user (GIS)          |
|                                      |
| 02  DATASETS                      v  |
|     Dataset / published revision     |
|     [Load dataset into QGIS]         |
|     [Start editing loaded layer]     |
|                                      |
| 03  SUBMIT EDITS                  >  |
+--------------------------------------+
```

Action icons come from Qt's standard theme-aware icon set, so the plugin does
not download assets or introduce a third-party icon dependency. The branded
header reuses the plugin's local TopMap SVG.

Connection rejects non-HTTPS origins, never persists the password or token, and
shows compatibility failures plainly. The dataset list is server-authoritative
and contains only resources available to the current user. Parcels, buildings,
CLUP by published year/revision, and hazards load as separate named layers.

The current Central Hub response advertises read-only QGIS access, so the dock
explains that dataset loading is available and keeps submission disabled.
Submission becomes available only if a future server advertises
`submissions: {mode: "versioned-draft", datasets: [...]}` for the selected
dataset. Every outward write requires confirmation, and the UI never labels a
local edit as saved remotely.

Loading creates an EPSG:4326 QGIS memory layer. **Start editing loaded layer**
places that layer into normal QGIS edit mode; staff can then use QGIS geometry
and attribute tools. **Create new draft version** remains disabled on the current
read-only server and is enabled only by the versioned-draft capability above.
