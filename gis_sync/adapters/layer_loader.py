"""Create QGIS memory layers from Central Hub GeoJSON without plaintext temp files."""

import json

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDefaultValue,
    QgsFeature,
    QgsField,
    QgsFieldConstraints,
    QgsEditorWidgetSetup,
    QgsJsonUtils,
    QgsProject,
    QgsVectorLayer,
)

from ..core.protocol import dataset_fields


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


def create_empty_dataset_layer(dataset, name=None, year=None):
    """Create an editable layer with the dataset contract's geometry and columns."""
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
    features = []
    for feature in iterator:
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
        features.append(
            {"type": "Feature", "geometry": geojson_geometry, "properties": properties}
        )
    return features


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
