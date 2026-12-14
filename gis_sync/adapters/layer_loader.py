"""Create QGIS memory layers from Central Hub GeoJSON without plaintext temp files."""

import json
import os

from qgis.PyQt.QtCore import Qt, QVariant
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDefaultValue,
    QgsFeature,
    QgsFeatureRequest,
    QgsField,
    QgsFieldConstraints,
    QgsEditorWidgetSetup,
    QgsFillSymbol,
    QgsMarkerSymbol,
    QgsRendererCategory,
    QgsRuleBasedRenderer,
    QgsSingleSymbolRenderer,
    QgsSimpleFillSymbolLayer,
    QgsSimpleMarkerSymbolLayer,
    QgsSvgMarkerSymbolLayer,
    QgsJsonUtils,
    QgsLineSymbol,
    QgsPalLayerSettings,
    QgsProject,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)

from ..core.protocol import (
    DEFAULT_BOUNDARY_COLOR,
    OUTLINE_CATEGORY_DATASETS,
    classification_field,
    dataset_fields,
    field_options,
    identifier_default_expression,
    identity_field,
)


def _field_type(value):
    if isinstance(value, bool):
        return QVariant.Bool
    if isinstance(value, int):
        return QVariant.LongLong
    if isinstance(value, float):
        return QVariant.Double
    return QVariant.String


def _value_map_config(options):
    """Return the config shape QGIS's real ValueMap widget consumes."""
    return {"map": [{str(label): str(value)} for label, value in options]}


def load_feature_collection(name, collection, dataset=None, default_geometry="None",
                            choices=None, classifications=None):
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
    identity_name = identity_field(dataset)
    if identity_name:
        properties = [
            dict(row, **{identity_name: item.get("id")})
            if not row.get(identity_name) and item.get("id") else row
            for item, row in zip(features, properties)
        ]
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
        _configure_data_entry(
            layer, dataset, schema, choices or field_options({}, dataset),
            classifications=classifications,
        )
        schema_names = set(item[0] for item in schema)
        hidden_table_fields = set()
        for field in layer.fields():
            if field.name() not in schema_names:
                # API metadata is useful for round-tripping but is owned by the
                # server and must not clutter an append/edit attribute form.
                index = layer.fields().indexFromName(field.name())
                layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup("Hidden", {}))
                hidden_table_fields.add(field.name())
        if dataset == "clup":
            # Zone Name is the staff-facing table value. Classification remains
            # an editable form dropdown, but showing both columns repeats the
            # same canonical label for nearly every district.
            hidden_table_fields.add("classification")
        _hide_attribute_table_fields(layer, hidden_table_fields)
        if dataset == "business_permits":
            _apply_business_defaults(layer)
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


def apply_parcel_pin_labels(layer):
    """Label parcel polygons with their Central Hub PIN identifier."""
    field = "pin_id" if layer.fields().indexFromName("pin_id") >= 0 else "pin"
    if layer.fields().indexFromName(field) < 0:
        return
    settings = QgsPalLayerSettings()
    settings.fieldName = field
    settings.enabled = True
    # PINs are useful for close inspection, but become an unreadable wall of
    # text at barangay/city extent.  Show them only at 1:5,000 and closer.
    settings.scaleVisibility = True
    settings.minimumScale = 0
    settings.maximumScale = 5000
    # Keep PINs inside their polygon and let the labeling engine drop labels
    # which do not fit or would collide with a neighbor.
    settings.placement = QgsPalLayerSettings.Horizontal
    settings.fitInPolygonOnly = True
    settings.centroidInside = True
    settings.displayAll = False
    text = QgsTextFormat()
    text.setColor(QColor("#1f2937"))
    text.setSize(8)
    buffer = QgsTextBufferSettings()
    buffer.setEnabled(True)
    buffer.setSize(1)
    buffer.setColor(QColor("#ffffff"))
    text.setBuffer(buffer)
    settings.setFormat(text)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)
    layer.triggerRepaint()


