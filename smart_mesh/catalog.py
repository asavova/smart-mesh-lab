"""Offline identity metadata importer for Z-Wave JS configs (JSON5)."""
from dataclasses import dataclass
from pathlib import Path
import json5

DEFAULT_CATALOG=Path(__file__).resolve().parent.parent/"data"/"zwave-js"/"devices"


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


def load_catalog(root=DEFAULT_CATALOG):
    root=Path(root)
    if not root.is_dir():
        raise ValueError(f"Device directory does not exist: {root}")
    products=[]
    for path in sorted(root.glob("**/*.json")):
        relative=path.relative_to(root)
        if "templates" in relative.parts:
            continue
        try:
            value=json5.loads(path.read_text(encoding="utf-8-sig"))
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
