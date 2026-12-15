"""Central Hub connection and dataset synchronization dock."""

import csv
import os

from qgis.PyQt.QtCore import QDate, QPointF, QSettings, QSize, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from qgis.PyQt.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QDockWidget,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from qgis.core import Qgis, QgsApplication, QgsMapLayer, QgsProject
from qgis.gui import QgsColorButton

from .. import PLUGIN_VERSION
from ..adapters.api_client import ApiError, CentralHubClient
from ..adapters.layer_loader import (
    LUCIDE_ICONS_DIR,
    LUCIDE_WHITE_ICONS_DIR,
    apply_business_markers,
    apply_classification_colors,
    apply_edit_defaults,
    apply_parcel_pin_labels,
    baseline_identity_map,
    collect_features,
    collect_layer_diff,
    create_empty_dataset_layer,
    load_boundary_overlay,
    load_feature_collection,
)
from ..core.protocol import (
    DEFAULT_BOUNDARY_COLOR,
    DEFAULT_SERVER_URL,
    DIFF_DATASETS,
    ProtocolError,
    boundaries_capability,
    build_diff_submission,
    build_submission,
    classification_field,
    diff_change_count,
    feature_page,
    identity_field,
    features_fingerprint,
    revision_year,
    field_options,
    hazard_categories,
    is_allowed_server_url,
    merge_feature_pages,
    normalize_catalog,
    submission_datasets,
    submission_revision,
    summarize_submission_result,
    PARCEL_MODE_BARANGAY,
    PARCEL_MODE_CITY,
    parcel_barangays,
    parcel_drawing_mode,
    published_version_history,
    validate_capabilities,
    zoning_plan_types,
)


