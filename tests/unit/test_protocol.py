import unittest

from gis_sync.core.protocol import (
    DEFAULT_BOUNDARY_COLOR,
    ProtocolError,
    boundaries_capability,
    build_diff_submission,
    build_submission,
    dataset_fields,
    diff_change_count,
    features_fingerprint,
    field_options,
    identifier_default_expression,
    identity_field,
    revision_year,
    is_allowed_server_url,
    merge_feature_pages,
    normalize_catalog,
    published_version_history,
    submission_datasets,
    submission_revision,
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
        "lot_number": "12-A",
        "block_number": "7",
        "survey_plan_number": "PSD-11-000001",
        "title_type": "TCT",
        "title_number": "T-10001",
        "owner_name": "Synthetic Owner",
        "barangay_name": "Synthetic Barangay",
        "land_class": "Residential",
        "area_declared": 450.5,
        "assessed_value": 125000.5,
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


def _clup_feature(zone_id="ZONE-1", **overrides):
    properties = {
        "zone_id": zone_id,
        "zone_name": "Protection Forest",
        "classification": "Protection Forest",
        "zone_code": "PF-1",
        "year": 2027,
    }
    properties.update(overrides)
    return {
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": [[[125, 7], [125, 7.1],
                                                          [125.1, 7.1], [125, 7]]]},
        "properties": properties,
    }


