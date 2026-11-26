# QGIS and network adapters

- This is the only layer that performs HTTP or converts between GeoJSON and
  QGIS objects.
- Send requests through `QgsNetworkAccessManager`; never log bearer tokens.
- Keep request paths and response shapes aligned with Central Hub API v1.
- Build valid in-memory layers, retain dataset/source-version properties, and
  use EPSG:4326 at the API boundary.
- Reproject extracted geometry before it reaches draft validation.
- Do not create plaintext interchange files or add a direct database client.
- Cover boundary behavior in `tests/qgis/` with synthetic in-memory data.
