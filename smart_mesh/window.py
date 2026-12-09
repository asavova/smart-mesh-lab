"""Main window for loading and inspecting a complete property."""
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QTabBar, QVBoxLayout, QWidget)

from .importer import PlanImportError, load_plan
from .view import PlanScene, PlanView, WALL_COLORS, WallItem

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
DEFAULT_PLAN = EXAMPLES / "single_storey.dxf"


class Inspector(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("inspector")
        self.setFixedWidth(225)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 16, 14, 16)
        title = QLabel("Plan inspector")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.details)
        layout.addSpacing(14)
        legend = QLabel("Wall materials")
        legend.setObjectName("sectionTitle")
        layout.addWidget(legend)
        for material, color in WALL_COLORS.items():
            row = QHBoxLayout()
            swatch = QLabel()
            swatch.setFixedSize(18, 5)
            swatch.setStyleSheet(f"background: {color};")
            row.addWidget(swatch)
            row.addWidget(QLabel(material.value))
            row.addStretch()
            layout.addLayout(row)
        layout.addStretch()
        hint = QLabel("Scroll to zoom\nMiddle-drag to pan\nClick a wall to inspect")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.clear_selection()

    def set_floor(self, property_model, floor):
        self.summary.setText(f"{property_model.source.stem.replace('_', ' ').title()}\n"
                             f"Floor {floor.number} of {len(property_model.floors)}\n"
                             f"{len(floor.walls)} wall segments\n"
                             f"Elevation: {floor.elevation:.2f} m\n"
                             f"Clear height: {floor.clear_height:.2f} m\n"
                             f"Slab above: {floor.slab_thickness * 1000:.0f} mm {floor.slab_material.value}"
                             + ("" if floor.dimensions_explicit else "\nLegacy dimension defaults"))
        self.clear_selection()

    def clear_selection(self):
        self.details.setText("Select a wall to see its material and length.")

    def show_wall(self, wall):
        a, b = wall.segment.start, wall.segment.end
        self.details.setText(f"Wall {wall.id}\nMaterial: {wall.material.value}\n"
                             f"Length: {wall.length:.2f} m\n"
                             f"Type: {wall.kind.value}\n"
                             f"Thickness: {wall.thickness * 1000:.0f} mm\n"
                             f"Height: {wall.height:.2f} m\n"
                             f"Start: ({a.x:.2f}, {a.y:.2f}) m\n"
                             f"End: ({b.x:.2f}, {b.y:.2f}) m")


class MainWindow(QMainWindow):
    def __init__(self, initial_plan=DEFAULT_PLAN):
        super().__init__()
        self.setWindowTitle("Smart Mesh Lab")
        self.resize(1100, 740)
        self.property_model = None
        self.current_floor = None
        self._pending_fit = None
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 10)
        outer.setSpacing(10)
        toolbar = QHBoxLayout()
        self.toolbar = toolbar
        self.open_button = QPushButton("Open Plan")
        self.open_button.setObjectName("openPlan")
        self.open_button.clicked.connect(self.open_dialog)
        toolbar.addWidget(self.open_button)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.currentChanged.connect(self.switch_floor)
        toolbar.addWidget(self.tabs)
        toolbar.addStretch()
        self.fit_button = QPushButton("Fit Plan")
        toolbar.addWidget(self.fit_button)
        outer.addLayout(toolbar)
        body = QHBoxLayout()
        self.body_layout = body
        self.scene = PlanScene(self)
        self.view = PlanView(self.scene)
        self.fit_button.clicked.connect(self.view.fit_again)
        body.addWidget(self.view, 1)
        self.inspector = Inspector()
        body.addWidget(self.inspector)
        outer.addLayout(body, 1)
        self.setCentralWidget(root)
        self.coordinates = QLabel("Coordinates: —")
        self.zoom_label = QLabel("Zoom: 100%")
        self.statusBar().addPermanentWidget(self.coordinates)
        self.statusBar().addPermanentWidget(self.zoom_label)
        self.view.cursor_position.connect(self.show_coordinates)
        self.view.zoom_changed.connect(lambda zoom: self.zoom_label.setText(f"Zoom: {zoom:.0%}"))
        self.scene.selectionChanged.connect(self.selection_changed)
        self.setStyleSheet("""
            QMainWindow { background: #edf1f5; color: #233346; }
            QLabel { color: #233346; }
            QFrame#inspector { background: #ffffff; border: 1px solid #d5dde5; }
            QLabel#sectionTitle { font-weight: bold; color: #25384a; }
            QPushButton { padding: 7px 12px; }
            QPushButton#openPlan { background: #24566b; color: white; border-radius: 4px; }
            QTabBar::tab { padding: 8px 18px; }
            QTabBar::tab:selected { background: white; color: #24566b; }
        """)
        if initial_plan is not None:
            self.open_plan(initial_plan)

    def showEvent(self, event):
        super().showEvent(event)
        if self._pending_fit is not None:
            self.view.fit_property(self._pending_fit)
            self._pending_fit = None

    def open_dialog(self):
        start = self.property_model.source.parent if self.property_model else EXAMPLES
        name, _ = QFileDialog.getOpenFileName(self, "Open property plan", str(start), "DXF files (*.dxf)")
        if not name:
            return
        try:
            self.open_plan(name)
        except PlanImportError as exc:
            QMessageBox.warning(self, "Cannot open plan", str(exc))

    def open_plan(self, path):
        self.set_property(load_plan(path))

    def set_property(self, model):
        # Import/validate before changing the current document.
        self.property_model = model
        with QSignalBlocker(self.tabs):
            while self.tabs.count():
                self.tabs.removeTab(0)
            for floor in model.floors:
                index = self.tabs.addTab(f"Floor {floor.number}")
                self.tabs.setTabData(index, floor.number)
            self.tabs.setCurrentIndex(0)
        rect = self.scene.set_property_bounds(model)
        self.switch_floor(0)
        if self.isVisible():
            self.view.fit_property(rect)
        else:
            self._pending_fit = rect
        self.setWindowTitle(f"Smart Mesh Lab — {model.source.name}")
        self.statusBar().showMessage(str(model.source.name))

    def switch_floor(self, index):
        if self.property_model is None or index < 0:
            return
        number = self.tabs.tabData(index)
        floor = self.property_model.floor(number)
        self.current_floor = number
        self.scene.draw_floor(floor)
        self.inspector.set_floor(self.property_model, floor)

    def selection_changed(self):
        walls = [item.wall for item in self.scene.selectedItems() if isinstance(item, WallItem)]
        if walls:
            self.inspector.show_wall(walls[0])
        else:
            self.inspector.clear_selection()

    def show_coordinates(self, x, y):
        self.coordinates.setText(f"X: {x:.2f} m   Y: {y:.2f} m")
