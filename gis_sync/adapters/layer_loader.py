"""Create QGIS memory layers from Central Hub GeoJSON without plaintext temp files."""

import json

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsField,
    QgsJsonUtils,
    QgsProject,
    QgsVectorLayer,
)


def _field_type(value):
    if isinstance(value, bool):
        return QVariant.Bool
    if isinstance(value, int):
        return QVariant.LongLong
    if isinstance(value, float):
        return QVariant.Double
    return QVariant.String


def load_feature_collection(name, collection):
    features = collection.get("features", [])
    geometry_name = "None"
    for item in features:
        geometry_name = (item.get("geometry") or {}).get("type") or "None"
        if geometry_name != "None":
            break
    layer = QgsVectorLayer("{0}?crs=EPSG:4326".format(geometry_name), name, "memory")
    provider = layer.dataProvider()
    properties = [item.get("properties") or {} for item in features]
    keys = sorted(set(key for row in properties for key in row))
    samples = {}
    for row in properties:
        for key, value in row.items():
            if key not in samples and value is not None:
                samples[key] = value
    provider.addAttributes([QgsField(key, _field_type(samples.get(key))) for key in keys])
    layer.updateFields()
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
