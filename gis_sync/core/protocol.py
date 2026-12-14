"""Pure-Python validation for the Central Hub v1 desktop contract."""

import hashlib
import json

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
        "lot_number",
        "block_number",
        "survey_plan_number",
        "title_type",
        "title_number",
        "owner_name",
        "barangay_name",
        "land_class",
        "area_declared",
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
        "barangay_name", "address_line", "category", "line_of_business",
    ),
}
REQUIRED_FIELDS = {
    "parcels": ("year",),
    "buildings": ("barangay_name", "year"),
    "clup": ("year",),
    "hazards": ("hazard_type", "year"),
    "business_permits": (
        "registered_name", "barangay_name", "address_line"
    ),
}
IDENTITY_FIELDS = {
    "parcels": "parcel_id", "buildings": "building_id", "clup": "zone_id",
    "hazards": "hazard_id", "business_permits": "account_number",
}
NON_NEGATIVE_FIELDS = {
    "parcels": ("area_declared", "assessed_value", "year"),
    "buildings": ("height_m", "levels", "year"),
    "clup": ("year",),
    "hazards": ("year",),
    "business_permits": ("year_started", "year_ended"),
}

# Datasets whose stable identifier is an internal code the plugin may generate,
# with the short prefix to use. Datasets absent here (e.g. ``parcels``) carry a
# real external identifier that must be typed, so they are never auto-filled.
AUTO_IDENTIFIER_PREFIX = {}

# Datasets whose zones are colored per category, with the attribute that names the
# category. On load the plugin colors by it (mirroring the web map); on save the
# color travels back as ``classification_color`` so the server keeps each LGU's
# category colors. Business permits color as one flat layer, so are not listed.
CLASSIFICATION_FIELD = {
    "clup": "classification",
    "hazards": "hazard_type",
    "parcels": "land_class",
}

# Datasets colored on the outline (not a filled symbol). Parcels read as an
# outline-by-land_class map in Central Hub, so QGIS matches that.
OUTLINE_CATEGORY_DATASETS = ("parcels",)


def classification_field(dataset):
    """The attribute a dataset's features are colored by, or None if uncolored."""
    return CLASSIFICATION_FIELD.get(dataset)

# Presentation metadata is kept in core so the QGIS adapter and UI use the same
# submission contract. ``kind`` is deliberately toolkit-neutral.
FIELD_DEFINITIONS = {
    "parcels": (
        ("parcel_id", "Parcel ID", "text", True),
        ("pin", "Property Index Number (PIN)", "text", False),
        ("lot_number", "Lot Number", "text", False),
        ("block_number", "Block Number", "text", False),
        ("survey_plan_number", "Survey Plan", "text", False),
        ("title_type", "Title Type", "text", False),
        ("title_number", "Title Number", "text", False),
        ("owner_name", "Owner", "text", False),
        ("barangay_name", "Barangay", "text", True),
        ("flup_land_use", "FLUP", "readonly", False),
        ("clup_land_use", "CLUP", "readonly", False),
        ("zoning_ordinance", "Zoning Ordinance", "readonly", False),
        # Parcel land classification is retained for lossless round trips and
        # map styling, but staff manage planned land use in the CLUP dataset.
        ("land_class", "Land Classification", "hidden", False),
        ("area_auto_sqm", "Auto Area (m²)", "readonly", False),
        ("area_declared", "Declared Area (m²)", "decimal", False),
        ("assessed_value", "Assessed Value", "decimal", False),
        ("year", "Data Year", "readonly", True),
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
        ("zone_code", "Zone Code", "readonly", False),
        ("zone_name", "Zone Name", "zoning_classification", False),
        ("classification", "Classification", "hidden", False),
        ("ordinance_no", "Ordinance No.", "text", False),
        ("year", "Plan Year", "readonly", True),
        ("remarks", "Remarks", "multiline", False),
    ),
    "hazards": (
        ("hazard_id", "Hazard ID", "text", True),
        ("classification_code", "Classification", "hazard_classification", True),
        ("hazard_type", "Hazard Type", "hidden", True),
        ("severity", "Severity", "hidden", False),
        ("classification_name", "Classification Name", "hidden", False),
        ("classification_color", "Classification Color", "hidden", False),
        ("source_agency", "Source Agency", "text", False),
        ("barangay_name", "Barangay", "text", False),
        ("year", "Data Year", "readonly", True),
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
        ("category", "Category", "choice", False),
        ("line_of_business", "Line of Business", "text", False),
    ),
}