def _business_feature(**overrides):
    properties = {
        "account_number": "BUS-1",
        "registered_name": "Synthetic Business",
        "barangay_name": "Synthetic Barangay",
        "address_line": "1 Test Street",
        "ownership_type": "sole",
        "office_type": "main",
        "status": "active",
        "category": "cafe",
        "year_started": 2020,
    }
    properties.update(overrides)
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [125, 7]},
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

    def test_field_options_use_server_values_with_v1_fallbacks(self):
        fallback = field_options({}, "business_permits")
        self.assertIn(("cafe", "Cafe or coffee shop"), fallback["category"])
        advertised = field_options({"field_options": {"business_permits": {
            "category": [{"value": "custom", "label": "Custom category"}],
        }}}, "business_permits")
        self.assertEqual((("custom", "Custom category"),), advertised["category"])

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

    def test_published_version_history_keeps_old_and_excludes_working(self):
        rows = published_version_history([
            {"year": 2025, "version": 1, "published": False,
             "revision": "clup:2025:1"},
            {"year": 2019, "version": 6, "published": True,
             "revision": "clup:2019:6"},
            {"year": 2019, "version": 5, "published": False,
             "revision": "clup:2019:5"},
            {"year": 2019, "version": 1, "published": False,
             "revision": "clup:2019:1"},
        ])
        self.assertEqual(
            ["clup:2019:6", "clup:2019:5", "clup:2019:1"],
            [row["revision"] for row in rows],
        )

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

    def test_parcel_form_uses_canonical_cadastral_fields(self):
        fields = {
            name: label
            for name, label, _kind, _required in dataset_fields("parcels")
        }
        self.assertEqual("Lot Number", fields["lot_number"])
        self.assertEqual("Block Number", fields["block_number"])
        self.assertEqual("Survey Plan", fields["survey_plan_number"])
        self.assertEqual("Title Type", fields["title_type"])
        self.assertEqual("Title Number", fields["title_number"])
        self.assertEqual("FLUP", fields["flup_land_use"])
        self.assertEqual("CLUP", fields["clup_land_use"])
        self.assertEqual("Zoning Ordinance", fields["zoning_ordinance"])
        self.assertNotIn("arp_no", fields)
        self.assertNotIn("title_no", fields)
        self.assertEqual("Land Classification", fields["land_class"])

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

    def test_year_may_be_blank_but_is_range_checked_when_supplied(self):
        clean = validate_feature("parcels", _parcel_feature(year=None))
        self.assertNotIn("year", clean["properties"])
        with self.assertRaises(ProtocolError):
            validate_feature("parcels", _parcel_feature(year=1800))

    def test_clup_zone_name_may_be_blank_for_backend_classification_default(self):
        feature = _clup_feature()
        feature["properties"]["zone_name"] = ""
        clean = validate_feature("clup", feature)
        self.assertNotIn("zone_name", clean["properties"])

    def test_parcel_submission_keeps_ready_columns_and_strips_lineage(self):
        payload = build_submission(
            "parcels", "parcels:12",
            [_parcel_feature(barangay_name="Apokon")], barangay="Apokon"
        )
        properties = payload["features"]["features"][0]["properties"]
        self.assertEqual("PARCEL-1", properties["parcel_id"])
        self.assertEqual(450.5, properties["area_declared"])
        self.assertEqual(125000.5, properties["assessed_value"])
        self.assertEqual("12-A", properties["lot_number"])
        self.assertEqual("7", properties["block_number"])
        self.assertEqual("PSD-11-000001", properties["survey_plan_number"])
        self.assertEqual("TCT", properties["title_type"])
        self.assertEqual("T-10001", properties["title_number"])
        self.assertNotIn("source_ref", properties)
        self.assertEqual("Apokon", payload["barangay"])

    def test_parcel_submission_requires_a_barangay(self):
        with self.assertRaises(ProtocolError):
            build_submission("parcels", "current", [_parcel_feature()])

    def test_parcel_submission_rejects_features_from_another_barangay(self):
        with self.assertRaisesRegex(ProtocolError, "Every parcel"):
            build_submission(
                "parcels", "current", [_parcel_feature(barangay_name="Beta")],
                barangay="Alpha",
            )

    def test_parcel_submission_stamps_blank_feature_barangay_from_save_scope(self):
        feature = _parcel_feature()
        feature["properties"]["barangay_name"] = ""
        payload = build_submission(
            "parcels", "current", [feature], barangay="Apokon"
        )
        self.assertEqual(
            "Apokon",
            payload["features"]["features"][0]["properties"]["barangay_name"],
        )

    def test_business_permit_codes_and_lifecycle_years_are_validated(self):
        clean = validate_feature(
            "business_permits", _business_feature(year_started="2020", year_ended="2025")
        )
        self.assertEqual(2020, clean["properties"]["year_started"])
        with self.assertRaises(ProtocolError):
            validate_feature("business_permits", _business_feature(category="made-up"))
        with self.assertRaises(ProtocolError):
            validate_feature(
                "business_permits", _business_feature(year_started=2025, year_ended=2020)
            )

    def test_parcel_submission_validates_identity_and_values(self):
        with self.assertRaises(ProtocolError):
            build_submission(
                "parcels", "current", [_parcel_feature(area_declared=-1)], barangay="Apokon"
            )
        with self.assertRaises(ProtocolError):
            build_submission(
                "parcels", "current",
                [_parcel_feature("DUP"), _parcel_feature("DUP")],
                barangay="Apokon",
            )

    def test_validate_feature_strips_server_managed_fields(self):
        clean = validate_feature("buildings", _building_feature())
        self.assertNotIn("source_ref", clean["properties"])
        self.assertNotIn("id", clean["properties"])
        self.assertEqual("BLDG-1", clean["properties"]["building_id"])

    def test_validate_feature_requires_geometry_but_allows_blank_attributes(self):
        missing_geom = _building_feature()
        missing_geom["geometry"] = None
        with self.assertRaises(ProtocolError):
            validate_feature("buildings", missing_geom)
        feature = _building_feature(building_id="", barangay_name="", owner_name="")
        clean = validate_feature("buildings", feature)
        self.assertNotIn("building_id", clean["properties"])
        self.assertNotIn("barangay_name", clean["properties"])

    def test_owner_is_optional(self):
        clean_building = validate_feature(
            "buildings", _building_feature(owner_name="")
        )
        self.assertNotIn("owner_name", clean_building["properties"])

        clean_parcel = validate_feature("parcels", _parcel_feature(owner_name=""))
        self.assertNotIn("owner_name", clean_parcel["properties"])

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

    def test_build_submission_sends_the_clup_plan_type(self):
        payload = build_submission(
            "clup", "clup:current", [_clup_feature("Z-1")], plan_type="flup",
        )
        self.assertEqual("flup", payload["plan_type"])

    def test_build_submission_omits_plan_type_when_absent(self):
        payload = build_submission(
            "clup", "clup:current", [_clup_feature("Z-1")],
        )
        self.assertNotIn("plan_type", payload)

    def test_build_submission_ignores_plan_type_for_non_clup(self):
        payload = build_submission(
            "buildings", "buildings:current", [_building_feature("A")],
            plan_type="flup",
        )
        self.assertNotIn("plan_type", payload)

    def test_build_submission_rejects_empty_batch(self):
        with self.assertRaises(ProtocolError):
            build_submission("buildings", "current", [])

    def test_build_submission_sends_the_chosen_version_year(self):
        payload = build_submission(
            "buildings", "current", [_building_feature("A")], year=2027,
        )
        self.assertEqual(2027, payload["year"])

    def test_build_submission_omits_year_when_not_given(self):
        payload = build_submission("buildings", "current", [_building_feature("A")])
        self.assertNotIn("year", payload)

    def test_build_submission_rejects_out_of_range_year(self):
        with self.assertRaises(ProtocolError):
            build_submission(
                "buildings", "current", [_building_feature("A")], year=1800,
            )

    def test_parcel_drawing_mode_defaults_to_barangay(self):
        from gis_sync.core.protocol import parcel_drawing_mode

        self.assertEqual("barangay", parcel_drawing_mode({}))
        self.assertEqual(
            "barangay", parcel_drawing_mode({"parcels": {"drawing_mode": "nonsense"}})
        )

    def test_parcel_drawing_mode_reads_city(self):
        from gis_sync.core.protocol import parcel_drawing_mode

        self.assertEqual(
            "city",
            parcel_drawing_mode({"parcels": {"drawing_mode": "city", "city_name": "X"}}),
        )

    def test_parcel_barangays_read_from_capabilities(self):
        from gis_sync.core.protocol import parcel_barangays

        self.assertEqual([], parcel_barangays({}))
        self.assertEqual(
            ["Alpha", "Beta"],
            parcel_barangays({"parcels": {"barangays": ["Alpha", "Beta", ""]}}),
        )

    def test_city_mode_parcel_submission_needs_no_barangay(self):
        payload = build_submission(
            "parcels", "current", [_parcel_feature()], city_mode=True,
        )
        self.assertNotIn("barangay", payload)

    def test_barangay_mode_parcel_submission_still_requires_barangay(self):
        with self.assertRaises(ProtocolError):
            build_submission("parcels", "current", [_parcel_feature()])

    def test_features_fingerprint_is_stable_and_order_independent(self):
        a = _building_feature("A")
        b = _building_feature("B")
        self.assertEqual(
            features_fingerprint([a, b]), features_fingerprint([b, a])
        )
        # Key ordering within properties must not change the hash.
        reordered = {
            "type": "Feature",
            "geometry": a["geometry"],
            "properties": dict(reversed(list(a["properties"].items()))),
        }
        self.assertEqual(
            features_fingerprint([a]), features_fingerprint([reordered])
        )

    def test_features_fingerprint_changes_with_content(self):
        base = features_fingerprint([_building_feature("A")])
        self.assertNotEqual(
            base, features_fingerprint([_building_feature("A", owner_name="New")])
        )
        self.assertNotEqual(base, features_fingerprint([]))

    def test_zoning_plan_types_read_from_capabilities(self):
        from gis_sync.core.protocol import zoning_plan_types

        self.assertEqual([], zoning_plan_types({}))
        caps = {"zoning": {"plan_types": [
            {"id": "flup", "label": "Forest Land Use Plan"},
            {"id": "clup", "label": "Comprehensive Land Use Plan"},
            {"id": "zoning", "label": "Zoning Ordinance"},
            {"label": "no id dropped"},
        ]}}
        self.assertEqual(
            [("flup", "Forest Land Use Plan"),
             ("clup", "Comprehensive Land Use Plan"),
             ("zoning", "Zoning Ordinance")],
            zoning_plan_types(caps),
        )

    def test_hazard_categories_read_from_capabilities(self):
        from gis_sync.core.protocol import hazard_categories

        self.assertEqual([], hazard_categories({}))
        caps = {"hazards": {"categories": [
            {"id": "flood", "label": "Flood"},
            {"id": "landslide", "label": "Landslide"},
            {"label": "missing id"},
        ]}}
        self.assertEqual(
            [("flood", "Flood"), ("landslide", "Landslide")],
            hazard_categories(caps),
        )

    def test_boundaries_capability_reports_availability_and_color(self):
        self.assertEqual((False, DEFAULT_BOUNDARY_COLOR), boundaries_capability({}))
        self.assertEqual(
            (False, DEFAULT_BOUNDARY_COLOR),
            boundaries_capability({"boundaries": {"available": False}}),
        )
        self.assertEqual(
            (True, "#534AB7"),
            boundaries_capability({"boundaries": {"available": True, "color": "#534AB7"}}),
        )
        # Available but no/invalid color falls back to the Central Hub default.
        self.assertEqual(
            (True, DEFAULT_BOUNDARY_COLOR),
            boundaries_capability({"boundaries": {"available": True}}),
        )

    def test_submission_revision_builds_dataset_year_version(self):
        self.assertEqual(
            "business_permits:2023:8",
            submission_revision("business_permits", {"year": 2023, "version": 8}),
        )
        self.assertIsNone(submission_revision("buildings", {"version": 8}))
        self.assertIsNone(submission_revision("buildings", "nope"))

    def test_identity_field(self):
        self.assertEqual("building_id", identity_field("buildings"))
        self.assertEqual("parcel_id", identity_field("parcels"))
        self.assertIsNone(identity_field("nope"))

    def test_colored_datasets_keep_classification_color_metadata(self):
        for dataset, feature in (
            ("clup", _clup_feature(classification_color="#17A2B8")),
            ("parcels", _parcel_feature(classification_color="#17A2B8")),
        ):
            clean = validate_feature(dataset, feature)
            self.assertEqual("#17A2B8", clean["properties"]["classification_color"])
        # Buildings are not colored by category, so the metadata is dropped.
        building = validate_feature(
            "buildings", _building_feature(classification_color="#17A2B8")
        )
        self.assertNotIn("classification_color", building["properties"])

    def test_revision_year(self):
        self.assertEqual(2019, revision_year("clup:2019:6"))
        self.assertIsNone(revision_year("current"))
        self.assertIsNone(revision_year("clup:bad:6"))
        self.assertIsNone(revision_year(None))

    def test_identifier_default_expression(self):
        for dataset in ("parcels", "buildings", "clup", "hazards",
                        "business_permits"):
            self.assertIsNone(identifier_default_expression(dataset))

    def test_build_diff_submission_shapes_added_updated_deleted(self):
        payload = build_diff_submission(
            "buildings", "buildings:2023:1",
            added=[_building_feature("A")],
            updated=[_building_feature("B")],
            deleted=["C", " C ", "", "A"],  # dedup, drop blank, drop write-conflict
        )
        self.assertEqual("buildings:2023:1", payload["base_revision"])
        diff = payload["diff"]
        self.assertEqual(["A"], [f["properties"]["building_id"] for f in diff["added"]])
        self.assertEqual(["B"], [f["properties"]["building_id"] for f in diff["updated"]])
        self.assertEqual(["C"], diff["deleted"])  # "A" dropped: it is written
        self.assertEqual(3, diff_change_count(payload))
        # Lineage still stripped on diff features.
        self.assertNotIn("source_ref", diff["added"][0]["properties"])

    def test_build_diff_submission_rejects_empty_change(self):
        with self.assertRaises(ProtocolError):
            build_diff_submission("buildings", "buildings:2023:1", [], [], [])

    def test_build_diff_submission_rejects_duplicate_identity(self):
        with self.assertRaises(ProtocolError):
            build_diff_submission(
                "buildings", "buildings:2023:1",
                added=[_building_feature("A")], updated=[_building_feature("A")],
                deleted=[],
            )

    def test_summarize_submission_result(self):
        draft_id, status, accepted, message = summarize_submission_result(
            {"draft_id": "D-9", "status": "pending", "accepted": 3, "message": "ok"}
        )
        self.assertEqual(("D-9", "pending", 3, "ok"), (draft_id, status, accepted, message))
        with self.assertRaises(ProtocolError):
            summarize_submission_result("nope")


if __name__ == "__main__":
    unittest.main()