def apply_edit_defaults(layer, dataset, year=None):
    """Auto-fill the fields staff should not retype on every drawn feature.

    ``year`` (the loaded/created version year) becomes the default for the
    ``year`` column, so a new feature joins the same plan year instead of being
    left NULL. For datasets with an internal identifier (e.g. ``clup``'s
    ``zone_id``) the required unique id is auto-generated, so the attribute form
    opens filled rather than showing a NULL the server would reject. The format
    decisions stay in ``core``; this only binds them to QGIS default values.
    """
    if year is not None:
        year_index = layer.fields().indexFromName("year")
        if year_index >= 0:
            layer.setDefaultValueDefinition(year_index, QgsDefaultValue(str(int(year))))
    if dataset == "parcels":
        area_index = layer.fields().indexFromName("area_auto_sqm")
        if area_index >= 0:
            layer.setDefaultValueDefinition(
                area_index,
                QgsDefaultValue(
                    "area(transform($geometry, 'EPSG:4326', 'EPSG:3857'))",
                    True,
                ),
            )
    expression = identifier_default_expression(dataset)
    if expression:
        id_name = identity_field(dataset)
        id_index = layer.fields().indexFromName(id_name) if id_name else -1
        if id_index >= 0:
            layer.setDefaultValueDefinition(id_index, QgsDefaultValue(expression))


def create_empty_dataset_layer(dataset, name=None, year=None, barangay=None,
                               plan_type=None, hazard_category=None, choices=None,
                               classifications=None):
    """Create an editable layer with the dataset contract's geometry and columns.

    ``plan_type`` (FLUP / CLUP / Zoning) is stamped for the ``clup`` dataset so a
    new-from-scratch Forest Land Use layer saves back as FLUP, not CLUP.
    """
    collection = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": None,
        "properties": dict((field[0], None) for field in dataset_fields(dataset)),
    }]}
    layer = load_feature_collection(
        name or "Central Hub · {0} · new layer".format(dataset.upper()),
        collection,
        dataset=dataset,
        default_geometry="Point" if dataset == "business_permits" else "Polygon",
        choices=choices or field_options({}, dataset),
        classifications=classifications,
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
    if dataset == "hazards" and hazard_category:
        category_index = layer.fields().indexFromName("hazard_type")
        if category_index >= 0:
            layer.setDefaultValueDefinition(
                category_index,
                QgsDefaultValue("'{0}'".format(hazard_category.replace("'", "''"))),
            )
        layer.setCustomProperty("gis-sync/hazard_category", hazard_category)
    # Auto-generate the required stable id for every drawn feature (year is
    # already defaulted above when it was provided).
    apply_edit_defaults(layer, dataset)
    if dataset == "business_permits":
        _apply_business_defaults(layer)
        # New business layer draws category markers too, so pins look right at once.
        apply_business_markers(layer, classifications)
    return layer


def _configure_data_entry(layer, dataset, schema, choices, classifications=None):
    """Apply readable aliases and practical QGIS attribute-form widgets."""
    hidden_table_fields = set()
    for name, label, kind, required in schema:
        index = layer.fields().indexFromName(name)
        if index < 0:
            continue
        layer.setFieldAlias(index, label + (" *" if required else ""))
        # Required values are validated before Save.  Do not use QGIS's hard
        # NotNull form constraint here: it disables OK and prevents staff from
        # capturing several geometries before completing their attributes.
        if name in ("parcel_id", "building_id", "zone_id", "hazard_id",
                    "account_number"):
            layer.setFieldConstraint(index, QgsFieldConstraints.ConstraintUnique)
        if name == identity_field(dataset):
            # Existing features retain their opaque GeoJSON identity here. New
            # features leave it blank; Central Hub assigns the UID on acceptance.
            layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup("Hidden", {}))
            continue
        if kind == "hidden":
            layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup("Hidden", {}))
            hidden_table_fields.add(name)
        elif kind == "readonly":
            form_config = layer.editFormConfig()
            form_config.setReadOnly(index, True)
            layer.setEditFormConfig(form_config)
        elif kind == "zoning_classification":
            values = [
                (str(row.get("name")), str(row.get("name")))
                for row in (classifications or []) if row.get("name")
            ]
            if values:
                setup = QgsEditorWidgetSetup("ValueMap", _value_map_config(values))
            else:
                setup = QgsEditorWidgetSetup("UniqueValues", {"Editable": True})
            layer.setEditorWidgetSetup(index, setup)
        elif kind == "hazard_classification":
            values = [
                (str(row.get("name")), str(row.get("code")))
                for row in (classifications or [])
                if row.get("code") and row.get("name")
            ]
            layer.setEditorWidgetSetup(
                index, QgsEditorWidgetSetup(
                    "ValueMap", _value_map_config(values)
                )
            )
        elif name == classification_field(dataset):
            values = [
                (str(row.get("name")), str(row.get("name")))
                for row in (classifications or []) if row.get("name")
            ]
            if values:
                layer.setEditorWidgetSetup(
                    index, QgsEditorWidgetSetup(
                        "ValueMap", _value_map_config(values)
                    )
                )
            else:
                layer.setEditorWidgetSetup(
                    index, QgsEditorWidgetSetup("UniqueValues", {"Editable": True})
                )
        elif kind == "choice":
            values = [(label, value) for value, label in choices.get(name, ())]
            layer.setEditorWidgetSetup(
                index, QgsEditorWidgetSetup("ValueMap", _value_map_config(values))
            )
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
        if name == "year":
            # Version years are selected in the dock. They remain visible for
            # context but cannot drift feature-by-feature in the QGIS table.
            form_config = layer.editFormConfig()
            form_config.setReadOnly(index, True)
            layer.setEditFormConfig(form_config)
    if dataset == "parcels":
        # Older API responses also carry these compatibility aliases. Keep all
        # three values available for round trips, but do not duplicate CLUP-like
        # classification columns in the parcel attribute table.
        hidden_table_fields.update(("land_use", "classification", "land_class"))
    if dataset == "hazards":
        _bind_hazard_classification(layer, classifications or [])
    if dataset == "clup":
        _bind_zoning_classification(layer, classifications or [])
    if hidden_table_fields:
        _hide_attribute_table_fields(layer, hidden_table_fields)


