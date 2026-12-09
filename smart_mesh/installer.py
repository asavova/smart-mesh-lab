"""Installer workflow layered on the shared property viewer."""
from PySide6.QtCore import QPointF, Qt, QSignalBlocker, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGraphicsEllipseItem,
                               QGraphicsItem, QGraphicsSimpleTextItem, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QVBoxLayout, QWidget)

from .geometry import Point
from .rf import RadioSettings
from .catalog import load_catalog
from PySide6.QtWidgets import QFileDialog, QDoubleSpinBox
from .network import DeviceKind, Installation, find_route
from .scenarios import EXAMPLES, GATE, GATE_PLUG_POSITION, SCENARIOS, populate
from .view import make_pen, plan_point, scene_point, WallItem
from .window import MainWindow as PlanWindow, DEFAULT_PLAN

DEVICE_COLORS = {DeviceKind.CONTROLLER: "#234f80", DeviceKind.PLUG: "#167d78",
                 DeviceKind.REPEATER: "#7757a8", DeviceKind.SENSOR: "#b86c29"}
DEVICE_SYMBOLS = {DeviceKind.CONTROLLER: "C", DeviceKind.PLUG: "P",
                  DeviceKind.REPEATER: "R", DeviceKind.SENSOR: "S"}


class DeviceItem(QGraphicsEllipseItem):
    def __init__(self, device, moved):
        super().__init__(-.23, -.23, .46, .46)
        self.device = device
        self.moved = moved
        self.setPos(scene_point(device.position))
        self.setBrush(QColor(DEVICE_COLORS[device.kind] if device.enabled else "#98a2ad"))
        self.setPen(make_pen("#ffffff", .035))
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable |
                      QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setZValue(10)
        self.setToolTip(f"{device.name} — {device.kind.value}")
        symbol = QGraphicsSimpleTextItem(DEVICE_SYMBOLS[device.kind], self)
        font = QFont("Sans Serif", 12)
        font.setBold(True)
        symbol.setFont(font)
        symbol.setBrush(QColor("white"))
        scale = .31 / symbol.boundingRect().height()
        symbol.setScale(scale)
        symbol.setPos(-symbol.boundingRect().width() * scale / 2, -.155)
        symbol.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        label = QGraphicsSimpleTextItem(device.name, self)
        label.setFont(QFont("Sans Serif", 12))
        label.setBrush(QColor("#263747"))
        label.setScale(.22 / label.boundingRect().height())
        label.setPos(.28, -.16)
        label.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        position = plan_point(self.pos())
        if position.distance_to(self.device.position) > 1e-6:
            device_id = self.device.id
            # Rebuilding scene items during their own event is unsafe.
            QTimer.singleShot(0, lambda: self.moved(device_id, position))


