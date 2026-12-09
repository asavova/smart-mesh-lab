"""Installer workflow layered on the shared property viewer."""
from dataclasses import replace
from pathlib import Path
from PySide6.QtCore import QPointF, Qt, QSignalBlocker, QTimer, QThread, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGraphicsEllipseItem,
                               QGraphicsItem, QGraphicsSimpleTextItem, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QVBoxLayout, QWidget)

from .geometry import Point
from .rf import RadioSettings
from .catalog import load_catalog, install_full_catalog, EXPECTED_RECORDS
from PySide6.QtWidgets import QFileDialog, QDoubleSpinBox, QMessageBox, QApplication
from .profiles import PROFILES, BY_KEY
from .optimizer import assess, optimise
from .network import DeviceKind, Installation, find_route, device_height, radio_parameters, DEFAULT_HOME, Listening
from .traffic import simulate, workload
from .project import Project, ProjectView, load_project, save_project
from PySide6.QtWidgets import QDialog, QFormLayout, QDialogButtonBox, QInputDialog, QPlainTextEdit, QScrollArea
from .scenarios import EXAMPLES, GATE, GATE_PLUG_POSITION, SCENARIOS, populate
from .view import make_pen, plan_point, scene_point, WallItem
from .window import MainWindow as PlanWindow, DEFAULT_PLAN

DEVICE_COLORS = {DeviceKind.CONTROLLER: "#234f80", DeviceKind.PLUG: "#167d78",
                 DeviceKind.REPEATER: "#7757a8", DeviceKind.SENSOR: "#b86c29", DeviceKind.SWITCH: "#256b87", DeviceKind.DIMMER: "#5682a3", DeviceKind.LOCK: "#9b6161", DeviceKind.THERMOSTAT: "#b68b35"}
DEVICE_SYMBOLS = {DeviceKind.CONTROLLER: "C", DeviceKind.PLUG: "P",
                  DeviceKind.REPEATER: "R", DeviceKind.SENSOR: "S", DeviceKind.SWITCH: "W", DeviceKind.DIMMER: "D", DeviceKind.LOCK: "L", DeviceKind.THERMOSTAT: "T"}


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
        model = BY_KEY.get(device.model_id)
        self.setToolTip(f"{device.name} — {model.name if model else device.kind.value}\nDrag to relocate")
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


class CatalogDownload(QThread):
    loaded=Signal(object)
    failed=Signal(str)

    def run(self):
        try:
            self.loaded.emit(install_full_catalog())
        except (ValueError,OSError) as exc:
            self.failed.emit(str(exc))


