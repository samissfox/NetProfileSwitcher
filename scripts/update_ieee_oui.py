# -*- coding: utf-8 -*-
"""Download official IEEE SA OUI Registry (oui.csv) and build rust/nettool_core/data/oui_ieee.zlib.

Source: https://standards-oui.ieee.org/oui/oui.csv (public IEEE Registration Authority MA-L table).
No GPL-licensed third-party OUI compilation (such as Wireshark manuf) is used.
"""
from __future__ import annotations

import csv
import io
import re
import urllib.request
import zlib
from pathlib import Path

IEEE_OUI_CSV_URL = "https://standards-oui.ieee.org/oui/oui.csv"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
LAA_NIBBLES = frozenset({"2", "6", "A", "E"})

# Concise engineering brand normalization rules applied to official IEEE Organization Name.
# Ordered from most specific to most general.
BRAND_RULES: list[tuple[re.Pattern[str], str]] = [
    # Surveillance & Access Control
    (re.compile(r"\bhikvision\b", re.I), "Hikvision"),
    (re.compile(r"\bdahua\b", re.I), "Dahua"),
    (re.compile(r"\bacti\s+corp", re.I), "ACTi"),
    (re.compile(r"\bvivotek\b", re.I), "VIVOTEK"),
    (re.compile(r"\baxis\s+comm", re.I), "Axis"),
    (re.compile(r"\bhanwha\b|\bsamsung\s+techwin\b", re.I), "Hanwha/Samsung Techwin"),
    (re.compile(r"\buniview\b", re.I), "Uniview"),
    (re.compile(r"\bhi\s*sharp\b", re.I), "HiSharp"),
    (re.compile(r"\blilin\b|\bmerit\s+li-?lin\b", re.I), "LILIN"),
    (re.compile(r"\bsoyal\b", re.I), "SOYAL"),
    (re.compile(r"\bchiyu\b", re.I), "Chiyu"),
    # Networking & Wireless
    (re.compile(r"\bzyxel\b", re.I), "Zyxel"),
    (re.compile(r"\btp-?link\b", re.I), "TP-Link"),
    (re.compile(r"\bd-?link\b", re.I), "D-Link"),
    (re.compile(r"\basustek\b|\basus\s+computer\b|\basus\s+network", re.I), "ASUS"),
    (re.compile(r"\bcisco\b|\blinksys\b", re.I), "Cisco"),
    (re.compile(r"\bubiquiti\b", re.I), "Ubiquiti (UniFi)"),
    (re.compile(r"\baruba\b|\bhewlett\s+packard\s+enterprise\b", re.I), "Aruba/HPE"),
    (re.compile(r"\bmikrotik|\brouterboard\b", re.I), "MikroTik"),
    (re.compile(r"\bruijie\b", re.I), "Ruijie"),
    (re.compile(r"\btenda\b", re.I), "Tenda"),
    (re.compile(r"\bnetgear\b", re.I), "Netgear"),
    (re.compile(r"\bhuawei\b", re.I), "Huawei"),
    (re.compile(r"\bedimax\b", re.I), "Edimax"),
    (re.compile(r"\bzte\b", re.I), "ZTE"),
    # NAS, Servers & Virtualization
    (re.compile(r"\bsynology\b", re.I), "Synology"),
    (re.compile(r"\bqnap\b", re.I), "QNAP"),
    (re.compile(r"\basustor\b", re.I), "ASUSTOR"),
    (re.compile(r"\bdell\b", re.I), "Dell"),
    (re.compile(r"\bsuper\s*micro\b", re.I), "Supermicro"),
    (re.compile(r"\bvmware\b", re.I), "VMware"),
    (re.compile(r"\bproxmox\b|\bqemu\b", re.I), "Proxmox/QEMU"),
    # PC NICs, Motherboards & Mobile
    (re.compile(r"\bgiga-?byte\b", re.I), "Gigabyte"),
    (re.compile(r"\bmicro-?star\b|\bmsi\b", re.I), "MSI"),
    (re.compile(r"\bintel\s+corp", re.I), "Intel"),
    (re.compile(r"\brealtek\b", re.I), "Realtek"),
    (re.compile(r"\bbroadcom\b", re.I), "Broadcom"),
    (re.compile(r"\bqualcomm\b|\batheros\b", re.I), "Qualcomm"),
    (re.compile(r"\bapple,\s*inc", re.I), "Apple"),
    (re.compile(r"\bsamsung\s+elec", re.I), "Samsung"),
]

