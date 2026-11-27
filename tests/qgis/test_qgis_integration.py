"""Offscreen integration tests for the GIS Sync QGIS boundary."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.PyQt.QtWidgets import QMainWindow, QMessageBox, QTabWidget
from qgis.core import (
    QgsApplication,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsWkbTypes,
)
from qgis.gui import QgsMessageBar

from gis_sync.adapters.layer_loader import (
    collect_features,
    create_empty_dataset_layer,
    load_feature_collection,
)
from gis_sync.plugin import GisSyncPlugin
from gis_sync.ui.sync_dock import GisSyncDock


QGIS_APP = None


def setUpModule():
    global QGIS_APP
    QGIS_APP = QgsApplication([], True)
    QGIS_APP.initQgis()


def tearDownModule():
    QgsProject.instance().clear()
    QGIS_APP.exitQgis()


class FakeIface(object):
    def __init__(self):
        self.window = QMainWindow()
        self.bar = QgsMessageBar()
        self.menu_actions = []
        self.toolbar_actions = []
        self.docks = []

    def mainWindow(self):
        return self.window

    def messageBar(self):
        return self.bar

    def addPluginToMenu(self, _menu, action):
        self.menu_actions.append(action)

    def removePluginMenu(self, _menu, action):
        if action in self.menu_actions:
            self.menu_actions.remove(action)

    def addToolBarIcon(self, action):
        self.toolbar_actions.append(action)

    def removeToolBarIcon(self, action):
        if action in self.toolbar_actions:
            self.toolbar_actions.remove(action)

    def addDockWidget(self, _area, dock):
        self.docks.append(dock)

    def removeDockWidget(self, dock):
        if dock in self.docks:
            self.docks.remove(dock)


class LayerLoaderTest(unittest.TestCase):
    def tearDown(self):
        QgsProject.instance().clear()

    def test_geojson_loads_with_fields_geometry_and_crs(self):
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "id": "building-1",
                "properties": {"building_id": "B-001", "height_m": 4.5},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[125.0, 7.0], [125.0, 7.1], [125.1, 7.1],
                                     [125.1, 7.0], [125.0, 7.0]]],
                },
            }],
        }
        layer = load_feature_collection("Central Hub Buildings", collection)
        self.assertTrue(layer.isValid())
        self.assertEqual("EPSG:4326", layer.crs().authid())
        self.assertEqual(1, layer.featureCount())
        feature = next(layer.getFeatures())
        self.assertEqual("B-001", feature["building_id"])
        self.assertFalse(feature.geometry().isEmpty())

    def test_empty_parcel_layer_has_upload_columns_and_form_aliases(self):
        layer = create_empty_dataset_layer("parcels")
        self.assertTrue(layer.isSpatial())
        self.assertEqual(QgsWkbTypes.PolygonGeometry, layer.geometryType())
        self.assertEqual(0, layer.featureCount())
        names = [field.name() for field in layer.fields()]
        self.assertEqual("parcel_id", names[0])
        self.assertIn("owner_name", names)
        self.assertIn("area_sqm", names)
        parcel_index = layer.fields().indexFromName("parcel_id")
        self.assertEqual("Parcel ID *", layer.attributeAlias(parcel_index))
        self.assertEqual("parcels", layer.customProperty("gis-sync/dataset"))


class FeatureExtractionTest(unittest.TestCase):
    def tearDown(self):
        QgsProject.instance().clear()

    def test_collect_features_reprojects_to_wgs84_and_round_trips(self):
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "id": "b1",
                "properties": {"building_id": "B-001", "owner_name": "LGU",
                               "barangay_name": "Brgy", "height_m": 9.0,
                               "year": 2026},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[125.0, 7.0], [125.0, 7.001], [125.001, 7.001],
                                     [125.001, 7.0], [125.0, 7.0]]],
                },
            }],
        }
        layer = load_feature_collection("Central Hub Buildings", collection)
        features = collect_features(layer)
        self.assertEqual(1, len(features))
        self.assertEqual("Polygon", features[0]["geometry"]["type"])
        self.assertEqual("B-001", features[0]["properties"]["building_id"])
        # Values round-trip for the submission protocol (validated separately).
        from gis_sync.core.protocol import build_submission
        payload = build_submission("buildings", "buildings:current", features)
        self.assertEqual(1, len(payload["features"]["features"]))


class PluginLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.iface = FakeIface()

    def test_dock_is_gis_sync_not_treasury(self):
        dock = GisSyncDock(self.iface)
        self.assertEqual("Central Hub GIS Sync", dock.windowTitle())
        tabs = dock.findChild(QTabWidget, "workspaceTabs")
        self.assertEqual(4, tabs.count())
        self.assertEqual(
            ["Download", "Save", "Create New", "Boundaries"],
            [tabs.tabText(index) for index in range(tabs.count())],
        )
        self.assertTrue(tabs.isHidden())
        self.assertFalse(dock.login_section.isHidden())
        self.assertFalse(dock.google_button.isEnabled())
        self.assertFalse(dock.load_button.isEnabled())
        self.assertFalse(dock.submit_button.isEnabled())
        self.assertEqual("Log out", dock.disconnect_button.text())
        # Progress is reported through the QGIS message bar, not a status widget.
        self.assertFalse(hasattr(dock, "status_label"))
        self.assertEqual("Upload", dock.submit_button.text())
        # Refresh is a single header icon, not per-tab buttons.
        self.assertFalse(hasattr(dock, "refresh_layers_button"))
        self.assertFalse(hasattr(dock, "reload_catalog_button"))
        self.assertFalse(dock.header_refresh_button.isEnabled())
        self.assertFalse(hasattr(dock, "changed_count_label"))
        self.assertFalse(hasattr(dock, "new_count_label"))
        self.assertEqual("", dock.styleSheet())
        dock._show_lgu_name("Municipality of Example")
        self.assertEqual(
            "CENTRAL HUB GIS SYNC · Municipality of Example",
            dock.product_label.text(),
        )
        dock._show_lgu_name(None)
        self.assertEqual("CENTRAL HUB GIS SYNC", dock.product_label.text())
        dock.cleanup()
        dock.deleteLater()

    def test_server_url_lives_behind_a_settings_toggle(self):
        from gis_sync.core.protocol import DEFAULT_SERVER_URL

        dock = GisSyncDock(self.iface)
        # Default sign-in view: username/password shown, server tucked away.
        self.assertFalse(dock.settings_button.isChecked())
        self.assertTrue(dock.server_field.isHidden())
        self.assertTrue(dock.default_button.isHidden())
        self.assertFalse(dock.username_field.isHidden())
        self.assertFalse(dock.connect_button.isHidden())
        self.assertEqual("Sign in", dock.login_section.title())

        # Gear flips to the settings view: server + Default reset, no sign-in.
        dock.settings_button.setChecked(True)
        self.assertFalse(dock.server_field.isHidden())
        self.assertFalse(dock.default_button.isHidden())
        self.assertTrue(dock.username_field.isHidden())
        self.assertTrue(dock.connect_button.isHidden())
        self.assertEqual("Server settings", dock.login_section.title())

        # Default restores the baked-in server URL.
        dock.server_edit.setText("http://changed.example:9000/")
        dock._reset_settings_to_default()
        self.assertEqual(DEFAULT_SERVER_URL, dock.server_edit.text())

        # Toggling the gear off returns to the sign-in view.
        dock.settings_button.setChecked(False)
        self.assertTrue(dock.server_field.isHidden())
        self.assertFalse(dock.username_field.isHidden())
        self.assertEqual("Sign in", dock.login_section.title())
        dock.cleanup()
        dock.deleteLater()

    def test_submit_button_gated_by_capability(self):
        dock = GisSyncDock(self.iface)
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature", "id": "b1",
                "properties": {"building_id": "B-1", "owner_name": "LGU",
                               "barangay_name": "Brgy", "height_m": 1.0},
                "geometry": {"type": "Polygon",
                             "coordinates": [[[125, 7], [125, 7.01], [125.01, 7.01],
                                              [125, 7]]]},
            }],
        }
        layer = load_feature_collection("Central Hub · BUILDINGS · current", collection)
        layer.setCustomProperty("gis-sync/dataset", "buildings")
        # Without capability the submit stays disabled even with a layer present.
        dock._populate_submit_layers()
        self.assertFalse(dock.submit_button.isEnabled())
        # Simulate a connected, write-capable server.
        dock.client = object()
        dock.writable_datasets = {"buildings"}
        dock._refresh_submit_state()
        self.assertTrue(dock.submit_button.isEnabled())
        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_save_sends_the_create_new_year_to_the_server(self):
        dock = GisSyncDock(self.iface)
        dock.create_dataset_combo.setCurrentIndex(
            dock.create_dataset_combo.findData("business_permits")
        )
        dock.year_spin.setValue(2027)
        dock.create_entry_layer()
        layer = QgsProject.instance().mapLayer(dock.active_layer_id)
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(125.005, 7.005)))
        feature.setAttribute("account_number", "BP-2027-001")
        feature.setAttribute("registered_name", "Synthetic Trading")
        feature.setAttribute("barangay_name", "Synthetic Barangay")
        feature.setAttribute("address_line", "1 Synthetic Street")
        layer.dataProvider().addFeatures([feature])

        captured = {}

        class _FakeClient:
            def submit_draft(self, dataset, payload):
                captured["dataset"] = dataset
                captured["payload"] = payload
                return {"draft_id": "D-1", "status": "accepted", "accepted": 1}

        dock.client = _FakeClient()
        dock.writable_datasets = {"business_permits"}
        dock._populate_submit_layers()
        dock.submit_layer_combo.setCurrentIndex(
            dock.submit_layer_combo.findData(layer.id())
        )
        original_question = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        try:
            dock.submit_draft()
        finally:
            QMessageBox.question = original_question

        self.assertEqual("business_permits", captured.get("dataset"))
        self.assertEqual(2027, captured["payload"]["year"])
        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def _loaded_building_layer(self, revision="buildings:2026:1"):
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature", "id": "b1",
                "properties": {"building_id": "B-1", "owner_name": "LGU",
                               "barangay_name": "Brgy", "height_m": 1.0,
                               "year": 2026},
                "geometry": {"type": "Polygon",
                             "coordinates": [[[125, 7], [125, 7.01], [125.01, 7.01],
                                              [125, 7]]]},
            }],
        }
        layer = load_feature_collection(
            "Central Hub · BUILDINGS · " + revision, collection
        )
        layer.setCustomProperty("gis-sync/dataset", "buildings")
        layer.setCustomProperty("gis-sync/revision", revision)
        return layer

    def test_unchanged_layer_is_not_resaved(self):
        dock = GisSyncDock(self.iface)
        layer = self._loaded_building_layer()
        dock._store_baseline_fingerprint(layer, "buildings")
        self.assertTrue(layer.customProperty("gis-sync/fingerprint"))

        calls = []

        class _FakeClient:
            def submit_draft(self, dataset, payload):
                calls.append(payload)
                return {"draft_id": "D-1", "status": "accepted", "accepted": 1}

        dock.client = _FakeClient()
        dock.writable_datasets = {"buildings"}
        dock._populate_submit_layers()
        dock.submit_layer_combo.setCurrentIndex(
            dock.submit_layer_combo.findData(layer.id())
        )
        original_question = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        try:
            dock.submit_draft()  # nothing edited since load
        finally:
            QMessageBox.question = original_question
        self.assertEqual([], calls)  # no upload (nothing changed)
        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_save_renames_layer_to_the_new_version(self):
        dock = GisSyncDock(self.iface)
        layer = self._loaded_building_layer("buildings:2026:1")

        class _FakeClient:
            def submit_draft(self, dataset, payload):
                return {"draft_id": "D-1", "status": "accepted", "accepted": 1,
                        "year": 2026, "version": 2}

        dock.client = _FakeClient()
        dock.writable_datasets = {"buildings"}
        dock._populate_submit_layers()
        dock.submit_layer_combo.setCurrentIndex(
            dock.submit_layer_combo.findData(layer.id())
        )
        original_question = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        try:
            dock.submit_draft()
        finally:
            QMessageBox.question = original_question
        self.assertEqual("buildings:2026:2", layer.customProperty("gis-sync/revision"))
        self.assertEqual(
            "Central Hub · BUILDINGS · buildings:2026:2", layer.name()
        )
        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_buildings_save_sends_only_the_diff(self):
        dock = GisSyncDock(self.iface)

        def building(bid, x):
            return {
                "type": "Feature", "id": bid,
                "properties": {"building_id": bid, "owner_name": "LGU",
                               "barangay_name": "Brgy", "height_m": 1.0,
                               "levels": 1, "year": 2026},
                "geometry": {"type": "Polygon", "coordinates": [[
                    [x, 7], [x, 7.01], [x + 0.01, 7.01], [x + 0.01, 7], [x, 7],
                ]]},
            }

        collection = {"type": "FeatureCollection",
                      "features": [building("B-1", 125.0), building("B-2", 125.1)]}
        layer = load_feature_collection(
            "Central Hub · BUILDINGS · buildings:2023:1", collection,
            dataset="buildings",
        )
        layer.setCustomProperty("gis-sync/dataset", "buildings")
        layer.setCustomProperty("gis-sync/revision", "buildings:2023:1")
        dock.active_layer_id = layer.id()
        dock.start_editing()  # captures the baseline id map

        fids = {f["building_id"]: f.id() for f in layer.getFeatures()}
        id_idx = layer.fields().indexOf("building_id")
        # Update B-1's barangay, delete B-2, add B-3.
        layer.changeAttributeValue(fids["B-1"], layer.fields().indexOf("owner_name"), "New Owner")
        layer.deleteFeature(fids["B-2"])
        new_feature = QgsFeature(layer.fields())
        new_feature.setGeometry(QgsGeometry.fromPolygonXY([[
            QgsPointXY(125.2, 7), QgsPointXY(125.2, 7.01),
            QgsPointXY(125.21, 7.01), QgsPointXY(125.2, 7),
        ]]))
        new_feature.setAttribute("building_id", "B-3")
        new_feature.setAttribute("owner_name", "LGU")
        new_feature.setAttribute("barangay_name", "Brgy")
        new_feature.setAttribute("height_m", 1.0)
        new_feature.setAttribute("levels", 1)
        new_feature.setAttribute("year", 2026)
        layer.addFeature(new_feature)

        captured = {}

        class _FakeClient:
            def submit_draft(self, dataset, payload):
                captured["payload"] = payload
                return {"draft_id": "D-1", "status": "accepted", "accepted": 3,
                        "year": 2023, "version": 2}

        dock.client = _FakeClient()
        dock.writable_datasets = {"buildings"}
        dock._populate_submit_layers()
        dock.submit_layer_combo.setCurrentIndex(
            dock.submit_layer_combo.findData(layer.id())
        )
        original_question = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        try:
            dock.submit_draft()
        finally:
            QMessageBox.question = original_question

        diff = captured["payload"]["diff"]
        self.assertEqual(["B-3"], [f["properties"]["building_id"] for f in diff["added"]])
        self.assertEqual(["B-1"], [f["properties"]["building_id"] for f in diff["updated"]])
        self.assertEqual(["B-2"], diff["deleted"])
        self.assertEqual("buildings:2023:1", captured["payload"]["base_revision"])
        # Edits were folded into the layer and it re-pointed to the new version.
        self.assertEqual(
            "buildings:2023:2", layer.customProperty("gis-sync/revision")
        )
        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_busy_bar_is_indeterminate_and_toggles_with_requests(self):
        dock = GisSyncDock(self.iface)
        # Cycling (indeterminate) and hidden until a request runs.
        self.assertEqual(0, dock.busy_bar.minimum())
        self.assertEqual(0, dock.busy_bar.maximum())
        self.assertTrue(dock.busy_bar.isHidden())
        dock._begin_busy("Loading…")
        self.assertFalse(dock.busy_bar.isHidden())
        dock._end_busy()
        self.assertTrue(dock.busy_bar.isHidden())
        dock.cleanup()
        dock.deleteLater()

    def test_load_boundaries_hides_busy_bar_when_done(self):
        dock = GisSyncDock(self.iface)

        class _FakeClient:
            def boundaries(self):
                return {"type": "FeatureCollection", "features": []}

        dock.client = _FakeClient()
        dock.boundaries_available = True
        dock.load_boundaries()
        # The busy bar is hidden again once the request finishes.
        self.assertTrue(dock.busy_bar.isHidden())
        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_load_boundaries_adds_read_only_violet_overlay(self):
        dock = GisSyncDock(self.iface)
        boundary_collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature", "id": "brgy-1",
                "properties": {"barangay_name": "Synthetic Barangay",
                               "barangay_code": "PH-001"},
                "geometry": {"type": "Polygon",
                             "coordinates": [[[125, 7], [125, 7.02], [125.02, 7.02],
                                              [125, 7]]]},
            }],
        }

        class _FakeClient:
            def boundaries(self):
                return boundary_collection

        dock.client = _FakeClient()
        dock.boundaries_available = True
        dock.boundaries_color = "#534AB7"
        dock.boundaries_button.setEnabled(True)
        dock.load_boundaries()

        overlay = next(
            layer for layer in QgsProject.instance().mapLayers().values()
            if layer.customProperty("gis-sync/boundary")
        )
        self.assertTrue(overlay.readOnly())
        self.assertEqual(1, overlay.featureCount())
        symbol = overlay.renderer().symbol()
        # Outline/stroke uses the violet Central Hub boundary color.
        self.assertEqual("#534ab7", symbol.symbolLayer(0).strokeColor().name())
        self.assertTrue(overlay.labelsEnabled())
        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_download_plan_picker_shows_for_land_use_and_zoning(self):
        dock = GisSyncDock(self.iface)
        dock.catalog = [
            {"id": "clup", "name": "Land Use & Zoning", "current_revision": "clup:2025:1"},
            {"id": "buildings", "name": "Buildings", "current_revision": None},
        ]
        dock.zoning_plan_types = [
            ("flup", "Forest Land Use Plan"),
            ("clup", "Comprehensive Land Use Plan"),
            ("zoning", "Zoning Ordinance"),
        ]
        dock._populate_catalog()
        # clup selected first -> plan picker visible with the three plans.
        dock.dataset_combo.setCurrentIndex(dock.dataset_combo.findData("clup"))
        self.assertFalse(dock.download_plan_field.isHidden())
        self.assertEqual(3, dock.download_plan_combo.count())
        self.assertEqual(
            {"flup", "clup", "zoning"},
            {dock.download_plan_combo.itemData(i) for i in range(3)},
        )
        self.assertIn(dock._download_plan_type(), ("flup", "clup", "zoning"))
        # A non-zoning dataset hides the picker.
        dock.dataset_combo.setCurrentIndex(dock.dataset_combo.findData("buildings"))
        self.assertTrue(dock.download_plan_field.isHidden())
        self.assertIsNone(dock._download_plan_type())
        dock.cleanup()
        dock.deleteLater()

    def test_create_tab_barangay_picker_follows_mode(self):
        dock = GisSyncDock(self.iface)
        dock.create_dataset_combo.setCurrentIndex(
            dock.create_dataset_combo.findData("parcels")
        )
        # Barangay mode with choices: the picker shows and is filled.
        dock.parcel_drawing_mode = "barangay"
        dock.parcel_barangays = ["Alpha", "Beta"]
        dock._refresh_create_barangay()
        self.assertFalse(dock.create_barangay_field.isHidden())
        self.assertEqual(2, dock.create_barangay_combo.count())
        # City mode hides it (only year/version then).
        dock.parcel_drawing_mode = "city"
        dock._refresh_create_barangay()
        self.assertTrue(dock.create_barangay_field.isHidden())
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_download_tab_barangay_picker_follows_mode(self):
        dock = GisSyncDock(self.iface)
        dock.catalog = [{"id": "parcels", "name": "Parcels", "current_revision": "parcels:2025:1"}]
        dock.parcel_barangays = ["Alpha", "Beta"]
        # Barangay mode: the Download barangay picker shows and is filled.
        dock.parcel_drawing_mode = "barangay"
        dock._populate_catalog()
        self.assertFalse(dock.download_barangay_field.isHidden())
        self.assertEqual(2, dock.download_barangay_combo.count())
        self.assertEqual("Alpha", dock._download_barangay())
        # City mode hides it.
        dock.parcel_drawing_mode = "city"
        dock._refresh_download_barangay("parcels")
        self.assertTrue(dock.download_barangay_field.isHidden())
        self.assertIsNone(dock._download_barangay())
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_download_shows_no_data_and_blocks_load_for_empty_barangay(self):
        dock = GisSyncDock(self.iface)
        dock.catalog = [{"id": "parcels", "name": "Parcels", "current_revision": "parcels:2025:1"}]
        dock.parcel_barangays = ["Alpha"]
        dock.parcel_drawing_mode = "barangay"

        class _EmptyClient:
            def versions(self, dataset, barangay=None):
                return {"versions": []}  # barangay has no data

        dock.client = _EmptyClient()
        dock._populate_catalog()
        self.assertFalse(dock._download_has_data)
        self.assertEqual("No data", dock.revision_combo.currentText())
        self.assertFalse(dock.load_button.isEnabled())
        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_create_barangay_layer_defaults_and_stores_barangay(self):
        dock = GisSyncDock(self.iface)
        dock.create_dataset_combo.setCurrentIndex(
            dock.create_dataset_combo.findData("parcels")
        )
        dock.parcel_drawing_mode = "barangay"
        dock.parcel_barangays = ["Alpha", "Beta"]
        dock._refresh_create_barangay()
        dock.create_barangay_combo.setCurrentIndex(
            dock.create_barangay_combo.findData("Beta")
        )
        dock.create_entry_layer()
        layer = QgsProject.instance().mapLayer(dock.active_layer_id)
        self.assertEqual("Beta", layer.customProperty("gis-sync/barangay"))
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_create_tab_builds_editable_parcel_workspace(self):
        dock = GisSyncDock(self.iface)
        dock.create_parcel_layer()
        layer = QgsProject.instance().mapLayer(dock.active_layer_id)
        self.assertIsNotNone(layer)
        self.assertTrue(layer.isEditable())
        self.assertEqual("parcels", layer.customProperty("gis-sync/dataset"))
        self.assertTrue(dock.add_parcel_button.isEnabled())
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_create_tab_supports_every_central_hub_dataset_and_year(self):
        dock = GisSyncDock(self.iface)
        for dataset in ("parcels", "buildings", "clup", "hazards", "business_permits"):
            dock.create_dataset_combo.setCurrentIndex(
                dock.create_dataset_combo.findData(dataset)
            )
            dock.year_spin.setValue(2030)
            dock.create_entry_layer()
            layer = QgsProject.instance().mapLayer(dock.active_layer_id)
            self.assertEqual(dataset, layer.customProperty("gis-sync/dataset"))
            self.assertEqual(2030, layer.customProperty("gis-sync/year"))
            field_names = [field.name() for field in layer.fields()]
            if dataset == "business_permits":
                self.assertIn("account_number", field_names)
                self.assertEqual(QgsWkbTypes.PointGeometry, layer.geometryType())
            else:
                self.assertIn("year", field_names)
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_loaded_layer_can_enter_qgis_edit_mode(self):
        dock = GisSyncDock(self.iface)
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {"building_id": "B-EDIT"},
                "geometry": {"type": "Point", "coordinates": [125.0, 7.0]},
            }],
        }
        layer = load_feature_collection("Editable Central Hub layer", collection)
        dock.active_layer_id = layer.id()
        dock.edit_button.setEnabled(True)
        dock.start_editing()
        self.assertTrue(layer.isEditable())
        self.assertFalse(dock.edit_button.isEnabled())
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_plugin_registers_opens_and_unloads(self):
        plugin = GisSyncPlugin(self.iface)
        plugin.initGui()
        self.assertEqual("GIS Sync", self.iface.menu_actions[0].text())
        plugin.show_dock()
        self.assertEqual(1, len(self.iface.docks))
        plugin.unload()
        self.assertEqual([], self.iface.menu_actions)
        self.assertEqual([], self.iface.toolbar_actions)
        self.assertEqual([], self.iface.docks)


if __name__ == "__main__":
    unittest.main()
