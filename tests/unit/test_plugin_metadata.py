import configparser
import os
import unittest

from gis_sync import PLUGIN_VERSION


class PluginMetadataTest(unittest.TestCase):
    def test_qgis_metadata_contains_required_release_fields(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        metadata_path = os.path.join(project_root, "gis_sync", "metadata.txt")
        parser = configparser.ConfigParser()
        loaded = parser.read(metadata_path)

        self.assertEqual([metadata_path], loaded)
        self.assertEqual(PLUGIN_VERSION, parser.get("general", "version"))
        self.assertTrue(parser.has_section("general"))
        for field in ("name", "description", "version", "qgisMinimumVersion", "author"):
            self.assertTrue(parser.get("general", field).strip(), field)
        self.assertEqual("3.0", parser.get("general", "qgisMinimumVersion"))
        icon_path = os.path.join(project_root, "gis_sync", parser.get("general", "icon"))
        self.assertTrue(os.path.isfile(icon_path))

    def test_business_marker_icons_are_bundled(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        resources = os.path.join(project_root, "gis_sync", "resources")
        for icon in ("coffee", "map-pin", "utensils"):
            self.assertTrue(os.path.isfile(os.path.join(
                resources, "lucide_icons", icon + ".svg"
            )))
            self.assertTrue(os.path.isfile(os.path.join(
                resources, "lucide_icons_white", icon + ".svg"
            )))


if __name__ == "__main__":
    unittest.main()
