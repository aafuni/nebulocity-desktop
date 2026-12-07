#!/usr/bin/env python3
"""
Nebulocity Desktop Session & Pipeline Manager
=============================================
A standalone Windows desktop program matching the UI of https://nebulocity.space.
Manages the complete astrophotography workflow:
  1. Monitors Telescope Raw Folders (e.g., D:\Astro\Dwarf\Astronomy)
  2. Launches AstroStacker (StackingWizard.exe) to stack raw telescope sub-frames
     into the Edited Photos folder (e.g., D:\Astro\Wizard\<Target>)
  3. Launches AstroWizard (AstroWizard.exe) to edit stacked masters into final
     edited photos in the Edited Photos folder
  4. Compares both Raw Telescope Sessions and Edited Photos against the live
     catalog on https://nebulocity.space.
"""

import os
import io
import sys
import re
import csv
import json
import math
import time
import uuid
import zlib
import struct
import hashlib
import base64
import ctypes
import shutil
import mimetypes
import threading
import webbrowser
import subprocess
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path

try:
    import numpy as np
    from astropy.io import fits
    HAS_ASTROPY = True
except ImportError:
    HAS_ASTROPY = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


APP_VERSION = "1.0.0-rc1"
BUILD_REVISION = 261  # Internal monotonic build counter (v2.5.6 = 256 -> rc1 = 257 -> 261)
if getattr(sys, "frozen", False):
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", sys.executable)).resolve()
    APP_DIR = Path(sys.executable).resolve().parent
else:
    BUNDLE_DIR = Path(__file__).resolve().parent
    APP_DIR = Path(__file__).resolve().parent

MONOREPO_ROOT = APP_DIR.parent
WEBSITE_DIR = MONOREPO_ROOT / "website"
UI_DIR = BUNDLE_DIR / "ui"
SETTINGS_FILE = APP_DIR / "nebulocity_desktop_settings.json"
GAZETTEER_FILE = (
    BUNDLE_DIR / "celestial_gazetteer.json"
    if (BUNDLE_DIR / "celestial_gazetteer.json").exists()
    else (
        WEBSITE_DIR / "data" / "celestial_gazetteer.json"
        if (WEBSITE_DIR / "data" / "celestial_gazetteer.json").exists()
        else APP_DIR / "data" / "celestial_gazetteer.json"
    )
)

DEFAULT_IGNORE_DIRS = [
    "CALI_FRAME", "DWARF_DARK", "Solving_Failed", "STARTRAILS",
    "AS_P50", "AS_P90", "Biases", "Darks", "Flats", "Lights",
    "masters", "process", "gaia_cache", "__pycache__", ".git"
]


def _default_tool_path(exe_name):
    """Locate a companion tool executable relative to APP_DIR, PATH, or legacy folders."""
    candidates = [
        str(APP_DIR / exe_name),
        str(APP_DIR / "tools" / exe_name),
        str(APP_DIR / "Wizard" / exe_name),
        os.path.join(os.path.expanduser("~"), "Nebulocity", exe_name),
        os.path.join(r"D:\Astro", exe_name),
        os.path.join(r"D:\Astro\Wizard", exe_name),
    ]
    for cand in candidates:
        if cand and os.path.isfile(cand):
            return os.path.abspath(cand)
    found = shutil.which(exe_name)
    return os.path.abspath(found) if found else ""


def _resolve_tool_install_path(configured_path, exe_name):
    """Return configured tool path if set, else discovered path, else default <APP_DIR>/tools/<exe_name>."""
    if configured_path and str(configured_path).strip():
        return os.path.abspath(str(configured_path).strip())
    found = _default_tool_path(exe_name)
    return found or os.path.abspath(str(APP_DIR / "tools" / exe_name))


def _default_edits_dir():
    """Pick the best existing edited-photos directory or a clean local default under APP_DIR."""
    for cand in (
        str(APP_DIR / "Edits"),
        os.path.join(os.path.expanduser("~"), "Pictures", "Nebulocity Edits"),
        r"D:\Astro\Edits",
        r"D:\Astro\Wizard",
    ):
        if cand and os.path.isdir(cand):
            return os.path.abspath(cand)
    return os.path.abspath(str(APP_DIR / "Edits"))


def _default_tz_offset_hours():
    try:
        return round((datetime.now() - datetime.utcnow()).total_seconds() / 3600.0, 2)
    except Exception:
        return 0.0


def _normalize_planner_cfg(raw_planner=None):
    from sky_planner import normalize_planner_settings
    return normalize_planner_settings(raw_planner or {}, default_tz_offset=_default_tz_offset_hours())


def get_default_settings():
    raw_folders = [
        os.path.abspath(c)
        for c in (
            os.path.join(os.path.expanduser("~"), "Pictures", "Astronomy"),
            r"D:\Astro\Dwarf\Astronomy",
        )
        if os.path.isdir(c)
    ][:1]
    edits_cand = _default_edits_dir()
    edited_folders = [edits_cand] if os.path.isdir(edits_cand) else []

    stacker_exe = _default_tool_path("StackingWizard.exe")
    editor_exe = _default_tool_path("AstroWizard.exe")

    return {
        "scan_folders": raw_folders,
        "edited_folders": edited_folders,
        "stacker_exe": stacker_exe,
        "editor_exe": editor_exe,
        "website_url": "https://nebulocity.space",
        "include_restacked_subfolder": True,
        "hide_restacked_duplicates": True,
        "include_standalone_fits": False,
        "hide_solar_lunar": True,
        "hide_zero_stacked": False,
        "ignore_dirs": list(DEFAULT_IGNORE_DIRS),
        "manual_status": {},
        "session_names": {},
        "auth_user": None,
        "planner": _normalize_planner_cfg(),
    }


def load_settings():
    defaults = get_default_settings()
    if SETTINGS_FILE.exists():
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            defaults.update(saved)
            defaults["planner"] = _normalize_planner_cfg(saved.get("planner"))
            # Ensure new fields fall back cleanly without inventing nonexistent paths
            if not defaults.get("edited_folders"):
                edits_cand = _default_edits_dir()
                if os.path.isdir(edits_cand):
                    defaults["edited_folders"] = [edits_cand]
            if not defaults.get("stacker_exe"):
                found_st = _default_tool_path("StackingWizard.exe")
                if found_st:
                    defaults["stacker_exe"] = found_st
            if not defaults.get("editor_exe"):
                found_ed = _default_tool_path("AstroWizard.exe")
                if found_ed:
                    defaults["editor_exe"] = found_ed
        except Exception as e:
            print(f"Warning: could not read settings file: {e}")
    return defaults


def _dpapi_encrypt(plaintext):
    """Encrypt a string using Windows DPAPI (scoped to current Windows user), or base64 fallback."""
    if not plaintext:
        return ""
    raw = str(plaintext).encode("utf-8")
    if os.name == "nt":
        try:
            class DATA_BLOB(ctypes.Structure):
                _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

            buf = ctypes.create_string_buffer(raw, len(raw))
            in_blob = DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
            out_blob = DATA_BLOB()
            if ctypes.windll.crypt32.CryptProtectData(
                ctypes.byref(in_blob), "NebulocityAuth", None, None, None, 0x01, ctypes.byref(out_blob)
            ):
                try:
                    enc = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                    return "dpapi:" + base64.b64encode(enc).decode("ascii")
                finally:
                    ctypes.windll.kernel32.LocalFree(out_blob.pbData)
        except Exception:
            pass
    return "b64:" + base64.b64encode(raw).decode("ascii")


def _dpapi_decrypt(token):
    """Decrypt a DPAPI/base64 token produced by _dpapi_encrypt."""
    if not token or not isinstance(token, str):
        return ""
    if token.startswith("dpapi:") and os.name == "nt":
        try:
            class DATA_BLOB(ctypes.Structure):
                _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

            enc = base64.b64decode(token[6:].encode("ascii"))
            buf = ctypes.create_string_buffer(enc, len(enc))
            in_blob = DATA_BLOB(len(enc), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
            out_blob = DATA_BLOB()
            if ctypes.windll.crypt32.CryptUnprotectData(
                ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
            ):
                try:
                    return ctypes.string_at(out_blob.pbData, out_blob.cbData).decode("utf-8")
                finally:
                    ctypes.windll.kernel32.LocalFree(out_blob.pbData)
        except Exception:
            return ""
    if token.startswith("b64:"):
        try:
            return base64.b64decode(token[4:].encode("ascii")).decode("utf-8")
        except Exception:
            return ""
    return ""


def save_settings(settings):
    tmp_path = SETTINGS_FILE.with_suffix(".json.tmp")
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:
                pass
        os.replace(tmp_path, SETTINGS_FILE)
    except Exception as e:
        print(f"Warning: could not save settings: {e}")
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:
            pass


_EXE_BUILD_CACHE = {}
_EXE_SHA256_CACHE = {}


def _file_sha256(exe_path):
    """Compute and cache SHA-256 hex digest of an executable by (path, mtime, size)."""
    if not exe_path or not os.path.isfile(exe_path):
        return None
    try:
        st = os.stat(exe_path)
        cache_key = (os.path.normcase(os.path.abspath(exe_path)), st.st_mtime, st.st_size)
        if cache_key in _EXE_SHA256_CACHE:
            return _EXE_SHA256_CACHE[cache_key]
        h = hashlib.sha256()
        with open(exe_path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        digest = h.hexdigest().lower()
        _EXE_SHA256_CACHE[cache_key] = digest
        return digest
    except Exception:
        return None


def _extract_pyinstaller_entry_meta(exe_path):
    """
    Inspect the PyInstaller CArchive TOC footer to extract (version, build_date)
    from entry scripts cleanly in ~2ms without scanning the entire executable.
    """
    try:
        file_size = os.path.getsize(exe_path)
        tail_read = min(65536, file_size)
        with open(exe_path, "rb") as f:
            f.seek(file_size - tail_read)
            tail = f.read(tail_read)
            magic = b"MEI\x0c\x0b\x0a\x0b\x0e"
            idx = tail.rfind(magic)
            if idx < 0 or idx + 24 > len(tail):
                return None, None
            cookie_abs = (file_size - tail_read) + idx
            pkg_len, toc_pos, toc_len, _pyver = struct.unpack("!iiii", tail[idx + 8:idx + 24])
            pkg_start = cookie_abs + 88 - pkg_len
            if pkg_start < 0 or toc_pos < 0 or toc_len <= 0 or toc_len >= 20_000_000:
                return None, None
            f.seek(pkg_start + toc_pos)
            toc_data = f.read(toc_len)
            pos = 0
            entry_items = []
            while pos + 18 <= len(toc_data):
                elen, dpos, dlen, _ulen, cflag, tcode = struct.unpack("!iiiiBB", toc_data[pos:pos + 18])
                if elen <= 18 or pos + elen > len(toc_data):
                    break
                name = toc_data[pos + 18:pos + elen].split(b"\x00", 1)[0].decode("utf-8", errors="ignore")
                pos += elen
                if tcode == ord("s") and name and not name.startswith("pyi"):
                    entry_items.append((dpos, dlen, cflag))

            for dpos, dlen, cflag in entry_items:
                f.seek(pkg_start + dpos)
                raw = f.read(dlen)
                if cflag:
                    raw = zlib.decompress(raw)
                for m in re.finditer(rb"[\xda\x7a]\x0a(202[4-9]-[0-9]{2}-[0-9]{2})[\xda\x7a]([\x03-\x14])", raw):
                    vlen = m.group(2)[0]
                    cand = raw[m.end():m.end() + vlen]
                    if re.fullmatch(rb"[0-9]+\.[0-9]+\.[0-9]+(?:[a-zA-Z0-9._-]*)", cand):
                        return cand.decode("ascii"), m.group(1).decode("ascii")
                for m in re.finditer(
                    rb"[\xda\x7a]([\x03-\x14])([0-9]+\.[0-9]+\.[0-9]+(?:[a-zA-Z0-9._-]*)?)[\xda\x7a]\x0a(202[4-9]-[0-9]{2}-[0-9]{2})",
                    raw,
                ):
                    if len(m.group(2)) == m.group(1)[0]:
                        return m.group(2).decode("ascii"), m.group(3).decode("ascii")
                m_date = re.search(rb"[\xda\x7a]\x0a(202[4-9]-[0-9]{2}-[0-9]{2})", raw)
                if m_date:
                    return None, m_date.group(1).decode("ascii")
    except Exception:
        pass
    return None, None


def extract_exe_build_info(exe_path):
    """
    Fast extraction of the embedded version and build date (APP_VERSION / APP_BUILD_DATE /
    SW_VERSION / SW_BUILD_DATE) from AstroWizard.exe or StackingWizard.exe (cached by mtime & size).
    """
    if not exe_path or not os.path.isfile(exe_path):
        return {
            "installed": False,
            "local_version": None,
            "local_build": None,
            "size_bytes": 0,
            "size_mb": 0.0,
            "mtime_iso": None,
        }

    try:
        st = os.stat(exe_path)
        cache_key = (os.path.normcase(os.path.abspath(exe_path)), st.st_mtime, st.st_size)
        if cache_key in _EXE_BUILD_CACHE:
            return dict(_EXE_BUILD_CACHE[cache_key])

        local_version, build_date = _extract_pyinstaller_entry_meta(exe_path)

        if build_date is None:
            with open(exe_path, "rb") as f:
                chunk = f.read(3 * 1024 * 1024)

            for m in re.finditer(rb"\x78[\x01\x5e\x9c\xda]", chunk):
                pos = m.start()
                try:
                    decomp = zlib.decompress(chunk[pos:pos + 650000])
                    if b"astrowizard.lukomatico.com" in decomp:
                        bm = re.search(rb"[\xda\x7a]\x0a(202[5-9]-[0-9]{2}-[0-9]{2})", decomp)
                        if bm:
                            build_date = bm.group(1).decode("ascii")
                        else:
                            bm2 = re.search(rb"(202[5-9]-[0-9]{2}-[0-9]{2})", decomp)
                            if bm2:
                                build_date = bm2.group(1).decode("ascii")
                        break
                except Exception:
                    pass

        info = {
            "installed": True,
            "local_version": local_version,
            "local_build": build_date or datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d"),
            "size_bytes": st.st_size,
            "size_mb": round(st.st_size / (1024.0 * 1024.0), 1),
            "mtime_iso": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        }
        _EXE_BUILD_CACHE[cache_key] = info
        return dict(info)
    except Exception:
        return {
            "installed": False,
            "local_version": None,
            "local_build": None,
            "size_bytes": 0,
            "size_mb": 0.0,
            "mtime_iso": None,
        }


# ---------------------------------------------------------------------------
# Astronomy & Coordinate Helpers
# ---------------------------------------------------------------------------

def angular_distance_deg(ra1, dec1, ra2, dec2):
    if ra1 is None or dec1 is None or ra2 is None or dec2 is None:
        return 999.0
    try:
        r1 = math.radians(float(ra1))
        d1 = math.radians(float(dec1))
        r2 = math.radians(float(ra2))
        d2 = math.radians(float(dec2))
        cos_sep = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(r1 - r2)
        cos_sep = max(-1.0, min(1.0, cos_sep))
        return math.degrees(math.acos(cos_sep))
    except Exception:
        return 999.0


def normalize_token(text):
    if not text:
        return ""
    s = str(text).strip().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def format_duration(seconds):
    if not seconds or seconds <= 0:
        return "0m"
    seconds = int(round(seconds))
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h}h {m:02d}m"
    if m > 0:
        return f"{m}m {s:02d}s" if s > 0 else f"{m}m"
    return f"{s}s"


def parse_exp_value(exp_val):
    if exp_val is None:
        return 0.0
    if isinstance(exp_val, (int, float)):
        return float(exp_val)
    s = str(exp_val).strip()
    if "/" in s:
        try:
            num, den = s.split("/", 1)
            return float(num) / float(den)
        except Exception:
            return 0.0
    try:
        return float(s)
    except Exception:
        return 0.0


def compute_observing_night(dt):
    if not dt:
        return ""
    if dt.hour < 12:
        night_date = (dt - timedelta(days=1)).date()
    else:
        night_date = dt.date()
    return night_date.isoformat()


def parse_any_datetime(dt_str):
    if not dt_str:
        return None
    s = str(dt_str).strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return datetime(*map(int, m.groups()))
        except Exception:
            pass
    m = re.search(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", s)
    if m:
        try:
            return datetime(*map(int, m.groups()))
        except Exception:
            pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})[T\s](\d{2}):(\d{2}):(\d{2})", s)
    if m:
        try:
            return datetime(*map(int, m.groups()))
        except Exception:
            pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 22, 0, 0)
        except Exception:
            pass
    m = re.search(r"(202\d)(\d{2})(\d{2})", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 22, 0, 0)
        except Exception:
            pass
    return None


# ---------------------------------------------------------------------------
# Gazetteer Resolver
# ---------------------------------------------------------------------------

class GazetteerResolver:
    def __init__(self, gazetteer_path=GAZETTEER_FILE):
        self.entries = []
        self.token_map = {}
        self.load(gazetteer_path)

    def load(self, path):
        if not path or not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                self.entries = json.load(f)
            for item in self.entries:
                tokens = set()
                tokens.add(normalize_token(item.get("id", "")))
                tokens.add(normalize_token(item.get("name", "")))
                for c in item.get("catalogs", []):
                    tokens.add(normalize_token(c))
                for cn in item.get("common_names", []):
                    tokens.add(normalize_token(cn))
                for st in item.get("search_tokens", []):
                    tokens.add(normalize_token(st))
                for t in tokens:
                    if t and t not in self.token_map:
                        self.token_map[t] = item
        except Exception as e:
            print(f"Warning: failed to load gazetteer: {e}")

    def resolve(self, raw_target, ra_deg=None, dec_deg=None):
        tok = normalize_token(raw_target)
        matched = None

        # Strip common suffixes like _wizard, _processed, _2nights, _located, combined, dates
        cleaned_tok = re.sub(r"(?:astrowizard|wizard|processed|located|2nights|solved|drizzle.*|combined\d*sessions?|\d{8}to\d{8}|\d{8}).*$", "", tok)

        def _lookup_subtokens(text):
            if not text:
                return None
            # Check explicit catalog IDs (e.g. IC 1318, NGC 7000, M 101, Sh2-129) inside compound titles
            for m in re.finditer(r"\b(?:NGC|IC|SH2|LBN|LDN|BARNARD|VD[BH]?|CED|ABELL|CALDWELL|MEL|CR|STOCK|TR|M)\s*[-_]?\s*\d+\b", text, re.IGNORECASE):
                cand = normalize_token(m.group(0))
                if cand and cand in self.token_map:
                    return self.token_map[cand]
            # Check parenthesized / slash-delimited segments
            for part in re.split(r"[()/|]+", text):
                ptok = normalize_token(part)
                if ptok and ptok not in ("unknown", "manual", "mosaicunknown", "milkyway") and not ptok.startswith("hd"):
                    if ptok in self.token_map:
                        return self.token_map[ptok]
            return None

        if tok and tok not in ("unknown", "manual", "mosaicunknown", "milkyway") and not tok.startswith("hd"):
            matched = self.token_map.get(tok) or (self.token_map.get(cleaned_tok) if cleaned_tok else None) or _lookup_subtokens(raw_target)

        if not matched and tok != "milkyway" and ra_deg is not None and dec_deg is not None and (ra_deg != 0 or dec_deg != 0):
            best_dist = 1.65
            for entry in self.entries:
                etype = (entry.get("type") or "").lower()
                era = entry.get("ra_deg")
                edec = entry.get("dec_deg")
                rad = float(entry.get("radius_deg") or 0.3)
                dist = angular_distance_deg(ra_deg, dec_deg, era, edec)
                bonus = 0.0 if "star" in etype else min(rad * 0.4, 0.4)
                effective_dist = dist - bonus
                if dist <= max(1.65, rad + 0.8) and effective_dist < best_dist:
                    best_dist = effective_dist
                    matched = entry

        if not matched and tok and tok != "milkyway":
            matched = self.token_map.get(tok) or (self.token_map.get(cleaned_tok) if cleaned_tok else None) or _lookup_subtokens(raw_target)

        if matched:
            cat_list = matched.get("catalogs", [])
            primary_cat = cat_list[0] if cat_list else matched.get("id", "").upper()
            name = matched.get("name", primary_cat)
            raw_clean = (raw_target or "").strip()
            if raw_clean.upper().startswith("HD ") and normalize_token(raw_clean) != normalize_token(primary_cat):
                display = f"{name} ({primary_cat} / {raw_clean})"
            elif normalize_token(primary_cat) not in normalize_token(name):
                display = f"{name} ({primary_cat})"
            else:
                display = name
            return {
                "canonical_id": matched.get("id", tok),
                "display_name": display,
                "catalog_code": primary_cat,
                "constellation": matched.get("constellation", "—"),
                "object_type": matched.get("type", "Deep Sky Object"),
                "ra_deg": matched.get("ra_deg", ra_deg),
                "dec_deg": matched.get("dec_deg", dec_deg),
                "matched_entry": matched,
            }

        clean_raw = (raw_target or "Unknown Target").strip() or "Unknown Target"
        return {
            "canonical_id": tok or "unknown",
            "display_name": clean_raw,
            "catalog_code": clean_raw,
            "constellation": "—",
            "object_type": "Solar / Lunar" if tok in ("sun", "moon") else ("Widefield" if "milky" in tok else "Unresolved"),
            "ra_deg": ra_deg,
            "dec_deg": dec_deg,
            "matched_entry": None,
        }


# ---------------------------------------------------------------------------
# Scanner, Edited Photos Inspector & Website Matcher Engine
# ---------------------------------------------------------------------------

_CAL_DIR_NAMES = {
    "bias", "biases", "dark", "darks", "flat", "flats",
    "calibration", "cali_frame", "dwarf_dark", "masters", "master",
    "thumbnail", "thumbnails", "suspect_subs",
}
_LIGHT_SUBDIR_NAMES = {"light", "lights", "sub", "subs", "raw", "rawframes", "images"}


