#!/usr/bin/env python3
"""
Nebulocity Sky Planner & 360° Horizon Obstruction Engine
=========================================================
Pure Python + NumPy + Pillow astronomical visibility calculator,
360° equirectangular/panorama horizon obstruction detector,
Stellarium/N.I.N.A. .hrz importer/exporter, and community-aware target scorer.
"""

import hashlib
import io
import json
import math
import os
import re
import tempfile
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, time, timedelta, timezone

import numpy as np
from PIL import Image


DEG2RAD = math.pi / 180.0
RAD2DEG = 180.0 / math.pi


# ---------------------------------------------------------------------------
# Time & Astronomical Coordinate Math
# ---------------------------------------------------------------------------

def julian_date(utc_dt: datetime) -> float:
    """Compute Julian Date from a UTC datetime (naive assumed UTC)."""
    if utc_dt.tzinfo is not None:
        utc_dt = utc_dt.astimezone(timezone.utc).replace(tzinfo=None)
    y = utc_dt.year
    m = utc_dt.month
    d = (
        utc_dt.day
        + (utc_dt.hour + (utc_dt.minute + (utc_dt.second + utc_dt.microsecond / 1e6) / 60.0) / 60.0) / 24.0
    )
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    b = 2 - a + (a // 4)
    return int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + d + b - 1524.5


def gmst_deg(jd: float) -> float:
    """Greenwich Mean Sidereal Time in degrees [0, 360)."""
    t = (jd - 2451545.0) / 36525.0
    theta = (
        280.46061837
        + 360.98564736629 * (jd - 2451545.0)
        + 0.000387933 * (t * t)
        - (t * t * t) / 38710000.0
    )
    return theta % 360.0


def lst_deg(jd: float, lon_deg: float) -> float:
    """Local Sidereal Time in degrees [0, 360) for east-positive longitude."""
    return (gmst_deg(jd) + lon_deg) % 360.0


def angular_sep_deg(ra1_deg: float, dec1_deg: float, ra2_deg: float, dec2_deg: float) -> float:
    """Spherical angular separation in degrees between two J2000 coordinates."""
    r1 = ra1_deg * DEG2RAD
    d1 = dec1_deg * DEG2RAD
    r2 = ra2_deg * DEG2RAD
    d2 = dec2_deg * DEG2RAD
    cos_v = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(r1 - r2)
    cos_v = max(-1.0, min(1.0, cos_v))
    return math.degrees(math.acos(cos_v))


def ra_dec_to_alt_az(ra_deg, dec_deg, lat_deg: float, lst_d):
    """
    Convert (RA, Dec) in degrees to (Altitude, Azimuth) in degrees.
    Azimuth convention: 0=North, 90=East, 180=South, 270=West.
    Supports both Python scalars and NumPy arrays cleanly.
    """
    ha = np.deg2rad((np.asarray(lst_d) - np.asarray(ra_deg)) % 360.0)
    dec_r = np.deg2rad(np.asarray(dec_deg))
    lat_r = math.radians(float(lat_deg))

    sin_alt = np.sin(lat_r) * np.sin(dec_r) + np.cos(lat_r) * np.cos(dec_r) * np.cos(ha)
    sin_alt = np.clip(sin_alt, -1.0, 1.0)
    alt = np.rad2deg(np.arcsin(sin_alt))

    y = -np.cos(dec_r) * np.sin(ha)
    x = np.cos(lat_r) * np.sin(dec_r) - np.sin(lat_r) * np.cos(dec_r) * np.cos(ha)
    az = np.rad2deg(np.arctan2(y, x)) % 360.0

    if np.ndim(alt) == 0:
        return float(alt), float(az)
    return alt, az


def sun_ra_dec(jd: float):
    """Low-precision solar RA/Dec in degrees (~0.01 deg accuracy)."""
    n = jd - 2451545.0
    L = (280.460 + 0.9856474 * n) % 360.0
    g = math.radians((357.528 + 0.9856003 * n) % 360.0)
    lam = math.radians(L + 1.915 * math.sin(g) + 0.020 * math.sin(2.0 * g))
    eps = math.radians(23.439 - 0.0000004 * n)
    ra = math.degrees(math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))) % 360.0
    dec = math.degrees(math.asin(max(-1.0, min(1.0, math.sin(eps) * math.sin(lam)))))
    return ra, dec


def moon_ephemeris(jd: float, lat_deg: float = None, lon_deg: float = None) -> dict:
    """
    Compute Moon RA/Dec (deg), illuminated fraction [0..1], phase name,
    and optional local Alt/Az if observer lat/lon are supplied.
    """
    t = (jd - 2451545.0) / 36525.0
    Lm = (218.3164477 + 481267.88123421 * t) % 360.0
    Mm = math.radians((134.9633964 + 477198.8675055 * t) % 360.0)
    Ms = math.radians((357.5291092 + 35999.0502909 * t) % 360.0)
    D = math.radians((297.8501921 + 445267.1114034 * t) % 360.0)
    F = math.radians((93.2720950 + 483202.0175233 * t) % 360.0)

    lon_m = (
        Lm
        + 6.288774 * math.sin(Mm)
        + 1.274027 * math.sin(2 * D - Mm)
        + 0.658314 * math.sin(2 * D)
        + 0.213618 * math.sin(2 * Mm)
        - 0.185116 * math.sin(Ms)
        - 0.114332 * math.sin(2 * F)
    ) % 360.0
    lat_m = (
        5.128122 * math.sin(F)
        + 0.280602 * math.sin(Mm + F)
        + 0.277693 * math.sin(Mm - F)
        + 0.173237 * math.sin(2 * D - F)
    )

    lam_r = math.radians(lon_m)
    bet_r = math.radians(lat_m)
    eps = math.radians(23.439291 - 0.0130042 * t)

    sin_d = math.sin(bet_r) * math.cos(eps) + math.cos(bet_r) * math.sin(eps) * math.sin(lam_r)
    dec_deg = math.degrees(math.asin(max(-1.0, min(1.0, sin_d))))
    y = math.sin(lam_r) * math.cos(eps) - math.tan(bet_r) * math.sin(eps)
    x = math.cos(lam_r)
    ra_deg = math.degrees(math.atan2(y, x)) % 360.0

    sun_ra, sun_dec = sun_ra_dec(jd)
    elong = angular_sep_deg(ra_deg, dec_deg, sun_ra, sun_dec)
    illum = (1.0 - math.cos(math.radians(elong))) * 0.5

    # Determine waxing vs waning by ecliptic longitude ahead of sun
    n = jd - 2451545.0
    L_sun = (280.460 + 0.9856474 * n) % 360.0
    age_deg = (lon_m - L_sun) % 360.0

    if illum < 0.04:
        phase = "New Moon"
    elif illum > 0.96:
        phase = "Full Moon"
    elif age_deg < 180.0:
        if illum < 0.42:
            phase = "Waxing Crescent"
        elif illum <= 0.58:
            phase = "First Quarter"
        else:
            phase = "Waxing Gibbous"
    else:
        if illum > 0.58:
            phase = "Waning Gibbous"
        elif illum >= 0.42:
            phase = "Last Quarter"
        else:
            phase = "Waning Crescent"

    out = {
        "ra_deg": ra_deg,
        "dec_deg": dec_deg,
        "illumination": round(illum, 3),
        "illumination_pct": int(round(illum * 100)),
        "phase_name": phase,
    }
    if lat_deg is not None and lon_deg is not None:
        alt, az = ra_dec_to_alt_az(ra_deg, dec_deg, lat_deg, lst_deg(jd, lon_deg))
        out["alt_deg"] = round(alt, 2)
        out["az_deg"] = round(az, 2)
    return out