# Canonical value/label pairs used by Central Hub API v1. Newer servers may
# override these through ``field_options`` in capabilities, avoiding a plugin
# release when a controlled vocabulary changes.
FIELD_OPTIONS = {
    "parcels": {
        "land_use": tuple((v, v) for v in (
            "Residential", "Commercial", "Agricultural", "Industrial",
            "Institutional", "Open space", "Mixed use", "Other",
        )),
        "classification": tuple((v, v) for v in (
            "Residential", "Commercial", "Agricultural", "Industrial", "Special",
        )),
    },
    "clup": {
        "classification": tuple((v, v) for v in (
            "Residential", "Commercial", "Agricultural", "Industrial", "Special",
        )),
    },
    "hazards": {
        "hazard_type": tuple((v, v) for v in (
            "Flood", "Landslide", "Storm surge", "Earthquake", "Volcanic", "Fire", "Other",
        )),
        "severity": tuple((v, v) for v in ("Low", "Moderate", "High", "Very high")),
    },
    "business_permits": {
        "ownership_type": (
            ("sole", "Sole proprietorship"), ("opc", "One-person corporation"),
            ("partnership", "Partnership"), ("corporation", "Corporation"),
            ("cooperative", "Cooperative"),
            ("association", "Association or foundation"),
        ),
        "office_type": (
            ("main", "Main or principal office"), ("branch", "Branch"),
            ("admin", "Administrative office"), ("sales", "Sales office"),
            ("showroom", "Showroom"), ("warehouse", "Warehouse"),
            ("virtual", "Virtual office"),
        ),
        "status": tuple((v, v.title()) for v in (
            "active", "closed", "transferred", "retired",
        )),
        "category": (
            ("cafe", "Cafe or coffee shop"),
            ("restaurant", "Restaurant or food service"), ("bakery", "Bakery"),
            ("grocery", "Grocery or sari-sari store"), ("retail", "General retail"),
            ("pharmacy", "Pharmacy or drugstore"),
            ("health", "Clinic or health service"), ("lodging", "Hotel or lodging"),
            ("finance", "Bank or financial service"),
            ("education", "School or training"),
            ("automotive", "Automotive or repair"), ("fuel", "Fuel station"),
            ("manufacturing", "Manufacturing"), ("warehouse", "Warehouse"),
            ("professional", "Office or professional service"),
            ("agriculture", "Agriculture"),
            ("entertainment", "Entertainment"), ("other", "Other"),
        ),
    },
}


def business_categories():
    """The business permit category codes, in form order (also the marker names)."""
    return tuple(value for value, _label in FIELD_OPTIONS["business_permits"]["category"])


def dataset_fields(dataset):
    """Return toolkit-neutral editable field definitions for a dataset."""
    return FIELD_DEFINITIONS.get(dataset, ())


def field_options(capabilities, dataset):
    """Return choices, preferring values advertised by Central Hub."""
    result = dict(FIELD_OPTIONS.get(dataset, {}))
    advertised = capabilities.get("field_options") if isinstance(capabilities, dict) else None
    rows = advertised.get(dataset) if isinstance(advertised, dict) else None
    if not isinstance(rows, dict):
        return result
    for field, choices in rows.items():
        if not isinstance(choices, list):
            continue
        clean = []
        for choice in choices:
            if not isinstance(choice, dict) or choice.get("value") is None:
                continue
            value = str(choice["value"])
            clean.append((value, str(choice.get("label") or value)))
        if clean:
            result[str(field)] = tuple(clean)
    return result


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


def published_version_history(rows):
    """Return the current published revision and its published history.

    Central Hub marks the live revision with ``published=true``. Older rows can
    carry ``published=false`` after they are superseded, even though they remain
    valid historical publications. Rows newer than the live revision are
    working versions and must not be exposed by the desktop client.
    """
    if not isinstance(rows, list):
        return []
    valid = [
        row for row in rows
        if isinstance(row, dict)
        and row.get("year") is not None
        and row.get("version") is not None
        and row.get("revision")
    ]
    current = [row for row in valid if row.get("published") is True]
    if not current:
        return []
    ceiling = max(current, key=lambda row: (row["year"], row["version"]))
    ceiling_key = (ceiling["year"], ceiling["version"])
    history = [
        row for row in valid
        if (row["year"], row["version"]) <= ceiling_key
    ]
    return sorted(
        history, key=lambda row: (row["year"], row["version"]), reverse=True
    )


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


