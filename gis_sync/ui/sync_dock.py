"""Central Hub connection and dataset synchronization dock."""

import os

from qgis.PyQt.QtCore import QDate, QSettings, Qt
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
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
        header_layout.setContentsMargins(18, 15, 18, 14)
        header_layout.setSpacing(12)
        logo = QLabel()
        logo.setFixedSize(46, 46)
        logo_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "icon.svg"))
        logo.setPixmap(QPixmap(logo_path).scaled(
            46, 46, Qt.KeepAspectRatio, Qt.SmoothTransformation
        ))
        header_layout.addWidget(logo)
        brand = QVBoxLayout()
        brand.setSpacing(1)
        title = QLabel("TopMap Solutions")
        title.setObjectName("brandTitle")
        product = QLabel("CENTRAL HUB GIS SYNC")
        product.setObjectName("brandProduct")
        brand.addWidget(title)
        brand.addWidget(product)
        header_layout.addLayout(brand, 1)
        root.addWidget(header)

        scroll = QScrollArea()
        scroll.setObjectName("workflowScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        workflow = QWidget()
        workflow.setObjectName("workflow")
        layout = QVBoxLayout(workflow)
        layout.setContentsMargins(14, 14, 14, 18)
        layout.setSpacing(10)
        intro = QLabel(
            "Connect to Central Hub and load published LGU spatial datasets "
            "directly into QGIS."
        )
        intro.setObjectName("introText")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        connection = QWidget()
        connection_layout = QVBoxLayout(connection)
        connection_layout.setContentsMargins(12, 12, 12, 14)
        connection_layout.setSpacing(7)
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
        connection_row = QHBoxLayout()
        connection_row.setSpacing(8)
        self.disconnect_button = QPushButton("Disconnect")
        self.disconnect_button.setObjectName("secondaryButton")
        self.disconnect_button.setIcon(self.style().standardIcon(QStyle.SP_DialogCloseButton))
        self.disconnect_button.clicked.connect(self.disconnect_server)
        self.disconnect_button.setEnabled(False)
        self.disconnect_button.hide()
        self.connect_button = QPushButton("Connect")
        self.connect_button.setObjectName("primaryButton")
        self.connect_button.setIcon(self._icon("/mActionConnect.svg", QStyle.SP_DialogApplyButton))
        self.connect_button.clicked.connect(self.connect_server)
        connection_row.addWidget(self.connect_button)
        connection_layout.addLayout(connection_row)
        separator = QLabel("OR")
        separator.setObjectName("separatorText")
        separator.setAlignment(Qt.AlignCenter)
        connection_layout.addWidget(separator)
        self.google_button = QPushButton("Continue with Google")
        self.google_button.setObjectName("googleButton")
        self.google_button.setEnabled(False)
        self.google_button.setToolTip(
            "Requires a Central Hub OAuth authorization and token-exchange contract."
        )
        connection_layout.addWidget(self.google_button)
        sso_note = QLabel(
            "Google sign-in becomes available when Central Hub advertises its "
            "approved OAuth flow. Passwords and tokens are never stored."
        )
        sso_note.setObjectName("helperText")
        sso_note.setWordWrap(True)
        connection_layout.addWidget(sso_note)
        self.login_section = QFrame()
        self.login_section.setObjectName("loginCard")
        login_layout = QVBoxLayout(self.login_section)
        login_layout.setContentsMargins(0, 0, 0, 0)
        login_title = QLabel("Sign in to Central Hub")
        login_title.setObjectName("portalTitle")
        login_subtitle = QLabel("Use your approved LGU staff account to continue.")
        login_subtitle.setObjectName("introText")
        login_subtitle.setWordWrap(True)
        login_layout.addWidget(login_title)
        login_layout.addWidget(login_subtitle)
        login_layout.addWidget(connection)
        layout.addWidget(self.login_section)

        self.session_bar = QFrame()
        self.session_bar.setObjectName("sessionBar")
        session_layout = QHBoxLayout(self.session_bar)
        session_layout.setContentsMargins(10, 8, 10, 8)
        self.status_label = QLabel("Not connected")
        self.status_label.setObjectName("statusCard")
        self.status_label.setWordWrap(True)
        session_layout.addWidget(self.status_label, 1)
        session_layout.addWidget(self.disconnect_button)
        layout.addWidget(self.session_bar)

        datasets = QWidget()
        dataset_layout = QVBoxLayout(datasets)
        dataset_layout.setContentsMargins(12, 12, 12, 14)
        dataset_layout.setSpacing(7)
        self.dataset_combo = QComboBox()
        self.dataset_combo.currentIndexChanged.connect(self._dataset_changed)
        self.revision_combo = QComboBox()
        self._add_field(dataset_layout, "DATASET", self.dataset_combo)
        self._add_field(dataset_layout, "PUBLISHED REVISION", self.revision_combo)
        self.load_button = QPushButton("Load dataset into QGIS")
        self.load_button.setObjectName("primaryButton")
        self.load_button.setIcon(self._icon("/mActionAddOgrLayer.svg", QStyle.SP_ArrowDown))
        self.load_button.clicked.connect(self.load_dataset)
        self.load_button.setEnabled(False)
        dataset_layout.addWidget(self.load_button)
        self.edit_button = QPushButton("Start editing loaded layer")
        self.edit_button.setObjectName("secondaryButton")
        self.edit_button.setIcon(self.style().standardIcon(QStyle.SP_FileDialogDetailedView))
        self.edit_button.clicked.connect(self.start_editing)
        self.edit_button.setEnabled(False)
        dataset_layout.addWidget(self.edit_button)
        create = QWidget()
        create_layout = QVBoxLayout(create)
        create_layout.setContentsMargins(12, 12, 12, 14)
        create_layout.setSpacing(7)
        create_heading = QLabel("CREATE OR ENTER DATA")
        create_heading.setObjectName("fieldLabel")
        create_layout.addWidget(create_heading)
        create_help = QLabel(
            "Create a polygon layer for any Central Hub dataset with upload-ready columns and a guided "
            "QGIS attribute form."
        )
        create_help.setObjectName("helperText")
        create_help.setWordWrap(True)
        create_layout.addWidget(create_help)
        self.create_dataset_combo = QComboBox()
        for dataset_id, label in (
            ("parcels", "Parcels"), ("buildings", "Buildings"),
            ("clup", "CLUP / Zoning"), ("hazards", "Hazards"),
        ):
            self.create_dataset_combo.addItem(label, dataset_id)
        self.create_dataset_combo.currentIndexChanged.connect(self._create_dataset_changed)
        self._add_field(create_layout, "DATASET TYPE", self.create_dataset_combo)
        self.year_spin = QSpinBox()
        self.year_spin.setRange(1900, 2200)
        self.year_spin.setValue(QDate.currentDate().year())
        self.year_spin.setToolTip("Year represented by this dataset revision")
        self._add_field(create_layout, "DATA YEAR", self.year_spin)
        parcel_row = QHBoxLayout()
        parcel_row.setSpacing(8)
        self.new_parcel_button = QPushButton("New parcels layer")
        self.new_parcel_button.setObjectName("secondaryButton")
        self.new_parcel_button.setIcon(
            self._icon("/mActionNewVectorLayer.svg", QStyle.SP_FileIcon)
        )
        self.new_parcel_button.clicked.connect(self.create_entry_layer)
        self.add_parcel_button = QPushButton("Add parcel")
        self.add_parcel_button.setObjectName("primaryButton")
        self.add_parcel_button.setIcon(
            self._icon("/mActionCapturePolygon.svg", QStyle.SP_FileDialogNewFolder)
        )
        self.add_parcel_button.clicked.connect(self.add_entry_feature)
        self.add_parcel_button.setEnabled(False)
        parcel_row.addWidget(self.new_parcel_button)
        parcel_row.addWidget(self.add_parcel_button)
        create_layout.addLayout(parcel_row)
        create_guide = QLabel(
            "1. Choose the dataset type and year.\n"
            "2. Create the layer and trace each polygon.\n"
            "3. Complete required fields marked with *.\n"
            "4. Open Upload to validate and create a draft."
        )
        create_guide.setObjectName("guideCard")
        create_guide.setWordWrap(True)
        create_layout.addWidget(create_guide)
        create_layout.addStretch(1)
        self._create_dataset_changed()
        self.dataset_section = datasets

        submit = QWidget()
        submit_layout = QVBoxLayout(submit)
        submit_layout.setContentsMargins(12, 12, 12, 14)
        submit_layout.setSpacing(7)
        self.submit_layer_combo = QComboBox()
        self.submit_layer_combo.currentIndexChanged.connect(self._refresh_submit_state)
        self._add_field(submit_layout, "QGIS LAYER", self.submit_layer_combo)
        self.selected_only_check = QCheckBox("Submit selected features only")
        submit_layout.addWidget(self.selected_only_check)
        self.note_edit = QPlainTextEdit()
        self.note_edit.setPlaceholderText("Change note for reviewers (optional)")
        self.note_edit.setFixedHeight(62)
        self._add_field(submit_layout, "REVIEW NOTE", self.note_edit)
        self.refresh_layers_button = QPushButton("Refresh QGIS layers")
        self.refresh_layers_button.setObjectName("secondaryButton")
        self.refresh_layers_button.setIcon(
            self._icon("/mActionRefresh.svg", QStyle.SP_BrowserReload)
        )
        self.refresh_layers_button.clicked.connect(self._populate_submit_layers)
        submit_layout.addWidget(self.refresh_layers_button)
        self.submit_button = QPushButton("Create new draft version")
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
        submit_layout.addWidget(self.submit_button)
        self.write_note = QLabel(
            "Edits are staged as a draft revision for review and publication. "
            "The plugin never writes to the database directly."
        )
        self.write_note.setObjectName("helperText")
        self.write_note.setWordWrap(True)
        submit_layout.addWidget(self.write_note)
        self.submit_section = submit

        self.workspace_tabs = QTabWidget()
        self.workspace_tabs.setObjectName("workspaceTabs")
        self.workspace_tabs.addTab(
            datasets, self._icon("/mActionAddOgrLayer.svg", QStyle.SP_ArrowDown), "Download"
        )
        self.workspace_tabs.addTab(
            submit, self._icon("/mActionSaveEdits.svg", QStyle.SP_DialogApplyButton), "Upload"
        )
        self.workspace_tabs.addTab(
            create, self._icon("/mActionCapturePolygon.svg", QStyle.SP_FileDialogNewFolder),
            "Create / Entry",
        )
        layout.addWidget(self.workspace_tabs)

        footer = QLabel("TOPMAP SOLUTIONS  •  SECURE GIS WORKFLOW")
        footer.setObjectName("footerText")
        footer.setAlignment(Qt.AlignCenter)
        layout.addWidget(footer)
        self.authenticated_widgets = (
            self.session_bar,
            self.workspace_tabs,
            footer,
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

    def _add_field(self, layout, label, widget):
        caption = QLabel(label)
        caption.setObjectName("fieldLabel")
        layout.addWidget(caption)
        widget.setMinimumHeight(34)
        layout.addWidget(widget)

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
        self.setStyleSheet(
            """
            QWidget#gisSyncBody, QWidget#workflow, QScrollArea#workflowScroll {
                background: #f5f7fa; color: #273444;
            }
            QWidget#brandHeader { background: #ffffff; border-bottom: 1px solid #dfe5ec; }
            QLabel#brandTitle { color: #24364b; font-size: 16px; font-weight: 700; }
            QLabel#brandProduct { color: #2879bd; font-size: 10px; font-weight: 700; }
            QLabel#introText, QLabel#helperText {
                color: #647487; font-size: 11px; padding: 2px 3px 5px 3px;
            }
            QFrame#sectionCard {
                background: #ffffff; border: 1px solid #dce3eb; border-radius: 5px;
            }
            QFrame#loginCard {
                background: #ffffff; border: 1px solid #dce3eb; border-radius: 8px;
                padding: 16px;
            }
            QLabel#portalTitle { color: #20384f; font-size: 18px; font-weight: 700; }
            QLabel#separatorText { color: #8a97a5; font-size: 9px; padding: 4px; }
            QPushButton#googleButton {
                background: #ffffff; color: #34495e; border: 1px solid #cbd5df;
            }
            QFrame#sessionBar { background: #ffffff; border: 1px solid #dce3eb; }
            QLabel#guideCard {
                background: #f0f7fc; color: #315570; border-left: 3px solid #2784c4;
                border-radius: 3px; padding: 10px; line-height: 1.4;
            }
            QTabWidget#workspaceTabs::pane {
                background: #ffffff; border: 1px solid #dce3eb; border-radius: 5px;
            }
            QTabBar::tab {
                background: #e9eef3; color: #536679; padding: 9px 10px;
                border: 1px solid #d7dfe7; border-bottom: none;
            }
            QTabBar::tab:selected { background: #ffffff; color: #176fa9; font-weight: 700; }
            QToolButton#sectionToggle {
                background: #ffffff; color: #24415d; border: none; border-radius: 5px;
                padding: 7px 12px; text-align: left; font-size: 11px; font-weight: 700;
            }
            QToolButton#sectionToggle:hover { background: #edf5fb; color: #1676b8; }
            QLabel#fieldLabel {
                color: #6b7887; font-size: 9px; font-weight: 700; padding-top: 2px;
            }
            QLineEdit, QComboBox, QPlainTextEdit {
                background: #ffffff; color: #233548; border: 1px solid #cfd8e3;
                border-radius: 4px; padding: 6px 8px; selection-background-color: #2784c4;
            }
            QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid #2784c4; }
            QPushButton {
                min-height: 34px; border-radius: 4px; padding: 3px 10px; font-weight: 600;
            }
            QPushButton#primaryButton { background: #247db8; color: #fff; border: 1px solid #247db8; }
            QPushButton#primaryButton:hover { background: #1d6fa6; }
            QPushButton#secondaryButton { background: #fff; color: #38516a; border: 1px solid #cbd5df; }
            QPushButton#secondaryButton:hover { background: #edf4f8; }
            QPushButton:disabled { background: #e6ebf0; color: #97a3af; border: 1px solid #d7dee6; }
            QLabel#statusCard {
                background: #eaf4fb; color: #205c84; border-left: 4px solid #2784c4;
                border-radius: 3px; padding: 10px 11px;
            }
            QCheckBox { color: #40556a; spacing: 7px; padding: 4px 1px; }
            QLabel#footerText { color: #97a4b1; font-size: 8px; padding: 12px 2px 2px; }
            QScrollBar:vertical { background: #eef1f5; width: 8px; margin: 0; }
            QScrollBar::handle:vertical { background: #bdc8d3; border-radius: 4px; min-height: 24px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            """
        )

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
            if self.writable_datasets:
                self.write_note.setText(
                    "Edits are staged as a draft revision for review and publication. "
                    "The plugin never writes to the database directly."
                )
            else:
                self.write_note.setText(
                    "This Central Hub server advertises read-only QGIS access. "
                    "Dataset loading is available; draft submission is disabled."
                )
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
        self.write_note.setText(
            "Connect to Central Hub to discover whether versioned draft "
            "submissions are available."
        )
        for widget in self.authenticated_widgets:
            widget.hide()
        self.login_section.show()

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
                    "clup": "zone", "hazards": "hazard"}[dataset]
        self.new_parcel_button.setText("New {0} layer".format(label.lower()))
        self.add_parcel_button.setText("Add {0}".format(singular))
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
        self.status_label.setText(
            "{0} {1} workspace ready · draw a polygon, then complete the form.".format(
                dataset.title(), year
            )
        )
        self._message("Upload-ready {0} layer created.".format(dataset))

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
