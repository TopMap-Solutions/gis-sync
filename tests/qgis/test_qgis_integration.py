"""Offscreen integration tests for the GIS Sync QGIS boundary."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.PyQt.QtWidgets import QMainWindow, QTabWidget
from qgis.core import QgsApplication, QgsProject, QgsWkbTypes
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
        self.assertEqual(3, tabs.count())
        self.assertEqual(
            ["Download", "Save", "Create / Entry"],
            [tabs.tabText(index) for index in range(tabs.count())],
        )
        self.assertTrue(tabs.isHidden())
        self.assertFalse(dock.login_section.isHidden())
        self.assertFalse(dock.google_button.isEnabled())
        self.assertFalse(dock.load_button.isEnabled())
        self.assertFalse(dock.submit_button.isEnabled())
        self.assertEqual("Log out", dock.disconnect_button.text())
        self.assertTrue(dock.status_label.isHidden())
        self.assertEqual("Save to Central Hub", dock.submit_button.text())
        self.assertEqual("Refresh", dock.refresh_layers_button.text())
        self.assertEqual("Changed: 0", dock.changed_count_label.text())
        self.assertEqual("New: 0", dock.new_count_label.text())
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