class ProductLibrary(QDialog):
    """Choose a real model before placement; unknown roles must be confirmed."""
    def __init__(self,parent,catalog,kind=None):
        super().__init__(parent)
        self.setWindowTitle("Z-Wave device library")
        self.resize(650,480)
        self.catalog=catalog
        layout=QVBoxLayout(self)
        self.kind=QComboBox()
        for role in DeviceKind:
            self.kind.addItem(role.value,role.value)
        if kind is not None:
            self.kind.setCurrentIndex(self.kind.findData(kind.value))
            self.kind.setEnabled(False)
        layout.addWidget(QLabel("Simulation role (confirm for identity-only products)"))
        layout.addWidget(self.kind)
        self.search=QLineEdit()
        self.search.setPlaceholderText("Search manufacturer, model, description or product ID")
        layout.addWidget(self.search)
        self.manufacturer=QComboBox()
        self.manufacturer.addItem("All manufacturers","")
        for name in sorted({p.manufacturer for p in catalog}|{p.name.split()[0] for p in PROFILES},key=str.casefold):
            self.manufacturer.addItem(name,name)
        layout.addWidget(self.manufacturer)
        self.generation=QComboBox()
        for label,key in (("All hardware series",""),("300 series","300"),("500 series","500"),
                          ("700 series","700"),("800 series","800"),("Unknown / unverified","unknown")):
            self.generation.addItem(label,key)
        layout.addWidget(self.generation)
        self.curated=QCheckBox("Only curated hardware profiles")
        layout.addWidget(self.curated)
        self.results=QListWidget()
        layout.addWidget(self.results,1)
        self.count=QLabel()
        layout.addWidget(self.count)
        self.details=QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.details)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.results.currentItemChanged.connect(self.update_details)
        self.results.itemDoubleClicked.connect(lambda _:self.accept())
        self.kind.currentIndexChanged.connect(self.update_results)
        self.search.textChanged.connect(self.update_results)
        self.manufacturer.currentIndexChanged.connect(self.update_results)
        self.generation.currentIndexChanged.connect(self.update_results)
        self.curated.toggled.connect(self.update_results)
        self.update_results()

    def update_results(self,*_):
        role=self.kind.currentData()
        query=self.search.text().casefold().split()
        manufacturer=self.manufacturer.currentData()
        generation=self.generation.currentData()
        known={p.catalog_key for p in PROFILES if p.catalog_key}
        entries=[]
        for p in PROFILES:
            series=next((g for g in ("300","500","700","800") if p.generation.startswith(g)),"unknown")
            if p.kind!=role or (generation and generation!=series):
                continue
            record=next((x for x in self.catalog if x.key==p.catalog_key),None)
            maker=record.manufacturer if record else p.name.split()[0]
            text=p.name+" "+p.generation+" "+(record.display_name if record else "")
            if (not manufacturer or maker==manufacturer) and all(q in text.casefold() for q in query):
                entries.append((p.name+" — curated profile","model:"+p.key,p.name,p.description()))
        if not self.curated.isChecked() and generation in ('','unknown'):
            for p in self.catalog:
                if p.key in known or (manufacturer and p.manufacturer!=manufacturer):
                    continue
                ids=" / ".join(" ".join(v) for v in p.variants)
                text=p.display_name+" "+p.manufacturer_id+" "+ids+" "+p.key
                if all(q in text.casefold() for q in query):
                    entries.append((p.display_name+" — identity only","catalog:"+p.key,
                                    p.manufacturer+" "+p.label,
                                    f"{p.display_name}\nManufacturer: {p.manufacturer_id}; type/product IDs: {ids}\nFirmware: {p.firmware_min}–{p.firmware_max}. Confirm role and RF capabilities; generic defaults are used."))
        self.results.clear()
        for label,key,name,detail in entries:
            item=QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole,(key,name,detail))
            self.results.addItem(item)
        self.count.setText(f"{len(entries)} matching profiles and catalogue records")
        self.results.setCurrentRow(0)
        self.update_details()

    def update_details(self,*_):
        item=self.results.currentItem()
        self.details.setText(item.data(Qt.ItemDataRole.UserRole)[2] if item else "No matching models")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(item is not None)

    def selection(self):
        key,name,_=self.results.currentItem().data(Qt.ItemDataRole.UserRole)
        return DeviceKind(self.kind.currentData()),key,name