def _hide_attribute_table_fields(layer, field_names):
    """Hide transport/form-only fields without removing round-trip values."""
    names = set(field_names)
    if not names:
        return
    config = layer.attributeTableConfig()
    columns = config.columns()
    for column in columns:
        if column.name in names:
            column.hidden = True
    config.setColumns(columns)
    layer.setAttributeTableConfig(config)


def _hazard_classification_values(row):
    """Return category/severity metadata encoded by a hazard bank term."""
    code = str(row.get("code") or "").lower()
    if code.startswith("flood-"):
        category = "flood"
    elif code.startswith(("lsl-", "landslide-")):
        category = "landslide"
    elif code.startswith(("ss-", "storm-surge-")):
        category = "storm_surge"
    elif code.startswith(("gs-", "ground-shaking-")):
        category = "ground_shaking"
    else:
        category = row.get("category")
    suffix = code.rsplit("-", 1)[-1]
    severity = row.get("severity") or {
        "low": 1, "mod": 2, "moderate": 2, "high": 3, "very-high": 4,
    }.get(suffix, 1)
    return category, severity


def _bind_hazard_classification(layer, classifications):
    """Populate hidden hazard fields when a bank classification is selected."""
    by_code = dict(
        (str(row.get("code")), row)
        for row in classifications if row.get("code")
    )
    code_index = layer.fields().indexFromName("classification_code")
    target_indexes = dict(
        (name, layer.fields().indexFromName(name))
        for name in (
            "hazard_type", "severity", "classification_name",
            "classification_color",
        )
    )
    if code_index < 0 or not by_code:
        return
    updating = [False]

    def populate(feature_id, field_index, value):
        if updating[0] or field_index != code_index:
            return
        row = by_code.get(str(value))
        if row is None:
            return
        category, severity = _hazard_classification_values(row)
        values = {
            "hazard_type": category,
            "severity": severity,
            "classification_name": row.get("name"),
            "classification_color": row.get("color"),
        }
        updating[0] = True
        try:
            for name, new_value in values.items():
                target = target_indexes[name]
                if target >= 0:
                    layer.changeAttributeValue(feature_id, target, new_value)
        finally:
            updating[0] = False

    layer.attributeValueChanged.connect(populate)


def _bind_zoning_classification(layer, classifications):
    """Keep zone code and hidden metadata aligned with the chosen zone name."""
    by_name = dict(
        (str(row.get("name")), row)
        for row in classifications if row.get("name")
    )
    name_index = layer.fields().indexFromName("zone_name")
    targets = dict(
        (name, layer.fields().indexFromName(name))
        for name in ("zone_code", "classification", "classification_color")
    )
    if name_index < 0 or not by_name:
        return
    updating = [False]

    def populate(feature_id, field_index, value):
        if updating[0] or field_index != name_index:
            return
        row = by_name.get(str(value))
        if row is None:
            return
        values = {
            "zone_code": row.get("code"),
            "classification": row.get("name"),
            "classification_color": row.get("color"),
        }
        updating[0] = True
        try:
            for name, new_value in values.items():
                target = targets[name]
                if target >= 0:
                    layer.changeAttributeValue(feature_id, target, new_value)
        finally:
            updating[0] = False

    layer.attributeValueChanged.connect(populate)


