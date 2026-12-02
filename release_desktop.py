#!/usr/bin/env python3
"""
Build & package Nebulocity.exe from desktop source, sync PE version info,
publish build artifacts to website/download/, and update download/version.json.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DESKTOP_DIR = Path(__file__).resolve().parent
WEBSITE_DIR = DESKTOP_DIR.parent / "website"
WEB_DL_DIR = WEBSITE_DIR / "download"
BACKEND_PATH = DESKTOP_DIR / "nebulocity_desktop.pyw"
VERSION_INFO_PATH = DESKTOP_DIR / "version_info.txt"
SPEC_PATH = DESKTOP_DIR / "Nebulocity.spec"


def read_app_version() -> str:
    src = BACKEND_PATH.read_text(encoding="utf-8")
    m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', src, re.MULTILINE)
    if not m:
        raise RuntimeError(f"Could not find APP_VERSION in {BACKEND_PATH}")
    return m.group(1).strip()


def read_build_revision() -> int:
    src = BACKEND_PATH.read_text(encoding="utf-8")
    m = re.search(r'^BUILD_REVISION\s*=\s*(\d+)', src, re.MULTILINE)
    return int(m.group(1)) if m else 0


def sync_gazetteer_data():
    """Keep desktop/data/celestial_gazetteer.json synced from website/data/ in monorepo builds."""
    src_gaz = WEBSITE_DIR / "data" / "celestial_gazetteer.json"
    dst_gaz = DESKTOP_DIR / "data" / "celestial_gazetteer.json"
    if src_gaz.is_file():
        dst_gaz.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_gaz, dst_gaz)
    elif not dst_gaz.is_file():
        raise FileNotFoundError(f"Missing celestial_gazetteer.json at {dst_gaz}")


def sync_version_info(version: str, revision: int):
    core_str = version.split("-", 1)[0]
    parts = [int(p) for p in re.findall(r"\d+", core_str)]
    while len(parts) < 3:
        parts.append(0)
    quad = (parts[0], parts[1], parts[2], int(revision or 0))
    tuple_str = f"({quad[0]}, {quad[1]}, {quad[2]}, {quad[3]})"
    ver_quad = f"{quad[0]}.{quad[1]}.{quad[2]}.{quad[3]}"

    txt = VERSION_INFO_PATH.read_text(encoding="utf-8")
    txt = re.sub(r"filevers=\([^)]+\)", f"filevers={tuple_str}", txt)
    txt = re.sub(r"prodvers=\([^)]+\)", f"prodvers={tuple_str}", txt)
    txt = re.sub(r"StringStruct\('FileVersion',\s*'[^']+'\)", f"StringStruct('FileVersion', '{ver_quad}')", txt)
    txt = re.sub(r"StringStruct\('ProductVersion',\s*'[^']+'\)", f"StringStruct('ProductVersion', '{version}')", txt)
    VERSION_INFO_PATH.write_text(txt, encoding="utf-8")


def main():
    version = read_app_version()
    revision = read_build_revision()
    print(f"Building Nebulocity Desktop v{version} (rev {revision})...")
    sync_gazetteer_data()
    sync_version_info(version, revision)

    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", str(SPEC_PATH)]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(DESKTOP_DIR), check=True)

    dist_exe = DESKTOP_DIR / "dist" / "Nebulocity.exe"
    if not dist_exe.is_file():
        raise FileNotFoundError(f"Expected built executable missing at {dist_exe}")

    size_bytes = dist_exe.stat().st_size
    manifest = {
        "version": version,
        "revision": revision,
        "build_date": datetime.now().strftime("%Y-%m-%d"),
        "size_bytes": size_bytes,
        "windows": "https://nebulocity.space/download/Nebulocity.exe",
    }
    dist_manifest = DESKTOP_DIR / "dist" / "version.json"
    dist_manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {dist_manifest}: {manifest}")

    if WEBSITE_DIR.is_dir():
        WEB_DL_DIR.mkdir(parents=True, exist_ok=True)
        web_exe = WEB_DL_DIR / "Nebulocity.exe"
        shutil.copy2(dist_exe, web_exe)
        print(f"Copied to {web_exe} ({size_bytes:,} bytes)")

        desktop_copy = DESKTOP_DIR / "Nebulocity.exe"
        try:
            shutil.copy2(dist_exe, desktop_copy)
            print(f"Updated {desktop_copy}")
        except PermissionError as e:
            print(f"Warning: could not overwrite {desktop_copy} (currently running?): {e}")

        manifest_path = WEB_DL_DIR / "version.json"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"Updated {manifest_path}")


if __name__ == "__main__":
    main()
