"""Central Hub connection and dataset synchronization dock."""

import os

from qgis.PyQt.QtCore import QDate, QSettings, Qt
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDockWidget,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QSizePolicy,
    QStyle,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from qgis.core import Qgis, QgsApplication, QgsMapLayer, QgsProject

from ..adapters.api_client import ApiError, CentralHubClient
from ..adapters.layer_loader import (
    collect_features,
    create_empty_dataset_layer,
    load_feature_collection,
)
from ..core.protocol import (
    ProtocolError,
    build_submission,
    feature_page,
    is_allowed_server_url,
    merge_feature_pages,
    normalize_catalog,
    submission_datasets,
    summarize_submission_result,
    validate_capabilities,
)


class GisSyncDock(QDockWidget):
    def __init__(self, iface):
        QDockWidget.__init__(self, "Central Hub GIS Sync", iface.mainWindow())
        self.setObjectName("CentralHubGisSyncDock")
        self.iface = iface
        self.client = None
        self.catalog = []
        self.capabilities = None
        self.writable_datasets = set()
        self.active_layer_id = None
        self._build_ui()

    def _build_ui(self):
        self.setMinimumWidth(340)
        self.resize(390, 720)
        body = QWidget(self)
        body.setObjectName("gisSyncBody")
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QWidget()
        header.setObjectName("brandHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(10, 10, 10, 8)
        header_layout.setSpacing(8)
        logo = QLabel()
        logo.setFixedSize(40, 40)
        logo_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "icon.svg"))
        logo.setPixmap(QPixmap(logo_path).scaled(
            40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation
        ))
        header_layout.addWidget(logo)
        brand = QVBoxLayout()
        brand.setSpacing(1)
        title = QLabel("TopMap Solutions")
        title.setObjectName("brandTitle")
        self.product_label = QLabel("CENTRAL HUB GIS SYNC")
        self.product_label.setObjectName("brandProduct")
        self.product_label.setWordWrap(True)
        brand.addWidget(title)
        brand.addWidget(self.product_label)
        header_layout.addLayout(brand, 1)
        self.disconnect_button = QPushButton("Log out")
        self.disconnect_button.setIcon(
            self.style().standardIcon(QStyle.SP_DialogCloseButton)
        )
        self.disconnect_button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.disconnect_button.clicked.connect(self.disconnect_server)
        self.disconnect_button.setEnabled(False)
        self.disconnect_button.hide()
        header_layout.addWidget(self.disconnect_button, 0, Qt.AlignRight | Qt.AlignVCenter)
        root.addWidget(header)

        scroll = QScrollArea()
        scroll.setObjectName("workflowScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        workflow = QWidget()
        workflow.setObjectName("workflow")
        layout = QVBoxLayout(workflow)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        self.login_section = QGroupBox("Sign in")
        self.login_section.setObjectName("loginCard")
        connection_layout = QVBoxLayout(self.login_section)
        connection_layout.setContentsMargins(8, 8, 8, 8)
        connection_layout.setSpacing(5)
        self.server_edit = QLineEdit()
        self.server_edit.setPlaceholderText("https://central-hub.example")
        self.server_edit.setText(QSettings().value("gis-sync/server-url", ""))
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("Staff username")
        self.password_edit = QLineEdit()
        self.password_edit.setPlaceholderText("Password")
        self.password_edit.setEchoMode(QLineEdit.Password)
        self._add_field(connection_layout, "SERVER URL", self.server_edit)
        self._add_field(connection_layout, "USERNAME", self.username_edit)
        self._add_field(connection_layout, "PASSWORD", self.password_edit)
        self.connect_button = QPushButton("Connect")
        self.connect_button.setObjectName("primaryButton")
        self.connect_button.setIcon(self._icon("/mActionConnect.svg", QStyle.SP_DialogApplyButton))
        self.connect_button.clicked.connect(self.connect_server)
        connection_layout.addWidget(self.connect_button)
        self.google_button = QPushButton("Continue with Google")
        self.google_button.setObjectName("googleButton")
        self.google_button.setEnabled(False)
        self.google_button.setToolTip(
            "Requires a Central Hub OAuth authorization and token-exchange contract."
        )
        self.google_button.hide()
        layout.addWidget(self.login_section)
        layout.setAlignment(Qt.AlignTop)

        self.status_label = QLabel("Not connected")
        self.status_label.setObjectName("statusCard")
        self.status_label.setWordWrap(True)
        self.status_label.hide()

        datasets = QWidget()
        dataset_layout = QFormLayout(datasets)
        dataset_layout.setContentsMargins(8, 8, 8, 8)
        dataset_layout.setFormAlignment(Qt.AlignTop)
        dataset_layout.setLabelAlignment(Qt.AlignLeft)
        dataset_layout.setRowWrapPolicy(QFormLayout.WrapAllRows)
        dataset_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        dataset_layout.setHorizontalSpacing(6)
        dataset_layout.setVerticalSpacing(4)
        self.dataset_combo = QComboBox()
        self.dataset_combo.currentIndexChanged.connect(self._dataset_changed)
        self.revision_combo = QComboBox()
        dataset_label = QLabel("DATASET")
        dataset_label.setBuddy(self.dataset_combo)
        dataset_layout.addRow(dataset_label, self.dataset_combo)
        revision_label = QLabel("PUBLISHED REVISION")
        revision_label.setBuddy(self.revision_combo)
        dataset_layout.addRow(revision_label, self.revision_combo)
        self.load_button = QPushButton("Load dataset into QGIS")
        self.load_button.setObjectName("primaryButton")
        self.load_button.setIcon(self._icon("/mActionAddOgrLayer.svg", QStyle.SP_ArrowDown))
        self.load_button.clicked.connect(self.load_dataset)
        self.load_button.setEnabled(False)
        self._size_action_button(self.load_button)
        self.edit_button = QPushButton("Start editing loaded layer")
        self.edit_button.setObjectName("secondaryButton")
        self.edit_button.setIcon(self.style().standardIcon(QStyle.SP_FileDialogDetailedView))
        self.edit_button.clicked.connect(self.start_editing)
        self.edit_button.setEnabled(False)
        self._size_action_button(self.edit_button)
        dataset_actions = QWidget()
        dataset_actions_layout = QVBoxLayout(dataset_actions)
        dataset_actions_layout.setContentsMargins(0, self._action_gap(), 0, 0)
        dataset_actions_layout.setSpacing(6)
        dataset_actions_layout.addWidget(self.load_button)
        dataset_actions_layout.addWidget(self.edit_button)
        dataset_layout.addRow(dataset_actions)
        create = QWidget()
        create_layout = QVBoxLayout(create)
        create_layout.setContentsMargins(8, 8, 8, 8)
        create_layout.setSpacing(5)
        create_layout.setAlignment(Qt.AlignTop)
        self.create_dataset_combo = QComboBox()
        for dataset_id, label in (
            ("parcels", "Parcels"), ("buildings", "Buildings"),
            ("clup", "CLUP / Zoning"), ("hazards", "Hazards"),
            ("business_permits", "Business Permits"),
        ):
            self.create_dataset_combo.addItem(label, dataset_id)
        self.create_dataset_combo.currentIndexChanged.connect(self._create_dataset_changed)
        self._add_field(create_layout, "DATASET TYPE", self.create_dataset_combo)
        self.year_spin = QSpinBox()
        self.year_spin.setRange(1900, 2200)
        self.year_spin.setValue(QDate.currentDate().year())
        self.year_spin.setToolTip("Year represented by this dataset revision")
        self._add_field(create_layout, "DATA YEAR", self.year_spin)
        self.new_parcel_button = QPushButton("New parcels layer")
        self.new_parcel_button.setObjectName("secondaryButton")
        self.new_parcel_button.setIcon(
            self._icon("/mActionNewVectorLayer.svg", QStyle.SP_FileIcon)
        )
        self.new_parcel_button.clicked.connect(self.create_entry_layer)
        self._size_action_button(self.new_parcel_button)
        self.add_parcel_button = QPushButton("Add parcel")
        self.add_parcel_button.setObjectName("primaryButton")
        self.add_parcel_button.setIcon(
            self._icon("/mActionCapturePolygon.svg", QStyle.SP_FileDialogNewFolder)
        )
        self.add_parcel_button.clicked.connect(self.add_entry_feature)
        self.add_parcel_button.setEnabled(False)
        self._size_action_button(self.add_parcel_button)
        create_actions = QVBoxLayout()
        create_actions.setSpacing(6)
        create_actions.addWidget(self.new_parcel_button)
        create_actions.addWidget(self.add_parcel_button)
        create_layout.addSpacing(self._action_gap())
        create_layout.addLayout(create_actions)
        self._create_dataset_changed()
        self.dataset_section = datasets

        submit = QWidget()
        submit_layout = QVBoxLayout(submit)
        submit_layout.setContentsMargins(8, 8, 8, 8)
        submit_layout.setSpacing(5)
        submit_layout.setAlignment(Qt.AlignTop)
        self.submit_layer_combo = QComboBox()
        self.submit_layer_combo.currentIndexChanged.connect(self._refresh_submit_state)
        self._add_field(submit_layout, "LAYER", self.submit_layer_combo)
        change_row = QHBoxLayout()
        self.changed_count_label = QLabel("Changed: 0")
        self.changed_count_label.setObjectName("changedCountLabel")
        self.new_count_label = QLabel("New: 0")
        self.new_count_label.setObjectName("newCountLabel")
        change_row.addWidget(self.changed_count_label)
        change_row.addWidget(self.new_count_label)
        change_row.addStretch(1)
        submit_layout.addLayout(change_row)
        scope_row = QHBoxLayout()
        self.all_changes_radio = QRadioButton("All")
        self.all_changes_radio.setChecked(True)
        self.selected_only_check = QRadioButton("Selected")
        scope_row.addWidget(self.all_changes_radio)
        scope_row.addWidget(self.selected_only_check)
        scope_row.addStretch(1)
        submit_layout.addLayout(scope_row)
        self.refresh_layers_button = QPushButton("Refresh")
        self.refresh_layers_button.setObjectName("secondaryButton")
        self.refresh_layers_button.setIcon(
            self._icon("/mActionRefresh.svg", QStyle.SP_BrowserReload)
        )
        self.refresh_layers_button.clicked.connect(self._populate_submit_layers)
        self._size_action_button(self.refresh_layers_button)
        self.submit_button = QPushButton("Save to Central Hub")
        self.submit_button.setObjectName("primaryButton")
        self.submit_button.setIcon(
            self._icon("/mActionSaveEdits.svg", QStyle.SP_DialogApplyButton)
        )
        self.submit_button.setToolTip(
            "Enabled only when Central Hub advertises the versioned submission workflow "
            "for the selected dataset."
        )
        self.submit_button.clicked.connect(self.submit_draft)
        self.submit_button.setEnabled(False)
        self._size_action_button(self.submit_button)
        submit_actions = QVBoxLayout()
        submit_actions.setSpacing(6)
        submit_actions.addWidget(self.refresh_layers_button)
        submit_actions.addWidget(self.submit_button)
        submit_layout.addSpacing(self._action_gap())
        submit_layout.addLayout(submit_actions)
        self.submit_section = submit

        self.workspace_tabs = QTabWidget()
        self.workspace_tabs.setObjectName("workspaceTabs")
        self.workspace_tabs.addTab(
            datasets, self._icon("/mActionAddOgrLayer.svg", QStyle.SP_ArrowDown), "Download"
        )
        self.workspace_tabs.addTab(
            submit, self._icon("/mActionSaveEdits.svg", QStyle.SP_DialogApplyButton), "Save"
        )
        self.workspace_tabs.addTab(
            create, self._icon("/mActionCapturePolygon.svg", QStyle.SP_FileDialogNewFolder),
            "Create / Entry",
        )
        layout.addWidget(self.workspace_tabs)

        self.authenticated_widgets = (
            self.workspace_tabs,
        )
        for widget in self.authenticated_widgets:
            widget.hide()
        layout.addStretch(1)
        scroll.setWidget(workflow)
        root.addWidget(scroll, 1)
        self.setWidget(body)
        self._apply_styles()

    def _icon(self, theme_path, fallback):
        icon = QgsApplication.getThemeIcon(theme_path)
        if icon.isNull():
            return self.style().standardIcon(fallback)
        return icon

    def _action_gap(self):
        spacing = self.style().pixelMetric(QStyle.PM_LayoutVerticalSpacing)
        return max(8, int(spacing * 1.4))

    @staticmethod
    def _size_action_button(button):
        button.setMinimumHeight(int(button.sizeHint().height() * 1.4))

    def _add_field(self, layout, label, widget):
        group = QWidget()
        group.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(2)
        caption = QLabel(label)
        caption.setObjectName("fieldLabel")
        group_layout.addWidget(caption)
        widget.setMinimumHeight(28)
        group_layout.addWidget(widget)
        layout.addWidget(group)

    def _section(self, number, title, subtitle, content, expanded):
        section = QFrame()
        section.setObjectName("sectionCard")
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(0)
        toggle = QToolButton()
        toggle.setObjectName("sectionToggle")
        toggle.setCheckable(True)
        toggle.setChecked(expanded)
        toggle.setToolButtonStyle(Qt.ToolButtonTextOnly)
        toggle.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        toggle.setMinimumHeight(54)

        def update_section(checked):
            marker = "\u25be" if checked else "\u25b8"
            toggle.setText("{0}   {1}\n      {2}                         {3}".format(
                number, title, subtitle, marker
            ))
            content.setVisible(checked)

        toggle.toggled.connect(update_section)
        update_section(expanded)
        section_layout.addWidget(toggle)
        section_layout.addWidget(content)
        section.toggle = toggle
        return section

    def _apply_styles(self):
        # Follow the active QGIS/Qt theme instead of imposing a web-style skin.
        self.setStyleSheet("")

    def _message(self, text, level=Qgis.Info):
        self.iface.messageBar().pushMessage("GIS Sync", text, level=level, duration=6)

    def connect_server(self):
        server = self.server_edit.text().strip()
        username = self.username_edit.text().strip()
        password = self.password_edit.text()
        if not is_allowed_server_url(server):
            self._message(
                "Use HTTPS, or http://127.0.0.1 for local development.", Qgis.Warning
            )
            return
        if not username or not password:
            self._message("Enter your Central Hub username and password.", Qgis.Warning)
            return
        self.connect_button.setEnabled(False)
        self.status_label.setText("Connecting…")
        try:
            client = CentralHubClient(server)
            identity = client.login(username, password)
            capabilities = validate_capabilities(client.capabilities())
            catalog = normalize_catalog(client.datasets(), capabilities["datasets"])
            self.client = client
            self.catalog = catalog
            self.capabilities = capabilities
            self.writable_datasets = submission_datasets(capabilities)
            self._show_lgu_name(capabilities.get("lgu_name"))
            QSettings().setValue("gis-sync/server-url", server)
            self.password_edit.clear()
            self.status_label.setText(
                "Connected as {0} ({1}) · API {2}".format(
                    identity["username"], identity.get("role") or "Viewer",
                    capabilities["api_version"],
                )
            )
            self._populate_catalog()
            self._populate_submit_layers()
            self.disconnect_button.setEnabled(True)
            self.disconnect_button.show()
            self.login_section.hide()
            for widget in self.authenticated_widgets:
                widget.show()
            self._message("Connected to Central Hub.")
        except (ApiError, ProtocolError) as exc:
            self.client = None
            self.catalog = []
            self.capabilities = None
            self.status_label.setText("Connection failed: {0}".format(exc))
            self._message(str(exc), Qgis.Critical)
        finally:
            self.password_edit.clear()
            self.connect_button.setEnabled(True)

    def disconnect_server(self):
        if self.client is not None:
            self.client.disconnect()
        self.client = None
        self.catalog = []
        self.capabilities = None
        self._show_lgu_name(None)
        self.writable_datasets = set()
        self.active_layer_id = None
        self.dataset_combo.clear()
        self.revision_combo.clear()
        self.load_button.setEnabled(False)
        self.edit_button.setEnabled(False)
        self.add_parcel_button.setEnabled(False)
        self.disconnect_button.setEnabled(False)
        self.disconnect_button.hide()
        self.submit_button.setEnabled(False)
        self.status_label.setText("Not connected")
        for widget in self.authenticated_widgets:
            widget.hide()
        self.login_section.show()

    def _show_lgu_name(self, name):
        name = str(name or "").strip()
        text = "CENTRAL HUB GIS SYNC"
        if name:
            text += " · " + name
        self.product_label.setText(text)

    def _populate_catalog(self):
        self.dataset_combo.clear()
        for item in self.catalog:
            label = item.get("name", item["id"])
            count = item.get("feature_count")
            if count is not None:
                label += " ({0:,})".format(count)
            self.dataset_combo.addItem(label, item["id"])
        self.load_button.setEnabled(bool(self.catalog))
        self._dataset_changed()

    def _dataset_changed(self, *_args):
        self.revision_combo.clear()
        dataset_id = self.dataset_combo.currentData()
        item = next((row for row in self.catalog if row["id"] == dataset_id), None)
        if item is None:
            return
        revision = item.get("current_revision")
        self.revision_combo.addItem(
            "Current published{0}".format(" · " + str(revision) if revision else ""),
            revision or "current",
        )

    def load_dataset(self):
        if self.client is None:
            return
        dataset = self.dataset_combo.currentData()
        revision = self.revision_combo.currentData() or "current"
        self.load_button.setEnabled(False)
        self.status_label.setText("Loading {0}…".format(dataset))
        try:
            pages = []
            cursor = None
            while True:
                page = self.client.features(dataset, revision=revision, cursor=cursor)
                pages.append(page)
                _features, cursor = feature_page(page)
                if not cursor:
                    break
            collection = merge_feature_pages(pages)
            name = "Central Hub · {0} · {1}".format(dataset.upper(), revision)
            layer = load_feature_collection(name, collection, dataset=dataset)
            layer.setCustomProperty("gis-sync/dataset", dataset)
            layer.setCustomProperty("gis-sync/revision", str(revision))
            self.active_layer_id = layer.id()
            self.edit_button.setText("Start editing loaded layer")
            self.edit_button.setEnabled(True)
            self.add_parcel_button.setEnabled(dataset == "parcels")
            self._populate_submit_layers()
            self.status_label.setText(
                "Loaded {0:,} {1} features · revision {2}".format(
                    layer.featureCount(), dataset, revision
                )
            )
            self._message("{0} loaded from Central Hub.".format(dataset.title()))
        except (ApiError, ProtocolError) as exc:
            self.status_label.setText("Load failed: {0}".format(exc))
            self._message(str(exc), Qgis.Critical)
        finally:
            self.load_button.setEnabled(self.client is not None)

    def start_editing(self):
        layer = QgsProject.instance().mapLayer(self.active_layer_id)
        if layer is None:
            self.edit_button.setEnabled(False)
            self._message("Load a Central Hub dataset first.", Qgis.Warning)
            return
        if layer.isEditable() or layer.startEditing():
            self.status_label.setText(
                "Editing {0}. Use QGIS editing tools, then create a draft version "
                "when the server permits submissions.".format(layer.name())
            )
            self.edit_button.setText("Layer is ready for editing")
            self.edit_button.setEnabled(False)
            self._message("Editing enabled for {0}.".format(layer.name()))
        else:
            self._message("QGIS could not start editing this layer.", Qgis.Critical)

    def _create_dataset_changed(self, *_args):
        dataset = self.create_dataset_combo.currentData() or "parcels"
        label = self.create_dataset_combo.currentText().split(" /", 1)[0]
        singular = {"parcels": "parcel", "buildings": "building",
                    "clup": "zone", "hazards": "hazard",
                    "business_permits": "business"}[dataset]
        self.new_parcel_button.setText("New {0} layer".format(label.lower()))
        self.add_parcel_button.setText("Add {0}".format(singular))
        self.add_parcel_button.setIcon(self._icon(
            "/mActionCapturePoint.svg" if dataset == "business_permits"
            else "/mActionCapturePolygon.svg",
            QStyle.SP_FileDialogNewFolder,
        ))
        self.add_parcel_button.setEnabled(False)

    def create_entry_layer(self):
        """Create an editable workspace for the selected Central Hub dataset."""
        dataset = self.create_dataset_combo.currentData() or "parcels"
        year = self.year_spin.value()
        layer = create_empty_dataset_layer(dataset, year=year)
        self.active_layer_id = layer.id()
        self._activate_layer(layer)
        layer.startEditing()
        self.edit_button.setText("Data-entry layer is ready for editing")
        self.edit_button.setEnabled(False)
        self.add_parcel_button.setEnabled(True)
        self._populate_submit_layers()
        location_action = "place a point" if dataset == "business_permits" else "draw a polygon"
        self.status_label.setText(
            "{0} {1} workspace ready · {2}, then complete the form.".format(
                dataset.replace("_", " ").title(), year, location_action
            )
        )
        self._message("{0} layer created.".format(dataset.replace("_", " ").title()))

    def create_parcel_layer(self):
        """Backward-compatible parcel entry action used by older projects/tests."""
        index = self.create_dataset_combo.findData("parcels")
        self.create_dataset_combo.setCurrentIndex(index)
        self.create_entry_layer()

    def add_entry_feature(self):
        layer = QgsProject.instance().mapLayer(self.active_layer_id)
        if layer is None or not layer.customProperty("gis-sync/dataset"):
            self._message("Create or select a GIS Sync data-entry layer first.", Qgis.Warning)
            return
        dataset = layer.customProperty("gis-sync/dataset")
        self._activate_layer(layer)
        if not layer.isEditable() and not layer.startEditing():
            self._message("QGIS could not start data entry.", Qgis.Critical)
            return
        action = getattr(self.iface, "actionAddFeature", None)
        if action is None:
            self._message("Use QGIS Add Polygon Feature to draw the feature.")
            return
        action().trigger()
        self.status_label.setText(
            "Digitizing {0} · click the boundary, right-click to finish, then fill the form.".format(
                dataset
            )
        )

    def add_parcel_feature(self):
        self.add_entry_feature()

    def _activate_layer(self, layer):
        setter = getattr(self.iface, "setActiveLayer", None)
        if setter is not None:
            setter(layer)

    def _central_hub_layers(self):
        layers = []
        for layer in QgsProject.instance().mapLayers().values():
            if layer.type() != QgsMapLayer.VectorLayer:
                continue
            dataset = layer.customProperty("gis-sync/dataset")
            if dataset:
                layers.append((layer, dataset))
        return layers

    def _populate_submit_layers(self):
        current = self.submit_layer_combo.currentData()
        self.submit_layer_combo.blockSignals(True)
        self.submit_layer_combo.clear()
        for layer, dataset in self._central_hub_layers():
            self.submit_layer_combo.addItem(layer.name(), layer.id())
        index = self.submit_layer_combo.findData(current)
        if index >= 0:
            self.submit_layer_combo.setCurrentIndex(index)
        self.submit_layer_combo.blockSignals(False)
        self._refresh_submit_state()

    def _selected_submit_layer(self):
        layer_id = self.submit_layer_combo.currentData()
        if not layer_id:
            return None, None
        layer = QgsProject.instance().mapLayer(layer_id)
        if layer is None:
            return None, None
        return layer, layer.customProperty("gis-sync/dataset")

    def _refresh_submit_state(self, *_args):
        layer, dataset = self._selected_submit_layer()
        changed, added = self._layer_change_counts(layer)
        self.changed_count_label.setText("Changed: {0}".format(changed))
        self.new_count_label.setText("New: {0}".format(added))
        enabled = (
            self.client is not None
            and dataset is not None
            and dataset in self.writable_datasets
        )
        self.submit_button.setEnabled(enabled)
        if layer is None:
            self.submit_button.setToolTip("Load a Central Hub dataset to submit edits.")
        elif not enabled:
            self.submit_button.setToolTip(
                "Central Hub does not advertise draft submissions for '{0}'.".format(dataset)
            )
        else:
            self.submit_button.setToolTip("Stage these features as a versioned draft.")

    @staticmethod
    def _layer_change_counts(layer):
        """Return edited-existing and newly added feature counts for a QGIS layer."""
        if layer is None or not layer.isEditable():
            return 0, 0
        edit_buffer = layer.editBuffer()
        if edit_buffer is None:
            return 0, 0
        added_features = edit_buffer.addedFeatures()
        changed_ids = set(edit_buffer.changedAttributeValues().keys())
        changed_ids.update(edit_buffer.changedGeometries().keys())
        changed_ids.difference_update(added_features.keys())
        return len(changed_ids), len(added_features)

    def submit_draft(self):
        layer, dataset = self._selected_submit_layer()
        if layer is None or dataset not in self.writable_datasets or self.client is None:
            return
        selected_only = self.selected_only_check.isChecked()
        if selected_only and layer.selectedFeatureCount() == 0:
            self._message("Select features first, or clear 'selected only'.", Qgis.Warning)
            return
        try:
            raw_features = collect_features(layer, selected_only=selected_only)
            base_revision = layer.customProperty("gis-sync/revision") or "current"
            payload = build_submission(
                dataset, base_revision, raw_features
            )
        except ProtocolError as exc:
            self.status_label.setText("Submission blocked: {0}".format(exc))
            self._message(str(exc), Qgis.Warning)
            return
        count = len(payload["features"]["features"])
        confirm = QMessageBox.question(
            self,
            "Save to Central Hub?",
            "Save {0} {1} item(s) to Central Hub?".format(count, dataset),
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if confirm != QMessageBox.Yes:
            return
        self.submit_button.setEnabled(False)
        self.status_label.setText("Submitting {0} draft…".format(dataset))
        try:
            result = self.client.submit_draft(dataset, payload)
            draft_id, status, accepted, message = summarize_submission_result(result)
            self.status_label.setText(
                "Draft {0} · status {1} · {2} feature(s)".format(
                    draft_id or "(pending id)", status, accepted or count
                )
            )
            self._message(message)
        except (ApiError, ProtocolError) as exc:
            self.status_label.setText("Submission failed: {0}".format(exc))
            self._message(str(exc), Qgis.Critical)
        finally:
            self._refresh_submit_state()

    def cleanup(self):
        self.disconnect_server()
