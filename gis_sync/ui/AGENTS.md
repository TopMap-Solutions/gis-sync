# Native QGIS interface

- Use controls and layouts from `qgis.PyQt`; prefer QGIS theme icons.
- Follow the active QGIS theme. Do not add web-style skins, gradients, cards,
  branded button colors, oversized type, or decorative panels.
- Keep forms compact and top-aligned. Stack full-width actions in the narrow
  dock and verify the minimum width with long names.
- Keep `Log out` in the header and report temporary progress through the QGIS
  message bar.
- Use short labels such as `Load`, `Save`, `Refresh`, and `Start editing`.
- UI handlers must call `core` for decisions and `adapters` for I/O.
- Keep Save disabled unless the selected layer is eligible and the connected
  server advertises writes for its dataset.
- Confirm immediately before every outward write.