def _apply_business_defaults(layer):
    """Avoid nullable enum controls in a newly captured business form."""
    defaults = {
        "ownership_type": "sole",
        "office_type": "main",
        "status": "active",
        "category": "other",
    }
    for name, value in defaults.items():
        index = layer.fields().indexFromName(name)
        if index >= 0:
            layer.setDefaultValueDefinition(
                index, QgsDefaultValue("'{0}'".format(value))
            )


def apply_classification_colors(layer, dataset):
    """Color a dataset's zones by category using the colors Central Hub sent.

    Builds a categorized renderer from each feature's category attribute (e.g.
    ``classification`` for clup, ``hazard_type`` for hazards) and its
    ``classification_color`` so QGIS mirrors the web map's legend colors. The same
    colors then flow back on save (see ``_stamp_classification_colors``), so a new
    category keeps the color staff see in QGIS instead of a server default.
    """
    field = classification_field(dataset)
    if field is None:
        return
    if dataset == "parcels":
        _apply_parcel_outline(layer)
        return
    if dataset == "hazards":
        if _apply_hazard_rules(layer):
            return
    fields = layer.fields()
    if fields.indexFromName(field) < 0 or \
            fields.indexFromName("classification_color") < 0:
        return
    colors = {}
    has_null = False
    for feature in layer.getFeatures():
        name = feature[field]
        color = feature["classification_color"]
        if _is_null(name):
            has_null = True
            continue
        if name in colors:
            continue
        # A newly drawn category has no server color until its first save.
        # Keep it visible with the same neutral gray used by Central Hub's
        # Undefined classification rather than silently omitting its symbol.
        colors[name] = "#9E9E9E" if _is_null(color) else str(color)
    if not colors and not has_null:
        return
    categories = []
    for name, color in colors.items():
        symbol = QgsFillSymbol.createSimple({
            "color": color, "outline_color": "#000000", "outline_width": "0.2",
        })
        categories.append(QgsRendererCategory(name, symbol, str(name)))
    # QGIS does not match a NULL attribute to the empty-string category. Use a
    # real null value so an unfinished/new polygon is visible while staff fill
    # its form instead of looking as though the drawing disappeared.
    null_symbol = QgsFillSymbol.createSimple({
        "color": "#9E9E9E", "outline_color": "#000000", "outline_width": "0.2",
    })
    categories.append(QgsRendererCategory(None, null_symbol, "Unclassified"))
    layer.setRenderer(QgsCategorizedSymbolRenderer(field, categories))
    layer.triggerRepaint()


def _apply_hazard_rules(layer):
    """Nest susceptibility classifications beneath each hazard category."""
    fields = layer.fields()
    required = ("hazard_type", "classification_code", "classification_name",
                "classification_color")
    if any(fields.indexFromName(name) < 0 for name in required):
        return False
    groups = {}
    for feature in layer.getFeatures():
        category = feature["hazard_type"]
        code = feature["classification_code"]
        if _is_null(category) or _is_null(code):
            continue
        category, code = str(category), str(code)
        groups.setdefault(category, {})[code] = {
            "name": str(feature["classification_name"] or code),
            "color": str(feature["classification_color"] or "#9E9E9E"),
        }
    if not groups:
        return False
    renderer = QgsRuleBasedRenderer(QgsFillSymbol.createSimple({
        "color": "#9E9E9E", "outline_color": "#000000", "outline_width": "0.2",
    }))
    root = renderer.rootRule()
    for child in list(root.children()):
        root.removeChild(child)
    labels = {
        "flood": "Flood", "landslide": "Landslide",
        "storm_surge": "Storm Surge", "ground_shaking": "Ground Shaking / Fault",
    }
    for category, classifications in sorted(groups.items()):
        parent = QgsRuleBasedRenderer.Rule(None, label=labels.get(category, category))
        for code, item in sorted(classifications.items()):
            symbol = QgsFillSymbol.createSimple({
                "color": item["color"], "outline_color": "#000000",
                "outline_width": "0.2",
            })
            expression = '"classification_code" = \'{0}\''.format(
                code.replace("'", "''")
            )
            parent.appendChild(QgsRuleBasedRenderer.Rule(
                symbol, filterExp=expression, label=item["name"]
            ))
        root.appendChild(parent)
    layer.setRenderer(renderer)
    layer.triggerRepaint()
    return True