class InstallerWindow(PlanWindow):
    def __init__(self, initial_plan=DEFAULT_PLAN):
        self.installation = None
        self.selected_id = None
        self.tested_id = None
        self.route = None
        self._placing_kind = None
        self._placing_product=None
        self._placing_name=None
        self._catalog_worker=None
        self._device_items = {}
        self._route_items = []
        self._mesh_items = []
        self._syncing = False
        self._ready = False
        self.catalog = load_catalog()
        self.health = None
        self.active_home = DEFAULT_HOME
        self.homes = {DEFAULT_HOME}
        self.placement_role = 'primary'
        self._radio_base = RadioSettings()
        self._radio_display = -150.
        self.project_path = None
        self.traffic_cycles=5
        self.traffic_interval=1000
        self.traffic_outage=False
        super().__init__(None)
        self.open_project_button = QPushButton("Open Project")
        self.open_project_button.setObjectName("openProject")
        self.open_project_button.clicked.connect(self.open_project_dialog)
        self.save_project_button = QPushButton("Save Project")
        self.save_project_button.setObjectName("saveProject")
        self.save_project_button.clicked.connect(self.save_project_dialog)
        self.toolbar.insertWidget(1,self.open_project_button)
        self.toolbar.insertWidget(2,self.save_project_button)
        self.resize(1350, 830)
        self._build_palette()
        self._build_device_inspector()
        self.body_layout.removeWidget(self.inspector)
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFixedWidth(self.inspector.width()+24)
        right_scroll.setWidget(self.inspector)
        self.body_layout.addWidget(right_scroll)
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
        layout.addWidget(QLabel("HOME ID / NETWORK"))
        self.home_choice = QComboBox()
        self.home_choice.currentIndexChanged.connect(self.change_home)
        layout.addWidget(self.home_choice)
        add_home = QPushButton("Add independent network")
        add_home.clicked.connect(self.add_home)
        layout.addWidget(add_home)
        self.role_choice = QComboBox()
        self.role_choice.addItems(["Primary controller","Secondary controller"])
        self.role_choice.currentIndexChanged.connect(self.change_home)
        layout.addWidget(self.role_choice)
        layout.addWidget(QLabel("DEVICE LIBRARY"))
        self.catalog_status=QLabel()
        self.catalog_status.setWordWrap(True)
        layout.addWidget(self.catalog_status)
        self.download_catalog_button=QPushButton("Download full catalogue")
        self.download_catalog_button.clicked.connect(self.download_catalog)
        layout.addWidget(self.download_catalog_button)
        self.library_button=QPushButton("Choose real model")
        self.library_button.clicked.connect(self.choose_library_product)
        layout.addWidget(self.library_button)
        self.update_catalog_status()
        layout.addWidget(QLabel("INSTALL GENERIC DEVICES"))
        for kind in DeviceKind:
            button = QPushButton(kind.value)
            button.clicked.connect(lambda checked=False, k=kind: self.begin_placement(k))
            layout.addWidget(button)
            if kind == DeviceKind.CONTROLLER:
                self.controller_button = button
        self.placement_hint = QLabel("Choose a device, then click the plan. Drag any installed device to move it.")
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
        layout.addWidget(QLabel("CLASSIC MESH CONNECTIVITY"))
        self.health_label = QLabel("No controller")
        self.health_label.setWordWrap(True)
        layout.addWidget(self.health_label)
        self.show_mesh = QCheckBox("Show all routed links")
        self.show_mesh.setChecked(True)
        self.show_mesh.toggled.connect(lambda _: self.refresh())
        layout.addWidget(self.show_mesh)
        self.optimise_button = QPushButton("Optimise network")
        self.optimise_button.clicked.connect(lambda: self.optimise_layout(False))
        layout.addWidget(self.optimise_button)
        self.optimise_selected_button = QPushButton("Optimise selected placement")
        self.optimise_selected_button.clicked.connect(lambda: self.optimise_layout(True))
        layout.addWidget(self.optimise_selected_button)
        self.health_list = QListWidget()
        self.health_list.setMaximumHeight(155)
        self.health_list.itemClicked.connect(self._health_clicked)
        layout.addWidget(self.health_list)
        layout.addWidget(QLabel("ALL DEVICES"))
        self.device_list = QListWidget()
        self.device_list.itemClicked.connect(self._device_list_clicked)
        layout.addWidget(self.device_list, 1)
        traffic = QPushButton("Run traffic simulation")
        traffic.clicked.connect(self.run_traffic)
        layout.addWidget(traffic)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(235)
        scroll.setWidget(panel)
        self.body_layout.insertWidget(0, scroll)
        self.refresh_homes()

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
        self.change_model_button=QPushButton("Search device library")
        self.change_model_button.clicked.connect(self.change_library_product)
        form.addWidget(self.change_model_button)
        self.model_details = QLabel()
        self.model_details.setWordWrap(True)
        form.addWidget(self.model_details)
        self.protocol_button = QPushButton("Network / radio capabilities")
        self.protocol_button.clicked.connect(self.edit_protocol)
        form.addWidget(self.protocol_button)
        self.height_box = QDoubleSpinBox()
        self.height_box.setRange(0,10)
        self.height_box.setDecimals(2)
        self.height_box.setSingleStep(.1)
        self.height_box.setSpecialValueText("Default height")
        self.height_box.setSuffix(" m")
        self.height_box.editingFinished.connect(self.update_height)
        form.addWidget(self.height_box)
        form.addWidget(QLabel("TX override (dBm; blank = default)"))
        self.tx_box=QLineEdit()
        self.tx_box.editingFinished.connect(self.update_height)
        form.addWidget(self.tx_box)
        form.addWidget(QLabel("RX override (dBm; blank = default)"))
        self.rx_box=QLineEdit()
        self.rx_box.editingFinished.connect(self.update_height)
        form.addWidget(self.rx_box)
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

    def project_state(self):
        if self.installation is None:
            raise ValueError("Open a property first")
        return Project(self.installation,ProjectView(tuple(sorted(self.homes)),self.active_home,
                        self.current_floor,self.selected_id,self.tested_id,self.placement_role,
                        self.show_mesh.isChecked(),self.traffic_cycles,self.traffic_interval,self.traffic_outage))

    def save_project_file(self,path):
        save_project(path,self.project_state())
        self.project_path=Path(path)
        self.setWindowTitle(f"Smart Mesh Lab — {self.project_path.name}")
        self.statusBar().showMessage(f"Saved {self.project_path.name}",5000)

    def save_project_dialog(self):
        if self.installation is None:
            return
        start=str(self.project_path or Path(self.property_model.source.stem+".mesh.json"))
        path,_=QFileDialog.getSaveFileName(self,"Save installation project",start,"Smart Mesh projects (*.mesh.json)")
        if not path:
            return
        if not path.lower().endswith(".mesh.json"):
            path+=".mesh.json"
        # QFileDialog confirms an existing exact filename; check an appended suffix too.
        if Path(path).exists() and Path(path)!=self.project_path:
            if QMessageBox.question(self,"Replace project?",f"Replace {Path(path).name}?")!=QMessageBox.StandardButton.Yes:
                return
        try:
            self.save_project_file(path)
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,"Cannot save project",str(exc))

    def open_project_dialog(self):
        path,_=QFileDialog.getOpenFileName(self,"Open installation project",str(self.project_path.parent if self.project_path else Path.home()),
                                          "Smart Mesh projects (*.mesh.json);;JSON files (*.json)")
        if not path:
            return
        try:
            self.open_project_file(path)
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,"Cannot open project",str(exc))

    def open_project_file(self,path):
        project=load_project(path)  # Validate completely before replacing current layout.
        i,v=project.installation,project.view
        self._syncing=True
        try:
            super().set_property(i.property)
            self._device_items.clear();self._route_items.clear();self._mesh_items.clear()
            self.installation=i
            self.homes=set(v.homes);self.active_home=v.active_home
            self.placement_role=v.role
            self.refresh_homes()
            with QSignalBlocker(self.role_choice):
                self.role_choice.setCurrentIndex(1 if v.role=="secondary" else 0)
            self._radio_base=i.radio or RadioSettings()
            with QSignalBlocker(self.radio_mode),QSignalBlocker(self.interference):
                self.radio_mode.setCurrentIndex(0 if i.radio else 1)
                self.interference.setValue(self._radio_base.interference_dbm[0] if self._radio_base.interference_dbm else -150.)
                self._radio_display=self.interference.value()
            with QSignalBlocker(self.show_mesh):
                self.show_mesh.setChecked(v.show_mesh)
            self.traffic_cycles=v.cycles;self.traffic_interval=v.interval_ms;self.traffic_outage=v.outage
            self.selected_id=v.selected;self.tested_id=v.target;self.route=None
            self.cancel_placement()
            self.move_example_button.setVisible(False)
            index=next(j for j in range(self.tabs.count()) if self.tabs.tabData(j)==v.floor)
            with QSignalBlocker(self.tabs):
                self.tabs.setCurrentIndex(index)
            super().switch_floor(index)
        finally:
            self._syncing=False
        self.project_path=Path(path)
        self.setWindowTitle(f"Smart Mesh Lab — {self.project_path.name}")
        self.statusBar().showMessage(f"Opened {self.project_path.name}",5000)
        self.refresh()

    def open_plan(self, path):
        # Base importer succeeds before replacing the installation.
        self._syncing = True
        try:
            super().open_plan(path)
        finally:
            self._syncing = False
        self._device_items.clear()
        self._route_items.clear()
        self._mesh_items.clear()
        self.installation = Installation(self.property_model)
        self.project_path=None
        self._radio_base=RadioSettings()
        with QSignalBlocker(self.interference):
            self.interference.setValue(-150)
        self._radio_display=self.interference.value()
        self.traffic_cycles=5;self.traffic_interval=1000;self.traffic_outage=False
        self.homes = {DEFAULT_HOME}
        self.active_home = DEFAULT_HOME
        self.refresh_homes()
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
            self._mesh_items.clear()
            self.refresh()

    def refresh_homes(self):
        with QSignalBlocker(self.home_choice):
            self.home_choice.clear()
            for home in sorted(self.homes):
                self.home_choice.addItem(f"{home:08X}",home)
            self.home_choice.setCurrentIndex(self.home_choice.findData(self.active_home))

    def change_home(self,*_):
        if self.home_choice.currentData() is None:
            return
        self.active_home=self.home_choice.currentData()
        self.placement_role="secondary" if self.role_choice.currentIndex()==1 else "primary"
        if self.installation is not None:
            self.controller_button.setEnabled(self.placement_role=="secondary" or self.installation.primary(self.active_home) is None)

    def add_home(self):
        value,ok=QInputDialog.getText(self,"New network","Home ID (8 hexadecimal digits)",text=f"{max(self.homes)+1:08X}")
        if not ok:
            return
        try:
            home=int(value,16)
            if not 1<=home<=0xffffffff or home in self.homes:
                raise ValueError()
        except ValueError:
            QMessageBox.warning(self,"Invalid Home ID","Enter a unique nonzero 32-bit hexadecimal Home ID.")
            return
        self.homes.add(home)
        self.active_home=home
        self.refresh_homes()
        self.change_home()

    def edit_protocol(self):
        if self.selected_id is None:
            return
        d=self.installation.get(self.selected_id)
        dialog=QDialog(self)
        dialog.setWindowTitle("Classic mesh capabilities (assumed unless documented)")
        form=QFormLayout(dialog)
        def combo(label,values,selected):
            box=QComboBox()
            box.addItems(values)
            box.setCurrentText(selected)
            form.addRow(label,box)
            return box
        home=combo("Home ID",[f"{h:08X}" for h in sorted(self.homes)],f"{d.home_id:08X}")
        role=combo("Controller role",["primary","secondary"],d.controller_role or "primary")
        role.setEnabled(d.kind==DeviceKind.CONTROLLER)
        gen=combo("Hardware series",["unknown","300","500","700","800"],d.generation)
        mode=combo("Listening",["AL","FL","NL"],d.listening.value)
        rates=QLineEdit(",".join(str(r) for r in d.rates));form.addRow("Rates (kbps)",rates)
        routing=QCheckBox();routing.setChecked(d.routing);form.addRow("Routing capable",routing)
        beam=QCheckBox();beam.setChecked(d.beaming);form.addRow("Can transmit wake beam",beam)
        wake=combo("FLiRS interval (ms)",["250","1000"],str(d.wake_ms))
        security=QLineEdit(",".join(d.security));form.addRow("Security classes (metadata)",security)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        trial=self.installation.copy()
        try:
            trial.assign_network(d.id,int(home.currentText(),16),role.currentText() if d.kind==DeviceKind.CONTROLLER else None)
            trial.set_capabilities(d.id,generation=gen.currentText(),rates=tuple(float(r) for r in rates.text().split(",")),
                                   listening=mode.currentText(),routing=routing.isChecked(),beaming=beam.isChecked(),
                                   wake_ms=int(wake.currentText()),security=tuple(s.strip() for s in security.text().split(",") if s.strip()))
        except ValueError as exc:
            QMessageBox.warning(self,"Invalid capabilities",str(exc));return
        self.installation=trial
        self.refresh()

    def run_traffic(self):
        if self.installation is None:
            return
        outage=None
        if self.selected_id is not None and QMessageBox.question(self,"Outage scenario","Disable selected device at 1000 ms during this simulation?")==QMessageBox.StandardButton.Yes:
            outage=self.selected_id
        try:
            self.traffic_outage=outage is not None
            result=simulate(self.installation,workload(self.installation,self.traffic_cycles,self.traffic_interval),outage,1000 if outage else None)
        except ValueError as exc:
            QMessageBox.warning(self,"Traffic",str(exc));return
        dialog=QDialog(self)
        dialog.resize(720,550);dialog.setWindowTitle("Estimated classic traffic")
        layout=QVBoxLayout(dialog)
        layout.addWidget(QLabel(f"Delivered {result.delivered}/{result.offered}; retries {result.retries}; explorer searches {result.explorations}\nPDR {result.delivery_ratio:.1%}; collisions {result.collisions}; mean latency {result.mean_latency_ms}; P95 {result.p95_latency_ms} ms; contention {result.contention_ms} ms\nChannel utilisation {result.channel_utilisation}; first post-outage success {result.recovery_ms} ms"))
        trace=QPlainTextEdit();trace.setReadOnly(True)
        trace.setPlainText("\n".join(str(e) for e in result.events))
        layout.addWidget(trace)
        dialog.exec()

    def update_catalog_status(self):
        self.catalog_status.setText(f"{len(self.catalog)} catalogue records"+
                (" (full pinned catalogue)" if len(self.catalog)==EXPECTED_RECORDS else " (local subset/import)"))
        self.download_catalog_button.setEnabled(len(self.catalog)!=EXPECTED_RECORDS and self._catalog_worker is None)

    def download_catalog(self):
        if self._catalog_worker is not None:
            return
        self._catalog_worker=CatalogDownload(self)
        self._catalog_worker.loaded.connect(self.catalog_loaded)
        self._catalog_worker.failed.connect(self.catalog_failed)
        self._catalog_worker.finished.connect(self.catalog_finished)
        self.download_catalog_button.setEnabled(False)
        self.catalog_status.setText("Downloading pinned Z-Wave JS catalogue…")
        self._catalog_worker.start()

    def catalog_loaded(self,products):
        self.catalog=products
        self._update_device_inspector()

    def catalog_failed(self,message):
        QMessageBox.warning(self,"Catalogue download failed",message)

    def catalog_finished(self):
        self._catalog_worker.deleteLater()
        self._catalog_worker=None
        self.update_catalog_status()

    def closeEvent(self,event):
        if self._catalog_worker is not None and self._catalog_worker.isRunning():
            self.statusBar().showMessage("Catalogue download is still running",4000)
            event.ignore()
            return
        super().closeEvent(event)

    def choose_library_product(self):
        if self.installation is None:
            return
        dialog=ProductLibrary(self,self.catalog)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        kind,key,name=dialog.selection()
        self.begin_placement(kind,key,name)

    def change_library_product(self):
        if self.selected_id is None:
            return
        dialog=ProductLibrary(self,self.catalog,self.installation.get(self.selected_id).kind)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            _,key,_=dialog.selection()
            self.apply_product(self.selected_id,key)
            self.refresh()

    def apply_product(self,device_id,value):
        if value and value.startswith("model:"):
            self.installation.set_model(device_id,value[6:])
        else:
            self.installation.set_catalog(device_id,value[8:] if value else None)

    def begin_placement(self, kind, product=None, name=None):
        if self.installation is None:
            return
        if kind == DeviceKind.CONTROLLER and self.placement_role=='primary' and self.installation.primary(self.active_home) is not None:
            return
        self._placing_kind = kind
        self._placing_product=product
        self._placing_name=name
        self.view.placing = True
        self.view.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self.placement_hint.setText(f"Click to place {name or kind.value.lower()} on Floor {self.current_floor}.")

    def cancel_placement(self):
        self._placing_kind = None
        self._placing_product=None
        self._placing_name=None
        self.view.placing = False
        self.view.viewport().unsetCursor()
        self.placement_hint.setText("Choose a device, then click the plan. Drag any installed device to move it.")

    def place_at(self, x, y):
        if self._placing_kind is None:
            return
        try:
            device = self.installation.add(self._placing_kind, self.current_floor, Point(x, y),name=self._placing_name,home_id=self.active_home,
                                           controller_role=self.placement_role if self._placing_kind==DeviceKind.CONTROLLER else None)
            if self._placing_product:
                try:
                    self.apply_product(device.id,self._placing_product)
                except (ValueError,KeyError):
                    self.installation.remove(device.id)
                    raise
        except (ValueError,KeyError) as exc:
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
        self.homes.update(self.installation.home_ids)
        self.refresh_homes()
        self.move_example_button.setVisible(scenario == GATE)
        self.select_device(self.installation.devices[-1].id)
        self.test_selected()

    def move_example_plug(self):
        plug = next((d for d in self.installation.devices if d.kind == DeviceKind.PLUG), None)
        if plug is not None:
            self.move_device(plug.id, GATE_PLUG_POSITION)

    def radio_settings(self):
        value = self.interference.value()
        if value!=self._radio_display:
            self._radio_base=replace(self._radio_base,interference_dbm=() if value<=-150 else (value,))
            self._radio_display=value
        return self._radio_base

    def change_radio(self, *_):
        if self.installation is None:
            return
        settings=self.radio_settings()
        self.installation.radio = settings if self.radio_mode.currentIndex() == 0 else None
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
        self.update_catalog_status()
        self._update_device_inspector()

    def assign_product(self, index):
        if self.selected_id is None or self._syncing or index < 0:
            return
        value = self.product_choice.itemData(index)
        self.apply_product(self.selected_id,value)
        self.refresh()

    def update_height(self):
        if self.selected_id is None or self._syncing:
            return
        d = self.installation.get(self.selected_id)
        try:
            tx=float(self.tx_box.text()) if self.tx_box.text().strip() else None
            rx=float(self.rx_box.text()) if self.rx_box.text().strip() else None
            self.installation.set_radio_overrides(d.id,self.height_box.value() or None,tx,rx)
        except ValueError as exc:
            self.statusBar().showMessage(str(exc),6000)
        self.refresh()

    def _health_clicked(self,item):
        self.select_device(item.data(Qt.ItemDataRole.UserRole))
        self.test_selected()

    def optimise_layout(self, selected_only):
        if self.installation is None:
            return
        if selected_only and self.selected_id is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = optimise(self.installation,self.selected_id if selected_only else None)
        except ValueError as exc:
            self.statusBar().showMessage(str(exc),6000)
            return
        finally:
            QApplication.restoreOverrideCursor()
        if result.device_id is None:
            QMessageBox.information(self,"Optimise network",f"{result.reason}. Tested {result.trials} placements.")
            return
        d = self.installation.get(result.device_id)
        def fmt(h):
            return f"{h.reachable}/{h.active} reachable; weakest margin {h.weakest:.1f} dB" if h.weakest is not None else f"{h.reachable}/{h.active} reachable"
        message = (f"Move {d.name} on Floor {d.floor} from ({result.old.x:.2f}, {result.old.y:.2f}) "
                   f"to ({result.new.x:.2f}, {result.new.y:.2f}) m?\n\n"
                   f"Before: {fmt(result.before)}\nAfter: {fmt(result.after)}\n"
                   f"Tested {result.trials} placements. Confirm power and mounting feasibility.")
        if QMessageBox.question(self,"Apply suggested relocation?",message) == QMessageBox.StandardButton.Yes:
            self.installation.move(d.id,result.new)
            self.select_device(d.id)
            self.statusBar().showMessage("Suggested placement applied",4000)

    def _update_device_inspector(self):
        device = (self.installation.get(self.selected_id)
                  if self.installation is not None and self.selected_id is not None else None)
        for widget in (self.device_name, self.enabled_box, self.remove_button, self.test_button):
            widget.setEnabled(device is not None)
        with QSignalBlocker(self.device_name), QSignalBlocker(self.enabled_box):
            self.device_name.setText(device.name if device else "")
            self.enabled_box.setChecked(device.enabled if device else False)
        with QSignalBlocker(self.product_choice), QSignalBlocker(self.height_box):
            self.product_choice.clear()
            self.product_choice.addItem("Generic RF profile", None)
            if device:
                known = {p.catalog_key for p in PROFILES if p.catalog_key}
                for p in PROFILES:
                    if p.kind==device.kind.value:
                        self.product_choice.addItem(p.name,"model:"+p.key)
                for product in self.catalog:
                    if product.key not in known:
                        self.product_choice.addItem(product.display_name+" (identity only)","catalog:"+product.key)
                choice = "model:"+device.model_id if device.model_id else (
                    "catalog:"+device.catalog_id if device.catalog_id else None)
                if choice and self.product_choice.findData(choice)<0:
                    self.product_choice.addItem(choice+" (catalogue record unavailable)",choice)
                self.product_choice.setCurrentIndex(max(0,self.product_choice.findData(choice)))
                self.height_box.setMaximum(self.property_model.floor(device.floor).clear_height)
                self.height_box.setValue(device.mount_height or 0)
            self.product_choice.setEnabled(device is not None)
            self.change_model_button.setEnabled(device is not None)
            self.height_box.setEnabled(device is not None)
        for widget,value in ((self.tx_box,device.tx_override if device else None),
                             (self.rx_box,device.sensitivity_override if device else None)):
            with QSignalBlocker(widget):
                widget.setText("" if value is None else str(value))
                widget.setEnabled(device is not None)
        self.model_details.setText("")
        if device:
            profile = BY_KEY.get(device.model_id)
            product = next((p for p in self.catalog if p.key==device.catalog_id),None)
            details = profile.description() if profile else "Generic RF assumptions; not measured."
            if product:
                details += f"\n{product.display_name}\nManufacturer ID: {product.manufacturer_id}; FW {product.firmware_min}–{product.firmware_max}"
            settings = self.installation.radio or RadioSettings()
            tx,rx = radio_parameters(device,settings)
            details += f"\nRF inputs: TX {tx:+g} / RX {rx:g} dBm; mount {device_height(self.property_model,device)-self.property_model.floor(device.floor).elevation:.2f} m"
            self.model_details.setText(details)
        self.protocol_button.setEnabled(device is not None)
        self.optimise_selected_button.setEnabled(bool(device and device.enabled and (device.kind==DeviceKind.CONTROLLER or device.kind.forwards)))
        if device:
            self.device_details.setText(f"{device.kind.value} | Floor {device.floor}\n"
                                        f"X {device.position.x:.2f} m · Y {device.position.y:.2f} m\n"
                                        f"Home {device.home_id:08X} · Node {device.node_id} · {device.controller_role or device.listening.value}\n"
                                        f"Series {device.generation} · rates {device.rates} kbps")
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
        for item in [*self._device_items.values(), *self._route_items, *self._mesh_items]:
            if item.scene() is self.scene:
                self.scene.removeItem(item)
        self._device_items.clear()
        self._route_items.clear()
        self._mesh_items.clear()

    def refresh(self):
        if self.installation is None:
            return
        self._syncing = True
        try:
            self._clear_overlays()
            self.device_list.clear()
            for device in self.installation.devices:
                suffix = "" if device.enabled else " (off)"
                item = QListWidgetItem(f"{device.name}{suffix}\nF{device.floor} · {device.kind.value} · {device.home_id:08X}/{device.node_id}")
                item.setData(Qt.ItemDataRole.UserRole, device.id)
                self.device_list.addItem(item)
                if device.floor == self.current_floor:
                    owner=self.installation
                    graphic = DeviceItem(device, lambda did,p,owner=owner: self.move_device(did,p) if self.installation is owner else None)
                    self.scene.addItem(graphic)
                    self._device_items[device.id] = graphic
                    if device.id == self.selected_id:
                        self.scene.clearSelection()
                        graphic.setSelected(True)
            self.controller_button.setEnabled(self.placement_role=='secondary' or self.installation.primary(self.active_home) is None)
            self._sync_device_list_selection()
            self._update_device_inspector()
            cache = {}
            self._update_health(cache)
            self._update_route(cache)
        finally:
            self._syncing = False

    def _update_health(self,cache):
        self.health = assess(self.installation,cache)
        self.health_list.clear()
        weakest = self.health.weakest
        detail = f" · weakest {weakest:.1f} dB" if weakest is not None else ""
        self.health_label.setText(f"{self.health.reachable}/{self.health.active} enabled nodes reachable{detail}\n{len(self.installation.home_ids)} Home ID(s)")
        self.optimise_button.setEnabled(bool(any(d.is_primary and d.enabled for d in self.installation.devices) and self.health.active))
        for row in self.health.rows:
            d = self.installation.get(row.device_id)
            status = "Off" if not row.enabled else ("Reachable" if row.route.reachable else "Unreachable")
            margin = f" · {row.margin:.1f} dB" if row.margin is not None else ""
            item = QListWidgetItem(f"{d.name} · F{d.floor}\n{status}{margin}")
            item.setData(Qt.ItemDataRole.UserRole,d.id)
            item.setForeground(QColor("#167750" if row.route.reachable else "#a14545" if row.enabled else "#77818b"))
            self.health_list.addItem(item)
            graphic = self._device_items.get(d.id)
            if graphic and d.enabled:
                graphic.setPen(make_pen("#168960" if row.route.reachable else "#bd4545", .065))
        if self.show_mesh.isChecked():
            used = set()
            for row in self.health.rows:
                for a_id,b_id in zip(row.route.ids,row.route.ids[1:]):
                    pair = tuple(sorted((a_id,b_id)))
                    if pair in used:
                        continue
                    used.add(pair)
                    a,b = self.installation.get(a_id),self.installation.get(b_id)
                    if a.floor==b.floor==self.current_floor:
                        p,q=scene_point(a.position),scene_point(b.position)
                        item=self.scene.addLine(p.x(),p.y(),q.x(),q.y(),make_pen(("#6e9bb7","#8b72b1","#bb8a4c","#4a998c")[(self.installation.home_ids.index(a.home_id))%4],.05,True))
                    elif self.current_floor in (a.floor,b.floor):
                        local,remote=(a,b) if a.floor==self.current_floor else (b,a)
                        p=scene_point(local.position)
                        item=self.scene.addSimpleText(("Up" if remote.floor>local.floor else "Down")+f" to F{remote.floor}")
                        item.setScale(.20/item.boundingRect().height())
                        item.setBrush(QColor("#527c99"))
                        item.setPos(p.x()-.25,p.y()+.30)
                    else:
                        continue
                    item.setZValue(7)
                    item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                    self._mesh_items.append(item)

    def _update_route(self, cache=None):
        self.route_list.clear()
        self.route = None
        if self.tested_id is None:
            self.route_status.setText("Estimated connectivity — select a device to test.")
            return
        target = self.installation.get(self.tested_id)
        self.route = find_route(self.installation, target.id, cache)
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