def compute_night_window(obs_date: date, lat_deg: float, lon_deg: float, tz_offset_hours: float) -> dict:
    """
    Compute Sunset, Dusk, Dawn, Sunrise and sampling timestamp grids
    for the observing night beginning on `obs_date` evening.
    """
    local_noon = datetime.combine(obs_date, time(12, 0))
    utc_start = local_noon - timedelta(hours=tz_offset_hours)
    tz_delta = timedelta(hours=tz_offset_hours)

    # Sample every 5 minutes across 24 hours
    steps_5m = 24 * 12 + 1
    utc_samples = [utc_start + timedelta(minutes=5 * i) for i in range(steps_5m)]
    sun_alts = []
    for udt in utc_samples:
        jd = julian_date(udt)
        s_ra, s_dec = sun_ra_dec(jd)
        s_alt, _ = ra_dec_to_alt_az(s_ra, s_dec, lat_deg, lst_deg(jd, lon_deg))
        sun_alts.append(s_alt)

    def _find_window(thresh_deg):
        below = [i for i, a in enumerate(sun_alts) if a < thresh_deg]
        if not below:
            return None, None
        return utc_samples[below[0]], utc_samples[below[-1]]

    sunset_utc, sunrise_utc = _find_window(-0.833)
    dusk_kind = "Astronomical (-18°)"
    dusk_utc, dawn_utc = _find_window(-18.0)
    if dusk_utc is None:
        dusk_kind = "Nautical (-12°)"
        dusk_utc, dawn_utc = _find_window(-12.0)
    if dusk_utc is None:
        dusk_kind = "Civil (-6°)"
        dusk_utc, dawn_utc = _find_window(-6.0)
    if dusk_utc is None:
        # Midnight sun edge case fallback: 22:00 - 03:00 local
        dusk_kind = "Midnight Window (No True Darkness)"
        dusk_utc = utc_start + timedelta(hours=10)
        dawn_utc = utc_start + timedelta(hours=15)

    if sunset_utc is None:
        sunset_utc = dusk_utc
    if sunrise_utc is None:
        sunrise_utc = dawn_utc

    # Build 10-minute dark grid [dusk..dawn] and full night chart grid [sunset-30m..sunrise+30m]
    dark_times = []
    t_cur = dusk_utc
    while t_cur <= dawn_utc:
        dark_times.append(t_cur)
        t_cur += timedelta(minutes=10)
    if not dark_times:
        dark_times = [dusk_utc]

    chart_start = sunset_utc - timedelta(minutes=20)
    chart_end = sunrise_utc + timedelta(minutes=20)
    chart_times = []
    t_cur = chart_start
    while t_cur <= chart_end:
        chart_times.append(t_cur)
        t_cur += timedelta(minutes=10)
    if not chart_times:
        chart_times = list(dark_times)

    dark_lsts = np.array([lst_deg(julian_date(t), lon_deg) for t in dark_times], dtype=np.float64)
    chart_lsts = np.array([lst_deg(julian_date(t), lon_deg) for t in chart_times], dtype=np.float64)

    # Midnight Moon summary
    mid_utc = dusk_utc + (dawn_utc - dusk_utc) / 2
    moon_mid = moon_ephemeris(julian_date(mid_utc), lat_deg, lon_deg)

    def _fmt_local(udt):
        return (udt + tz_delta).strftime("%H:%M")

    dark_hours = max(0.0, (dawn_utc - dusk_utc).total_seconds() / 3600.0)
    return {
        "obs_date": obs_date.isoformat(),
        "tz_offset_hours": tz_offset_hours,
        "sunset_utc": sunset_utc,
        "sunrise_utc": sunrise_utc,
        "dusk_utc": dusk_utc,
        "dawn_utc": dawn_utc,
        "sunset_local": _fmt_local(sunset_utc),
        "sunrise_local": _fmt_local(sunrise_utc),
        "dusk_local": _fmt_local(dusk_utc),
        "dawn_local": _fmt_local(dawn_utc),
        "dusk_kind": dusk_kind,
        "dark_hours": round(dark_hours, 1),
        "dark_times_utc": dark_times,
        "dark_lsts": dark_lsts,
        "chart_times_utc": chart_times,
        "chart_lsts": chart_lsts,
        "moon_mid": moon_mid,
    }


# ---------------------------------------------------------------------------
# 360° Photo Horizon Extraction & .hrz Import/Export
# ---------------------------------------------------------------------------

def default_flat_horizon(alt_deg: float = 15.0) -> list:
    """Return a uniform 360-degree horizon obstruction profile [az 0..359]."""
    a = max(0.0, min(88.0, float(alt_deg)))
    return [round(a, 1) for _ in range(360)]


def shift_horizon_profile(profile: list, north_offset_deg: float) -> list:
    """
    Rotate a 360-element horizon profile so photo azimuth aligns with True North.
    If True North sits at x = north_offset_deg across the photo [0..360),
    real sky azimuth `az` corresponds to photo angle `(az + north_offset_deg) % 360`.
    """
    if not profile or len(profile) != 360:
        return default_flat_horizon(15.0)
    shift = int(round(north_offset_deg)) % 360
    return [float(profile[(az + shift) % 360]) for az in range(360)]


def _circular_smooth(values: np.ndarray, window: int = 5) -> np.ndarray:
    """Circular median-then-mean smoothing for 360-degree azimuth profile."""
    if window <= 1:
        return values
    half = window // 2
    n = len(values)
    padded = np.concatenate([values[-half:], values, values[:half]])
    med = np.array([np.median(padded[i:i + window]) for i in range(n)], dtype=np.float64)
    if window >= 3:
        k = 3
        kh = 1
        pad2 = np.concatenate([med[-kh:], med, med[:kh]])
        med = np.array([np.mean(pad2[i:i + k]) for i in range(n)], dtype=np.float64)
    return med


