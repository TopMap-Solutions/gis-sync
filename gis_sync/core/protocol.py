"""Pure-Python validation for the Central Hub v1 desktop contract."""

try:
    from urllib.parse import urlparse
except ImportError:  # pragma: no cover
    from urlparse import urlparse

SUPPORTED_API_MAJOR = 1
DATASETS = ("parcels", "clup", "buildings", "hazards", "business_permits")

# Server-advertised write mode the plugin speaks. Any other value disables the
# submission UI rather than guessing at an unknown write contract.
SUBMISSION_MODE = "versioned-draft"

# Fields the plugin is allowed to send back for each dataset. Server-managed
# lineage (``id``, ``source_ref``, revision bookkeeping) is deliberately
# excluded so an edited layer can never overwrite provenance.
WRITABLE_FIELDS = {
    "parcels": (
        "parcel_id",
        "pin",
        "arp_no",
        "title_no",
        "owner_name",
        "barangay_name",
        "land_use",
        "classification",
        "area_sqm",
        "assessed_value",
        "year",
        "remarks",
    ),
    "buildings": (
        "building_id",
        "name",
        "building_type",
        "amenity",
        "shop",
        "owner_name",
        "barangay_name",
        "height_m",
        "levels",
        "year",
    ),
    "clup": (
        "zone_id", "zone_code", "zone_name", "classification",
        "ordinance_no", "year", "remarks",
    ),
    "hazards": (
        "hazard_id", "hazard_type", "severity", "source_agency",
        "barangay_name", "year", "remarks",
    ),
    "business_permits": (
        "account_number", "registered_name", "trade_name", "ownership_type",
        "office_type", "status", "year_started", "year_ended",
        "barangay_name", "address_line",
    ),
}
REQUIRED_FIELDS = {
    "parcels": ("parcel_id", "owner_name", "barangay_name", "year"),
    "buildings": ("building_id", "owner_name", "barangay_name", "year"),
    "clup": ("zone_id", "zone_name", "year"),
    "hazards": ("hazard_id", "hazard_type", "year"),
    "business_permits": (
        "account_number", "registered_name", "barangay_name", "address_line"
    ),
}
NON_NEGATIVE_FIELDS = {
    "parcels": ("area_sqm", "assessed_value", "year"),
    "buildings": ("height_m", "levels", "year"),
    "clup": ("year",),
    "hazards": ("year",),
    "business_permits": ("year_started", "year_ended"),
}

# Presentation metadata is kept in core so the QGIS adapter and UI use the same
# submission contract. ``kind`` is deliberately toolkit-neutral.
FIELD_DEFINITIONS = {
    "parcels": (
        ("parcel_id", "Parcel ID", "text", True),
        ("pin", "Property Index Number (PIN)", "text", False),
        ("arp_no", "ARP / Tax Declaration No.", "text", False),
        ("title_no", "Title No.", "text", False),
        ("owner_name", "Owner / Administrator", "text", True),
        ("barangay_name", "Barangay", "text", True),
        ("land_use", "Actual Land Use", "choice", False),
        ("classification", "Property Classification", "choice", False),
        ("area_sqm", "Area (m²)", "decimal", False),
        ("assessed_value", "Assessed Value", "decimal", False),
        ("year", "Data Year", "integer", True),
        ("remarks", "Remarks", "multiline", False),
    ),
    "buildings": tuple(
        (name, name.replace("_", " ").title(),
         "decimal" if name in ("height_m", "levels") else
         "integer" if name == "year" else "text",
         name in REQUIRED_FIELDS["buildings"])
        for name in WRITABLE_FIELDS["buildings"]
    ),
    "clup": (
        ("zone_id", "Zone ID", "text", True),
        ("zone_code", "Zone Code", "text", False),
        ("zone_name", "Zone Name", "text", True),
        ("classification", "Classification", "choice", False),
        ("ordinance_no", "Ordinance No.", "text", False),
        ("year", "Plan Year", "integer", True),
        ("remarks", "Remarks", "multiline", False),
    ),
    "hazards": (
        ("hazard_id", "Hazard ID", "text", True),
        ("hazard_type", "Hazard Type", "choice", True),
        ("severity", "Severity", "choice", False),
        ("source_agency", "Source Agency", "text", False),
        ("barangay_name", "Barangay", "text", False),
        ("year", "Data Year", "integer", True),
        ("remarks", "Remarks", "multiline", False),
    ),
    "business_permits": (
        ("account_number", "Account Number", "text", True),
        ("registered_name", "Registered Name", "text", True),
        ("trade_name", "Trade Name", "text", False),
        ("ownership_type", "Ownership Type", "choice", False),
        ("office_type", "Office Type", "choice", False),
        ("status", "Status", "choice", False),
        ("year_started", "Year Started", "integer", False),
        ("year_ended", "Year Ended", "integer", False),
        ("barangay_name", "Barangay", "text", True),
        ("address_line", "Address", "text", True),
    ),
}


