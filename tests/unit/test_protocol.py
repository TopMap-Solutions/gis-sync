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
        "year": 2026,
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


def _parcel_feature(parcel_id="PARCEL-1", **overrides):
    properties = {
        "parcel_id": parcel_id,
        "pin": "099-01-001-01-001",
        "owner_name": "Synthetic Owner",
        "barangay_name": "Synthetic Barangay",
        "land_use": "Residential",
        "area_sqm": 450.5,
        "year": 2026,
        "source_ref": "must-not-upload",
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
            "datasets": ["parcels", "clup", "buildings", "hazards", "business_permits"],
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

    def test_parcels_are_capability_gated_writable_datasets(self):
        self.assertEqual(
            {"parcels"}, submission_datasets(self._caps(datasets=("parcels",)))
        )

    def test_all_central_hub_datasets_can_be_capability_gated_for_drafts(self):
        self.assertEqual(
            {"parcels", "buildings", "clup", "hazards", "business_permits"},
            submission_datasets(self._caps(
                datasets=("parcels", "buildings", "clup", "hazards", "business_permits")
            )),
        )

    def test_business_permits_are_recognized_from_capabilities(self):
        capabilities = validate_capabilities({
            "api_version": "1.0",
            "authentication": "bearer-jwt",
            "datasets": ["business_permits"],
        })
        self.assertEqual(["business_permits"], capabilities["datasets"])

    def test_year_is_required_and_range_checked(self):
        with self.assertRaises(ProtocolError):
            validate_feature("parcels", _parcel_feature(year=None))
        with self.assertRaises(ProtocolError):
            validate_feature("parcels", _parcel_feature(year=1800))

    def test_parcel_submission_keeps_ready_columns_and_strips_lineage(self):
        payload = build_submission("parcels", "parcels:12", [_parcel_feature()])
        properties = payload["features"]["features"][0]["properties"]
        self.assertEqual("PARCEL-1", properties["parcel_id"])
        self.assertEqual(450.5, properties["area_sqm"])
        self.assertNotIn("source_ref", properties)

    def test_parcel_submission_validates_identity_and_values(self):
        with self.assertRaises(ProtocolError):
            build_submission("parcels", "current", [_parcel_feature(area_sqm=-1)])
        with self.assertRaises(ProtocolError):
            build_submission(
                "parcels", "current",
                [_parcel_feature("DUP"), _parcel_feature("DUP")],
            )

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