PARCEL_MODE_BARANGAY = "barangay"
PARCEL_MODE_CITY = "city"


# Barangay boundary line color on the Central Hub web maps; the plugin falls
# back to it so the reference overlay matches even on an older server that does
# not advertise a color.
DEFAULT_BOUNDARY_COLOR = "#534AB7"

# Default Central Hub server URL the sign-in settings restore to when the user
# resets them. A loopback development URL is a permitted server (see
# ``is_allowed_server_url``); installations override it from the settings view.
DEFAULT_SERVER_URL = "http://127.0.0.1:8000/"


def boundaries_capability(capabilities):
    """Return ``(available, color)`` for the barangay boundaries overlay.

    A server that does not advertise ``boundaries`` is treated as not offering
    the overlay; when it does, a missing/invalid color falls back to the Central
    Hub default violet so the overlay still matches the web maps.
    """
    if not isinstance(capabilities, dict):
        return False, DEFAULT_BOUNDARY_COLOR
    info = capabilities.get("boundaries")
    if not isinstance(info, dict) or not info.get("available"):
        return False, DEFAULT_BOUNDARY_COLOR
    color = info.get("color")
    if not isinstance(color, str) or not color.strip():
        color = DEFAULT_BOUNDARY_COLOR
    return True, color.strip()


def parcel_drawing_mode(capabilities):
    """How the server wants parcels drawn: 'barangay' (default) or 'city'.

    In 'city' mode one version covers the whole LGU, so QGIS collects only a
    year/version and sends no barangay; the server keys the version under the
    city name. Unknown/absent values fall back to the barangay workflow.
    """
    if not isinstance(capabilities, dict):
        return PARCEL_MODE_BARANGAY
    parcels = capabilities.get("parcels")
    if not isinstance(parcels, dict):
        return PARCEL_MODE_BARANGAY
    mode = parcels.get("drawing_mode")
    return PARCEL_MODE_CITY if mode == PARCEL_MODE_CITY else PARCEL_MODE_BARANGAY


def zoning_plan_types(capabilities):
    """Return ``[(id, label), ...]`` plan types for Land Use & Zoning.

    FLUP / CLUP / Zoning Ordinance each version as their own layer; the QGIS
    Download picker offers one at a time. An older server that does not advertise
    them yields an empty list, so the picker simply stays hidden.
    """
    if not isinstance(capabilities, dict):
        return []
    zoning = capabilities.get("zoning")
    if not isinstance(zoning, dict):
        return []
    rows = zoning.get("plan_types")
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows:
        if isinstance(row, dict) and row.get("id"):
            result.append((str(row["id"]), str(row.get("label") or row["id"])))
    return result


def hazard_categories(capabilities):
    """Return hazard model/category choices advertised by Central Hub."""
    if not isinstance(capabilities, dict):
        return []
    hazards = capabilities.get("hazards")
    rows = hazards.get("categories") if isinstance(hazards, dict) else None
    if not isinstance(rows, list):
        return []
    return [
        (str(row["id"]), str(row.get("label") or row["id"]))
        for row in rows if isinstance(row, dict) and row.get("id")
    ]


def parcel_barangays(capabilities):
    """Barangay names the server offers for parcel drawing (barangay mode)."""
    if not isinstance(capabilities, dict):
        return []
    parcels = capabilities.get("parcels")
    if not isinstance(parcels, dict):
        return []
    names = parcels.get("barangays")
    if not isinstance(names, list):
        return []
    return [str(name) for name in names if name]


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