def dataset_fields(dataset):
    """Return toolkit-neutral editable field definitions for a dataset."""
    return FIELD_DEFINITIONS.get(dataset, ())


class ProtocolError(ValueError):
    pass


def is_allowed_server_url(value):
    """Require HTTPS except for an explicit local development loopback."""
    try:
        parsed = urlparse(str(value).strip())
    except (TypeError, ValueError):
        return False
    if parsed.scheme == "https" and parsed.hostname:
        return True
    return parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1")


def validate_capabilities(payload):
    if not isinstance(payload, dict):
        raise ProtocolError("Central Hub returned an invalid capabilities document.")
    version = str(payload.get("api_version", ""))
    try:
        major = int(version.split(".", 1)[0])
    except (TypeError, ValueError):
        raise ProtocolError("Central Hub did not report a valid API version.")
    if major != SUPPORTED_API_MAJOR:
        raise ProtocolError(
            "Unsupported Central Hub API version {0}; GIS Sync requires v{1}.x.".format(
                version or "(missing)", SUPPORTED_API_MAJOR
            )
        )
    if payload.get("authentication") != "bearer-jwt":
        raise ProtocolError("Central Hub does not advertise bearer JWT authentication.")
    advertised = payload.get("datasets")
    if not isinstance(advertised, list):
        raise ProtocolError("Central Hub did not advertise a dataset list.")
    result = dict(payload)
    result["datasets"] = [name for name in advertised if name in DATASETS]
    return result


def normalize_catalog(payload, advertised_datasets=None):
    """Normalize the catalog, optionally restricting it to negotiated ids.

    The capabilities document is the server's integration contract.  A catalog
    entry that was not advertised there must not silently become available in
    the UI, even when its id is otherwise known to this plugin.
    """
    rows = payload.get("datasets") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ProtocolError("Central Hub returned an invalid dataset catalog.")
    allowed = set(DATASETS)
    if advertised_datasets is not None:
        if not isinstance(advertised_datasets, (list, tuple, set)):
            raise ProtocolError("Central Hub advertised an invalid dataset list.")
        allowed.intersection_update(advertised_datasets)
    normalized = []
    for row in rows:
        if not isinstance(row, dict) or row.get("id") not in allowed:
            continue
        item = dict(row)
        item.setdefault("name", item["id"].upper() if item["id"] != "clup" else "CLUP")
        item.setdefault("current_revision", None)
        normalized.append(item)
    return normalized


def feature_page(payload):
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ProtocolError("Central Hub returned invalid GeoJSON.")
    features = payload.get("features")
    if not isinstance(features, list):
        raise ProtocolError("Central Hub GeoJSON has no feature list.")
    next_cursor = payload.get("next_cursor")
    if next_cursor is None and isinstance(payload.get("pagination"), dict):
        next_cursor = payload["pagination"].get("next_cursor")
    return features, next_cursor


def merge_feature_pages(pages):
    merged = []
    seen = set()
    for payload in pages:
        features, _cursor = feature_page(payload)
        for feature in features:
            feature_id = feature.get("id")
            if feature_id is None:
                feature_id = (feature.get("properties") or {}).get("id")
            if feature_id is not None and feature_id in seen:
                continue
            if feature_id is not None:
                seen.add(feature_id)
            merged.append(feature)
    return {"type": "FeatureCollection", "features": merged}


# ---------------------------------------------------------------------------
# Write path: versioned draft submissions.
#
# The plugin never writes to the database. It stages edited and new features as
# a draft revision against a known base revision; publication stays a server and
# operator decision. Everything here is pure validation so the rules are tested
# without QGIS or a live server.
# ---------------------------------------------------------------------------


