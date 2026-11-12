"""Central Hub connection and dataset synchronization dock."""

from qgis.PyQt.QtCore import QSettings
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from qgis.core import Qgis, QgsMapLayer, QgsProject

from ..adapters.api_client import ApiError, CentralHubClient
from ..adapters.layer_loader import collect_features, load_feature_collection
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
        self.writable_datasets = set()
        self._build_ui()

    def _build_ui(self):
        body = QWidget(self)
        layout = QVBoxLayout(body)
        title = QLabel("<b>Central Hub GIS Sync</b>")
        subtitle = QLabel("Versioned parcels, CLUP, buildings, and hazards")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        form = QFormLayout()
        self.server_edit = QLineEdit()
        self.server_edit.setPlaceholderText("https://central-hub.example")
        self.server_edit.setText(QSettings().value("gis-sync/server-url", ""))
        self.username_edit = QLineEdit()
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        form.addRow("Server", self.server_edit)
        form.addRow("Username", self.username_edit)
        form.addRow("Password", self.password_edit)
        layout.addLayout(form)

        connection_row = QHBoxLayout()
        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(self.connect_server)
        self.disconnect_button = QPushButton("Disconnect")
        self.disconnect_button.clicked.connect(self.disconnect_server)
        self.disconnect_button.setEnabled(False)
        connection_row.addWidget(self.connect_button)
        connection_row.addWidget(self.disconnect_button)
        layout.addLayout(connection_row)

        self.status_label = QLabel("Not connected")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet(
            "QLabel { padding: 6px; border-left: 4px solid #2D6A4F; "
            "background: palette(alternate-base); }"
        )
        layout.addWidget(self.status_label)

        dataset_form = QFormLayout()
        self.dataset_combo = QComboBox()
        self.dataset_combo.currentIndexChanged.connect(self._dataset_changed)
        self.revision_combo = QComboBox()
        dataset_form.addRow("Dataset", self.dataset_combo)
        dataset_form.addRow("Revision", self.revision_combo)
        layout.addLayout(dataset_form)

        self.load_button = QPushButton("Load dataset into QGIS")
        self.load_button.clicked.connect(self.load_dataset)
        self.load_button.setEnabled(False)
        layout.addWidget(self.load_button)

        divider = QFrame()
        divider.setFrameShape(QFrame.HLine)
        divider.setFrameShadow(QFrame.Sunken)
        layout.addWidget(divider)

        submit_title = QLabel("<b>Submit edits as a versioned draft</b>")
        layout.addWidget(submit_title)

        submit_form = QFormLayout()
        self.submit_layer_combo = QComboBox()
        self.submit_layer_combo.currentIndexChanged.connect(self._refresh_submit_state)
        submit_form.addRow("Layer", self.submit_layer_combo)
        layout.addLayout(submit_form)

        self.selected_only_check = QCheckBox("Submit selected features only")
        layout.addWidget(self.selected_only_check)

        self.note_edit = QPlainTextEdit()
        self.note_edit.setPlaceholderText("Change note for reviewers (optional)")
        self.note_edit.setFixedHeight(54)
        layout.addWidget(self.note_edit)

        self.refresh_layers_button = QPushButton("Refresh layer list")
        self.refresh_layers_button.clicked.connect(self._populate_submit_layers)
        layout.addWidget(self.refresh_layers_button)

        self.submit_button = QPushButton("Submit draft to Central Hub")
        self.submit_button.setToolTip(
            "Enabled only when Central Hub advertises the versioned submission workflow "
            "for the selected dataset."
        )
        self.submit_button.clicked.connect(self.submit_draft)
        self.submit_button.setEnabled(False)
        layout.addWidget(self.submit_button)

        self.write_note = QLabel(
            "Edits are staged as a draft revision for review and publication. "
            "The plugin never writes to the database directly."
        )
        self.write_note.setWordWrap(True)
        self.write_note.setStyleSheet("QLabel { color: palette(mid); }")
        layout.addWidget(self.write_note)
        layout.addStretch(1)
        self.setWidget(body)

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
            catalog = normalize_catalog(client.datasets())
            self.client = client
            self.catalog = catalog
            self.writable_datasets = submission_datasets(capabilities)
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
            self._message("Connected to Central Hub.")
        except (ApiError, ProtocolError) as exc:
            self.client = None
            self.catalog = []
            self.status_label.setText("Connection failed: {0}".format(exc))
            self._message(str(exc), Qgis.Critical)
        finally:
            self.connect_button.setEnabled(True)

    def disconnect_server(self):
        if self.client is not None:
            self.client.access_token = None
        self.client = None
        self.catalog = []
        self.writable_datasets = set()
        self.dataset_combo.clear()
        self.revision_combo.clear()
        self.load_button.setEnabled(False)
        self.disconnect_button.setEnabled(False)
        self.submit_button.setEnabled(False)
        self.status_label.setText("Not connected")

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
            layer = load_feature_collection(name, collection)
            layer.setCustomProperty("gis-sync/dataset", dataset)
            layer.setCustomProperty("gis-sync/revision", str(revision))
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
                dataset, base_revision, raw_features, note=self.note_edit.toPlainText()
            )
        except ProtocolError as exc:
            self.status_label.setText("Submission blocked: {0}".format(exc))
            self._message(str(exc), Qgis.Warning)
            return
        count = len(payload["features"]["features"])
        confirm = QMessageBox.question(
            self,
            "Submit draft to Central Hub",
            "Stage {0} {1} feature(s) as a versioned draft against revision '{2}'?\n\n"
            "This sends data to Central Hub for review. It does not publish.".format(
                count, dataset, base_revision
            ),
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
            self.note_edit.clear()
        except (ApiError, ProtocolError) as exc:
            self.status_label.setText("Submission failed: {0}".format(exc))
            self._message(str(exc), Qgis.Critical)
        finally:
            self._refresh_submit_state()

    def cleanup(self):
        self.disconnect_server()