class SessionScannerEngine:
    def __init__(self, gazetteer: GazetteerResolver):
        self.gazetteer = gazetteer

    @staticmethod
    def _detect_telescope_label(hdr=None, folder_path="", shots_info=None):
        """Infer normalized telescope/rig label from FITS headers, shotsInfo.json, or folder naming."""
        hdr = hdr or {}
        tele = str(hdr.get("TELESCOP") or hdr.get("CAMERA") or "").strip()
        inst = str(hdr.get("INSTRUME") or "").strip()
        sw = str(hdr.get("SWCREATE") or hdr.get("PROGRAM") or "").strip()
        hay = f"{tele} {inst} {sw} {folder_path}".lower()

        if shots_info is not None or "dwarf_raw_" in hay or "dwarf_combined_" in hay or "dwarf" in tele.lower() or "dwarf" in hay:
            if "dwarf 3" in hay or "dwarf3" in hay or "dwarf iii" in hay or "imx678" in hay:
                return "DWARF 3"
            if "dwarf ii" in hay or "dwarf2" in hay or "dwarf 2" in hay or "imx415" in hay:
                return "DWARF II"
            return "DWARF 3" if ("tele" in hay or "wide" in hay or shots_info is not None) else (tele or "DWARF")

        if "seestar" in hay:
            if "s30" in hay or "imx662" in hay:
                return "ZWO Seestar S30"
            return "ZWO Seestar S50"
        if "vespera" in hay:
            if "pro" in hay:
                return "Vaonis Vespera Pro"
            if "ii" in hay or "vespera 2" in hay:
                return "Vaonis Vespera II"
            return "Vaonis Vespera"
        if "stellina" in hay:
            return "Vaonis Stellina"
        if "origin" in hay and ("celestron" in hay or "finalstackedmaster" in hay or "imx178" in hay):
            return "Celestron Origin"
        if any(k in hay for k in ("unistellar", "evscope", "equinox", "odyssey")):
            if "odyssey" in hay:
                return "Unistellar Odyssey Pro" if "pro" in hay else "Unistellar Odyssey"
            if "equinox" in hay:
                return "Unistellar eQuinox 2" if "2" in hay else "Unistellar eQuinox"
            return "Unistellar eVscope 2" if "2" in hay else "Unistellar eVscope"
        if tele:
            return tele
        if "asiair" in hay or sw.lower().startswith("asiair"):
            return f"ASIAIR ({inst})" if inst else "ZWO ASIAIR"
        if "n.i.n.a" in hay or "nina" in hay:
            return f"N.I.N.A. ({inst})" if inst else "N.I.N.A."
        if inst:
            return inst
        return "FITS Rig"

    @staticmethod
    def _parse_ra_dec_header(hdr):
        """Parse RA/DEC degrees cleanly from numeric or HMS/DMS FITS keywords."""
        ra_val = hdr.get("RA") if hdr.get("RA") is not None else hdr.get("CRVAL1")
        dec_val = hdr.get("DEC") if hdr.get("DEC") is not None else hdr.get("CRVAL2")
        if ra_val is not None and dec_val is not None:
            try:
                ra_f, dec_f = float(ra_val), float(dec_val)
                if ra_f != 0.0 or dec_f != 0.0:
                    return ra_f, dec_f
            except Exception:
                pass
        obj_ra = str(hdr.get("OBJCTRA") or "").strip()
        obj_dec = str(hdr.get("OBJCTDEC") or "").strip()
        if obj_ra and obj_dec:
            try:
                rp = [float(x) for x in re.split(r"[:\s]+", obj_ra) if x]
                dp = [float(x) for x in re.split(r"[:\s]+", obj_dec) if x]
                if len(rp) >= 2 and len(dp) >= 2:
                    ra_deg = (rp[0] + rp[1] / 60.0 + (rp[2] if len(rp) > 2 else 0.0) / 3600.0) * 15.0
                    sign = -1.0 if obj_dec.startswith("-") else 1.0
                    dec_deg = sign * (abs(dp[0]) + dp[1] / 60.0 + (dp[2] if len(dp) > 2 else 0.0) / 3600.0)
                    return ra_deg, dec_deg
            except Exception:
                pass
        return None, None

    def _enrich_remote_obs(self, obs):
        center = obs.get("center") or {}
        ra_deg = center.get("ra_deg")
        dec_deg = center.get("dec_deg")
        if ra_deg == 0 and dec_deg == 0 and (center.get("hms") in (None, "", "-")):
            ra_deg, dec_deg = None, None
        raw_obj = obs.get("raw_object") or obs.get("title") or ""
        dt = parse_any_datetime(obs.get("date_obs") or obs.get("filename"))
        obs_night = compute_observing_night(dt) if dt else ""

        resolved = self.gazetteer.resolve(raw_obj, ra_deg, dec_deg)
        if not resolved.get("matched_entry"):
            fname_stem = Path(obs.get("filename", "")).stem
            if fname_stem:
                fallback_res = self.gazetteer.resolve(fname_stem, ra_deg, dec_deg)
                if fallback_res.get("matched_entry"):
                    resolved = fallback_res
        feature_ids = set()
        if resolved["canonical_id"] != "unknown":
            feature_ids.add(resolved["canonical_id"])
        for feat in obs.get("features") or []:
            fid = feat.get("id")
            if fid:
                feature_ids.add(fid)

        obs_copy = dict(obs)
        obs_copy["_dt"] = dt
        obs_copy["_night"] = obs_night
        obs_copy["_ra_deg"] = ra_deg
        obs_copy["_dec_deg"] = dec_deg
        obs_copy["_resolved"] = resolved
        obs_copy["_feature_ids"] = feature_ids
        obs_copy["_norm_filename"] = normalize_token(Path(obs.get("filename", "")).stem)
        obs_copy["_matched_local_folders"] = []
        obs_copy["_matched_edited_files"] = []
        obs_copy["star_count"] = int(obs.get("star_count") or 0)
        obs_copy["starred_by_me"] = bool(obs.get("starred_by_me"))
        return obs_copy

    def fetch_website_catalog(self, website_url="https://nebulocity.space", username=None, auth_cookie=None):
        """
        Fetch website catalog for the authenticated user ONLY.
        If no user is logged in, returns an empty list so other users' photos are never mixed in.
        """
        if not username or not str(username).strip():
            return []

        clean_user = str(username).strip()
        url = website_url.rstrip("/") + "/api/catalog.php?uploader=" + urllib.parse.quote(clean_user)
        req_headers = {"User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"}
        if auth_cookie:
            req_headers["Cookie"] = auth_cookie
        req = urllib.request.Request(
            url,
            headers=req_headers
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        if isinstance(raw, dict):
            obs_list = raw.get("observations", [])
        elif isinstance(raw, list):
            obs_list = raw
        else:
            obs_list = []

        enriched = []
        for obs in obs_list:
            uploaded_by = str(obs.get("uploaded_by") or "").strip()
            if uploaded_by.lower() != clean_user.lower():
                continue
            enriched.append(self._enrich_remote_obs(obs))

        return enriched

    def fetch_community_catalog(self, website_url="https://nebulocity.space", auth_cookie=None):
        """
        Fetch the public community catalog from nebulocity.space so the Sky Planner
        and Community Web Catalog can show both user captures and community-wide observations.
        """
        url = website_url.rstrip("/") + "/api/catalog.php"
        req_headers = {"User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"}
        if auth_cookie:
            req_headers["Cookie"] = auth_cookie
        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        if isinstance(raw, dict):
            obs_list = raw.get("observations", [])
        elif isinstance(raw, list):
            obs_list = raw
        else:
            obs_list = []

        return [self._enrich_remote_obs(obs) for obs in obs_list]

    def scan_edited_folders(self, settings):
        """
        Scan the Edited Photos folders (e.g. D:\\Astro\\Wizard) for:
          1. Intermediate AstroStacker stacks (*_wizardstack_*.fits)
          2. Final AstroWizard edited photos (*.fits, *.fit, *.png, *.jpg)
        Returns (edited_items, wizard_stacks)
        """
        edited_folders = settings.get("edited_folders", [])
        ignore_dirs = set(d.lower() for d in settings.get("ignore_dirs", DEFAULT_IGNORE_DIRS))

        edited_items = []
        wizard_stacks = []

        for base_folder in edited_folders:
            if not os.path.isdir(base_folder):
                continue

            for root, dirs, files in os.walk(base_folder):
                dirs[:] = [
                    d for d in sorted(dirs)
                    if d.lower() not in ignore_dirs
                    and not d.startswith(".")
                    and not d.startswith("RESTACKED_")
                    and not d.startswith("DWARF_RAW_")
                    and not d.lower().startswith(("stackingwizard_cache", "drizzle_cache"))
                ]

                rel_dir = os.path.relpath(root, base_folder)
                target_folder_hint = "" if rel_dir == "." else rel_dir.split(os.sep)[0]

                # First collect companion preview images (.png / .jpg) in this directory
                dir_files_map = {f.lower(): os.path.join(root, f) for f in files}
                sketch_png = None
                for fl, fp in dir_files_map.items():
                    if "sketch_1to4" in fl and fl.endswith(".png"):
                        sketch_png = fp
                        break

                for fname in sorted(files):
                    fl = fname.lower()
                    fpath = os.path.abspath(os.path.join(root, fname))

                    # Skip exe, txt, ini, json, or raw sub-exposures
                    if not fl.endswith((".fits", ".fit", ".png", ".jpg", ".jpeg", ".tif", ".tiff")):
                        continue
                    if fl.startswith(("failed_", "img_reference", "img_stacked", "starless_", "starmask_", "stars_", "r_")):
                        continue
                    if "sketch_1to4" in fl or "_labelled" in fl:
                        continue
                    # Skip raw DWARF sub-exposures copied into a target folder (e.g. 'HD 237018_15s60_Duo-Band_20260924-011636520_26C.fits')
                    if re.search(r"_\d+s\d+_.*_\d{8}-\d{9}_", fname):
                        continue
                    # Skip raw DWARF stacked-16 masters sitting inside Wizard folder (treat as stack inputs)
                    if fl.startswith("stacked-16_"):
                        continue

                    # Check if this is an intermediate StackingWizard output (*_wizardstack_*f.fits)
                    if "wizardstack" in fl and fl.endswith((".fits", ".fit")):
                        ws_info = self._parse_edited_or_stack_file(fpath, target_folder_hint, sketch_png, is_wizardstack=True)
                        if ws_info:
                            wizard_stacks.append(ws_info)
                        continue

                    # If it's a .png/.jpg companion of a .fits file with the same stem in the same folder, attach it as preview rather than duplicate item
                    stem_low = Path(fname).stem.lower()
                    if fl.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff")):
                        if (stem_low + ".fits") in dir_files_map or (stem_low + ".fit") in dir_files_map:
                            continue

                    # Look for a matching image preview for this edited FITS
                    preview_img = None
                    if fl.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff")):
                        preview_img = fpath
                    else:
                        for ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
                            if (stem_low + ext) in dir_files_map:
                                preview_img = dir_files_map[stem_low + ext]
                                break
                        if not preview_img and sketch_png:
                            preview_img = sketch_png

                    item = self._parse_edited_or_stack_file(fpath, target_folder_hint, preview_img, is_wizardstack=False)
                    if item:
                        # Check if there is a wizardstack in the same folder (newest first)
                        folder_wstacks = sorted(
                            [
                                os.path.join(root, f) for f in files
                                if "wizardstack" in f.lower() and f.lower().endswith((".fits", ".fit"))
                            ],
                            key=lambda p: os.path.getmtime(p) if os.path.isfile(p) else 0.0,
                            reverse=True,
                        )
                        item["source_wizardstack"] = folder_wstacks[0] if folder_wstacks else None
                        edited_items.append(item)

        edited_items.sort(key=lambda x: (x.get("date_iso") or "", x.get("filename") or ""), reverse=True)
        wizard_stacks.sort(
            key=lambda x: (
                x.get("date_iso") or "",
                os.path.getmtime(x["file_path"]) if os.path.isfile(x["file_path"]) else 0.0,
            ),
            reverse=True,
        )
        return edited_items, wizard_stacks

    def _parse_edited_or_stack_file(self, fpath, target_folder_hint, preview_img, is_wizardstack=False):
        fname = os.path.basename(fpath)
        stem = Path(fpath).stem
        ra_deg, dec_deg = None, None
        dt = None
        integration_seconds = 0.0
        stackcnt = 0
        ir_filter = "Edited"

        subfolder_name = target_folder_hint or os.path.basename(os.path.dirname(fpath))
        clean_folder_target = re.sub(r"\s*-\s*(?:Combined(?:\s*\([^)]*\))?|\d{4}-\d{2}-\d{2}(?:_to_\d{4}-\d{2}-\d{2})?|Unknown_Date).*$", "", subfolder_name, flags=re.IGNORECASE).strip()
        raw_target = clean_folder_target or subfolder_name or stem

        # Detect combined status & session capture dates from folder name / filename
        comb_hay = f"{subfolder_name} {fname}"
        is_combined = bool(re.search(r"\bcombined\b|_combined_", comb_hay, re.IGNORECASE))
        m_cnt = re.search(r"(\d+)\s*sessions?", comb_hay, re.IGNORECASE)
        combined_count = int(m_cnt.group(1)) if m_cnt else 0

        folder_date = ""
        folder_date_start = ""
        folder_date_end = ""
        m_range = re.search(r"(\d{4}-\d{2}-\d{2})_to_(\d{4}-\d{2}-\d{2})", comb_hay)
        if m_range:
            folder_date_start = m_range.group(1)
            folder_date_end = m_range.group(2)
            folder_date = folder_date_start
            is_combined = True
        else:
            m_single_d = re.search(r"(\d{4}-\d{2}-\d{2})", subfolder_name)
            if m_single_d:
                folder_date = m_single_d.group(1)
                folder_date_start = folder_date
                folder_date_end = folder_date

        # Check local receipts or shotsInfo.json in the folder if present for multi-night / combined hints
        if not is_combined:
            folder_dir = os.path.dirname(fpath)
            if os.path.isfile(os.path.join(folder_dir, "shotsInfo.json")):
                try:
                    with open(os.path.join(folder_dir, "shotsInfo.json"), "r", encoding="utf-8") as sf:
                        si = json.load(sf)
                        if si.get("is_combined"):
                            is_combined = True
                            combined_count = len(si.get("constituent_sessions") or [])
                except Exception:
                    pass

        combined_label = f"Combined ({combined_count} Sessions)" if (is_combined and combined_count > 0) else ("Combined Session" if is_combined else "")

        if fpath.lower().endswith((".fits", ".fit", ".fts")):
            try:
                hdr = read_fits_headers_dict(fpath)
                if hdr.get("OBJECT"):
                    raw_target = str(hdr.get("OBJECT")).strip()
                date_obs = hdr.get("DATE-OBS") or hdr.get("DATE")
                dt = parse_any_datetime(date_obs)
                ra_val = hdr.get("RA") or hdr.get("CRVAL1")
                dec_val = hdr.get("DEC") or hdr.get("CRVAL2")
                if ra_val is not None and dec_val is not None:
                    ra_f, dec_f = float(ra_val), float(dec_val)
                    if ra_f != 0.0 or dec_f != 0.0:
                        ra_deg, dec_deg = ra_f, dec_f
                livetime = hdr.get("LIVETIME") or hdr.get("EXPTIME") or 0.0
                integration_seconds = float(livetime)
                stackcnt = int(hdr.get("STACKCNT") or 0)
                if hdr.get("FILTER"):
                    ir_filter = str(hdr.get("FILTER")).strip()
            except Exception:
                pass

        # Parse frame count from *_wizardstack_646f.fits if present
        m_frames = re.search(r"wizardstack_(\d+)f", fname, re.IGNORECASE)
        if m_frames and stackcnt == 0:
            stackcnt = int(m_frames.group(1))

        if not dt:
            dt = parse_any_datetime(fname)
        if not dt and folder_date:
            dt = parse_any_datetime(folder_date)
        if not dt:
            try:
                dt = datetime.fromtimestamp(os.path.getmtime(fpath))
            except Exception:
                dt = None

        # Resolve target via clean folder hint if raw_target is generic
        resolved = self.gazetteer.resolve(raw_target, ra_deg, dec_deg)
        if resolved["canonical_id"] == "unknown" and clean_folder_target:
            resolved = self.gazetteer.resolve(clean_folder_target, ra_deg, dec_deg)

        obs_night = folder_date if (folder_date and not is_combined) else (compute_observing_night(dt) if dt else "")
        if folder_date_start and folder_date_end and folder_date_end != folder_date_start:
            session_date_label = f"{folder_date_start} → {folder_date_end}"
        elif folder_date:
            session_date_label = folder_date
        else:
            session_date_label = obs_night or (dt.strftime("%Y-%m-%d") if dt else "Unknown Date")

        date_iso = dt.strftime("%Y-%m-%d %H:%M") if dt else session_date_label

        return {
            "edited_key": os.path.normcase(fpath),
            "file_path": fpath,
            "folder_path": os.path.dirname(fpath),
            "target_subfolder": subfolder_name,
            "filename": fname,
            "norm_stem": normalize_token(stem),
            "is_wizardstack": is_wizardstack,
            "is_combined": is_combined,
            "combined_count": combined_count,
            "combined_label": combined_label,
            "folder_date": folder_date,
            "folder_date_start": folder_date_start,
            "folder_date_end": folder_date_end,
            "session_date_label": session_date_label,
            "dt": dt,
            "date_iso": date_iso,
            "obs_night": obs_night,
            "raw_target": raw_target,
            "canonical_id": resolved["canonical_id"],
            "display_name": resolved["display_name"],
            "catalog_code": resolved["catalog_code"],
            "constellation": resolved["constellation"],
            "object_type": resolved["object_type"],
            "ra_deg": ra_deg,
            "dec_deg": dec_deg,
            "filter": ir_filter,
            "shots_stacked": stackcnt,
            "integration_seconds": integration_seconds,
            "integration_formatted": format_duration(integration_seconds),
            "preview_path": preview_img,
        }

    def scan_local_folders(self, settings):
        scan_folders = settings.get("scan_folders", [])
        ignore_dirs = set(d.lower() for d in settings.get("ignore_dirs", DEFAULT_IGNORE_DIRS))
        include_restacked = settings.get("include_restacked_subfolder", True)
        include_standalone = settings.get("include_standalone_fits", False)
        edited_folder_norms = {
            os.path.normcase(os.path.abspath(p))
            for p in (settings.get("edited_folders") or [])
            if p
        }

        discovered_dirs = set()
        sessions = []

        for root_folder in scan_folders:
            if not os.path.isdir(root_folder):
                continue

            if os.path.isfile(os.path.join(root_folder, "shotsInfo.json")):
                norm_root = os.path.normcase(os.path.abspath(root_folder))
                if norm_root not in discovered_dirs and norm_root not in edited_folder_norms:
                    is_rest = os.path.basename(root_folder).startswith("RESTACKED_")
                    s = self._parse_dwarf_session_dir(root_folder, is_restacked=is_rest)
                    if s:
                        sessions.append(s)
                        discovered_dirs.add(norm_root)

            try:
                entries = sorted(os.scandir(root_folder), key=lambda e: e.name)
            except Exception:
                continue

            for entry in entries:
                if entry.is_dir():
                    name_low = entry.name.lower()
                    if name_low in ignore_dirs:
                        continue

                    full_path = os.path.abspath(entry.path)
                    norm_path = os.path.normcase(full_path)

                    if name_low in ("combined", "combined_sessions"):
                        try:
                            for sub in sorted(os.scandir(full_path), key=lambda e: e.name):
                                if sub.is_dir():
                                    sub_abs = os.path.abspath(sub.path)
                                    sub_norm = os.path.normcase(sub_abs)
                                    if sub_norm not in discovered_dirs:
                                        s = self._parse_dwarf_session_dir(sub_abs, is_combined=True)
                                        if s:
                                            sessions.append(s)
                                            discovered_dirs.add(sub_norm)
                        except Exception:
                            pass
                        continue

                    if name_low == "restacked":
                        if include_restacked:
                            try:
                                for sub in sorted(os.scandir(full_path), key=lambda e: e.name):
                                    if sub.is_dir():
                                        sub_abs = os.path.abspath(sub.path)
                                        sub_norm = os.path.normcase(sub_abs)
                                        if sub_norm not in discovered_dirs:
                                            s = self._parse_dwarf_session_dir(sub_abs, is_restacked=True)
                                            if s:
                                                sessions.append(s)
                                                discovered_dirs.add(sub_norm)
                            except Exception:
                                pass
                        continue

                    if norm_path in discovered_dirs or norm_path in edited_folder_norms or name_low in _CAL_DIR_NAMES:
                        continue

                    is_comb = (
                        entry.name.startswith(("DWARF_COMBINED_", "COMBINED_"))
                        or "_COMBINED_" in entry.name
                    )
                    if (
                        entry.name.startswith("DWARF_RAW_")
                        or entry.name.startswith("RESTACKED_")
                        or is_comb
                        or os.path.isfile(os.path.join(full_path, "shotsInfo.json"))
                    ):
                        is_rest = entry.name.startswith("RESTACKED_")
                        s = self._parse_dwarf_session_dir(full_path, is_restacked=is_rest, is_combined=is_comb)
                        if s:
                            sessions.append(s)
                            discovered_dirs.add(norm_path)
                    else:
                        s = self._parse_generic_session_dir(full_path, is_combined=is_comb)
                        if s:
                            sessions.append(s)
                            discovered_dirs.add(norm_path)
                        else:
                            # Support nested telescope folders (e.g. Seestar MyWorks/<Target>/<Target>_sub, ASIAIR/N.I.N.A. Target/Date)
                            found_nested = False
                            try:
                                for sub in sorted(os.scandir(full_path), key=lambda e: e.name):
                                    if not sub.is_dir():
                                        continue
                                    sub_low = sub.name.lower()
                                    if sub_low in ignore_dirs or sub_low in _CAL_DIR_NAMES:
                                        continue
                                    sub_abs = os.path.abspath(sub.path)
                                    sub_norm = os.path.normcase(sub_abs)
                                    if sub_norm in discovered_dirs or sub_norm in edited_folder_norms:
                                        continue
                                    sub_comb = sub.name.startswith(("DWARF_COMBINED_", "COMBINED_")) or "_COMBINED_" in sub.name
                                    if (
                                        sub.name.startswith("DWARF_RAW_")
                                        or sub.name.startswith("RESTACKED_")
                                        or sub_comb
                                        or os.path.isfile(os.path.join(sub_abs, "shotsInfo.json"))
                                    ):
                                        sub_s = self._parse_dwarf_session_dir(
                                            sub_abs,
                                            is_restacked=sub.name.startswith("RESTACKED_"),
                                            is_combined=sub_comb,
                                        )
                                    else:
                                        sub_s = self._parse_generic_session_dir(sub_abs, is_combined=sub_comb)
                                    if sub_s:
                                        sessions.append(sub_s)
                                        discovered_dirs.add(sub_norm)
                                        found_nested = True
                            except Exception:
                                pass
                            if not found_nested and include_standalone:
                                for sub_s in self._scan_processed_subfolder(full_path):
                                    sessions.append(sub_s)

                elif entry.is_file() and include_standalone:
                    if entry.name.lower().endswith((".fits", ".fit")):
                        s = self._parse_standalone_fits(entry.path)
                        if s:
                            sessions.append(s)

        raw_sessions = [s for s in sessions if not s["is_restacked"] and not s.get("is_combined")]
        for rs in sessions:
            rs["has_raw_counterpart"] = False
            if rs["is_restacked"]:
                for raw_s in raw_sessions:
                    if raw_s["canonical_id"] == rs["canonical_id"] and (
                        raw_s["obs_night"] == rs["obs_night"]
                        or (
                            raw_s["dt"] and rs["dt"]
                            and abs((raw_s["dt"] - rs["dt"]).total_seconds()) <= 36 * 3600
                        )
                        or (
                            rs["shots_taken"] > 0
                            and abs(raw_s["shots_taken"] - rs["shots_taken"]) <= 5
                        )
                        or (
                            rs["shots_stacked"] > 0
                            and abs(raw_s["shots_stacked"] - rs["shots_stacked"]) <= 5
                        )
                    ):
                        rs["has_raw_counterpart"] = True
                        raw_s["restacked_folder"] = rs["folder_path"]
                        if raw_s["dt"] and rs["dt"] and abs((raw_s["dt"] - rs["dt"]).total_seconds()) > 36 * 3600:
                            rs["obs_night"] = raw_s["obs_night"]
                        break

        # Cross-link single sessions to their combined counterparts
        combined_reg = settings.get("combined_sessions", {})
        comb_sessions = [s for s in sessions if s.get("is_combined")]
        for cs in comb_sessions:
            cs_key_norm = os.path.normcase(os.path.abspath(cs["session_key"]))
            meta = combined_reg.get(cs_key_norm, {})
            if not cs.get("constituent_sessions") and meta.get("sessions"):
                cs["constituent_sessions"] = meta["sessions"]
                cs["constituent_count"] = len(meta["sessions"])
                if cs["session_kind"] == "Combined Session":
                    cs["session_kind"] = f"Combined ({len(meta['sessions'])} Sessions)"

            cs_constituents = cs.get("constituent_sessions") or []
            cs_const_keys = {
                os.path.normcase(os.path.abspath(c.get("session_key") or c.get("folder_path") or ""))
                for c in cs_constituents
                if (c.get("session_key") or c.get("folder_path"))
            }
            cs_const_names = {c.get("folder_name") for c in cs_constituents if c.get("folder_name")}

            for s in sessions:
                if not s.get("is_combined"):
                    norm_k = os.path.normcase(os.path.abspath(s["session_key"]))
                    if norm_k in cs_const_keys or s["folder_name"] in cs_const_names:
                        s["part_of_combined"] = True
                        if cs["session_key"] not in s.get("combined_keys", []):
                            s.setdefault("combined_keys", []).append(cs["session_key"])
                        if cs["folder_name"] not in s.get("combined_names", []):
                            s.setdefault("combined_names", []).append(cs["folder_name"])

        sessions.sort(key=lambda x: (x.get("date_iso") or "", x.get("folder_name") or ""), reverse=True)
        return sessions

    def _parse_dwarf_session_dir(self, folder_path, is_restacked=False, is_combined=False):
        folder_name = os.path.basename(folder_path)
        shots_json_path = os.path.join(folder_path, "shotsInfo.json")
        shots_info = {}
        if os.path.isfile(shots_json_path):
            try:
                with open(shots_json_path, "r", encoding="utf-8") as f:
                    shots_info = json.load(f)
            except Exception:
                shots_info = {}

        parent_dir_low = os.path.basename(os.path.dirname(folder_path)).lower()
        if not is_combined:
            if (
                parent_dir_low in ("combined", "combined_sessions")
                or folder_name.startswith(("DWARF_COMBINED_", "COMBINED_"))
                or "_COMBINED_" in folder_name
                or shots_info.get("is_combined")
            ):
                is_combined = True

        constituent_sessions = shots_info.get("constituent_sessions") or []
        constituent_count = len(constituent_sessions)

        master_fits = None
        master_png = None
        thumb_path = None
        sub_fits_count = 0
        failed_fits_count = 0

        try:
            for fname in os.listdir(folder_path):
                fl = fname.lower()
                fpath = os.path.join(folder_path, fname)
                if "wizardstack" in fl and fl.endswith((".fits", ".fit")):
                    # Stacked/edited files belong exclusively in edited_folders, never raw input folders
                    continue
                elif fl.startswith("stacked") and fl.endswith((".fits", ".fit")):
                    master_fits = fpath
                elif fl.startswith("stacked-16") and fl.endswith(".png"):
                    master_png = fpath
                elif fl == "stacked.jpg":
                    thumb_path = fpath
                elif fl == "stacked_thumbnail.jpg" and not thumb_path:
                    thumb_path = fpath
                elif fl.endswith((".fits", ".fit")):
                    if fl.startswith("failed_"):
                        failed_fits_count += 1
                    else:
                        sub_fits_count += 1
        except Exception:
            pass

        if not thumb_path and master_png:
            thumb_path = master_png

        raw_target = shots_info.get("target")
        if not raw_target:
            m = re.match(r"(?:RESTACKED_)?(?:DWARF_RAW_|DWARF_COMBINED_|COMBINED_)?(?:TELE|WIDE)_(.+?)_(?:EXP_|Astro|Duo-Band|VIS|\d{8}|\d+Sessions|\d+subs)", folder_name)
            raw_target = m.group(1) if m else "Unknown"
        if raw_target.startswith("MOSAIC_"):
            raw_target = raw_target.replace("MOSAIC_", "", 1)

        exp_sec = parse_exp_value(shots_info.get("exp"))
        gain = shots_info.get("gain", "—")
        ir_filter = shots_info.get("ir") or ("Wide" if "WIDE" in folder_name else "Astro")
        shots_stacked = int(shots_info.get("shotsStacked") or 0)
        shots_taken = int(
            shots_info.get("shotsTaken")
            or shots_info.get("shotsToStack")
            or sub_fits_count
            or shots_stacked
        )
        shots_to_take = int(shots_info.get("shotsToTake") or shots_info.get("shotsToStack") or 0)

        ra_val = shots_info.get("RA")
        dec_val = shots_info.get("DEC")
        ra_deg = None
        dec_deg = None
        if ra_val is not None and dec_val is not None:
            try:
                ra_f = float(ra_val)
                dec_f = float(dec_val)
                if ra_f != 0.0 or dec_f != 0.0:
                    ra_deg = ra_f * 15.0 if ra_f <= 24.0 else ra_f
                    dec_deg = dec_f
            except Exception:
                pass

        dt = parse_any_datetime(folder_name)
        integration_seconds = shots_stacked * exp_sec

        if (is_restacked or exp_sec <= 0) and master_fits and HAS_ASTROPY:
            try:
                hdr = fits.getheader(master_fits, 0)
                hdr_date = parse_any_datetime(hdr.get("DATE-OBS"))
                if hdr_date:
                    dt = hdr_date
                hdr_exp = float(hdr.get("LIVETIME") or hdr.get("EXPTIME") or 0.0)
                if hdr_exp > 0:
                    integration_seconds = hdr_exp
                    if shots_stacked > 0 and exp_sec <= 0:
                        exp_sec = round(hdr_exp / shots_stacked, 2)
            except Exception:
                pass

        if not dt and master_fits:
            dt = parse_any_datetime(os.path.basename(master_fits))
        if not dt:
            try:
                dt = datetime.fromtimestamp(os.path.getmtime(folder_path))
            except Exception:
                dt = None

        date_iso = dt.strftime("%Y-%m-%d %H:%M") if dt else "Unknown Date"
        obs_night = compute_observing_night(dt) if dt else ""

        if is_combined:
            if constituent_sessions:
                dates = [cs.get("date_iso", "")[:10] for cs in constituent_sessions if cs.get("date_iso")]
                if dates:
                    min_d = min(dates)
                    max_d = max(dates)
                    date_iso = f"{min_d} → {max_d}" if min_d != max_d else min_d
                    obs_night = f"Multi-Night ({min_d} to {max_d})" if min_d != max_d else f"Multi-Session ({min_d})"
            if not obs_night:
                obs_night = "Multi-Night"

        resolved = self.gazetteer.resolve(raw_target, ra_deg, dec_deg)
        camera_type = "WIDE" if "WIDE" in folder_name else "TELE"
        telescope_label = shots_info.get("telescope") or self._detect_telescope_label(
            hdr=None, folder_path=folder_path, shots_info=shots_info
        )
        if is_combined:
            session_kind = f"Combined ({constituent_count} Sessions)" if constituent_count > 0 else "Combined Session"
        elif is_restacked:
            session_kind = "Restacked"
        else:
            session_kind = f"DWARF {camera_type}"
        master_stem_norm = normalize_token(Path(master_fits).stem) if master_fits else ""

        return {
            "session_key": os.path.normcase(os.path.abspath(folder_path)),
            "folder_path": os.path.abspath(folder_path),
            "folder_name": folder_name,
            "session_kind": session_kind,
            "telescope": telescope_label,
            "instrument": str(shots_info.get("instrument") or ""),
            "focal_length": str(shots_info.get("focal_length") or ("45" if camera_type == "WIDE" else "150")),
            "is_restacked": is_restacked,
            "is_combined": is_combined,
            "constituent_sessions": constituent_sessions,
            "constituent_count": constituent_count,
            "part_of_combined": False,
            "combined_keys": [],
            "combined_names": [],
            "restacked_folder": None,
            "has_raw_counterpart": False,
            "camera_type": camera_type,
            "dt": dt,
            "date_iso": date_iso,
            "obs_night": obs_night,
            "raw_target": raw_target or "Unknown",
            "canonical_id": resolved["canonical_id"],
            "display_name": resolved["display_name"],
            "catalog_code": resolved["catalog_code"],
            "constellation": resolved["constellation"],
            "object_type": resolved["object_type"],
            "ra_deg": ra_deg,
            "dec_deg": dec_deg,
            "exp_sec": exp_sec,
            "exp_str": str(shots_info.get("exp") or (int(exp_sec) if float(exp_sec).is_integer() else exp_sec)),
            "gain": gain,
            "filter": ir_filter,
            "shots_stacked": shots_stacked,
            "shots_taken": shots_taken,
            "shots_to_take": shots_to_take,
            "sub_fits_on_disk": sub_fits_count,
            "failed_fits_on_disk": failed_fits_count,
            "integration_seconds": integration_seconds,
            "integration_formatted": format_duration(integration_seconds),
            "master_fits": master_fits,
            "master_png": master_png,
            "thumb_path": thumb_path,
            "local_wizardstack": None,
            "linked_wizardstacks": [],
            "linked_edited_files": [],
            "master_stem_norm": master_stem_norm,
            "min_temp": shots_info.get("minTemp"),
            "max_temp": shots_info.get("maxTemp"),
        }

    def _parse_generic_session_dir(self, folder_path, is_combined=False):
        """
        Parse any non-DWARF telescope session folder (Seestar S50/S30, Vaonis Vespera/Stellina,
        Celestron Origin, Unistellar eVscope/Odyssey, ZWO ASIAIR, N.I.N.A., Siril, or generic FITS rigs).
        """
        folder_name = os.path.basename(folder_path)
        if folder_name.lower() in _CAL_DIR_NAMES or folder_name.startswith("."):
            return None

        fits_exts = (".fits", ".fit", ".fts")
        sub_fits = []
        master_fits = None
        thumb_path = None
        master_png = None

        def _collect_from_dir(dir_path, depth=0):
            nonlocal master_fits, thumb_path, master_png
            try:
                entries = sorted(os.scandir(dir_path), key=lambda e: e.name)
            except Exception:
                return
            for ent in entries:
                if ent.is_file():
                    fl = ent.name.lower()
                    if "wizardstack" in fl and fl.endswith(fits_exts):
                        continue
                    if fl.endswith(fits_exts):
                        if fl.startswith(("masterbias", "masterdark", "masterflat", "bias_", "dark_", "flat_")):
                            continue
                        if fl.startswith(("stacked", "finalstackedmaster", "masterlight", "result_")) or fl == "result.fits":
                            if not master_fits or fl.startswith("stacked"):
                                master_fits = ent.path
                        elif not fl.startswith("failed_"):
                            sub_fits.append(ent.path)
                    elif depth == 0 and fl.endswith((".jpg", ".jpeg", ".png")):
                        if fl.startswith(("stacked", "finalstackedmaster")) or not thumb_path:
                            thumb_path = ent.path
                            if fl.endswith(".png") and not master_png:
                                master_png = ent.path
                elif ent.is_dir() and depth == 0:
                    dl = ent.name.lower()
                    if dl in _LIGHT_SUBDIR_NAMES or dl.endswith("_sub"):
                        _collect_from_dir(ent.path, depth=1)

        _collect_from_dir(folder_path, depth=0)

        if not sub_fits and not master_fits:
            return None

        sample_fits = sub_fits[0] if sub_fits else master_fits
        hdr = read_fits_headers_dict(sample_fits) if sample_fits else {}
        if master_fits and master_fits != sample_fits and not hdr.get("OBJECT"):
            m_hdr = read_fits_headers_dict(master_fits)
            for k, v in m_hdr.items():
                hdr.setdefault(k, v)

        telescope_label = self._detect_telescope_label(hdr=hdr, folder_path=folder_path)
        exp_sec = parse_exp_value(hdr.get("EXPTIME") or hdr.get("EXPOSURE"))
        gain = hdr.get("GAIN")
        gain_display = str(int(round(float(gain)))) if isinstance(gain, (int, float)) else (str(gain).strip() if gain is not None else "—")
        ir_filter = str(hdr.get("FILTER") or "").strip() or "Broadband"

        ccd_temp = hdr.get("CCD-TEMP") if hdr.get("CCD-TEMP") is not None else hdr.get("TEMPERAT")
        temp_val = None
        if ccd_temp is not None:
            try:
                temp_val = float(ccd_temp)
            except Exception:
                temp_val = None

        ra_deg, dec_deg = self._parse_ra_dec_header(hdr)

        raw_target = str(hdr.get("OBJECT") or "").strip()
        if not raw_target or raw_target.lower() in ("unknown", "test", "none"):
            base_clean = folder_name
            if base_clean.lower() in _LIGHT_SUBDIR_NAMES:
                base_clean = os.path.basename(os.path.dirname(folder_path))
            base_clean = re.sub(r"_sub$", "", base_clean, flags=re.IGNORECASE)
            base_clean = re.sub(r"[_\-\s]*\d{4}-\d{2}-\d{2}.*$", "", base_clean).strip()
            raw_target = base_clean or folder_name

        dt = parse_any_datetime(hdr.get("DATE-OBS") or hdr.get("DATE"))
        if not dt:
            dt = parse_any_datetime(folder_name)
        if not dt and sample_fits:
            dt = parse_any_datetime(os.path.basename(sample_fits))
        if not dt:
            try:
                dt = datetime.fromtimestamp(os.path.getmtime(folder_path))
            except Exception:
                dt = None

        date_iso = dt.strftime("%Y-%m-%d %H:%M") if dt else "Unknown Date"
        obs_night = compute_observing_night(dt) if dt else ""

        sub_count = len(sub_fits)
        stackcnt = int(hdr.get("STACKCNT") or hdr.get("NCOMBINE") or 0)
        if stackcnt <= 0:
            stackcnt = sub_count if sub_count > 0 else (1 if master_fits else 0)
        shots_taken = sub_count if sub_count > 0 else stackcnt

        livetime = float(hdr.get("LIVETIME") or 0.0)
        if sub_count > 0 and exp_sec > 0:
            integration_seconds = sub_count * exp_sec
        elif livetime > 0:
            integration_seconds = livetime
            if exp_sec <= 0 and stackcnt > 0:
                exp_sec = round(livetime / stackcnt, 2)
        else:
            integration_seconds = stackcnt * exp_sec if exp_sec > 0 else 0.0

        resolved = self.gazetteer.resolve(raw_target, ra_deg, dec_deg)
        master_stem_norm = normalize_token(Path(master_fits).stem) if master_fits else ""
        focal_len = str(hdr.get("FOCALLEN") or "").strip()
        instrument = str(hdr.get("INSTRUME") or "").strip()

        return {
            "session_key": os.path.normcase(os.path.abspath(folder_path)),
            "folder_path": os.path.abspath(folder_path),
            "folder_name": folder_name,
            "session_kind": telescope_label,
            "telescope": telescope_label,
            "instrument": instrument,
            "focal_length": focal_len,
            "is_restacked": False,
            "is_combined": is_combined,
            "constituent_sessions": [],
            "constituent_count": 0,
            "part_of_combined": False,
            "combined_keys": [],
            "combined_names": [],
            "restacked_folder": None,
            "has_raw_counterpart": False,
            "camera_type": telescope_label,
            "dt": dt,
            "date_iso": date_iso,
            "obs_night": obs_night,
            "raw_target": raw_target or "Unknown",
            "canonical_id": resolved["canonical_id"],
            "display_name": resolved["display_name"],
            "catalog_code": resolved["catalog_code"],
            "constellation": resolved["constellation"],
            "object_type": resolved["object_type"],
            "ra_deg": ra_deg,
            "dec_deg": dec_deg,
            "exp_sec": exp_sec,
            "exp_str": str(int(exp_sec) if float(exp_sec).is_integer() and exp_sec > 0 else (exp_sec if exp_sec > 0 else "—")),
            "gain": gain_display,
            "filter": ir_filter,
            "shots_stacked": stackcnt,
            "shots_taken": shots_taken,
            "shots_to_take": shots_taken,
            "sub_fits_on_disk": sub_count,
            "failed_fits_on_disk": 0,
            "integration_seconds": integration_seconds,
            "integration_formatted": format_duration(integration_seconds),
            "master_fits": master_fits,
            "master_png": master_png,
            "thumb_path": thumb_path,
            "local_wizardstack": None,
            "linked_wizardstacks": [],
            "linked_edited_files": [],
            "master_stem_norm": master_stem_norm,
            "min_temp": temp_val,
            "max_temp": temp_val,
        }

    def _scan_processed_subfolder(self, folder_path):
        results = []
        try:
            for entry in os.scandir(folder_path):
                if entry.is_file() and entry.name.lower().endswith((".fits", ".fit")):
                    nl = entry.name.lower()
                    if nl.startswith(("stars_", "starless_", "r_", "pp_", "light_")):
                        continue
                    s = self._parse_standalone_fits(entry.path)
                    if s:
                        results.append(s)
        except Exception:
            pass
        return results

    def _parse_standalone_fits(self, fits_path):
        if not HAS_ASTROPY:
            return None
        try:
            hdr = fits.getheader(fits_path, 0)
        except Exception:
            return None

        fname = os.path.basename(fits_path)
        raw_target = hdr.get("OBJECT") or Path(fits_path).stem
        date_obs = hdr.get("DATE-OBS") or hdr.get("DATE")
        dt = parse_any_datetime(date_obs) or parse_any_datetime(fname)
        if not dt:
            try:
                dt = datetime.fromtimestamp(os.path.getmtime(fits_path))
            except Exception:
                dt = None

        ra_deg = hdr.get("RA") or hdr.get("CRVAL1")
        dec_deg = hdr.get("DEC") or hdr.get("CRVAL2")
        try:
            ra_deg = float(ra_deg) if ra_deg is not None else None
            dec_deg = float(dec_deg) if dec_deg is not None else None
            if ra_deg is not None and dec_deg is not None and abs(ra_deg) < 1e-6 and abs(dec_deg) < 1e-6:
                ra_deg, dec_deg = None, None
        except Exception:
            ra_deg, dec_deg = None, None

        livetime = hdr.get("LIVETIME") or hdr.get("EXPTIME") or 0
        try:
            integration_seconds = float(livetime)
        except Exception:
            integration_seconds = 0.0

        stackcnt = int(hdr.get("STACKCNT") or 1)
        ir_filter = hdr.get("FILTER") or "Processed"
        gain = hdr.get("GAIN") or "—"

        resolved = self.gazetteer.resolve(raw_target, ra_deg, dec_deg)

        return {
            "session_key": os.path.normcase(os.path.abspath(fits_path)),
            "folder_path": os.path.dirname(os.path.abspath(fits_path)),
            "folder_name": fname,
            "session_kind": "Processed FITS",
            "is_restacked": False,
            "is_combined": False,
            "constituent_sessions": [],
            "constituent_count": 0,
            "part_of_combined": False,
            "combined_keys": [],
            "combined_names": [],
            "restacked_folder": None,
            "has_raw_counterpart": False,
            "camera_type": "FITS",
            "dt": dt,
            "date_iso": dt.strftime("%Y-%m-%d %H:%M") if dt else "Unknown Date",
            "obs_night": compute_observing_night(dt) if dt else "",
            "raw_target": str(raw_target),
            "canonical_id": resolved["canonical_id"],
            "display_name": resolved["display_name"],
            "catalog_code": resolved["catalog_code"],
            "constellation": resolved["constellation"],
            "object_type": resolved["object_type"],
            "ra_deg": ra_deg,
            "dec_deg": dec_deg,
            "exp_sec": round(integration_seconds / max(stackcnt, 1), 2),
            "exp_str": f"{round(integration_seconds / max(stackcnt, 1), 1)}",
            "gain": gain,
            "filter": str(ir_filter),
            "shots_stacked": stackcnt,
            "shots_taken": stackcnt,
            "shots_to_take": stackcnt,
            "sub_fits_on_disk": 0,
            "failed_fits_on_disk": 0,
            "integration_seconds": integration_seconds,
            "integration_formatted": format_duration(integration_seconds),
            "master_fits": os.path.abspath(fits_path),
            "master_png": None,
            "thumb_path": None,
            "local_wizardstack": None,
            "linked_wizardstacks": [],
            "linked_edited_files": [],
            "master_stem_norm": normalize_token(Path(fits_path).stem),
            "min_temp": None,
            "max_temp": None,
        }

    def match_pipeline_and_website(self, local_sessions, edited_items, wizard_stacks, web_catalog, manual_status=None, session_names=None):
        """
        Cross-match:
          1. Edited Photos <-> Website Catalog
          2. Local Raw Sessions <-> Wizard Stacks & Edited Photos & Website Catalog
        """
        manual_status = manual_status or {}
        session_names = session_names or {}
        for w in web_catalog:
            w["_matched_local_folders"] = []
            w["_matched_edited_files"] = []

        # --- Step A: Match Edited Photos against Website Catalog ---
        for ed in edited_items:
            ed["matched_session_key"] = None
            e_stem = ed["norm_stem"]
            e_cid = ed["canonical_id"]
            e_ra = ed["ra_deg"]
            e_dec = ed["dec_deg"]
            e_night = ed["obs_night"]
            e_dt = ed["dt"]

            web_matches = []
            target_web = []

            for w in web_catalog:
                w_norm_fn = w["_norm_filename"]
                w_cid = w["_resolved"]["canonical_id"]
                w_feats = w["_feature_ids"]
                w_ra = w["_ra_deg"]
                w_dec = w["_dec_deg"]
                w_night = w["_night"]
                w_dt = w["_dt"]

                same_target = False
                if e_cid != "unknown" and (e_cid == w_cid or e_cid in w_feats):
                    same_target = True
                elif e_ra is not None and w_ra is not None and angular_distance_deg(e_ra, e_dec, w_ra, w_dec) <= 1.8:
                    same_target = True

                if same_target:
                    target_web.append(w)

                exact = False
                if e_stem and len(e_stem) >= 3 and (e_stem == w_norm_fn or e_stem in w_norm_fn or w_norm_fn in e_stem):
                    if same_target or len(e_stem) >= 6:
                        exact = True
                elif same_target:
                    if e_night and w_night:
                        if e_night == w_night:
                            exact = True
                    elif e_dt and w_dt and abs((e_dt - w_dt).total_seconds()) <= 14 * 3600:
                        exact = True

                if exact:
                    web_matches.append(w)
                    if ed["filename"] not in w["_matched_edited_files"]:
                        w["_matched_edited_files"].append(ed["filename"])

            ed["matched_web_items"] = web_matches
            ed["target_web_items"] = target_web
            if web_matches:
                ed["match_status"] = "UPLOADED_SESSION"
                ed["status_short"] = "Uploaded to Nebulocity"
            elif target_web:
                ed["match_status"] = "TARGET_ON_SITE"
                ed["status_short"] = "Target on Nebulocity"
            else:
                ed["match_status"] = "NOT_UPLOADED"
                ed["status_short"] = "Ready to Upload"

        def _session_matches_artifact(s, art):
            if s.get("is_edits_only_combined"):
                art_dir = os.path.normcase(os.path.abspath(art.get("folder_path") or ""))
                return bool(art_dir and art_dir == s["session_key"])

            cid = s["canonical_id"]
            s_ra = s["ra_deg"]
            s_dec = s["dec_deg"]

            same_target = False
            if cid != "unknown" and art.get("canonical_id") == cid:
                same_target = True
            elif s_ra is not None and art.get("ra_deg") is not None and angular_distance_deg(s_ra, s_dec, art["ra_deg"], art["dec_deg"]) <= 1.8:
                same_target = True
            if not same_target:
                return False

            s_comb = bool(s.get("is_combined"))
            a_comb = bool(art.get("is_combined"))
            if s_comb != a_comb:
                return False

            if s_comb:
                a_start = art.get("folder_date_start") or ""
                a_end = art.get("folder_date_end") or a_start
                consts = s.get("constituent_sessions") or []
                s_dates = sorted([
                    (cs.get("obs_night") or (cs.get("date_iso") or "")[:10])
                    for cs in consts
                    if (cs.get("obs_night") or (cs.get("date_iso") or "")[:10])
                ])
                if a_start and s_dates:
                    s_min, s_max = s_dates[0], s_dates[-1]
                    if a_start != s_min or (a_end and a_end != s_max):
                        return False
                a_cnt = art.get("combined_count") or 0
                s_cnt = s.get("constituent_count") or len(consts)
                if a_cnt > 0 and s_cnt > 0 and a_cnt != s_cnt:
                    return False
                return True

            # Single session: match by capture date / observing night
            s_night = (s.get("obs_night") or "").strip()
            s_date_pref = (s.get("date_iso") or "")[:10]
            a_fdate = art.get("folder_date") or ""
            if a_fdate:
                if s_night or s_date_pref:
                    return a_fdate in (s_night, s_date_pref)
                return True

            a_night = (art.get("obs_night") or "").strip()
            if s_night and a_night:
                return a_night == s_night
            if s.get("dt") and art.get("dt"):
                return abs((art["dt"] - s["dt"]).total_seconds()) <= 14 * 3600
            return False

        # --- Step A2: Synthesize first-class Combined Sessions for orphaned Edits Combined folders ---
        comb_artifacts_by_dir = {}
        for art in list(wizard_stacks or []) + list(edited_items or []):
            if not art.get("is_combined"):
                continue
            fdir = art.get("folder_path") or ""
            if not fdir:
                continue
            ndir = os.path.normcase(os.path.abspath(fdir))
            comb_artifacts_by_dir.setdefault(ndir, []).append(art)

        existing_comb_sessions = [s for s in local_sessions if s.get("is_combined")]
        single_sessions = [s for s in local_sessions if not s.get("is_combined") and not s.get("is_restacked")]
        added_comb = False
        for ndir, arts in comb_artifacts_by_dir.items():
            rep = arts[0]
            if any(_session_matches_artifact(cs, rep) for cs in existing_comb_sessions):
                continue

            d_start = rep.get("folder_date_start") or rep.get("folder_date") or ""
            d_end = rep.get("folder_date_end") or d_start
            comb_cnt = int(rep.get("combined_count") or 0)
            rep_cid = rep.get("canonical_id") or "unknown"
            rep_ra = rep.get("ra_deg")
            rep_dec = rep.get("dec_deg")

            same_tgt_singles = []
            for s in single_sessions:
                if rep_cid != "unknown" and s.get("canonical_id") == rep_cid:
                    same_tgt_singles.append(s)
                elif rep_ra is not None and s.get("ra_deg") is not None and angular_distance_deg(rep_ra, rep_dec, s["ra_deg"], s["dec_deg"]) <= 1.8:
                    same_tgt_singles.append(s)

            # Match constituent single-night sessions by folder date span
            def _s_night(sess):
                return (sess.get("obs_night") or (sess.get("date_iso") or "")[:10]).strip()

            endpoints = {d for d in (d_start, d_end) if d}
            matched_consts = [s for s in same_tgt_singles if endpoints and _s_night(s) in endpoints]
            if (comb_cnt > len(endpoints) or len(matched_consts) < comb_cnt) and d_start and d_end:
                seen_k = {s["session_key"] for s in matched_consts}
                for s in same_tgt_singles:
                    sn = _s_night(s)
                    if sn and d_start <= sn <= d_end and s["session_key"] not in seen_k:
                        matched_consts.append(s)
                        seen_k.add(s["session_key"])

            matched_consts.sort(key=lambda x: x.get("date_iso") or "", reverse=True)
            final_cnt = max(comb_cnt, len(matched_consts)) or 2

            folder_path = rep["folder_path"]
            folder_name = os.path.basename(folder_path)
            date_lbl = rep.get("session_date_label") or (f"{d_start} → {d_end}" if (d_start and d_end and d_start != d_end) else (d_start or "Combined"))

            const_meta = []
            for ms in matched_consts:
                ms["part_of_combined"] = True
                if ndir not in ms.get("combined_keys", []):
                    ms.setdefault("combined_keys", []).append(ndir)
                if folder_name not in ms.get("combined_names", []):
                    ms.setdefault("combined_names", []).append(folder_name)
                const_meta.append({
                    "session_key": ms["session_key"],
                    "folder_path": ms["folder_path"],
                    "folder_name": ms["folder_name"],
                    "date_iso": ms.get("date_iso"),
                    "obs_night": ms.get("obs_night"),
                    "shots_stacked": ms.get("shots_stacked"),
                    "shots_taken": ms.get("shots_taken"),
                    "integration_seconds": ms.get("integration_seconds"),
                    "integration_formatted": ms.get("integration_formatted"),
                })

            art_int = max((float(a.get("integration_seconds") or 0.0) for a in arts), default=0.0)
            const_int = sum(float(m.get("integration_seconds") or 0.0) for m in matched_consts)
            total_int = art_int if art_int > 0 else const_int
            art_stacked = max((int(a.get("shots_stacked") or 0) for a in arts), default=0)
            const_stacked = sum(int(m.get("shots_stacked") or 0) for m in matched_consts)
            const_taken = sum(int(m.get("shots_taken") or m.get("shots_stacked") or 0) for m in matched_consts)
            shots_stacked = art_stacked or const_stacked
            shots_taken = max(const_taken, shots_stacked)

            ref_s = matched_consts[0] if matched_consts else {}
            cid_fin = rep_cid if rep_cid != "unknown" else (ref_s.get("canonical_id") or "unknown")
            disp_fin = rep.get("display_name") if rep_cid != "unknown" else (ref_s.get("display_name") or rep.get("display_name") or folder_name)
            cat_fin = rep.get("catalog_code") if rep_cid != "unknown" else (ref_s.get("catalog_code") or "—")
            con_fin = rep.get("constellation") if rep_cid != "unknown" else (ref_s.get("constellation") or "—")
            obj_fin = rep.get("object_type") if rep_cid != "unknown" else (ref_s.get("object_type") or "Deep Sky")
            ra_fin = rep_ra if rep_ra is not None else ref_s.get("ra_deg")
            dec_fin = rep_dec if rep_dec is not None else ref_s.get("dec_deg")

            filt_fin = next((a.get("filter") for a in arts if a.get("filter") and a.get("filter") != "Edited"), None) or ref_s.get("filter") or "Combined"
            temps = [t for m in matched_consts for t in (m.get("min_temp"), m.get("max_temp")) if t is not None]
            thumb_fin = next((a.get("preview_path") for a in arts if a.get("preview_path")), None) or ref_s.get("thumb_path") or ""

            syn = {
                "session_key": ndir,
                "folder_name": folder_name,
                "folder_path": folder_path,
                "camera_type": ref_s.get("camera_type") or "TELE",
                "telescope": ref_s.get("telescope") or ref_s.get("session_kind") or "DWARF 3",
                "instrument": ref_s.get("instrument") or "DWARF 3",
                "focal_length": ref_s.get("focal_length"),
                "session_kind": f"Combined ({final_cnt} Sessions)",
                "raw_target": rep.get("raw_target") or ref_s.get("raw_target") or folder_name,
                "canonical_id": cid_fin,
                "display_name": disp_fin,
                "auto_display_name": disp_fin,
                "custom_name": "",
                "catalog_code": cat_fin,
                "constellation": con_fin,
                "object_type": obj_fin,
                "ra_deg": ra_fin,
                "dec_deg": dec_fin,
                "dt": rep.get("dt") or ref_s.get("dt"),
                "date_iso": date_lbl,
                "obs_night": date_lbl,
                "exp_sec": ref_s.get("exp_sec"),
                "exp_str": ref_s.get("exp_str") or "—",
                "gain": ref_s.get("gain") if ref_s.get("gain") is not None else "—",
                "filter": filt_fin,
                "min_temp": min(temps) if temps else None,
                "max_temp": max(temps) if temps else None,
                "shots_taken": shots_taken,
                "shots_stacked": shots_stacked,
                "shots_to_take": shots_taken,
                "sub_fits_on_disk": 0,
                "failed_fits_on_disk": 0,
                "integration_seconds": total_int,
                "integration_formatted": format_duration(total_int),
                "thumb_path": thumb_fin,
                "master_fits": "",
                "master_png": "",
                "master_stem_norm": "",
                "local_wizardstack": None,
                "is_restacked": False,
                "restacked_folder": None,
                "has_raw_counterpart": False,
                "is_combined": True,
                "is_edits_only_combined": True,
                "constituent_count": final_cnt,
                "constituent_sessions": const_meta,
                "part_of_combined": False,
                "combined_keys": [],
                "combined_names": [],
            }
            local_sessions.append(syn)
            added_comb = True

        if added_comb:
            local_sessions.sort(key=lambda x: (x.get("date_iso") or "", x.get("folder_name") or ""), reverse=True)

        # --- Step B: Link Raw Sessions to WizardStacks, Edited Photos, and Website Catalog ---
        for s in local_sessions:
            skey = s["session_key"]
            if "auto_display_name" not in s:
                s["auto_display_name"] = s["display_name"]
            custom_name = (session_names.get(skey) or "").strip() if isinstance(session_names, dict) else ""
            s["custom_name"] = custom_name
            s["display_name"] = custom_name if custom_name else s["auto_display_name"]

            man = manual_status.get(skey, {})
            man_state = man.get("status")

            cid = s["canonical_id"]
            s_ra = s["ra_deg"]
            s_dec = s["dec_deg"]
            s_night = s["obs_night"]
            s_dt = s["dt"]
            s_stem = s["master_stem_norm"]
            s_raw_tok = normalize_token(s["raw_target"])

            # Find matching WizardStacks for this specific session (exclusively from edited_folders)
            matched_ws = []
            for ws in wizard_stacks:
                if _session_matches_artifact(s, ws):
                    matched_ws.append(ws["file_path"])
            s["linked_wizardstacks"] = list(dict.fromkeys(matched_ws))

            # Find matching Edited Photos for this specific session (date + combined-aware)
            matched_ed = []
            for ed in edited_items:
                if _session_matches_artifact(s, ed):
                    matched_ed.append(ed)
                    if not ed.get("matched_session_key") or not s.get("is_restacked"):
                        ed["matched_session_key"] = s["session_key"]
            s["linked_edited_files"] = matched_ed

            # Find matching Website items
            exact_matches = []
            same_target_matches = []

            for w in web_catalog:
                w_norm_fn = w["_norm_filename"]
                w_resolved_id = w["_resolved"]["canonical_id"]
                w_feat_ids = w["_feature_ids"]
                w_ra = w["_ra_deg"]
                w_dec = w["_dec_deg"]
                w_night = w["_night"]
                w_dt = w["_dt"]
                w_raw_tok = normalize_token(w.get("raw_object"))

                is_same_target = False
                if cid != "unknown" and (cid == w_resolved_id or cid in w_feat_ids):
                    is_same_target = True
                elif s_raw_tok and s_raw_tok not in ("unknown", "manual") and s_raw_tok == w_raw_tok:
                    is_same_target = True
                elif s_ra is not None and w_ra is not None:
                    if angular_distance_deg(s_ra, s_dec, w_ra, w_dec) <= 1.8:
                        is_same_target = True

                if is_same_target:
                    same_target_matches.append(w)

                is_exact_session = False
                if (
                    s_stem and w_norm_fn
                    and len(s_stem) > 12 and len(w_norm_fn) > 12
                    and (s_stem in w_norm_fn or w_norm_fn in s_stem)
                    and (not s_night or not w_night or s_night == w_night)
                ):
                    is_exact_session = True
                elif is_same_target and (s_night or s_dt) and (w_night or w_dt):
                    if s_night and w_night:
                        if s_night == w_night:
                            is_exact_session = True
                    elif s_dt and w_dt:
                        hours_diff = abs((s_dt - w_dt).total_seconds()) / 3600.0
                        if hours_diff <= 14.0:
                            is_exact_session = True
                elif is_same_target and s_dt and not w_night:
                    fn = w.get("filename", "")
                    for delta_d in (0, 1, -1):
                        d_cand = s_dt + timedelta(days=delta_d)
                        ymd = d_cand.strftime("%Y%m%d")
                        md_u = f"{d_cand.month}_{d_cand.day}"
                        md_h = f"{d_cand.month}-{d_cand.day}"
                        if re.search(rf"(?<!\d)(?:{ymd}|{re.escape(md_u)}|{re.escape(md_h)})(?!\d)", fn):
                            is_exact_session = True
                            break

                if is_exact_session:
                    exact_matches.append(w)
                    if s["folder_name"] not in w["_matched_local_folders"]:
                        w["_matched_local_folders"].append(s["folder_name"])

            # Propagate confirmed website matches from edited photos linked to this specific session
            exact_ids = {w.get("id") or id(w) for w in exact_matches}
            same_ids = {w.get("id") or id(w) for w in same_target_matches}
            for ed in matched_ed:
                for w in ed.get("matched_web_items", []):
                    wid = w.get("id") or id(w)
                    if wid not in exact_ids:
                        exact_matches.append(w)
                        exact_ids.add(wid)
                    if wid not in same_ids:
                        same_target_matches.append(w)
                        same_ids.add(wid)
                    if s["folder_name"] not in w["_matched_local_folders"]:
                        w["_matched_local_folders"].append(s["folder_name"])

            s["matched_web_items"] = exact_matches
            s["target_web_items"] = same_target_matches

            if man_state == "ignored":
                s["match_status"] = "IGNORED"
                s["status_label"] = "⚪ Ignored"
                s["status_short"] = "Ignored"
            elif man_state == "uploaded":
                s["match_status"] = "UPLOADED_MANUAL"
                s["status_label"] = "🟢 Uploaded (Marked)"
                s["status_short"] = "Uploaded (Marked)"
            elif exact_matches:
                s["match_status"] = "UPLOADED_SESSION"
                s["status_label"] = "🟢 Uploaded (Session Match)"
                s["status_short"] = "Uploaded"
            elif s["shots_stacked"] == 0 and s["session_kind"] != "Processed FITS":
                s["match_status"] = "INCOMPLETE"
                s["status_label"] = "⚪ 0 Stacked (Aborted)"
                s["status_short"] = "0 Stacked"
            elif same_target_matches:
                s["match_status"] = "TARGET_ON_SITE"
                s["status_label"] = "🔵 Target on Nebulocity (Other Night)"
                s["status_short"] = "Target on Nebulocity"
            else:
                s["match_status"] = "NOT_UPLOADED"
                s["status_label"] = "🟠 Not Uploaded"
                s["status_short"] = "Not Uploaded"

            # Determine Pipeline Stage
            if s["match_status"] in ("UPLOADED_SESSION", "UPLOADED_MANUAL"):
                s["pipeline_stage"] = "4_UPLOADED"
                s["pipeline_label"] = "✓ Uploaded"
            elif matched_ed:
                s["pipeline_stage"] = "3_EDITED"
                s["pipeline_label"] = "✨ Edited (Ready)"
            elif s["linked_wizardstacks"]:
                s["pipeline_stage"] = "2_STACKED"
                s["pipeline_label"] = "📚 Stacked (Needs Edit)"
            else:
                s["pipeline_stage"] = "1_RAW"
                s["pipeline_label"] = "🔭 Raw (Needs Stack)"

    def build_target_rollup(self, local_sessions, edited_items, web_catalog, hide_solar=True, hide_restacked_dups=True):
        targets = {}

        for s in local_sessions:
            if s["match_status"] == "IGNORED":
                continue
            if hide_restacked_dups and s["is_restacked"] and s["has_raw_counterpart"]:
                continue
            if hide_solar and s["canonical_id"] in ("sun", "moon"):
                continue

            cid = s["canonical_id"]
            if cid not in targets:
                targets[cid] = {
                    "canonical_id": cid,
                    "display_name": s.get("auto_display_name") or s["display_name"],
                    "catalog_code": s["catalog_code"],
                    "constellation": s["constellation"],
                    "local_sessions": 0,
                    "local_valid_sessions": 0,
                    "local_seconds": 0.0,
                    "single_sessions": 0,
                    "single_valid_sessions": 0,
                    "single_seconds": 0.0,
                    "combined_sessions": 0,
                    "combined_valid_sessions": 0,
                    "combined_seconds": 0.0,
                    "session_keys": [],
                    "single_session_keys": [],
                    "combined_session_keys": [],
                    "edited_count": 0,
                    "combined_edited_count": 0,
                    "uploaded_sessions": 0,
                    "unuploaded_sessions": 0,
                    "web_obs_ids": set(),
                    "web_seconds": 0.0,
                }
            t = targets[cid]
            t["local_sessions"] += 1
            t["session_keys"].append(s["session_key"])
            is_comb = bool(s.get("is_combined"))

            if is_comb:
                t["combined_sessions"] += 1
                t["combined_session_keys"].append(s["session_key"])
                if s["shots_stacked"] > 0:
                    t["combined_valid_sessions"] += 1
                    t["combined_seconds"] += s["integration_seconds"]
            else:
                t["single_sessions"] += 1
                t["single_session_keys"].append(s["session_key"])
                if s["shots_stacked"] > 0:
                    t["single_valid_sessions"] += 1
                    t["single_seconds"] += s["integration_seconds"]

            if s["shots_stacked"] > 0:
                t["local_valid_sessions"] += 1
                if s["match_status"] in ("UPLOADED_SESSION", "UPLOADED_MANUAL"):
                    t["uploaded_sessions"] += 1
                else:
                    t["unuploaded_sessions"] += 1

            for w in s.get("target_web_items", []):
                wid = w.get("id") or w.get("filename")
                if wid not in t["web_obs_ids"]:
                    t["web_obs_ids"].add(wid)
                    t["web_seconds"] += float(w.get("exposure_seconds") or 0.0)

        for ed in edited_items:
            cid = ed["canonical_id"]
            if cid in targets:
                targets[cid]["edited_count"] += 1
                if ed.get("is_combined"):
                    targets[cid]["combined_edited_count"] += 1

        rollup = []
        for r in targets.values():
            web_cnt = len(r["web_obs_ids"])
            if r["local_valid_sessions"] == 0:
                cov_status = "0 Stacked Locally"
                cov_code = "INCOMPLETE"
            elif r["unuploaded_sessions"] == 0 and web_cnt > 0:
                cov_status = "All Nights Uploaded"
                cov_code = "ALL_UPLOADED"
            elif web_cnt > 0:
                cov_status = f"Partial ({r['unuploaded_sessions']} Night Unuploaded)"
                cov_code = "PARTIAL"
            else:
                cov_status = "Not on Nebulocity Yet"
                cov_code = "MISSING"

            eff_seconds = r["single_seconds"] if r["single_seconds"] > 0 else r["combined_seconds"]

            rollup.append({
                "canonical_id": r["canonical_id"],
                "display_name": r["display_name"],
                "catalog_code": r["catalog_code"],
                "constellation": r["constellation"],
                "local_valid_sessions": r["local_valid_sessions"],
                "local_seconds": eff_seconds,
                "local_formatted": format_duration(eff_seconds),
                "single_sessions": r["single_sessions"],
                "single_valid_sessions": r["single_valid_sessions"],
                "single_seconds": r["single_seconds"],
                "single_formatted": format_duration(r["single_seconds"]),
                "combined_sessions": r["combined_sessions"],
                "combined_valid_sessions": r["combined_valid_sessions"],
                "combined_seconds": r["combined_seconds"],
                "combined_formatted": format_duration(r["combined_seconds"]),
                "can_combine": (r["single_valid_sessions"] >= 2 or r["single_sessions"] >= 2),
                "session_keys": r["session_keys"],
                "single_session_keys": r["single_session_keys"],
                "combined_session_keys": r["combined_session_keys"],
                "edited_count": r["edited_count"],
                "combined_edited_count": r["combined_edited_count"],
                "web_count": web_cnt,
                "web_seconds": r["web_seconds"],
                "web_formatted": format_duration(r["web_seconds"]),
                "unuploaded_sessions": r["unuploaded_sessions"],
                "coverage_status": cov_status,
                "coverage_code": cov_code,
            })

        rollup.sort(key=lambda x: (x["unuploaded_sessions"] > 0, x["local_seconds"]), reverse=True)
        return rollup


# ---------------------------------------------------------------------------
# Upload & FITS Header Helpers
# ---------------------------------------------------------------------------

def read_fits_headers_dict(fpath):
    """Read primary HDU FITS headers using astropy if available, with pure-Python 2880-byte fallback."""
    hdr_dict = {}
    if not fpath or not os.path.isfile(fpath) or not fpath.lower().endswith((".fits", ".fit", ".fts")):
        return hdr_dict
    if HAS_ASTROPY:
        try:
            hdr = fits.getheader(fpath, 0)
            for k in (
                "OBJECT", "TELESCOP", "CAMERA", "INSTRUME", "FILTER", "DATE-OBS", "DATE",
                "EXPTIME", "EXPOSURE", "LIVETIME", "GAIN", "CCD-TEMP", "TEMPERAT",
                "SWCREATE", "PROGRAM", "FOCALLEN", "RA", "DEC", "CRVAL1", "CRVAL2",
                "OBJCTRA", "OBJCTDEC", "STACKCNT", "NCOMBINE", "PIXSIZE1", "XPIXSZ",
                "CD1_1", "CD1_2", "CD2_1", "CD2_2", "CROTA1", "CROTA2",
                "PC1_1", "PC1_2", "PC2_1", "PC2_2", "CDELT1", "CDELT2"
            ):
                v = hdr.get(k)
                if v is not None:
                    hdr_dict[k] = v
            if hdr_dict:
                return hdr_dict
        except Exception:
            pass
    try:
        with open(fpath, "rb") as f:
            for _ in range(10):  # up to 10 header blocks
                block = f.read(2880)
                if not block or len(block) < 80:
                    break
                for i in range(0, len(block), 80):
                    card = block[i:i+80].decode("latin1", errors="ignore")
                    if card.startswith("END"):
                        return hdr_dict
                    if "=" in card[:10]:
                        key = card[:8].strip()
                        rest = card[10:].split("/")[0].strip()
                        if rest.startswith("'") and rest.endswith("'"):
                            val = rest[1:-1].strip()
                        else:
                            try:
                                val = float(rest) if "." in rest or "e" in rest.lower() else int(rest)
                            except Exception:
                                val = rest.strip("' ")
                        hdr_dict[key] = val
    except Exception:
        pass
    return hdr_dict


def post_multipart_form(url, fields, files, cookie=None, timeout=180):
    """Post multipart/form-data using pure Python stdlib urllib."""
    boundary = f"----NebulocityBoundary{uuid.uuid4().hex}"
    chunks = []
    for k, v in (fields or {}).items():
        if v is None:
            continue
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
        chunks.append(str(v).encode("utf-8"))
        chunks.append(b"\r\n")

    for field_name, filename, content_bytes, content_type in (files or []):
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode("utf-8"))
        chunks.append(f"Content-Type: {content_type or 'application/octet-stream'}\r\n\r\n".encode("utf-8"))
        chunks.append(content_bytes)
        chunks.append(b"\r\n")

    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(chunks)

    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Content-Length": str(len(body)),
        "User-Agent": f"NebulocityDesktopManager/{APP_VERSION}",
    }
    if cookie:
        headers["Cookie"] = cookie

    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as he:
        raw = he.read().decode("utf-8", errors="replace")
        try:
            return he.code, json.loads(raw)
        except Exception:
            return he.code, {"success": False, "error": f"Server returned HTTP {he.code}: {raw[:300]}"}
    except Exception as e:
        return 0, {"success": False, "error": str(e)}