def _apply_parcel_outline(layer):
    """Draw every parcel with no fill and a black-cased orange boundary."""
    symbol = QgsFillSymbol()
    symbol.deleteSymbolLayer(0)
    for color, width in (("#202020", "0.9"), ("#f97316", "0.5")):
        outline = QgsSimpleFillSymbolLayer.create({
            "color": "0,0,0,0",
            "outline_color": color,
            "outline_width": width,
            "outline_style": "solid",
        })
        outline.setBrushStyle(Qt.NoBrush)
        symbol.appendSymbolLayer(outline)
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    layer.triggerRepaint()


def _symbol_color(symbol, outline):
    """The representative hex color of a category symbol (outline or fill)."""
    if symbol is None:
        return None
    if outline and symbol.symbolLayerCount():
        stroke = symbol.symbolLayer(0).strokeColor()
        if stroke.isValid():
            return stroke.name()
    return symbol.color().name()


BUSINESS_MARKERS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "resources", "business_markers",
)
LUCIDE_ICONS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "resources", "lucide_icons",
)
LUCIDE_WHITE_ICONS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "resources", "lucide_icons_white",
)


def apply_business_markers(layer, classifications=None):
    """Show business permits as per-category pin markers, matching the web map.

    Each category draws with its bundled SVG marker (colored to the same palette
    as Central Hub), so staff recognize categories at a glance and a newly drawn
    permit picks up its marker as soon as its category is chosen.
    """
    if layer.fields().indexFromName("category") < 0:
        return
    categories = []
    for row in classifications or []:
        code = str(row.get("code") or "")
        icon = str(row.get("icon") or code)
        if not code:
            continue
        path = os.path.join(LUCIDE_WHITE_ICONS_DIR, icon + ".svg")
        if not os.path.exists(path):
            continue
        color = QColor(str(row.get("color") or "#3F5146"))
        if not color.isValid():
            color = QColor("#3F5146")
        background = QgsSimpleMarkerSymbolLayer.create({
            "name": "circle", "color": color.name(),
            "outline_color": "#ffffff", "outline_width": "0.3", "size": "7",
        })
        svg = QgsSvgMarkerSymbolLayer(path)
        svg.setSize(4)
        symbol = QgsMarkerSymbol()
        symbol.changeSymbolLayer(0, background)
        symbol.appendSymbolLayer(svg)
        categories.append(QgsRendererCategory(
            code, symbol, str(row.get("name") or code)
        ))
    if not categories:
        return
    layer.setRenderer(QgsCategorizedSymbolRenderer("category", categories))
    layer.triggerRepaint()


def _classification_colors(layer, field, outline=False):
    """Map each category value to its categorized-renderer color (hex)."""
    renderer = layer.renderer()
    if not isinstance(renderer, QgsCategorizedSymbolRenderer):
        return {}
    if renderer.classAttribute() != field:
        return {}
    colors = {}
    for category in renderer.categories():
        color = _symbol_color(category.symbol(), outline)
        if color:
            colors[category.value()] = color
    return colors


def _stamp_classification_colors(layer, features):
    """Attach each feature's QGIS category color as ``classification_color``.

    This is how "QGIS owns the color" works for a save: whatever color a zone is
    drawn with in QGIS is the color sent back, so the server can persist that
    category's color in Postgres instead of falling back to a default.
    """
    dataset = layer.customProperty("gis-sync/dataset")
    field = classification_field(dataset)
    if field is None:
        return
    colors = _classification_colors(
        layer, field, outline=dataset in OUTLINE_CATEGORY_DATASETS
    )
    if not colors:
        return
    for feature in features:
        props = feature.get("properties") or {}
        color = colors.get(props.get(field))
        if color:
            props["classification_color"] = color
        feature["properties"] = props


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
    features = [_feature_geojson(feature, field_names, transform) for feature in iterator]
    _stamp_classification_colors(layer, features)
    return features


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