class InstallerWindow(PlanWindow):
    def __init__(self, initial_plan=DEFAULT_PLAN):
        self.installation = None
        self.selected_id = None
        self.tested_id = None
        self.route = None
        self._placing_kind = None
        self._device_items = {}
        self._route_items = []
        self._syncing = False
        self._ready = False
        self.catalog = load_catalog()
        super().__init__(None)
        self.resize(1350, 830)
        self._build_palette()
        self._build_device_inspector()
        self.scene.selectionChanged.connect(self.device_selection_changed)
        self.view.placement_requested.connect(self.place_at)
        self._ready = True
        if initial_plan is not None:
            self.open_plan(initial_plan)

    def _build_palette(self):
        panel = QFrame()
        panel.setFixedWidth(205)
        panel.setStyleSheet("QFrame {background: white;}")
        layout = QVBoxLayout(panel)
        layout.addWidget(QLabel("INSTALL DEVICES"))
        for kind in DeviceKind:
            button = QPushButton(kind.value)
            button.clicked.connect(lambda checked=False, k=kind: self.begin_placement(k))
            layout.addWidget(button)
            if kind == DeviceKind.CONTROLLER:
                self.controller_button = button
        self.placement_hint = QLabel("Choose a device, then click the plan.")
        self.placement_hint.setWordWrap(True)
        layout.addWidget(self.placement_hint)
        cancel = QPushButton("Cancel placement")
        cancel.clicked.connect(self.cancel_placement)
        layout.addWidget(cancel)
        layout.addSpacing(8)
        layout.addWidget(QLabel("RF MODEL"))
        self.radio_mode = QComboBox()
        self.radio_mode.addItems(["Physical RF (unvalidated)", "Legacy demonstration"])
        self.radio_mode.currentIndexChanged.connect(self.change_radio)
        layout.addWidget(self.radio_mode)
        self.interference = QDoubleSpinBox()
        self.interference.setRange(-150,0)
        self.interference.setValue(-150)
        self.interference.setSuffix(" dBm")
        self.interference.setToolTip("Received in-channel interferer power; -150 disables")
        self.interference.valueChanged.connect(self.change_radio)
        layout.addWidget(QLabel("In-channel interference"))
        layout.addWidget(self.interference)
        layout.addWidget(QLabel("EXAMPLE NETWORKS"))
        self.scenario_choice = QComboBox()
        for scenario in SCENARIOS:
            self.scenario_choice.addItem(scenario.name)
        layout.addWidget(self.scenario_choice)
        load = QPushButton("Open example")
        load.clicked.connect(lambda: self.open_example(SCENARIOS[self.scenario_choice.currentIndex()]))
        layout.addWidget(load)
        self.move_example_button = QPushButton("Move plug to back door")
        self.move_example_button.clicked.connect(self.move_example_plug)
        self.move_example_button.setVisible(False)
        layout.addWidget(self.move_example_button)
        layout.addSpacing(8)
        layout.addWidget(QLabel("ALL DEVICES"))
        self.device_list = QListWidget()
        self.device_list.itemClicked.connect(self._device_list_clicked)
        layout.addWidget(self.device_list, 1)
        self.body_layout.insertWidget(0, panel)

    def _build_device_inspector(self):
        layout = self.inspector.layout()
        panel = QWidget()
        form = QVBoxLayout(panel)
        form.setContentsMargins(0, 0, 0, 0)
        form.addWidget(QLabel("SELECTED DEVICE"))
        self.device_name = QLineEdit()
        self.device_name.setPlaceholderText("Device name")
        self.device_name.editingFinished.connect(self.rename_selected)
        form.addWidget(self.device_name)
        self.product_choice = QComboBox()
        self.product_choice.currentIndexChanged.connect(self.assign_product)
        form.addWidget(self.product_choice)
        import_catalog = QPushButton("Import Z-Wave JS catalog")
        import_catalog.clicked.connect(self.import_catalog)
        form.addWidget(import_catalog)
        self.device_details = QLabel("Select a device")
        self.device_details.setWordWrap(True)
        form.addWidget(self.device_details)
        self.enabled_box = QCheckBox("Enabled / powered")
        self.enabled_box.toggled.connect(self.toggle_selected)
        form.addWidget(self.enabled_box)
        self.remove_button = QPushButton("Remove device")
        self.remove_button.clicked.connect(self.remove_selected)
        form.addWidget(self.remove_button)
        self.test_button = QPushButton("Test Connection")
        self.test_button.clicked.connect(self.test_selected)
        form.addWidget(self.test_button)
        self.route_status = QLabel("Estimated connectivity — not measured")
        self.route_status.setWordWrap(True)
        form.addWidget(self.route_status)
        self.route_list = QListWidget()
        self.route_list.setMinimumHeight(90)
        self.route_list.setMaximumHeight(155)
        self.route_list.itemClicked.connect(self._device_list_clicked)
        form.addWidget(self.route_list)
        layout.insertWidget(layout.count() - 2, panel)
        self._update_device_inspector()

    def open_plan(self, path):
        # Base importer succeeds before replacing the installation.
        self._syncing = True
        try:
            super().open_plan(path)
        finally:
            self._syncing = False
        self._device_items.clear()
        self._route_items.clear()
        self.installation = Installation(self.property_model)
        with QSignalBlocker(self.radio_mode):
            self.radio_mode.setCurrentIndex(0)
        self.installation.radio = self.radio_settings()
        self.selected_id = self.tested_id = None
        self.route = None
        self.cancel_placement()
        self.move_example_button.setVisible(False)
        self.refresh()

    def switch_floor(self, index):
        was_syncing = self._syncing
        self._syncing = True
        try:
            super().switch_floor(index)
        finally:
            self._syncing = was_syncing
        if index >= 0 and self._ready and self.installation is not None and not was_syncing:
            self._device_items.clear()
            self._route_items.clear()
            self.refresh()

    def begin_placement(self, kind):
        if self.installation is None:
            return
        if kind == DeviceKind.CONTROLLER and self.installation.controller is not None:
            return
        self._placing_kind = kind
        self.view.placing = True
        self.view.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self.placement_hint.setText(f"Click to place {kind.value.lower()} on Floor {self.current_floor}.")

    def cancel_placement(self):
        self._placing_kind = None
        self.view.placing = False
        self.view.viewport().unsetCursor()
        self.placement_hint.setText("Choose a device, then click the plan.")

    def place_at(self, x, y):
        if self._placing_kind is None:
            return
        try:
            device = self.installation.add(self._placing_kind, self.current_floor, Point(x, y))
        except ValueError as exc:
            self.placement_hint.setText(str(exc))
            return
        self.selected_id = device.id
        self.cancel_placement()
        self.refresh()

    def move_device(self, device_id, point):
        if self.installation is None or device_id not in {d.id for d in self.installation.devices}:
            return
        try:
            self.installation.move(device_id, point)
        except ValueError as exc:
            self.statusBar().showMessage(str(exc), 4000)
        self.refresh()

    def _device_list_clicked(self, item):
        self.select_device(item.data(Qt.ItemDataRole.UserRole))

    def select_device(self, device_id):
        device = self.installation.get(device_id)
        self.selected_id = device_id
        for i in range(self.tabs.count()):
            if self.tabs.tabData(i) == device.floor:
                self.tabs.setCurrentIndex(i)
                break
        self.refresh()

    def device_selection_changed(self):
        if self._syncing or self.installation is None:
            return
        items = self.scene.selectedItems()
        devices = [item for item in items if isinstance(item, DeviceItem)]
        if devices:
            self.selected_id = devices[0].device.id
        elif any(isinstance(item, WallItem) for item in items):
            self.selected_id = None
        else:
            self.selected_id = None
        self._update_device_inspector()
        self._sync_device_list_selection()

    def rename_selected(self):
        if self.selected_id is None or self._syncing:
            return
        try:
            self.installation.rename(self.selected_id, self.device_name.text())
        except ValueError as exc:
            self.statusBar().showMessage(str(exc), 4000)
        self.refresh()

    def toggle_selected(self, enabled):
        if self.selected_id is not None and not self._syncing:
            self.installation.enable(self.selected_id, enabled)
            self.refresh()

    def remove_selected(self):
        if self.selected_id is None:
            return
        self.installation.remove(self.selected_id)
        if self.tested_id == self.selected_id:
            self.tested_id = None
        self.selected_id = None
        self.refresh()

    def test_selected(self):
        if self.selected_id is not None:
            self.tested_id = self.selected_id
            self.refresh()

    def open_example(self, scenario):
        self.open_plan(EXAMPLES / scenario.file)
        with QSignalBlocker(self.radio_mode):
            self.radio_mode.setCurrentIndex(1)
        self.installation.radio = None
        populate(self.installation, scenario)
        self.move_example_button.setVisible(scenario == GATE)
        self.select_device(self.installation.devices[-1].id)
        self.test_selected()

    def move_example_plug(self):
        plug = next((d for d in self.installation.devices if d.kind == DeviceKind.PLUG), None)
        if plug is not None:
            self.move_device(plug.id, GATE_PLUG_POSITION)

    def radio_settings(self):
        value = self.interference.value()
        return RadioSettings(interference_dbm=() if value <= -150 else (value,))

    def change_radio(self, *_):
        if self.installation is None:
            return
        self.installation.radio = self.radio_settings() if self.radio_mode.currentIndex() == 0 else None
        self.refresh()

    def import_catalog(self):
        path = QFileDialog.getExistingDirectory(self, "Choose Z-Wave JS config/devices directory")
        if not path:
            return
        try:
            self.catalog = load_catalog(path)
        except ValueError as exc:
            self.statusBar().showMessage(str(exc), 6000)
            return
        self._update_device_inspector()

    def assign_product(self, index):
        if self.selected_id is None or self._syncing or index < 0:
            return
        self.installation.set_catalog(self.selected_id, self.product_choice.itemData(index))
        self.refresh()

    def _update_device_inspector(self):
        device = (self.installation.get(self.selected_id)
                  if self.installation is not None and self.selected_id is not None else None)
        for widget in (self.device_name, self.enabled_box, self.remove_button, self.test_button):
            widget.setEnabled(device is not None)
        with QSignalBlocker(self.device_name), QSignalBlocker(self.enabled_box):
            self.device_name.setText(device.name if device else "")
            self.enabled_box.setChecked(device.enabled if device else False)
        with QSignalBlocker(self.product_choice):
            self.product_choice.clear()
            self.product_choice.addItem("Generic RF profile", None)
            for product in self.catalog:
                self.product_choice.addItem(product.display_name, product.key)
            self.product_choice.setCurrentIndex(max(0,self.product_choice.findData(device.catalog_id if device else None)))
            self.product_choice.setEnabled(device is not None)
        if device:
            self.device_details.setText(f"{device.kind.value} | Floor {device.floor}\n"
                                        f"X {device.position.x:.2f} m · Y {device.position.y:.2f} m")
        else:
            self.device_details.setText("Select a device on the plan or in the list.")

    def _sync_device_list_selection(self):
        with QSignalBlocker(self.device_list):
            self.device_list.clearSelection()
            for row in range(self.device_list.count()):
                item = self.device_list.item(row)
                if item.data(Qt.ItemDataRole.UserRole) == self.selected_id:
                    self.device_list.setCurrentItem(item)
                    break

    def _clear_overlays(self):
        for item in [*self._device_items.values(), *self._route_items]:
            if item.scene() is self.scene:
                self.scene.removeItem(item)
        self._device_items.clear()
        self._route_items.clear()

    def refresh(self):
        if self.installation is None:
            return
        self._syncing = True
        try:
            self._clear_overlays()
            self.device_list.clear()
            for device in self.installation.devices:
                suffix = "" if device.enabled else " (off)"
                item = QListWidgetItem(f"{device.name}{suffix}\nFloor {device.floor} · {device.kind.value}")
                item.setData(Qt.ItemDataRole.UserRole, device.id)
                self.device_list.addItem(item)
                if device.floor == self.current_floor:
                    graphic = DeviceItem(device, self.move_device)
                    self.scene.addItem(graphic)
                    self._device_items[device.id] = graphic
                    if device.id == self.selected_id:
                        self.scene.clearSelection()
                        graphic.setSelected(True)
            self.controller_button.setEnabled(self.installation.controller is None)
            self._sync_device_list_selection()
            self._update_device_inspector()
            self._update_route()
        finally:
            self._syncing = False

    def _update_route(self):
        self.route_list.clear()
        self.route = None
        if self.tested_id is None:
            self.route_status.setText("Estimated connectivity — select a device to test.")
            return
        target = self.installation.get(self.tested_id)
        self.route = find_route(self.installation, target.id)
        if not self.route.reachable:
            self.route_status.setText(f"Estimated: {target.name} — unreachable\n{self.route.reason}")
            return
        margin = self.route.weakest_margin
        detail = f" · weakest margin {margin:.1f} dB" if margin is not None else ""
        if self.installation.radio is not None and self.route.links:
            detail += f"\nRF min RSSI {min(l.rx_dbm for l in self.route.links):.1f} dBm"
        self.route_status.setText(f"Estimated: {target.name} — reachable\n{len(self.route.links)} hop(s){detail}")
        for i, device_id in enumerate(self.route.ids):
            d = self.installation.get(device_id)
            suffix = "" if i == 0 else f" · {self.route.links[i-1].margin_db:.1f} dB"
            item = QListWidgetItem(f"{i+1}. {d.name}\nFloor {d.floor}{suffix}")
            item.setData(Qt.ItemDataRole.UserRole, d.id)
            self.route_list.addItem(item)
        for a_id, b_id in zip(self.route.ids, self.route.ids[1:]):
            a, b = self.installation.get(a_id), self.installation.get(b_id)
            if a.floor == b.floor == self.current_floor:
                p, q = scene_point(a.position), scene_point(b.position)
                item = self.scene.addLine(p.x(), p.y(), q.x(), q.y(), make_pen("#21966f", .09, True))
                item.setZValue(8)
                item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                self._route_items.append(item)
            elif self.current_floor in (a.floor, b.floor):
                local, remote = (a, b) if a.floor == self.current_floor else (b, a)
                direction = "Up" if remote.floor > local.floor else "Down"
                p = scene_point(local.position)
                ring = self.scene.addEllipse(p.x()-.34, p.y()-.34, .68, .68,
                                             make_pen("#21966f", .075))
                ring.setZValue(8)
                ring.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                self._route_items.append(ring)
                label = self.scene.addSimpleText(f"{direction} to Floor {remote.floor}: {remote.name}")
                label.setBrush(QColor("#167750"))
                label.setScale(.25 / label.boundingRect().height())
                label.setPos(p.x() + .3, p.y() + .16)
                label.setZValue(9)
                label.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                self._route_items.append(label)
