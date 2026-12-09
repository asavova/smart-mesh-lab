"""Offline identity metadata importer for Z-Wave JS configs (JSON5)."""
from dataclasses import dataclass, asdict
from pathlib import Path
import json
import os
import shutil
import tarfile
from tempfile import TemporaryDirectory, NamedTemporaryFile
from threading import Lock
from urllib.request import urlopen
import json5

ROOT=Path(__file__).resolve().parent.parent
DEFAULT_CATALOG=ROOT/"data"/"zwave-js"/"devices"
FULL_CATALOG_ROOT=ROOT/"full-catalog"
DEVICE_DIR=Path("packages/config/config/devices")
REVISION="0f4818b6e8e7dc5c7549c7699e5a96c167c49afd"
CATALOG_URL=f"https://codeload.github.com/zwave-js/zwave-js/tar.gz/{REVISION}"
EXPECTED_RECORDS=2375
MAX_ARCHIVE_BYTES=128*1024*1024
MAX_EXTRACTED_BYTES=128*1024*1024
_INSTALL_LOCK=Lock()


@dataclass(frozen=True)
class CatalogProduct:
    key: str
    manufacturer: str
    label: str
    description: str
    manufacturer_id: str
    variants: tuple[tuple[str,str],...]
    firmware_min: str
    firmware_max: str

    @property
    def display_name(self):
        return f"{self.manufacturer} {self.label} — {self.description}"


def load_catalog(root=None):
    if root is None:
        full=FULL_CATALOG_ROOT/DEVICE_DIR
        if full.is_dir():
            try:
                return _load_full_catalog(FULL_CATALOG_ROOT)
            except ValueError:
                pass
        root=DEFAULT_CATALOG
    root=Path(root)
    if not root.is_dir():
        raise ValueError(f"Device directory does not exist: {root}")
    products=[]
    for path in sorted(root.glob("**/*.json")):
        relative=path.relative_to(root)
        if "templates" in relative.parts:
            continue
        try:
            text=path.read_text(encoding="utf-8-sig")
            try:
                value=json.loads(text)
            except json.JSONDecodeError:
                value=json5.loads(text)
        except (ValueError,OSError) as exc:
            raise ValueError(f"Cannot read catalog record {relative}: {exc}") from exc
        if not isinstance(value,dict) or not all(k in value for k in
                ("manufacturer","manufacturerId","label","devices")):
            continue
        variants=tuple((str(x["productType"]),str(x["productId"])) for x in value["devices"]
                       if isinstance(x,dict) and "productType" in x and "productId" in x)
        firmware=value.get("firmwareVersion") or {}
        products.append(CatalogProduct(relative.as_posix(),str(value["manufacturer"]),
                        str(value["label"]),str(value.get("description","")),
                        str(value["manufacturerId"]),variants,
                        str(firmware.get("min","")),str(firmware.get("max",""))))
    return tuple(products)


def _write_index(root,products):
    """Derived identity index; upstream JSON5 source and license remain intact."""
    index=root/"catalog-index.json"
    temp=None
    try:
        with NamedTemporaryFile(mode="w",encoding="utf-8",dir=root,prefix=".index-",delete=False) as stream:
            temp=Path(stream.name)
            json.dump({"revision":REVISION,"products":[asdict(p) for p in products]},stream,
                      ensure_ascii=False,separators=(",",":"))
        os.replace(temp,index)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _load_full_catalog(root):
    root=Path(root)
    if not (root/"LICENSE").is_file() or not (root/DEVICE_DIR).is_dir():
        raise ValueError("Full catalogue source directory or license is missing")
    try:
        with (root/"catalog-index.json").open(encoding="utf-8") as stream:
            value=json.load(stream)
        if value["revision"]!=REVISION or len(value["products"])!=EXPECTED_RECORDS:
            raise ValueError("Catalogue index version/count mismatch")
        products=tuple(CatalogProduct(**{**p,"variants":tuple(tuple(v) for v in p["variants"])})
                       for p in value["products"])
        if len({p.key for p in products})!=EXPECTED_RECORDS:
            raise ValueError("Duplicate catalogue keys")
        return products
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        products=load_catalog(root/DEVICE_DIR)
        if len(products)!=EXPECTED_RECORDS:
            raise ValueError("Existing full-catalog folder is incomplete or a different revision; move it aside and retry")
        try:
            _write_index(root,products)
        except OSError:
            pass  # Read-only imported directories remain usable.
        return products


def _download_archive(path):
    with urlopen(CATALOG_URL,timeout=60) as response, path.open("wb") as stream:
        total=0
        while chunk:=response.read(1024*1024):
            total+=len(chunk)
            if total>MAX_ARCHIVE_BYTES:
                raise ValueError("Catalogue download exceeds size limit")
            stream.write(chunk)


def _extract_catalog(archive,destination):
    prefix=f"zwave-js-{REVISION}/"
    device_prefix=prefix+DEVICE_DIR.as_posix()+"/"
    total=count=0
    with tarfile.open(archive,"r:gz") as tar:
        for member in tar:
            if member.name==prefix+"LICENSE":
                relative=Path("LICENSE")
            elif member.name.startswith(device_prefix) and member.name.endswith(".json"):
                parts=member.name[len(prefix):].split("/")
                if any(p in ("",".","..") or chr(92) in p or ":" in p for p in parts):
                    raise ValueError("Unsafe catalogue path")
                relative=Path(*parts)
            else:
                continue
            if not member.isfile() or member.size<0:
                raise ValueError("Unexpected non-regular catalogue entry")
            total+=member.size
            count+=1
            if total>MAX_EXTRACTED_BYTES or count>20000:
                raise ValueError("Catalogue extraction exceeds limits")
            target=destination/relative
            target.parent.mkdir(parents=True,exist_ok=True)
            with tar.extractfile(member) as source, target.open("xb") as output:
                shutil.copyfileobj(source,output)
    if not (destination/"LICENSE").is_file():
        raise ValueError("Upstream catalogue license missing")


def install_full_catalog(root=None):
    """One-time explicit download, validated before publishing the local cache."""
    root=Path(root) if root is not None else FULL_CATALOG_ROOT
    with _INSTALL_LOCK:
        if root.exists():
            return _load_full_catalog(root)
        root.parent.mkdir(parents=True,exist_ok=True)
        try:
            with TemporaryDirectory(prefix=".catalog-",dir=root.parent) as temp:
                temp=Path(temp)
                archive=temp/"catalog.tar.gz"
                staged=temp/"verified"
                staged.mkdir()
                _download_archive(archive)
                _extract_catalog(archive,staged)
                products=load_catalog(staged/DEVICE_DIR)
                if len(products)!=EXPECTED_RECORDS:
                    raise ValueError(f"Expected {EXPECTED_RECORDS} catalogue records, found {len(products)}")
                (staged/"SOURCE.json").write_text(json.dumps({
                    "repository":"https://github.com/zwave-js/zwave-js",
                    "revision":REVISION,"license":"MIT","scope":"Full device identity catalogue"
                },indent=2)+"\n",encoding="utf-8")
                _write_index(staged,products)
                os.replace(staged,root)
                return products
        except (OSError,tarfile.TarError,EOFError) as exc:
            raise ValueError(f"Cannot install catalogue: {exc}") from exc


if __name__=="__main__":
    print(len(install_full_catalog()),"device records")