def submission_datasets(capabilities):
    """Return the dataset ids the server accepts draft submissions for.

    A server that does not advertise the versioned-draft workflow yields an
    empty set, which keeps the submission UI disabled.
    """
    if not isinstance(capabilities, dict):
        return set()
    advertised = capabilities.get("submissions")
    if not isinstance(advertised, dict):
        return set()
    if advertised.get("mode") != SUBMISSION_MODE:
        return set()
    datasets = advertised.get("datasets")
    if not isinstance(datasets, list):
        return set()
    return set(name for name in datasets if name in WRITABLE_FIELDS)


def _clean_properties(dataset, raw):
    """Keep only writable fields, dropping empty optionals and unknown keys."""
    allowed = WRITABLE_FIELDS[dataset]
    cleaned = {}
    for key in allowed:
        if key not in raw:
            continue
        value = raw[key]
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        cleaned[key] = value.strip() if isinstance(value, str) else value
    return cleaned


def validate_feature(dataset, feature):
    """Validate and normalize one feature for submission.

    Raises ``ProtocolError`` with a staff-readable message. Returns a GeoJSON
    feature containing only writable properties plus geometry.
    """
    if dataset not in WRITABLE_FIELDS:
        raise ProtocolError("Dataset '{0}' is not writable.".format(dataset))
    if not isinstance(feature, dict):
        raise ProtocolError("A feature must be a GeoJSON object.")
    geometry = feature.get("geometry")
    if not isinstance(geometry, dict) or not geometry.get("type") or not geometry.get(
        "coordinates"
    ):
        raise ProtocolError("Every submitted feature needs a geometry.")
    props = _clean_properties(dataset, feature.get("properties") or {})
    for field in REQUIRED_FIELDS[dataset]:
        if not props.get(field):
            raise ProtocolError(
                "Feature is missing required field '{0}'.".format(field)
            )
    for field in NON_NEGATIVE_FIELDS[dataset]:
        if field in props:
            try:
                number = float(props[field])
            except (TypeError, ValueError):
                raise ProtocolError("Field '{0}' must be a number.".format(field))
            if number < 0:
                raise ProtocolError("Field '{0}' cannot be negative.".format(field))
    if "year" in props:
        try:
            year = int(props["year"])
        except (TypeError, ValueError):
            raise ProtocolError("Field 'year' must be a whole number.")
        if year < 1900 or year > 2200:
            raise ProtocolError("Field 'year' must be between 1900 and 2200.")
        props["year"] = year
    return {"type": "Feature", "geometry": geometry, "properties": props}


def build_submission(dataset, base_revision, features, note=""):
    """Assemble a validated draft-submission payload.

    Enforces the identity rule that matters for a cadastral hub: the stable
    identifier (for example ``parcel_id``) is required and unique within the
    batch, so a draft can never collapse two records onto one id.
    """
    if dataset not in WRITABLE_FIELDS:
        raise ProtocolError("Dataset '{0}' is not writable.".format(dataset))
    if not isinstance(features, list) or not features:
        raise ProtocolError("There are no features to submit.")
    identity_field = REQUIRED_FIELDS[dataset][0]
    validated = []
    seen_ids = set()
    for feature in features:
        clean = validate_feature(dataset, feature)
        identity = clean["properties"].get(identity_field)
        if identity in seen_ids:
            raise ProtocolError(
                "Duplicate {0} '{1}' in this submission.".format(identity_field, identity)
            )
        seen_ids.add(identity)
        validated.append(clean)
    return {
        "mode": SUBMISSION_MODE,
        "base_revision": base_revision or "current",
        "note": (note or "").strip(),
        "features": {"type": "FeatureCollection", "features": validated},
    }


def summarize_submission_result(payload):
    """Turn a submission response into (draft_id, status, message)."""
    if not isinstance(payload, dict):
        raise ProtocolError("Central Hub returned an invalid submission response.")
    draft_id = payload.get("draft_id") or payload.get("id")
    status = payload.get("status") or "pending"
    accepted = payload.get("accepted")
    if accepted is None:
        accepted = len((payload.get("features") or {}).get("features", [])) or None
    message = payload.get("message") or "Draft submitted for review."
    return draft_id, status, accepted, message
