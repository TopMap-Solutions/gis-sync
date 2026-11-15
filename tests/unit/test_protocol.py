import unittest

from gis_sync.core.protocol import (
    ProtocolError,
    build_submission,
    is_allowed_server_url,
    merge_feature_pages,
    normalize_catalog,
    submission_datasets,
    summarize_submission_result,
    validate_capabilities,
    validate_feature,
)


def _building_feature(building_id="BLDG-1", **overrides):
    properties = {
        "building_id": building_id,
        "owner_name": "Synthetic LGU",
        "barangay_name": "Synthetic Barangay",
        "height_m": 9.0,
        "levels": 2,
        "source_ref": "lineage-should-be-dropped",
        "id": 42,
    }
    properties.update(overrides)
    return {
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": [[[125, 7], [125, 7.1],
                                                          [125.1, 7.1], [125, 7]]]},
        "properties": properties,
    }


class ProtocolTest(unittest.TestCase):
    def test_server_url_allows_https_and_local_development_only(self):
        self.assertTrue(is_allowed_server_url("https://central-hub.example"))
        self.assertTrue(is_allowed_server_url("http://127.0.0.1:8000"))
        self.assertTrue(is_allowed_server_url("http://localhost:8000"))
        self.assertFalse(is_allowed_server_url("http://192.168.1.20:8000"))
        self.assertFalse(is_allowed_server_url("central-hub.example"))

    def test_capabilities_accept_v1_and_known_datasets(self):
        result = validate_capabilities({
            "api_version": "1.0",
            "authentication": "bearer-jwt",
            "datasets": ["parcels", "clup", "unknown"],
        })
        self.assertEqual(["parcels", "clup"], result["datasets"])

    def test_capabilities_reject_incompatible_server(self):
        with self.assertRaises(ProtocolError):
            validate_capabilities({
                "api_version": "2.0",
                "authentication": "bearer-jwt",
                "datasets": [],
            })

    def test_catalog_normalizes_current_revision(self):
        rows = normalize_catalog({"datasets": [{"id": "buildings", "feature_count": 4}]})
        self.assertEqual("BUILDINGS", rows[0]["name"])
        self.assertIsNone(rows[0]["current_revision"])

    def test_catalog_is_restricted_to_capability_negotiation(self):
        rows = normalize_catalog(
            {"datasets": [
                {"id": "parcels", "current_revision": "parcels:7"},
                {"id": "buildings", "current_revision": "buildings:current"},
            ]},
            ["parcels"],
        )
        self.assertEqual(["parcels"], [row["id"] for row in rows])

    def test_current_central_hub_read_only_capabilities(self):
        capabilities = validate_capabilities({
            "api_version": "1.0",
            "authentication": "bearer-jwt",
            "datasets": ["parcels", "clup", "buildings", "hazards"],
            "supports_submissions": False,
        })
        self.assertEqual(set(), submission_datasets(capabilities))

    def test_page_merge_deduplicates_stable_ids(self):
        first = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "id": "a", "properties": {}, "geometry": None}
        ]}
        second = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "id": "a", "properties": {}, "geometry": None},
            {"type": "Feature", "id": "b", "properties": {}, "geometry": None},
        ]}
        self.assertEqual(2, len(merge_feature_pages([first, second])["features"]))


class SubmissionProtocolTest(unittest.TestCase):
    def _caps(self, datasets=("buildings",), mode="versioned-draft"):
        return {
            "api_version": "1.0",
            "authentication": "bearer-jwt",
            "submissions": {"mode": mode, "datasets": list(datasets)},
        }

    def test_submission_datasets_require_known_mode(self):
        self.assertEqual({"buildings"}, submission_datasets(self._caps()))
        self.assertEqual(set(), submission_datasets(self._caps(mode="direct")))
        self.assertEqual(set(), submission_datasets({"api_version": "1.0"}))
        self.assertEqual(set(), submission_datasets(self._caps(datasets=("unknown",))))

    def test_validate_feature_strips_server_managed_fields(self):
        clean = validate_feature("buildings", _building_feature())
        self.assertNotIn("source_ref", clean["properties"])
        self.assertNotIn("id", clean["properties"])
        self.assertEqual("BLDG-1", clean["properties"]["building_id"])

    def test_validate_feature_requires_geometry_and_required_fields(self):
        missing_geom = _building_feature()
        missing_geom["geometry"] = None
        with self.assertRaises(ProtocolError):
            validate_feature("buildings", missing_geom)
        with self.assertRaises(ProtocolError):
            validate_feature("buildings", _building_feature(owner_name=""))

    def test_validate_feature_rejects_negative_numbers(self):
        with self.assertRaises(ProtocolError):
            validate_feature("buildings", _building_feature(height_m=-1))

    def test_build_submission_rejects_duplicate_identity(self):
        with self.assertRaises(ProtocolError):
            build_submission("buildings", "buildings:current",
                             [_building_feature("DUP"), _building_feature("DUP")])

    def test_build_submission_shapes_versioned_payload(self):
        payload = build_submission(
            "buildings", "buildings:current",
            [_building_feature("A"), _building_feature("B")], note="  field fix  ",
        )
        self.assertEqual("versioned-draft", payload["mode"])
        self.assertEqual("buildings:current", payload["base_revision"])
        self.assertEqual("field fix", payload["note"])
        self.assertEqual(2, len(payload["features"]["features"]))

    def test_build_submission_rejects_empty_batch(self):
        with self.assertRaises(ProtocolError):
            build_submission("buildings", "current", [])

    def test_summarize_submission_result(self):
        draft_id, status, accepted, message = summarize_submission_result(
            {"draft_id": "D-9", "status": "pending", "accepted": 3, "message": "ok"}
        )
        self.assertEqual(("D-9", "pending", 3, "ok"), (draft_id, status, accepted, message))
        with self.assertRaises(ProtocolError):
            summarize_submission_result("nope")


if __name__ == "__main__":
    unittest.main()
