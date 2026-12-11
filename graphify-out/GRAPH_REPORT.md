# Graph Report - gis-sync  (2026-12-11)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 314 nodes · 709 edges · 15 communities (3 shown, 12 thin omitted)
- Extraction: 90% EXTRACTED · 10% INFERRED · 0% AMBIGUOUS · INFERRED: 72 edges (avg confidence: 0.86)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `daf3969c`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- SubmissionProtocolTest
- GisSyncDock
- sync_dock.py
- .connect_server
- normalize_catalog
- FakeIface
- GisSyncPlugin
- identity_field

## God Nodes (most connected - your core abstractions)
1. `GisSyncDock` - 84 edges
2. `SubmissionProtocolTest` - 38 edges
3. `PluginLifecycleTest` - 24 edges
4. `build_submission()` - 23 edges
5. `CentralHubClient` - 16 edges
6. `load_feature_collection()` - 16 edges
7. `ProtocolError` - 14 edges
8. `_building_feature()` - 14 edges
9. `FakeIface` - 12 edges
10. `GisSyncPlugin` - 12 edges

## Surprising Connections (you probably didn't know these)
- `ProtocolTest` --uses--> `ProtocolError`  [INFERRED]
  tests/unit/test_protocol.py → gis_sync/core/protocol.py
- `PluginLifecycleTest` --uses--> `GisSyncPlugin`  [INFERRED]
  tests/qgis/test_qgis_integration.py → gis_sync/plugin.py
- `SubmissionProtocolTest` --uses--> `ProtocolError`  [INFERRED]
  tests/unit/test_protocol.py → gis_sync/core/protocol.py
- `PluginLifecycleTest` --uses--> `GisSyncDock`  [INFERRED]
  tests/qgis/test_qgis_integration.py → gis_sync/ui/sync_dock.py
- `GisSyncDock` --uses--> `ProtocolError`  [INFERRED]
  gis_sync/ui/sync_dock.py → gis_sync/core/protocol.py

## Import Cycles
- None detected.

## Communities (15 total, 12 thin omitted)

### Community 0 - "SubmissionProtocolTest"
Cohesion: 0.06
Nodes (20): boundaries_capability(), build_diff_submission(), build_submission(), _clean_properties(), diff_change_count(), feature_page(), features_fingerprint(), merge_feature_pages() (+12 more)

### Community 2 - "sync_dock.py"
Cohesion: 0.06
Nodes (18): baseline_identity_map(), collect_features(), collect_layer_diff(), _configure_data_entry(), create_empty_dataset_layer(), _feature_geojson(), _field_type(), _is_null() (+10 more)

### Community 5 - "normalize_catalog"
Cohesion: 0.18
Nodes (4): is_allowed_server_url(), normalize_catalog(), validate_capabilities(), ProtocolTest

## Knowledge Gaps
- **12 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `GisSyncDock` connect `GisSyncDock` to `SubmissionProtocolTest`, `sync_dock.py`, `.submit_draft`, `.connect_server`, `GisSyncPlugin`, `identity_field`?**
  _High betweenness centrality (0.447) - this node is a cross-community bridge._
- **Are the 5 inferred relationships involving `GisSyncDock` (e.g. with `GisSyncPlugin` and `ApiError`) actually correct?**
  _`GisSyncDock` has 5 INFERRED edges - model-reasoned connections that need verification._
- **Should `SubmissionProtocolTest` be split into smaller, more focused modules?**
  _Cohesion score 0.06025039123630673 - nodes in this community are weakly interconnected._
- **Why does `build_submission()` connect `SubmissionProtocolTest` to `sync_dock.py`, `.submit_draft`?**
  _High betweenness centrality (0.084) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `PluginLifecycleTest` (e.g. with `GisSyncPlugin` and `GisSyncDock`) actually correct?**
  _`PluginLifecycleTest` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Should `GisSyncDock` be split into smaller, more focused modules?**
  _Cohesion score 0.05674044265593561 - nodes in this community are weakly interconnected._
- **Why does `ProtocolError` connect `SubmissionProtocolTest` to `GisSyncDock`, `sync_dock.py`, `normalize_catalog`?**
  _High betweenness centrality (0.077) - this node is a cross-community bridge._