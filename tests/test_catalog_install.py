import io
import json
import tarfile

import pytest

from smart_mesh import catalog


def archive(path, entries):
    with tarfile.open(path,"w:gz") as tar:
        for name,body in entries:
            data=body.encode()
            item=tarfile.TarInfo(name)
            item.size=len(data)
            tar.addfile(item,io.BytesIO(data))


def fixture_entries():
    prefix=f"zwave-js-{catalog.REVISION}/"
    record={"manufacturer":"Example","manufacturerId":"0x0001","label":"Test device",
            "devices":[{"productType":"0x0001","productId":"0x0002"}],
            "firmwareVersion":{"min":"0.0","max":"255.255"}}
    return [(prefix+"LICENSE","MIT test fixture"),
            (prefix+catalog.DEVICE_DIR.as_posix()+"/0x0001/model.json",json.dumps(record))]


def test_catalog_install_atomic_and_offline_reuse(tmp_path,monkeypatch):
    root=tmp_path/"full-catalog"
    monkeypatch.setattr(catalog,"EXPECTED_RECORDS",1)
    monkeypatch.setattr(catalog,"FULL_CATALOG_ROOT",root)
    monkeypatch.setattr(catalog,"_download_archive",lambda path:archive(path,fixture_entries()))
    result=catalog.install_full_catalog()
    assert len(result)==1 and result[0].label=="Test device"
    assert (root/"LICENSE").is_file()
    assert (root/"catalog-index.json").is_file()
    assert json.loads((root/"SOURCE.json").read_text())["revision"]==catalog.REVISION
    def forbidden(path):
        pytest.fail("A valid cached catalogue must not be downloaded again")
    monkeypatch.setattr(catalog,"_download_archive",forbidden)
    assert catalog.install_full_catalog()==result
    assert catalog.load_catalog()==result


@pytest.mark.parametrize("bad_path",["../outside.json","nested/../../outside.json","C:/outside.json"])
def test_catalog_rejects_traversal(tmp_path,monkeypatch,bad_path):
    root=tmp_path/"full-catalog"
    prefix=f"zwave-js-{catalog.REVISION}/"+catalog.DEVICE_DIR.as_posix()+"/"
    monkeypatch.setattr(catalog,"EXPECTED_RECORDS",1)
    monkeypatch.setattr(catalog,"_download_archive",lambda path:archive(path,fixture_entries()+[(prefix+bad_path,"{}")]))
    with pytest.raises(ValueError,match="Unsafe catalogue path"):
        catalog.install_full_catalog(root)
    assert not root.exists()


def test_catalog_rejects_incomplete_download(tmp_path,monkeypatch):
    root=tmp_path/"full-catalog"
    monkeypatch.setattr(catalog,"EXPECTED_RECORDS",2)
    monkeypatch.setattr(catalog,"_download_archive",lambda path:archive(path,fixture_entries()))
    with pytest.raises(ValueError,match="Expected 2 catalogue records"):
        catalog.install_full_catalog(root)
    assert not root.exists()


def test_catalog_index_is_rebuilt_if_corrupt(tmp_path,monkeypatch):
    root=tmp_path/"full-catalog"
    monkeypatch.setattr(catalog,"EXPECTED_RECORDS",1)
    monkeypatch.setattr(catalog,"_download_archive",lambda path:archive(path,fixture_entries()))
    first=catalog.install_full_catalog(root)
    (root/"catalog-index.json").write_text("broken",encoding="utf-8")
    assert catalog.install_full_catalog(root)==first
    assert json.loads((root/"catalog-index.json").read_text())["revision"]==catalog.REVISION
