"""Create QGIS memory layers from Central Hub GeoJSON without plaintext temp files."""

import json

from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDefaultValue,
    QgsFeature,
    QgsFeatureRequest,
    QgsField,
    QgsFieldConstraints,
    QgsEditorWidgetSetup,
    QgsFillSymbol,
    QgsJsonUtils,
    QgsLineSymbol,
    QgsPalLayerSettings,
    QgsProject,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)

from ..core.protocol import DEFAULT_BOUNDARY_COLOR, dataset_fields


def _field_type(value):
    if isinstance(value, bool):
        return QVariant.Bool
    if isinstance(value, int):
        return QVariant.LongLong
    if isinstance(value, float):
        return QVariant.Double
    return QVariant.String


def load_feature_collection(name, collection, dataset=None, default_geometry="None"):
    features = collection.get("features", [])
    geometry_name = default_geometry
    for item in features:
        detected_geometry = (item.get("geometry") or {}).get("type")
        if detected_geometry:
            geometry_name = detected_geometry
            break
    layer = QgsVectorLayer("{0}?crs=EPSG:4326".format(geometry_name), name, "memory")
    provider = layer.dataProvider()
    properties = [item.get("properties") or {} for item in features]
    schema = dataset_fields(dataset)
    schema_keys = [item[0] for item in schema]
    discovered = sorted(set(key for row in properties for key in row))
    keys = schema_keys + [key for key in discovered if key not in schema_keys]
    samples = {}
    for row in properties:
        for key, value in row.items():
            if key not in samples and value is not None:
                samples[key] = value
    schema_kinds = dict((item[0], item[2]) for item in schema)
    provider.addAttributes([
        QgsField(
            key,
            QVariant.Double if schema_kinds.get(key) == "decimal"
            else QVariant.Int if schema_kinds.get(key) == "integer"
            else _field_type(samples.get(key)),
        )
        for key in keys
    ])
    layer.updateFields()
    if schema:
        _configure_data_entry(layer, schema)
    qgs_features = []
    for item, row in zip(features, properties):
        feature = QgsFeature(layer.fields())
        if item.get("geometry"):
            parsed = QgsJsonUtils.stringToFeatureList(json.dumps(item))
            if parsed:
                feature.setGeometry(parsed[0].geometry())
        feature.setAttributes([row.get(field.name()) for field in layer.fields()])
        qgs_features.append(feature)
    provider.addFeatures(qgs_features)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    return layer


def load_boundary_overlay(collection, color=DEFAULT_BOUNDARY_COLOR,
                          name="Central Hub · Barangay Boundaries"):
    """Load barangay boundaries as a read-only violet reference overlay.

    Matches the Central Hub web maps: a transparent fill with a violet outline
    (or just a violet line for line geometries) and ``barangay_name`` labels.
    The layer is marked read-only so it is never edited or saved back.
    """
    layer = load_feature_collection(name, collection, default_geometry="Polygon")
    _style_boundary(layer, color)
    _label_boundary(layer)
    layer.setReadOnly(True)
    layer.setCustomProperty("gis-sync/boundary", True)
    layer.triggerRepaint()
    return layer


def _style_boundary(layer, color):
    stroke = QColor(color)
    if not stroke.isValid():
        stroke = QColor(DEFAULT_BOUNDARY_COLOR)
    renderer = layer.renderer()
    if renderer is None:
        return
    if layer.geometryType() == 1:  # line
        symbol = QgsLineSymbol.createSimple(
            {"line_color": stroke.name(), "line_width": "0.6"}
        )
    else:
        symbol = QgsFillSymbol.createSimple({
            "color": "0,0,0,0",  # transparent fill, outline only
            "outline_color": stroke.name(),
            "outline_width": "0.6",
        })
    renderer.setSymbol(symbol)


def _label_boundary(layer):
    if layer.fields().indexOf("barangay_name") < 0:
        return
    settings = QgsPalLayerSettings()
    settings.fieldName = "barangay_name"
    settings.enabled = True
    text = QgsTextFormat()
    text.setColor(QColor("#333333"))
    text.setSize(9)
    buffer = QgsTextBufferSettings()
    buffer.setEnabled(True)
    buffer.setSize(1)
    buffer.setColor(QColor("#ffffff"))
    text.setBuffer(buffer)
    settings.setFormat(text)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