class BoundaryPreview(QWidget):
    """Render the exact read-only boundary GeoJSON offered for download."""

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.collection = None
        self.color = QColor(DEFAULT_BOUNDARY_COLOR)
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def setBoundaryCollection(self, collection, color=DEFAULT_BOUNDARY_COLOR):
        self.collection = collection
        candidate = QColor(color)
        self.color = candidate if candidate.isValid() else QColor(DEFAULT_BOUNDARY_COLOR)
        self.update()

    @staticmethod
    def _rings(collection):
        rings = []
        for feature in (collection or {}).get("features", []):
            geometry = feature.get("geometry") or {}
            coordinates = geometry.get("coordinates") or []
            if geometry.get("type") == "Polygon":
                polygons = [coordinates]
            elif geometry.get("type") == "MultiPolygon":
                polygons = coordinates
            else:
                continue
            for polygon in polygons:
                if polygon and polygon[0]:
                    rings.append(polygon[0])
        return rings

    def paintEvent(self, event):
        QWidget.paintEvent(self, event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rings = self._rings(self.collection)
        if not rings:
            painter.end()
            return
        points = [point for ring in rings for point in ring if len(point) >= 2]
        west = min(point[0] for point in points)
        east = max(point[0] for point in points)
        south = min(point[1] for point in points)
        north = max(point[1] for point in points)
        source_width = max(east - west, 1e-12)
        source_height = max(north - south, 1e-12)
        padding = 16.0
        width = max(float(self.width()) - padding * 2.0, 1.0)
        height = max(float(self.height()) - padding * 2.0, 1.0)
        scale = min(width / source_width, height / source_height)
        offset_x = padding + (width - source_width * scale) / 2.0
        offset_y = padding + (height - source_height * scale) / 2.0
        fill = QColor(self.color)
        fill.setAlpha(24)
        painter.setBrush(fill)
        painter.setPen(QPen(self.color, 1.35))
        for ring in rings:
            polygon = QPolygonF([
                QPointF(
                    offset_x + (point[0] - west) * scale,
                    offset_y + (north - point[1]) * scale,
                )
                for point in ring if len(point) >= 2
            ])
            painter.drawPolygon(polygon)
        painter.end()


class ClassificationSwatchDelegate(QStyledItemDelegate):
    """Keep the icon/color preview visible through row hover and selection."""

    def paint(self, painter, option, index):
        clean = QStyleOptionViewItem(option)
        clean.state &= ~QStyle.State_Selected
        clean.state &= ~QStyle.State_MouseOver
        QStyledItemDelegate.paint(self, painter, clean, index)


class IconPicker(QWidget):
    """Compact selected-icon button backed by a searchable tile dialog."""

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self._items = []
        self._current = -1
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.button = QPushButton("Choose icon…")
        self.button.setIconSize(QSize(24, 24))
        self.button.clicked.connect(self._choose)
        layout.addWidget(self.button)

    def clear(self):
        self._items = []
        self._current = -1
        self.button.setIcon(QIcon())
        self.button.setText("Choose icon…")

    def addItem(self, icon, text, data):
        self._items.append((icon, str(text), data))
        if self._current < 0:
            self.setCurrentIndex(0)

    def findData(self, data):
        for index, item in enumerate(self._items):
            if item[2] == data:
                return index
        return -1

    def setCurrentIndex(self, index):
        if not 0 <= index < len(self._items):
            return
        self._current = index
        icon, text, _data = self._items[index]
        self.button.setIcon(icon)
        self.button.setText(text)

    def currentData(self):
        return self._items[self._current][2] if self._current >= 0 else None

    def _choose(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Select business icon")
        dialog.setFixedSize(420, 340)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        search = QLineEdit()
        search.setPlaceholderText("Search icons…")
        search.setClearButtonEnabled(True)
        layout.addWidget(search)
        icons = QListWidget()
        icons.setObjectName("businessIconGrid")
        icons.setViewMode(QListView.IconMode)
        icons.setResizeMode(QListView.Adjust)
        icons.setMovement(QListView.Static)
        icons.setWrapping(True)
        icons.setUniformItemSizes(True)
        icons.setSpacing(2)
        icons.setIconSize(QSize(28, 28))
        icons.setGridSize(QSize(92, 54))
        icons.setTextElideMode(Qt.ElideRight)
        icons.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        icons.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        icons.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for index, (icon, text, data) in enumerate(self._items):
            item = QListWidgetItem(icon, text)
            item.setData(Qt.UserRole, index)
            item.setToolTip(text)
            icons.addItem(item)
            if data == self.currentData():
                icons.setCurrentItem(item)
        layout.addWidget(icons, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        search.textChanged.connect(lambda value: self._filter_icons(icons, value))
        icons.itemDoubleClicked.connect(lambda _item: dialog.accept())
        if dialog.exec_() == QDialog.Accepted and icons.currentItem() is not None:
            self.setCurrentIndex(icons.currentItem().data(Qt.UserRole))

    @staticmethod
    def _filter_icons(widget, value):
        query = value.strip().casefold()
        for index in range(widget.count()):
            item = widget.item(index)
            item.setHidden(bool(query) and query not in item.text().casefold())


class GisSyncDock(QDockWidget):
    def __init__(self, iface):
        QDockWidget.__init__(self, "Central Hub GIS Sync", iface.mainWindow())
        self.setObjectName("CentralHubGisSyncDock")
        self.iface = iface
        self.client = None
        self.catalog = []
        self._versions = []
        self._download_has_data = True
        self.capabilities = None
        self.writable_datasets = set()
        self.parcel_drawing_mode = PARCEL_MODE_BARANGAY
        self.parcel_barangays = []
        self.zoning_plan_types = []
        self.hazard_categories = []
        self.field_options = {}
        self.classification_rows = []
        self.classification_terms_by_bank = {}
        self.classification_banks = []
        self.classification_icons = []
        self.active_layer_id = None
        # Per-layer {feature id: stable identity} captured at edit start, so an
        # incremental (diff) save can name features deleted during the edit.
        self._baseline_ids = {}
        self.boundaries_available = False
        self.boundaries_color = DEFAULT_BOUNDARY_COLOR
        self.boundary_collection = None
        self._build_ui()

    def _build_ui(self):
        self.setMinimumWidth(340)
        # Keep the initial floating footprint compact. When docked, QGIS owns
        # the outer height and the workflow remains vertically scrollable.
        self.resize(390, 560)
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
        self.product_label = QLabel("GIS Sync — v{0}".format(PLUGIN_VERSION))
        self.product_label.setObjectName("brandTitle")
        self.product_label.setWordWrap(True)
        brand.addWidget(self.product_label)
        self.vendor_label = QLabel("TopMap Solutions")
        self.vendor_label.setObjectName("brandProduct")
        self.vendor_label.setWordWrap(True)
        brand.addWidget(self.vendor_label)
        header_layout.addLayout(brand, 1)
        # Compact header refresh: reload datasets, versions, and layers from the
        # server without a bulky button stacked in each tab.
        self.header_refresh_button = QToolButton()
        self.header_refresh_button.setObjectName("headerRefresh")
        self.header_refresh_button.setAutoRaise(True)
        self.header_refresh_button.setIcon(
            self._icon("/mActionRefresh.svg", QStyle.SP_BrowserReload)
        )
        self.header_refresh_button.setToolTip("Refresh datasets and versions from Central Hub.")
        self.header_refresh_button.clicked.connect(self.refresh_current)
        self.header_refresh_button.setEnabled(False)
        self.header_refresh_button.hide()
        header_layout.addWidget(
            self.header_refresh_button, 0, Qt.AlignRight | Qt.AlignVCenter
        )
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

        # Indeterminate "busy" bar shown while a download or upload is in flight.
        # The network call runs a nested Qt event loop, so this keeps cycling to
        # signal that the plugin is working and the user must wait.
        self.busy_bar = QProgressBar()
        self.busy_bar.setObjectName("busyBar")
        self.busy_bar.setRange(0, 0)  # 0..0 = indeterminate / cycling
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setFixedHeight(4)
        self.busy_bar.hide()
        root.addWidget(self.busy_bar)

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

        # Labeled settings toggle aligned to the right. The server URL lives
        # behind it: the default view shows username/password/Connect, and it flips
        # the card to a settings view with the server URL and a default reset.
        settings_row = QHBoxLayout()
        settings_row.setContentsMargins(0, 0, 0, 0)
        self.settings_button = QToolButton()
        self.settings_button.setObjectName("settingsToggle")
        self.settings_button.setCheckable(True)
        self.settings_button.setAutoRaise(True)
        self.settings_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.settings_button.setIcon(
            self._icon("/mActionOptions.svg", QStyle.SP_FileDialogDetailedView)
        )
        self.settings_button.setToolTip("Server settings")
        self.settings_button.setText("Connection settings")
        self.settings_button.toggled.connect(self._toggle_login_settings)
        settings_row.addStretch(1)
        settings_row.addWidget(self.settings_button, 0, Qt.AlignRight)
        connection_layout.addLayout(settings_row)

        self.server_edit = QLineEdit()
        self.server_edit.setPlaceholderText("https://central-hub.example")
        self.server_edit.setText(
            QSettings().value("gis-sync/server-url", DEFAULT_SERVER_URL)
        )
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("Staff username")
        self.password_edit = QLineEdit()
        self.password_edit.setPlaceholderText("Password")
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.server_field = self._add_field(connection_layout, "Server", self.server_edit)
        self.username_field = self._add_field(connection_layout, "Username", self.username_edit)
        self.password_field = self._add_field(connection_layout, "Password", self.password_edit)

        # Reset the server URL to its default — only shown in the settings view.
        self.default_button = QPushButton("Restore default server")
        self.default_button.setObjectName("secondaryButton")
        self.default_button.setIcon(
            self._icon("/mActionRefresh.svg", QStyle.SP_DialogResetButton)
        )
        self.default_button.setToolTip("Reset the server URL to its default.")
        self.default_button.clicked.connect(self._reset_settings_to_default)
        connection_layout.addWidget(self.default_button)

        self.connect_button = QPushButton("Connect")
        self.connect_button.setObjectName("primaryButton")
        self.connect_button.setIcon(self._icon("/mActionConnect.svg", QStyle.SP_DialogApplyButton))
        self.connect_button.clicked.connect(self.connect_server)
        connection_layout.addSpacing(self._action_gap())
        connection_layout.addWidget(self.connect_button)
        # Start in the sign-in view with the server settings tucked away.
        self._toggle_login_settings(False)
        self.google_button = QPushButton("Continue with Google")
        self.google_button.setObjectName("googleButton")
        self.google_button.setEnabled(False)
        self.google_button.setToolTip(
            "Requires a Central Hub OAuth authorization and token-exchange contract."
        )
        self.google_button.hide()
        layout.addWidget(self.login_section)
        layout.setAlignment(Qt.AlignTop)

        datasets = QWidget()
        dataset_layout = QVBoxLayout(datasets)
        dataset_layout.setContentsMargins(8, 8, 8, 8)
        dataset_layout.setSpacing(5)
        self.dataset_combo = QComboBox()
        self.dataset_combo.currentIndexChanged.connect(self._dataset_changed)
        self.download_barangay_combo = QComboBox()
        self.download_barangay_combo.currentIndexChanged.connect(
            self._download_barangay_changed
        )
        self.download_parcel_scope_combo = QComboBox()
        self.download_parcel_scope_combo.addItem("All data", "all")
        self.download_parcel_scope_combo.addItem("Per barangay", "barangay")
        self.download_parcel_scope_combo.currentIndexChanged.connect(
            self._download_parcel_scope_changed
        )
        # Land Use & Zoning plan picker (FLUP / CLUP / Zoning Ordinance).
        self.download_plan_combo = QComboBox()
        self.download_plan_combo.currentIndexChanged.connect(
            self._download_plan_changed
        )
        self.year_combo = QComboBox()
        self.year_combo.currentIndexChanged.connect(self._year_changed)
        self.revision_combo = QComboBox()
        self._add_field(dataset_layout, "Dataset", self.dataset_combo)
        self.download_parcel_scope_field = self._add_field(
            dataset_layout, "Parcel view", self.download_parcel_scope_combo
        )
        self.download_parcel_scope_field.hide()
        self.download_barangay_field = self._add_field(
            dataset_layout, "Barangay", self.download_barangay_combo
        )
        self.download_barangay_field.hide()
        self.download_plan_field = self._add_field(
            dataset_layout, "Plan", self.download_plan_combo
        )
        self.download_plan_field.hide()
        self.download_year_field = self._add_field(
            dataset_layout, "Year", self.year_combo
        )
        self.download_revision_field = self._add_field(
            dataset_layout, "Version", self.revision_combo
        )
        self.load_button = QPushButton("Load")
        self.load_button.setObjectName("primaryButton")
        self.load_button.setIcon(self._icon("/mActionArrowDown.svg", QStyle.SP_ArrowDown))
        self.load_button.clicked.connect(self.load_dataset)
        self.load_button.setEnabled(False)
        self._size_action_button(self.load_button)
        self.edit_button = QPushButton("Start editing")
        self.edit_button.setObjectName("secondaryButton")
        self.edit_button.setIcon(
            self._icon("/mActionToggleEditing.svg", QStyle.SP_FileDialogDetailedView)
        )
        self.edit_button.clicked.connect(self.start_editing)
        self.edit_button.setEnabled(False)
        self._size_action_button(self.edit_button)
        self.boundaries_button = QPushButton("Add boundary layer")
        self.boundaries_button.setObjectName("secondaryButton")
        self.boundaries_button.setIcon(
            self._icon("/mIconPolygonLayer.svg", QStyle.SP_FileDialogDetailedView)
        )
        self.boundaries_button.setToolTip(
            "Add the LGU's barangay boundaries as a read-only reference layer."
        )
        self.boundaries_button.clicked.connect(self.load_boundaries)
        self.boundaries_button.setEnabled(False)
        self._size_action_button(self.boundaries_button)
        dataset_actions_layout = QVBoxLayout()
        dataset_actions_layout.setSpacing(6)
        dataset_actions_layout.addWidget(self.load_button)
        dataset_actions_layout.addWidget(self.edit_button)
        dataset_layout.addSpacing(self._action_gap())
        dataset_layout.addStretch(1)
        dataset_layout.addLayout(dataset_actions_layout)
        create = QWidget()
        create_layout = QVBoxLayout(create)
        create_layout.setContentsMargins(8, 8, 8, 8)
        create_layout.setSpacing(5)
        self.create_dataset_combo = QComboBox()
        for dataset_id, label in (
            ("parcels", "Parcels"), ("buildings", "Buildings"),
            ("clup", "CLUP / Zoning"), ("hazards", "Hazards"),
            ("business_permits", "Business Permits"),
        ):
            self.create_dataset_combo.addItem(label, dataset_id)
        self.create_dataset_combo.currentIndexChanged.connect(self._create_dataset_changed)
        self._add_field(create_layout, "Dataset", self.create_dataset_combo)
        # Land Use & Zoning plan picker (FLUP / CLUP / Zoning Ordinance): shown
        # only for clup so a new layer is saved under the right plan type.
        self.create_plan_combo = QComboBox()
        self.create_plan_combo.setToolTip(
            "Which Land Use & Zoning plan this new layer belongs to"
        )
        self.create_plan_field = self._add_field(
            create_layout, "Plan", self.create_plan_combo
        )
        self.create_plan_field.hide()
        self.year_spin = QSpinBox()
        self.year_spin.setRange(1900, 2200)
        self.year_spin.setValue(QDate.currentDate().year())
        self.year_spin.setToolTip("Year represented by this dataset version")
        self._add_field(create_layout, "Year", self.year_spin)
        # Parcel barangay picker (barangay mode only): one drawing per barangay.
        self.create_barangay_combo = QComboBox()
        self.create_barangay_combo.setToolTip(
            "Barangay this parcel version belongs to"
        )
        self.create_barangay_field = self._add_field(
            create_layout, "Barangay", self.create_barangay_combo
        )
        self.create_barangay_field.hide()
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
        create_layout.addStretch(1)
        create_layout.addLayout(create_actions)
        self._create_dataset_changed()
        self.dataset_section = datasets

        submit = QWidget()
        submit_layout = QVBoxLayout(submit)
        submit_layout.setContentsMargins(8, 8, 8, 8)
        submit_layout.setSpacing(5)
        self.submit_layer_combo = QComboBox()
        self.submit_layer_combo.currentIndexChanged.connect(self._refresh_submit_state)
        self._add_field(submit_layout, "Layer", self.submit_layer_combo)
        # Parcels version per barangay, so a save targets one barangay.
        self.submit_barangay_combo = QComboBox()
        self.submit_barangay_field = self._add_field(
            submit_layout, "Barangay", self.submit_barangay_combo
        )
        self.submit_barangay_field.hide()
        self.submit_button = QPushButton("Save")
        self.submit_button.setObjectName("primaryButton")
        self.submit_button.setIcon(
            self._icon("/mActionSaveEdits.svg", QStyle.SP_DialogSaveButton)
        )
        self.submit_button.setToolTip(
            "Publish the edited layer as the next Central Hub version."
        )
        self.submit_button.clicked.connect(self.submit_draft)
        self.submit_button.setEnabled(False)
        self._size_action_button(self.submit_button)
        submit_actions = QVBoxLayout()
        submit_actions.setSpacing(6)
        submit_actions.addWidget(self.submit_button)
        submit_layout.addSpacing(self._action_gap())
        submit_layout.addStretch(1)
        submit_layout.addLayout(submit_actions)
        self.submit_section = submit

        boundaries = QWidget()
        boundaries_layout = QVBoxLayout(boundaries)
        boundaries_layout.setContentsMargins(8, 8, 8, 8)
        boundaries_layout.setSpacing(6)
        self.boundaries_lede = QLabel(
            "Official barangay boundaries · read-only reference layer"
        )
        self.boundaries_lede.setWordWrap(True)
        self.boundaries_lede.setObjectName("fieldHint")
        boundaries_layout.addWidget(self.boundaries_lede)
        self.boundaries_lgu_label = QLabel("")
        self.boundaries_lgu_label.setWordWrap(True)
        boundaries_layout.addWidget(self.boundaries_lgu_label)
        self.boundaries_preview = BoundaryPreview()
        boundaries_layout.addWidget(self.boundaries_preview, 1)
        boundaries_actions = QVBoxLayout()
        boundaries_actions.setSpacing(6)
        boundaries_actions.addWidget(self.boundaries_button)
        boundaries_layout.addLayout(boundaries_actions)
        self.boundaries_section = boundaries

        classifications = QWidget()
        classifications_layout = QVBoxLayout(classifications)
        classifications_layout.setContentsMargins(8, 8, 8, 8)
        classifications_layout.setSpacing(5)
        self.classification_family_combo = QComboBox()
        self.classification_family_combo.addItem("Land Use & Zoning", "zoning")
        self.classification_family_combo.addItem("Hazards", "hazards")
        self.classification_family_combo.addItem("Business Permits", "business_permits")
        self.classification_family_combo.currentIndexChanged.connect(
            self._classification_family_changed
        )
        self._add_field(
            classifications_layout, "Classification",
            self.classification_family_combo,
        )
        self.classification_bank_combo = QComboBox()
        self.classification_bank_combo.currentIndexChanged.connect(
            self.refresh_classifications
        )
        self._add_field(classifications_layout, "Type", self.classification_bank_combo)
        self.classification_table = QTableWidget(0, 3)
        self.classification_table.setHorizontalHeaderLabels(
            ["Code", "Name", "Color"]
        )
        self.classification_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.classification_table.setSelectionMode(QTableWidget.SingleSelection)
        # The grid is a bank preview/selector. Changes belong in the explicit
        # Code, Name, Icon, and Color controls below it; allowing cell
        # editing can leave stray text painted over the color swatch.
        self.classification_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.classification_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch
        )
        self.classification_table.setIconSize(QSize(22, 22))
        header_font = self.classification_table.horizontalHeader().font()
        header_font.setBold(False)
        self.classification_table.horizontalHeader().setFont(header_font)
        self.classification_table.setItemDelegateForColumn(
            2, ClassificationSwatchDelegate(self.classification_table)
        )
        self.classification_table.itemSelectionChanged.connect(
            self._classification_selected
        )
        classifications_layout.addWidget(self.classification_table, 1)
        self.classification_code_edit = QLineEdit()
        self.classification_name_edit = QLineEdit()
        self.classification_icon_combo = IconPicker()
        self.classification_color_edit = QLineEdit("#9E9E9E")
        self.classification_color_button = QgsColorButton()
        self.classification_color_button.setColor(QColor("#9E9E9E"))
        self.classification_color_button.setColorDialogTitle("Select classification color")
        self.classification_color_button.setToolTip("Select color")
        self.classification_color_button.setMinimumWidth(52)
        self.classification_color_button.colorChanged.connect(
            self._classification_color_chosen
        )
        self.classification_color_edit.editingFinished.connect(
            self._classification_color_typed
        )
        color_editor = QWidget()
        color_layout = QHBoxLayout(color_editor)
        color_layout.setContentsMargins(0, 0, 0, 0)
        color_layout.setSpacing(5)
        color_layout.addWidget(self.classification_color_button)
        color_layout.addWidget(self.classification_color_edit, 1)
        self._add_field(classifications_layout, "Code", self.classification_code_edit)
        self._add_field(classifications_layout, "Name", self.classification_name_edit)
        self.classification_icon_field = self._add_field(
            classifications_layout, "Icon", self.classification_icon_combo
        )
        self._add_field(classifications_layout, "Color", color_editor)
        classification_actions = QHBoxLayout()
        self.classification_new_button = QPushButton("New")
        self.classification_new_button.setToolTip(
            "Clear the selected classification and start a new one"
        )
        self.classification_new_button.clicked.connect(self.new_classification)
        self.classification_save_button = QPushButton("Update")
        self.classification_save_button.clicked.connect(self.save_classification)
        self.classification_remove_button = QPushButton("Remove")
        self.classification_remove_button.clicked.connect(
            self.remove_classification
        )
        classification_actions.addWidget(self.classification_new_button)
        classification_actions.addWidget(self.classification_save_button)
        classification_actions.addWidget(self.classification_remove_button)
        classifications_layout.addLayout(classification_actions)
        csv_actions = QHBoxLayout()
        self.classification_import_button = QPushButton("Import CSV")
        self.classification_import_button.clicked.connect(self.import_classifications_csv)
        self.classification_export_button = QPushButton("Export CSV")
        self.classification_export_button.clicked.connect(self.export_classifications_csv)
        csv_actions.addWidget(self.classification_import_button)
        csv_actions.addWidget(self.classification_export_button)
        classifications_layout.addLayout(csv_actions)
        self.classifications_section = classifications

        self.workspace_tabs = QTabWidget()
        self.workspace_tabs.setObjectName("workspaceTabs")
        self.workspace_tabs.addTab(
            datasets, self._icon("/mActionArrowDown.svg", QStyle.SP_ArrowDown), "Download"
        )
        self.workspace_tabs.addTab(
            submit, self._icon("/mActionSaveEdits.svg", QStyle.SP_DialogSaveButton), "Save"
        )
        self.workspace_tabs.addTab(
            create, self._icon("/mActionCapturePolygon.svg", QStyle.SP_FileDialogNewFolder),
            "Create New",
        )
        self.workspace_tabs.addTab(
            boundaries,
            self._icon("/mIconPolygonLayer.svg", QStyle.SP_FileDialogDetailedView),
            "Boundaries",
        )
        self.workspace_tabs.addTab(
            classifications,
            self._icon("/mActionOpenTable.svg", QStyle.SP_FileDialogDetailedView),
            "Classifications",
        )
        # Do not inflate the tallest tab's size hint; it made simple tabs such
        # as Boundaries look like an oversized empty panel on smaller screens.
        self.workspace_tabs.setMinimumHeight(self.workspace_tabs.sizeHint().height())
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
        return max(12, int(spacing * 1.4))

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
        widget.setMinimumHeight(30)
        group_layout.addWidget(widget)
        layout.addWidget(group)
        return group

    def _toggle_login_settings(self, show_settings):
        """Flip the login card between the sign-in view and server settings.

        The gear shows the server URL + Default reset; toggling it off returns
        to the username/password/Connect sign-in view.
        """
        self.server_field.setVisible(show_settings)
        self.default_button.setVisible(show_settings)
        self.username_field.setVisible(not show_settings)
        self.password_field.setVisible(not show_settings)
        self.connect_button.setVisible(not show_settings)
        self.login_section.setTitle("Server settings" if show_settings else "Sign in")
        self.settings_button.setToolTip(
            "Back to sign in" if show_settings else "Server settings"
        )
        self.settings_button.setText(
            "Back to sign in" if show_settings else "Connection settings"
        )

    def _reset_settings_to_default(self):
        """Restore the default server URL in the field and the stored setting."""
        self.server_edit.setText(DEFAULT_SERVER_URL)
        QSettings().setValue("gis-sync/server-url", DEFAULT_SERVER_URL)
        self._message("Server settings reset to default.")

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

    # Progress is reported only through the QGIS message bar (info box); keep a
    # single alias so status updates read clearly at the call sites.
    _status = _message

    def _begin_busy(self, text=None):
        """Show the cycling busy bar for a download/upload and paint it now.

        The following network call blocks in a nested event loop, so the bar is
        forced to paint before it starts and keeps animating while it runs.
        """
        if text is not None:
            self._message(text)
        self.busy_bar.show()
        # Paint the busy state before the blocking request begins.
        QApplication.processEvents()

    def _end_busy(self):
        self.busy_bar.hide()
        QApplication.processEvents()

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
        self._begin_busy("Connecting…")
        try:
            client = CentralHubClient(server)
            identity = client.login(username, password)
            capabilities = validate_capabilities(client.capabilities())
            catalog = normalize_catalog(client.datasets(), capabilities["datasets"])
            self.client = client
            self.catalog = catalog
            self.capabilities = capabilities
            self.writable_datasets = submission_datasets(capabilities)
            self.parcel_drawing_mode = parcel_drawing_mode(capabilities)
            self.parcel_barangays = parcel_barangays(capabilities)
            self.zoning_plan_types = zoning_plan_types(capabilities)
            self.hazard_categories = hazard_categories(capabilities)
            self.field_options = dict(
                (dataset, field_options(capabilities, dataset))
                for dataset in capabilities["datasets"]
            )
            self._load_classification_banks()
            self.boundaries_available, self.boundaries_color = boundaries_capability(
                capabilities
            )
            self.boundaries_button.setEnabled(self.boundaries_available)
            self._refresh_boundary_preview()
            self._refresh_create_barangay()
            self._refresh_create_plan()
            self._show_lgu_name(capabilities.get("lgu_name"))
            QSettings().setValue("gis-sync/server-url", server)
            self.password_edit.clear()
            self._status(
                "Connected as {0} ({1}) · API {2}".format(
                    identity["username"], identity.get("role") or "Viewer",
                    capabilities["api_version"],
                )
            )
            self._populate_catalog()
            self._populate_submit_layers()
            self.header_refresh_button.setEnabled(True)
            self.header_refresh_button.show()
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
            self._message(str(exc), Qgis.Critical)
        finally:
            self._end_busy()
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
        self.parcel_drawing_mode = PARCEL_MODE_BARANGAY
        self.parcel_barangays = []
        self.zoning_plan_types = []
        self.hazard_categories = []
        self.field_options = {}
        self.classification_rows = []
        self.classification_terms_by_bank = {}
        self.classification_banks = []
        self.classification_bank_combo.clear()
        self.classification_table.setRowCount(0)
        self._refresh_create_plan()
        self.active_layer_id = None
        self.dataset_combo.clear()
        self.revision_combo.clear()
        self.load_button.setEnabled(False)
        self.header_refresh_button.setEnabled(False)
        self.header_refresh_button.hide()
        self.edit_button.setEnabled(False)
        self.add_parcel_button.setEnabled(False)
        self.boundaries_button.setEnabled(False)
        self.boundaries_available = False
        self.boundaries_color = DEFAULT_BOUNDARY_COLOR
        self.boundary_collection = None
        self.boundaries_preview.setBoundaryCollection(None)
        self._baseline_ids = {}
        self.disconnect_button.setEnabled(False)
        self.disconnect_button.hide()
        self.submit_button.setEnabled(False)
        self._status("Not connected")
        for widget in self.authenticated_widgets:
            widget.hide()
        # Always reappear on the sign-in view, never the server settings.
        self.settings_button.setChecked(False)
        self.login_section.show()

    def _load_classification_banks(self):
        try:
            payload = self.client.classifications()
            self.classification_icons = list(payload.get("icons") or [])
            self.classification_terms_by_bank = {}
            for row in payload.get("classifications", []):
                bank = row.get("bank")
                if bank:
                    self.classification_terms_by_bank.setdefault(bank, []).append(row)
            if not self.classification_icons:
                self.classification_icons = [
                    {"code": row.get("icon"), "name": row.get("name")}
                    for row in self.classification_terms_by_bank.get(
                        "business_permits", []
                    )
                    if row.get("icon")
                ]
            self.classification_icon_combo.clear()
            for icon in self.classification_icons:
                icon_code = str(icon.get("code") or "")
                icon_path = os.path.join(LUCIDE_ICONS_DIR, icon_code + ".svg")
                if icon_code and os.path.exists(icon_path):
                    self.classification_icon_combo.addItem(
                        QIcon(icon_path), str(icon.get("name") or icon_code), icon_code
                    )
            self.classification_banks = []
            for bank in payload.get("banks", []):
                if bank.get("id") != "hazards" or not self.hazard_categories:
                    self.classification_banks.append(bank)
            # The API stores hazard terms in one compatibility bank, while the
            # UI presents the real hazard models as separate nested banks.
            for category_id, label in self.hazard_categories:
                self.classification_banks.append({
                    "id": "hazards:" + category_id,
                    "label": label,
                })
        except ApiError as exc:
            self._message(str(exc), Qgis.Warning)
            self.classification_banks = []
            self.classification_icons = []
            self.classification_icon_combo.clear()
        self._classification_family_changed()

    @staticmethod
    def _classification_family(bank_id):
        if bank_id in ("flup", "clup", "zoning"):
            return "zoning"
        if str(bank_id or "").startswith("hazards:"):
            return "hazards"
        return bank_id

    @staticmethod
    def _classification_api_bank(bank_id):
        return "hazards" if str(bank_id or "").startswith("hazards:") else bank_id

    @staticmethod
    def _hazard_term_category(row):
        code = str(row.get("code") or "").lower()
        if code.startswith("flood-"):
            return "flood"
        if code.startswith("lsl-") or code.startswith("landslide-"):
            return "landslide"
        if code.startswith("ss-") or code.startswith("storm-surge-"):
            return "storm_surge"
        if code.startswith("gs-") or code.startswith("ground-shaking-"):
            return "ground_shaking"
        return None

    @staticmethod
    def _classification_code_for_bank(bank_id, code):
        text = str(code or "").strip()
        if not str(bank_id or "").startswith("hazards:"):
            return text
        category = str(bank_id).split(":", 1)[1]
        prefixes = {
            "flood": "flood-", "landslide": "lsl-",
            "storm_surge": "ss-", "ground_shaking": "gs-",
        }
        prefix = prefixes.get(category, "")
        return text if text.lower().startswith(prefix) else prefix + text

    def _classification_family_changed(self, *_args):
        """Show only banks belonging to the selected domain family."""
        family = self.classification_family_combo.currentData()
        is_business = family == "business_permits"
        self.classification_icon_field.setVisible(is_business)
        self.classification_table.horizontalHeaderItem(2).setText(
            "Icon" if is_business else "Color"
        )
        previous = self.classification_bank_combo.currentData()
        self.classification_bank_combo.blockSignals(True)
        self.classification_bank_combo.clear()
        for bank in self.classification_banks:
            bank_id = bank.get("id")
            if self._classification_family(bank_id) == family:
                self.classification_bank_combo.addItem(bank.get("label"), bank_id)
        index = self.classification_bank_combo.findData(previous)
        if index >= 0:
            self.classification_bank_combo.setCurrentIndex(index)
        self.classification_bank_combo.blockSignals(False)
        self.refresh_classifications()

    def refresh_classifications(self, *_args):
        if self.client is None:
            return
        bank = self.classification_bank_combo.currentData()
        if not bank:
            self.classification_rows = []
            self.classification_table.setRowCount(0)
            return
        is_business = bank == "business_permits"
        self.classification_icon_field.setVisible(is_business)
        self.classification_table.horizontalHeaderItem(2).setText(
            "Icon" if is_business else "Color"
        )
        try:
            payload = self.client.classifications(
                bank=self._classification_api_bank(bank)
            )
            self.classification_rows = payload.get("classifications", [])
            if str(bank).startswith("hazards:"):
                category = str(bank).split(":", 1)[1]
                self.classification_rows = [
                    row for row in self.classification_rows
                    if self._hazard_term_category(row) == category
                ]
            self.classification_terms_by_bank[bank] = list(self.classification_rows)
            self.classification_table.setRowCount(len(self.classification_rows))
            for row_index, row in enumerate(self.classification_rows):
                values = (row.get("code"), row.get("name"), "")
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value or ""))
                    # Defense in depth with NoEditTriggers: even if another
                    # code path changes the view's triggers later, neither a
                    # double-click nor keyboard input may edit preview cells.
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    if column == 2 and is_business:
                        icon_name = row.get("icon") or row.get("code") or "other"
                        icon_path = os.path.join(
                            LUCIDE_WHITE_ICONS_DIR, icon_name + ".svg"
                        )
                        if os.path.exists(icon_path):
                            item.setIcon(QIcon(icon_path))
                        color = QColor(str(row.get("color") or ""))
                        if color.isValid():
                            item.setBackground(color)
                        item.setToolTip(icon_name.replace("_", " ").title())
                    if column == 2 and not is_business:
                        color = QColor(str(row.get("color") or ""))
                        if color.isValid():
                            item.setBackground(color)
                            item.setToolTip(color.name().upper())
                    self.classification_table.setItem(row_index, column, item)
        except ApiError as exc:
            self._message(str(exc), Qgis.Critical)

    def _classification_selected(self):
        indexes = self.classification_table.selectionModel().selectedRows()
        if not indexes:
            return
        row = self.classification_rows[indexes[0].row()]
        self.classification_code_edit.setText(row.get("code") or "")
        self.classification_name_edit.setText(row.get("name") or "")
        icon_index = self.classification_icon_combo.findData(
            row.get("icon") or row.get("code")
        )
        if icon_index >= 0:
            self.classification_icon_combo.setCurrentIndex(icon_index)
        self.classification_color_edit.setText(row.get("color") or "#9E9E9E")
        self._classification_color_typed()

    def _classification_color_chosen(self, color):
        if color.isValid():
            self.classification_color_edit.setText(color.name().upper())

    def _classification_color_typed(self):
        color = QColor(self.classification_color_edit.text().strip())
        if color.isValid():
            self.classification_color_edit.setText(color.name().upper())
            self.classification_color_button.setColor(color)

    def new_classification(self):
        """Deselect the preview row and reset the editor for a new term."""
        self.classification_table.clearSelection()
        self.classification_table.setCurrentCell(-1, -1)
        self.classification_code_edit.clear()
        self.classification_name_edit.clear()
        self.classification_icon_combo.setCurrentIndex(0)
        self.classification_color_edit.setText("#9E9E9E")
        self._classification_color_typed()
        self.classification_code_edit.setFocus()

    def save_classification(self):
        if self.client is None:
            return
        selected_bank = self.classification_bank_combo.currentData()
        payload = {
            "bank": self._classification_api_bank(
                selected_bank
            ),
            "code": self._classification_code_for_bank(
                selected_bank,
                self.classification_code_edit.text().strip()
                or self.classification_name_edit.text().strip(),
            ),
            "name": self.classification_name_edit.text().strip(),
            "color": self.classification_color_edit.text().strip(),
            "icon": (
                self.classification_icon_combo.currentData()
                if selected_bank == "business_permits" else ""
            ),
        }
        try:
            self.client.save_classification(payload)
            self.refresh_classifications()
            self._message("Classification bank updated.")
        except ApiError as exc:
            self._message(str(exc), Qgis.Critical)

    def remove_classification(self):
        indexes = self.classification_table.selectionModel().selectedRows()
        if self.client is None or not indexes:
            self._message("Select a classification to remove.", Qgis.Warning)
            return
        row = self.classification_rows[indexes[0].row()]
        confirm = QMessageBox.question(
            self, "Remove classification?",
            "Remove {0} from this classification bank?".format(row.get("name")),
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
        )
        if confirm != QMessageBox.Yes:
            return
        try:
            self.client.remove_classification(row["id"])
            self.refresh_classifications()
            self._message("Classification removed.")
        except ApiError as exc:
            self._message(str(exc), Qgis.Critical)

    def import_classifications_csv(self):
        if self.client is None:
            return
        filename, _selected = QFileDialog.getOpenFileName(self, "Import classifications", "", "CSV files (*.csv)")
        if not filename:
            return
        try:
            with open(filename, "r", newline="", encoding="utf-8-sig") as stream:
                rows = list(csv.DictReader(stream))
            selected_bank = self.classification_bank_combo.currentData()
            for row in rows:
                row["bank"] = row.get("bank") or self._classification_api_bank(
                    selected_bank
                )
                row["code"] = self._classification_code_for_bank(
                    selected_bank, row.get("code") or row.get("name")
                )
            result = self.client.import_classifications(rows)
            self.refresh_classifications()
            self._message("Imported {0} new and {1} updated classifications.".format(result.get("created", 0), result.get("updated", 0)))
        except (IOError, ValueError, ApiError) as exc:
            self._message(str(exc), Qgis.Critical)

    def export_classifications_csv(self):
        filename, _selected = QFileDialog.getSaveFileName(self, "Export classifications", "classifications.csv", "CSV files (*.csv)")
        if not filename:
            return
        try:
            with open(filename, "w", newline="", encoding="utf-8") as stream:
                fields = ("bank", "code", "name", "color", "icon")
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                for row in self.classification_rows:
                    writer.writerow({"bank": row.get("bank"), "code": row.get("code"), "name": row.get("name"), "color": row.get("color"), "icon": row.get("icon")})
            self._message("Classification CSV exported.")
        except IOError as exc:
            self._message(str(exc), Qgis.Critical)

    def _show_lgu_name(self, name):
        name = str(name or "").strip()
        text = "TopMap Solutions"
        if name:
            text += " · " + name
        self.vendor_label.setText(text)
        self.boundaries_lgu_label.setText(
            "Area: {0}".format(name) if name else ""
        )

    def _populate_catalog(self):
        self.dataset_combo.clear()
        for item in self.catalog:
            label = item.get("name", item["id"])
            self.dataset_combo.addItem(label, item["id"])
        self.load_button.setEnabled(bool(self.catalog))
        self._dataset_changed()

    def refresh_current(self, quiet=False):
        """Header refresh: reload datasets, versions, and the save layer list.

        Keeps the current dataset selected when it is still available, so a staff
        member can pull in a freshly published version without reconnecting.

        ``quiet`` runs the same reload without the busy bar or the "refreshed"
        toast — used after publishing so the newly created server version
        appears without clobbering the sync result.
        """
        if self.client is None:
            return
        current = self.dataset_combo.currentData()
        self.header_refresh_button.setEnabled(False)
        if not quiet:
            self._begin_busy("Refreshing from Central Hub…")
        try:
            advertised = self.capabilities["datasets"] if self.capabilities else None
            self.catalog = normalize_catalog(self.client.datasets(), advertised)
            self._populate_catalog()
            index = self.dataset_combo.findData(current)
            if index >= 0:
                self.dataset_combo.setCurrentIndex(index)
            self._populate_submit_layers()
            if not quiet:
                self._message("Datasets and versions refreshed.")
        except (ApiError, ProtocolError) as exc:
            if not quiet:
                self._message(str(exc), Qgis.Critical)
        finally:
            if not quiet:
                self._end_busy()
            self.header_refresh_button.setEnabled(self.client is not None)

    def _auto_refresh(self):
        """Reload the catalog/versions after a sync, same as the manual refresh.

        Runs quietly and must never turn a successful sync into a visible error,
        so any failure here is swallowed — the manual refresh button remains.
        """
        if self.client is None or not hasattr(self.client, "datasets"):
            return
        try:
            self.refresh_current(quiet=True)
        except Exception:  # noqa: BLE001 - never let auto-refresh break a sync
            pass

    # Backward-compatible alias for older projects/tests.
    reload_catalog = refresh_current

    def _dataset_changed(self, *_args):
        dataset_id = self.dataset_combo.currentData()
        item = next((row for row in self.catalog if row["id"] == dataset_id), None)
        if item is None:
            return
        self._refresh_download_barangay(dataset_id)
        self._refresh_download_plan(dataset_id)
        self._reload_download_versions(dataset_id)

    def _refresh_download_plan(self, dataset_id):
        """Show the plan/category picker for zoning and hazard layers."""
        options = (
            self.zoning_plan_types if dataset_id == "clup"
            else self.hazard_categories if dataset_id == "hazards" else []
        )
        show = bool(options)
        if show:
            current = self.download_plan_combo.currentData()
            self.download_plan_combo.blockSignals(True)
            self.download_plan_combo.clear()
            for plan_id, label in options:
                self.download_plan_combo.addItem(label, plan_id)
            index = self.download_plan_combo.findData(current)
            if index >= 0:
                self.download_plan_combo.setCurrentIndex(index)
            self.download_plan_combo.blockSignals(False)
            label = self.download_plan_field.layout().itemAt(0).widget()
            label.setText("Plan" if dataset_id == "clup" else "Type")
        self.download_plan_field.setVisible(show)

    def _download_plan_type(self):
        """The selected plan type on Download, or None when not applicable."""
        if self.dataset_combo.currentData() == "clup" and self.zoning_plan_types:
            return self.download_plan_combo.currentData()
        return None

    def _download_hazard_category(self):
        if self.dataset_combo.currentData() == "hazards" and self.hazard_categories:
            return self.download_plan_combo.currentData()
        return None

    def _download_plan_changed(self, *_args):
        self._reload_download_versions(self.dataset_combo.currentData())

    def _refresh_download_barangay(self, dataset_id):
        """Offer all parcels or a single barangay on Download."""
        parcel_scopes = (
            dataset_id == "parcels"
            and self.parcel_drawing_mode == PARCEL_MODE_BARANGAY
            and bool(self.parcel_barangays)
        )
        self.download_parcel_scope_field.setVisible(parcel_scopes)
        hide_versions = parcel_scopes and self._download_all_parcels()
        self.download_year_field.setVisible(not hide_versions)
        self.download_revision_field.setVisible(not hide_versions)
        show_barangay = (
            parcel_scopes
            and self.download_parcel_scope_combo.currentData() == "barangay"
        )
        if show_barangay:
            current = self.download_barangay_combo.currentText()
            self.download_barangay_combo.blockSignals(True)
            self.download_barangay_combo.clear()
            for name in self.parcel_barangays:
                self.download_barangay_combo.addItem(name, name)
            index = self.download_barangay_combo.findText(current)
            if index >= 0:
                self.download_barangay_combo.setCurrentIndex(index)
            self.download_barangay_combo.blockSignals(False)
        self.download_barangay_field.setVisible(show_barangay)

    def _download_parcel_scope_changed(self, *_args):
        self._refresh_download_barangay(self.dataset_combo.currentData())
        self._reload_download_versions(self.dataset_combo.currentData())

    def _download_all_parcels(self):
        return (
            self.dataset_combo.currentData() == "parcels"
            and self.parcel_drawing_mode == PARCEL_MODE_BARANGAY
            and self.download_parcel_scope_combo.currentData() == "all"
        )

    def _download_barangay(self):
        """The barangay selected on Download, or None when not applicable."""
        if (
            self.dataset_combo.currentData() == "parcels"
            and self.parcel_drawing_mode == PARCEL_MODE_BARANGAY
            and self.parcel_barangays
            and self.download_parcel_scope_combo.currentData() == "barangay"
        ):
            return self.download_barangay_combo.currentData()
        return None

    def _download_barangay_changed(self, *_args):
        self._reload_download_versions(self.dataset_combo.currentData())

    def _reload_download_versions(self, dataset_id):
        """Fetch the dataset's year/version history for the Download pickers."""
        barangay = self._download_barangay()
        plan_type = self._download_plan_type()
        hazard_category = self._download_hazard_category()
        self._versions = []
        if self.client is not None and self._download_all_parcels():
            # Parcel versions are published independently per barangay.  A
            # single year/version can therefore represent only one subset.
            # ``current`` with no barangay is the API contract for combining
            # every barangay's own currently published parcel version.
            self._download_has_data = True
            self.year_combo.blockSignals(True)
            self.year_combo.clear()
            self.year_combo.addItem("All published barangays", None)
            self.year_combo.setEnabled(False)
            self.year_combo.blockSignals(False)
            # Keep the resolved version visible even though the combined
            # parcel download has no meaningful year/version choices.
            self.download_revision_field.show()
            self.revision_combo.clear()
            self.revision_combo.addItem("Current published per barangay", "current")
            self.revision_combo.setEnabled(False)
            self.load_button.setEnabled(True)
            return
        self.download_year_field.show()
        self.download_revision_field.show()
        if self.client is not None and dataset_id and hasattr(self.client, "versions"):
            try:
                payload = self.client.versions(
                    dataset_id, barangay=barangay, plan_type=plan_type
                )
                rows = payload.get("versions") if isinstance(payload, dict) else None
                if isinstance(rows, list):
                    # Keep superseded published history through the live
                    # revision, but exclude newer working versions. Central Hub
                    # marks only the live row as ``published=true``; older rows
                    # remain valid history even when that flag becomes false.
                    self._versions = published_version_history(rows)
            except Exception:  # optional enhancement; never block Download
                self._versions = []
        # A selected barangay or plan (FLUP/CLUP/Zoning) with no versions has
        # nothing to download: show "No data" and disable Load instead of falling
        # back to the catalog's current_revision — that belongs to the dataset as
        # a whole, so loading it would fetch an empty/wrong layer for this plan.
        if (barangay is not None or plan_type is not None) and not self._versions:
            self._show_download_no_data()
            return
        self._download_has_data = True
        self.year_combo.setEnabled(True)
        self.revision_combo.setEnabled(True)
        self.year_combo.blockSignals(True)
        self.year_combo.clear()
        self.year_combo.addItem("Latest published", None)
        years = sorted({r.get("year") for r in self._versions if r.get("year")}, reverse=True)
        for year in years:
            self.year_combo.addItem(str(year), year)
        self.year_combo.blockSignals(False)
        self._year_changed()
        self.load_button.setEnabled(self.client is not None)

    def _show_download_no_data(self):
        """Mark the Download pickers as empty and block Load."""
        self._download_has_data = False
        self.year_combo.blockSignals(True)
        self.year_combo.clear()
        self.year_combo.addItem("No data", None)
        self.year_combo.setEnabled(False)
        self.year_combo.blockSignals(False)
        self.revision_combo.blockSignals(True)
        self.revision_combo.clear()
        self.revision_combo.addItem("No data", None)
        self.revision_combo.setEnabled(False)
        self.revision_combo.blockSignals(False)
        self.load_button.setEnabled(False)

    def _year_changed(self, *_args):
        self.revision_combo.clear()
        dataset_id = self.dataset_combo.currentData()
        item = next((row for row in self.catalog if row["id"] == dataset_id), None)
        year = self.year_combo.currentData()
        if year is None:
            self.download_revision_field.show()
            self.revision_combo.setEnabled(False)
            # "Latest published" must reflect the newest version actually fetched
            # for the selected plan (FLUP/CLUP/Zoning), not the catalog's single
            # current_revision, which ignores the plan and looks stuck on one id.
            latest = self._latest_version_row()
            if latest is not None:
                self.revision_combo.addItem(
                    "{0} — Version {1} (current)".format(
                        latest.get("year"), latest.get("version")
                    ),
                    latest.get("revision"),
                )
                return
            revision = item.get("current_revision") if item else None
            label = "Current version"
            parts = str(revision or "").split(":")
            if len(parts) == 3 and parts[1] and parts[2]:
                label = "{0} — Version {1} (current)".format(parts[1], parts[2])
            self.revision_combo.addItem(label, revision or "current")
            return
        self.download_revision_field.show()
        self.revision_combo.setEnabled(True)
        latest = self._latest_version_row()
        for row in self._versions:
            if row.get("year") != year:
                continue
            label = "Version {0}{1}".format(
                row.get("version"),
                " (current)" if latest and row.get("revision") == latest.get("revision")
                else "",
            )
            self.revision_combo.addItem(label, row.get("revision"))

    def _latest_version_row(self):
        """The newest fetched published version (by year/version), or None."""
        rows = [
            r for r in self._versions
            if r.get("published") is True
            and r.get("year") is not None and r.get("version") is not None
        ]
        if not rows:
            return None
        return max(rows, key=lambda r: (r.get("year"), r.get("version")))

    def load_dataset(self):
        if self.client is None or not self._download_has_data:
            return
        dataset = self.dataset_combo.currentData()
        all_parcels = self._download_all_parcels()
        revision = self.revision_combo.currentData() or "current"
        if all_parcels:
            revision = "current"
        barangay = self._download_barangay()
        plan_type = self._download_plan_type()
        hazard_category = self._download_hazard_category()
        self.load_button.setEnabled(False)
        self._begin_busy("Loading {0}…".format(dataset))
        try:
            pages = []
            cursor = None
            while True:
                page = self.client.features(
                    dataset, revision=revision, cursor=cursor, barangay=barangay,
                    plan_type=plan_type,
                    hazard_category=hazard_category,
                )
                pages.append(page)
                _features, cursor = feature_page(page)
                if not cursor:
                    break
            collection = merge_feature_pages(pages)
            # clup has no barangay, so the plan label fills the name's suffix.
            plan_label = dict(self.zoning_plan_types).get(plan_type) if plan_type else None
            hazard_label = dict(self.hazard_categories).get(hazard_category) if hazard_category else None
            name = self._layer_display_name(
                dataset, revision, barangay or plan_label or hazard_label
            )
            layer = load_feature_collection(
                name, collection, dataset=dataset,
                choices=self.field_options.get(dataset),
                classifications=self._layer_classifications(
                    dataset, plan_type, hazard_category
                ),
            )
            layer.setCustomProperty("gis-sync/dataset", dataset)
            layer.setCustomProperty("gis-sync/revision", str(revision))
            if all_parcels:
                # This layer combines independently versioned barangays and
                # cannot safely be submitted as one parcel version.
                layer.setCustomProperty("gis-sync/reference-only", True)
                layer.setReadOnly(True)
            if barangay:
                # Remember the barangay so an edit saves back to the same one.
                layer.setCustomProperty("gis-sync/barangay", barangay)
            if plan_type:
                # Remember which plan layer this is (FLUP / CLUP / Zoning).
                layer.setCustomProperty("gis-sync/plan_type", plan_type)
            if hazard_category:
                layer.setCustomProperty("gis-sync/hazard_category", hazard_category)
            # A new feature drawn on this loaded version defaults to the same plan
            # year, and (for datasets like clup) auto-generates its required id,
            # so the attribute form no longer opens on NULL required fields.
            apply_edit_defaults(layer, dataset, year=revision_year(revision))
            # Mirror the web map's per-category colors (clup, hazards) so a saved
            # edit carries them back (new categories keep their QGIS color
            # server-side). A no-op for datasets that aren't colored by category.
            apply_classification_colors(layer, dataset)
            if dataset == "parcels":
                # Keep the land-class outline and identify each polygon by PIN.
                apply_parcel_pin_labels(layer)
            if dataset == "business_permits":
                # Show the same per-category pin markers as the web map.
                apply_business_markers(
                    layer, self._layer_classifications(dataset, plan_type)
                )
            self.active_layer_id = layer.id()
            # Remember the loaded content so an unchanged layer is not re-saved
            # as an identical next version.
            self._store_baseline_fingerprint(layer, dataset)
            self.edit_button.setText("Start editing")
            self.edit_button.setEnabled(not all_parcels)
            self.add_parcel_button.setEnabled(dataset == "parcels" and not all_parcels)
            self._populate_submit_layers()
            self._status(
                "Loaded {0:,} {1} features · version {2}".format(
                    layer.featureCount(), dataset, revision
                )
            )
            self._message("{0} loaded from Central Hub.".format(dataset.title()))
            # Loading is read-only and creates no server version. Keep the
            # chosen year/version selected instead of rebuilding both pickers
            # and jumping back to "Latest published". Staff can use the header
            # refresh button explicitly when they want newer server state.
        except (ApiError, ProtocolError) as exc:
            self._message(str(exc), Qgis.Critical)
        finally:
            self._end_busy()
            self.load_button.setEnabled(self.client is not None)

    def load_boundaries(self):
        """Load the LGU's barangay boundaries as a read-only violet overlay."""
        if self.client is None or not self.boundaries_available:
            return
        self.boundaries_button.setEnabled(False)
        self._begin_busy("Loading barangay boundaries…")
        try:
            collection = self.boundary_collection or self.client.boundaries()
            # Validate it is a GeoJSON FeatureCollection before loading.
            feature_page(collection)
            self.boundary_collection = collection
            self.boundaries_preview.setBoundaryCollection(
                collection, self.boundaries_color
            )
            layer = load_boundary_overlay(collection, color=self.boundaries_color)
            count = layer.featureCount()
            self._status(
                "Loaded {0:,} barangay boundaries.".format(count)
            )
            self._message("Barangay boundaries loaded from Central Hub.")
        except (ApiError, ProtocolError) as exc:
            self._message(str(exc), Qgis.Critical)
        finally:
            self._end_busy()
            self.boundaries_button.setEnabled(
                self.client is not None and self.boundaries_available
            )

    def _refresh_boundary_preview(self):
        """Fetch once for the tab; the Add action reuses these exact bytes."""
        if self.client is None or not self.boundaries_available:
            self.boundary_collection = None
            self.boundaries_preview.setBoundaryCollection(None)
            return
        try:
            collection = self.client.boundaries()
            feature_page(collection)
            self.boundary_collection = collection
            self.boundaries_preview.setBoundaryCollection(
                collection, self.boundaries_color
            )
        except (ApiError, ProtocolError):
            self.boundary_collection = None
            self.boundaries_preview.setBoundaryCollection(None)

    def start_editing(self):
        layer = QgsProject.instance().mapLayer(self.active_layer_id)
        if layer is None:
            self.edit_button.setEnabled(False)
            self._message("Load a Central Hub dataset first.", Qgis.Warning)
            return
        if layer.isEditable() or layer.startEditing():
            self._capture_baseline_ids(layer)
            self._status(
                "Editing {0}. Use QGIS editing tools, then save when ready.".format(
                    layer.name()
                )
            )
            self.edit_button.setText("Editing")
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
        self.new_parcel_button.setText("New layer")
        self.add_parcel_button.setText("Add {0}".format(singular))
        self.add_parcel_button.setIcon(self._icon(
            "/mActionCapturePoint.svg" if dataset == "business_permits"
            else "/mActionCapturePolygon.svg",
            QStyle.SP_FileDialogNewFolder,
        ))
        self.add_parcel_button.setEnabled(False)
        self._refresh_create_barangay()
        self._refresh_create_plan()

    def _refresh_create_plan(self):
        """Show the plan/category picker for zoning and hazard layers."""
        dataset = self.create_dataset_combo.currentData() or "parcels"
        options = (
            self.zoning_plan_types if dataset == "clup"
            else self.hazard_categories if dataset == "hazards" else []
        )
        show = bool(options)
        if show:
            current = self.create_plan_combo.currentData()
            self.create_plan_combo.blockSignals(True)
            self.create_plan_combo.clear()
            for plan_id, label in options:
                self.create_plan_combo.addItem(label, plan_id)
            index = self.create_plan_combo.findData(current)
            if index >= 0:
                self.create_plan_combo.setCurrentIndex(index)
            self.create_plan_combo.blockSignals(False)
            label = self.create_plan_field.layout().itemAt(0).widget()
            label.setText("Plan" if dataset == "clup" else "Type")
        self.create_plan_field.setVisible(show)

    def _create_plan_type(self):
        """The selected plan type on Create New, or None when not applicable."""
        if self.create_dataset_combo.currentData() == "clup" and self.zoning_plan_types:
            return self.create_plan_combo.currentData()
        return None

    def _create_hazard_category(self):
        if self.create_dataset_combo.currentData() == "hazards" and self.hazard_categories:
            return self.create_plan_combo.currentData()
        return None

    def _layer_classifications(self, dataset, plan_type=None, hazard_category=None):
        """Return the active plan bank for QGIS's classification dropdown."""
        if self.client is None:
            return []
        if dataset == "clup":
            bank = plan_type or "clup"
        elif dataset == "business_permits":
            bank = "business_permits"
        elif dataset == "hazards":
            bank = "hazards"
        else:
            return []
        cached = self.classification_terms_by_bank.get(bank)
        if cached:
            rows = list(cached)
            if dataset == "hazards" and hazard_category:
                rows = [
                    row for row in rows
                    if self._hazard_term_category(row) == hazard_category
                ]
            return rows
        try:
            payload = self.client.classifications(bank=bank)
            rows = payload.get("classifications", [])
            self.classification_terms_by_bank[bank] = list(rows)
            if dataset == "hazards" and hazard_category:
                rows = [
                    row for row in rows
                    if self._hazard_term_category(row) == hazard_category
                ]
            return rows
        except ApiError as exc:
            self._message(str(exc), Qgis.Warning)
            return []

    def _refresh_create_barangay(self):
        """Show the barangay picker only for parcels in barangay mode."""
        dataset = self.create_dataset_combo.currentData() or "parcels"
        show = (
            dataset == "parcels"
            and self.parcel_drawing_mode == PARCEL_MODE_BARANGAY
            and bool(self.parcel_barangays)
        )
        if show:
            current = self.create_barangay_combo.currentText()
            self.create_barangay_combo.blockSignals(True)
            self.create_barangay_combo.clear()
            for name in self.parcel_barangays:
                self.create_barangay_combo.addItem(name, name)
            index = self.create_barangay_combo.findText(current)
            if index >= 0:
                self.create_barangay_combo.setCurrentIndex(index)
            self.create_barangay_combo.blockSignals(False)
        self.create_barangay_field.setVisible(show)

    def create_entry_layer(self):
        """Create an editable workspace for the selected Central Hub dataset."""
        dataset = self.create_dataset_combo.currentData() or "parcels"
        year = self.year_spin.value()
        barangay = None
        if (
            dataset == "parcels"
            and self.parcel_drawing_mode == PARCEL_MODE_BARANGAY
            and self.parcel_barangays
        ):
            barangay = self.create_barangay_combo.currentData()
        plan_type = self._create_plan_type()
        hazard_category = self._create_hazard_category()
        layer = create_empty_dataset_layer(
            dataset, year=year, barangay=barangay, plan_type=plan_type,
            hazard_category=hazard_category,
            choices=self.field_options.get(dataset),
            classifications=self._layer_classifications(
                dataset, plan_type, hazard_category
            ),
        )
        self.active_layer_id = layer.id()
        self._activate_layer(layer)
        layer.startEditing()
        self._watch_layer_changes(layer)
        self.edit_button.setText("Data-entry layer is ready for editing")
        self.edit_button.setEnabled(False)
        self.add_parcel_button.setEnabled(True)
        self._populate_submit_layers()
        location_action = "place a point" if dataset == "business_permits" else "draw a polygon"
        self._status(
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
        self._status(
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
            if dataset and not layer.customProperty("gis-sync/reference-only"):
                layers.append((layer, dataset))
        return layers

    def _watch_layer_changes(self, layer):
        """Keep Save controls synchronized while a data-entry layer changes."""
        if layer.customProperty("gis-sync/form-watch"):
            return
        layer.setCustomProperty("gis-sync/form-watch", True)
        dataset = layer.customProperty("gis-sync/dataset")

        def refresh_rendering():
            if classification_field(dataset):
                apply_classification_colors(layer, dataset)

        layer.featureAdded.connect(
            lambda _fid: (refresh_rendering(), self._refresh_submit_state())
        )
        layer.featureDeleted.connect(lambda _fid: self._refresh_submit_state())
        layer.attributeValueChanged.connect(
            lambda _fid, _index, _value: (
                refresh_rendering(), self._refresh_submit_state()
            )
        )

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
        self._refresh_submit_barangays(layer, dataset)
        if layer is None:
            self.submit_button.setToolTip("Load a Central Hub dataset to save edits.")
        elif not enabled:
            self.submit_button.setToolTip(
                "Central Hub does not allow saving for '{0}'.".format(dataset)
            )
        else:
            self.submit_button.setToolTip(
                "Publish these edits immediately as the next Central Hub version."
            )

    def _refresh_submit_barangays(self, layer, dataset):
        """Show a barangay picker for parcels, filled from the layer's features."""
        # City/municipal mode draws one version for the whole LGU, so no
        # barangay choice is shown; the server keys it under the city name.
        if (
            dataset != "parcels"
            or layer is None
            or self.parcel_drawing_mode == PARCEL_MODE_CITY
        ):
            self.submit_barangay_field.hide()
            return
        current = self.submit_barangay_combo.currentText()
        names = set()
        stored_barangay = layer.customProperty("gis-sync/barangay")
        if stored_barangay:
            names.add(str(stored_barangay).strip())
        field_index = layer.fields().indexOf("barangay_name")
        if field_index >= 0:
            for feature in layer.getFeatures():
                value = feature.attribute("barangay_name")
                if value:
                    names.add(str(value).strip())
        self.submit_barangay_combo.blockSignals(True)
        self.submit_barangay_combo.clear()
        for name in sorted(names):
            self.submit_barangay_combo.addItem(name, name)
        index = self.submit_barangay_combo.findText(current)
        if index >= 0:
            self.submit_barangay_combo.setCurrentIndex(index)
        self.submit_barangay_combo.blockSignals(False)
        self.submit_barangay_field.show()

    def _submit_barangay(self, layer, dataset):
        """The barangay a save targets, or None when not applicable."""
        city_mode = (
            dataset == "parcels"
            and self.parcel_drawing_mode == PARCEL_MODE_CITY
        )
        if dataset != "parcels" or city_mode:
            return None, city_mode
        barangay = (
            self.submit_barangay_combo.currentData()
            or layer.customProperty("gis-sync/barangay")
        )
        return barangay, city_mode

    def _build_layer_payload(self, layer, dataset, barangay, city_mode):
        """Build the validated submission payload for a layer (may raise)."""
        raw_features = collect_features(layer, selected_only=False)
        base_revision = layer.customProperty("gis-sync/revision") or "current"
        # Carry the Create New year (stored on the layer) so the server records
        # the version under the chosen year, not the latest one.
        year = layer.customProperty("gis-sync/year")
        # Carry the Land Use & Zoning plan type (FLUP / CLUP / Zoning) stored when
        # the layer was downloaded, so a Forest Land Use edit saves back as FLUP
        # instead of collapsing into CLUP.
        plan_type = layer.customProperty("gis-sync/plan_type")
        return build_submission(
            dataset, base_revision, raw_features, barangay=barangay, year=year,
            city_mode=city_mode, plan_type=plan_type,
            choices=self.field_options.get(dataset),
        )

    def _store_baseline_fingerprint(self, layer, dataset):
        """Record the layer's current content hash for later no-change checks.

        A layer whose features do not all validate yet (e.g. a half-filled
        data-entry layer) simply stores no baseline, so the first real save
        still uploads.
        """
        barangay, city_mode = self._submit_barangay(layer, dataset)
        try:
            payload = self._build_layer_payload(layer, dataset, barangay, city_mode)
        except ProtocolError:
            layer.removeCustomProperty("gis-sync/fingerprint")
            return
        fingerprint = features_fingerprint(payload["features"]["features"])
        if fingerprint is not None:
            layer.setCustomProperty("gis-sync/fingerprint", fingerprint)

    def _capture_baseline_ids(self, layer):
        """Snapshot feature id -> identity so a diff save can name deletions."""
        dataset = layer.customProperty("gis-sync/dataset")
        field = identity_field(dataset) if dataset else None
        if dataset in DIFF_DATASETS and field:
            self._baseline_ids[layer.id()] = baseline_identity_map(layer, field)

    def _use_diff_save(self, layer, dataset):
        """Incremental save: a diff-dataset layer loaded from a real version and
        currently in QGIS edit mode (so an edit buffer exists to diff)."""
        revision = layer.customProperty("gis-sync/revision")
        return (
            dataset in DIFF_DATASETS
            and layer.isEditable()
            and layer.editBuffer() is not None
            and bool(revision)
            and revision != "current"
            and not layer.customProperty("gis-sync/local-draft")
        )

    def _submit_diff(self, layer, dataset):
        """Send only the edited/added/deleted features (buildings at scale)."""
        field = identity_field(dataset)
        baseline = self._baseline_ids.get(layer.id(), {})
        added, updated, deleted = collect_layer_diff(layer, field, baseline)
        base_revision = layer.customProperty("gis-sync/revision") or "current"
        try:
            payload = build_diff_submission(
                dataset, base_revision, added, updated, deleted
            )
        except ProtocolError as exc:
            # Includes the "no changes to save" case.
            self._message(str(exc), Qgis.Info)
            return
        count = diff_change_count(payload)
        confirm = QMessageBox.question(
            self,
            "Save to Central Hub?",
            "Publish {0} {1} change(s) as the next Central Hub version now?".format(
                count, dataset.replace("_", " ")
            ),
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if confirm != QMessageBox.Yes:
            return
        self.submit_button.setEnabled(False)
        self._begin_busy("Saving {0}…".format(dataset))
        try:
            result = self.client.submit_draft(dataset, payload)
            _draft_id, _status, accepted, message = summarize_submission_result(result)
            # Fold the edits into the local layer and re-point it at the new
            # version, so the next edit diffs against what was just saved.
            if layer.isEditable():
                layer.commitChanges()
            self._adopt_saved_version(layer, dataset, result, None)
            self._capture_baseline_ids(layer)
            self.edit_button.setText("Start editing")
            self.edit_button.setEnabled(True)
            self._status(
                "{0} · {1} change(s)".format(message, accepted or count)
            )
            self._message(message)
            # Auto-refresh so the just-published version appears, same as manual.
            self._auto_refresh()
        except (ApiError, ProtocolError) as exc:
            self._message(str(exc), Qgis.Critical)
        finally:
            self._end_busy()
            self._refresh_submit_state()

    def submit_draft(self):
        layer, dataset = self._selected_submit_layer()
        if layer is None or dataset not in self.writable_datasets or self.client is None:
            return
        if self._use_diff_save(layer, dataset):
            self._submit_diff(layer, dataset)
            return
        barangay, city_mode = self._submit_barangay(layer, dataset)
        if dataset == "parcels" and not city_mode and not barangay:
            self._message("Choose a barangay for this parcel save.", Qgis.Warning)
            return
        try:
            payload = self._build_layer_payload(layer, dataset, barangay, city_mode)
        except ProtocolError as exc:
            self._message(str(exc), Qgis.Warning)
            return
        current_fingerprint = features_fingerprint(payload["features"]["features"])
        baseline = layer.customProperty("gis-sync/fingerprint")
        if baseline and current_fingerprint == baseline:
            # Nothing changed since the loaded/last-saved version: saving would
            # only create an identical next version, so skip the upload.
            self._message(
                "No changes since the last saved version — nothing to save.",
                Qgis.Info,
            )
            return
        count = len(payload["features"]["features"])
        confirm = QMessageBox.question(
            self,
            "Save to Central Hub?",
            "Publish {0} {1} item(s) as the next Central Hub version now?".format(
                count, dataset.replace("_", " ")
            ),
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if confirm != QMessageBox.Yes:
            return
        self.submit_button.setEnabled(False)
        self._begin_busy("Saving {0}…".format(dataset))
        try:
            result = self.client.submit_draft(dataset, payload)
            _draft_id, _status, accepted, message = summarize_submission_result(result)
            # The save became version N+1: re-point and rename the layer to it so
            # a following edit extends the new latest version, and remember its
            # content so an unchanged re-save is skipped.
            self._adopt_saved_version(layer, dataset, result, current_fingerprint)
            self._status(
                "{0} · {1} feature(s)".format(message, accepted or count)
            )
            self._message(message)
            # Auto-refresh so the just-published version appears, same as manual.
            self._auto_refresh()
        except (ApiError, ProtocolError) as exc:
            self._message(str(exc), Qgis.Critical)
        finally:
            self._end_busy()
            self._refresh_submit_state()

    @staticmethod
    def _layer_display_name(dataset, revision, barangay):
        suffix = " · {0}".format(barangay) if barangay else ""
        return "Central Hub · {0} · {1}{2}".format(
            dataset.upper(), revision, suffix
        )

    def _adopt_saved_version(self, layer, dataset, result, fingerprint):
        """Re-point a saved layer at the version the server just created."""
        if fingerprint is not None:
            layer.setCustomProperty("gis-sync/fingerprint", fingerprint)
        revision = submission_revision(dataset, result)
        if not revision:
            return
        layer.setCustomProperty("gis-sync/revision", revision)
        # A saved edit always extends from the current published year/version,
        # never from the one-off Create New year, so drop that hint.
        layer.removeCustomProperty("gis-sync/year")
        barangay = layer.customProperty("gis-sync/barangay")
        layer.setName(self._layer_display_name(dataset, revision, barangay))
        self._populate_submit_layers()

    def cleanup(self):
        self.disconnect_server()