def validate_feature(dataset, feature, choices=None):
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
    if dataset == "business_permits":
        for field in ("year_started", "year_ended"):
            if field not in props:
                continue
            try:
                value = int(props[field])
            except (TypeError, ValueError):
                raise ProtocolError("Field '{0}' must be a whole year.".format(field))
            if value < 1900 or value > 2200:
                raise ProtocolError("Field '{0}' must be between 1900 and 2200.".format(field))
            props[field] = value
        if props.get("year_started") and props.get("year_ended"):
            if props["year_ended"] < props["year_started"]:
                raise ProtocolError("Year ended cannot be earlier than year started.")
        effective_choices = choices or FIELD_OPTIONS[dataset]
        for field, options in effective_choices.items():
            value = props.get(field)
            allowed = set(item[0] for item in options)
            if value is not None and value not in allowed:
                raise ProtocolError("Field '{0}' has an unsupported value.".format(field))
    if dataset in CLASSIFICATION_FIELD:
        # Carry the category's QGIS color through as metadata (not a writable
        # attribute): the server adopts it as the color of that classification so
        # each LGU's own colors persist in Postgres.
        raw_props = feature.get("properties") or {}
        color = raw_props.get("classification_color")
        if isinstance(color, str) and color.strip():
            props["classification_color"] = color.strip()
    return {"type": "Feature", "geometry": geometry, "properties": props}


def build_submission(dataset, base_revision, features, note="", barangay=None,
                     year=None, city_mode=False, plan_type=None, choices=None):
    """Assemble a validated draft-submission payload.

    Enforces the identity rule that matters for a cadastral hub: the stable
    identifier (for example ``parcel_id``) is required and unique within the
    batch, so a draft can never collapse two records onto one id. Parcels save
    per barangay, so a ``barangay`` is required for that dataset.

    ``year`` is the version year chosen on the Create New tab. It is sent as a
    top-level field so the server records the new version under that exact year
    (e.g. business permits), instead of defaulting to the latest version's year.

    ``plan_type`` is the Land Use & Zoning layer kind (FLUP / CLUP / Zoning) for
    the ``clup`` dataset. It is sent as a top-level field so a Forest Land Use
    edit is saved back as FLUP instead of collapsing into CLUP.
    """
    if dataset not in WRITABLE_FIELDS:
        raise ProtocolError("Dataset '{0}' is not writable.".format(dataset))
    if not isinstance(features, list) or not features:
        raise ProtocolError("There are no features to submit.")
    if dataset == "parcels" and not city_mode and not (barangay or "").strip():
        raise ProtocolError("Choose a barangay for this parcel save.")
    if year is not None:
        try:
            year = int(year)
        except (TypeError, ValueError):
            raise ProtocolError("Version year must be a whole number.")
        if year < 1900 or year > 2200:
            raise ProtocolError("Version year must be between 1900 and 2200.")
    identity_field = IDENTITY_FIELDS[dataset]
    validated = []
    seen_ids = set()
    for feature in features:
        clean = validate_feature(dataset, feature, choices=choices)
        if dataset == "parcels" and not city_mode:
            feature_barangay = clean["properties"].get("barangay_name", "").strip()
            if feature_barangay and feature_barangay != barangay.strip():
                raise ProtocolError(
                    "Every parcel must belong to the selected barangay '{0}'.".format(
                        barangay.strip()
                    )
                )
            clean["properties"]["barangay_name"] = barangay.strip()
        identity = clean["properties"].get(identity_field)
        if identity and identity in seen_ids:
            raise ProtocolError(
                "Duplicate {0} '{1}' in this submission.".format(identity_field, identity)
            )
        if identity:
            seen_ids.add(identity)
        validated.append(clean)
    payload = {
        "mode": SUBMISSION_MODE,
        "base_revision": base_revision or "current",
        "note": (note or "").strip(),
        "features": {"type": "FeatureCollection", "features": validated},
    }
    if barangay and barangay.strip():
        payload["barangay"] = barangay.strip()
    if year is not None:
        payload["year"] = year
    if dataset == "clup" and plan_type:
        payload["plan_type"] = plan_type
    return payload