def create_empty_dataset_layer(dataset, name=None, year=None, barangay=None,
                               plan_type=None):
    """Create an editable layer with the dataset contract's geometry and columns.

    ``plan_type`` (FLUP / CLUP / Zoning) is stamped for the ``clup`` dataset so a
    new-from-scratch Forest Land Use layer saves back as FLUP, not CLUP.
    """
    collection = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": None,
        "properties": dict((field[0], None) for field in dataset_fields(dataset)),
    }]}
    layer = load_feature_collection(
        name or "Central Hub · {0} · new draft".format(dataset.upper()),
        collection,
        dataset=dataset,
        default_geometry="Point" if dataset == "business_permits" else "Polygon",
    )
    layer.dataProvider().deleteFeatures([feature.id() for feature in layer.getFeatures()])
    layer.updateExtents()
    layer.setCustomProperty("gis-sync/dataset", dataset)
    layer.setCustomProperty("gis-sync/revision", "current")
    layer.setCustomProperty("gis-sync/local-draft", True)
    if year is not None:
        year_index = layer.fields().indexFromName("year")
        if year_index >= 0:
            layer.setDefaultValueDefinition(year_index, QgsDefaultValue(str(int(year))))
        layer.setCustomProperty("gis-sync/year", int(year))
    if barangay:
        # Default every drawn feature to the chosen barangay so the whole layer
        # is one barangay version, and remember it for the save.
        barangay_index = layer.fields().indexFromName("barangay_name")
        if barangay_index >= 0:
            layer.setDefaultValueDefinition(
                barangay_index, QgsDefaultValue("'{0}'".format(barangay.replace("'", "''")))
            )
        layer.setCustomProperty("gis-sync/barangay", barangay)
    if dataset == "clup" and plan_type:
        # Remember which Land Use & Zoning layer this is (FLUP / CLUP / Zoning).
        layer.setCustomProperty("gis-sync/plan_type", plan_type)
    return layer


def _configure_data_entry(layer, schema):
    """Apply readable aliases and practical QGIS attribute-form widgets."""
    choices = {
        "land_use": ["Residential", "Commercial", "Agricultural", "Industrial",
                     "Institutional", "Open space", "Mixed use", "Other"],
        "classification": ["Residential", "Commercial", "Agricultural",
                           "Industrial", "Special"],
        "hazard_type": ["Flood", "Landslide", "Storm surge", "Earthquake",
                        "Volcanic", "Fire", "Other"],
        "severity": ["Low", "Moderate", "High", "Very high"],
        "ownership_type": ["sole", "opc", "partnership", "corporation",
                           "cooperative", "association"],
        "office_type": ["main", "branch", "admin", "sales", "showroom",
                        "warehouse", "virtual"],
        "status": ["active", "closed", "transferred", "retired"],
    }
    for name, label, kind, required in schema:
        index = layer.fields().indexFromName(name)
        if index < 0:
            continue
        layer.setFieldAlias(index, label + (" *" if required else ""))
        if required:
            layer.setFieldConstraint(index, QgsFieldConstraints.ConstraintNotNull)
        if name in ("parcel_id", "building_id", "zone_id", "hazard_id",
                    "account_number"):
            layer.setFieldConstraint(index, QgsFieldConstraints.ConstraintUnique)
        if kind == "choice":
            values = dict((value, value) for value in choices.get(name, []))
            layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup("ValueMap", values))
        elif kind == "multiline":
            layer.setEditorWidgetSetup(
                index, QgsEditorWidgetSetup("TextEdit", {"IsMultiline": True})
            )
        elif kind == "decimal":
            layer.setEditorWidgetSetup(
                index, QgsEditorWidgetSetup(
                    "Range", {"Min": 0.0, "Max": 999999999999.0,
                              "Step": 0.01, "Precision": 2}
                )
            )
        elif kind == "integer":
            layer.setEditorWidgetSetup(
                index, QgsEditorWidgetSetup(
                    "Range", {"Min": 1900, "Max": 2200, "Step": 1, "Precision": 0}
                )
            )