def post_json_request(url, payload, cookie=None, timeout=120):
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Content-Length": str(len(body)),
        "User-Agent": f"NebulocityDesktopManager/{APP_VERSION}",
    }
    if cookie:
        headers["Cookie"] = cookie

    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as he:
        raw = he.read().decode("utf-8", errors="replace")
        try:
            return he.code, json.loads(raw)
        except Exception:
            return he.code, {"success": False, "error": f"Server returned HTTP {he.code}: {raw[:300]}"}
    except Exception as e:
        return 0, {"success": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Multi-Session Frame Orientation & Alignment Checker
# ---------------------------------------------------------------------------

class SessionOrientationAnalyzer:
    """
    Compare sky orientation between candidate telescope sessions for combining:
      1. Extracts WCS Position Angle (PA) if FITS headers contain CD/PC/CROTA.
      2. Falls back to (or cross-checks with) fast pure-NumPy 2D star-triangle
         geometric matching directly on representative FITS frames (~0.4s/pair),
         cached per file so checkbox toggling is instant.
    """

    def __init__(self):
        self._cache = {}  # fpath -> {"mtime": float, "wcs": dict|None, "stars": np.ndarray, "shape": (w,h), "tris": list}
        self._cache_lock = threading.Lock()

    def get_representative_fits(self, session):
        if not session:
            return None
        if session.get("master_fits") and os.path.isfile(session["master_fits"]):
            return session["master_fits"]
        folder = session.get("folder_path")
        if folder and os.path.isdir(folder):
            cands = []
            try:
                for root, dirs, files in os.walk(folder):
                    dirs[:] = [
                        d for d in sorted(dirs)
                        if not d.startswith(".") and d.lower() not in ("thumbnail", "suspect_subs")
                    ]
                    for fn in sorted(files):
                        fl = fn.lower()
                        if fl.endswith((".fits", ".fit", ".fts")) and not fl.startswith("failed_") and "wizardstack" not in fl:
                            cands.append(os.path.join(root, fn))
            except Exception:
                pass
            if cands:
                # Pick mid-session frame for better tracking stability
                return cands[len(cands) // 2]
        return None

    @staticmethod
    def _extract_wcs_info(hdr):
        if not hdr:
            return None
        try:
            if "CD1_1" in hdr and "CD2_2" in hdr:
                cd11 = float(hdr["CD1_1"])
                cd12 = float(hdr.get("CD1_2", 0.0))
                cd21 = float(hdr.get("CD2_1", 0.0))
                cd22 = float(hdr["CD2_2"])
                pa_deg = math.degrees(math.atan2(cd12, cd22)) % 360.0
                return {
                    "pa_deg": pa_deg,
                    "ra_deg": float(hdr.get("CRVAL1", hdr.get("RA", 0.0)) or 0.0),
                    "dec_deg": float(hdr.get("CRVAL2", hdr.get("DEC", 0.0)) or 0.0),
                }
            if "PC1_1" in hdr and "PC2_2" in hdr:
                cdelt1 = float(hdr.get("CDELT1", 1.0))
                cdelt2 = float(hdr.get("CDELT2", 1.0))
                cd12 = float(hdr.get("PC1_2", 0.0)) * cdelt1
                cd22 = float(hdr.get("PC2_2", 1.0)) * cdelt2
                pa_deg = math.degrees(math.atan2(cd12, cd22)) % 360.0
                return {
                    "pa_deg": pa_deg,
                    "ra_deg": float(hdr.get("CRVAL1", hdr.get("RA", 0.0)) or 0.0),
                    "dec_deg": float(hdr.get("CRVAL2", hdr.get("DEC", 0.0)) or 0.0),
                }
            if "CROTA2" in hdr:
                pa_deg = (-float(hdr["CROTA2"])) % 360.0
                return {
                    "pa_deg": pa_deg,
                    "ra_deg": float(hdr.get("CRVAL1", hdr.get("RA", 0.0)) or 0.0),
                    "dec_deg": float(hdr.get("CRVAL2", hdr.get("DEC", 0.0)) or 0.0),
                }
        except Exception:
            pass
        return None

    @staticmethod
    def _detect_stars_and_tris(fpath, max_stars=35):
        if not HAS_ASTROPY:
            return None, None, []
        try:
            with fits.open(fpath, memmap=False) as hdul:
                data = hdul[0].data
                if data is None:
                    return None, None, []
                arr = np.asarray(data, dtype=np.float32)
                if arr.ndim == 3:
                    arr = arr.mean(axis=0) if arr.shape[0] <= 4 else arr.mean(axis=2)
        except Exception:
            return None, None, []

        h, w = arr.shape
        step = 2 if max(h, w) > 2000 else 1
        small = arr[::step, ::step]
        sh, sw = small.shape
        if sh < 64 or sw < 64:
            return (w, h), None, []

        bh, bw = max(1, sh // 16), max(1, sw // 16)
        bg_grid = small[:bh * 16, :bw * 16].reshape(bh, 16, bw, 16).mean(axis=(1, 3))
        bg_full = np.repeat(np.repeat(bg_grid, 16, axis=0), 16, axis=1)
        sub = small[:bg_full.shape[0], :bg_full.shape[1]] - bg_full
        sh, sw = sub.shape

        m = 16
        core = sub[m:-m, m:-m]
        med = np.median(core)
        mad = np.median(np.abs(core - med)) + 1e-6
        thresh = med + 6.0 * (1.4826 * mad)

        is_peak = (
            (core > thresh) &
            (core >= sub[m - 1:-m - 1, m:-m]) & (core >= sub[m + 1:sh - m + 1, m:-m]) &
            (core >= sub[m:-m, m - 1:-m - 1]) & (core >= sub[m:-m, m + 1:sw - m + 1]) &
            (core >= sub[m - 1:-m - 1, m - 1:-m - 1]) & (core >= sub[m - 1:-m - 1, m + 1:sw - m + 1]) &
            (core >= sub[m + 1:sh - m + 1, m - 1:-m - 1]) & (core >= sub[m + 1:sh - m + 1, m + 1:sw - m + 1])
        )
        ys, xs = np.where(is_peak)
        if len(xs) == 0:
            return (w, h), np.zeros((0, 2)), []

        vals = core[ys, xs]
        order = np.argsort(-vals)
        pts = []
        for idx in order:
            x, y = float(xs[idx] + m), float(ys[idx] + m)
            if all((x - px) ** 2 + (y - py) ** 2 > 100.0 for px, py in pts):
                pts.append((x * step, y * step))
                if len(pts) >= max_stars:
                    break

        pts_arr = np.array(pts, dtype=np.float64)
        n_use = min(len(pts_arr), 28)
        tris = []
        p = pts_arr[:n_use]
        for i in range(n_use):
            for j in range(i + 1, n_use):
                d_ij = float(np.hypot(*(p[j] - p[i])))
                if d_ij < 30.0:
                    continue
                for k in range(j + 1, n_use):
                    d_ik = float(np.hypot(*(p[k] - p[i])))
                    d_jk = float(np.hypot(*(p[k] - p[j])))
                    if d_ik < 30.0 or d_jk < 30.0:
                        continue
                    lens = sorted((d_ij, d_ik, d_jk))
                    a, b, c = lens[0], lens[1], lens[2]
                    if a / c < 0.15:
                        continue
                    dmap = {frozenset((i, j)): d_ij, frozenset((i, k)): d_ik, frozenset((j, k)): d_jk}
                    vs = []
                    for idx_v in (i, j, k):
                        others = [x for x in (i, j, k) if x != idx_v]
                        vs.append((dmap[frozenset(others)], idx_v))
                    vs.sort(key=lambda x: -x[0])
                    tris.append((b / c, a / c, c, (vs[0][1], vs[1][1], vs[2][1])))

        return (w, h), pts_arr, tris

    def get_session_features(self, session):
        fpath = self.get_representative_fits(session)
        if not fpath or not os.path.isfile(fpath):
            return None
        try:
            mtime = os.path.getmtime(fpath)
        except Exception:
            mtime = 0.0
        with self._cache_lock:
            cached = self._cache.get(fpath)
            if cached and cached.get("mtime") == mtime:
                return cached

        hdr = read_fits_headers_dict(fpath)
        wcs = self._extract_wcs_info(hdr)
        shape, pts, tris = self._detect_stars_and_tris(fpath)
        feat = {
            "fpath": fpath,
            "mtime": mtime,
            "wcs": wcs,
            "shape": shape,
            "pts": pts,
            "tris": tris,
        }
        with self._cache_lock:
            if len(self._cache) > 200:
                self._cache.clear()
            self._cache[fpath] = feat
        return feat

    def compare_pair(self, ref_feat, target_feat):
        # 1. Pure-NumPy 2D Star-Triangle Rigid Alignment (measures exact physical rotation & pixel shift)
        if ref_feat and target_feat and ref_feat.get("tris") and target_feat.get("tris"):
            pts1, t1, sh1 = ref_feat["pts"], ref_feat["tris"], ref_feat["shape"]
            pts2, t2, sh2 = target_feat["pts"], target_feat["tris"], target_feat["shape"]
            arr2 = np.array([[x[0], x[1], x[2]] for x in t2])
            order2 = np.argsort(arr2[:, 0])
            arr2_s = arr2[order2]
            t2_s = [t2[i] for i in order2]

            angles = []
            pairs = []
            for r1, r2, sc1, v1 in t1:
                lo = int(np.searchsorted(arr2_s[:, 0], r1 - 0.008))
                hi = int(np.searchsorted(arr2_s[:, 0], r1 + 0.008))
                for j in range(lo, hi):
                    r2_2, sc2 = arr2_s[j, 1], arr2_s[j, 2]
                    if abs(r2 - r2_2) < 0.008 and abs(sc1 - sc2) / max(sc1, sc2) < 0.05:
                        v2 = t2_s[j][3]
                        dv1 = pts1[v1[1]] - pts1[v1[0]]
                        dv2 = pts2[v2[1]] - pts2[v2[0]]
                        ang1 = math.degrees(math.atan2(dv1[1], dv1[0]))
                        ang2 = math.degrees(math.atan2(dv2[1], dv2[0]))
                        diff = (ang2 - ang1 + 180.0) % 360.0 - 180.0
                        angles.append(diff)
                        pairs.append((v1, v2, diff))

            if len(angles) >= 5:
                ang_arr = np.array(angles)
                best_inliers = []
                step_i = max(1, len(ang_arr) // 100)
                for cand in ang_arr[::step_i]:
                    d = np.abs((ang_arr - cand + 180.0) % 360.0 - 180.0)
                    inl = np.where(d < 1.5)[0]
                    if len(inl) > len(best_inliers):
                        best_inliers = inl

                v_votes = {}
                for idx in best_inliers:
                    v1, v2, _ = pairs[idx]
                    for k in range(3):
                        v_votes[(v1[k], v2[k])] = v_votes.get((v1[k], v2[k]), 0) + 1

                used1, used2 = set(), set()
                star_pairs = []
                for (a1, a2), cnt in sorted(v_votes.items(), key=lambda x: -x[1]):
                    if a1 not in used1 and a2 not in used2 and cnt >= 2:
                        used1.add(a1)
                        used2.add(a2)
                        star_pairs.append((pts1[a1], pts2[a2]))

                if len(star_pairs) >= 4:
                    P1_all = np.array([p[0] for p in star_pairs])
                    P2_all = np.array([p[1] for p in star_pairs])

                    # RANSAC / trimmed rigid transform over top triangles in best_inliers so 1 false star never skews R
                    best_fit = None
                    # Evaluate top ~25 triangles from best_inliers sorted by vertex vote strength
                    scored_tris = []
                    for idx in best_inliers:
                        v1, v2, _ = pairs[idx]
                        score = sum(v_votes.get((v1[k], v2[k]), 0) for k in range(3))
                        scored_tris.append((score, v1, v2))
                    scored_tris.sort(key=lambda x: -x[0])

                    for _, v1, v2 in scored_tris[:25]:
                        T1 = np.array([pts1[v1[0]], pts1[v1[1]], pts1[v1[2]]])
                        T2 = np.array([pts2[v2[0]], pts2[v2[1]], pts2[v2[2]]])
                        tc1, tc2 = T1.mean(axis=0), T2.mean(axis=0)
                        U, _, Vt = np.linalg.svd((T1 - tc1).T @ (T2 - tc2))
                        R_cand = Vt.T @ U.T
                        if np.linalg.det(R_cand) < 0:
                            Vt[-1, :] *= -1
                            R_cand = Vt.T @ U.T
                        pred_all = ((P1_all - tc1) @ R_cand.T) + tc2
                        dists = np.sqrt(np.sum((pred_all - P2_all) ** 2, axis=1))
                        inl_idx = np.where(dists <= 10.0)[0]
                        if best_fit is None or len(inl_idx) > len(best_fit[0]):
                            best_fit = (inl_idx, dists)
                        if len(inl_idx) >= max(8, int(len(star_pairs) * 0.85)):
                            break

                    if best_fit and len(best_fit[0]) >= 4:
                        inl_idx = best_fit[0]
                        P1 = P1_all[inl_idx]
                        P2 = P2_all[inl_idx]
                        c1, c2 = P1.mean(axis=0), P2.mean(axis=0)
                        Q1, Q2 = P1 - c1, P2 - c2
                        U, _, Vt = np.linalg.svd(Q1.T @ Q2)
                        R = Vt.T @ U.T
                        if np.linalg.det(R) < 0:
                            Vt[-1, :] *= -1
                            R = Vt.T @ U.T
                        pred = (Q1 @ R.T) + c2
                        rms = float(np.sqrt(np.mean(np.sum((pred - P2) ** 2, axis=1))))
                        if rms <= 8.0:
                            rot_deg = math.degrees(math.atan2(R[1, 0], R[0, 0]))
                            rot_deg = (rot_deg + 180.0) % 360.0 - 180.0
                            center1 = np.array([sh1[0] / 2.0, sh1[1] / 2.0])
                            center2 = np.array([sh2[0] / 2.0, sh2[1] / 2.0])
                            mapped_c1 = (center1 - c1) @ R.T + c2
                            shift_px = float(np.hypot(*(mapped_c1 - center2)))
                            return {
                                "ok": True,
                                "delta_deg": round(rot_deg, 2),
                                "abs_delta_deg": round(abs(rot_deg), 2),
                                "shift_px": round(shift_px, 1),
                                "matched_stars": len(inl_idx),
                                "rms_px": round(rms, 2),
                                "method": "stars",
                            }

        # 2. Fallback to WCS Position Angle header comparison if both frames have WCS
        if ref_feat and target_feat and ref_feat.get("wcs") and target_feat.get("wcs"):
            pa1 = ref_feat["wcs"]["pa_deg"]
            pa2 = target_feat["wcs"]["pa_deg"]
            diff = (pa2 - pa1 + 180.0) % 360.0 - 180.0
            return {
                "ok": True,
                "delta_deg": round(diff, 2),
                "abs_delta_deg": round(abs(diff), 2),
                "shift_px": None,
                "matched_stars": None,
                "rms_px": None,
                "method": "wcs",
            }

        return {"ok": False}


# ---------------------------------------------------------------------------
# Desktop Backend Controller & Local HTTP Server
# ---------------------------------------------------------------------------

class DesktopAppBackend:
    def __init__(self):
        self._state_lock = threading.RLock()
        self._watched_procs = []
        self._cache_lock = threading.Lock()
        # Clean up any leftover .old* binaries from previous Nebulocity self-updates
        for base_exe in {
            str(APP_DIR / "Nebulocity.exe"),
            os.path.abspath(sys.executable) if getattr(sys, "frozen", False) else "",
        }:
            if not base_exe:
                continue
            parent_d = os.path.dirname(base_exe)
            prefix_b = os.path.basename(base_exe).lower() + ".old"
            if os.path.isdir(parent_d):
                try:
                    for fn in os.listdir(parent_d):
                        if fn.lower().startswith(prefix_b):
                            old_cand = os.path.join(parent_d, fn)
                            if os.path.isfile(old_cand):
                                try:
                                    os.remove(old_cand)
                                except Exception:
                                    pass
                except Exception:
                    pass
        self.settings = load_settings()
        self.gazetteer = GazetteerResolver()
        self.engine = SessionScannerEngine(self.gazetteer)
        self.orientation_analyzer = SessionOrientationAnalyzer()
        self.local_sessions = []
        self.edited_items = []
        self.wizard_stacks = []
        self.web_catalog = []
        self.community_catalog = []
        self.session_by_key = {}
        self.edited_by_key = {}
        self.last_error = None
        self.last_heartbeat = time.time()
        self.window_closed_at = None
        self.tools_status = None
        self.tool_update_progress = {
            "active": False,
            "tool": None,
            "percent": 0,
            "downloaded_mb": 0.0,
            "total_mb": 0.0,
            "speed_mbps": 0.0,
            "status": "idle",
            "message": "",
            "error": None,
        }
        self.upload_progress = {
            "active": False,
            "percent": 0,
            "uploaded_mb": 0.0,
            "total_mb": 0.0,
            "status": "idle",
            "message": "",
            "error": None,
            "item": None,
        }
        self._fits_thumb_cache = {}
        if self.settings.get("saved_auth") and (not self.settings.get("auth_user") or not self.settings.get("auth_cookie")):
            self.try_auto_login(rescan_after=False)
        self.rescan()

    def rescan(self):
        with self._state_lock:
            settings_snap = json.loads(json.dumps(self.settings))

        scan_err = None
        try:
            local_sessions = self.engine.scan_local_folders(settings_snap)
        except Exception as e:
            local_sessions = []
            scan_err = str(e)

        try:
            edited_items, wizard_stacks = self.engine.scan_edited_folders(settings_snap)
        except Exception as e:
            edited_items, wizard_stacks = [], []
            scan_err = str(e)

        try:
            auth_user = settings_snap.get("auth_user") or {}
            username = auth_user.get("username") if isinstance(auth_user, dict) else None
            auth_cookie = settings_snap.get("auth_cookie")
            web_catalog = self.engine.fetch_website_catalog(
                settings_snap.get("website_url", "https://nebulocity.space"),
                username=username,
                auth_cookie=auth_cookie
            )
        except Exception as e:
            web_catalog = []
            scan_err = str(e)

        try:
            community_catalog = self.engine.fetch_community_catalog(
                settings_snap.get("website_url", "https://nebulocity.space"),
                auth_cookie=settings_snap.get("auth_cookie"),
            )
        except Exception:
            community_catalog = list(getattr(self, "community_catalog", []) or [])

        with self._state_lock:
            manual_status = self.settings.get("manual_status")
            session_names = self.settings.get("session_names")
            self.engine.match_pipeline_and_website(
                local_sessions,
                edited_items,
                wizard_stacks,
                web_catalog,
                manual_status,
                session_names
            )
            web_by_id = {w.get("id"): w for w in web_catalog if w.get("id")}
            for cw in community_catalog:
                mw = web_by_id.get(cw.get("id"))
                if mw:
                    cw["_matched_local_folders"] = list(mw.get("_matched_local_folders") or [])
                    cw["_matched_edited_files"] = list(mw.get("_matched_edited_files") or [])
            self.local_sessions = local_sessions
            self.edited_items = edited_items
            self.wizard_stacks = wizard_stacks
            self.web_catalog = web_catalog
            self.community_catalog = community_catalog
            self.session_by_key = {s["session_key"]: s for s in local_sessions}
            self.edited_by_key = {e["edited_key"]: e for e in edited_items}
            self.last_error = scan_err

    def refresh_community_catalog(self):
        """Fetch latest community observations for Sky Planner without blocking local rescans."""
        with self._state_lock:
            url = self.settings.get("website_url", "https://nebulocity.space")
            cookie = self.settings.get("auth_cookie")
        comm = self.engine.fetch_community_catalog(url, auth_cookie=cookie)
        with self._state_lock:
            web_by_id = {w.get("id"): w for w in (self.web_catalog or []) if w.get("id")}
            for cw in comm:
                mw = web_by_id.get(cw.get("id"))
                if mw:
                    cw["_matched_local_folders"] = list(mw.get("_matched_local_folders") or [])
                    cw["_matched_edited_files"] = list(mw.get("_matched_edited_files") or [])
            self.community_catalog = comm
        return {"ok": True, "count": len(comm)}

    def save_planner_settings(self, planner_cfg: dict):
        """Persist Sky Planner multi-site settings & 360° horizon profiles atomically."""
        with self._state_lock:
            self.settings["planner"] = _normalize_planner_cfg(planner_cfg)
            self.save_current_settings()

    def get_planner_capture_maps(self):
        """
        Aggregate per-target capture history across local sessions, user uploads,
        and community observations on nebulocity.space keyed by gazetteer ID.
        """
        with self._state_lock:
            sessions = list(self.local_sessions)
            web_items = list(self.web_catalog)
            comm_items = list(self.community_catalog)
            auth_user = self.settings.get("auth_user") if isinstance(self.settings.get("auth_user"), dict) else None
            cur_username = str((auth_user or {}).get("username") or "").strip().lower()

        user_caps = {}
        seen_web_ids = set()

        for s in sessions:
            cid = s.get("canonical_id")
            if not cid or cid == "unknown":
                continue
            entry = user_caps.setdefault(cid, {
                "session_count": 0,
                "web_count": 0,
                "total_seconds": 0.0,
                "total_formatted": "0m",
            })
            entry["session_count"] += 1
            if not s.get("is_combined") and not (s.get("is_restacked") and s.get("has_raw_counterpart")):
                entry["total_seconds"] += float(s.get("integration_seconds") or 0.0)

        for w in web_items:
            wid = w.get("id") or w.get("filename")
            seen_web_ids.add(wid)
            exp_s = float(w.get("exposure_seconds") or 0.0)
            for cid in (w.get("_feature_ids") or set()):
                entry = user_caps.setdefault(cid, {
                    "session_count": 0,
                    "web_count": 0,
                    "total_seconds": 0.0,
                    "total_formatted": "0m",
                })
                entry["web_count"] += 1
                if entry["session_count"] == 0:
                    entry["total_seconds"] += exp_s

        for entry in user_caps.values():
            entry["total_formatted"] = format_duration(entry["total_seconds"])

        comm_caps = {}
        for cw in comm_items:
            wid = cw.get("id") or cw.get("filename")
            uploader = str(cw.get("uploaded_by") or "Astronomer").strip()
            is_mine = (wid in seen_web_ids) or (cur_username and uploader.lower() == cur_username)
            if is_mine:
                continue
            exp_s = float(cw.get("exposure_seconds") or 0.0)
            for cid in (cw.get("_feature_ids") or set()):
                cent = comm_caps.setdefault(cid, {"count": 0, "users": [], "total_seconds": 0.0})
                cent["count"] += 1
                cent["total_seconds"] += exp_s
                if uploader and uploader not in cent["users"] and len(cent["users"]) < 6:
                    cent["users"].append(uploader)

        return user_caps, comm_caps

    def login_website_user(self, identifier, password, rescan_after=True):
        """Authenticate against https://nebulocity.space/api/auth.php and store user session & saved login."""
        clean_ident = (identifier or "").strip()
        raw_pw = password or ""
        website_url = (self.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
        auth_url = website_url + "/api/auth.php"
        body_bytes = json.dumps({
            "action": "login",
            "identifier": clean_ident,
            "password": raw_pw
        }).encode("utf-8")

        req = urllib.request.Request(
            auth_url,
            data=body_bytes,
            headers={
                "Content-Type": "application/json",
                "User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"
            },
            method="POST"
        )

        resp_data = {}
        set_cookies = []
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
                set_cookies = (resp.headers.get_all("Set-Cookie") or []) if resp.headers else []
        except urllib.error.HTTPError as he:
            if he.headers:
                set_cookies = he.headers.get_all("Set-Cookie") or []
            try:
                resp_data = json.loads(he.read().decode("utf-8"))
            except Exception:
                resp_data = {"success": False, "error": f"Authentication failed (HTTP {he.code})."}
        except Exception as e:
            return {"ok": False, "error": f"Could not reach {website_url}: {e}"}

        if resp_data.get("success") and resp_data.get("user"):
            user_obj = resp_data["user"]
            with self._state_lock:
                self.settings["auth_user"] = user_obj
                for cookie_hdr in set_cookies:
                    sess_match = re.search(r'(PHPSESSID=[^;]+)', cookie_hdr)
                    if sess_match:
                        self.settings["auth_cookie"] = sess_match.group(1)
                if clean_ident and raw_pw:
                    self.settings["saved_auth"] = {
                        "identifier": clean_ident,
                        "username": user_obj.get("username") or clean_ident,
                        "password_enc": _dpapi_encrypt(raw_pw),
                    }
                save_settings(self.settings)
            if rescan_after:
                self.rescan()
            return {
                "ok": True,
                "user": user_obj,
                "message": resp_data.get("message") or f"Welcome back, {user_obj.get('username')}!",
            }
        else:
            return {
                "ok": False,
                "error": resp_data.get("error") or "Invalid username/email or password.",
                "needs_activation": bool(resp_data.get("needs_activation")),
            }

    def get_saved_login_info(self):
        with self._state_lock:
            saved = self.settings.get("saved_auth")
            auth_user = self.settings.get("auth_user")
        has_saved = isinstance(saved, dict) and bool(saved.get("identifier")) and bool(saved.get("password_enc"))
        uname = (auth_user.get("username") if isinstance(auth_user, dict) else None) or (
            saved.get("username") if isinstance(saved, dict) else None
        )
        ident = saved.get("identifier") if isinstance(saved, dict) else uname
        return {
            "has_saved": has_saved,
            "username": uname or "",
            "identifier": ident or "",
        }

    def try_auto_login(self, rescan_after=False):
        """Attempt silent re-authentication using locally saved encrypted credentials."""
        with self._state_lock:
            saved = self.settings.get("saved_auth")
        if not isinstance(saved, dict):
            return {"ok": False}
        ident = (saved.get("identifier") or "").strip()
        pw = _dpapi_decrypt(saved.get("password_enc") or "")
        if not ident or not pw:
            return {"ok": False}
        return self.login_website_user(ident, pw, rescan_after=rescan_after)

    def clear_saved_login(self):
        """Clear locally saved credentials and active session."""
        with self._state_lock:
            self.settings["saved_auth"] = None
            self.settings["auth_user"] = None
            self.settings["auth_cookie"] = None
            save_settings(self.settings)
        self.rescan()
        return {"ok": True}

    def logout_website_user(self):
        """Log out current website user and clear saved credentials & synced website status."""
        return self.clear_saved_login()

    def check_website_auth(self):
        """Verify whether the stored website session cookie is still active, auto-renewing from saved login if needed."""
        auth_user = self.settings.get("auth_user")
        auth_cookie = self.settings.get("auth_cookie")
        prev_username = auth_user.get("username") if isinstance(auth_user, dict) else None
        if not auth_user or not auth_cookie:
            auto = self.try_auto_login(rescan_after=False)
            if auto.get("ok"):
                return {
                    "authenticated": True,
                    "auto_reauthed": True,
                    "user": auto.get("user"),
                    "username": (auto.get("user") or {}).get("username"),
                }
            return {"authenticated": False, "expired": bool(prev_username), "username": prev_username}

        website_url = (self.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
        me_url = website_url + "/api/auth.php?action=me"
        req = urllib.request.Request(
            me_url,
            headers={
                "Cookie": auth_cookie,
                "User-Agent": f"NebulocityDesktopManager/{APP_VERSION}",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("authenticated") and data.get("user"):
                with self._state_lock:
                    self.settings["auth_user"] = data["user"]
                    save_settings(self.settings)
                return {"authenticated": True, "user": data["user"], "username": data["user"].get("username")}
            if isinstance(data, dict) and data.get("authenticated") is False:
                auto = self.try_auto_login(rescan_after=False)
                if auto.get("ok"):
                    return {
                        "authenticated": True,
                        "auto_reauthed": True,
                        "user": auto.get("user"),
                        "username": (auto.get("user") or {}).get("username"),
                    }
                with self._state_lock:
                    self.settings["auth_user"] = None
                    self.settings["auth_cookie"] = None
                    save_settings(self.settings)
                return {"authenticated": False, "expired": True, "username": prev_username}
        except urllib.error.HTTPError as he:
            if he.code == 401:
                auto = self.try_auto_login(rescan_after=False)
                if auto.get("ok"):
                    return {
                        "authenticated": True,
                        "auto_reauthed": True,
                        "user": auto.get("user"),
                        "username": (auto.get("user") or {}).get("username"),
                    }
                with self._state_lock:
                    self.settings["auth_user"] = None
                    self.settings["auth_cookie"] = None
                    save_settings(self.settings)
                return {"authenticated": False, "expired": True, "username": prev_username}
        except Exception:
            # Offline / transient network error: do not force logout
            return {"authenticated": True, "network_error": True, "username": prev_username}

        return {"authenticated": True, "username": prev_username}

    def inspect_upload_candidate(self, file_path=None, session_key=None, edited_key=None):
        """
        Inspect an edited file, raw session, or arbitrary file path to pre-fill
        all metadata fields for direct upload to nebulocity.space.
        Always checks the Edited Photos folder fresh on disk so newly saved
        AstroWizard / StackingWizard FITS files are picked up without requiring Sync.
        """
        chosen_file = None
        preview_file = None
        session_obj = None
        edited_obj = None
        file_source = "custom"
        source_badge = "Custom File"

        # Refresh edited folder scan live so new AstroWizard/StackingWizard FITS are immediately found
        if session_key or edited_key:
            try:
                self.edited_items, self.wizard_stacks = self.engine.scan_edited_folders(self.settings)
                self.edited_by_key = {e["edited_key"]: e for e in self.edited_items}
                self.engine.match_pipeline_and_website(
                    self.local_sessions,
                    self.edited_items,
                    self.wizard_stacks,
                    self.web_catalog,
                    self.settings.get("manual_status", {}),
                    self.settings.get("session_names", {})
                )
            except Exception as e:
                print(f"Live edited scan warning: {e}")

        if edited_key and edited_key in self.edited_by_key:
            edited_obj = self.edited_by_key[edited_key]
            if os.path.isfile(edited_obj["file_path"]):
                chosen_file = edited_obj["file_path"]
                file_source = "edited_fits" if chosen_file.lower().endswith((".fits", ".fit", ".fts")) else "edited_image"
                source_badge = "✨ Edited Photo (Edits Folder)"

        if session_key and session_key in self.session_by_key:
            session_obj = self.session_by_key[session_key]
        elif edited_obj:
            ms_key = edited_obj.get("matched_session_key")
            if ms_key and ms_key in self.session_by_key:
                session_obj = self.session_by_key[ms_key]
                session_key = ms_key
        if not session_obj and edited_key:
            for cand_sess in self.local_sessions:
                if any(ed_ref.get("edited_key") == edited_key for ed_ref in (cand_sess.get("linked_edited_files") or [])):
                    session_obj = cand_sess
                    session_key = cand_sess["session_key"]
                    break

        if not session_obj and file_path and os.path.isfile(file_path):
            fp_norm = os.path.normcase(os.path.abspath(file_path))
            for cand_ed in self.edited_items:
                if os.path.normcase(os.path.abspath(cand_ed.get("file_path") or "")) == fp_norm:
                    edited_obj = edited_obj or cand_ed
                    ms_key = cand_ed.get("matched_session_key")
                    if ms_key and ms_key in self.session_by_key:
                        session_obj = self.session_by_key[ms_key]
                        session_key = ms_key
                    break
            if not session_obj:
                for cand_sess in self.local_sessions:
                    for key_cand in ("master_fits", "master_png"):
                        cp = cand_sess.get(key_cand)
                        if cp and os.path.normcase(os.path.abspath(cp)) == fp_norm:
                            session_obj = cand_sess
                            session_key = cand_sess["session_key"]
                            break
                    if not session_obj:
                        for ws in (cand_sess.get("linked_wizardstacks") or []):
                            if ws and os.path.normcase(os.path.abspath(ws)) == fp_norm:
                                session_obj = cand_sess
                                session_key = cand_sess["session_key"]
                                break
                    if session_obj:
                        break

        def _sorted_linked_edits(sess_obj):
            eds = [
                ed_ref for ed_ref in (sess_obj.get("linked_edited_files") or [])
                if os.path.isfile(ed_ref.get("file_path", ""))
            ]
            eds.sort(
                key=lambda r: (
                    r.get("match_status") != "UPLOADED_SESSION",
                    r["file_path"].lower().endswith((".fits", ".fit", ".fts")),
                    os.path.getmtime(r["file_path"]),
                ),
                reverse=True,
            )
            return eds

        if session_obj:
            if not chosen_file:
                # 1. Prefer final edited files in Edits folder (unuploaded first, then FITS, then newest mtime)
                linked_eds = _sorted_linked_edits(session_obj)
                if linked_eds:
                    chosen_file = linked_eds[0]["file_path"]
                    edited_obj = self.edited_by_key.get(linked_eds[0].get("edited_key"))
                    file_source = "edited_fits" if chosen_file.lower().endswith((".fits", ".fit", ".fts")) else "edited_image"
                    source_badge = "✨ Edited Photo (Edits Folder)"

                # 2. Next prefer StackingWizard stacked FITS in Edits folder
                if not chosen_file and session_obj.get("linked_wizardstacks"):
                    ws_cands = [ws for ws in session_obj["linked_wizardstacks"] if os.path.isfile(ws)]
                    if ws_cands:
                        ws_cands.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                        chosen_file = ws_cands[0]
                        file_source = "wizardstack_fits"
                        source_badge = "📚 StackingWizard Stack (Edits Folder)"

                # 3. Last fallback: raw telescope autostack (only if no Edits file exists yet)
                if not chosen_file and session_obj.get("master_fits") and os.path.isfile(session_obj["master_fits"]):
                    chosen_file = session_obj["master_fits"]
                    file_source = "raw_master"
                    source_badge = "🔭 Raw Autostack (Not Yet Edited in Edits)"
                if not chosen_file and session_obj.get("master_png") and os.path.isfile(session_obj["master_png"]):
                    chosen_file = session_obj["master_png"]
                    file_source = "raw_master"
                    source_badge = "🔭 Raw Autostack PNG"

        if file_path and os.path.isfile(file_path):
            chosen_file = os.path.abspath(file_path)
            edited_folders_low = [os.path.normcase(os.path.abspath(p)) for p in (self.settings.get("edited_folders") or [])]
            chosen_norm = os.path.normcase(chosen_file)
            if any(chosen_norm.startswith(ef) for ef in edited_folders_low):
                if "wizardstack" in os.path.basename(chosen_file).lower():
                    file_source = "wizardstack_fits"
                    source_badge = "📚 StackingWizard Stack (Edits Folder)"
                else:
                    file_source = "edited_fits" if chosen_file.lower().endswith((".fits", ".fit", ".fts")) else "edited_image"
                    source_badge = "✨ Edited Photo (Edits Folder)"

        # Only attach a true sibling preview image matching the exact chosen file stem!
        # Never substitute raw telescope stacked.jpg or StackingWizard sketch_1to4.png for an edited FITS.
        if chosen_file:
            ext_low = os.path.splitext(chosen_file)[1].lower()
            if ext_low in (".fits", ".fit", ".fts", ".tif", ".tiff"):
                stem_path = os.path.splitext(chosen_file)[0]
                for p_ext in (".jpg", ".jpeg", ".png"):
                    if os.path.isfile(stem_path + p_ext):
                        preview_file = stem_path + p_ext
                        break

        # Build metadata dictionary
        hdr = read_fits_headers_dict(chosen_file) if chosen_file else {}
        is_raster = bool(chosen_file and os.path.splitext(chosen_file)[1].lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff"))

        # Resolve target name, object type, constellation
        raw_target = str(hdr.get("OBJECT") or "").strip()
        if not raw_target and edited_obj:
            raw_target = edited_obj.get("raw_target") or edited_obj.get("display_name") or ""
        if not raw_target and session_obj:
            raw_target = session_obj.get("raw_target") or session_obj.get("display_name") or ""
        if not raw_target and chosen_file:
            raw_target = Path(os.path.dirname(chosen_file)).name or Path(chosen_file).stem

        ra_deg = None
        dec_deg = None
        try:
            ra_v = hdr.get("RA") or hdr.get("CRVAL1")
            dec_v = hdr.get("DEC") or hdr.get("CRVAL2")
            if ra_v is not None and dec_v is not None:
                ra_f, dec_f = float(ra_v), float(dec_v)
                if ra_f != 0.0 or dec_f != 0.0:
                    ra_deg, dec_deg = ra_f, dec_f
        except Exception:
            pass
        if ra_deg is None and edited_obj and edited_obj.get("ra_deg") is not None:
            ra_deg, dec_deg = edited_obj["ra_deg"], edited_obj["dec_deg"]
        if ra_deg is None and session_obj and session_obj.get("ra_deg") is not None:
            ra_deg, dec_deg = session_obj["ra_deg"], session_obj["dec_deg"]

        resolved = self.gazetteer.resolve(raw_target, ra_deg, dec_deg)
        custom_session_title = (session_obj.get("custom_name") or "").strip() if session_obj else ""
        title = custom_session_title or (
            resolved["display_name"] if resolved.get("canonical_id") != "unknown" else (
                edited_obj.get("display_name") if edited_obj else (
                    session_obj.get("display_name") if session_obj else (
                        raw_target or (Path(chosen_file).stem if chosen_file else "")
                    )
                )
            )
        )
        obj_type = resolved.get("object_type") or (edited_obj.get("object_type") if edited_obj else None) or (session_obj.get("object_type") if session_obj else None) or "Nebula"
        constellation = resolved.get("constellation") or (edited_obj.get("constellation") if edited_obj else None) or (session_obj.get("constellation") if session_obj else None) or ""
        if constellation in ("Unknown", "—"):
            constellation = ""

        # Equipment & Instrument
        raw_tele_hdr = str(hdr.get("TELESCOP") or hdr.get("CAMERA") or "").strip()
        detected_eq = SessionScannerEngine._detect_telescope_label(
            hdr=hdr,
            folder_path=chosen_file or (session_obj.get("folder_path", "") if session_obj else ""),
            shots_info=None,
        )
        if raw_tele_hdr and detected_eq == raw_tele_hdr:
            equipment = raw_tele_hdr
        elif any(k in detected_eq.lower() for k in ("dwarf", "seestar", "vespera", "stellina", "origin", "unistellar", "evscope", "equinox", "odyssey")):
            equipment = detected_eq
        elif raw_tele_hdr:
            equipment = raw_tele_hdr
        elif session_obj and session_obj.get("telescope"):
            equipment = str(session_obj["telescope"]).strip()
        elif session_obj and session_obj.get("session_kind") and not session_obj.get("is_combined") and not session_obj.get("is_restacked"):
            equipment = str(session_obj["session_kind"]).strip()
        else:
            equipment = detected_eq

        instrument = str(hdr.get("INSTRUME") or (session_obj.get("instrument") if session_obj else "") or "").strip()
        filt = str(hdr.get("FILTER") or "").strip()
        if not filt:
            filt = (edited_obj.get("filter") if edited_obj and edited_obj.get("filter") not in ("Edited", "Unknown", "") else None) or \
                   (session_obj.get("filter") if session_obj and session_obj.get("filter") not in ("Unknown", "") else None) or "Broadband"

        # Exposure
        exposure = ""
        livetime = hdr.get("LIVETIME") or hdr.get("EXPTIME")
        if livetime:
            try:
                exp_sec = float(livetime)
                if exp_sec > 0:
                    exposure = format_duration(exp_sec)
            except Exception:
                pass
        if not exposure and edited_obj and edited_obj.get("integration_seconds"):
            exposure = format_duration(edited_obj["integration_seconds"])
        if not exposure and session_obj and session_obj.get("integration_seconds"):
            exposure = format_duration(session_obj["integration_seconds"])

        # Date-Obs
        date_obs = str(hdr.get("DATE-OBS") or hdr.get("DATE") or "").strip()
        if not date_obs and edited_obj and edited_obj.get("date_iso") and edited_obj["date_iso"] != "Unknown Date":
            date_obs = edited_obj["date_iso"].replace(" ", "T")
        if not date_obs and session_obj and session_obj.get("date_iso") and session_obj["date_iso"] != "Unknown Date":
            date_obs = session_obj["date_iso"].replace(" ", "T")

        focal_len = ""
        if hdr.get("FOCALLEN"):
            try:
                fl_val = float(hdr["FOCALLEN"])
                if fl_val > 0:
                    focal_len = str(int(round(fl_val)))
            except Exception:
                pass
        if not focal_len:
            eq_low = equipment.lower()
            if "dwarf" in eq_low:
                cam_up = str(session_obj.get("camera_type", "") if session_obj else "").upper()
                focal_len = "45" if cam_up == "WIDE" else "150"
            elif "seestar s30" in eq_low:
                focal_len = "150"
            elif "seestar" in eq_low:
                focal_len = "250"
            elif "vespera pro" in eq_low or "vespera ii" in eq_low or "vespera 2" in eq_low:
                focal_len = "250"
            elif "vespera" in eq_low:
                focal_len = "200"
            elif "stellina" in eq_low:
                focal_len = "400"
            elif "origin" in eq_low:
                focal_len = "335"
            elif "evscope" in eq_low or "equinox" in eq_low:
                focal_len = "450"
            elif "odyssey" in eq_low:
                focal_len = "320"
            elif session_obj and session_obj.get("focal_length"):
                focal_len = str(session_obj["focal_length"]).strip()

        plate_hint = ""
        if ra_deg is not None and dec_deg is not None:
            plate_hint = f"{ra_deg:.4f}, {dec_deg:+.4f}"

        file_size_mb = round(os.path.getsize(chosen_file) / (1024.0 * 1024.0), 2) if chosen_file and os.path.isfile(chosen_file) else 0.0

        # Known options from web catalog
        eq_opts = sorted({
            "DWARF 3", "DWARF II",
            "ZWO Seestar S50", "ZWO Seestar S30",
            "Vaonis Vespera", "Vaonis Vespera II", "Vaonis Vespera Pro", "Vaonis Stellina",
            "Celestron Origin",
            "Unistellar eVscope", "Unistellar eVscope 2", "Unistellar eQuinox 2", "Unistellar Odyssey", "Unistellar Odyssey Pro",
            "Celestron RASA 8", "William Optics RedCat 51", "Askar FRA400", "Sky-Watcher Esprit 100ED",
        } | ({equipment} if equipment else set()) | {str(w.get("telescope")).strip() for w in self.web_catalog if w.get("telescope")})
        filter_opts = sorted({
            "Duo-Band", "Duo-Band_Starless", "Astro", "IR-Cut", "UV/IR Cut",
            "Optolong L-eNhance", "Optolong L-eXtreme", "RGB", "Ha", "OIII", "Broadband / Mixed"
        } | {str(w.get("filter")).strip() for w in self.web_catalog if w.get("filter")})

        candidate_files = []
        if session_obj:
            linked_eds = _sorted_linked_edits(session_obj)
            for idx_e, ed_ref in enumerate(linked_eds, 1):
                fp = ed_ref["file_path"]
                is_up = ed_ref.get("match_status") == "UPLOADED_SESSION"
                up_tag = "✓ Uploaded" if is_up else "Ready to Upload"
                dt_txt = ed_ref.get("date_iso") or "Edited"
                candidate_files.append({
                    "path": fp,
                    "edited_key": ed_ref.get("edited_key", ""),
                    "is_uploaded": is_up,
                    "status_short": up_tag,
                    "source": "edited",
                    "label": f"✨ Edit #{idx_e} [{up_tag}]: {os.path.basename(fp)} ({dt_txt})",
                })
            ws_cands = [ws for ws in (session_obj.get("linked_wizardstacks") or []) if os.path.isfile(ws)]
            ws_cands.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            for ws in ws_cands:
                candidate_files.append({
                    "path": ws,
                    "edited_key": "",
                    "is_uploaded": False,
                    "status_short": "Stacked",
                    "source": "stack",
                    "label": f"📚 Stack: {os.path.basename(ws)}",
                })
            if session_obj.get("master_fits") and os.path.isfile(session_obj["master_fits"]):
                candidate_files.append({
                    "path": session_obj["master_fits"],
                    "edited_key": "",
                    "is_uploaded": False,
                    "status_short": "Raw Master",
                    "source": "raw_master",
                    "label": f"🔭 Raw Master: {os.path.basename(session_obj['master_fits'])}",
                })

        return {
            "ok": True,
            "session_key": session_key or "",
            "file_path": chosen_file or "",
            "file_name": os.path.basename(chosen_file) if chosen_file else "",
            "file_size_mb": file_size_mb,
            "file_source": file_source,
            "source_badge": source_badge,
            "is_raster": is_raster,
            "preview_path": preview_file or "",
            "preview_name": os.path.basename(preview_file) if preview_file else "",
            "candidate_files": candidate_files,
            "metadata": {
                "title": title,
                "equipment": equipment,
                "filter": filt,
                "object_type": obj_type,
                "constellation": constellation,
                "instrument": instrument,
                "exposure": exposure,
                "date_obs": date_obs,
                "focal_length": focal_len,
                "plate_hint": plate_hint,
                "is_private": "0",
            },
            "known_equipment": eq_opts,
            "known_filters": filter_opts,
        }

    def start_upload_to_nebulocity(self, payload):
        """Validate upload request and launch background chunked uploader to nebulocity.space."""
        if self.upload_progress.get("active"):
            return {"ok": False, "error": "An upload is already in progress."}

        auth_user = self.settings.get("auth_user")
        auth_cookie = self.settings.get("auth_cookie")
        if not auth_user or not auth_cookie:
            return {
                "ok": False,
                "needs_auth": True,
                "error": "Please sign in to your Nebulocity account first before uploading.",
            }

        file_path = str(payload.get("file_path") or "").strip()
        if not file_path or not os.path.isfile(file_path):
            return {"ok": False, "error": "Selected observation file does not exist on disk."}

        ext = os.path.splitext(file_path)[1].lower()
        if ext not in (".fits", ".fit", ".fts", ".fz", ".tif", ".tiff", ".png", ".jpg", ".jpeg"):
            return {"ok": False, "error": f"Unsupported file format ({ext}). Use FITS, TIFF, PNG, or JPG."}

        total_bytes = os.path.getsize(file_path)
        self.upload_progress = {
            "active": True,
            "percent": 2,
            "uploaded_mb": 0.0,
            "total_mb": round(total_bytes / (1024.0 * 1024.0), 2),
            "status": "uploading",
            "message": f"Preparing to upload {os.path.basename(file_path)}...",
            "error": None,
            "needs_auth": False,
            "item": None,
        }

        t = threading.Thread(target=self._upload_worker, args=(dict(payload),), daemon=True)
        t.start()
        return {"ok": True}

    def _upload_worker(self, payload):
        website_url = (self.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
        upload_url = website_url + "/api/upload.php"
        cookie = self.settings.get("auth_cookie")
        file_path = str(payload.get("file_path") or "").strip()
        preview_path = str(payload.get("preview_path") or "").strip()

        try:
            total_size = os.path.getsize(file_path)
            filename = os.path.basename(file_path)
            ext = os.path.splitext(filename)[1].lower()
            is_raster = ext in (".tif", ".tiff", ".png", ".jpg", ".jpeg")
            upload_id = f"desk_{int(time.time())}_{uuid.uuid4().hex[:8]}"
            CHUNK_SIZE = 4 * 1024 * 1024  # 4 MB chunks

            offset = 0
            chunk_idx = 0
            total_chunks = max(1, (total_size + CHUNK_SIZE - 1) // CHUNK_SIZE)

            with open(file_path, "rb") as f:
                while offset < total_size:
                    f.seek(offset)
                    chunk_bytes = f.read(CHUNK_SIZE)
                    if not chunk_bytes:
                        break

                    chunk_idx += 1
                    self.upload_progress["status"] = "uploading"
                    self.upload_progress["message"] = (
                        f"Uploading chunk {chunk_idx}/{total_chunks} "
                        f"({offset / (1024*1024):.1f} / {total_size / (1024*1024):.1f} MB)..."
                    )

                    # Retry transient chunk failures up to 2 times
                    last_err = None
                    chunk_ok = False
                    for attempt in range(3):
                        status_code, resp = post_multipart_form(
                            upload_url,
                            fields={
                                "upload_action": "chunk",
                                "upload_id": upload_id,
                                "chunk_offset": str(offset),
                                "total_size": str(total_size),
                            },
                            files=[("chunk_data", filename, chunk_bytes, "application/octet-stream")],
                            cookie=cookie,
                            timeout=120,
                        )
                        if status_code == 401:
                            with self._state_lock:
                                self.settings["auth_cookie"] = None
                                save_settings(self.settings)
                            self.upload_progress["needs_auth"] = True
                            raise RuntimeError("Your Nebulocity login session expired. Please sign in again.")
                        if status_code in (200, 201) and resp.get("success"):
                            offset = int(resp.get("received_bytes", offset + len(chunk_bytes)))
                            chunk_ok = True
                            break
                        last_err = resp.get("error") or f"HTTP {status_code}"
                        time.sleep(0.8)

                    if not chunk_ok:
                        raise RuntimeError(f"Chunk upload failed: {last_err}")

                    pct = min(90, int((offset / max(1, total_size)) * 90))
                    self.upload_progress["percent"] = max(2, pct)
                    self.upload_progress["uploaded_mb"] = round(offset / (1024.0 * 1024.0), 2)

            # Finalize on server (WCS parse / ASTAP auto-solve / thumbnail generation)
            self.upload_progress["status"] = "processing"
            self.upload_progress["percent"] = 93
            self.upload_progress["message"] = (
                "Finalizing on server & auto plate-solving with ASTAP..."
                if is_raster else
                "Finalizing on server & generating WCS preview..."
            )

            final_fields = {
                "upload_action": "finalize",
                "upload_id": upload_id,
                "filename": filename,
                "total_size": str(total_size),
                "title": str(payload.get("title") or "").strip(),
                "equipment": str(payload.get("equipment") or "").strip(),
                "filter": str(payload.get("filter") or "").strip(),
                "object_type": str(payload.get("object_type") or "").strip(),
                "constellation": str(payload.get("constellation") or "").strip(),
                "instrument": str(payload.get("instrument") or "").strip(),
                "exposure": str(payload.get("exposure") or "").strip(),
                "date_obs": str(payload.get("date_obs") or "").strip(),
                "focal_length": str(payload.get("focal_length") or "").strip(),
                "plate_hint": str(payload.get("plate_hint") or "").strip(),
                "is_private": "1" if str(payload.get("is_private") or "0") in ("1", "true", "True") else "0",
            }

            final_files = []
            if preview_path and os.path.isfile(preview_path) and not is_raster:
                ctype, _ = mimetypes.guess_type(preview_path)
                with open(preview_path, "rb") as pf:
                    final_files.append((
                        "preview_image",
                        os.path.basename(preview_path),
                        pf.read(),
                        ctype or "image/jpeg",
                    ))

            status_code, res = post_multipart_form(
                upload_url,
                fields=final_fields,
                files=final_files,
                cookie=cookie,
                timeout=300,
            )

            if status_code == 401:
                with self._state_lock:
                    self.settings["auth_cookie"] = None
                    save_settings(self.settings)
                self.upload_progress["needs_auth"] = True
                raise RuntimeError("Your Nebulocity login session expired. Please sign in again.")
            if not res.get("success") or not res.get("item"):
                raise RuntimeError(res.get("error") or f"Server processing failed (HTTP {status_code}).")

            uploaded_item = res["item"]
            obs_title = uploaded_item.get("title") or filename
            solve_note = ""

            # Run on-server plate solving to verify and calibrate Sky Map placement
            obs_id = uploaded_item.get("id")
            if obs_id:
                self.upload_progress["percent"] = 95
                self.upload_progress["message"] = "Plate-solving on server to verify Sky Map placement..."
                ps_url = website_url + "/api/plate_solve.php"
                ps_status, ps_res = post_json_request(
                    ps_url,
                    {
                        "action": "start",
                        "id": obs_id,
                        "hint": final_fields.get("plate_hint") or "",
                        "mode": "auto",
                    },
                    cookie=cookie,
                    timeout=120,
                )
                if ps_status == 200 and isinstance(ps_res, dict) and ps_res.get("success") and ps_res.get("solved"):
                    if isinstance(ps_res.get("item"), dict):
                        uploaded_item = ps_res["item"]
                        obs_title = uploaded_item.get("title") or obs_title
                    solver_name = ps_res.get("solver") or "ASTAP"
                    dur = ps_res.get("duration")
                    mirrored_txt = " & unmirrored" if ps_res.get("was_mirrored") else ""
                    dur_txt = f" in {dur}s" if dur else ""
                    solve_note = f" — Plate-solved{mirrored_txt} via {solver_name}{dur_txt}"
                else:
                    ps_err = (ps_res.get("error") if isinstance(ps_res, dict) else None) or f"HTTP {ps_status}"
                    solve_note = f" (Uploaded, but plate-solving did not succeed: {ps_err})"

            # Refresh desktop catalog match state
            self.upload_progress["percent"] = 98
            self.upload_progress["message"] = "Syncing desktop catalog..."
            self.rescan()

            final_msg = f"Uploaded '{obs_title}'{solve_note}!"
            self.upload_progress.update({
                "active": False,
                "percent": 100,
                "status": "done",
                "message": final_msg,
                "error": None,
                "item": uploaded_item,
            })
        except Exception as e:
            self.upload_progress.update({
                "active": False,
                "status": "error",
                "error": str(e),
                "message": f"Upload failed: {e}",
            })

    def get_preview_path(self, s):
        for k in ("thumb_path", "master_png"):
            p = s.get(k)
            if p and os.path.isfile(p):
                return p
        if s.get("restacked_folder"):
            cand = os.path.join(s["restacked_folder"], "stacked.jpg")
            if os.path.isfile(cand):
                return cand
        return None

    def get_tile_preview_source(self, s):
        """Prefer stacked or edited output in the edits folder for session tiles; fall back to raw session preview."""
        img_exts = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
        fits_exts = (".fits", ".fit", ".fts")

        for ed in (s.get("linked_edited_files") or []):
            pv = ed.get("preview_path")
            if pv and os.path.isfile(pv):
                return ("file", pv)
            fp = ed.get("file_path")
            if fp and os.path.isfile(fp):
                fl = fp.lower()
                if fl.endswith(img_exts):
                    return ("file", fp)
                if fl.endswith(fits_exts):
                    return ("fits", fp)

        for ws_path in (s.get("linked_wizardstacks") or []):
            if not (ws_path and os.path.isfile(ws_path)):
                continue
            ws_stem = os.path.splitext(ws_path)[0]
            for ext in img_exts:
                cand = ws_stem + ext
                if os.path.isfile(cand):
                    return ("file", cand)
            return ("fits", ws_path)

        p = self.get_preview_path(s)
        if p and os.path.isfile(p):
            return ("file", p)
        fp = self.orientation_analyzer.get_representative_fits(s)
        if fp and os.path.isfile(fp):
            return ("fits", fp)
        return None

    def render_fits_thumbnail(self, fits_path, max_dim=480):
        """Render a stretched JPEG thumbnail from a FITS frame (cached by path + mtime)."""
        if not (HAS_ASTROPY and HAS_PIL and fits_path and os.path.isfile(fits_path)):
            return None
        try:
            mtime = os.path.getmtime(fits_path)
        except OSError:
            return None

        cache_key = (os.path.normcase(os.path.abspath(fits_path)), mtime, max_dim)
        with self._cache_lock:
            cached = self._fits_thumb_cache.get(cache_key)
        if cached is not None:
            return cached

        try:
            data = None
            with fits.open(fits_path, memmap=False) as hdul:
                for hdu in hdul:
                    if hdu.data is not None and getattr(hdu.data, "ndim", 0) >= 2:
                        data = hdu.data
                        break
            if data is None:
                return None

            if data.ndim == 3:
                if data.shape[0] in (3, 4) and data.shape[1] > 16 and data.shape[2] > 16:
                    arr = np.transpose(data[:3, :, :], (1, 2, 0))
                elif data.shape[2] >= 3:
                    arr = data[:, :, :3]
                else:
                    arr = data[0]
            elif data.ndim > 3:
                arr = np.squeeze(data)
                if arr.ndim > 2:
                    arr = arr[0]
            else:
                arr = data

            h, w = arr.shape[:2]
            step = max(1, max(h, w) // max_dim)
            if step > 1:
                arr = arr[::step, ::step]

            arr = np.asarray(arr, dtype=np.float32)
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
            fname_low = os.path.basename(fits_path).lower()
            arr_min = float(arr.min())
            arr_max = float(arr.max())
            p99 = float(np.percentile(arr, 99.0))
            is_already_stretched = (
                "wizardstack" not in fname_low
                and arr_min >= -0.05
                and 0.85 <= arr_max <= 1.05
                and p99 >= 0.08
            )
            if is_already_stretched:
                u8 = np.clip(arr * 255.0, 0.0, 255.0).astype(np.uint8)
            else:
                low = float(np.percentile(arr, 15.0))
                high = float(np.percentile(arr, 99.6))
                if high <= low:
                    high = low + 1.0
                norm = np.clip((arr - low) / (high - low), 0.0, 1.0)
                stretched = np.arcsinh(norm * 10.0) / np.arcsinh(10.0)
                u8 = np.clip(stretched * 255.0, 0.0, 255.0).astype(np.uint8)

            mode = "RGB" if u8.ndim == 3 else "L"
            img = Image.fromarray(u8, mode=mode)
            if mode == "L":
                img = img.convert("RGB")
            resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
            img.thumbnail((max_dim, max_dim), resample)

            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=86)
            jpeg_bytes = buf.getvalue()
            with self._cache_lock:
                if len(self._fits_thumb_cache) > 120:
                    self._fits_thumb_cache.clear()
                self._fits_thumb_cache[cache_key] = jpeg_bytes
            return jpeg_bytes
        except Exception:
            return None

    def get_target_edited_subfolder(self, session):
        """
        Return or create a session-differentiated target subfolder inside the primary Edited Photos folder.
        Includes the capture date (and Combined session count/range for multi-session stacks)
        so multiple nights or combined stacks of the same target stay organized in separate folders.
        """
        edited_folders = self.settings.get("edited_folders") or [_default_edits_dir()]
        base_edited = edited_folders[0]
        # Reuse existing subfolder only if it was already matched specifically to THIS session (date & combined-aware)
        if session.get("linked_edited_files"):
            return session["linked_edited_files"][0]["folder_path"]
        if session.get("linked_wizardstacks"):
            return os.path.dirname(session["linked_wizardstacks"][0])

        target_name = session.get("catalog_code") or session.get("raw_target") or "Target"
        target_name = re.sub(r'[<>:"/\\|?*]', "_", target_name).strip()

        if session.get("is_combined"):
            consts = session.get("constituent_sessions") or []
            c_dates = sorted([
                (cs.get("obs_night") or (cs.get("date_iso") or "")[:10])
                for cs in consts
                if (cs.get("obs_night") or (cs.get("date_iso") or "")[:10])
            ])
            if c_dates:
                date_part = f"{c_dates[0]}_to_{c_dates[-1]}" if c_dates[0] != c_dates[-1] else c_dates[0]
            else:
                m_d = re.findall(r"\d{4}-\d{2}-\d{2}", session.get("date_iso") or "")
                if len(m_d) >= 2 and m_d[0] != m_d[-1]:
                    date_part = f"{m_d[0]}_to_{m_d[-1]}"
                elif m_d:
                    date_part = m_d[0]
                else:
                    date_part = datetime.now().strftime("%Y-%m-%d")
            cnt = session.get("constituent_count") or len(consts)
            comb_tag = f"Combined ({cnt} Sessions)" if cnt > 0 else "Combined"
            folder_label = f"{target_name} - {comb_tag} - {date_part}"
        else:
            cap_date = (session.get("obs_night") or "").strip()
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", cap_date):
                m_d = re.search(r"(\d{4}-\d{2}-\d{2})", session.get("date_iso") or "")
                cap_date = m_d.group(1) if m_d else "Unknown_Date"
            folder_label = f"{target_name} - {cap_date}"

        folder_label = re.sub(r'[<>:"/\\|?*]', "_", folder_label).strip()
        target_dir = os.path.join(base_edited, folder_label)
        os.makedirs(target_dir, exist_ok=True)
        return target_dir

    def ensure_stacker_runtime(self, stacker_exe):
        """
        Maintain a synced, unpacked PyInstaller runtime directory (.stacker_runtime)
        for the currently installed StackingWizard.exe, with an internal Tcl/Tk hook
        (_tk_data/tk.tcl) that allows Nebulocity Desktop to pass NEBULOCITY_AUTOLOAD_FOLDER
        directly into StackingWizard without any button click or folder picker dialog.
        Automatically re-extracts whenever StackingWizard.exe is updated!
        """
        runtime_dir = str(APP_DIR / ".stacker_runtime")
        stamp_file = os.path.join(runtime_dir, "version_stamp.json")
        tk_tcl_path = os.path.join(runtime_dir, "_tk_data", "tk.tcl")

        st = os.stat(stacker_exe)
        expected_stamp = {
            "exe_path": os.path.abspath(stacker_exe),
            "size_bytes": st.st_size,
            "mtime": int(st.st_mtime),
            "hook_version": 2,
        }

        needs_extract = True
        if os.path.isfile(stamp_file) and os.path.isfile(tk_tcl_path):
            try:
                with open(stamp_file, "r", encoding="utf-8") as f:
                    cur_stamp = json.load(f)
                if cur_stamp == expected_stamp:
                    needs_extract = False
            except Exception:
                needs_extract = True

        if needs_extract:
            os.makedirs(runtime_dir, exist_ok=True)
            with open(stacker_exe, "rb") as f:
                data = f.read()

            cookie_pos = data.rfind(b"MEI\x0c\x0b\x0a\x0b\x0e")
            if cookie_pos < 0:
                raise RuntimeError("Could not locate PyInstaller CArchive in StackingWizard.exe")

            _mag, pkg_len, toc_off, toc_len, _pyver = struct.unpack("!8sIIii", data[cookie_pos:cookie_pos + 24])
            pkg_start = cookie_pos + 88 - pkg_len
            toc_pos = pkg_start + toc_off
            toc_end = toc_pos + toc_len

            p = toc_pos
            while p < toc_end:
                elen, dpos, dlen, _ulen, cflag, tcode = struct.unpack("!IIIIBb", data[p:p + 18])
                name = data[p + 18:p + elen].rstrip(b"\x00").decode("utf-8", "replace")
                p += elen
                if chr(tcode) in ("b", "x"):
                    out_path = os.path.join(runtime_dir, name.replace("/", os.sep))
                    os.makedirs(os.path.dirname(out_path), exist_ok=True)
                    raw = data[pkg_start + dpos:pkg_start + dpos + dlen]
                    if cflag == 1:
                        raw = zlib.decompress(raw)
                    with open(out_path, "wb") as out_f:
                        out_f.write(raw)

        # Ensure the Nebulocity auto-folder Tcl hook is present in _tk_data/tk.tcl
        if os.path.isfile(tk_tcl_path):
            with open(tk_tcl_path, "r", encoding="utf-8", errors="replace") as f:
                tcl_src = f.read()
            if "# Nebulocity Desktop Auto-Folder Hook" in tcl_src:
                tcl_src = tcl_src.split("# Nebulocity Desktop Auto-Folder Hook")[0].rstrip() + "\n"
            tcl_hook = """
# Nebulocity Desktop Auto-Folder Hook
if {[info exists ::env(NEBULOCITY_AUTOLOAD_FOLDER)] && $::env(NEBULOCITY_AUTOLOAD_FOLDER) ne ""} {
    catch {rename ::tk_chooseDirectory ::_nebulocity_orig_tk_chooseDirectory}
    proc ::tk_chooseDirectory {args} {
        if {[info exists ::env(NEBULOCITY_AUTOLOAD_FOLDER)] && $::env(NEBULOCITY_AUTOLOAD_FOLDER) ne ""} {
            set d $::env(NEBULOCITY_AUTOLOAD_FOLDER)
            unset -nocomplain ::env(NEBULOCITY_AUTOLOAD_FOLDER)
            return $d
        }
        if {[info commands ::_nebulocity_orig_tk_chooseDirectory] ne ""} {
            return [uplevel 1 ::_nebulocity_orig_tk_chooseDirectory $args]
        }
        return ""
    }
    proc ::_nebulocity_find_and_click {w} {
        foreach ch [winfo children $w] {
            if {![catch {set txt [$ch cget -text]}]} {
                if {[string match "*night*folder*" $txt] || [string match "*Choose the night*" $txt]} {
                    set escript [bind $ch <Enter>]
                    set rscript [bind $ch <ButtonRelease-1>]
                    if {[regexp {([0-9a-zA-Z_]+_on_enter)} $escript -> ecmd] && [regexp {([0-9a-zA-Z_]+_on_release)} $rscript -> rcmd]} {
                        catch {$ecmd}
                        catch {$rcmd}
                        return 1
                    }
                }
            }
            if {[::_nebulocity_find_and_click $ch]} {
                return 1
            }
        }
        return 0
    }
    proc ::_nebulocity_poll {{tries 40}} {
        if {![info exists ::env(NEBULOCITY_AUTOLOAD_FOLDER)] || $::env(NEBULOCITY_AUTOLOAD_FOLDER) eq ""} {
            return
        }
        if {[::_nebulocity_find_and_click .]} {
            return
        }
        if {$tries > 0} {
            after 200 [list ::_nebulocity_poll [expr {$tries - 1}]]
        }
    }
    after 400 ::_nebulocity_poll
}
"""
            with open(tk_tcl_path, "w", encoding="utf-8") as f:
                f.write(tcl_src + tcl_hook)

            with open(stamp_file, "w", encoding="utf-8") as f:
                json.dump(expected_stamp, f, indent=2)

        return runtime_dir

    def _match_calibration_for_params(self, cand_roots, raw_dir, is_wide, exp_sec, gain_val, filt_low, target_temp):
        """Match Bias, Flat, and Dark FITS frames for one observing parameter set across DWARF & standard rigs."""
        result = {"biases": [], "darks": [], "flats": []}
        cam_dir = "cam_1" if is_wide else "cam_0"
        cam_prefix = "wide" if is_wide else "tele"
        fits_exts = (".fits", ".fit", ".fts")

        # 1. Bias & Flat & Master Dark from DWARF CALI_FRAME
        for root in cand_roots:
            cali_dir = os.path.join(root, "CALI_FRAME")
            if not os.path.isdir(cali_dir):
                continue

            if not result["biases"]:
                bias_cam = os.path.join(cali_dir, "bias", cam_dir)
                if os.path.isdir(bias_cam):
                    result["biases"] = sorted(
                        os.path.join(bias_cam, f)
                        for f in os.listdir(bias_cam)
                        if f.lower().endswith(fits_exts) and os.path.isfile(os.path.join(bias_cam, f))
                    )

            if not result["flats"]:
                flat_cam = os.path.join(cali_dir, "flat", cam_dir)
                if os.path.isdir(flat_cam):
                    all_flats = sorted(
                        os.path.join(flat_cam, f)
                        for f in os.listdir(flat_cam)
                        if f.lower().endswith(fits_exts) and os.path.isfile(os.path.join(flat_cam, f))
                    )
                    ir_flats = [p for p in all_flats if re.search(r"_ir_\d+\.(?:fits?|fts)$", os.path.basename(p), re.I)]
                    if ir_flats:
                        ir_idx = None
                        if "duo" in filt_low or "lp" in filt_low:
                            ir_idx = "2"
                        elif "astro" in filt_low:
                            ir_idx = "1"
                        elif any(tok in filt_low for tok in ("vis", "uv", "ir-cut", "ircut")):
                            ir_idx = "0"
                        if ir_idx is not None:
                            matched_fl = [
                                p for p in ir_flats
                                if re.search(rf"_ir_{ir_idx}\.(?:fits?|fts)$", os.path.basename(p), re.I)
                            ]
                            if matched_fl:
                                result["flats"] = matched_fl
                    elif all_flats:
                        result["flats"] = all_flats

            if not result["darks"] and exp_sec is not None:
                dark_cam = os.path.join(cali_dir, "dark", cam_dir)
                if os.path.isdir(dark_cam):
                    cands = []
                    for f in sorted(os.listdir(dark_cam)):
                        if not f.lower().endswith(fits_exts):
                            continue
                        fp = os.path.join(dark_cam, f)
                        if not os.path.isfile(fp):
                            continue
                        m = re.search(r"exp_([0-9.]+)_gain_(\d+)", f, re.I)
                        if not m:
                            continue
                        f_exp = float(m.group(1))
                        f_gain = int(m.group(2))
                        if abs(f_exp - exp_sec) > 0.05:
                            continue
                        if gain_val is not None and f_gain != gain_val:
                            continue
                        tm = re.search(r"_(-?\d+)C(?:_|$|\.)", f, re.I)
                        f_temp = float(tm.group(1)) if tm else None
                        cands.append((fp, f_temp))
                    if cands:
                        if target_temp is not None and any(t is not None for _, t in cands):
                            with_temp = [(fp, t) for fp, t in cands if t is not None]
                            best_diff = min(abs(t - target_temp) for _, t in with_temp)
                            result["darks"] = [fp for fp, t in with_temp if abs(t - target_temp) <= best_diff + 0.01]
                        else:
                            result["darks"] = [fp for fp, _ in cands]

        # 2. Fallback to raw DWARF_DARK sub-frames
        if not result["darks"] and exp_sec is not None:
            for root in cand_roots:
                dd_dir = os.path.join(root, "DWARF_DARK")
                if not os.path.isdir(dd_dir):
                    continue
                folder_cands = []
                for entry in os.scandir(dd_dir):
                    if not entry.is_dir():
                        continue
                    en = entry.name.lower()
                    if not en.startswith(f"{cam_prefix}_exp_"):
                        continue
                    m = re.search(r"_exp_([0-9.]+)_gain_(\d+)", en, re.I)
                    if not m:
                        continue
                    if abs(float(m.group(1)) - exp_sec) > 0.05:
                        continue
                    if gain_val is not None and int(m.group(2)) != gain_val:
                        continue
                    files = sorted(
                        os.path.join(entry.path, f)
                        for f in os.listdir(entry.path)
                        if f.lower().endswith(fits_exts) and os.path.isfile(os.path.join(entry.path, f))
                    )
                    if not files:
                        continue
                    temps = []
                    for fp in files:
                        tm = re.search(r"_(-?\d+)C\.(?:fits?|fts)$", os.path.basename(fp), re.I)
                        if tm:
                            temps.append(float(tm.group(1)))
                    avg_temp = (sum(temps) / len(temps)) if temps else None
                    folder_cands.append((files, avg_temp))
                if folder_cands:
                    if target_temp is not None and any(t is not None for _, t in folder_cands):
                        with_t = [(fls, t) for fls, t in folder_cands if t is not None]
                        with_t.sort(key=lambda x: abs(x[1] - target_temp))
                        result["darks"] = with_t[0][0]
                    else:
                        result["darks"] = folder_cands[0][0]
                    break

        # 3. Standard calibration folders for Seestar / ASIAIR / N.I.N.A. / Siril / generic rigs
        std_roots = [raw_dir] + [r for r in cand_roots if r != raw_dir]
        std_map = {
            "biases": ("biases", "bias"),
            "flats": ("flats", "flat"),
            "darks": ("darks", "dark"),
        }
        for cal_kind, dir_names in std_map.items():
            if result[cal_kind]:
                continue
            for root in std_roots:
                if not os.path.isdir(root):
                    continue
                for dname in dir_names:
                    for variant in (dname, dname.capitalize(), dname.upper()):
                        cdir = os.path.join(root, variant)
                        if not os.path.isdir(cdir):
                            continue
                        files = sorted(
                            os.path.join(cdir, f)
                            for f in os.listdir(cdir)
                            if f.lower().endswith(fits_exts) and os.path.isfile(os.path.join(cdir, f))
                        )
                        if files:
                            result[cal_kind] = files
                            break
                    if result[cal_kind]:
                        break
                if result[cal_kind]:
                    break

        return result

    def find_matching_calibration_files(self, session_obj, raw_dir):
        """
        Locate matching Bias, Flat, and Dark FITS files for the given session
        (aggregating across all constituent sessions for Combined stacks).
        """
        result = {"biases": [], "darks": [], "flats": []}
        if not session_obj:
            return result

        cand_roots = []
        base_roots = [
            os.path.dirname(raw_dir),
            os.path.dirname(os.path.dirname(raw_dir)),
            *(self.settings.get("scan_folders") or []),
        ]
        for cs in (session_obj.get("constituent_sessions") or []):
            cs_dir = cs.get("folder_path") or cs.get("session_key")
            if cs_dir:
                base_roots.append(cs_dir)
                base_roots.append(os.path.dirname(cs_dir))
                base_roots.append(os.path.dirname(os.path.dirname(cs_dir)))
        for r in base_roots:
            if r and os.path.isdir(r):
                nr = os.path.normpath(r)
                if nr not in cand_roots:
                    cand_roots.append(nr)

        kind_up = str(session_obj.get("session_kind") or "").upper()
        fname_up = str(session_obj.get("folder_name") or "").upper()
        is_wide = ("WIDE" in kind_up) or ("_WIDE_" in fname_up)

        def _parse_params(obj, fallback_obj):
            exp_s = None
            raw_exp = obj.get("exp_sec") if obj.get("exp_sec") is not None else (obj.get("exp_str") or fallback_obj.get("exp_str"))
            try:
                ev = float(str(raw_exp or "").strip())
                if ev > 0:
                    exp_s = ev
            except Exception:
                pass
            g_val = None
            raw_g = obj.get("gain") if obj.get("gain") is not None else fallback_obj.get("gain")
            try:
                if raw_g is not None and str(raw_g).strip() not in ("", "—"):
                    g_val = int(round(float(raw_g)))
            except Exception:
                pass
            f_low = str(obj.get("filter") or fallback_obj.get("filter") or "").strip().lower()
            mn = obj.get("min_temp") if obj.get("min_temp") is not None else fallback_obj.get("min_temp")
            mx = obj.get("max_temp") if obj.get("max_temp") is not None else fallback_obj.get("max_temp")
            t_temp = None
            try:
                if mn is not None and mx is not None:
                    t_temp = (float(mn) + float(mx)) / 2.0
                elif mn is not None:
                    t_temp = float(mn)
            except Exception:
                pass
            return (exp_s, g_val, f_low, t_temp)

        param_sets = []
        if session_obj.get("is_combined") and session_obj.get("constituent_sessions"):
            seen_p = set()
            for cs in session_obj["constituent_sessions"]:
                p = _parse_params(cs, session_obj)
                if p not in seen_p:
                    seen_p.add(p)
                    param_sets.append(p)
        if not param_sets:
            param_sets.append(_parse_params(session_obj, session_obj))

        seen_files = {"biases": set(), "darks": set(), "flats": set()}
        for exp_sec, gain_val, filt_low, target_temp in param_sets:
            matched = self._match_calibration_for_params(
                cand_roots, raw_dir, is_wide, exp_sec, gain_val, filt_low, target_temp
            )
            for k in ("biases", "darks", "flats"):
                for fp in matched.get(k) or []:
                    norm_fp = os.path.normcase(os.path.abspath(fp))
                    if norm_fp not in seen_files[k]:
                        seen_files[k].add(norm_fp)
                        result[k].append(fp)

        return result

    def prepare_clean_stacker_folder(self, raw_dir, session_obj=None):
        """
        Create a zero-disk-space NTFS hardlink staging folder for raw_dir that excludes
        DWARF's autostacked master FITS (stacked*.fits) and rejected frames (failed_*.fits),
        preserving the exact folder name so StackingWizard detects the right target & date,
        and links matching Bias, Flat, and Dark calibration frames into biases/flats/darks.
        """
        raw_dir = os.path.abspath(raw_dir)
        raw_drive = os.path.splitdrive(raw_dir)[0].upper()
        app_drive = os.path.splitdrive(str(APP_DIR))[0].upper()

        if raw_drive == app_drive:
            stage_root = str(APP_DIR / ".stacker_runtime" / "session_stage")
        else:
            stage_root = os.path.join(os.path.dirname(raw_dir), ".nebulocity_stage")

        # Isolate each session inside a deterministic hash bucket so concurrent
        # AstroStacker runs on other sessions do not delete each other's hardlinks.
        bucket = f"{zlib.crc32(raw_dir.lower().encode('utf-8')) & 0xFFFFFFFF:08x}"
        stage_bucket = os.path.join(stage_root, bucket)
        if os.path.isdir(stage_bucket):
            shutil.rmtree(stage_bucket, ignore_errors=True)

        # Best-effort cleanup of abandoned staging buckets older than 24 hours
        try:
            if os.path.isdir(stage_root):
                cutoff = time.time() - 86400.0
                for entry in os.scandir(stage_root):
                    if entry.is_dir() and entry.name != bucket and entry.stat().st_mtime < cutoff:
                        shutil.rmtree(entry.path, ignore_errors=True)
        except Exception:
            pass

        stage_dir = os.path.join(stage_bucket, os.path.basename(raw_dir))
        os.makedirs(stage_dir, exist_ok=True)

        linked_count = 0
        skipped_stacked = 0
        for root, dirs, files in os.walk(raw_dir):
            dirs[:] = [
                d for d in dirs
                if not d.startswith(".")
                and d.lower() not in _CAL_DIR_NAMES
                and not d.lower().startswith(("wizard_stack", "restacked_"))
            ]
            rel = os.path.relpath(root, raw_dir)
            target_root = stage_dir if rel == "." else os.path.join(stage_dir, rel)
            for fname in files:
                fl = fname.lower()
                if not fl.endswith((".fits", ".fit", ".fts")):
                    continue
                # Skip autostacked masters and rejected/calibration frames
                if fl.startswith(("stacked", "failed_", "finalstackedmaster", "masterlight")) or "wizardstack" in fl:
                    if fl.startswith(("stacked", "finalstackedmaster", "masterlight")):
                        skipped_stacked += 1
                    continue
                os.makedirs(target_root, exist_ok=True)
                src_file = os.path.join(root, fname)
                dst_file = os.path.join(target_root, fname)
                try:
                    os.link(src_file, dst_file)
                    linked_count += 1
                except Exception:
                    pass

        cal_counts = {"biases": 0, "darks": 0, "flats": 0}
        if linked_count > 0 and session_obj:
            cal_files = self.find_matching_calibration_files(session_obj, raw_dir)
            for cal_kind in ("biases", "darks", "flats"):
                flist = cal_files.get(cal_kind) or []
                if not flist:
                    continue
                cal_dir = os.path.join(stage_dir, cal_kind)
                os.makedirs(cal_dir, exist_ok=True)
                for src_cal in flist:
                    dst_cal = os.path.join(cal_dir, os.path.basename(src_cal))
                    if os.path.exists(dst_cal):
                        continue
                    try:
                        os.link(src_cal, dst_cal)
                        cal_counts[cal_kind] += 1
                    except Exception:
                        try:
                            shutil.copy2(src_cal, dst_cal)
                            cal_counts[cal_kind] += 1
                        except Exception:
                            pass

        if linked_count > 0:
            return stage_dir, linked_count, skipped_stacked, cal_counts
        return raw_dir, 0, 0, cal_counts

    def launch_astrostacker(self, session_key=None):
        """
        Launch StackingWizard.exe (AstroStacker) and automatically load the selected raw
        telescope session folder into "The Pile" without any button click or folder dialog,
        automatically excluding DWARF's autostacked FITS file and attaching matching
        biases, darks, and flats!
        """
        stacker_exe = self.settings.get("stacker_exe") or _default_tool_path("StackingWizard.exe")
        if not stacker_exe or not os.path.isfile(stacker_exe):
            at_part = f" at:\n{stacker_exe}" if stacker_exe else "."
            return {"ok": False, "error": f"AstroStacker executable not found{at_part}\nPlease configure its path or click 'Download / Update' in Settings."}

        s = self.session_by_key.get(session_key) if session_key else None
        fallback_scan = (self.settings.get("scan_folders") or [os.path.expanduser("~")])[0]
        raw_dir = os.path.normpath(s["folder_path"] if s else fallback_scan)
        save_dir = os.path.normpath(self.get_target_edited_subfolder(s) if s else (self.settings.get("edited_folders") or [_default_edits_dir()])[0])
        editor_exe = self.settings.get("editor_exe") or _default_tool_path("AstroWizard.exe")

        autoload_dir = raw_dir
        linked_subs = 0
        skipped_stacked = 0
        cal_counts = {"biases": 0, "darks": 0, "flats": 0}
        if s and os.path.isdir(raw_dir):
            try:
                autoload_dir, linked_subs, skipped_stacked, cal_counts = self.prepare_clean_stacker_folder(raw_dir, session_obj=s)
            except Exception as e:
                print(f"Note: could not prepare clean stacker folder, falling back to raw_dir: {e}")
                autoload_dir = raw_dir

        # 1. Pre-populate StackingWizard's Roaming settings.json so it defaults to autoload_dir and saves to save_dir!
        sw_settings_dir = os.path.join(os.environ.get("APPDATA", ""), "StackingWizard")
        sw_settings_path = os.path.join(sw_settings_dir, "settings.json")
        try:
            os.makedirs(sw_settings_dir, exist_ok=True)
            sw_cfg = {}
            if os.path.isfile(sw_settings_path):
                with open(sw_settings_path, "r", encoding="utf-8") as f:
                    sw_cfg = json.load(f)
            sw_cfg["last_folder"] = autoload_dir
            sw_cfg["cache_dir"] = save_dir
            sw_cfg["last_save_dir"] = save_dir
            if os.path.isfile(editor_exe):
                sw_cfg["astrowizard_exe"] = os.path.normpath(editor_exe)
            with open(sw_settings_path, "w", encoding="utf-8") as f:
                json.dump(sw_cfg, f, indent=2)
        except Exception as e:
            print(f"Note: could not update StackingWizard settings.json: {e}")

        # 2. Ensure synced runtime cache & launch StackingWizard with NEBULOCITY_AUTOLOAD_FOLDER
        try:
            env = os.environ.copy()
            if s and os.path.isdir(autoload_dir):
                runtime_dir = self.ensure_stacker_runtime(stacker_exe)
                env["_PYI_APPLICATION_HOME_DIR"] = runtime_dir
                env["_PYI_PARENT_PROCESS_LEVEL"] = "1"
                env["_PYI_ARCHIVE_FILE"] = os.path.abspath(stacker_exe)
                env["NEBULOCITY_AUTOLOAD_FOLDER"] = autoload_dir

            proc = subprocess.Popen(
                [stacker_exe],
                cwd=save_dir if os.path.isdir(save_dir) else os.path.dirname(stacker_exe),
                env=env
            )
            with self._state_lock:
                self._watched_procs.append(proc)
            skip_note = f" (skipped {skipped_stacked} autostacked master{'s' if skipped_stacked != 1 else ''})" if skipped_stacked else ""
            cal_parts = []
            if cal_counts.get("darks"):
                cal_parts.append(f"{cal_counts['darks']} dark{'s' if cal_counts['darks'] != 1 else ''}")
            if cal_counts.get("flats"):
                cal_parts.append(f"{cal_counts['flats']} flat{'s' if cal_counts['flats'] != 1 else ''}")
            if cal_counts.get("biases"):
                cal_parts.append(f"{cal_counts['biases']} bias")
            cal_note = f" + {', '.join(cal_parts)}" if cal_parts else ""
            return {
                "ok": True,
                "message": f"Launched AstroStacker with {linked_subs or 'all'} raw sub-frames{cal_note}{skip_note}!\n• Input Raw Folder: {raw_dir}\n• Output Edited Folder: {save_dir}",
                "raw_dir": raw_dir,
                "save_dir": save_dir,
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def launch_astrowizard(self, session_key=None, edited_key=None, target_file=None):
        """
        Launch AstroWizard.exe to edit a stacked master FITS file into the Edited Photos folder.
        """
        editor_exe = self.settings.get("editor_exe") or _default_tool_path("AstroWizard.exe")
        if not editor_exe or not os.path.isfile(editor_exe):
            at_part = f" at:\n{editor_exe}" if editor_exe else "."
            return {"ok": False, "error": f"AstroWizard executable not found{at_part}\nPlease configure its path or click 'Download / Update' in Settings."}

        target_fits = None
        work_dir = (self.settings.get("edited_folders") or [_default_edits_dir()])[0]

        if edited_key and edited_key in self.edited_by_key:
            ed = self.edited_by_key[edited_key]
            work_dir = ed["folder_path"]
            target_fits = target_file or ed.get("source_wizardstack") or ed["file_path"]
        elif session_key and session_key in self.session_by_key:
            s = self.session_by_key[session_key]
            work_dir = self.get_target_edited_subfolder(s)
            if target_file == "__BLANK__":
                target_fits = None
            elif target_file and os.path.isfile(target_file):
                target_fits = target_file
            elif s.get("linked_wizardstacks"):
                target_fits = s["linked_wizardstacks"][0]
            elif s.get("master_fits") and os.path.isfile(s["master_fits"]):
                target_fits = s["master_fits"]
            elif s.get("linked_edited_files"):
                target_fits = s["linked_edited_files"][0]["file_path"]

        try:
            cmd = [editor_exe, target_fits] if (target_fits and os.path.isfile(target_fits)) else [editor_exe]
            proc = subprocess.Popen(cmd, cwd=work_dir if os.path.isdir(work_dir) else os.path.dirname(editor_exe))
            with self._state_lock:
                self._watched_procs.append(proc)
            return {
                "ok": True,
                "message": f"Launched AstroWizard!\n• Loaded Stack: {os.path.basename(target_fits) if target_fits else 'Blank Workspace'}\n• Edited Output Folder: {work_dir}",
                "target_fits": target_fits,
                "work_dir": work_dir,
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def poll_watched_processes(self):
        """Return True if any launched AstroStacker/AstroWizard process has exited since the last check."""
        exited = False
        still_running = []
        with self._state_lock:
            for p in self._watched_procs:
                if p.poll() is None:
                    still_running.append(p)
                else:
                    exited = True
            self._watched_procs = still_running
        return exited

    def check_combine_orientations(self, session_keys, reference_key=None):
        """
        Compare frame rotation & framing orientation across candidate sessions for a target.
        Uses star-triangle geometric alignment + WCS Position Angle headers.
        """
        sessions = []
        for k in (session_keys or []):
            s = self.session_by_key.get(k)
            if s:
                sessions.append(s)

        if not sessions:
            return {"ok": False, "error": "No valid sessions provided."}

        # Pick Reference session: explicit key, or session with highest valid stacked frame count
        ref_s = None
        if reference_key:
            for s in sessions:
                if s["session_key"] == reference_key:
                    ref_s = s
                    break
        if not ref_s:
            ref_s = max(sessions, key=lambda s: (
                bool(self.orientation_analyzer.get_representative_fits(s)),
                s.get("shots_stacked") or 0,
                s.get("integration_seconds") or 0.0,
            ))

        ref_feat = self.orientation_analyzer.get_session_features(ref_s)
        results = {}
        max_abs_deg = 0.0
        any_rotated = False
        any_flipped = False
        any_unresolved = False

        for s in sessions:
            sk = s["session_key"]
            if sk == ref_s["session_key"]:
                pa = ref_feat["wcs"]["pa_deg"] if (ref_feat and ref_feat.get("wcs")) else None
                results[sk] = {
                    "is_reference": True,
                    "status": "REFERENCE",
                    "delta_deg": 0.0,
                    "abs_delta_deg": 0.0,
                    "pa_deg": round(pa, 2) if pa is not None else None,
                    "shift_px": 0.0,
                    "matched_stars": len(ref_feat["pts"]) if (ref_feat and ref_feat.get("pts") is not None) else 0,
                    "method": "wcs+stars" if pa is not None else "stars",
                    "badge_text": "📐 Reference",
                    "detail": f"Anchor session (WCS PA {pa:.1f}°)" if pa is not None else "Anchor session orientation",
                }
                continue

            t_feat = self.orientation_analyzer.get_session_features(s)
            cmp_res = self.orientation_analyzer.compare_pair(ref_feat, t_feat)
            if not cmp_res.get("ok"):
                any_unresolved = True
                results[sk] = {
                    "is_reference": False,
                    "status": "UNRESOLVED",
                    "delta_deg": None,
                    "abs_delta_deg": None,
                    "badge_text": "⚪ No Star Match",
                    "detail": "Could not detect overlapping stars or WCS headers (e.g. 0 subs or off-target).",
                }
                continue

            d_deg = cmp_res["delta_deg"]
            abs_d = cmp_res["abs_delta_deg"]
            shift_px = cmp_res.get("shift_px")
            m_stars = cmp_res.get("matched_stars")
            method = cmp_res.get("method")
            if abs_d > max_abs_deg:
                max_abs_deg = abs_d

            sign_str = f"{d_deg:+.2f}°" if d_deg != 0 else "0.00°"
            shift_note = f" • Shift {shift_px:.0f}px" if shift_px is not None else ""
            star_note = f" ({m_stars} stars)" if m_stars else (" (WCS)" if method == "wcs" else "")

            if abs_d <= 3.0:
                status = "MATCH"
                badge = f"🟢 Aligned ({sign_str})"
                detail = f"Matches reference within {abs_d:.2f}°{shift_note}{star_note}"
            elif abs_d <= 15.0:
                status = "SLIGHT_ROTATION"
                any_rotated = True
                badge = f"🟡 {sign_str} Rotated"
                detail = f"Rotated {abs_d:.2f}° from reference — slight edge crop{shift_note}{star_note}"
            elif abs_d <= 150.0:
                status = "ROTATED"
                any_rotated = True
                badge = f"🟠 {sign_str} Off"
                detail = f"Rotated {abs_d:.1f}° from reference — significant corner crop{shift_note}{star_note}"
            else:
                status = "FLIPPED"
                any_flipped = True
                badge = f"🔴 Flipped ({abs_d:.1f}°)"
                detail = f"Camera/meridian rotated {abs_d:.1f}° (~180° flip vs reference){shift_note}{star_note}"

            results[sk] = {
                "is_reference": False,
                "status": status,
                "delta_deg": d_deg,
                "abs_delta_deg": abs_d,
                "shift_px": shift_px,
                "matched_stars": m_stars,
                "method": method,
                "badge_text": badge,
                "detail": detail,
            }

        if len(sessions) < 2:
            overall_status = "SINGLE"
            summary_text = "Select at least 2 sessions to compare orientations."
        elif any_flipped:
            overall_status = "WARN_FLIPPED"
            summary_text = f"Orientation flip detected: up to {max_abs_deg:.1f}° off (~180° rotated vs reference). StackingWizard can rotate frames during registration, though edge framing may differ."
        elif any_rotated:
            overall_status = "WARN_ROTATED"
            summary_text = f"Rotation offset detected: up to {max_abs_deg:.2f}° off between sessions. Combining works, with corner cropping proportional to the angle."
        elif any_unresolved and max_abs_deg == 0.0:
            overall_status = "UNRESOLVED"
            summary_text = "Some sessions lacked stacked frames or overlapping stars to verify rotation."
        else:
            overall_status = "ALIGNED"
            summary_text = f"Compared sessions are aligned within {max_abs_deg:.2f}° — ideal for clean multi-night stacking!"
            if any_unresolved:
                summary_text += " (Note: 1+ session could not be star-matched — different mosaic panel, lens, or 0 frames.)"

        return {
            "ok": True,
            "reference_key": ref_s["session_key"],
            "overall_status": overall_status,
            "max_offset_deg": round(max_abs_deg, 2),
            "summary_text": summary_text,
            "sessions": results,
        }

    def combine_sessions(self, session_keys, custom_folder_name=None, launch_stacker=False):
        """
        Combine multiple raw sessions of the same target into a unified combined session folder
        using NTFS zero-disk-space hardlinks, and track it separately from single sessions.
        """
        if not session_keys or len(session_keys) < 2:
            return {"ok": False, "error": "Please select at least 2 sessions to combine."}

        selected = []
        for k in session_keys:
            s = self.session_by_key.get(k)
            if s and os.path.isdir(s["folder_path"]):
                selected.append(s)

        if len(selected) < 2:
            return {"ok": False, "error": "At least 2 valid session folders must exist on disk to combine."}

        primary = selected[0]
        raw_target = primary.get("raw_target") or primary.get("display_name") or "Target"
        display_name = primary.get("display_name") or raw_target
        canonical_id = primary.get("canonical_id")
        cam = primary.get("camera_type", "TELE")

        scan_folders = self.settings.get("scan_folders") or []
        base_scan = scan_folders[0] if scan_folders else os.path.dirname(primary["folder_path"])
        combined_root = os.path.join(base_scan, "COMBINED")
        os.makedirs(combined_root, exist_ok=True)

        dates = []
        for s in selected:
            if s.get("date_iso") and s["date_iso"] != "Unknown Date":
                dates.append(s["date_iso"][:10])
        dates = sorted(list(set(dates)))
        date_str = f"{dates[0]}_to_{dates[-1]}" if len(dates) > 1 else (dates[0] if dates else datetime.now().strftime("%Y-%m-%d"))

        safe_target = re.sub(r'[<>:"/\\|?*]', "_", raw_target).strip()
        comb_prefix = "DWARF_COMBINED" if "dwarf" in str(primary.get("session_kind", "")).lower() else "COMBINED"
        cam_tok = re.sub(r"[^A-Za-z0-9_-]+", "_", str(cam)).strip("_") or "RIG"
        folder_label = custom_folder_name.strip() if custom_folder_name and custom_folder_name.strip() else f"{comb_prefix}_{cam_tok}_{safe_target}_{len(selected)}Sessions_{date_str}"
        folder_label = re.sub(r'[<>:"/\\|?*]', "_", folder_label).strip()

        dest_dir = os.path.join(combined_root, folder_label)
        os.makedirs(dest_dir, exist_ok=True)

        linked_count = 0
        constituent_meta = []
        best_thumb = None
        best_subs = -1

        for idx, s in enumerate(selected):
            s_dir = s["folder_path"]
            s_linked = 0
            p_thumb = self.get_preview_path(s)
            s_subs = s.get("shots_stacked") or s.get("shots_taken") or 0
            if p_thumb and s_subs > best_subs:
                best_subs = s_subs
                best_thumb = p_thumb

            for root, dirs, files in os.walk(s_dir):
                dirs[:] = [
                    d for d in dirs
                    if not d.startswith(".")
                    and d.lower() not in _CAL_DIR_NAMES
                    and not d.lower().startswith(("wizard_stack", "restacked_"))
                ]
                for fname in files:
                    fl = fname.lower()
                    if not fl.endswith((".fits", ".fit", ".fts")):
                        continue
                    if fl.startswith(("stacked", "failed_", "finalstackedmaster", "masterlight", "masterbias", "masterdark", "masterflat")) or "wizardstack" in fl:
                        continue

                    src_f = os.path.join(root, fname)
                    dst_name = fname
                    dst_f = os.path.join(dest_dir, dst_name)
                    if os.path.exists(dst_f):
                        dst_name = f"s{idx+1}_{fname}"
                        dst_f = os.path.join(dest_dir, dst_name)

                    try:
                        if not os.path.exists(dst_f):
                            os.link(src_f, dst_f)
                        s_linked += 1
                        linked_count += 1
                    except Exception:
                        try:
                            if not os.path.exists(dst_f):
                                shutil.copy2(src_f, dst_f)
                            s_linked += 1
                            linked_count += 1
                        except Exception:
                            pass

            constituent_meta.append({
                "session_key": s["session_key"],
                "folder_path": s["folder_path"],
                "folder_name": s["folder_name"],
                "date_iso": s.get("date_iso"),
                "obs_night": s.get("obs_night"),
                "exp_sec": s.get("exp_sec"),
                "gain": s.get("gain"),
                "filter": s.get("filter"),
                "min_temp": s.get("min_temp"),
                "max_temp": s.get("max_temp"),
                "shots_stacked": s.get("shots_stacked"),
                "shots_taken": s.get("shots_taken"),
                "sub_frames_linked": s_linked,
                "integration_seconds": s.get("integration_seconds"),
                "integration_formatted": s.get("integration_formatted"),
            })

        rep_exp = primary.get("exp_sec", 15)
        temps_all = []
        for s in selected:
            for tk in ("min_temp", "max_temp"):
                if s.get(tk) is not None:
                    try:
                        temps_all.append(float(s[tk]))
                    except Exception:
                        pass

        shots_data = {
            "target": raw_target,
            "exp": str(primary.get("exp_str") or rep_exp),
            "gain": str(primary.get("gain", "60")),
            "ir": primary.get("filter", "Astro"),
            "telescope": primary.get("telescope") or primary.get("session_kind") or "DWARF 3",
            "minTemp": min(temps_all) if temps_all else None,
            "maxTemp": max(temps_all) if temps_all else None,
            "RA": primary.get("ra_deg"),
            "DEC": primary.get("dec_deg"),
            "shotsTaken": linked_count,
            "shotsStacked": linked_count,
            "shotsToTake": linked_count,
            "is_combined": True,
            "combined_at": datetime.now().isoformat(),
            "constituent_sessions": constituent_meta,
        }
        with open(os.path.join(dest_dir, "shotsInfo.json"), "w", encoding="utf-8") as f:
            json.dump(shots_data, f, indent=2)

        if best_thumb and os.path.isfile(best_thumb):
            try:
                dest_thumb = os.path.join(dest_dir, "stacked.jpg")
                if not os.path.exists(dest_thumb):
                    shutil.copy2(best_thumb, dest_thumb)
                dest_thumb2 = os.path.join(dest_dir, "stacked_thumbnail.jpg")
                if not os.path.exists(dest_thumb2):
                    shutil.copy2(best_thumb, dest_thumb2)
            except Exception:
                pass

        comb_key = os.path.normcase(os.path.abspath(dest_dir))
        comb_reg = self.settings.setdefault("combined_sessions", {})
        comb_reg[comb_key] = {
            "canonical_id": canonical_id,
            "target": raw_target,
            "folder_path": dest_dir,
            "folder_name": folder_label,
            "created_at": datetime.now().isoformat(),
            "sessions": constituent_meta,
        }
        save_settings(self.settings)

        self.rescan()

        res_msg = f"Created Combined Session '{folder_label}' with {linked_count} sub-frames from {len(selected)} observation sessions!"

        stack_res = None
        if launch_stacker:
            stack_res = self.launch_astrostacker(session_key=comb_key)

        return {
            "ok": True,
            "session_key": comb_key,
            "message": res_msg,
            "folder_path": dest_dir,
            "sub_frames_linked": linked_count,
            "sessions_count": len(selected),
            "stacker_launched": bool(launch_stacker),
            "stack_res": stack_res,
        }

    def uncombine_session(self, session_key):
        """
        Safely uncombine and delete a combined staging session folder (unlinks hardlinks; original and Edits files untouched).
        """
        s = self.session_by_key.get(session_key)
        if not s or not s.get("is_combined"):
            return {"ok": False, "error": "Specified session is not a combined session."}
        if s.get("is_edits_only_combined"):
            return {
                "ok": False,
                "error": "This Combined Session is backed by an Edited/Stacked output folder in Edits and has no temporary COMBINED staging folder to remove.",
            }

        fpath = s["folder_path"]
        if not os.path.isdir(fpath):
            return {"ok": False, "error": "Folder not found on disk."}

        abs_f = os.path.abspath(fpath)
        for ed_root in (self.settings.get("edited_folders") or []):
            if ed_root and os.path.isdir(ed_root):
                ed_abs = os.path.abspath(ed_root)
                try:
                    if os.path.commonpath([ed_abs, abs_f]) == ed_abs:
                        return {
                            "ok": False,
                            "error": "Refusing to delete an Edited/Stacked output folder inside your Edits directory.",
                        }
                except ValueError:
                    pass

        is_safe = (
            "combined" in abs_f.lower()
            or os.path.basename(abs_f).startswith(("DWARF_COMBINED_", "COMBINED_"))
            or s.get("is_combined")
        )
        if not is_safe:
            return {"ok": False, "error": "Refusing to delete: folder does not appear to be a combined staging folder."}

        try:
            shutil.rmtree(fpath, ignore_errors=True)
            norm_k = os.path.normcase(os.path.abspath(fpath))
            if "combined_sessions" in self.settings:
                self.settings["combined_sessions"].pop(norm_k, None)
                save_settings(self.settings)
            self.rescan()
            return {"ok": True, "message": f"Successfully uncombined and removed {os.path.basename(fpath)}."}
        except Exception as e:
            return {"ok": False, "error": f"Failed to delete folder: {e}"}

    def get_nebulocity_exe_path(self):
        """Return the path of the running Nebulocity executable (or Nebulocity.exe in APP_DIR)."""
        if getattr(sys, "frozen", False):
            return os.path.abspath(sys.executable)
        return os.path.abspath(str(APP_DIR / "Nebulocity.exe"))

    def get_local_tools_summary(self, exe_paths=None):
        """Return quick local version & path summary for Nebulocity, AstroStacker, and AstroWizard without network call."""
        exe_paths = exe_paths or {}
        neb_exe = self.get_nebulocity_exe_path()
        stacker_exe = _resolve_tool_install_path(exe_paths.get("stacker_exe") or self.settings.get("stacker_exe"), "StackingWizard.exe")
        editor_exe = _resolve_tool_install_path(exe_paths.get("editor_exe") or self.settings.get("editor_exe"), "AstroWizard.exe")
        neb_local = extract_exe_build_info(neb_exe)
        st_local = extract_exe_build_info(stacker_exe)
        ed_local = extract_exe_build_info(editor_exe)
        return {
            "checked_remote": False,
            "checked_at": None,
            "nebulocity": {
                "key": "nebulocity",
                "name": "Nebulocity Desktop (Nebulocity.exe)",
                "exe_path": neb_exe,
                "local_version": APP_VERSION,
                "local_revision": BUILD_REVISION,
                **neb_local,
                "remote_version": None,
                "remote_revision": 0,
                "remote_build": None,
                "remote_size_bytes": 0,
                "up_to_date": None,
                "download_url": None,
            },
            "stacker": {
                "key": "stacker",
                "name": "AstroStacker (StackingWizard.exe)",
                "exe_path": stacker_exe,
                **st_local,
                "remote_version": None,
                "remote_build": None,
                "remote_size_bytes": 0,
                "up_to_date": None,
                "download_url": None,
            },
            "editor": {
                "key": "editor",
                "name": "AstroWizard (AstroWizard.exe)",
                "exe_path": editor_exe,
                **ed_local,
                "remote_version": None,
                "remote_build": None,
                "remote_size_bytes": 0,
                "up_to_date": None,
                "download_url": None,
            },
        }

    def check_tools_updates(self, exe_paths=None):
        """
        Check upstream version.json manifests and release asset sizes for
        Nebulocity Desktop, AstroStacker (StackingWizard.exe), and AstroWizard (AstroWizard.exe).
        """
        def _ver_tuple(vstr):
            s = str(vstr or "").strip().lstrip("vV")
            m = re.match(
                r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-._]?(alpha|a|beta|b|rc|pre)[-._]?(\d*))?",
                s,
                re.IGNORECASE,
            )
            if not m:
                nums = [int(p) for p in re.findall(r"\d+", s)]
                return (tuple(nums) + (0, 0, 0))[:3] + (1, 0, 0)
            major = int(m.group(1) or 0)
            minor = int(m.group(2) or 0)
            patch = int(m.group(3) or 0)
            pre_tag = (m.group(4) or "").lower()
            if not pre_tag:
                return (major, minor, patch, 1, 0, 0)
            pre_rank = {"a": 1, "alpha": 1, "b": 2, "beta": 2, "pre": 2, "rc": 3}.get(pre_tag, 0)
            pre_num = int(m.group(5) or 0)
            return (major, minor, patch, 0, pre_rank, pre_num)

        summary = self.get_local_tools_summary(exe_paths=exe_paths)
        website_url = (self.settings.get("website_url") or "https://nebulocity.space").rstrip("/")

        # 1. Check Nebulocity Desktop update (version.json with HEAD Nebulocity.exe fallback)
        neb_entry = summary["nebulocity"]
        try:
            manifest_url = f"{website_url}/download/version.json"
            fallback_exe_url = f"{website_url}/download/Nebulocity.exe"
            vdata = None
            try:
                req = urllib.request.Request(
                    manifest_url,
                    headers={"User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"}
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    vdata = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as he:
                if he.code != 404:
                    raise
            except Exception:
                vdata = None

            if isinstance(vdata, dict):
                win_url = str(vdata.get("windows") or fallback_exe_url).strip()
                if win_url.startswith("/"):
                    win_url = website_url + win_url
                remote_ver = str(vdata.get("version") or "").strip() or None
                remote_rev = int(vdata.get("revision") or 0)
                remote_build = str(vdata.get("build_date") or "").strip() or None
                remote_size = int(vdata.get("size_bytes") or 0)
            else:
                win_url = fallback_exe_url
                remote_ver = None
                remote_rev = 0
                remote_build = None
                remote_size = 0

            if win_url and remote_size <= 0:
                try:
                    hreq = urllib.request.Request(
                        win_url,
                        headers={"User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"},
                        method="HEAD"
                    )
                    with urllib.request.urlopen(hreq, timeout=10) as hresp:
                        cl = hresp.headers.get("Content-Length")
                        if cl:
                            remote_size = int(cl)
                        if not remote_build and hresp.headers.get("Last-Modified"):
                            try:
                                from email.utils import parsedate_to_datetime
                                lm_dt = parsedate_to_datetime(hresp.headers.get("Last-Modified"))
                                remote_build = lm_dt.strftime("%Y-%m-%d")
                            except Exception:
                                pass
                except Exception as he_head:
                    if not isinstance(vdata, dict):
                        raise he_head

            neb_entry["remote_version"] = remote_ver
            neb_entry["remote_revision"] = remote_rev
            neb_entry["remote_build"] = remote_build
            neb_entry["download_url"] = win_url
            neb_entry["remote_size_bytes"] = remote_size
            neb_entry["remote_size_mb"] = round(remote_size / (1024.0 * 1024.0), 1) if remote_size else 0.0

            local_build = neb_entry.get("local_build") or ""
            if not neb_entry["installed"]:
                neb_entry["up_to_date"] = False
            elif remote_rev > 0 and remote_rev != BUILD_REVISION:
                neb_entry["up_to_date"] = (remote_rev < BUILD_REVISION)
            elif remote_ver and _ver_tuple(remote_ver) > _ver_tuple(APP_VERSION):
                neb_entry["up_to_date"] = False
            elif remote_ver and _ver_tuple(remote_ver) < _ver_tuple(APP_VERSION):
                neb_entry["up_to_date"] = True
            elif remote_build and local_build:
                if remote_build > local_build:
                    neb_entry["up_to_date"] = False
                elif remote_build < local_build:
                    neb_entry["up_to_date"] = True
                elif remote_size > 0 and neb_entry["size_bytes"] != remote_size:
                    neb_entry["up_to_date"] = False
                else:
                    neb_entry["up_to_date"] = True
            elif remote_size > 0 and neb_entry["size_bytes"] != remote_size:
                neb_entry["up_to_date"] = False
            else:
                neb_entry["up_to_date"] = True
        except Exception as e:
            neb_entry["check_error"] = str(e)
            neb_entry["up_to_date"] = None

        # 2. Check AstroStacker & AstroWizard
        specs = [
            ("stacker", "https://astrowizard.lukomatico.com/stackingwizard/version.json"),
            ("editor", "https://astrowizard.lukomatico.com/version.json"),
        ]

        for key, manifest_url in specs:
            entry = summary[key]
            try:
                req = urllib.request.Request(
                    manifest_url,
                    headers={"User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"}
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    vdata = json.loads(resp.read().decode("utf-8"))
                remote_ver = str(vdata.get("version") or "").strip() or None
                remote_build = vdata.get("build_date")
                remote_sha = str((vdata.get("sha256") or {}).get("windows") or "").strip().lower() or None
                win_url = vdata.get("windows")
                drive_url = (vdata.get("drive") or {}).get("windows") if isinstance(vdata.get("drive"), dict) else None
                entry["remote_version"] = remote_ver
                entry["remote_build"] = remote_build
                entry["remote_sha256"] = remote_sha
                entry["download_url"] = win_url
                entry["fallback_url"] = drive_url

                remote_size = 0
                if win_url:
                    try:
                        hreq = urllib.request.Request(
                            win_url,
                            headers={"User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"},
                            method="HEAD"
                        )
                        with urllib.request.urlopen(hreq, timeout=10) as hresp:
                            cl = hresp.headers.get("Content-Length")
                            if cl:
                                remote_size = int(cl)
                    except Exception:
                        pass
                entry["remote_size_bytes"] = remote_size
                entry["remote_size_mb"] = round(remote_size / (1024.0 * 1024.0), 1) if remote_size else 0.0

                local_ver = str(entry.get("local_version") or "").strip() or None
                local_build = str(entry.get("local_build") or "").strip()
                remote_build_s = str(remote_build or "").strip()
                if not entry["installed"]:
                    entry["up_to_date"] = False
                elif remote_ver and local_ver:
                    rv_t, lv_t = _ver_tuple(remote_ver), _ver_tuple(local_ver)
                    if rv_t > lv_t:
                        entry["up_to_date"] = False
                    elif rv_t < lv_t:
                        entry["up_to_date"] = True
                    else:
                        if remote_sha and _file_sha256(entry["exe_path"]) == remote_sha:
                            entry["up_to_date"] = True
                            if remote_build_s:
                                entry["local_build"] = remote_build_s
                        elif remote_build_s and local_build and remote_build_s > local_build:
                            entry["up_to_date"] = False
                        elif remote_size > 0 and entry["size_bytes"] != remote_size and not remote_sha:
                            entry["up_to_date"] = False
                        else:
                            entry["up_to_date"] = True
                elif remote_sha and _file_sha256(entry["exe_path"]) == remote_sha:
                    entry["up_to_date"] = True
                    if remote_ver:
                        entry["local_version"] = remote_ver
                    if remote_build_s:
                        entry["local_build"] = remote_build_s
                elif remote_size > 0 and entry["size_bytes"] == remote_size:
                    entry["up_to_date"] = True
                    if remote_ver:
                        entry["local_version"] = remote_ver
                    if remote_build_s:
                        entry["local_build"] = remote_build_s
                elif remote_build_s and local_build:
                    if remote_build_s > local_build:
                        entry["up_to_date"] = False
                    elif remote_build_s < local_build:
                        entry["up_to_date"] = True
                    elif remote_size > 0 and entry["size_bytes"] != remote_size:
                        entry["up_to_date"] = False
                    else:
                        entry["up_to_date"] = True
                elif remote_size > 0 and entry["size_bytes"] != remote_size:
                    entry["up_to_date"] = False
                else:
                    entry["up_to_date"] = True
            except Exception as e:
                entry["check_error"] = str(e)
                entry["up_to_date"] = None

        summary["checked_remote"] = True
        summary["checked_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.tools_status = summary
        return summary

    def start_tool_update(self, target="outdated", force=False, exe_paths=None):
        """
        Start background download & in-place replacement of Nebulocity, AstroStacker,
        and/or AstroWizard, keeping the exact configured .exe paths.
        """
        if self.tool_update_progress.get("active"):
            return {"ok": False, "error": "An update download is already in progress."}

        status = self.tools_status
        if not status:
            status = self.check_tools_updates(exe_paths=exe_paths)
        elif exe_paths:
            for s_key, p_key, exe_name in (("stacker", "stacker_exe", "StackingWizard.exe"), ("editor", "editor_exe", "AstroWizard.exe")):
                if exe_paths.get(p_key):
                    resolved_p = _resolve_tool_install_path(exe_paths[p_key], exe_name)
                    if os.path.normcase(os.path.abspath(resolved_p)) != os.path.normcase(os.path.abspath(status[s_key]["exe_path"])):
                        status = self.check_tools_updates(exe_paths=exe_paths)
                        break
        to_update = []
        if target == "nebulocity":
            to_update.append(status["nebulocity"])
        elif target in ("stacker", "both"):
            to_update.append(status["stacker"])
        elif target == "editor":
            to_update.append(status["editor"])
        else:
            # 'outdated' or 'all' (update external tools before self-update)
            for k in ("stacker", "editor", "nebulocity"):
                t_info = status.get(k)
                if t_info and (force or t_info.get("up_to_date") is False or not t_info.get("installed")):
                    to_update.append(t_info)

        if target == "both" and status["editor"] not in to_update:
            to_update.append(status["editor"])

        if not to_update:
            return {
                "ok": True,
                "already_up_to_date": True,
                "message": "Nebulocity, AstroStacker, and AstroWizard are already up to date!",
                "tools_status": status,
            }

        self.tool_update_progress = {
            "active": True,
            "tool": to_update[0]["name"],
            "percent": 0,
            "downloaded_mb": 0.0,
            "total_mb": 0.0,
            "speed_mbps": 0.0,
            "status": "downloading",
            "message": f"Starting download for {to_update[0]['name']}...",
            "error": None,
            "self_updated": False,
            "self_exe_path": None,
        }

        t = threading.Thread(target=self._run_tool_update_worker, args=(to_update,), daemon=True)
        t.start()
        return {"ok": True, "started": True, "progress": self.tool_update_progress}

    def _run_tool_update_worker(self, tools_list):
        updated_names = []
        try:
            for item in tools_list:
                name = item["name"]
                exe_path = item["exe_path"]
                url = item.get("download_url")
                if not url:
                    raise RuntimeError(f"No download URL found for {name}.")

                parent_dir = os.path.dirname(os.path.abspath(exe_path))
                os.makedirs(parent_dir, exist_ok=True)
                tmp_path = exe_path + ".download.tmp"
                bak_path = exe_path + ".old"

                self.tool_update_progress.update({
                    "tool": name,
                    "percent": 0,
                    "downloaded_mb": 0.0,
                    "total_mb": item.get("remote_size_mb") or 0.0,
                    "speed_mbps": 0.0,
                    "status": "downloading",
                    "message": f"Downloading {os.path.basename(exe_path)} to {parent_dir}...",
                })

                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"}
                )
                t_start = time.time()
                downloaded = 0
                resp_last_mod = None

                with urllib.request.urlopen(req, timeout=30) as resp:
                    resp_last_mod = resp.headers.get("Last-Modified")
                    total = int(resp.headers.get("Content-Length") or item.get("remote_size_bytes") or 0)
                    total_mb = round(total / (1024.0 * 1024.0), 1) if total > 0 else 0.0
                    with open(tmp_path, "wb") as out_f:
                        while True:
                            chunk = resp.read(256 * 1024)
                            if not chunk:
                                break
                            out_f.write(chunk)
                            downloaded += len(chunk)
                            elapsed = max(time.time() - t_start, 0.05)
                            dl_mb = round(downloaded / (1024.0 * 1024.0), 1)
                            spd = round((downloaded / (1024.0 * 1024.0)) / elapsed, 1)
                            pct = int(round((downloaded / total) * 100)) if total > 0 else 50
                            self.tool_update_progress.update({
                                "percent": min(pct, 99),
                                "downloaded_mb": dl_mb,
                                "total_mb": total_mb,
                                "speed_mbps": spd,
                                "message": f"Downloading {os.path.basename(exe_path)} ({dl_mb} / {total_mb} MB @ {spd} MB/s)...",
                            })

                # Verify valid Windows PE executable header ("MZ")
                with open(tmp_path, "rb") as vf:
                    magic = vf.read(2)
                if magic != b"MZ" or os.path.getsize(tmp_path) < 5 * 1024 * 1024:
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass
                    raise RuntimeError(f"Downloaded file for {name} was not a valid Windows executable.")

                self.tool_update_progress["message"] = f"Replacing {exe_path} in-place..."

                # Replace in-place keeping the exact current path
                if os.path.isfile(bak_path):
                    try:
                        os.remove(bak_path)
                    except Exception:
                        pass

                try:
                    os.replace(tmp_path, exe_path)
                except PermissionError:
                    # If the exe is currently open/running on Windows, rename running exe to .old first, then move new exe in place
                    if os.path.isfile(exe_path):
                        move_bak = bak_path
                        if os.path.exists(move_bak):
                            move_bak = f"{exe_path}.old.{int(time.time())}"
                        os.replace(exe_path, move_bak)
                        bak_path = move_bak
                    os.replace(tmp_path, exe_path)

                if os.path.isfile(bak_path):
                    try:
                        os.remove(bak_path)
                    except Exception:
                        pass

                # Preserve upstream release date/timestamp so local mtime matches remote_build
                try:
                    release_ts = None
                    if resp_last_mod:
                        from email.utils import parsedate_to_datetime
                        release_ts = parsedate_to_datetime(resp_last_mod).timestamp()
                    elif item.get("remote_build"):
                        rb_dt = datetime.strptime(str(item["remote_build"]).strip()[:10], "%Y-%m-%d").replace(hour=12)
                        release_ts = rb_dt.timestamp()
                    if release_ts:
                        os.utime(exe_path, (release_ts, release_ts))
                except Exception:
                    pass

                if item.get("key") == "stacker":
                    self.tool_update_progress["message"] = "Syncing AstroStacker auto-folder runtime cache..."
                    try:
                        self.ensure_stacker_runtime(exe_path)
                    except Exception as re_err:
                        print(f"Note: could not pre-sync stacker runtime: {re_err}")

                updated_names.append(f"{os.path.basename(exe_path)} ({item.get('remote_version') or item.get('remote_build') or 'latest'})")

            self_updated_items = [it for it in tools_list if it.get("key") == "nebulocity"]
            _EXE_BUILD_CACHE.clear()
            self.check_tools_updates()
            self.tool_update_progress.update({
                "active": False,
                "percent": 100,
                "status": "completed",
                "message": f"Successfully updated in-place: {', '.join(updated_names)}!",
                "error": None,
                "self_updated": bool(self_updated_items),
                "self_exe_path": self_updated_items[0]["exe_path"] if self_updated_items else None,
            })
        except Exception as e:
            self.tool_update_progress.update({
                "active": False,
                "status": "error",
                "error": str(e),
                "message": f"Update failed: {e}",
            })

    def serialize_state(self):
        with self._state_lock:
            local_sessions = list(self.local_sessions)
            edited_items = list(self.edited_items)
            web_catalog = list(self.web_catalog)
            settings_snap = json.loads(json.dumps(self.settings))
            tools_status = self.tools_status or self.get_local_tools_summary()
            tool_prog = dict(self.tool_update_progress)
            last_error = self.last_error

        sessions_json = []
        for s in local_sessions:
            preview_p = self.get_preview_path(s)
            sessions_json.append({
                "session_key": s["session_key"],
                "folder_path": s["folder_path"],
                "folder_name": s["folder_name"],
                "session_kind": s["session_kind"],
                "is_restacked": s["is_restacked"],
                "is_combined": bool(s.get("is_combined")),
                "constituent_sessions": s.get("constituent_sessions", []),
                "constituent_count": s.get("constituent_count", 0),
                "part_of_combined": bool(s.get("part_of_combined")),
                "combined_keys": s.get("combined_keys", []),
                "combined_names": s.get("combined_names", []),
                "has_raw_counterpart": s["has_raw_counterpart"],
                "date_iso": s["date_iso"],
                "obs_night": s["obs_night"],
                "raw_target": s["raw_target"],
                "canonical_id": s["canonical_id"],
                "auto_display_name": s.get("auto_display_name") or s["display_name"],
                "custom_name": s.get("custom_name") or "",
                "display_name": s["display_name"],
                "catalog_code": s["catalog_code"],
                "constellation": s["constellation"],
                "object_type": s["object_type"],
                "ra_deg": s["ra_deg"],
                "dec_deg": s["dec_deg"],
                "exp_sec": s["exp_sec"],
                "exp_str": s["exp_str"],
                "gain": s["gain"],
                "filter": s["filter"],
                "shots_stacked": s["shots_stacked"],
                "shots_taken": s["shots_taken"],
                "sub_fits_on_disk": s["sub_fits_on_disk"],
                "failed_fits_on_disk": s["failed_fits_on_disk"],
                "integration_seconds": s["integration_seconds"],
                "integration_formatted": s["integration_formatted"],
                "min_temp": s["min_temp"],
                "max_temp": s["max_temp"],
                "match_status": s["match_status"],
                "status_label": s["status_label"],
                "status_short": s["status_short"],
                "pipeline_stage": s["pipeline_stage"],
                "pipeline_label": s["pipeline_label"],
                "has_preview": bool(
                    preview_p
                    or (HAS_ASTROPY and HAS_PIL and (s.get("master_fits") or (s.get("sub_fits_on_disk", 0) > 0)))
                ),
                "linked_wizardstacks": [os.path.basename(p) for p in s.get("linked_wizardstacks", [])],
                "linked_edited_files": [
                    {
                        "edited_key": e["edited_key"],
                        "filename": e["filename"],
                        "file_path": e["file_path"],
                        "preview_path": e.get("preview_path") or "",
                        "date_iso": e.get("date_iso") or "",
                        "match_status": e.get("match_status") or "NOT_UPLOADED",
                        "status_short": e["status_short"],
                        "is_combined": bool(e.get("is_combined")),
                        "combined_label": e.get("combined_label") or "",
                        "session_date_label": e.get("session_date_label") or e.get("obs_night") or "",
                    }
                    for e in s.get("linked_edited_files", [])
                ],
                "matched_web_items": [
                    {
                        "id": w.get("id"),
                        "title": w.get("title"),
                        "filename": w.get("filename"),
                        "date_obs": w.get("date_obs"),
                        "exposure_formatted": w.get("exposure_formatted"),
                    }
                    for w in s.get("matched_web_items", [])
                ],
                "target_web_items": [
                    {
                        "id": w.get("id"),
                        "title": w.get("title"),
                        "filename": w.get("filename"),
                        "date_obs": w.get("date_obs"),
                    }
                    for w in s.get("target_web_items", [])
                ],
            })

        edited_json = []
        for ed in edited_items:
            edited_json.append({
                "edited_key": ed["edited_key"],
                "file_path": ed["file_path"],
                "folder_path": ed["folder_path"],
                "target_subfolder": ed["target_subfolder"],
                "filename": ed["filename"],
                "date_iso": ed["date_iso"],
                "obs_night": ed["obs_night"],
                "is_combined": bool(ed.get("is_combined")),
                "combined_count": ed.get("combined_count", 0),
                "combined_label": ed.get("combined_label") or "",
                "folder_date": ed.get("folder_date") or "",
                "session_date_label": ed.get("session_date_label") or ed.get("date_iso") or "",
                "canonical_id": ed["canonical_id"],
                "display_name": ed["display_name"],
                "catalog_code": ed["catalog_code"],
                "constellation": ed["constellation"],
                "object_type": ed["object_type"],
                "filter": ed["filter"],
                "shots_stacked": ed["shots_stacked"],
                "integration_seconds": ed["integration_seconds"],
                "integration_formatted": ed["integration_formatted"],
                "has_preview": bool(ed.get("preview_path") and os.path.isfile(ed["preview_path"])),
                "source_wizardstack": os.path.basename(ed["source_wizardstack"]) if ed.get("source_wizardstack") else None,
                "match_status": ed["match_status"],
                "status_short": ed["status_short"],
                "matched_web_items": [
                    {
                        "id": w.get("id"),
                        "title": w.get("title"),
                        "filename": w.get("filename"),
                        "date_obs": w.get("date_obs"),
                    }
                    for w in ed.get("matched_web_items", [])
                ],
            })

        rollup_json = self.engine.build_target_rollup(
            local_sessions,
            edited_items,
            web_catalog,
            hide_solar=settings_snap.get("hide_solar_lunar", True),
            hide_restacked_dups=settings_snap.get("hide_restacked_duplicates", True),
        )

        web_json = [
            {
                "id": w.get("id"),
                "title": w.get("title"),
                "filename": w.get("filename"),
                "date_obs": w.get("date_obs"),
                "filter": w.get("filter"),
                "uploaded_by": w.get("uploaded_by"),
                "exposure_seconds": w.get("exposure_seconds"),
                "exposure_formatted": w.get("exposure_formatted"),
                "matched_local_folders": w.get("_matched_local_folders", []),
                "matched_edited_files": w.get("_matched_edited_files", []),
            }
            for w in web_catalog
        ]

        return {
            "settings": settings_snap,
            "auth_user": settings_snap.get("auth_user"),
            "tools_status": tools_status,
            "tool_update_progress": tool_prog,
            "sessions": sessions_json,
            "edited_items": edited_json,
            "targets_rollup": rollup_json,
            "web_catalog": web_json,
            "error": last_error,
        }


    def save_current_settings(self):
        save_settings(self.settings)

    def set_manual_status(self, session_key, status_val):
        with self._state_lock:
            man = self.settings.setdefault("manual_status", {})
            if status_val is None:
                man.pop(session_key, None)
            else:
                man[session_key] = {"status": status_val, "updated": datetime.now().isoformat()}
            save_settings(self.settings)
            self.engine.match_pipeline_and_website(
                self.local_sessions,
                self.edited_items,
                self.wizard_stacks,
                self.web_catalog,
                man,
                self.settings.get("session_names")
            )

    def set_session_custom_name(self, session_key, custom_name):
        """Store an in-app display name for a session without modifying any files or folders on disk."""
        if not session_key:
            return {"ok": False, "error": "Missing session_key"}
        clean_name = (custom_name or "").strip()
        with self._state_lock:
            if "session_names" not in self.settings or not isinstance(self.settings["session_names"], dict):
                self.settings["session_names"] = {}
            if clean_name:
                self.settings["session_names"][session_key] = clean_name
            else:
                self.settings["session_names"].pop(session_key, None)
            save_settings(self.settings)

            s = self.session_by_key.get(session_key)
            if s:
                if "auto_display_name" not in s:
                    s["auto_display_name"] = s["display_name"]
                s["custom_name"] = clean_name
                s["display_name"] = clean_name if clean_name else s["auto_display_name"]
        return {"ok": True}

    def open_item_folder(self, session_key=None, edited_key=None):
        if edited_key and not session_key:
            ed = self.edited_by_key.get(edited_key)
            if ed:
                session_key = ed.get("matched_session_key")
            if not session_key:
                for cand_sess in self.local_sessions:
                    if any(er.get("edited_key") == edited_key for er in (cand_sess.get("linked_edited_files") or [])):
                        session_key = cand_sess.get("session_key")
                        break
            if not session_key:
                return {"ok": False, "error": "No matching local raw session folder was found for this edited photo."}
        if session_key and session_key in self.session_by_key:
            s = self.session_by_key[session_key]
            if os.path.isdir(s["folder_path"]):
                os.startfile(s["folder_path"])
                return {"ok": True}
            return {"ok": False, "error": f"Raw session folder not found on disk:\n{s['folder_path']}"}
        return {"ok": False, "error": "No item selected."}

    def open_item_edit_folder(self, session_key=None, edited_key=None):
        if edited_key and edited_key in self.edited_by_key:
            ed = self.edited_by_key[edited_key]
            fpath = ed.get("file_path") or ""
            if fpath and os.path.isfile(fpath):
                subprocess.Popen(["explorer.exe", f"/select,{os.path.normpath(fpath)}"])
                return {"ok": True}
            folder = ed.get("folder_path") or os.path.dirname(fpath)
            if folder and os.path.isdir(folder):
                os.startfile(folder)
                return {"ok": True}
            return {"ok": False, "error": f"Edit folder not found on disk:\n{folder}"}
        if session_key and session_key in self.session_by_key:
            s = self.session_by_key[session_key]
            target_dir = self.get_target_edited_subfolder(s)
            if target_dir and os.path.isdir(target_dir):
                os.startfile(target_dir)
                return {"ok": True}
            return {"ok": False, "error": f"Edit folder not found on disk:\n{target_dir}"}
        return {"ok": False, "error": "No item selected."}

    def open_specific_file(self, file_path):
        if file_path and os.path.isfile(file_path):
            os.startfile(file_path)
            return {"ok": True}
        return {"ok": False, "error": f"File not found on disk:\n{file_path or '(none)'}"}

    def export_csv_file(self, dest_path):
        with self._state_lock:
            sessions_snap = list(self.local_sessions)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Sync Status", "Pipeline Stage", "Date", "Observing Night", "Target Name", "Catalog ID",
            "Raw Target", "Constellation", "Source Type", "Filter", "Gain",
            "Sub Exp (s)", "Shots Stacked", "Shots Taken", "Integration (s)",
            "Integration Formatted", "Edited Files", "Website Match", "Local Folder Path"
        ])
        for s in sessions_snap:
            ed_names = "; ".join(e["filename"] for e in s.get("linked_edited_files", []))
            web_names = "; ".join(w.get("filename", "") for w in s.get("matched_web_items", []))
            writer.writerow([
                s["status_label"], s["pipeline_label"], s["date_iso"], s["obs_night"], s["display_name"],
                s["catalog_code"], s["raw_target"], s["constellation"], s["session_kind"],
                s["filter"], s["gain"], s["exp_sec"], s["shots_stacked"], s["shots_taken"],
                int(s["integration_seconds"]), s["integration_formatted"], ed_names, web_names, s["folder_path"]
            ])
        with open(dest_path, "wb") as f:
            f.write(buf.getvalue().encode("utf-8-sig"))

    def create_desktop_shortcut(self):
        try:
            desktop = os.path.join(os.path.expanduser("~"), "Desktop")
            lnk_path = os.path.join(desktop, "Nebulocity Session Manager.lnk")
            if getattr(sys, "frozen", False):
                target_path = sys.executable
                arguments = ""
            else:
                pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                if not os.path.isfile(pythonw):
                    pythonw = sys.executable
                target_path = pythonw
                arguments = f'"{os.path.abspath(__file__)}"'

            def _ps_q(val):
                return str(val).replace("'", "''")

            ico_loc = f"{sys.executable},0" if getattr(sys, "frozen", False) else (
                str(APP_DIR / "nebulocity.ico") if (APP_DIR / "nebulocity.ico").exists() else ""
            )

            ps_cmd = (
                f"$ws = New-Object -ComObject WScript.Shell; "
                f"$s = $ws.CreateShortcut('{_ps_q(lnk_path)}'); "
                f"$s.TargetPath = '{_ps_q(target_path)}'; "
                f"$s.Arguments = '{_ps_q(arguments)}'; "
                f"$s.WorkingDirectory = '{_ps_q(APP_DIR)}'; "
                + (f"$s.IconLocation = '{_ps_q(ico_loc)}'; " if ico_loc else "")
                + f"$s.Description = 'Nebulocity Desktop Session Manager'; "
                f"$s.Save()"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=True, creationflags=0x08000000)
            return {"ok": True, "path": lnk_path}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def submit_feedback(self, payload):
        """Submit a bug report, feature request, or general feedback to nebulocity.space."""
        website_url = (self.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
        url = website_url + "/api/feedback.php"
        cookie = self.settings.get("auth_cookie")
        body = {
            "action": "submit",
            "category": str(payload.get("category") or "feedback").strip().lower(),
            "source": "desktop",
            "app_version": APP_VERSION,
            "title": str(payload.get("title") or "").strip(),
            "description": str(payload.get("description") or "").strip(),
            "email": str(payload.get("email") or "").strip(),
            "context_info": str(payload.get("context_info") or "").strip(),
        }
        status, res = post_json_request(url, body, cookie=cookie, timeout=20)
        if status in (200, 201) and isinstance(res, dict) and res.get("success"):
            return {"ok": True, "id": res.get("id"), "message": res.get("message") or "Thank you! Your feedback has been submitted."}
        if status == 404:
            return {"ok": False, "error": "The feedback service is not yet available on nebulocity.space (HTTP 404)."}
        err = (res.get("error") if isinstance(res, dict) else None) or f"Server returned HTTP {status}"
        return {"ok": False, "error": err}

    def fetch_feedback_history(self):
        """Fetch the signed-in user's submitted feedback/issues (or all if admin)."""
        website_url = (self.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
        url = website_url + "/api/feedback.php?action=list"
        cookie = self.settings.get("auth_cookie")
        headers = {"User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"}
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(data, dict) and data.get("success"):
                return {"ok": True, "items": data.get("items") or [], "authenticated": bool(data.get("authenticated"))}
            return {"ok": False, "items": [], "authenticated": False}
        except Exception as e:
            return {"ok": False, "items": [], "error": str(e)}

    def resolve_web_asset_url(self, rel_or_abs):
        """Resolve a relative or absolute website asset path into a safely percent-encoded URL."""
        raw = str(rel_or_abs or "").strip()
        if not raw:
            return None
        if raw.startswith(("http://", "https://")):
            parsed = urllib.parse.urlsplit(raw)
            encoded_path = urllib.parse.quote(urllib.parse.unquote(parsed.path), safe="/:@!$&'()*+,;=-._~")
            return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, encoded_path, parsed.query, parsed.fragment))
        website_url = (self.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
        rel = raw.lstrip("/")
        encoded_rel = urllib.parse.quote(urllib.parse.unquote(rel), safe="/:@!$&'()*+,;=-._~")
        return f"{website_url}/{encoded_rel}"

    def fetch_web_image_bytes(self, rel_or_abs_url, timeout=25):
        """Fetch image or FITS asset bytes from nebulocity.space with session cookie if signed in."""
        url = self.resolve_web_asset_url(rel_or_abs_url)
        if not url:
            raise ValueError("Missing asset URL")
        with self._state_lock:
            cookie = self.settings.get("auth_cookie")
        headers = {"User-Agent": f"NebulocityDesktopManager/{APP_VERSION}"}
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()

    def toggle_web_star(self, photo_id, action="toggle"):
        """Toggle or set a star on another astronomer's published observation on nebulocity.space."""
        if not photo_id:
            return {"ok": False, "error": "Missing observation ID."}
        with self._state_lock:
            website_url = (self.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
            cookie = self.settings.get("auth_cookie")
        if not cookie:
            return {"ok": False, "auth_required": True, "error": "Please sign in to star images."}
        url = website_url + "/api/stars.php"
        status, res = post_json_request(url, {"photo_id": photo_id, "action": action}, cookie=cookie, timeout=15)
        if status == 401:
            return {"ok": False, "auth_required": True, "error": (res.get("error") if isinstance(res, dict) else None) or "Please sign in to star images."}
        if status == 200 and isinstance(res, dict) and res.get("success"):
            starred = bool(res.get("starred"))
            star_count = int(res.get("star_count") or 0)
            with self._state_lock:
                for lst in (self.community_catalog, self.web_catalog):
                    for item in (lst or []):
                        if item.get("id") == photo_id:
                            item["starred_by_me"] = starred
                            item["star_count"] = star_count
            return {"ok": True, "photo_id": photo_id, "starred": starred, "star_count": star_count}
        err = (res.get("error") if isinstance(res, dict) else None) or f"Server returned HTTP {status}"
        return {"ok": False, "error": err}

    def download_web_photo(self, web_item, fmt, dest_path):
        """
        Download a published web observation to dest_path in the requested format:
        original | jpg | png | tiff | web_fits
        """
        if not web_item or not dest_path:
            return {"ok": False, "error": "Missing observation or destination path."}
        assets = web_item.get("assets") or {}
        fmt_key = str(fmt or "original").lower().strip()

        if fmt_key in ("original", "web_fits"):
            if fmt_key == "original":
                rel = assets.get("original_fits") or assets.get("web_fits") or assets.get("full") or assets.get("thumb")
            else:
                rel = assets.get("web_fits") or assets.get("original_fits")
            if not rel:
                return {"ok": False, "error": "Requested file asset is not available for this observation."}
            try:
                data = self.fetch_web_image_bytes(rel, timeout=120)
                with open(dest_path, "wb") as f:
                    f.write(data)
                return {"ok": True, "path": dest_path, "size_bytes": len(data)}
            except Exception as e:
                return {"ok": False, "error": str(e)}

        # Image export formats: jpg / png / tiff
        rel = assets.get("full") or assets.get("thumb")
        if not rel:
            return {"ok": False, "error": "High-resolution preview image is not available."}
        try:
            raw_bytes = self.fetch_web_image_bytes(rel, timeout=60)
            if fmt_key == "jpg" and str(rel).lower().endswith((".jpg", ".jpeg")):
                with open(dest_path, "wb") as f:
                    f.write(raw_bytes)
                return {"ok": True, "path": dest_path, "size_bytes": len(raw_bytes)}
            if not HAS_PIL:
                return {"ok": False, "error": "Pillow is required to convert images to PNG/TIFF."}
            img = Image.open(io.BytesIO(raw_bytes))
            if fmt_key == "jpg":
                img.convert("RGB").save(dest_path, "JPEG", quality=95)
            elif fmt_key == "png":
                img.save(dest_path, "PNG")
            elif fmt_key == "tiff":
                img.save(dest_path, "TIFF")
            else:
                img.convert("RGB").save(dest_path)
            sz = os.path.getsize(dest_path)
            return {"ok": True, "path": dest_path, "size_bytes": sz}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def find_similar_observations(self, web_item, radius_deg=2.0):
        """
        Find other observations (both community Web Catalog and local Desktop sessions)
        covering the same astronomical target or sky region within radius_deg.
        """
        if not web_item:
            return []

        ref_id = web_item.get("id")
        ref_res = web_item.get("_resolved") or {}
        ref_cid = ref_res.get("canonical_id") or "unknown"
        ref_feats = set(web_item.get("_feature_ids") or ())
        if ref_cid != "unknown":
            ref_feats.add(ref_cid)
        ref_ra = web_item.get("_ra_deg")
        ref_dec = web_item.get("_dec_deg")

        with self._state_lock:
            comm = list(self.community_catalog or [])
            locals_list = list(self.local_sessions or [])

        candidates = []

        # 1. Other community Web Catalog observations
        for cw in comm:
            if cw.get("id") == ref_id:
                continue
            c_res = cw.get("_resolved") or {}
            c_cid = c_res.get("canonical_id") or "unknown"
            c_feats = set(cw.get("_feature_ids") or ())
            if c_cid != "unknown":
                c_feats.add(c_cid)
            c_ra = cw.get("_ra_deg")
            c_dec = cw.get("_dec_deg")

            sep = None
            if ref_ra is not None and ref_dec is not None and c_ra is not None and c_dec is not None:
                sep = angular_distance_deg(ref_ra, ref_dec, c_ra, c_dec)

            same_target = bool(ref_cid != "unknown" and (c_cid == ref_cid or ref_cid in c_feats or (ref_feats & c_feats)))
            near_region = (sep is not None and sep <= radius_deg)
            if not (same_target or near_region):
                continue

            match_reason = "Same Target" if (ref_cid != "unknown" and c_cid == ref_cid) else (
                "Shared Region Feature" if same_target else f"{sep:.2f}° away"
            )
            candidates.append({
                "kind": "web",
                "key": cw.get("id"),
                "title": cw.get("title") or "Untitled",
                "source_label": f"@{cw.get('uploaded_by') or 'Astronomer'} (Web)",
                "date_obs": cw.get("date_obs") or "—",
                "integration": cw.get("exposure_formatted") or "—",
                "exposure_seconds": float(cw.get("exposure_seconds") or 0.0),
                "telescope": cw.get("telescope") or "—",
                "filter": cw.get("filter") or "—",
                "fov": (cw.get("fov") or {}).get("label") or "—",
                "star_count": int(cw.get("star_count") or 0),
                "starred_by_me": bool(cw.get("starred_by_me")),
                "same_target": same_target,
                "sep_deg": sep if sep is not None else 999.0,
                "match_reason": match_reason,
                "web_item": cw,
            })

        # 2. Local Desktop sessions (excluding restacked duplicates & exact self-match)
        for s in locals_list:
            if s.get("is_restacked") and s.get("has_raw_counterpart"):
                continue
            matched_ids = {w.get("id") for w in (s.get("matched_web_items") or []) if w.get("id")}
            if ref_id and ref_id in matched_ids:
                continue
            s_cid = s.get("canonical_id") or "unknown"
            s_ra = s.get("ra_deg")
            s_dec = s.get("dec_deg")

            sep = None
            if ref_ra is not None and ref_dec is not None and s_ra is not None and s_dec is not None:
                sep = angular_distance_deg(ref_ra, ref_dec, s_ra, s_dec)

            same_target = bool(ref_cid != "unknown" and (s_cid == ref_cid or s_cid in ref_feats))
            near_region = (sep is not None and sep <= radius_deg)
            if not (same_target or near_region):
                continue

            match_reason = "Same Target" if (ref_cid != "unknown" and s_cid == ref_cid) else f"{sep:.2f}° away"
            kind_lbl = "Local Combined" if s.get("is_combined") else "Local Session"
            candidates.append({
                "kind": "local",
                "key": s.get("session_key"),
                "title": s.get("display_name") or s.get("folder_name") or "Local Session",
                "source_label": f"{kind_lbl} ({s.get('session_kind') or 'Raw'})",
                "date_obs": s.get("date_iso") or "—",
                "integration": s.get("integration_formatted") or "—",
                "exposure_seconds": float(s.get("integration_seconds") or 0.0),
                "telescope": s.get("telescope") or s.get("session_kind") or "—",
                "filter": s.get("filter") or "—",
                "fov": "—",
                "star_count": None,
                "starred_by_me": False,
                "same_target": same_target,
                "sep_deg": sep if sep is not None else 999.0,
                "match_reason": match_reason,
                "session": s,
            })

        candidates.sort(key=lambda c: (0 if c["same_target"] else 1, c["sep_deg"], -c["exposure_seconds"]))
        return candidates


def launch_desktop_app():
    from nebulocity_qt_ui import launch_qt_app
    icon_cands = [
        APP_DIR / "nebulocity.ico",
        BUNDLE_DIR / "nebulocity.ico",
        APP_DIR / "nebulocity_icon.png",
    ]
    icon_path = next((str(p) for p in icon_cands if p.exists()), None)
    launch_qt_app(DesktopAppBackend, icon_path=icon_path)

def run_cli_test():
    b = DesktopAppBackend()
    state = b.serialize_state()
    print(f"Loaded {len(b.gazetteer.entries)} gazetteer objects.")
    print(f"Raw Sessions: {len(state['sessions'])} | Edited Photos: {len(state['edited_items'])} | Web Catalog: {len(state['web_catalog'])}")
    for ed in state["edited_items"][:15]:
        print(f"  Edited: {ed['status_short']:18} | {ed['filename']:34} | {ed['display_name']:32} | stack={ed['source_wizardstack']}")


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_cli_test()
    else:
        launch_desktop_app()