def extract_horizon_from_360_photo(
    image_path: str,
    projection: str = "equirectangular",
    sensitivity: float = 0.50,
    horizon_y_frac: float = 0.50,
    vfov_top_deg: float = 90.0,
    smooth_window: int = 5,
) -> list:
    """
    Detect horizon obstruction altitudes [0..88 deg] across azimuth 0..359 deg
    from a 360 equirectangular photo (2:1) or stitched 360 horizon panorama.
    """
    with Image.open(image_path) as im:
        rgb = im.convert("RGB").resize((720, 360), Image.Resampling.BILINEAR)
        arr = np.asarray(rgb, dtype=np.float32)  # shape (H=360, W=720, 3)

    h_px, w_px, _ = arr.shape
    h_frac = max(0.20, min(0.95, float(horizon_y_frac)))
    sky_bottom = max(20, min(h_px - 1, int(round(h_px * h_frac))))

    # Reference sky color sampled from top sky strip
    top_rows = max(6, min(sky_bottom // 3, int(round(sky_bottom * 0.14))))
    sky_patch = arr[:top_rows, :, :]
    sky_rgb = np.median(sky_patch.reshape(-1, 3), axis=0)
    sky_spread = float(np.median(np.std(sky_patch.reshape(-1, 3), axis=0)))
    sky_luma = float(0.2126 * sky_rgb[0] + 0.7152 * sky_rgb[1] + 0.0722 * sky_rgb[2])

    # Sensitivity [0..1]: 0.5 default; higher sensitivity triggers on smaller sky/ground contrast
    sens = max(0.05, min(0.95, float(sensitivity)))
    dist_thresh = (1.15 - sens) * 58.0 + min(22.0, sky_spread * 0.8)
    dark_frac_thresh = (1.10 - sens) * 0.42
    top_limit_alt = 90.0 if projection == "equirectangular" else max(15.0, min(90.0, float(vfov_top_deg)))

    # Average 2 columns per azimuth degree -> shape (H, 360, 3)
    cols = 0.5 * (arr[:, 0::2, :] + arr[:, 1::2, :])
    luma_map = 0.2126 * cols[:, :, 0] + 0.7152 * cols[:, :, 1] + 0.0722 * cols[:, :, 2]

    # Per-azimuth sky estimate blended with global zenith reference for uneven lighting
    local_sky_rgb = np.median(cols[:top_rows, :, :], axis=0)  # (360, 3)
    ref_rgb = 0.55 * sky_rgb[None, :] + 0.45 * local_sky_rgb  # (360, 3)
    ref_luma = 0.2126 * ref_rgb[:, 0] + 0.7152 * ref_rgb[:, 1] + 0.0722 * ref_rgb[:, 2]

    diff = cols[:sky_bottom, :, :] - ref_rgb[None, :, :]
    color_dist = np.sqrt(np.sum(diff * diff, axis=2))  # (sky_bottom, 360)
    dark_drop = (ref_luma[None, :] - luma_map[:sky_bottom, :]) / np.maximum(ref_luma[None, :], 35.0)
    is_non_sky = (color_dist > dist_thresh) | (dark_drop > dark_frac_thresh)

    start_y = max(3, int(round(sky_bottom * 0.03)))
    alts = np.zeros(360, dtype=np.float64)
    for az in range(360):
        col_mask = is_non_sky[:, az]
        hit_y = sky_bottom
        # Require 3 consecutive non-sky rows to skip isolated stars, birds, or artifacts
        consec = 0
        for y in range(start_y, sky_bottom):
            if col_mask[y]:
                consec += 1
                if consec >= 3:
                    hit_y = y - 2
                    break
            else:
                consec = 0
        alt = top_limit_alt * (1.0 - (hit_y / float(sky_bottom)))
        alts[az] = max(0.0, min(88.0, alt))

    alts = _circular_smooth(alts, window=smooth_window)
    return [round(float(max(0.0, min(88.0, v))), 1) for v in alts]


def parse_hrz_file(path: str) -> list:
    """
    Parse a Stellarium / N.I.N.A. .hrz horizon file (columns: azimuth altitude).
    Interpolates linearly across all 360 azimuth degrees.
    """
    points = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.replace(",", " ").replace(";", " ").split()
            if len(parts) < 2:
                continue
            try:
                az = float(parts[0]) % 360.0
                alt = max(0.0, min(88.0, float(parts[1])))
                points.append((az, alt))
            except ValueError:
                continue

    if not points:
        raise ValueError("No valid azimuth/altitude pairs found in .hrz file.")

    points.sort(key=lambda x: x[0])
    az_arr = np.array([p[0] for p in points], dtype=np.float64)
    alt_arr = np.array([p[1] for p in points], dtype=np.float64)
    # Wrap boundaries for seamless 360-degree interpolation
    az_wrap = np.concatenate(([az_arr[-1] - 360.0], az_arr, [az_arr[0] + 360.0]))
    alt_wrap = np.concatenate(([alt_arr[-1]], alt_arr, [alt_arr[0]]))
    interp = np.interp(np.arange(360, dtype=np.float64), az_wrap, alt_wrap)
    return [round(float(max(0.0, min(88.0, v))), 1) for v in interp]


def export_hrz_file(profile: list, path: str):
    """Write a 360-point azimuth/altitude profile in standard .hrz format."""
    prof = profile if (profile and len(profile) == 360) else default_flat_horizon(15.0)
    with open(path, "w", encoding="utf-8") as f:
        f.write("# Nebulocity 360 Horizon Profile (Azimuth_Deg Altitude_Deg)\n")
        for az in range(360):
            f.write(f"{az} {float(prof[az]):.1f}\n")


# ---------------------------------------------------------------------------
# IP Geolocation Helper
# ---------------------------------------------------------------------------

def detect_location_by_ip(timeout: float = 5.0) -> dict:
    """Detect approximate city, latitude, longitude, and UTC offset via ip-api.com."""
    url = "http://ip-api.com/json/?fields=status,message,lat,lon,city,regionName,countryCode,offset"
    req = urllib.request.Request(url, headers={"User-Agent": "NebulocityDesktop/2.4.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("status") != "success":
            return {"ok": False, "error": data.get("message") or "Geolocation lookup failed."}
        parts = [p for p in (data.get("city"), data.get("regionName"), data.get("countryCode")) if p]
        return {
            "ok": True,
            "lat": round(float(data["lat"]), 4),
            "lon": round(float(data["lon"]), 4),
            "location_name": ", ".join(parts) or "Auto-Detected Location",
            "tz_offset_hours": round(float(data.get("offset", 0)) / 3600.0, 2),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _lookup_tz_offset_for_coords(lat: float, lon: float, timeout: float = 4.0) -> float:
    """Resolve current UTC offset (hours) for coordinates via Open-Meteo, falling back to solar offset."""
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={float(lat):.4f}&longitude={float(lon):.4f}"
        "&current=temperature_2m&timezone=auto"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "NebulocityDesktop/2.4 (https://nebulocity.space)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        sec = data.get("utc_offset_seconds")
        if sec is not None:
            return round(float(sec) / 3600.0, 2)
    except Exception:
        pass
    return round(float(lon) / 15.0, 1)


def geocode_location(query: str, timeout: float = 8.0) -> dict:
    """
    Resolve a street address, city, ZIP/postal code, landmark, or 'lat, lon' string
    into latitude, longitude, display name, short name, and UTC timezone offset.
    Uses OpenStreetMap Nominatim with Open-Meteo geocoding fallback.
    """
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "error": "Enter a street address, city, ZIP code, or landmark."}

    m_coords = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*$", q)
    if m_coords:
        lat = float(m_coords.group(1))
        lon = float(m_coords.group(2))
        if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            tz_off = _lookup_tz_offset_for_coords(lat, lon)
            return {
                "ok": True,
                "lat": round(lat, 4),
                "lon": round(lon, 4),
                "display_name": f"{lat:.4f}, {lon:.4f}",
                "short_name": "",
                "tz_offset_hours": tz_off,
            }

    last_err = None
    headers = {
        "User-Agent": "NebulocityDesktop/2.4 (https://nebulocity.space)",
        "Accept-Language": "en",
    }

    # 1. Primary: OpenStreetMap Nominatim
    try:
        nom_url = (
            f"https://nominatim.openstreetmap.org/search?q={urllib.parse.quote(q)}"
            "&format=json&limit=1&addressdetails=1"
        )
        req = urllib.request.Request(nom_url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            items = json.loads(resp.read().decode("utf-8"))
        if isinstance(items, list) and items:
            item = items[0]
            lat = round(float(item["lat"]), 4)
            lon = round(float(item["lon"]), 4)
            display_name = str(item.get("display_name") or q)
            addr = item.get("address") or {}
            city = (
                addr.get("city")
                or addr.get("town")
                or addr.get("village")
                or addr.get("hamlet")
                or addr.get("municipality")
                or ""
            )
            state = addr.get("state") or addr.get("region") or ""
            if city and state:
                short_name = f"{city}, {state}"
            elif city:
                short_name = city
            else:
                parts = [p.strip() for p in display_name.split(",") if p.strip()]
                short_name = ", ".join(parts[:2]) if parts else q
            tz_off = _lookup_tz_offset_for_coords(lat, lon)
            return {
                "ok": True,
                "lat": lat,
                "lon": lon,
                "display_name": display_name,
                "short_name": short_name,
                "tz_offset_hours": tz_off,
            }
    except Exception as e:
        last_err = str(e)

    # 2. Fallback: Open-Meteo Geocoding
    try:
        om_url = f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(q)}&count=1&format=json"
        req = urllib.request.Request(om_url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            om_data = json.loads(resp.read().decode("utf-8"))
        results = om_data.get("results") or []
        if results:
            r0 = results[0]
            lat = round(float(r0["latitude"]), 4)
            lon = round(float(r0["longitude"]), 4)
            name = str(r0.get("name") or q)
            admin1 = str(r0.get("admin1") or "")
            cc = str(r0.get("country_code") or "")
            disp_parts = [p for p in (name, admin1, cc) if p]
            short_parts = [p for p in (name, admin1 or cc) if p]
            tz_off = _lookup_tz_offset_for_coords(lat, lon)
            return {
                "ok": True,
                "lat": lat,
                "lon": lon,
                "display_name": ", ".join(disp_parts) or q,
                "short_name": ", ".join(short_parts) or name,
                "tz_offset_hours": tz_off,
            }
    except Exception as e:
        if not last_err:
            last_err = str(e)
        else:
            last_err = f"{last_err}; {e}"

    if last_err:
        return {"ok": False, "error": f"Geocoding error: {last_err}"}
    return {"ok": False, "error": "No matching location found. Try a city, postal code, or street address."}


# ---------------------------------------------------------------------------
# Target Night Visibility & Community Capture Planner
# ---------------------------------------------------------------------------

def plan_night_targets(
    gazetteer_objects: list,
    night_info: dict,
    lat_deg: float,
    lon_deg: float,
    horizon_profile: list,
    min_alt_deg: float = 20.0,
    user_captures: dict = None,
    community_captures: dict = None,
    include_stars: bool = True,
) -> list:
    """
    Evaluate all gazetteer objects over the observing night considering:
      - Observer location & night darkness window (dusk..dawn)
      - 360-degree horizon obstruction altitudes at each timestamp's azimuth
      - Minimum imaging altitude floor
      - User's local/web captures & community captures from nebulocity.space
    """
    user_captures = user_captures or {}
    community_captures = community_captures or {}
    prof = np.array(
        horizon_profile if (horizon_profile and len(horizon_profile) == 360) else default_flat_horizon(15.0),
        dtype=np.float64,
    )
    min_alt = float(min_alt_deg)
    tz_delta = timedelta(hours=float(night_info.get("tz_offset_hours", 0.0)))

    objs = [
        o for o in (gazetteer_objects or [])
        if o.get("ra_deg") is not None and o.get("dec_deg") is not None
        and (include_stars or "star" not in str(o.get("type", "")).lower())
    ]
    if not objs:
        return []

    ra_arr = np.array([float(o["ra_deg"]) for o in objs], dtype=np.float64)[:, None]
    dec_arr = np.array([float(o["dec_deg"]) for o in objs], dtype=np.float64)[:, None]

    dark_lsts = night_info["dark_lsts"][None, :]
    dark_times = night_info["dark_times_utc"]
    chart_lsts = night_info["chart_lsts"][None, :]
    chart_times = night_info["chart_times_utc"]

    # Vectorized altitude & azimuth calculation across dark and full-night grids
    dark_alts, dark_azs = ra_dec_to_alt_az(ra_arr, dec_arr, lat_deg, dark_lsts)
    chart_alts, chart_azs = ra_dec_to_alt_az(ra_arr, dec_arr, lat_deg, chart_lsts)

    dark_az_idx = np.clip(np.round(dark_azs).astype(int) % 360, 0, 359)
    dark_horz = prof[dark_az_idx]
    dark_floors = np.maximum(min_alt, dark_horz)
    clear_mask = dark_alts >= dark_floors
    math_above_mask = dark_alts >= min_alt

    chart_az_idx = np.clip(np.round(chart_azs).astype(int) % 360, 0, 359)
    chart_horz = prof[chart_az_idx]

    # Precompute Moon trajectory for the chart
    moon_mid = night_info.get("moon_mid") or {}
    moon_ra = float(moon_mid.get("ra_deg", 0.0))
    moon_dec = float(moon_mid.get("dec_deg", 0.0))
    moon_illum = float(moon_mid.get("illumination", 0.0))

    results = []
    for idx, obj in enumerate(objs):
        cid = obj.get("id") or ""
        alts_d = dark_alts[idx]
        c_mask = clear_mask[idx]
        m_mask = math_above_mask[idx]

        clear_indices = np.where(c_mask)[0]
        clear_minutes = int(len(clear_indices) * 10)
        math_minutes = int(np.sum(m_mask) * 10)

        max_alt_deg = float(np.max(alts_d))
        max_clear_alt_deg = float(np.max(alts_d[clear_indices])) if len(clear_indices) else 0.0
        transit_idx = int(np.argmax(alts_d))
        transit_local = (dark_times[transit_idx] + tz_delta).strftime("%H:%M")

        # Longest contiguous clear imaging window
        best_start_idx = best_end_idx = None
        if len(clear_indices):
            runs = np.split(clear_indices, np.where(np.diff(clear_indices) != 1)[0] + 1)
            longest_run = max(runs, key=len)
            best_start_idx = int(longest_run[0])
            best_end_idx = int(longest_run[-1])
            best_window_str = (
                f"{(dark_times[best_start_idx] + tz_delta).strftime('%H:%M')} - "
                f"{(dark_times[best_end_idx] + tz_delta).strftime('%H:%M')}"
            )
            longest_run_min = int(len(longest_run) * 10)
        else:
            best_window_str = "Blocked" if math_minutes >= 20 else "Below Horizon"
            longest_run_min = 0

        blocked_by_horizon = (math_minutes >= 20) and (clear_minutes < 20)
        moon_sep = round(angular_sep_deg(float(obj["ra_deg"]), float(obj["dec_deg"]), moon_ra, moon_dec), 1)

        ucap = user_captures.get(cid)
        ccap = community_captures.get(cid)
        u_sec = float((ucap or {}).get("total_seconds", 0.0))
        u_web = int((ucap or {}).get("web_count", 0))
        u_sess = int((ucap or {}).get("session_count", 0))
        c_count = int((ccap or {}).get("count", 0))

        is_star = "star" in str(obj.get("type", "")).lower()

        if u_web > 0 or u_sec >= 3600:
            capture_category = "captured"
        elif u_sess > 0:
            capture_category = "needs_more_data"
        elif c_count == 0:
            capture_category = "community_gap"
        else:
            capture_category = "community_popular"

        # Composite score (0..100) for clear targets
        if clear_minutes > 0:
            win_score = min(40.0, (clear_minutes / 240.0) * 40.0)
            alt_score = min(25.0, max(0.0, (max_clear_alt_deg - 15.0) / 75.0) * 25.0)
            moon_penalty = max(0.0, (35.0 - moon_sep) * 0.4 * moon_illum) if moon_sep < 35.0 else 0.0
            cat_bonus = 30.0 if capture_category == "community_gap" else (24.0 if capture_category == "community_popular" else (18.0 if capture_category == "needs_more_data" else 4.0))
            if is_star:
                cat_bonus *= 0.45
            score = max(0, min(100, int(round(win_score + alt_score + cat_bonus - moon_penalty))))
        else:
            score = 0

        results.append({
            "id": cid,
            "name": obj.get("name") or cid,
            "type": obj.get("type") or "Deep Sky Object",
            "constellation": obj.get("constellation") or "—",
            "ra_deg": float(obj["ra_deg"]),
            "dec_deg": float(obj["dec_deg"]),
            "radius_deg": float(obj.get("radius_deg") or 0.5),
            "catalogs": obj.get("catalogs") or [],
            "is_star": is_star,
            "clear_minutes": clear_minutes,
            "longest_run_min": longest_run_min,
            "math_minutes": math_minutes,
            "best_window_str": best_window_str,
            "max_alt_deg": round(max_alt_deg, 1),
            "max_clear_alt_deg": round(max_clear_alt_deg, 1),
            "transit_local": transit_local,
            "moon_sep_deg": moon_sep,
            "blocked_by_horizon": blocked_by_horizon,
            "capture_category": capture_category,
            "user_capture": ucap,
            "community_capture": ccap,
            "score": score,
            # Chart & Dome curves
            "chart_alts": chart_alts[idx].tolist(),
            "chart_azs": chart_azs[idx].tolist(),
            "chart_horz": chart_horz[idx].tolist(),
            "dark_alts": alts_d.tolist(),
            "dark_azs": dark_azs[idx].tolist(),
            "dark_clear": c_mask.tolist(),
        })

    results.sort(key=lambda r: (r["score"], r["clear_minutes"], r["max_clear_alt_deg"]), reverse=True)
    return results


# ---------------------------------------------------------------------------
# Multi-Site Observing Profile Helpers
# ---------------------------------------------------------------------------

def create_site_profile(
    name: str = "Home Site",
    lat: float = 40.7128,
    lon: float = -74.0060,
    tz_offset_hours: float = 0.0,
    min_alt_deg: float = 20.0,
    horizon_profile=None,
    horizon_photo_path: str = "",
    horizon_projection: str = "equirectangular",
    horizon_north_offset_deg: float = 0.0,
    horizon_sensitivity: float = 0.50,
    horizon_y_frac: float = 0.50,
    horizon_vfov_top_deg: float = 90.0,
    site_id: str = None,
    address: str = "",
    notes: str = "",
) -> dict:
    """Create a complete normalized observing site profile dict."""
    prof = list(horizon_profile) if (horizon_profile and len(horizon_profile) == 360) else default_flat_horizon(15.0)
    return {
        "id": str(site_id or f"site_{uuid.uuid4().hex[:8]}"),
        "name": str(name or "Observing Site").strip() or "Observing Site",
        "address": str(address or "").strip(),
        "notes": str(notes or "").strip(),
        "lat": round(float(lat), 4),
        "lon": round(float(lon), 4),
        "tz_offset_hours": round(float(tz_offset_hours), 2),
        "min_alt_deg": float(min_alt_deg),
        "horizon_profile": [round(float(max(0.0, min(88.0, v))), 1) for v in prof],
        "horizon_photo_path": str(horizon_photo_path or ""),
        "horizon_projection": str(horizon_projection or "equirectangular"),
        "horizon_north_offset_deg": float(horizon_north_offset_deg or 0.0),
        "horizon_sensitivity": round(float(horizon_sensitivity if horizon_sensitivity is not None else 0.50), 2),
        "horizon_y_frac": round(float(horizon_y_frac if horizon_y_frac is not None else 0.50), 2),
        "horizon_vfov_top_deg": float(horizon_vfov_top_deg if horizon_vfov_top_deg is not None else 90.0),
    }


def normalize_planner_settings(planner_cfg: dict, default_tz_offset: float = 0.0) -> dict:
    """
    Upgrade legacy single-site planner dicts or sanitize multi-site planner configs
    into {'active_site_id': str, 'sites': [site_dict, ...]}.
    """
    cfg = dict(planner_cfg) if isinstance(planner_cfg, dict) else {}
    raw_sites = cfg.get("sites")

    if isinstance(raw_sites, list) and len(raw_sites) > 0:
        sites = []
        seen_ids = set()
        for rs in raw_sites:
            if not isinstance(rs, dict):
                continue
            sid = str(rs.get("id") or f"site_{uuid.uuid4().hex[:8]}")
            if sid in seen_ids:
                sid = f"site_{uuid.uuid4().hex[:8]}"
            seen_ids.add(sid)
            sites.append(
                create_site_profile(
                    name=rs.get("name") or rs.get("location_name") or f"Site {len(sites) + 1}",
                    lat=rs.get("lat") if rs.get("lat") is not None else 40.7128,
                    lon=rs.get("lon") if rs.get("lon") is not None else -74.0060,
                    tz_offset_hours=rs.get("tz_offset_hours") if rs.get("tz_offset_hours") is not None else default_tz_offset,
                    min_alt_deg=rs.get("min_alt_deg") if rs.get("min_alt_deg") is not None else 20.0,
                    horizon_profile=rs.get("horizon_profile"),
                    horizon_photo_path=rs.get("horizon_photo_path") or "",
                    horizon_projection=rs.get("horizon_projection") or "equirectangular",
                    horizon_north_offset_deg=rs.get("horizon_north_offset_deg") or 0.0,
                    horizon_sensitivity=rs.get("horizon_sensitivity") if rs.get("horizon_sensitivity") is not None else 0.50,
                    horizon_y_frac=rs.get("horizon_y_frac") if rs.get("horizon_y_frac") is not None else 0.50,
                    horizon_vfov_top_deg=rs.get("horizon_vfov_top_deg") if rs.get("horizon_vfov_top_deg") is not None else 90.0,
                    site_id=sid,
                    address=rs.get("address") or "",
                    notes=rs.get("notes") or "",
                )
            )
    else:
        # Migrate legacy single-site planner dict seamlessly
        legacy_name = str(cfg.get("location_name") or "").strip() or "Home Site"
        sites = [
            create_site_profile(
                name=legacy_name,
                lat=cfg.get("lat") if cfg.get("lat") is not None else 40.7128,
                lon=cfg.get("lon") if cfg.get("lon") is not None else -74.0060,
                tz_offset_hours=cfg.get("tz_offset_hours") if cfg.get("tz_offset_hours") is not None else default_tz_offset,
                min_alt_deg=cfg.get("min_alt_deg") if cfg.get("min_alt_deg") is not None else 20.0,
                horizon_profile=cfg.get("horizon_profile"),
                horizon_photo_path=cfg.get("horizon_photo_path") or "",
                horizon_projection=cfg.get("horizon_projection") or "equirectangular",
                horizon_north_offset_deg=cfg.get("horizon_north_offset_deg") or 0.0,
                horizon_sensitivity=cfg.get("horizon_sensitivity") if cfg.get("horizon_sensitivity") is not None else 0.50,
                horizon_y_frac=cfg.get("horizon_y_frac") if cfg.get("horizon_y_frac") is not None else 0.50,
                horizon_vfov_top_deg=cfg.get("horizon_vfov_top_deg") if cfg.get("horizon_vfov_top_deg") is not None else 90.0,
                site_id="site_default",
                address=cfg.get("address") or "",
                notes=cfg.get("notes") or "",
            )
        ]

    if not sites:
        sites = [create_site_profile(tz_offset_hours=default_tz_offset, site_id="site_default")]

    active_id = str(cfg.get("active_site_id") or "")
    if not any(s["id"] == active_id for s in sites):
        active_id = sites[0]["id"]

    return {
        "active_site_id": active_id,
        "sites": sites,
        "optics": normalize_optics_settings(cfg.get("optics")),
    }


def get_active_site(planner_cfg: dict, default_tz_offset: float = 0.0):
    """Return (normalized_planner_cfg, active_site_dict)."""
    norm = normalize_planner_settings(planner_cfg, default_tz_offset=default_tz_offset)
    active = next((s for s in norm["sites"] if s["id"] == norm["active_site_id"]), norm["sites"][0])
    return norm, active


# ---------------------------------------------------------------------------
# Optics / Telescope + Camera Presets, FOV & Polar (EQ) Framing Math
# ---------------------------------------------------------------------------

SMART_RIG_PRESETS = [
    {
        "id": "dwarf3_tele",
        "name": "DWARF 3 (Tele)",
        "focal_mm": 150.0,
        "reducer": 1.0,
        "sensor_w_mm": 7.68,
        "sensor_h_mm": 4.32,
        "pixel_um": 2.00,
        "res_w": 3840,
        "res_h": 2160,
        "category": "smart",
    },
    {
        "id": "dwarf2_tele",
        "name": "DWARF II (Tele)",
        "focal_mm": 100.0,
        "reducer": 1.0,
        "sensor_w_mm": 5.57,
        "sensor_h_mm": 3.13,
        "pixel_um": 1.45,
        "res_w": 3840,
        "res_h": 2160,
        "category": "smart",
    },
    {
        "id": "seestar_s50",
        "name": "ZWO Seestar S50",
        "focal_mm": 250.0,
        "reducer": 1.0,
        "sensor_w_mm": 3.13,
        "sensor_h_mm": 5.57,
        "pixel_um": 2.90,
        "res_w": 1080,
        "res_h": 1920,
        "category": "smart",
    },
    {
        "id": "seestar_s30",
        "name": "ZWO Seestar S30",
        "focal_mm": 150.0,
        "reducer": 1.0,
        "sensor_w_mm": 3.13,
        "sensor_h_mm": 5.57,
        "pixel_um": 2.90,
        "res_w": 1080,
        "res_h": 1920,
        "category": "smart",
    },
    {
        "id": "vespera_2",
        "name": "Vaonis Vespera II",
        "focal_mm": 250.0,
        "reducer": 1.0,
        "sensor_w_mm": 11.14,
        "sensor_h_mm": 6.26,
        "pixel_um": 2.90,
        "res_w": 3840,
        "res_h": 2160,
        "category": "smart",
    },
    {
        "id": "vespera_pro",
        "name": "Vaonis Vespera Pro",
        "focal_mm": 250.0,
        "reducer": 1.0,
        "sensor_w_mm": 7.10,
        "sensor_h_mm": 7.10,
        "pixel_um": 2.00,
        "res_w": 3536,
        "res_h": 3536,
        "category": "smart",
    },
    {
        "id": "vespera_classic",
        "name": "Vaonis Vespera Classic",
        "focal_mm": 200.0,
        "reducer": 1.0,
        "sensor_w_mm": 5.57,
        "sensor_h_mm": 3.13,
        "pixel_um": 2.90,
        "res_w": 1920,
        "res_h": 1080,
        "category": "smart",
    },
    {
        "id": "celestron_origin",
        "name": "Celestron Origin",
        "focal_mm": 335.0,
        "reducer": 1.0,
        "sensor_w_mm": 7.40,
        "sensor_h_mm": 4.92,
        "pixel_um": 2.40,
        "res_w": 3096,
        "res_h": 2080,
        "category": "smart",
    },
    {
        "id": "unistellar_evscope2",
        "name": "Unistellar eVscope 2 / eQuinox 2",
        "focal_mm": 450.0,
        "reducer": 1.0,
        "sensor_w_mm": 7.78,
        "sensor_h_mm": 4.38,
        "pixel_um": 2.90,
        "res_w": 2688,
        "res_h": 1512,
        "category": "smart",
    },
    {
        "id": "unistellar_odyssey",
        "name": "Unistellar Odyssey / Pro",
        "focal_mm": 320.0,
        "reducer": 1.0,
        "sensor_w_mm": 5.57,
        "sensor_h_mm": 3.13,
        "pixel_um": 1.45,
        "res_w": 3840,
        "res_h": 2160,
        "category": "smart",
    },
]

TELESCOPE_PRESETS = [
    {"id": "redcat51", "name": "William Optics RedCat 51", "focal_mm": 250.0, "reducer": 1.0},
    {"id": "fra400", "name": "Askar FRA400", "focal_mm": 400.0, "reducer": 1.0},
    {"id": "rasa8", "name": "Celestron RASA 8", "focal_mm": 400.0, "reducer": 1.0},
    {"id": "evostar72ed", "name": "Sky-Watcher Evostar 72ED", "focal_mm": 420.0, "reducer": 1.0},
    {"id": "esprit100", "name": "Sky-Watcher Esprit 100ED", "focal_mm": 550.0, "reducer": 1.0},
    {"id": "evostar80ed", "name": "Sky-Watcher Evostar 80ED", "focal_mm": 600.0, "reducer": 1.0},
    {"id": "edgehd8_red", "name": "Celestron EdgeHD 8 (0.7x Reducer)", "focal_mm": 2032.0, "reducer": 0.7},
    {"id": "sct8", "name": "Celestron 8\" SCT (Native f/10)", "focal_mm": 2032.0, "reducer": 1.0},
    {"id": "lens135", "name": "135mm f/2 Telephoto Lens", "focal_mm": 135.0, "reducer": 1.0},
    {"id": "lens50", "name": "50mm Widefield Prime Lens", "focal_mm": 50.0, "reducer": 1.0},
]

CAMERA_PRESETS = [
    {"id": "asi533", "name": "ZWO ASI533MC / MM (IMX533)", "sensor_w_mm": 11.30, "sensor_h_mm": 11.30, "pixel_um": 3.76, "res_w": 3008, "res_h": 3008},
    {"id": "asi2600", "name": "ZWO ASI2600MC / MM (APS-C)", "sensor_w_mm": 23.50, "sensor_h_mm": 15.70, "pixel_um": 3.76, "res_w": 6248, "res_h": 4176},
    {"id": "asi585", "name": "ZWO ASI585MC (IMX585)", "sensor_w_mm": 11.14, "sensor_h_mm": 6.26, "pixel_um": 2.90, "res_w": 3840, "res_h": 2160},
    {"id": "asi294", "name": "ZWO ASI294MC / MM (4/3\")", "sensor_w_mm": 19.10, "sensor_h_mm": 13.00, "pixel_um": 4.63, "res_w": 4144, "res_h": 2822},
    {"id": "asi183", "name": "ZWO ASI183MC / MM (IMX183)", "sensor_w_mm": 13.20, "sensor_h_mm": 8.80, "pixel_um": 2.40, "res_w": 5496, "res_h": 3672},
    {"id": "asi6200", "name": "ZWO ASI6200MC / MM (Full Frame)", "sensor_w_mm": 36.00, "sensor_h_mm": 24.00, "pixel_um": 3.76, "res_w": 9576, "res_h": 6388},
    {"id": "apsc_dslr", "name": "APS-C DSLR / Mirrorless", "sensor_w_mm": 22.30, "sensor_h_mm": 14.90, "pixel_um": 3.70, "res_w": 6000, "res_h": 4000},
    {"id": "m43", "name": "Micro Four Thirds Camera", "sensor_w_mm": 17.30, "sensor_h_mm": 13.00, "pixel_um": 3.70, "res_w": 4656, "res_h": 3520},
]


def create_rig_profile(
    name: str = "Custom Rig",
    focal_mm: float = 250.0,
    reducer: float = 1.0,
    sensor_w_mm: float = 11.30,
    sensor_h_mm: float = 11.30,
    pixel_um: float = 3.76,
    res_w: int = 3008,
    res_h: int = 3008,
    rig_id: str = None,
    category: str = "custom",
) -> dict:
    """Create a normalized telescope/camera rig profile dict."""
    return {
        "id": str(rig_id or f"rig_{uuid.uuid4().hex[:8]}"),
        "name": str(name or "Custom Rig").strip() or "Custom Rig",
        "focal_mm": round(max(10.0, min(10000.0, float(focal_mm))), 2),
        "reducer": round(max(0.20, min(5.0, float(reducer if reducer is not None else 1.0))), 3),
        "sensor_w_mm": round(max(1.0, min(120.0, float(sensor_w_mm))), 3),
        "sensor_h_mm": round(max(1.0, min(120.0, float(sensor_h_mm))), 3),
        "pixel_um": round(max(0.0, min(50.0, float(pixel_um if pixel_um is not None else 0.0))), 3),
        "res_w": max(0, int(res_w or 0)),
        "res_h": max(0, int(res_h or 0)),
        "category": str(category or "custom"),
    }


def normalize_optics_settings(raw_optics: dict) -> dict:
    """Normalize persisted Sky Planner telescope/camera & EQ framing settings."""
    cfg = dict(raw_optics) if isinstance(raw_optics, dict) else {}
    builtin_ids = {p["id"] for p in SMART_RIG_PRESETS}
    custom_rigs = []
    seen_ids = set(builtin_ids)
    for rr in (cfg.get("custom_rigs") or []):
        if not isinstance(rr, dict):
            continue
        rid = str(rr.get("id") or f"rig_{uuid.uuid4().hex[:8]}")
        if rid in seen_ids:
            rid = f"rig_{uuid.uuid4().hex[:8]}"
        seen_ids.add(rid)
        custom_rigs.append(
            create_rig_profile(
                name=rr.get("name") or f"Custom Rig {len(custom_rigs) + 1}",
                focal_mm=rr.get("focal_mm") if rr.get("focal_mm") is not None else 250.0,
                reducer=rr.get("reducer") if rr.get("reducer") is not None else 1.0,
                sensor_w_mm=rr.get("sensor_w_mm") if rr.get("sensor_w_mm") is not None else 11.3,
                sensor_h_mm=rr.get("sensor_h_mm") if rr.get("sensor_h_mm") is not None else 11.3,
                pixel_um=rr.get("pixel_um") if rr.get("pixel_um") is not None else 3.76,
                res_w=rr.get("res_w") or 0,
                res_h=rr.get("res_h") or 0,
                rig_id=rid,
                category="custom",
            )
        )

    all_ids = builtin_ids | {r["id"] for r in custom_rigs}
    active_rig_id = str(cfg.get("active_rig_id") or "dwarf3_tele")
    if active_rig_id not in all_ids:
        active_rig_id = "dwarf3_tele"

    try:
        pa_deg = float(cfg.get("pa_deg") if cfg.get("pa_deg") is not None else 0.0) % 360.0
    except Exception:
        pa_deg = 0.0

    show_fov = bool(cfg.get("show_fov", True))
    valid_surveys = {s[0] for s in SKY_SURVEY_PRESETS}
    sky_survey = str(cfg.get("sky_survey") or "dss2_color")
    if sky_survey not in valid_surveys:
        sky_survey = "dss2_color"
    # Migrate v2.5.1 default ('gaia_dr3' with sky_survey_v < 2) to DSS2 Color
    if int(cfg.get("sky_survey_v") or 1) < 2 and sky_survey == "gaia_dr3":
        sky_survey = "dss2_color"

    return {
        "active_rig_id": active_rig_id,
        "show_fov": show_fov,
        "pa_deg": round(pa_deg, 1),
        "sky_survey": sky_survey,
        "sky_survey_v": 2,
        "custom_rigs": custom_rigs,
    }


def get_all_rig_profiles(optics_cfg: dict) -> list:
    """Return custom rigs followed by built-in smart-telescope presets."""
    norm = normalize_optics_settings(optics_cfg)
    return list(norm["custom_rigs"]) + [dict(p) for p in SMART_RIG_PRESETS]


def get_active_rig(optics_cfg: dict) -> dict:
    """Return the active rig dict from normalized optics settings."""
    norm = normalize_optics_settings(optics_cfg)
    all_rigs = get_all_rig_profiles(norm)
    return next((r for r in all_rigs if r["id"] == norm["active_rig_id"]), dict(SMART_RIG_PRESETS[0]))


def compute_fov_metrics(rig: dict) -> dict:
    """Compute angular FOV (deg & arcmin), effective focal length, and pixel scale."""
    r = rig or SMART_RIG_PRESETS[0]
    focal = max(5.0, float(r.get("focal_mm") or 150.0))
    reducer = max(0.2, float(r.get("reducer") or 1.0))
    eff_focal = max(5.0, focal * reducer)
    sw = max(0.5, float(r.get("sensor_w_mm") or 7.68))
    sh = max(0.5, float(r.get("sensor_h_mm") or 4.32))
    pix = max(0.0, float(r.get("pixel_um") or 0.0))

    fov_w_deg = 2.0 * math.degrees(math.atan(sw / (2.0 * eff_focal)))
    fov_h_deg = 2.0 * math.degrees(math.atan(sh / (2.0 * eff_focal)))
    fov_diag_deg = 2.0 * math.degrees(math.atan(math.hypot(sw, sh) / (2.0 * eff_focal)))
    fov_w_arcmin = fov_w_deg * 60.0
    fov_h_arcmin = fov_h_deg * 60.0
    scale_arcsec = (206.264806 * pix) / eff_focal if pix > 0 else 0.0

    fov_deg_label = f"{fov_w_deg:.2f}° × {fov_h_deg:.2f}°"
    fov_arcmin_label = f"{fov_w_arcmin:.0f}' × {fov_h_arcmin:.0f}'"
    scale_label = f'{scale_arcsec:.2f}"/px' if scale_arcsec > 0 else "—"
    return {
        "eff_focal_mm": round(eff_focal, 1),
        "fov_w_deg": fov_w_deg,
        "fov_h_deg": fov_h_deg,
        "fov_diag_deg": fov_diag_deg,
        "fov_w_arcmin": fov_w_arcmin,
        "fov_h_arcmin": fov_h_arcmin,
        "pixel_scale_arcsec": scale_arcsec,
        "fov_deg_label": fov_deg_label,
        "fov_arcmin_label": fov_arcmin_label,
        "scale_label": scale_label,
    }


def parallactic_angle_deg(ra_deg: float, dec_deg: float, lat_deg: float, lst_deg_val: float) -> float:
    """
    Parallactic angle q in degrees (-180, 180]: angle from Celestial North to Zenith,
    measured East of North. Negative rising East, 0 at southern meridian transit, positive setting West.
    """
    H = (((float(lst_deg_val) - float(ra_deg)) + 180.0) % 360.0) - 180.0
    H_r = H * DEG2RAD
    dec_r = float(dec_deg) * DEG2RAD
    lat_r = float(lat_deg) * DEG2RAD
    denom = math.tan(lat_r) * math.cos(dec_r) - math.sin(dec_r) * math.cos(H_r)
    q = math.degrees(math.atan2(math.sin(H_r), denom))
    return q


def gnomonic_inverse_radec(ra0_deg: float, dec0_deg: float, xi: float, eta: float):
    """
    Exact spherical gnomonic inverse projection around (ra0_deg, dec0_deg).
    xi is tangent East (+RA), eta is tangent North (+Dec), in dimensionless tangent units.
    Returns (ra_deg in [0, 360), dec_deg in [-90, 90]).
    """
    ra0 = float(ra0_deg) * DEG2RAD
    dec0 = float(dec0_deg) * DEG2RAD
    rho = math.hypot(float(xi), float(eta))
    if rho < 1e-12:
        return float(ra0_deg) % 360.0, float(dec0_deg)
    c = math.atan(rho)
    sin_c = math.sin(c)
    cos_c = math.cos(c)
    sin_d0 = math.sin(dec0)
    cos_d0 = math.cos(dec0)

    sin_dec = max(-1.0, min(1.0, cos_c * sin_d0 + (eta * sin_c * cos_d0) / rho))
    dec = math.asin(sin_dec)
    ra = ra0 + math.atan2(xi * sin_c, rho * cos_d0 * cos_c - eta * sin_d0 * sin_c)
    return (ra * RAD2DEG) % 360.0, dec * RAD2DEG


def eq_framing_box_radec(
    ra0_deg: float,
    dec0_deg: float,
    fov_w_deg: float,
    fov_h_deg: float,
    pa_deg: float = 0.0,
    steps_per_edge: int = 6,
) -> dict:
    """
    Compute the celestial perimeter polygon & cardinal midpoints of a sensor FOV rectangle
    in Polar (Equatorial / EQ) orientation centered on (ra0_deg, dec0_deg).

    At pa_deg = 0°, sensor width aligns East-West (+RA/-RA) and sensor height aligns
    North-South (+Dec/-Dec). Positive PA rotates sensor North Eastward (PA East of North).
    """
    half_w = math.tan(max(0.01, float(fov_w_deg)) * 0.5 * DEG2RAD)
    half_h = math.tan(max(0.01, float(fov_h_deg)) * 0.5 * DEG2RAD)
    pa_r = float(pa_deg) * DEG2RAD
    cos_p = math.cos(pa_r)
    sin_p = math.sin(pa_r)

    def _to_sky(u: float, v: float):
        xi = u * cos_p + v * sin_p
        eta = -u * sin_p + v * cos_p
        return gnomonic_inverse_radec(ra0_deg, dec0_deg, xi, eta)

    # Corners in CCW sky order: NE -> NW -> SW -> SE
    uv_corners = [
        (+half_w, +half_h),
        (-half_w, +half_h),
        (-half_w, -half_h),
        (+half_w, -half_h),
    ]
    corners = [_to_sky(u, v) for u, v in uv_corners]
    n_sub = max(1, int(steps_per_edge))
    poly = []
    for i in range(4):
        u0, v0 = uv_corners[i]
        u1, v1 = uv_corners[(i + 1) % 4]
        for s in range(n_sub):
            t = s / float(n_sub)
            poly.append(_to_sky(u0 + (u1 - u0) * t, v0 + (v1 - v0) * t))

    return {
        "corners": corners,
        "poly": poly,
        "north_mid": _to_sky(0.0, +half_h),
        "west_mid": _to_sky(-half_w, 0.0),
        "south_mid": _to_sky(0.0, -half_h),
        "east_mid": _to_sky(+half_w, 0.0),
    }


# ---------------------------------------------------------------------------
# Gaia DR3 / DSS2 Sky Imagery Cutout Fetcher & Disk Cache (CDS hips2fits)
# ---------------------------------------------------------------------------

SKY_SURVEY_PRESETS = (
    ("dss2_color", "DSS2 Color", "CDS/P/DSS2/color"),
    ("gaia_dss2", "DSS2 + Gaia", None),
    ("gaia_dr3", "Gaia DR3", "CDS/P/DM/flux-color-Rp-G-Bp/I/355/gaiadr3"),
    ("off", "No Imagery", None),
)

SKY_CUTOUT_FOV_BUCKETS = (0.75, 1.15, 1.75, 2.6, 3.9, 5.8, 8.8, 13.5, 20.5, 31.0, 46.0)


def get_survey_label(survey_id: str) -> str:
    """Human-readable label for a sky survey preset ID."""
    for sid, lbl, _ in SKY_SURVEY_PRESETS:
        if sid == survey_id:
            return lbl
    return "DSS2 Color"


def get_sky_survey_cache_dir() -> str:
    """Return (and create) local cache directory for sky survey JPEG cutouts."""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache") or tempfile.gettempdir()
    cdir = os.path.join(base, "Nebulocity", "sky_survey_cache")
    os.makedirs(cdir, exist_ok=True)
    return cdir


def select_cutout_fov_bucket(view_span_deg: float) -> float:
    """Pick a quantized HiPS FOV large enough to cover a rotated square view without corner clipping."""
    needed = max(0.5, float(view_span_deg) * 1.48)
    for b in SKY_CUTOUT_FOV_BUCKETS:
        if b >= needed:
            return b
    return SKY_CUTOUT_FOV_BUCKETS[-1]


def _fetch_hips2fits_jpeg(
    hips_id: str,
    ra_deg: float,
    dec_deg: float,
    fov_deg: float,
    size_px: int = 600,
    timeout: float = 12.0,
) -> bytes:
    """Download a North-Up ICRS gnomonic (TAN) cutout JPEG from CDS hips2fits mirrors."""
    qs = urllib.parse.urlencode({
        "hips": hips_id,
        "ra": f"{float(ra_deg):.5f}",
        "dec": f"{float(dec_deg):.5f}",
        "fov": f"{float(fov_deg):.4f}",
        "width": int(size_px),
        "height": int(size_px),
        "projection": "TAN",
        "coordsys": "icrs",
        "rotation_angle": 0,
        "format": "jpg",
    })
    last_err = None
    for host in ("https://alasky.cds.unistra.fr", "https://alaskybis.cds.unistra.fr"):
        url = f"{host}/hips-image-services/hips2fits?{qs}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "NebulocityDesktop/2.5.2"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if data and len(data) > 500:
                return data
        except Exception as e:
            last_err = str(e)
    raise RuntimeError(last_err or f"hips2fits returned empty cutout for {hips_id}")


def fetch_sky_survey_cutout(
    ra_deg: float,
    dec_deg: float,
    view_span_deg: float,
    survey_id: str = "dss2_color",
    size_px: int = 600,
    cache_dir: str = None,
    timeout: float = 12.0,
) -> dict:
    """
    Retrieve a tangent-plane (TAN) sky imagery cutout centered near (ra_deg, dec_deg)
    using DSS2 Color, Gaia DR3 color flux, or a blended DSS2+Gaia composite.
    """
    sid = str(survey_id or "dss2_color")
    if sid == "off":
        return {"ok": False, "error": "Imagery disabled"}

    q_ra = round(float(ra_deg) % 360.0, 3)
    q_dec = round(max(-89.9, min(89.9, float(dec_deg))), 3)
    bucket_fov = select_cutout_fov_bucket(view_span_deg)
    cdir = cache_dir or get_sky_survey_cache_dir()
    os.makedirs(cdir, exist_ok=True)

    key_str = f"{sid}|{q_ra:.3f}|{q_dec:.3f}|{bucket_fov:.2f}|{int(size_px)}"
    key_hash = hashlib.sha1(key_str.encode("utf-8")).hexdigest()[:14]
    cache_path = os.path.join(cdir, f"{sid}_{key_hash}.jpg")

    if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 500:
        with open(cache_path, "rb") as f:
            raw = f.read()
        return {
            "ok": True,
            "bytes": raw,
            "path": cache_path,
            "ra_deg": q_ra,
            "dec_deg": q_dec,
            "fov_deg": bucket_fov,
            "survey_id": sid,
            "cached": True,
        }

    try:
        if sid == "gaia_dss2":
            g_res = fetch_sky_survey_cutout(q_ra, q_dec, view_span_deg, "gaia_dr3", size_px=size_px, cache_dir=cdir, timeout=timeout)
            d_res = fetch_sky_survey_cutout(q_ra, q_dec, view_span_deg, "dss2_color", size_px=size_px, cache_dir=cdir, timeout=timeout)
            if not g_res.get("ok") and not d_res.get("ok"):
                return {"ok": False, "error": g_res.get("error") or d_res.get("error") or "Cutout failed"}
            if not d_res.get("ok"):
                return g_res
            if not g_res.get("ok"):
                return d_res
            img_g = np.asarray(Image.open(io.BytesIO(g_res["bytes"])).convert("RGB"), dtype=np.float32)
            img_d = np.asarray(Image.open(io.BytesIO(d_res["bytes"])).convert("RGB"), dtype=np.float32)
            # Combine DSS2 optical nebulae with Gaia DR3 rich star & dust structure
            blended = np.clip(img_d * 0.82 + img_g * 0.62, 0.0, 255.0).astype(np.uint8)
            out_buf = io.BytesIO()
            Image.fromarray(blended).save(out_buf, format="JPEG", quality=90)
            raw = out_buf.getvalue()
        else:
            hips_id = next((h for s, _, h in SKY_SURVEY_PRESETS if s == sid and h), "CDS/P/DSS2/color")
            raw = _fetch_hips2fits_jpeg(hips_id, q_ra, q_dec, bucket_fov, size_px=size_px, timeout=timeout)

        tmp_path = f"{cache_path}.{uuid.uuid4().hex[:6]}.tmp"
        with open(tmp_path, "wb") as f:
            f.write(raw)
        os.replace(tmp_path, cache_path)
        return {
            "ok": True,
            "bytes": raw,
            "path": cache_path,
            "ra_deg": q_ra,
            "dec_deg": q_dec,
            "fov_deg": bucket_fov,
            "survey_id": sid,
            "cached": False,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}