def collect_features(layer, selected_only=False):
    """Export a QGIS layer's features as EPSG:4326 GeoJSON for submission.

    Geometry is reprojected to the common submission CRS so a layer digitized in
    any projection still matches the server contract. Returns a list of GeoJSON
    feature dicts (validation happens in the pure-Python protocol layer).
    """
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    transform = None
    if layer.crs().isValid() and layer.crs() != wgs84:
        transform = QgsCoordinateTransform(
            layer.crs(), wgs84, QgsProject.instance()
        )
    field_names = [field.name() for field in layer.fields()]
    iterator = layer.getSelectedFeatures() if selected_only else layer.getFeatures()
    return [_feature_geojson(feature, field_names, transform) for feature in iterator]


def _layer_transform(layer):
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    if layer.crs().isValid() and layer.crs() != wgs84:
        return QgsCoordinateTransform(layer.crs(), wgs84, QgsProject.instance())
    return None


def _feature_geojson(feature, field_names, transform):
    geometry = feature.geometry()
    if geometry is None or geometry.isEmpty():
        geojson_geometry = None
    else:
        if transform is not None:
            geometry = QgsGeometryTransformer(geometry, transform).result()
        geojson_geometry = json.loads(geometry.asJson())
    properties = {}
    for name in field_names:
        value = feature[name]
        properties[name] = None if _is_null(value) else value
    return {"type": "Feature", "geometry": geojson_geometry, "properties": properties}


def baseline_identity_map(layer, identity_field):
    """Map QGIS feature id -> stable identity for the layer's current features.

    Captured before editing so a later diff can name deleted features (whose
    attributes are gone from the edit buffer by save time). Reads only the
    identity column, no geometry, so it stays cheap on very large layers.
    """
    index = layer.fields().indexOf(identity_field)
    if index < 0:
        return {}
    request = (
        QgsFeatureRequest()
        .setSubsetOfAttributes([index])
        .setFlags(QgsFeatureRequest.NoGeometry)
    )
    return {
        feature.id(): feature[identity_field]
        for feature in layer.getFeatures(request)
    }


def collect_layer_diff(layer, identity_field, baseline_ids):
    """Return ``(added, updated, deleted)`` from a layer's QGIS edit buffer.

    ``added``/``updated`` are GeoJSON features; ``deleted`` is a list of stable
    identities, resolved for removed features through ``baseline_ids``. Only what
    the user actually touched is returned, so the payload stays small regardless
    of the layer's size.
    """
    buffer = layer.editBuffer()
    if buffer is None:
        return [], [], []
    transform = _layer_transform(layer)
    field_names = [field.name() for field in layer.fields()]
    added_map = buffer.addedFeatures()
    changed_fids = set(buffer.changedAttributeValues().keys())
    changed_fids.update(buffer.changedGeometries().keys())
    changed_fids.difference_update(added_map.keys())
    added = [
        _feature_geojson(feature, field_names, transform)
        for feature in added_map.values()
    ]
    updated = []
    for fid in changed_fids:
        feature = layer.getFeature(fid)
        if feature.isValid():
            updated.append(_feature_geojson(feature, field_names, transform))
    id_index = layer.fields().indexOf(identity_field)
    deleted, seen = [], set()

    def _record_deleted(identity):
        if identity in (None, ""):
            return
        text = str(identity)
        if text not in seen:
            seen.add(text)
            deleted.append(text)

    for fid in buffer.deletedFeatureIds():
        _record_deleted(baseline_ids.get(fid))
    # An existing feature whose identity field itself was edited: its old id is
    # gone and must be dropped (the new id arrives via `updated`).
    for fid, attrs in buffer.changedAttributeValues().items():
        if fid not in added_map and id_index in attrs:
            _record_deleted(baseline_ids.get(fid))
    return added, updated, deleted


def _is_null(value):
    try:
        return value is None or (hasattr(value, "isNull") and value.isNull())
    except (AttributeError, TypeError):  # pragma: no cover - defensive
        return value is None


class QgsGeometryTransformer(object):
    """Transform a geometry copy without mutating the source feature."""

    def __init__(self, geometry, transform):
        self._geometry = type(geometry)(geometry)
        self._geometry.transform(transform)

    def result(self):
        return self._geometry
