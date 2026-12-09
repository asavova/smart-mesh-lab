import json
from dataclasses import asdict,replace
from pathlib import Path
import pytest

from smart_mesh.geometry import Point
from smart_mesh.importer import load_plan
from smart_mesh.network import DeviceKind,Installation,DEFAULT_HOME,find_route
from smart_mesh.project import (Project,ProjectView,encode_project,decode_project,load_project,
                                save_project,project_from_payload,device_payload,MAX_PROJECT_BYTES)
from smart_mesh.rf import RadioSettings
from smart_mesh.scenarios import EXAMPLES,MULTI_HOME,load_scenario
from smart_mesh.optimizer import assess


def sample():
    i=load_scenario(MULTI_HOME)
    i.radio=RadioSettings(interference_dbm=(-116.,-120.),coherent=True,fade_margin_db=12)
    d=i.devices[2]
    i.set_radio_overrides(d.id,.9,1.5,-100.)
    i.set_capabilities(d.id,generation="700",listening="FL",routing=False,wake_ms=250,security=("S2 Access",))
    i.rename(d.id,"Входна врата")
    i.set_model(i.devices[0].id,"zwa010-c")
    i.set_catalog(i.devices[4].id,"external/vendor-record.json")
    i.enable(i.devices[-1].id,False)
    # A gap in internal IDs and a removed last node must survive reopening.
    i.remove(i.devices[1].id)
    extra=i.add(DeviceKind.SENSOR,1,Point(3,3))
    i.remove(extra.id)
    return Project(i,ProjectView((DEFAULT_HOME,DEFAULT_HOME+1,DEFAULT_HOME+2),
                   DEFAULT_HOME+2,3,d.id,d.id,"secondary",False,7,500,True))


def test_roundtrip_preserves_every_field_and_recomputed_routes(tmp_path):
    project=sample()
    path=tmp_path/"installation.mesh.json"
    save_project(path,project)
    restored=load_project(path)
    assert restored.installation.property.floors==project.installation.property.floors
    assert restored.installation.property.source==Path(project.installation.property.source.name)
    assert restored.installation.devices==project.installation.devices
    assert restored.installation.radio==project.installation.radio
    assert restored.installation.next_id==project.installation.next_id
    assert restored.view==project.view
    assert assess(restored.installation)==assess(project.installation)
    assert encode_project(restored)==path.read_bytes()
    new=restored.installation.add(DeviceKind.SENSOR,1,Point(2,2))
    assert new.id==project.installation.next_id


def test_survey_geometry_is_embedded_and_legacy_mode_preserved(tmp_path):
    import shutil
    source=tmp_path/"survey.dxf"
    shutil.copyfile(EXAMPLES/"matsell_cottage.dxf",source)
    i=Installation(load_plan(source))
    path=tmp_path/"survey.mesh.json"
    save_project(path,Project(i,ProjectView()))
    source.unlink()
    restored=load_project(path)
    assert restored.installation.property.floors==i.property.floors
    assert restored.installation.property.bounds==i.property.bounds
    assert restored.installation.radio is None
    assert not restored.installation.devices


@pytest.mark.parametrize("mutate",[
    lambda p:p.update(version=99),
    lambda p:p.update(format="other"),
    lambda p:p.update(next_id=1),
    lambda p:p["plan"].update(name="../bad.dxf"),
    lambda p:p["plan"]["floors"][0].update(clear_height=-1),
    lambda p:p["plan"]["floors"][0]["walls"][0].update(thickness=0),
    lambda p:p["plan"]["floors"][0]["walls"].append(p["plan"]["floors"][0]["walls"][0]),
    lambda p:p["devices"][0].update(x=10000),
    lambda p:p["devices"][0].update(enabled="false"),
    lambda p:p["devices"][1].update(id=p["devices"][0]["id"]),
    lambda p:p["devices"][1].update(node_id=p["devices"][0]["node_id"]),
    lambda p:p["devices"][1].update(listening="NL",routing=True),
    lambda p:p["devices"][0].update(model_id="not-a-model"),
    lambda p:p["view"].update(selected=999),
    lambda p:p["view"].update(active_home=1),
    lambda p:p["radio"].update(frequency_mhz=500),
])
def test_invalid_project_rejected(mutate):
    raw=json.loads(encode_project(sample()))
    mutate(raw)
    with pytest.raises(ValueError,match="Invalid project"):
        decode_project(json.dumps(raw))


def test_malformed_nonfinite_and_oversize():
    for raw in (b"{",b'{"version":1,"version":2}',b'{"x":NaN}',b' '* (MAX_PROJECT_BYTES+1)):
        with pytest.raises(ValueError):
            decode_project(raw)


def test_failed_save_does_not_replace_valid_file(tmp_path):
    project=sample()
    path=tmp_path/"installation.mesh.json"
    save_project(path,project)
    previous=path.read_bytes()
    with pytest.raises(ValueError):
        save_project(path,replace(project,view=replace(project.view,active_home=1)))
    assert path.read_bytes()==previous
    assert list(tmp_path.iterdir())==[path]


def test_browser_payload_roundtrip_uses_same_codec():
    project=sample()
    i=project.installation
    payload={"devices":[device_payload(d) for d in i.devices],"physical":True,
             "settings":asdict(i.radio),"view":asdict(project.view),"next_id":i.next_id}
    restored=decode_project(encode_project(project_from_payload(i.property,payload)))
    assert restored.installation.devices==i.devices
    assert restored.view==project.view
