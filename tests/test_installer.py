import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from smart_mesh.geometry import Point
from smart_mesh.installer import InstallerWindow
from smart_mesh.network import DeviceKind
from smart_mesh.scenarios import GATE, GATE_PLUG_POSITION, UPSTAIRS


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    widget = InstallerWindow()
    widget.show()
    app.processEvents()
    yield widget
    widget.close()


def test_gate_workflow(window):
    window.open_example(GATE)
    controller, plug, sensor = window.installation.devices
    assert "unreachable" in window.route_status.text()
    window.move_example_button.click()
    assert window.route.ids == (controller.id, plug.id, sensor.id)
    assert len(window._route_items) == 2
    window.select_device(plug.id)
    window.enabled_box.click()
    assert not window.route.reachable
    window.enabled_box.click()
    assert window.route.reachable
    window.remove_button.click()
    assert not window.route.reachable


def test_floor_navigation_and_device_coordinates(window):
    window.open_example(UPSTAIRS)
    controller, repeater, sensor = window.installation.devices
    assert window.current_floor == 3
    assert window.route.reachable
    assert window.route_list.count() == 3
    window._device_list_clicked(window.route_list.item(1))
    assert window.current_floor == 2
    assert window.selected_id == repeater.id
    assert window.installation.get(repeater.id).position == Point(8, 5)
    assert len(window._route_items) == 4
    window.open_example(GATE)
    assert window.tabs.count() == 1
    assert window.device_list.count() == 3
    assert not window.route.reachable


def test_place_rename_and_remove(window):
    window.begin_placement(DeviceKind.CONTROLLER)
    QTest.mouseClick(window.view.viewport(), Qt.MouseButton.LeftButton,
                     pos=window.view.mapFromScene(QPointF(2, -2)))
    assert window.installation.controller is not None
    assert not window.controller_button.isEnabled()
    window.begin_placement(DeviceKind.PLUG)
    QTest.mouseClick(window.view.viewport(), Qt.MouseButton.LeftButton,
                     pos=window.view.mapFromScene(QPointF(3, -2)))
    plug = window.installation.devices[-1]
    assert plug.kind == DeviceKind.PLUG
    window.device_name.setText("Kitchen plug")
    window.rename_selected()
    assert window.installation.get(plug.id).name == "Kitchen plug"
    window.remove_button.click()
    assert len(window.installation.devices) == 1


def test_drag_device_on_plan(window):
    window.open_example(GATE)
    plug = window.installation.devices[1]
    view = window.view
    start = view.mapFromScene(QPointF(plug.position.x, -plug.position.y))
    end = view.mapFromScene(QPointF(GATE_PLUG_POSITION.x, -GATE_PLUG_POSITION.y))
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view.viewport(), end, delay=20)
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=end)
    QApplication.processEvents()
    assert window.installation.get(plug.id).position.distance_to(GATE_PLUG_POSITION) < .15
    assert window.route.reachable


def test_open_plan_after_selected_device(window):
    window.open_example(UPSTAIRS)
    window.open_plan(window.property_model.source)
    assert not window.installation.devices
    assert not window._device_items
    assert not window._route_items
    assert window.tested_id is None


def test_controller_drag_and_live_health(window):
    window.open_example(GATE)
    c,p,s=window.installation.devices
    view=window.view
    start=view.mapFromScene(QPointF(c.position.x,-c.position.y))
    end=view.mapFromScene(QPointF(3.0,-3.0))
    QTest.mousePress(view.viewport(),Qt.MouseButton.LeftButton,pos=start)
    QTest.mouseMove(view.viewport(),end,delay=20)
    QTest.mouseRelease(view.viewport(),Qt.MouseButton.LeftButton,pos=end)
    QApplication.processEvents()
    assert window.installation.get(c.id).position.distance_to(Point(3,3))<.15
    assert window.health.active==2
    assert window.health_list.count()==2


def test_model_profile_selection(window):
    window.open_example(GATE)
    sensor=window.installation.devices[-1]
    window.select_device(sensor.id)
    index=window.product_choice.findData("model:fgdw-002-eu")
    assert index>=0
    window.product_choice.setCurrentIndex(index)
    assert window.installation.get(sensor.id).model_id=="fgdw-002-eu"
    assert "+2" in window.model_details.text()


def test_save_open_project_in_desktop(window,tmp_path):
    from smart_mesh.scenarios import MULTI_HOME
    from smart_mesh.network import DEFAULT_HOME
    window.open_example(MULTI_HOME)
    window.homes.add(DEFAULT_HOME+2)
    window.active_home=DEFAULT_HOME+2
    window.refresh_homes()
    window.show_mesh.setChecked(False)
    window.role_choice.setCurrentIndex(1)
    window.traffic_cycles=9
    state=window.project_state()
    expected=state.installation.snapshot()
    path=tmp_path/"layout.mesh.json"
    window.save_project_file(path)
    window.open_example(GATE)
    window.open_project_file(path)
    assert window.installation.snapshot()==expected
    assert window.project_state().view==state.view
    assert window.tabs.count()==3
    assert window.current_floor==state.view.floor
    assert window.device_list.count()==len(state.installation.devices)
    assert window.project_path==path
    bad=tmp_path/"broken.mesh.json"
    bad.write_text('{"format":"smart-mesh-lab","version":99}')
    with pytest.raises(ValueError):
        window.open_project_file(bad)
    assert window.installation.snapshot()==expected
    assert window.project_state().view==state.view


def test_library_search_place_real_model_and_radio_override(window):
    from smart_mesh.installer import ProductLibrary
    from smart_mesh.network import DeviceKind
    from smart_mesh.geometry import Point
    dialog=ProductLibrary(window,window.catalog,DeviceKind.CONTROLLER)
    dialog.search.setText("Z-Stick 7")
    assert dialog.results.count()==1
    kind,key,name=dialog.selection()
    assert key=="model:zwa010-c"
    window.begin_placement(kind,key,name)
    window.place_at(2,2)
    d=window.installation.devices[-1]
    assert d.model_id=="zwa010-c" and d.name==name and d.generation=="700"
    window.tx_box.setText("3.5")
    window.rx_box.setText("-96")
    window.update_height()
    d=window.installation.get(d.id)
    assert d.tx_override==3.5 and d.sensitivity_override==-96
    dialog.search.setText("not-a-real-model-1234")
    assert dialog.results.count()==0
    dialog.close()
