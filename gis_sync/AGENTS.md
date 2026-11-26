# Installable QGIS plugin

Read the repository-root `AGENTS.md` first, then the nearest layer guide.

## Boundaries

- `core/` is pure Python and owns protocol decisions and payload validation.
- `adapters/` is the only layer that imports QGIS for network or layer I/O.
- `ui/` owns widgets and handlers; it delegates rules to `core` and I/O to
  `adapters`.
- `plugin.py` stays limited to QGIS lifecycle, menu, toolbar, and dock wiring.

Do not add Django, PostGIS clients, a basemap dependency, system PyQt, or another
network service without an explicit scope change.

## Shared plugin rules

- Use `QgsNetworkAccessManager` so QGIS controls TLS, certificates, and proxies.
- Create in-memory EPSG:4326 layers; do not write plaintext temporary GeoJSON.
- Reproject geometry to EPSG:4326 before saving.
- Keep the access token in memory and clear it on logout.
- Validate every outbound draft in `core`, remove server-managed lineage, and
  confirm before sending it.
- Keep staff-facing wording short; protocol terms may remain in code and
  developer documentation.

## Release boundary

`metadata.txt`, package version, ZIP name, README installation steps, and tested
behavior must agree before release.
