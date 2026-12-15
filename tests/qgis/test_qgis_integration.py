"""Offscreen integration tests for the GIS Sync QGIS boundary."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QListView,
    QMainWindow,
    QMessageBox,
    QTableWidgetItem,
    QTabWidget,
)
from qgis.core import (
    QgsApplication,
    QgsFeature,
    QgsFieldConstraints,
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
from gis_sync.core.protocol import field_options
from gis_sync.ui.sync_dock import GisSyncDock
from gis_sync.ui.sync_dock import classification_field as dock_classification_field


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
        self.assertIn("area_auto_sqm", names)
        self.assertIn("area_declared", names)
        self.assertIn("assessed_value", names)
        parcel_index = layer.fields().indexFromName("parcel_id")
        auto_area = layer.fields().indexFromName("area_auto_sqm")
        year_index = layer.fields().indexFromName("year")
        self.assertEqual("Parcel ID", layer.attributeAlias(parcel_index))
        self.assertTrue(layer.editFormConfig().readOnly(auto_area))
        self.assertTrue(layer.editFormConfig().readOnly(year_index))
        self.assertIn("transform($geometry", layer.defaultValueDefinition(auto_area).expression())
        self.assertEqual("parcels", layer.customProperty("gis-sync/dataset"))

    def test_clup_layer_defaults_plan_year_and_leaves_id_to_backend(self):
        from gis_sync.adapters.layer_loader import apply_edit_defaults

        layer = create_empty_dataset_layer("clup")
        apply_edit_defaults(layer, "clup", year=2019)
        zone_index = layer.fields().indexFromName("zone_id")
        year_index = layer.fields().indexFromName("year")
        # Plan Year defaults to the version year; Central Hub assigns Zone ID.
        self.assertEqual("2019", layer.defaultValueDefinition(year_index).expression())
        zone_expression = layer.defaultValueDefinition(zone_index).expression()
        self.assertFalse(zone_expression)

    def test_clup_colors_round_trip_from_classification(self):
        from gis_sync.adapters.layer_loader import apply_classification_colors

        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {
                    "zone_id": "Z-1", "zone_name": "Prod", "year": 2027,
                    "classification": "Production Forest",
                    "classification_color": "#388E3C",
                },
                "geometry": {"type": "Polygon", "coordinates": [
                    [[125, 7], [125, 7.1], [125.1, 7.1], [125, 7]]]},
            }],
        }
        layer = load_feature_collection(
            "Central Hub · CLUP", collection, dataset="clup",
        )
        layer.setCustomProperty("gis-sync/dataset", "clup")
        apply_classification_colors(layer, "clup")
        # QGIS now draws zones categorized by classification with the CH color.
        renderer = layer.renderer()
        self.assertEqual("classification", renderer.classAttribute())
        # On save, that color is stamped back onto the feature for the server.
        features = collect_features(layer)
        self.assertEqual(
            "#388e3c", features[0]["properties"]["classification_color"].lower()
        )

    def test_clup_renderer_keeps_new_null_and_uncolored_zones_visible(self):
        from gis_sync.adapters.layer_loader import apply_classification_colors

        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {
                    "zone_id": "Z-1", "zone_name": "Existing", "year": 2027,
                    "classification": "Protection Forest",
                    "classification_color": "#388E3C",
                },
                "geometry": {"type": "Polygon", "coordinates": [
                    [[125, 7], [125, 7.1], [125.1, 7.1], [125, 7]]]},
            }, {
                "type": "Feature",
                "properties": {
                    "zone_id": "Z-2", "zone_name": "Drawing", "year": 2027,
                    "classification": None, "classification_color": None,
                },
                "geometry": {"type": "Polygon", "coordinates": [
                    [[125.2, 7], [125.2, 7.1], [125.3, 7.1], [125.2, 7]]]},
            }, {
                "type": "Feature",
                "properties": {
                    "zone_id": "Z-3", "zone_name": "New class", "year": 2027,
                    "classification": "New Forest Class", "classification_color": None,
                },
                "geometry": {"type": "Polygon", "coordinates": [
                    [[125.4, 7], [125.4, 7.1], [125.5, 7.1], [125.4, 7]]]},
            }],
        }
        layer = load_feature_collection("Central Hub · FLUP", collection, dataset="clup")
        apply_classification_colors(layer, "clup")
        renderer = layer.renderer()

        self.assertGreaterEqual(renderer.categoryIndexForValue(None), 0)
        self.assertGreaterEqual(renderer.categoryIndexForValue("New Forest Class"), 0)
        null_category = renderer.categories()[renderer.categoryIndexForValue(None)]
        self.assertEqual("#9e9e9e", null_category.symbol().color().name())

    def test_classification_editor_suggests_existing_values_and_allows_new(self):
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {
                    "zone_id": "Z-1", "zone_name": "Existing", "year": 2027,
                    "classification": "Protection Forest",
                    "classification_color": "#388E3C",
                },
                "geometry": {"type": "Polygon", "coordinates": [
                    [[125, 7], [125, 7.1], [125.1, 7.1], [125, 7]]]},
            }],
        }
        layer = load_feature_collection("Central Hub · FLUP", collection, dataset="clup")
        index = layer.fields().indexFromName("zone_name")
        setup = layer.editorWidgetSetup(index)

        self.assertEqual("UniqueValues", setup.type())
        self.assertTrue(setup.config().get("Editable"))

    def test_classification_bank_populates_value_map_dropdown(self):
        layer = create_empty_dataset_layer(
            "clup", plan_type="flup", classifications=[
                {"code": "protection", "name": "Protection Forest"},
                {"code": "production", "name": "Production Forest"},
            ],
        )
        index = layer.fields().indexFromName("zone_name")
        setup = layer.editorWidgetSetup(index)
        self.assertEqual("ValueMap", setup.type())
        self.assertIn(
            {"Protection Forest": "Protection Forest"}, setup.config()["map"]
        )

    def test_hazard_colors_round_trip_from_hazard_type(self):
        from gis_sync.adapters.layer_loader import apply_classification_colors

        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {
                    "hazard_id": "H-1", "hazard_type": "Flood", "year": 2026,
                    "classification_color": "#1565C0",
                },
                "geometry": {"type": "Polygon", "coordinates": [
                    [[125, 7], [125, 7.1], [125.1, 7.1], [125, 7]]]},
            }],
        }
        layer = load_feature_collection(
            "Central Hub · HAZARDS", collection, dataset="hazards",
        )
        layer.setCustomProperty("gis-sync/dataset", "hazards")
        apply_classification_colors(layer, "hazards")
        self.assertEqual("hazard_type", layer.renderer().classAttribute())
        features = collect_features(layer)
        self.assertEqual(
            "#1565c0", features[0]["properties"]["classification_color"].lower()
        )

    def test_hazard_renderer_nests_classifications_by_category(self):
        from gis_sync.adapters.layer_loader import apply_classification_colors

        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {
                    "hazard_type": "flood", "severity": 3,
                    "classification_code": "flood-high",
                    "classification_name": "Flood — High Susceptibility",
                    "classification_color": "#1565C0", "year": 2026,
                },
                "geometry": {"type": "Polygon", "coordinates": [
                    [[125, 7], [125, 7.1], [125.1, 7.1], [125, 7]]]},
            }],
        }
        layer = load_feature_collection("Hazards", collection, dataset="hazards")
        apply_classification_colors(layer, "hazards")
        root = layer.renderer().rootRule()

        self.assertEqual(["Flood"], [rule.label() for rule in root.children()])
        self.assertEqual(
            ["Flood — High Susceptibility"],
            [rule.label() for rule in root.children()[0].children()],
        )

    def test_parcels_use_dual_outline_and_zoomed_pin_labels(self):
        from gis_sync.adapters.layer_loader import (
            apply_classification_colors,
            apply_parcel_pin_labels,
        )

        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {
                    "parcel_id": "P-1", "owner_name": "LGU", "barangay_name": "Brgy",
                    "year": 2026, "land_class": "Residential", "pin_id": "PIN-42",
                    "classification_color": "#2563EB",
                },
                "geometry": {"type": "Polygon", "coordinates": [
                    [[125, 7], [125, 7.1], [125.1, 7.1], [125, 7]]]},
            }],
        }
        layer = load_feature_collection(
            "Central Hub · PARCELS", collection, dataset="parcels",
        )
        layer.setCustomProperty("gis-sync/dataset", "parcels")
        apply_classification_colors(layer, "parcels")
        apply_parcel_pin_labels(layer)
        self.assertTrue(layer.labelsEnabled())
        settings = layer.labeling().settings()
        self.assertTrue(settings.scaleVisibility)
        self.assertEqual(5000, settings.maximumScale)
        self.assertTrue(settings.fitInPolygonOnly)
        self.assertTrue(settings.centroidInside)
        self.assertFalse(settings.displayAll)
        # Rendering is a black outer casing plus orange inner boundary.
        self.assertEqual(2, layer.renderer().symbol().symbolLayerCount())
        # The original database classification color remains data, rather than
        # being overwritten by the uniform orange display outline on save.
        features = collect_features(layer)
        self.assertEqual(
            "#2563eb", features[0]["properties"]["classification_color"].lower()
        )

    def test_business_layer_uses_per_category_pin_markers(self):
        from gis_sync.adapters.layer_loader import apply_business_markers
        from gis_sync.core.protocol import business_categories

        icon_codes = (
            "coffee", "utensils", "croissant", "shopping-basket", "store",
            "pill", "stethoscope", "bed-double", "landmark", "graduation-cap",
            "wrench", "fuel", "factory", "warehouse", "briefcase-business",
            "sprout", "clapperboard", "map-pin",
        )
        classifications = [
            {"code": code, "name": code.title(), "icon": icon}
            for code, icon in zip(business_categories(), icon_codes)
        ]
        layer = create_empty_dataset_layer(
            "business_permits", classifications=classifications
        )
        apply_business_markers(layer, classifications)
        renderer = layer.renderer()
        self.assertEqual("category", renderer.classAttribute())
        values = {category.value() for category in renderer.categories()}
        # Every business category has a bundled marker.
        self.assertEqual(set(business_categories()), values)
        self.assertEqual(18, len(values))

    def test_business_classification_bank_can_switch_marker_icon(self):
        from gis_sync.adapters.layer_loader import apply_business_markers

        layer = create_empty_dataset_layer("business_permits")
        apply_business_markers(layer, [{"code": "cafe", "icon": "utensils"}])
        category = next(
            item for item in layer.renderer().categories()
            if item.value() == "cafe"
        )
        self.assertTrue(
            category.symbol().symbolLayer(1).path().endswith("utensils.svg")
        )
        icon_path = category.symbol().symbolLayer(1).path()
        with open(icon_path, "r", encoding="utf-8") as stream:
            self.assertIn("#ffffff", stream.read())
        self.assertEqual("#3f5146", category.symbol().symbolLayer(0).color().name())

    def test_business_category_uses_central_hub_value_map(self):
        layer = create_empty_dataset_layer(
            "business_permits", choices=field_options({}, "business_permits")
        )
        index = layer.fields().indexFromName("category")
        setup = layer.editorWidgetSetup(index)
        self.assertEqual("ValueMap", setup.type())
        self.assertIn({"Cafe or coffee shop": "cafe"}, setup.config()["map"])

    def test_new_business_hides_generated_identity_and_defaults_dropdowns(self):
        layer = create_empty_dataset_layer("business_permits")
        account = layer.fields().indexFromName("account_number")
        self.assertEqual("Hidden", layer.editorWidgetSetup(account).type())
        self.assertFalse(layer.defaultValueDefinition(account).expression())
        for name, expected in (
            ("ownership_type", "'sole'"), ("office_type", "'main'"),
            ("status", "'active'"), ("category", "'other'"),
        ):
            index = layer.fields().indexFromName(name)
            self.assertEqual("ValueMap", layer.editorWidgetSetup(index).type())
            self.assertEqual(expected, layer.defaultValueDefinition(index).expression())

    def test_loaded_business_append_hides_server_fields_and_keeps_defaults(self):
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [125, 7]},
                "properties": {
                    "account_number": "ACC-1",
                    "registered_name": "Existing Business",
                    "barangay_name": "Alpha",
                    "address_line": "Test Street",
                    "category": "retail",
                    "id": "business-1",
                    "location_verified": True,
                    "name": "Existing Business",
                },
            }],
        }
        layer = load_feature_collection(
            "Central Hub businesses", collection, dataset="business_permits"
        )
        for name in ("id", "location_verified", "name"):
            index = layer.fields().indexFromName(name)
            self.assertEqual("Hidden", layer.editorWidgetSetup(index).type())
        category = layer.fields().indexFromName("category")
        self.assertEqual("ValueMap", layer.editorWidgetSetup(category).type())
        self.assertEqual("'other'", layer.defaultValueDefinition(category).expression())
        registered = layer.fields().indexFromName("registered_name")
        self.assertFalse(
            layer.fieldConstraints(registered)
            & QgsFieldConstraints.ConstraintNotNull
        )

    def test_internal_dataset_ids_are_backend_generated_and_hidden(self):
        for dataset, field in (
            ("parcels", "parcel_id"), ("buildings", "building_id"),
            ("clup", "zone_id"), ("hazards", "hazard_id"),
            ("business_permits", "account_number"),
        ):
            layer = create_empty_dataset_layer(dataset)
            index = layer.fields().indexFromName(field)
            self.assertEqual("Hidden", layer.editorWidgetSetup(index).type())
            self.assertFalse(layer.defaultValueDefinition(index).expression())

    def test_parcel_classification_fields_are_hidden_from_form_and_table(self):
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "id": "P-1",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[125, 7], [125, 7.01], [125.01, 7], [125, 7]]],
                },
                "properties": {
                    "land_class": "Agricultural",
                    "land_use": "Agricultural",
                    "classification": "Agricultural",
                    "year": 2026,
                },
            }],
        }
        layer = load_feature_collection("Central Hub parcels", collection, dataset="parcels")
        hidden_columns = {
            column.name
            for column in layer.attributeTableConfig().columns()
            if column.hidden
        }
        for name in ("land_class", "land_use", "classification"):
            index = layer.fields().indexFromName(name)
            self.assertEqual("Hidden", layer.editorWidgetSetup(index).type())
            self.assertIn(name, hidden_columns)

    def test_clup_table_hides_duplicate_and_transport_columns(self):
        classifications = [
            {"code": "z-agri", "name": "Agricultural Zone", "color": "#AED581"},
            {"code": "z-res", "name": "Residential Zone", "color": "#FBC02D"},
        ]
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "id": "clup-1",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[125, 7], [125, 7.01], [125.01, 7], [125, 7]]],
                },
                "properties": {
                    "zone_code": "z-agri",
                    "zone_name": "Agricultural Zone",
                    "classification": "Agricultural Zone",
                    "ordinance_no": "ORD-1",
                    "year": 2026,
                    "classification_code": "z-agri",
                    "classification_name": "Agricultural Zone",
                    "classification_color": "#AED581",
                    "effective_on": "2026-01-01",
                },
            }],
        }
        layer = load_feature_collection(
            "Central Hub CLUP", collection, dataset="clup",
            classifications=classifications,
        )
        hidden_columns = {
            column.name
            for column in layer.attributeTableConfig().columns()
            if column.hidden
        }
        self.assertTrue({
            "classification", "classification_code", "classification_name",
            "classification_color", "effective_on",
        }.issubset(hidden_columns))
        self.assertNotIn("zone_code", hidden_columns)
        self.assertNotIn("zone_name", hidden_columns)
        classification = layer.fields().indexFromName("classification")
        self.assertEqual("Hidden", layer.editorWidgetSetup(classification).type())
        zone_name = layer.fields().indexFromName("zone_name")
        zone_code = layer.fields().indexFromName("zone_code")
        self.assertEqual("ValueMap", layer.editorWidgetSetup(zone_name).type())
        self.assertTrue(layer.editFormConfig().readOnly(zone_code))
        feature = next(layer.getFeatures())
        layer.startEditing()
        layer.changeAttributeValue(feature.id(), zone_name, "Residential Zone")
        changed = layer.getFeature(feature.id())
        self.assertEqual("z-res", changed["zone_code"])
        self.assertEqual("Residential Zone", changed["classification"])
        self.assertEqual("#FBC02D", changed["classification_color"])

    def test_hazard_table_classification_dropdown_populates_hidden_fields(self):
        classifications = [
            {"code": "flood-low", "name": "Flood — Low Susceptibility",
             "color": "#BBDEFB"},
            {"code": "flood-mod", "name": "Flood — Moderate Susceptibility",
             "color": "#42A5F5"},
        ]
        collection = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "id": "hazard-1",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[125, 7], [125, 7.01], [125.01, 7], [125, 7]]],
                },
                "properties": {
                    "classification_code": "flood-low",
                    "hazard_type": "flood",
                    "severity": 1,
                    "classification_name": "Flood — Low Susceptibility",
                    "classification_color": "#BBDEFB",
                    "category": "flood",
                    "name": "Flood — Low Susceptibility",
                    "reference": "Synthetic source",
                    "year": 2026,
                },
            }],
        }
        layer = load_feature_collection(
            "Central Hub hazards", collection, dataset="hazards",
            classifications=classifications,
        )
        code_index = layer.fields().indexFromName("classification_code")
        self.assertEqual("ValueMap", layer.editorWidgetSetup(code_index).type())
        hidden_columns = {
            column.name
            for column in layer.attributeTableConfig().columns()
            if column.hidden
        }
        self.assertTrue({
            "hazard_type", "severity", "classification_name",
            "classification_color", "category", "name", "reference",
        }.issubset(hidden_columns))
        feature = next(layer.getFeatures())
        layer.startEditing()
        layer.changeAttributeValue(feature.id(), code_index, "flood-mod")
        changed = layer.getFeature(feature.id())
        self.assertEqual("flood", changed["hazard_type"])
        self.assertEqual(2, changed["severity"])
        self.assertEqual("Flood — Moderate Susceptibility", changed["classification_name"])
        self.assertEqual("#42A5F5", changed["classification_color"])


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
        self.assertEqual(5, tabs.count())
        self.assertEqual(
            ["Download", "Save", "Create New", "Boundaries", "Classifications"],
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
        self.assertEqual("Save", dock.submit_button.text())
        # Refresh is a single header icon, not per-tab buttons.
        self.assertFalse(hasattr(dock, "refresh_layers_button"))
        self.assertFalse(hasattr(dock, "reload_catalog_button"))
        self.assertFalse(dock.header_refresh_button.isEnabled())
        self.assertFalse(hasattr(dock, "changed_count_label"))
        self.assertFalse(hasattr(dock, "new_count_label"))
        self.assertEqual("", dock.styleSheet())
        dock._show_lgu_name("Municipality of Example")
        self.assertEqual("GIS Sync — v0.7.5", dock.product_label.text())
        self.assertEqual(
            "TopMap Solutions · Municipality of Example",
            dock.vendor_label.text(),
        )
        dock._show_lgu_name(None)
        self.assertEqual("TopMap Solutions", dock.vendor_label.text())
        dock.cleanup()
        dock.deleteLater()

    def test_server_url_lives_behind_a_settings_toggle(self):
        from gis_sync.core.protocol import DEFAULT_SERVER_URL

        dock = GisSyncDock(self.iface)
        # Default sign-in view: username/password shown, server tucked away.
        self.assertFalse(dock.settings_button.isChecked())
        self.assertEqual("Connection settings", dock.settings_button.text())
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
        self.assertEqual("Back to sign in", dock.settings_button.text())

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

    def test_download_category_picker_shows_for_hazards(self):
        dock = GisSyncDock(self.iface)
        dock.catalog = [
            {"id": "hazards", "name": "Hazards", "current_revision": "hazards:2025:1"},
            {"id": "buildings", "name": "Buildings", "current_revision": None},
        ]
        dock.hazard_categories = [
            ("flood", "Flood"),
            ("landslide", "Landslide"),
            ("storm_surge", "Storm Surge"),
            ("ground_shaking", "Ground Shaking"),
        ]
        dock._populate_catalog()
        dock.dataset_combo.setCurrentIndex(dock.dataset_combo.findData("hazards"))
        self.assertFalse(dock.download_plan_field.isHidden())
        label = dock.download_plan_field.layout().itemAt(0).widget()
        self.assertEqual("Type", label.text())
        self.assertEqual(4, dock.download_plan_combo.count())
        self.assertEqual("flood", dock._download_hazard_category())
        dock.dataset_combo.setCurrentIndex(dock.dataset_combo.findData("buildings"))
        self.assertTrue(dock.download_plan_field.isHidden())
        self.assertIsNone(dock._download_hazard_category())
        dock.cleanup()
        dock.deleteLater()

    def test_classification_families_separate_domain_banks(self):
        dock = GisSyncDock(self.iface)
        dock.classification_banks = [
            {"id": "flup", "label": "Forest Land Use Plan"},
            {"id": "clup", "label": "Comprehensive Land Use Plan"},
            {"id": "zoning", "label": "Zoning Ordinance"},
            {"id": "hazards:flood", "label": "Flood"},
            {"id": "hazards:landslide", "label": "Landslide"},
            {"id": "hazards:storm_surge", "label": "Storm Surge"},
            {"id": "hazards:ground_shaking", "label": "Ground Shaking / Fault"},
            {"id": "business_permits", "label": "Business Permits"},
        ]
        dock.classification_family_combo.setCurrentIndex(
            dock.classification_family_combo.findData("zoning")
        )
        dock._classification_family_changed()
        self.assertEqual(3, dock.classification_bank_combo.count())
        dock.classification_family_combo.setCurrentIndex(
            dock.classification_family_combo.findData("hazards")
        )
        self.assertEqual([
            "hazards:flood", "hazards:landslide", "hazards:storm_surge",
            "hazards:ground_shaking",
        ], [
            dock.classification_bank_combo.itemData(i)
            for i in range(dock.classification_bank_combo.count())
        ])
        dock.classification_family_combo.setCurrentIndex(
            dock.classification_family_combo.findData("business_permits")
        )
        self.assertEqual(["business_permits"], [
            dock.classification_bank_combo.itemData(i)
            for i in range(dock.classification_bank_combo.count())
        ])
        dock.cleanup()
        dock.deleteLater()

    def test_classification_hazards_fallback_hides_business_icon_editor(self):
        dock = GisSyncDock(self.iface)
        dock.classification_banks = [
            {"id": "hazards", "label": "Hazards"},
            {"id": "business_permits", "label": "Business Permits"},
        ]
        dock.classification_family_combo.setCurrentIndex(
            dock.classification_family_combo.findData("business_permits")
        )
        dock._classification_family_changed()
        self.assertFalse(dock.classification_icon_field.isHidden())
        self.assertEqual("Icon", dock.classification_table.horizontalHeaderItem(2).text())

        dock.classification_family_combo.setCurrentIndex(
            dock.classification_family_combo.findData("hazards")
        )
        dock._classification_family_changed()
        self.assertEqual(1, dock.classification_bank_combo.count())
        self.assertEqual("hazards", dock.classification_bank_combo.currentData())
        self.assertTrue(dock.classification_icon_field.isHidden())
        self.assertEqual("Color", dock.classification_table.horizontalHeaderItem(2).text())
        dock.cleanup()
        dock.deleteLater()

    def test_business_icon_picker_tracks_dynamic_icon_data(self):
        dock = GisSyncDock(self.iface)
        picker = dock.classification_icon_combo
        picker.clear()
        picker.addItem(QIcon(), "Coffee", "coffee")
        picker.addItem(QIcon(), "Store", "store")
        picker.setCurrentIndex(picker.findData("store"))
        self.assertEqual("store", picker.currentData())
        self.assertEqual("Store", picker.button.text())
        dock.cleanup()
        dock.deleteLater()

    def test_classification_preview_table_cannot_be_typed_into(self):
        dock = GisSyncDock(self.iface)
        self.assertEqual(
            QAbstractItemView.NoEditTriggers,
            dock.classification_table.editTriggers(),
        )
        item = QTableWidgetItem("preview only")
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        dock.classification_table.setRowCount(1)
        dock.classification_table.setItem(0, 0, item)
        self.assertFalse(item.flags() & Qt.ItemIsEditable)
        dock.cleanup()
        dock.deleteLater()

    def test_new_classification_clears_sticky_selected_row(self):
        dock = GisSyncDock(self.iface)
        dock.classification_rows = [{
            "id": 1, "code": "forest", "name": "Forest",
            "color": "#228B22",
        }]
        dock.classification_table.setRowCount(1)
        dock.classification_table.setItem(0, 0, QTableWidgetItem("forest"))
        dock.classification_table.selectRow(0)
        dock._classification_selected()
        self.assertEqual("forest", dock.classification_code_edit.text())

        dock.new_classification()

        self.assertEqual([], dock.classification_table.selectionModel().selectedRows())
        self.assertEqual("", dock.classification_code_edit.text())
        self.assertEqual("", dock.classification_name_edit.text())
        self.assertEqual("#9E9E9E", dock.classification_color_edit.text())
        self.assertEqual("Update", dock.classification_save_button.text())
        dock.cleanup()
        dock.deleteLater()

    def test_live_edit_rendering_helper_is_available(self):
        self.assertEqual("classification", dock_classification_field("clup"))
        self.assertIsNone(dock_classification_field("business_permits"))

    def test_downloaded_business_layer_fetches_its_style_bank(self):
        class ClassificationClient(object):
            def classifications(self, bank=None):
                return {"classifications": [{
                    "bank": bank, "code": "cafe", "name": "Cafe",
                    "icon": "coffee", "color": "#8B5E3C",
                }]}

            def disconnect(self):
                pass

        dock = GisSyncDock(self.iface)
        dock.client = ClassificationClient()
        rows = dock._layer_classifications("business_permits")
        self.assertEqual("coffee", rows[0]["icon"])
        self.assertEqual("#8B5E3C", rows[0]["color"])
        self.assertEqual(rows, dock.classification_terms_by_bank["business_permits"])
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
        # Barangay mode: choose between the combined layer and one barangay.
        dock.parcel_drawing_mode = "barangay"
        dock.client = object()
        dock._populate_catalog()
        self.assertFalse(dock.download_parcel_scope_field.isHidden())
        self.assertTrue(dock.download_barangay_field.isHidden())
        self.assertTrue(dock.download_year_field.isHidden())
        self.assertFalse(dock.download_revision_field.isHidden())
        self.assertFalse(dock.revision_combo.isEnabled())
        self.assertIsNone(dock._download_barangay())
        self.assertEqual("current", dock.revision_combo.currentData())
        self.assertEqual(
            "Current published per barangay", dock.revision_combo.currentText()
        )
        dock.download_parcel_scope_combo.setCurrentIndex(
            dock.download_parcel_scope_combo.findData("barangay")
        )
        self.assertFalse(dock.download_barangay_field.isHidden())
        self.assertFalse(dock.download_year_field.isHidden())
        self.assertFalse(dock.download_revision_field.isHidden())
        self.assertEqual(2, dock.download_barangay_combo.count())
        self.assertEqual("Alpha", dock._download_barangay())
        # City mode hides it.
        dock.parcel_drawing_mode = "city"
        dock._refresh_download_barangay("parcels")
        self.assertTrue(dock.download_parcel_scope_field.isHidden())
        self.assertTrue(dock.download_barangay_field.isHidden())
        self.assertIsNone(dock._download_barangay())
        dock.client = None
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
        dock.download_parcel_scope_combo.setCurrentIndex(
            dock.download_parcel_scope_combo.findData("barangay")
        )
        self.assertFalse(dock._download_has_data)
        self.assertEqual("No data", dock.revision_combo.currentText())
        self.assertFalse(dock.load_button.isEnabled())
        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_download_blocks_load_for_plan_with_no_versions(self):
        dock = GisSyncDock(self.iface)
        dock.catalog = [
            {"id": "clup", "name": "Land Use & Zoning", "current_revision": "clup:2019:6"},
        ]
        dock.zoning_plan_types = [
            ("flup", "Forest Land Use Plan"),
            ("clup", "Comprehensive Land Use Plan"),
        ]

        class _PlanClient:
            def versions(self, dataset, barangay=None, plan_type=None):
                # Forest Land Use has no published versions; CLUP has one.
                if plan_type == "flup":
                    return {"versions": []}
                return {"versions": [
                    {"year": 2019, "version": 6, "published": True,
                     "revision": "clup:2019:6"},
                ]}

        dock.client = _PlanClient()
        dock._populate_catalog()
        dock.dataset_combo.setCurrentIndex(dock.dataset_combo.findData("clup"))

        # FLUP: no versions -> No data, Load blocked, no fabricated current_revision.
        dock.download_plan_combo.setCurrentIndex(
            dock.download_plan_combo.findData("flup")
        )
        self.assertFalse(dock._download_has_data)
        self.assertEqual("No data", dock.revision_combo.currentText())
        self.assertFalse(dock.load_button.isEnabled())

        # CLUP: one version -> "Latest published" shows the real year and version.
        dock.download_plan_combo.setCurrentIndex(
            dock.download_plan_combo.findData("clup")
        )
        self.assertTrue(dock._download_has_data)
        self.assertEqual("2019 — Version 6 (current)", dock.revision_combo.currentText())
        self.assertFalse(dock.download_revision_field.isHidden())
        self.assertFalse(dock.revision_combo.isEnabled())
        self.assertTrue(dock.load_button.isEnabled())

        dock.client = None
        dock.cleanup()
        dock.deleteLater()
        QgsProject.instance().clear()

    def test_download_ignores_unpublished_versions_for_live_datasets(self):
        dock = GisSyncDock(self.iface)
        dock.catalog = [{
            "id": "hazards", "name": "Hazards",
            "current_revision": "hazards:2026:2",
        }]

        class _VersionClient:
            def versions(self, dataset, barangay=None, plan_type=None):
                return {"versions": [
                    {"year": 2027, "version": 1, "published": False,
                     "revision": "hazards:2027:1"},
                    {"year": 2026, "version": 2, "published": True,
                     "revision": "hazards:2026:2"},
                    {"year": 2026, "version": 1, "published": False,
                     "revision": "hazards:2026:1"},
                ]}

        dock.client = _VersionClient()
        dock._populate_catalog()
        dock.dataset_combo.setCurrentIndex(
            dock.dataset_combo.findData("hazards")
        )

        self.assertEqual(2, len(dock._versions))
        self.assertEqual("hazards:2026:2", dock.revision_combo.currentData())
        self.assertEqual("2026 — Version 2 (current)", dock.revision_combo.currentText())
        self.assertEqual(1, dock.revision_combo.count())
        self.assertFalse(dock.download_revision_field.isHidden())
        self.assertFalse(dock.revision_combo.isEnabled())

        dock.year_combo.setCurrentIndex(dock.year_combo.findData(2026))
        self.assertFalse(dock.download_revision_field.isHidden())
        self.assertTrue(dock.revision_combo.isEnabled())
        self.assertEqual("Version 2 (current)", dock.revision_combo.itemText(0))
        self.assertEqual("Version 1", dock.revision_combo.itemText(1))

        dock.year_combo.setCurrentIndex(dock.year_combo.findData(None))
        self.assertFalse(dock.download_revision_field.isHidden())
        self.assertFalse(dock.revision_combo.isEnabled())
        self.assertEqual(1, dock.revision_combo.count())
        self.assertEqual("hazards:2026:2", dock.revision_combo.currentData())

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
        dock._populate_submit_layers()
        self.assertEqual("Beta", dock.submit_barangay_combo.currentData())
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
