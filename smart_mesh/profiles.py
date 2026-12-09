"""Documented EU classic-mesh product profiles, separate from identity catalog.

Unknown RF values are None, never silently presented as measured specifications.
"""
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class ProductProfile:
    key: str
    name: str
    kind: str
    power: str
    generation: str
    tx_dbm: float | None
    sensitivity_dbm: float | None
    tx_note: str
    catalog_key: str | None
    source: str
    mount_height: float

    @property
    def forwards(self):
        return self.kind in ("Smart plug", "Dedicated repeater", "Light switch", "Dimmer")

    def description(self):
        tx = "unknown (generic fallback)" if self.tx_dbm is None else f"{self.tx_dbm:+g} dBm ({self.tx_note})"
        rx = "unknown (generic fallback)" if self.sensitivity_dbm is None else f"{self.sensitivity_dbm:g} dBm (manufacturer)"
        return f"{self.name} | {self.generation} | {self.power}\nTX: {tx}\nRX: {rx}\nEU classic mesh; {'forwards' if self.forwards else 'endpoint/origin'}"


PROFILES = (
    ProductProfile("zwa010-c", "Aeotec Z-Stick 7 (ZWA010-C)", "Controller",
                   "USB DC", "700 series", 4.8, -97.5, "EU manufacturer specification", None,
                   "https://aeotec.freshdesk.com/support/solutions/articles/6000230554-z-stick-7-technical-specifications-", 1.0),
    ProductProfile("fgwp-102-eu", "FIBARO Wall Plug FGWP-102", "Smart plug",
                   "230 V mains", "Z-Wave Plus", None, None, "revision dependent",
                   "0x010f/fgwp-102_3.2_255.255.json",
                   "https://manuals.fibaro.com/content/manuals/en/FGWPEF-102/FGWPEF-102-EN-A-v2.0.pdf", .35),
    ProductProfile("zw117-eu", "Aeotec Range Extender 6 (ZW117)", "Dedicated repeater",
                   "230 V mains", "Z-Wave Plus", -3.55, None, "manufacturer specification",
                   "0x0086/zw117.json",
                   "https://aeotec.freshdesk.com/support/solutions/articles/6000166773-range-extender-6-technical-specifications-", .35),
    ProductProfile("fgdw-002-eu", "FIBARO Door/Window Sensor 2 (FGDW-002)", "Battery sensor",
                   "3.6 V ER14250 / LS14250", "Z-Wave Plus", 2.0, None, "published EU maximum; actual power may be lower",
                   "0x010f/fgdw-002.json",
                   "https://manuals.fibaro.com/wp-content/uploads/2022/08/FGDW-002-S-v3.1_web.pdf", 1.2),
    ProductProfile("fgms-001-eu", "FIBARO Motion Sensor FGMS-001", "Battery sensor",
                   "Battery", "Z-Wave Plus (firmware 3.2+)", None, None, "unknown",
                   "0x010f/fgms-001_3.2_255.255.json",
                   "https://github.com/zwave-js/zwave-js/blob/0f4818b6e8e7dc5c7549c7699e5a96c167c49afd/packages/config/config/devices/0x010f/fgms-001_3.2_255.255.json", 2.2),
    ProductProfile("hc2-eu", "FIBARO Home Center 2", "Controller",
                   "External power supply", "Classic Z-Wave", None, None, "unknown",
                   "0x010f/hc2.json",
                   "https://github.com/zwave-js/zwave-js/blob/0f4818b6e8e7dc5c7549c7699e5a96c167c49afd/packages/config/config/devices/0x010f/hc2.json", 1.0),
    ProductProfile("zwa060-c", "Aeotec Z-Stick 10 Pro (ZWA060-C)", "Controller",
                   "USB DC", "800 series", 4.8, -97.5, "EU manufacturer specification", None,
                   "https://aeotec.freshdesk.com/support/solutions/articles/6000274576-z-stick-10-pro-technical-specifications", 1.0),
    ProductProfile("fgd-212-eu", "FIBARO Dimmer 2 FGD-212", "Dimmer",
                   "230 V mains", "500 series", None, None, "unknown",
                   "0x010f/fgd-212.json",
                   "https://products.z-wavealliance.org/z-wave-product/fibaro-dimmer-2-4/", 1.1),
    ProductProfile("fgs-213-eu", "FIBARO Single Switch 2 FGS-213", "Light switch",
                   "230 V mains", "Z-Wave Plus", None, None, "unknown",
                   "0x010f/fgs-213.json",
                   "https://manuals.fibaro.com/content/manuals/en/FGS-2x3/FGS-2x3-EN-T-v1.3.pdf", 1.1),
    ProductProfile("yd-01-con-eu", "Yale Keyless Connected YD-01-CON", "Door lock",
                   "Battery", "300 series (ZM3102)", None, None, "unknown",
                   "0x0129/yale_smart_door_lock_z-wave_module.json",
                   "https://products.z-wavealliance.org/z-wave-product/yale-keyless-connected-yd-01-con/", 1.0),
    ProductProfile("spirit-eu", "Spirit Z-Wave Plus radiator thermostat", "Radiator thermostat",
                   "2 AA batteries", "500 series (ZM5202)", None, None, "unknown",
                   "0x0148/spirit.json",
                   "https://products.z-wavealliance.org/z-wave-product/komforthaus-spirit-z-wave-plus/", .5),
    ProductProfile("zw189-c15", "Aeotec Range Extender 7 (ZW189-C15 EU)", "Dedicated repeater",
                   "100–240 V AC mains", "700 series (ZGM130)", None, None, "unknown",
                   "0x0371/zwa189.json",
                   "https://products.z-wavealliance.org/z-wave-product/range-extender-7-3/", .35),
    ProductProfile("zw175-c16", "Aeotec Smart Switch 7 (ZW175-C16 EU)", "Smart plug",
                   "230 V mains (Type F)", "500 series (ZM5101)", None, None, "unknown",
                   "0x0371/zw175.json",
                   "https://products.z-wavealliance.org/z-wave-product/smart-switch-7-2/", .35),
    ProductProfile("zwa057-c", "Aeotec aërQ 8 (ZWA057-C EU)", "Battery sensor",
                   "CR14250 battery or USB-C", "800 series (EFR32ZG23)", None, None, "unknown",
                   "0x0371/zwa057.json",
                   "https://aeotec.freshdesk.com/support/solutions/articles/6000278046-a%C3%ABrq-temperature-and-humidity-sensor-8-technical-specification-", 1.2),
)
BY_KEY = {p.key: p for p in PROFILES}
BY_CATALOG = {p.catalog_key: p for p in PROFILES if p.catalog_key}
