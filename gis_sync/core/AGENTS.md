# Core protocol layer

This directory must remain importable without QGIS or Qt.

- Own URL safety, capability validation, catalog/page normalization, dataset
  schemas, stable identifiers, and draft payload construction.
- Accept only the five dataset IDs defined by the root guide.
- Treat server capabilities as authoritative. Missing or mismatched submission
  advertising means read-only behavior.
- Require geometry and a unique stable identifier per feature batch; reject
  invalid numeric values and strip `id`/`source_ref` lineage.
- Keep API field names such as `base_revision` and `versioned-draft` unchanged.
- Add behavior coverage in `tests/unit/`; tests must run without QGIS.