# Explicit well-known IEEE MA-L assignments for virtualization & regional engineering brands
# where IEEE registry uses parent/subsidiary names or virtual hypervisor OUI ranges.
EXPLICIT_OVERRIDES: dict[str, str] = {
    "00155D": "Hyper-V",        # Microsoft Hyper-V official OUI
    "0003FF": "Hyper-V",        # Microsoft Virtual PC / Hyper-V
    "525400": "Proxmox/QEMU",   # QEMU/KVM standard prefix (non-LAA)
    "BC2411": "Proxmox/QEMU",   # Proxmox Server Solutions GmbH
    "000C29": "VMware",
    "005056": "VMware",
    "000569": "VMware",
    "001C14": "VMware",
    "001357": "SOYAL",          # SOYAL Technology Co., Ltd.
    "000FFC": "LILIN",          # Merit Li-Lin Ent. Co., Ltd.
    "001F54": "LILIN",
    "001A9A": "HiSharp",        # Hi Sharp Electronics Co., Ltd.
    "001BFE": "Chiyu",          # Chiyu Technology Co., Ltd.
    "00097F": "ACTi",           # ACTi Corporation
    "0002D1": "VIVOTEK",        # VIVOTEK INC.
    "C056E3": "Hikvision",
    "001349": "Zyxel",
    "001132": "Synology",
    "00089B": "QNAP",
    "10BF48": "ASUS",
    "30C599": "ASUS",
    "FCAA14": "Gigabyte",
    "245EBE": "QNAP",
    "106F3F": "ASUSTOR",
}


def normalize_vendor_name(raw_org: str) -> str:
    org = " ".join((raw_org or "").replace("\t", " ").split()).strip()
    if not org:
        return ""
    for pattern, short_name in BRAND_RULES:
        if pattern.search(org):
            return short_name
    # Strip trailing punctuation for cleaner display
    return org.rstrip("., ")


def build_ieee_oui_table(csv_text: str) -> dict[str, str]:
    table: dict[str, str] = {}
    reader = csv.DictReader(io.StringIO(csv_text))
    for row in reader:
        assignment = (row.get("Assignment") or "").strip().upper()
        org = (row.get("Organization Name") or "").strip()
        if len(assignment) != 6:
            continue
        if not all(c in "0123456789ABCDEF" for c in assignment):
            continue
        if assignment == "000000" or assignment[1] in LAA_NIBBLES:
            continue
        vendor = normalize_vendor_name(org)
        if vendor:
            table[assignment] = vendor

    for prefix, vendor in EXPLICIT_OVERRIDES.items():
        if len(prefix) == 6 and prefix != "000000" and prefix[1] not in LAA_NIBBLES:
            table[prefix] = vendor

    return table


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    out_path = root / "rust" / "nettool_core" / "data" / "oui_ieee.zlib"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    req = urllib.request.Request(
        IEEE_OUI_CSV_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "text/csv,text/plain,*/*"},
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        csv_text = resp.read().decode("utf-8-sig", errors="replace")

    table = build_ieee_oui_table(csv_text)
    lines = [f"{k}\t{v}" for k, v in sorted(table.items())]
    payload = "\n".join(lines).encode("utf-8")
    compressed = zlib.compress(payload, level=9)
    out_path.write_bytes(compressed)

    print(
        f"BUILT {out_path} | entries={len(table)} | raw={len(payload):,}B | zlib={len(compressed):,}B"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
