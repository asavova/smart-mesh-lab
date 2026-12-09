import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from smart_mesh.importer import PlanImportError
from smart_mesh.view import WallItem
from smart_mesh.window import MainWindow

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app):
    widget = MainWindow()
    widget.show()
    app.processEvents()
    yield widget
    widget.close()


def test_startup_click_wall_and_gap(window, app):
    assert window.tabs.count() == 1
    assert window.property_model.source.name == "single_storey.dxf"
    view = window.view
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                     pos=view.mapFromScene(QPointF(6, 0)))
    app.processEvents()
    assert "Length: 12.00 m" in window.inspector.details.text()
    assert "Brick" in window.inspector.details.text()
    assert "Thickness: 300 mm" in window.inspector.details.text()
    assert "Height: 2.80 m" in window.inspector.details.text()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                     pos=view.mapFromScene(QPointF(8.5, -8)))
    assert not window.scene.selectedItems()


def test_open_switch_and_clear(window, app):
    window.open_plan(EXAMPLES / "three_storey.dxf")
    assert window.tabs.count() == 3
    view = window.view
    view.zoom_by(2)
    before_pan = view.camera[1]
    center = view.viewport().rect().center()
    QTest.mousePress(view.viewport(), Qt.MouseButton.MiddleButton, pos=center)
    QTest.mouseMove(view.viewport(), center + QPoint(40, 30))
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.MiddleButton, pos=center + QPoint(40, 30))
    scale, location = view.camera
    assert (location - before_pan).manhattanLength() > 0.1
    for index in (1, 2, 0):
        window.tabs.setCurrentIndex(index)
        app.processEvents()
        after_scale, after_location = view.camera
        assert after_scale == pytest.approx(scale)
        assert (after_location - location).manhattanLength() < 0.1
        assert {item.wall.floor for item in window.scene.items() if isinstance(item, WallItem)} == {index + 1}
    window.open_plan(EXAMPLES / "single_storey.dxf")
    assert window.tabs.count() == 1
    assert window.current_floor == 1
    assert len([item for item in window.scene.items() if isinstance(item, WallItem)]) == len(window.property_model.floor(1).walls)
    assert "Select a wall" in window.inspector.details.text()


def test_invalid_open_preserves_document(window, tmp_path):
    before = window.property_model
    with pytest.raises(PlanImportError):
        window.open_plan(tmp_path / "missing.dxf")
    assert window.property_model is before
    assert window.tabs.count() == 1