def features_fingerprint(features):
    """Stable content hash of a validated GeoJSON feature list.

    Used to skip a save that would only create an identical next version: the
    plugin compares the fingerprint of the features about to be submitted with
    the one stored when the layer was loaded (or last saved). Geometry and
    writable properties are canonicalized (sorted keys) so key ordering or
    re-loading never shows a false change; feature order is ignored.
    """
    if not isinstance(features, list):
        return None
    canonical = sorted(
        json.dumps(
            {
                "geometry": feature.get("geometry"),
                "properties": feature.get("properties") or {},
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        for feature in features
    )
    digest = hashlib.sha256()
    digest.update(json.dumps(canonical, separators=(",", ":")).encode("utf-8"))
    return digest.hexdigest()


def submission_revision(dataset, result):
    """The revision string for the version a save just created, or None.

    The server returns the new ``year``/``version``; the plugin rebuilds the
    canonical ``<dataset>:<year>:<version>`` revision so the loaded layer can be
    renamed and re-pointed at the version it now represents.
    """
    if not isinstance(result, dict):
        return None
    year = result.get("year")
    version = result.get("version")
    if year is None or version is None:
        return None
    return "{0}:{1}:{2}".format(dataset, year, version)


# Datasets that save incrementally (only edited/added/deleted features) rather
# than re-sending the whole layer. Buildings can be millions of footprints, so a
# whole-layer POST is infeasible; the server copies the base version forward and
# applies this diff. Keep in step with the server's DIFF_DATASETS.
DIFF_DATASETS = ("buildings",)


def build_diff_submission(dataset, base_revision, added, updated, deleted, note=""):
    """Assemble an incremental save: added/updated features + deleted ids.

    ``added`` and ``updated`` are GeoJSON features (validated like a snapshot
    save); ``deleted`` is a list of stable identifiers. Raises ``ProtocolError``
    when there is nothing to save, so the UI can report "no changes".
    """
    if dataset not in WRITABLE_FIELDS:
        raise ProtocolError("Dataset '{0}' is not writable.".format(dataset))
    identity_field = IDENTITY_FIELDS[dataset]
    seen = set()
    clean_added, clean_updated = [], []
    for group, out in ((added or [], clean_added), (updated or [], clean_updated)):
        for feature in group:
            clean = validate_feature(dataset, feature)
            identity = clean["properties"].get(identity_field)
            if identity and identity in seen:
                raise ProtocolError(
                    "Duplicate {0} '{1}' in this save.".format(identity_field, identity)
                )
            if identity:
                seen.add(identity)
            out.append(clean)
    clean_deleted, seen_deleted = [], set()
    for value in deleted or []:
        text = "" if value is None else str(value).strip()
        if not text or text in seen or text in seen_deleted:
            continue
        seen_deleted.add(text)
        clean_deleted.append(text)
    if not (clean_added or clean_updated or clean_deleted):
        raise ProtocolError("There are no changes to save.")
    return {
        "mode": SUBMISSION_MODE,
        "base_revision": base_revision or "current",
        "note": (note or "").strip(),
        "diff": {
            "added": clean_added, "updated": clean_updated, "deleted": clean_deleted
        },
    }


def identity_field(dataset):
    """The stable identifier field for a dataset (e.g. ``building_id``)."""
    return IDENTITY_FIELDS.get(dataset)


def revision_year(revision):
    """The version year from a ``<dataset>:<year>:<version>`` revision, or None.

    ``current`` and any other non-canonical revision yields ``None`` so callers
    fall back to no default rather than guessing a year.
    """
    parts = str(revision or "").split(":")
    if len(parts) == 3:
        try:
            return int(parts[1])
        except (TypeError, ValueError):
            return None
    return None


def identifier_default_expression(dataset):
    """A QGIS default-value expression that auto-generates a unique stable id.

    Returns ``None`` for datasets whose identifier is external and must be typed.
    The expression yields e.g. ``ZN-1A2B3C4D``: a drawn feature is never left
    without the required unique id, and two features never collide (the suffix is
    the first eight hex characters of a fresh UUID). Kept here, not in the QGIS
    adapter, so the identifier format stays a core protocol decision.
    """
    prefix = AUTO_IDENTIFIER_PREFIX.get(dataset)
    if not prefix:
        return None
    return (
        "'{0}-' || upper(left(regexp_replace(uuid(), '[^0-9a-fA-F]', ''), 8))"
        .format(prefix)
    )


def diff_change_count(payload):
    """Total added + updated + deleted in a diff submission payload."""
    diff = payload.get("diff") or {}
    return (
        len(diff.get("added", []))
        + len(diff.get("updated", []))
        + len(diff.get("deleted", []))
    )


def summarize_submission_result(payload):
    """Turn a submission response into (draft_id, status, message)."""
    if not isinstance(payload, dict):
        raise ProtocolError("Central Hub returned an invalid submission response.")
    draft_id = payload.get("draft_id") or payload.get("id")
    status = payload.get("status") or "pending"
    accepted = payload.get("accepted")
    if accepted is None:
        accepted = len((payload.get("features") or {}).get("features", [])) or None
    message = payload.get("message") or "Saved to Central Hub."
    return draft_id, status, accepted, message
