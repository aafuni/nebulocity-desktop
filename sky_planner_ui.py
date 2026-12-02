#!/usr/bin/env python3
"""
Nebulocity Sky Planner & 360° Horizon Mapper UI (PySide6)
==========================================================
Interactive polar sky dome, target altitude vs time chart with dynamic
obstruction shading, 360° photo horizon mapper dialog, and community-aware
target planner panel.
"""

import copy
import math
import os
import webbrowser
from datetime import date, datetime, timedelta

from PySide6.QtCore import Qt, QPointF, QRectF, QThreadPool, QTimer, Signal, QDate
from PySide6.QtGui import (
    QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDateEdit, QDialog,
    QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox,
    QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QToolTip, QVBoxLayout, QWidget,
    QButtonGroup
)

import sky_planner as sp


CATEGORY_COLORS = {
    "community_gap": QColor("#fbbf24"),      # Amber Gold: uncaptured by anyone
    "community_popular": QColor("#34d399"),  # Emerald: community captured, you haven't
    "needs_more_data": QColor("#38bdf8"),    # Cyan: local/partial capture
    "captured": QColor("#a78bfa"),           # Violet: already captured & uploaded
}

CATEGORY_LABELS = {
    "community_gap": "Community Gap (Uncaptured)",
    "community_popular": "New to You (On Site)",
    "needs_more_data": "Partial / Local Only",
    "captured": "Captured & Synced",
}


def _az_alt_to_xy(cx: float, cy: float, radius: float, az_deg: float, alt_deg: float) -> QPointF:
    """Polar sky-dome projection: N=top (0), E=left (90), S=bottom (180), W=right (270)."""
    r_frac = max(0.0, min(1.08, (90.0 - float(alt_deg)) / 90.0))
    r = radius * r_frac
    rad = math.radians(float(az_deg))
    return QPointF(cx - r * math.sin(rad), cy - r * math.cos(rad))


def _altaz_basis(az0_deg: float, alt0_deg: float):
    """Orthonormal sky tangent basis (u_right=+Az/W, u_up=+Alt/Zenith, fwd) at (az0, alt0)."""
    az = math.radians(float(az0_deg))
    alt = math.radians(float(alt0_deg))
    ca, sa = math.cos(alt), math.sin(alt)
    cz, sz = math.cos(az), math.sin(az)
    fwd = (ca * cz, ca * sz, sa)
    u_up = (-sa * cz, -sa * sz, ca)
    u_right = (-sz, cz, 0.0)
    return u_right, u_up, fwd


def _altaz_unit(az_deg: float, alt_deg: float):
    az = math.radians(float(az_deg))
    alt = math.radians(float(alt_deg))
    ca = math.cos(alt)
    return (ca * math.cos(az), ca * math.sin(az), math.sin(alt))


def _radec_basis(ra0_deg: float, dec0_deg: float):
    """Orthonormal EQ tangent basis (u_right=-RA/West, u_up=+Dec/North, fwd) at (ra0, dec0)."""
    ra = math.radians(float(ra0_deg))
    dec = math.radians(float(dec0_deg))
    cd, sd = math.cos(dec), math.sin(dec)
    cr, sr = math.cos(ra), math.sin(ra)
    fwd = (cd * cr, cd * sr, sd)
    u_up = (-sd * cr, -sd * sr, cd)
    u_right = (sr, -cr, 0.0)
    return u_right, u_up, fwd


def _radec_unit(ra_deg: float, dec_deg: float):
    ra = math.radians(float(ra_deg))
    dec = math.radians(float(dec_deg))
    cd = math.cos(dec)
    return (cd * math.cos(ra), cd * math.sin(ra), math.sin(dec))


def _project_vec_deg(vec, basis):
    """Gnomonic projection of unit vector onto basis in degrees (x_right, y_up), or None if behind."""
    u_right, u_up, fwd = basis
    denom = vec[0] * fwd[0] + vec[1] * fwd[1] + vec[2] * fwd[2]
    if denom <= 0.12:
        return None
    x = vec[0] * u_right[0] + vec[1] * u_right[1] + vec[2] * u_right[2]
    y = vec[0] * u_up[0] + vec[1] * u_up[1] + vec[2] * u_up[2]
    return (math.degrees(x / denom), math.degrees(y / denom))


def _project_radec_to_view_pt(ra_deg: float, dec_deg: float, lat_deg: float, lst_deg: float, basis, horizon_up: bool):
    if horizon_up:
        alt, az = sp.ra_dec_to_alt_az(ra_deg, dec_deg, lat_deg, lst_deg)
        return _project_vec_deg(_altaz_unit(az, alt), basis)
    return _project_vec_deg(_radec_unit(ra_deg, dec_deg), basis)


# ---------------------------------------------------------------------------
# Polar All-Sky Dome Widget
# ---------------------------------------------------------------------------

class SkyDomeWidget(QWidget):
    targetSelected = Signal(str)
    framingInsetClicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(360, 360)
        self.setMouseTracking(True)

        self.targets = []
        self.visible_ids = set()
        self.horizon_profile = sp.default_flat_horizon(15.0)
        self.min_alt_deg = 20.0
        self.night_info = None
        self.lat_deg = 40.0
        self.lon_deg = -75.0
        self.preview_utc = None
        self.selected_id = None
        self.optics_rig = None
        self.show_fov = True
        self.pa_deg = 0.0
        self.sky_cutout = None
        self._screen_pts = []  # list of (QPointF, target_dict)
        self._pip_rect = QRectF()

    def set_scene(
        self,
        targets,
        visible_ids,
        horizon_profile,
        min_alt_deg,
        night_info,
        lat_deg,
        lon_deg,
        preview_utc,
        selected_id=None,
        optics_rig=None,
        show_fov=True,
        pa_deg=0.0,
        sky_cutout=None,
    ):
        self.targets = targets or []
        self.visible_ids = set(visible_ids or [])
        self.horizon_profile = horizon_profile if len(horizon_profile or []) == 360 else sp.default_flat_horizon(15.0)
        self.min_alt_deg = float(min_alt_deg)
        self.night_info = night_info
        self.lat_deg = float(lat_deg)
        self.lon_deg = float(lon_deg)
        self.preview_utc = preview_utc
        self.selected_id = selected_id
        self.optics_rig = optics_rig
        self.show_fov = bool(show_fov)
        self.pa_deg = float(pa_deg or 0.0)
        self.sky_cutout = sky_cutout
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#06080f"))
        self._pip_rect = QRectF()

        pad = 30.0
        size = max(120.0, min(w, h) - 2.0 * pad)
        radius = size / 2.0
        cx, cy = w / 2.0, h / 2.0

        # Sky dome background gradient circle
        p.setPen(QPen(QColor("#1e293b"), 1.5))
        p.setBrush(QBrush(QColor("#0b1222")))
        p.drawEllipse(QPointF(cx, cy), radius, radius)

        # Altitude grid circles (30, 60) + Min Alt floor
        for alt_ring, lbl in ((30.0, "30°"), (60.0, "60°")):
            rr = radius * ((90.0 - alt_ring) / 90.0)
            p.setPen(QPen(QColor(148, 163, 184, 48), 1, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), rr, rr)
            p.setPen(QColor("#64748b"))
            p.setFont(QFont("Segoe UI", 8))
            p.drawText(QPointF(cx + 4, cy - rr + 11), lbl)

        if 0.0 < self.min_alt_deg < 85.0:
            r_min = radius * ((90.0 - self.min_alt_deg) / 90.0)
            p.setPen(QPen(QColor(34, 211, 238, 110), 1, Qt.DashLine))
            p.drawEllipse(QPointF(cx, cy), r_min, r_min)

        # Cardinal crosshairs
        p.setPen(QPen(QColor(148, 163, 184, 38), 1))
        p.drawLine(QPointF(cx, cy - radius), QPointF(cx, cy + radius))
        p.drawLine(QPointF(cx - radius, cy), QPointF(cx + radius, cy))

        # Horizon obstruction ring silhouette (between outer r=R horizon and horizon_profile[az])
        outer_path = QPainterPath()
        outer_path.addEllipse(QPointF(cx, cy), radius, radius)
        clear_sky_poly = QPolygonF()
        for az in range(360):
            clear_sky_poly.append(_az_alt_to_xy(cx, cy, radius, az, self.horizon_profile[az]))
        clear_path = QPainterPath()
        clear_path.addPolygon(clear_sky_poly)
        clear_path.closeSubpath()
        blocked_path = outer_path.subtracted(clear_path)

        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(127, 29, 29, 105)))
        p.drawPath(blocked_path)

        # Draw obstruction rim line
        p.setPen(QPen(QColor(245, 158, 11, 185), 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(clear_sky_poly)

        # Cardinal labels outside rim
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        for label, az, dx, dy in (
            ("N", 0, -5, -8),
            ("E", 90, -16, 4),
            ("S", 180, -4, 15),
            ("W", 270, 7, 4),
        ):
            pt = _az_alt_to_xy(cx, cy, radius, az, 0.0)
            p.setPen(QColor("#22d3ee") if label == "N" else QColor("#94a3b8"))
            p.drawText(QPointF(pt.x() + dx, pt.y() + dy), label)

        # Current LST at preview timestamp
        cur_utc = self.preview_utc or (self.night_info["dusk_utc"] if self.night_info else datetime.utcnow())
        jd_cur = sp.julian_date(cur_utc)
        lst_cur = sp.lst_deg(jd_cur, self.lon_deg)

        # Plot Moon position + 30 deg avoidance halo if above horizon
        moon = sp.moon_ephemeris(jd_cur, self.lat_deg, self.lon_deg)
        if moon.get("alt_deg", -10) > 0:
            mpt = _az_alt_to_xy(cx, cy, radius, moon["az_deg"], moon["alt_deg"])
            halo_r = radius * (25.0 / 90.0)
            p.setPen(QPen(QColor(250, 204, 21, 55), 1, Qt.DashLine))
            p.setBrush(QBrush(QColor(250, 204, 21, 16)))
            p.drawEllipse(mpt, halo_r, halo_r)
            p.setPen(QPen(QColor("#fef08a"), 1.5))
            p.setBrush(QBrush(QColor("#fde047")))
            p.drawEllipse(mpt, 5.5, 5.5)
            p.setFont(QFont("Segoe UI", 8, QFont.Bold))
            p.drawText(QPointF(mpt.x() + 8, mpt.y() + 4), f"Moon ({moon['illumination_pct']}%)")

        # Draw selected target's full night path arc first (under dots)
        sel_obj = next((t for t in self.targets if t["id"] == self.selected_id), None)
        if sel_obj and sel_obj.get("chart_alts"):
            alts = sel_obj["chart_alts"]
            azs = sel_obj["chart_azs"]
            horz = sel_obj["chart_horz"]
            for i in range(len(alts) - 1):
                if alts[i] < 0 and alts[i + 1] < 0:
                    continue
                p1 = _az_alt_to_xy(cx, cy, radius, azs[i], max(0.0, alts[i]))
                p2 = _az_alt_to_xy(cx, cy, radius, azs[i + 1], max(0.0, alts[i + 1]))
                is_clear = (alts[i] >= max(self.min_alt_deg, horz[i])) and (alts[i + 1] >= max(self.min_alt_deg, horz[i + 1]))
                if is_clear:
                    p.setPen(QPen(QColor("#2dd4bf"), 2.2, Qt.SolidLine))
                else:
                    p.setPen(QPen(QColor(248, 113, 113, 160), 1.4, Qt.DashLine))
                p.drawLine(p1, p2)

        # Plot Polar (EQ) Camera Framing Box directly on the All-Sky Dome for selected target
        sel_alt = None
        sel_az = None
        if sel_obj:
            sel_alt, sel_az = sp.ra_dec_to_alt_az(sel_obj["ra_deg"], sel_obj["dec_deg"], self.lat_deg, lst_cur)
        metrics = sp.compute_fov_metrics(self.optics_rig) if (self.show_fov and self.optics_rig) else None
        eq_box = None
        if metrics and sel_obj:
            eq_box = sp.eq_framing_box_radec(
                sel_obj["ra_deg"],
                sel_obj["dec_deg"],
                metrics["fov_w_deg"],
                metrics["fov_h_deg"],
                pa_deg=self.pa_deg,
                steps_per_edge=6,
            )
            if sel_alt >= -2.0:
                dome_poly = QPolygonF()
                for c_ra, c_dec in eq_box["poly"]:
                    c_alt, c_az = sp.ra_dec_to_alt_az(c_ra, c_dec, self.lat_deg, lst_cur)
                    dome_poly.append(_az_alt_to_xy(cx, cy, radius, c_az, max(-4.0, c_alt)))
                p.setPen(QPen(QColor("#22d3ee"), 1.8))
                p.setBrush(QBrush(QColor(34, 211, 238, 48)))
                p.drawPolygon(dome_poly)
                # North tick on the sky-dome FOV polygon
                n_alt, n_az = sp.ra_dec_to_alt_az(eq_box["north_mid"][0], eq_box["north_mid"][1], self.lat_deg, lst_cur)
                sel_xy = _az_alt_to_xy(cx, cy, radius, sel_az, max(-4.0, sel_alt))
                n_xy = _az_alt_to_xy(cx, cy, radius, n_az, max(-4.0, n_alt))
                vx = n_xy.x() - sel_xy.x()
                vy = n_xy.y() - sel_xy.y()
                vlen = math.hypot(vx, vy)
                if vlen > 0.5:
                    p.setPen(QPen(QColor("#22d3ee"), 1.4))
                    p.drawLine(n_xy, QPointF(n_xy.x() + (vx / vlen) * 6.0, n_xy.y() + (vy / vlen) * 6.0))

        # Plot target markers at preview timestamp
        self._screen_pts = []
        for t in self.targets:
            tid = t["id"]
            if self.visible_ids and tid not in self.visible_ids and tid != self.selected_id:
                continue
            alt, az = sp.ra_dec_to_alt_az(t["ra_deg"], t["dec_deg"], self.lat_deg, lst_cur)
            if alt < 0.0 and tid != self.selected_id:
                continue
            pt = _az_alt_to_xy(cx, cy, radius, az, max(0.0, alt))
            h_floor = max(self.min_alt_deg, self.horizon_profile[int(round(az)) % 360])
            unobstructed_now = alt >= h_floor

            base_col = CATEGORY_COLORS.get(t["capture_category"], QColor("#cbd5e1"))
            if not unobstructed_now:
                draw_col = QColor(base_col.red(), base_col.green(), base_col.blue(), 80)
                dot_r = 3.2
            else:
                draw_col = base_col
                dot_r = 4.6 if not t["is_star"] else 3.4

            is_sel = (tid == self.selected_id)
            if is_sel:
                p.setPen(QPen(QColor("#ffffff"), 2.0))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(pt, 9.0, 9.0)
                dot_r = 6.0

            p.setPen(QPen(QColor("#020617"), 1.0))
            p.setBrush(QBrush(draw_col))
            p.drawEllipse(pt, dot_r, dot_r)

            if is_sel or (unobstructed_now and t["clear_minutes"] >= 120 and not t["is_star"] and len(self.visible_ids) <= 45):
                p.setPen(QColor("#f8fafc") if is_sel else QColor("#cbd5e1"))
                p.setFont(QFont("Segoe UI", 8, QFont.Bold if is_sel else QFont.Normal))
                short_name = t["catalogs"][0] if (t.get("catalogs") and not is_sel) else t["name"]
                p.drawText(QPointF(pt.x() + 7, pt.y() + 3), short_name[:22])

            self._screen_pts.append((pt, t, alt, az, unobstructed_now))

        # Picture-in-Picture Zoomed Polar (EQ) Framing Inset in bottom-right corner
        if metrics and eq_box and sel_obj and w >= 280 and h >= 280:
            pip_size = 118.0
            pip_x = w - pip_size - 10.0
            pip_y = h - pip_size - 10.0
            self._pip_rect = QRectF(pip_x, pip_y, pip_size, pip_size)

            p.save()
            p.setPen(QPen(QColor(34, 211, 238, 120), 1.2))
            p.setBrush(QBrush(QColor(8, 14, 30, 236)))
            p.drawRoundedRect(self._pip_rect, 8, 8)
            p.setClipRect(self._pip_rect.adjusted(1, 1, -1, -1))

            pcx = pip_x + pip_size * 0.5
            pcy = pip_y + pip_size * 0.48
            span_deg = max(metrics["fov_w_deg"], metrics["fov_h_deg"], float(sel_obj.get("radius_deg") or 0.5) * 2.4, 1.4) * 1.45
            px_per_deg = (pip_size * 0.72) / span_deg

            basis = _altaz_basis(sel_az, sel_alt)

            # Render Gaia DR3 / Sky Survey cutout inside the PiP inset if loaded for this target
            if self.sky_cutout and self.sky_cutout.get("pixmap") and not self.sky_cutout["pixmap"].isNull():
                c_sep = sp.angular_sep_deg(sel_obj["ra_deg"], sel_obj["dec_deg"], self.sky_cutout["ra_deg"], self.sky_cutout["dec_deg"])
                if c_sep < 0.05:
                    n_ref = _project_radec_to_view_pt(sel_obj["ra_deg"], min(89.5, sel_obj["dec_deg"] + 0.15), self.lat_deg, lst_cur, basis, True)
                    if n_ref:
                        rot_deg = math.degrees(math.atan2(n_ref[0], n_ref[1]))
                        img_px = float(self.sky_cutout["fov_deg"]) * px_per_deg
                        p.save()
                        p.translate(pcx, pcy)
                        p.rotate(rot_deg)
                        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                        p.drawPixmap(QRectF(-img_px * 0.5, -img_px * 0.5, img_px, img_px), self.sky_cutout["pixmap"], QRectF(self.sky_cutout["pixmap"].rect()))
                        p.restore()
                        p.fillRect(self._pip_rect, QColor(4, 7, 17, 60))

            # Object angular disk in PiP
            obj_rad_deg = float(sel_obj.get("radius_deg") or 0.35)
            obj_r_px = max(4.0, obj_rad_deg * px_per_deg)
            t_col = CATEGORY_COLORS.get(sel_obj.get("capture_category"), QColor("#2dd4bf"))
            p.setPen(QPen(QColor(t_col.red(), t_col.green(), t_col.blue(), 190), 1.0, Qt.DashLine))
            p.setBrush(QBrush(QColor(t_col.red(), t_col.green(), t_col.blue(), 52)))
            p.drawEllipse(QPointF(pcx, pcy), obj_r_px, obj_r_px)

            # Nearby targets in PiP patch
            for t in self.targets:
                if t["id"] == sel_obj["id"]:
                    continue
                vpt = _project_radec_to_view_pt(t["ra_deg"], t["dec_deg"], self.lat_deg, lst_cur, basis, True)
                if not vpt:
                    continue
                if abs(vpt[0]) <= span_deg * 0.8 and abs(vpt[1]) <= span_deg * 0.8:
                    sx = pcx + vpt[0] * px_per_deg
                    sy = pcy - vpt[1] * px_per_deg
                    p.setPen(Qt.NoPen)
                    p.setBrush(QBrush(QColor(203, 213, 225, 165)))
                    p.drawEllipse(QPointF(sx, sy), 2.2, 2.2)

            # EQ framing rectangle tilted cleanly by parallactic angle
            pip_poly = QPolygonF()
            for c_ra, c_dec in eq_box["corners"]:
                vpt = _project_radec_to_view_pt(c_ra, c_dec, self.lat_deg, lst_cur, basis, True)
                if vpt:
                    pip_poly.append(QPointF(pcx + vpt[0] * px_per_deg, pcy - vpt[1] * px_per_deg))
            if pip_poly.size() == 4:
                p.setPen(QPen(QColor("#22d3ee"), 1.6))
                p.setBrush(QBrush(QColor(34, 211, 238, 36)))
                p.drawPolygon(pip_poly)

            # North indicator dot + N label on North edge midpoint
            npt = _project_radec_to_view_pt(eq_box["north_mid"][0], eq_box["north_mid"][1], self.lat_deg, lst_cur, basis, True)
            if npt:
                nx = pcx + npt[0] * px_per_deg
                ny = pcy - npt[1] * px_per_deg
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(QColor("#22d3ee")))
                p.drawEllipse(QPointF(nx, ny), 2.6, 2.6)
                p.setPen(QColor("#67e8f9"))
                p.setFont(QFont("Segoe UI", 7, QFont.Bold))
                p.drawText(QPointF(nx + 4, ny + 3), "N")

            # PiP header + footer
            p.setPen(QColor("#22d3ee"))
            p.setFont(QFont("Segoe UI", 7, QFont.Bold))
            p.drawText(QRectF(pip_x + 5, pip_y + 3, pip_size - 10, 14), Qt.AlignLeft | Qt.AlignVCenter, "EQ FRAMING")
            p.setPen(QColor("#94a3b8"))
            p.setFont(QFont("Segoe UI", 7))
            p.drawText(QRectF(pip_x + 4, pip_y + pip_size - 16, pip_size - 8, 14), Qt.AlignCenter, metrics["fov_deg_label"])
            p.restore()

    def _hit_test(self, pos: QPointF):
        best = None
        best_d = 14.0
        for pt, t, alt, az, clr in self._screen_pts:
            d = math.hypot(pt.x() - pos.x(), pt.y() - pos.y())
            if d < best_d:
                best_d = d
                best = (t, alt, az, clr)
        return best

    def mouseMoveEvent(self, event):
        pos = event.position()
        if not self._pip_rect.isNull() and self._pip_rect.contains(pos):
            self.setCursor(Qt.PointingHandCursor)
            QToolTip.showText(
                event.globalPosition().toPoint(),
                "Polar (EQ) Framing Preview — Click to open zoomed EQ Framing View",
                self,
            )
            super().mouseMoveEvent(event)
            return

        self.setCursor(Qt.ArrowCursor)
        hit = self._hit_test(pos)
        if hit:
            t, alt, az, clr = hit
            state = "Clear" if clr else "Blocked / Below Floor"
            cat_lbl = CATEGORY_LABELS.get(t["capture_category"], "")
            QToolTip.showText(
                event.globalPosition().toPoint(),
                f"{t['name']} ({t['type']})\nAlt: {alt:.1f}°  Az: {az:.0f}°  [{state}]\n"
                f"Best Window: {t['best_window_str']} ({t['clear_minutes']}m)\n{cat_lbl}",
                self,
            )
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position()
            if not self._pip_rect.isNull() and self._pip_rect.contains(pos):
                self.framingInsetClicked.emit()
                return
            hit = self._hit_test(pos)
            if hit:
                self.targetSelected.emit(hit[0]["id"])
        super().mousePressEvent(event)


# ---------------------------------------------------------------------------
# Zoomed Polar (EQ) Framing View Widget
# ---------------------------------------------------------------------------

class SkyFramingWidget(QWidget):
    targetSelected = Signal(str)
    viewportSpanChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(360, 360)
        self.setMouseTracking(True)

        self.targets = []
        self.visible_ids = set()
        self.horizon_profile = sp.default_flat_horizon(15.0)
        self.min_alt_deg = 20.0
        self.night_info = None
        self.lat_deg = 40.0
        self.lon_deg = -75.0
        self.preview_utc = None
        self.selected_id = None
        self.optics_rig = dict(sp.SMART_RIG_PRESETS[0])
        self.show_fov = True
        self.pa_deg = 0.0
        self.horizon_up = True  # True: sky Alt/Az (EQ box tilts by parallactic angle); False: Celestial North-Up
        self.zoom_span_deg = None  # None -> auto fit
        self.sky_cutout = None
        self.cutout_loading = False
        self.survey_id = "dss2_color"
        self._screen_pts = []

        self._zoom_debounce = QTimer(self)
        self._zoom_debounce.setSingleShot(True)
        self._zoom_debounce.setInterval(260)
        self._zoom_debounce.timeout.connect(lambda: self.viewportSpanChanged.emit(self.current_span_deg()))

    def set_scene(
        self,
        targets,
        visible_ids,
        horizon_profile,
        min_alt_deg,
        night_info,
        lat_deg,
        lon_deg,
        preview_utc,
        selected_id=None,
        optics_rig=None,
        show_fov=True,
        pa_deg=0.0,
        sky_cutout=None,
        cutout_loading=False,
        survey_id="dss2_color",
    ):
        self.targets = targets or []
        self.visible_ids = set(visible_ids or [])
        self.horizon_profile = horizon_profile if len(horizon_profile or []) == 360 else sp.default_flat_horizon(15.0)
        self.min_alt_deg = float(min_alt_deg)
        self.night_info = night_info
        self.lat_deg = float(lat_deg)
        self.lon_deg = float(lon_deg)
        self.preview_utc = preview_utc
        self.selected_id = selected_id
        self.optics_rig = optics_rig or dict(sp.SMART_RIG_PRESETS[0])
        self.show_fov = bool(show_fov)
        self.pa_deg = float(pa_deg or 0.0)
        self.sky_cutout = sky_cutout
        self.cutout_loading = bool(cutout_loading)
        self.survey_id = str(survey_id or "dss2_color")
        self.update()

    def set_sky_cutout(self, sky_cutout, loading: bool = False, survey_id: str = None):
        self.sky_cutout = sky_cutout
        self.cutout_loading = bool(loading)
        if survey_id is not None:
            self.survey_id = str(survey_id)
        self.update()

    def set_horizon_up(self, horizon_up: bool):
        self.horizon_up = bool(horizon_up)
        self.update()

    def reset_zoom(self):
        self.zoom_span_deg = None
        self.update()

    def current_span_deg(self) -> float:
        return self._effective_span_deg()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            return
        cur = self._effective_span_deg()
        factor = 0.84 if delta > 0 else 1.19
        self.zoom_span_deg = max(0.35, min(35.0, cur * factor))
        self.update()
        self._zoom_debounce.start()

    def _effective_span_deg(self) -> float:
        if self.zoom_span_deg is not None:
            return float(self.zoom_span_deg)
        sel_obj = next((t for t in self.targets if t["id"] == self.selected_id), None)
        metrics = sp.compute_fov_metrics(self.optics_rig)
        obj_diam = (float(sel_obj.get("radius_deg") or 0.5) * 2.0) if sel_obj else 1.0
        base = max(metrics["fov_w_deg"], metrics["fov_h_deg"], obj_diam * 1.15, 0.9)
        return max(0.6, min(30.0, base * 1.65))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#050914"))
        self._screen_pts = []

        sel_obj = next((t for t in self.targets if t["id"] == self.selected_id), None)
        if not sel_obj:
            p.setPen(QColor("#94a3b8"))
            p.setFont(QFont("Segoe UI", 10))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "Select a target to view Polar (EQ) FOV framing")
            return

        cur_utc = self.preview_utc or (self.night_info["dusk_utc"] if self.night_info else datetime.utcnow())
        jd_cur = sp.julian_date(cur_utc)
        lst_cur = sp.lst_deg(jd_cur, self.lon_deg)

        ra0 = float(sel_obj["ra_deg"])
        dec0 = float(sel_obj["dec_deg"])
        sel_alt, sel_az = sp.ra_dec_to_alt_az(ra0, dec0, self.lat_deg, lst_cur)
        q_deg = sp.parallactic_angle_deg(ra0, dec0, self.lat_deg, lst_cur)

        basis = _altaz_basis(sel_az, sel_alt) if self.horizon_up else _radec_basis(ra0, dec0)
        span_deg = self._effective_span_deg()
        min_dim = max(140.0, float(min(w, h)) - 44.0)
        px_per_deg = min_dim / span_deg
        cx, cy = w * 0.5, h * 0.52

        def _sky_to_px(ra_d: float, dec_d: float):
            pt = _project_radec_to_view_pt(ra_d, dec_d, self.lat_deg, lst_cur, basis, self.horizon_up)
            if not pt:
                return None
            return QPointF(cx + pt[0] * px_per_deg, cy - pt[1] * px_per_deg)

        # Circular dark field subtle vignette + Gaia DR3 / Sky Survey Cutout Imagery
        grad = QRadialGradient(QPointF(cx, cy), max(w, h) * 0.65)
        grad.setColorAt(0.0, QColor("#0c162d"))
        grad.setColorAt(1.0, QColor("#040711"))
        p.fillRect(0, 0, w, h, QBrush(grad))

        metrics = sp.compute_fov_metrics(self.optics_rig)
        eq_box = sp.eq_framing_box_radec(
            ra0,
            dec0,
            metrics["fov_w_deg"],
            metrics["fov_h_deg"],
            pa_deg=self.pa_deg,
            steps_per_edge=8,
        )
        box_poly = QPolygonF()
        for c_ra, c_dec in eq_box["poly"]:
            qpt = _sky_to_px(c_ra, c_dec)
            if qpt:
                box_poly.append(qpt)

        has_sky_img = False
        if (
            self.survey_id != "off"
            and self.sky_cutout
            and self.sky_cutout.get("pixmap")
            and not self.sky_cutout["pixmap"].isNull()
            and sp.angular_sep_deg(ra0, dec0, self.sky_cutout["ra_deg"], self.sky_cutout["dec_deg"]) < 0.05
        ):
            n_img_ref = _sky_to_px(ra0, min(89.5, dec0 + 0.15))
            if n_img_ref:
                rot_deg = math.degrees(math.atan2(n_img_ref.x() - cx, -(n_img_ref.y() - cy)))
                img_px = float(self.sky_cutout["fov_deg"]) * px_per_deg
                p.save()
                p.translate(cx, cy)
                p.rotate(rot_deg)
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                p.drawPixmap(
                    QRectF(-img_px * 0.5, -img_px * 0.5, img_px, img_px),
                    self.sky_cutout["pixmap"],
                    QRectF(self.sky_cutout["pixmap"].rect()),
                )
                p.restore()
                has_sky_img = True
                # Dim everything outside the active Polar (EQ) sensor framing box so the framed region pops
                if self.show_fov and box_poly.size() >= 4:
                    outer_path = QPainterPath()
                    outer_path.addRect(QRectF(0, 0, w, h))
                    box_path = QPainterPath()
                    box_path.addPolygon(box_poly)
                    box_path.closeSubpath()
                    outside_path = outer_path.subtracted(box_path)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QBrush(QColor(4, 7, 17, 130)))
                    p.drawPath(outside_path)

        # Faint Equatorial (RA/Dec) Grid centered around target so Polar (EQ) alignment is unmistakably clear
        grid_step = 0.25 if span_deg <= 1.8 else (0.5 if span_deg <= 4.0 else (1.0 if span_deg <= 9.0 else 2.5))
        ra_scale = max(0.15, math.cos(math.radians(dec0)))
        ra_step = grid_step / ra_scale
        ra_base = round(ra0 / ra_step) * ra_step
        dec_base = round(dec0 / grid_step) * grid_step
        half_grid_dec = span_deg * 0.95
        half_grid_ra = (span_deg * 0.95) / ra_scale

        p.setPen(QPen(QColor(56, 189, 248, 34), 1.0, Qt.DotLine))
        for k in range(-6, 7):
            dec_val = dec_base + k * grid_step
            if abs(dec_val) > 89.5:
                continue
            path = QPainterPath()
            started = False
            for s in range(-10, 11):
                ra_val = (ra0 + (s / 10.0) * half_grid_ra) % 360.0
                qpt = _sky_to_px(ra_val, dec_val)
                if not qpt:
                    continue
                if not started:
                    path.moveTo(qpt)
                    started = True
                else:
                    path.lineTo(qpt)
            if started:
                p.drawPath(path)

            ra_val = (ra_base + k * ra_step) % 360.0
            path2 = QPainterPath()
            started2 = False
            for s in range(-10, 11):
                d_val = dec0 + (s / 10.0) * half_grid_dec
                if abs(d_val) > 89.5:
                    continue
                qpt = _sky_to_px(ra_val, d_val)
                if not qpt:
                    continue
                if not started2:
                    path2.moveTo(qpt)
                    started2 = True
                else:
                    path2.lineTo(qpt)
            if started2:
                p.drawPath(path2)

        # In Sky Horizon-Up view, draw local horizon obstruction curve if it enters the field
        if self.horizon_up:
            horz_poly = QPolygonF()
            az_half = min(60.0, span_deg * 1.15 / max(0.2, math.cos(math.radians(max(0.0, min(80.0, sel_alt))))))
            for i in range(-18, 19):
                az_sample = (sel_az + (i / 18.0) * az_half) % 360.0
                alt_sample = max(float(self.horizon_profile[int(round(az_sample)) % 360]), self.min_alt_deg)
                vpt = _project_vec_deg(_altaz_unit(az_sample, alt_sample), basis)
                if vpt:
                    horz_poly.append(QPointF(cx + vpt[0] * px_per_deg, cy - vpt[1] * px_per_deg))
            if horz_poly.size() >= 2:
                blocked_poly = QPolygonF(horz_poly)
                blocked_poly.append(QPointF(horz_poly[-1].x(), float(h + 40)))
                blocked_poly.append(QPointF(horz_poly[0].x(), float(h + 40)))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(QColor(127, 29, 29, 85)))
                p.drawPolygon(blocked_poly)
                p.setPen(QPen(QColor(245, 158, 11, 180), 1.6, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawPolyline(horz_poly)

        # Draw all targets inside or near the viewport at true angular radius
        for t in self.targets:
            tid = t["id"]
            pt_deg = _project_radec_to_view_pt(t["ra_deg"], t["dec_deg"], self.lat_deg, lst_cur, basis, self.horizon_up)
            if not pt_deg:
                continue
            if abs(pt_deg[0]) > span_deg * 1.15 and abs(pt_deg[1]) > span_deg * 1.15:
                continue
            s_pt = QPointF(cx + pt_deg[0] * px_per_deg, cy - pt_deg[1] * px_per_deg)
            is_sel = (tid == self.selected_id)
            t_col = CATEGORY_COLORS.get(t.get("capture_category"), QColor("#cbd5e1"))
            r_deg = float(t.get("radius_deg") or (0.08 if t.get("is_star") else 0.4))
            r_px = max(3.5, r_deg * px_per_deg)

            if not t.get("is_star"):
                fill_alpha = (16 if has_sky_img else 64) if is_sel else (8 if has_sky_img else 30)
                border_alpha = 210 if is_sel else 120
                p.setPen(QPen(QColor(t_col.red(), t_col.green(), t_col.blue(), border_alpha), 1.3 if is_sel else 1.0, Qt.DashLine))
                p.setBrush(QBrush(QColor(t_col.red(), t_col.green(), t_col.blue(), fill_alpha)))
                p.drawEllipse(s_pt, r_px, r_px)

            p.setPen(QPen(QColor("#020617"), 1.0))
            p.setBrush(QBrush(t_col))
            p.drawEllipse(s_pt, 4.5 if is_sel else 3.2, 4.5 if is_sel else 3.2)

            p.setPen(QColor("#f8fafc") if is_sel else QColor("#cbd5e1"))
            p.setFont(QFont("Segoe UI", 9 if is_sel else 8, QFont.Bold if is_sel else QFont.Normal))
            lbl = t["name"] if is_sel else ((t.get("catalogs") or [t["name"]])[0])
            p.drawText(QPointF(s_pt.x() + 7, s_pt.y() - 5), lbl[:28])

            self._screen_pts.append((s_pt, t))

        # Draw Polar (EQ) Oriented Camera Sensor Box
        if self.show_fov:
            if box_poly.size() >= 4:
                p.setPen(QPen(QColor("#22d3ee"), 2.1))
                p.setBrush(QBrush(QColor(34, 211, 238, 10 if has_sky_img else 22)))
                p.drawPolygon(box_poly)

            corner_px = [_sky_to_px(c[0], c[1]) for c in eq_box["corners"]]
            if all(c is not None for c in corner_px):
                ne, nw, sw, se = corner_px
                # Rule-of-thirds faint framing crosshair inside sensor box
                p.setPen(QPen(QColor(34, 211, 238, 42), 1.0, Qt.DotLine))
                for f1 in (1.0 / 3.0, 2.0 / 3.0):
                    p.drawLine(
                        QPointF(ne.x() + (nw.x() - ne.x()) * f1, ne.y() + (nw.y() - ne.y()) * f1),
                        QPointF(se.x() + (sw.x() - se.x()) * f1, se.y() + (sw.y() - se.y()) * f1),
                    )
                    p.drawLine(
                        QPointF(ne.x() + (se.x() - ne.x()) * f1, ne.y() + (se.y() - ne.y()) * f1),
                        QPointF(nw.x() + (sw.x() - nw.x()) * f1, nw.y() + (sw.y() - nw.y()) * f1),
                    )

                # Emphasize corners cleanly
                p.setPen(QPen(QColor("#67e8f9"), 2.6))
                for a, b, c_adj in ((ne, nw, se), (nw, ne, sw), (sw, nw, se), (se, sw, ne)):
                    for nb in (b, c_adj):
                        dx, dy = nb.x() - a.x(), nb.y() - a.y()
                        dlen = math.hypot(dx, dy)
                        if dlen > 1.0:
                            seg = min(14.0, dlen * 0.25)
                            p.drawLine(a, QPointF(a.x() + (dx / dlen) * seg, a.y() + (dy / dlen) * seg))

                # N and E orientation badges on sensor edges (offset outward from center)
                n_mid = _sky_to_px(*eq_box["north_mid"])
                e_mid = _sky_to_px(*eq_box["east_mid"])
                if n_mid:
                    nx, ny = n_mid.x() - cx, n_mid.y() - cy
                    nl = max(1.0, math.hypot(nx, ny))
                    tip = QPointF(n_mid.x() + (nx / nl) * 14.0, n_mid.y() + (ny / nl) * 14.0)
                    p.setPen(QPen(QColor("#22d3ee"), 1.6))
                    p.drawLine(n_mid, tip)
                    lbl_pt = QPointF(tip.x() + (nx / nl) * 6.0, tip.y() + (ny / nl) * 6.0)
                    p.setPen(QColor("#67e8f9"))
                    p.setFont(QFont("Segoe UI", 8, QFont.Bold))
                    p.drawText(
                        QRectF(lbl_pt.x() - 60, lbl_pt.y() - 9, 120, 18),
                        Qt.AlignCenter,
                        f"N ({metrics['fov_w_deg']:.2f}° / {metrics['fov_w_arcmin']:.0f}')",
                    )
                if e_mid:
                    ex, ey = e_mid.x() - cx, e_mid.y() - cy
                    el = max(1.0, math.hypot(ex, ey))
                    etip = QPointF(e_mid.x() + (ex / el) * 12.0, e_mid.y() + (ey / el) * 12.0)
                    p.setPen(QPen(QColor("#2dd4bf"), 1.4))
                    p.drawLine(e_mid, etip)
                    elbl_pt = QPointF(etip.x() + (ex / el) * 20.0, etip.y() + (ey / el) * 10.0)
                    p.setPen(QColor("#5eead4"))
                    p.setFont(QFont("Segoe UI", 8, QFont.Bold))
                    p.drawText(
                        QRectF(elbl_pt.x() - 48, elbl_pt.y() - 9, 96, 18),
                        Qt.AlignCenter,
                        f"E ({metrics['fov_h_deg']:.2f}°)",
                    )

        # Bottom-left Compass Rose (Celestial N/E + Local Zenith Z)
        rcx, rcy = 34.0, h - 34.0
        p.setPen(QPen(QColor(148, 163, 184, 80), 1.0))
        p.setBrush(QBrush(QColor(9, 14, 28, 210)))
        p.drawEllipse(QPointF(rcx, rcy), 22.0, 22.0)

        n_ref = _sky_to_px(ra0, min(89.5, dec0 + 0.5))
        e_ref = _sky_to_px((ra0 + 0.5 / max(0.2, math.cos(math.radians(dec0)))) % 360.0, dec0)
        for ref_pt, col, lbl in (
            (n_ref, QColor("#22d3ee"), "N"),
            (e_ref, QColor("#2dd4bf"), "E"),
        ):
            if ref_pt:
                vx, vy = ref_pt.x() - cx, ref_pt.y() - cy
                vl = math.hypot(vx, vy)
                if vl > 0.5:
                    ex_pt = QPointF(rcx + (vx / vl) * 17.0, rcy + (vy / vl) * 17.0)
                    p.setPen(QPen(col, 1.8))
                    p.drawLine(QPointF(rcx, rcy), ex_pt)
                    p.setFont(QFont("Segoe UI", 7, QFont.Bold))
                    p.drawText(QPointF(rcx + (vx / vl) * 23.0 - 4, rcy + (vy / vl) * 23.0 + 3), lbl)
        if self.horizon_up:
            p.setPen(QPen(QColor("#fbbf24"), 1.3, Qt.DashLine))
            p.drawLine(QPointF(rcx, rcy), QPointF(rcx, rcy - 17.0))
            p.setPen(QColor("#fbbf24"))
            p.setFont(QFont("Segoe UI", 7, QFont.Bold))
            p.drawText(QPointF(rcx - 3, rcy - 22), "Z")

        # Top HUD pill
        obj_diam_arcmin = float(sel_obj.get("radius_deg") or 0.5) * 2.0 * 60.0
        fit_w = (obj_diam_arcmin / max(1.0, metrics["fov_w_arcmin"])) * 100.0
        fit_h = (obj_diam_arcmin / max(1.0, metrics["fov_h_arcmin"])) * 100.0
        mode_tag = f"Sky Alt/Az (Parallactic {q_deg:+.1f}°)" if self.horizon_up else "Celestial North-Up"
        survey_tag = sp.get_survey_label(self.survey_id)
        if self.cutout_loading and self.survey_id != "off":
            img_tag = f"{survey_tag} (Loading...)"
        elif has_sky_img:
            img_tag = survey_tag
        elif self.survey_id == "off":
            img_tag = "Imagery Off"
        else:
            img_tag = f"{survey_tag} (Unavailable)"
        hud_line1 = f"{self.optics_rig['name']}  •  FOV: {metrics['fov_deg_label']} ({metrics['fov_arcmin_label']})  •  {metrics['scale_label']}  •  {img_tag}"
        hud_line2 = f"Polar (EQ) PA: {self.pa_deg:.0f}°  •  {mode_tag}  •  Target Ø ~{obj_diam_arcmin:.0f}' ({fit_w:.0f}%×{fit_h:.0f}% of frame)"

        p.setPen(QPen(QColor(148, 163, 184, 70), 1.0))
        p.setBrush(QBrush(QColor(8, 14, 30, 225)))
        hud_rect = QRectF(8.0, 8.0, max(180.0, w - 16.0), 38.0)
        p.drawRoundedRect(hud_rect, 7, 7)
        p.setPen(QColor("#e2e8f0"))
        p.setFont(QFont("Segoe UI", 8, QFont.Bold))
        p.drawText(QRectF(16.0, 10.0, w - 32.0, 17.0), Qt.AlignLeft | Qt.AlignVCenter, hud_line1)
        p.setPen(QColor("#94a3b8"))
        p.setFont(QFont("Segoe UI", 8))
        p.drawText(QRectF(16.0, 26.0, w - 32.0, 17.0), Qt.AlignLeft | Qt.AlignVCenter, hud_line2)

        # Bottom-right zoom hint
        p.setPen(QColor("#94a3b8") if has_sky_img else QColor("#64748b"))
        p.setFont(QFont("Segoe UI", 7))
        p.drawText(QRectF(w - 195.0, h - 20.0, 186.0, 15.0), Qt.AlignRight | Qt.AlignVCenter, f"Span: {span_deg:.1f}°  (Scroll to zoom)")

    def _hit_test(self, pos: QPointF):
        best = None
        best_d = 16.0
        for pt, t in self._screen_pts:
            d = math.hypot(pt.x() - pos.x(), pt.y() - pos.y())
            if d < best_d:
                best_d = d
                best = t
        return best

    def mouseMoveEvent(self, event):
        t = self._hit_test(event.position())
        if t:
            diam_min = float(t.get("radius_deg") or 0.5) * 120.0
            QToolTip.showText(
                event.globalPosition().toPoint(),
                f"{t['name']} ({t['type']})\nApprox. Ø {diam_min:.0f}'  •  RA {t['ra_deg']:.2f}°, Dec {t['dec_deg']:+.2f}°",
                self,
            )
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            t = self._hit_test(event.position())
            if t:
                self.targetSelected.emit(t["id"])
        super().mousePressEvent(event)


# ---------------------------------------------------------------------------
# Target Altitude vs Time & Horizon Obstruction Chart
# ---------------------------------------------------------------------------

class TargetAltitudeChartWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(175)
        self.setMaximumHeight(225)
        self.target = None
        self.night_info = None
        self.min_alt_deg = 20.0
        self.preview_utc = None

    def set_data(self, target, night_info, min_alt_deg: float, preview_utc=None):
        self.target = target
        self.night_info = night_info
        self.min_alt_deg = float(min_alt_deg)
        self.preview_utc = preview_utc
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#060913"))

        ml, mr, mt, mb = 38.0, 14.0, 16.0, 24.0
        pw = max(40.0, w - ml - mr)
        ph = max(40.0, h - mt - mb)
        rect = QRectF(ml, mt, pw, ph)

        p.setPen(QPen(QColor("#1e293b"), 1))
        p.setBrush(QBrush(QColor("#0a101d")))
        p.drawRect(rect)

        if not self.night_info or not self.night_info.get("chart_times_utc"):
            p.setPen(QColor("#64748b"))
            p.drawText(rect, Qt.AlignCenter, "Select a target to view its altitude & obstruction curve.")
            return

        times = self.night_info["chart_times_utc"]
        t0 = times[0]
        t_span = max(60.0, (times[-1] - t0).total_seconds())
        tz_delta = timedelta(hours=float(self.night_info.get("tz_offset_hours", 0.0)))

        def _tx(utc_dt):
            frac = (utc_dt - t0).total_seconds() / t_span
            return ml + max(0.0, min(1.0, frac)) * pw

        def _ty(alt_deg):
            frac = max(0.0, min(1.0, float(alt_deg) / 90.0))
            return mt + ph * (1.0 - frac)

        # Dark sky shading (dusk -> dawn)
        x_dusk = _tx(self.night_info["dusk_utc"])
        x_dawn = _tx(self.night_info["dawn_utc"])
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(15, 23, 42, 165)))
        p.drawRect(QRectF(x_dusk, mt, max(1.0, x_dawn - x_dusk), ph))

        # Horizontal altitude grid lines
        p.setFont(QFont("Segoe UI", 8))
        for alt_g in (0, 30, 60, 90):
            yy = _ty(alt_g)
            p.setPen(QPen(QColor(148, 163, 184, 38), 1, Qt.DotLine))
            p.drawLine(QPointF(ml, yy), QPointF(ml + pw, yy))
            p.setPen(QColor("#64748b"))
            p.drawText(QRectF(2, yy - 7, ml - 6, 14), Qt.AlignRight | Qt.AlignVCenter, f"{alt_g}°")

        # Min imaging altitude dashed line
        y_min = _ty(self.min_alt_deg)
        p.setPen(QPen(QColor(34, 211, 238, 120), 1, Qt.DashLine))
        p.drawLine(QPointF(ml, y_min), QPointF(ml + pw, y_min))

        if not self.target or not self.target.get("chart_alts"):
            p.setPen(QColor("#64748b"))
            p.drawText(rect, Qt.AlignCenter, "Click a target on the sky dome or table.")
            return

        alts = self.target["chart_alts"]
        horz = self.target["chart_horz"]
        n = min(len(times), len(alts))

        # Horizon obstruction shaded polygon along this target's azimuth track
        obs_poly = QPolygonF()
        obs_poly.append(QPointF(_tx(times[0]), _ty(0.0)))
        for i in range(n):
            obs_poly.append(QPointF(_tx(times[i]), _ty(max(0.0, horz[i]))))
        obs_poly.append(QPointF(_tx(times[n - 1]), _ty(0.0)))
        p.setPen(QPen(QColor(245, 158, 11, 160), 1.2))
        p.setBrush(QBrush(QColor(153, 27, 27, 110)))
        p.drawPolygon(obs_poly)

        # Target altitude curve (solid teal if unobstructed above floor, dashed coral otherwise)
        for i in range(n - 1):
            p1 = QPointF(_tx(times[i]), _ty(max(0.0, alts[i])))
            p2 = QPointF(_tx(times[i + 1]), _ty(max(0.0, alts[i + 1])))
            floor_i = max(self.min_alt_deg, horz[i])
            floor_n = max(self.min_alt_deg, horz[i + 1])
            in_dark = self.night_info["dusk_utc"] <= times[i] <= self.night_info["dawn_utc"]
            if alts[i] >= floor_i and alts[i + 1] >= floor_n and in_dark:
                p.setPen(QPen(QColor("#2dd4bf"), 2.4, Qt.SolidLine))
            elif alts[i] > 0 or alts[i + 1] > 0:
                p.setPen(QPen(QColor("#f87171"), 1.6, Qt.DashLine))
            else:
                continue
            p.drawLine(p1, p2)

        # Vertical time cursor
        if self.preview_utc:
            xc = _tx(self.preview_utc)
            p.setPen(QPen(QColor("#38bdf8"), 1.5))
            p.drawLine(QPointF(xc, mt), QPointF(xc, mt + ph))

        # Bottom time axis ticks
        p.setPen(QColor("#94a3b8"))
        p.setFont(QFont("Segoe UI", 8))
        tick_step = max(1, n // 6)
        for i in range(0, n, tick_step):
            xt = _tx(times[i])
            lbl = (times[i] + tz_delta).strftime("%H:%M")
            p.drawText(QRectF(xt - 18, mt + ph + 3, 36, 16), Qt.AlignCenter, lbl)

        p.setPen(QColor("#cbd5e1"))
        p.setFont(QFont("Segoe UI", 8, QFont.Bold))
        p.drawText(
            QRectF(ml + 6, mt + 2, pw - 12, 16),
            Qt.AlignLeft | Qt.AlignVCenter,
            f"{self.target['name']} — Best Clear: {self.target['best_window_str']} (Peak Clear {self.target['max_clear_alt_deg']}°)",
        )


# ---------------------------------------------------------------------------
# 360° Horizon Obstruction Mapper Dialog
# ---------------------------------------------------------------------------

class HorizonPhotoCanvas(QWidget):
    profileEdited = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(720, 340)
        self.setMouseTracking(True)

        self.pixmap = None
        self.raw_profile = sp.default_flat_horizon(15.0)
        self.projection = "equirectangular"
        self.horizon_y_frac = 0.50
        self.vfov_top_deg = 90.0
        self.north_offset_deg = 0.0
        self.paint_enabled = True
        self._dragging = False
        self._last_az = None
        self._last_alt = None

    def set_photo(self, photo_path: str):
        if photo_path and os.path.isfile(photo_path):
            pix = QPixmap(photo_path)
            self.pixmap = pix if not pix.isNull() else None
        else:
            self.pixmap = None
        self.update()

    def _canvas_rect(self) -> QRectF:
        m_l, m_r, m_t, m_b = 36.0, 14.0, 22.0, 24.0
        return QRectF(m_l, m_t, max(100.0, self.width() - m_l - m_r), max(100.0, self.height() - m_t - m_b))

    def _top_alt_limit(self) -> float:
        return 90.0 if self.projection == "equirectangular" else max(15.0, min(90.0, float(self.vfov_top_deg)))

    def _alt_to_y(self, rect: QRectF, alt_deg: float) -> float:
        horz_y = rect.top() + rect.height() * self.horizon_y_frac
        top_lim = self._top_alt_limit()
        frac = max(0.0, min(1.0, float(alt_deg) / top_lim))
        return horz_y - frac * (horz_y - rect.top())

    def _xy_to_az_alt(self, rect: QRectF, pos: QPointF):
        az = int(round(((pos.x() - rect.left()) / max(1.0, rect.width())) * 359.0))
        az = max(0, min(359, az))
        horz_y = rect.top() + rect.height() * self.horizon_y_frac
        span_y = max(10.0, horz_y - rect.top())
        top_lim = self._top_alt_limit()
        alt = ((horz_y - pos.y()) / span_y) * top_lim
        alt = max(0.0, min(88.0, round(alt, 1)))
        return az, alt

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(0, 0, self.width(), self.height(), QColor("#05070e"))
        rect = self._canvas_rect()

        if self.pixmap is not None and not self.pixmap.isNull():
            p.drawPixmap(rect.toRect(), self.pixmap)
        else:
            p.setPen(QPen(QColor("#1e293b"), 1))
            p.setBrush(QBrush(QColor("#0b1222")))
            p.drawRect(rect)

        # Horizontal altitude grid + true horizon line
        horz_y = rect.top() + rect.height() * self.horizon_y_frac
        p.setFont(QFont("Segoe UI", 8))
        for alt_g in (0, 15, 30, 45, 60, 75, 90):
            if alt_g > self._top_alt_limit() + 0.1:
                continue
            yy = self._alt_to_y(rect, alt_g)
            p.setPen(QPen(QColor(148, 163, 184, 90 if alt_g == 0 else 45), 1.2 if alt_g == 0 else 1.0, Qt.SolidLine if alt_g == 0 else Qt.DotLine))
            p.drawLine(QPointF(rect.left(), yy), QPointF(rect.right(), yy))
            p.setPen(QColor("#94a3b8"))
            p.drawText(QRectF(2, yy - 7, rect.left() - 6, 14), Qt.AlignRight | Qt.AlignVCenter, f"{alt_g}°")

        # Compass vertical lines aligned by north_offset_deg
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        for sky_az, label in ((0, "N"), (45, "NE"), (90, "E"), (135, "SE"), (180, "S"), (225, "SW"), (270, "W"), (315, "NW")):
            photo_az = (sky_az + self.north_offset_deg) % 360.0
            xx = rect.left() + (photo_az / 360.0) * rect.width()
            is_cardinal = len(label) == 1
            col = QColor("#22d3ee") if label == "N" else (QColor("#cbd5e1") if is_cardinal else QColor(148, 163, 184, 110))
            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 145 if is_cardinal else 70), 1.4 if label == "N" else 1.0, Qt.DashLine))
            p.drawLine(QPointF(xx, rect.top()), QPointF(xx, rect.bottom()))
            p.setPen(col)
            p.drawText(QRectF(xx - 14, 2, 28, 18), Qt.AlignCenter, label)

        # Shaded obstruction mask below raw_profile[0..359]
        poly = QPolygonF()
        poly.append(QPointF(rect.left(), rect.bottom()))
        for az in range(360):
            xx = rect.left() + (az / 359.0) * rect.width()
            yy = self._alt_to_y(rect, self.raw_profile[az])
            poly.append(QPointF(xx, yy))
        poly.append(QPointF(rect.right(), rect.bottom()))

        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(220, 38, 38, 95)))
        p.drawPolygon(poly)

        # Bright amber curve across top of obstructions
        p.setPen(QPen(QColor("#f59e0b"), 2.2))
        for az in range(359):
            x1 = rect.left() + (az / 359.0) * rect.width()
            x2 = rect.left() + ((az + 1) / 359.0) * rect.width()
            y1 = self._alt_to_y(rect, self.raw_profile[az])
            y2 = self._alt_to_y(rect, self.raw_profile[az + 1])
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def _apply_paint(self, pos: QPointF):
        rect = self._canvas_rect()
        az, alt = self._xy_to_az_alt(rect, pos)
        if self._last_az is not None and abs(az - self._last_az) > 1 and abs(az - self._last_az) < 120:
            step = 1 if az > self._last_az else -1
            span = abs(az - self._last_az)
            for k in range(1, span + 1):
                ia = self._last_az + step * k
                frac = k / float(span)
                self.raw_profile[ia] = round(self._last_alt + (alt - self._last_alt) * frac, 1)
        else:
            self.raw_profile[az] = alt
        self._last_az, self._last_alt = az, alt
        self.update()
        self.profileEdited.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.paint_enabled:
            self._dragging = True
            self._last_az = None
            self._apply_paint(event.position())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        rect = self._canvas_rect()
        if rect.contains(event.position()):
            az, alt = self._xy_to_az_alt(rect, event.position())
            sky_az = (az - self.north_offset_deg) % 360.0
            QToolTip.showText(
                event.globalPosition().toPoint(),
                f"Compass Az: {sky_az:.0f}°  |  Cursor Alt: {alt:.1f}°  |  Mapped Obstruction: {self.raw_profile[az]:.1f}°",
                self,
            )
        if self._dragging and self.paint_enabled:
            self._apply_paint(event.position())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._dragging = False
        self._last_az = None
        super().mouseReleaseEvent(event)


class Horizon360Dialog(QDialog):
    def __init__(self, planner_cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("360° Photo Sky Obstruction & Horizon Mapper")
        self.resize(1020, 680)
        self.cfg = dict(planner_cfg or {})
        self.photo_path = str(self.cfg.get("horizon_photo_path") or "")
        saved_north = float(self.cfg.get("horizon_north_offset_deg") or 0.0)

        # Reconstruct photo-space raw profile by shifting back if a saved profile exists
        sky_prof = list(self.cfg.get("horizon_profile") or sp.default_flat_horizon(15.0))
        if len(sky_prof) != 360:
            sky_prof = sp.default_flat_horizon(15.0)
        self._saved_sky_profile = sky_prof
        raw_prof = sp.shift_horizon_profile(sky_prof, -saved_north)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel("360° Photo Horizon & Obstruction Mapper")
        hdr.setStyleSheet("font-size: 16px; font-weight: 700; color: #2dd4bf;")
        sub = QLabel(
            "Load a 360° equirectangular photo or panorama taken from your telescope spot, "
            "align True North with the cyan N line, then Auto-Detect or paint directly over trees, roofs, and obstacles."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(hdr)
        lay.addWidget(sub)

        # Row 1: File & Projection controls
        r1 = QHBoxLayout()
        btn_load = QPushButton("Load 360° Photo...")
        btn_load.setProperty("variant", "primary")
        btn_load.clicked.connect(self._browse_photo)
        self.lbl_photo = QLabel(os.path.basename(self.photo_path) if self.photo_path else "No 360° photo loaded (sketch on grid)")
        self.lbl_photo.setStyleSheet("color: #cbd5e1; font-size: 12px;")

        r1.addWidget(btn_load)
        r1.addWidget(self.lbl_photo, 1)
        r1.addWidget(QLabel("Projection:"))
        self.cb_proj = QComboBox()
        self.cb_proj.addItem("Full 360° Sphere (2:1 Equirectangular)", "equirectangular")
        self.cb_proj.addItem("360° Horizon Panorama", "panorama")
        idx_p = self.cb_proj.findData(self.cfg.get("horizon_projection") or "equirectangular")
        if idx_p >= 0:
            self.cb_proj.setCurrentIndex(idx_p)
        self.cb_proj.currentIndexChanged.connect(self._sync_canvas_params)
        r1.addWidget(self.cb_proj)

        r1.addWidget(QLabel("Horizon Y%:"))
        self.sp_yfrac = QSpinBox()
        self.sp_yfrac.setRange(25, 90)
        self.sp_yfrac.setValue(int(round(float(self.cfg.get("horizon_y_frac") or 0.50) * 100)))
        self.sp_yfrac.valueChanged.connect(self._sync_canvas_params)
        r1.addWidget(self.sp_yfrac)

        r1.addWidget(QLabel("Top Alt°:"))
        self.sp_top_alt = QSpinBox()
        self.sp_top_alt.setRange(20, 90)
        self.sp_top_alt.setValue(int(round(float(self.cfg.get("horizon_vfov_top_deg") or 90.0))))
        self.sp_top_alt.valueChanged.connect(self._sync_canvas_params)
        r1.addWidget(self.sp_top_alt)
        lay.addLayout(r1)

        # Row 2: True North alignment + Auto-detect & Sensitivity + Paint mode
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("True North Offset:"))
        self.sl_north = QSlider(Qt.Horizontal)
        self.sl_north.setRange(0, 359)
        self.sl_north.setValue(int(round(saved_north)) % 360)
        self.sl_north.valueChanged.connect(self._sync_canvas_params)
        self.lbl_north = QLabel(f"{self.sl_north.value()}°")
        self.lbl_north.setFixedWidth(38)
        r2.addWidget(self.sl_north, 1)
        r2.addWidget(self.lbl_north)

        r2.addWidget(QLabel("Sensitivity:"))
        self.sl_sens = QSlider(Qt.Horizontal)
        self.sl_sens.setRange(10, 90)
        self.sl_sens.setValue(int(round(float(self.cfg.get("horizon_sensitivity") or 0.50) * 100)))
        self.sl_sens.setFixedWidth(120)
        r2.addWidget(self.sl_sens)

        self.btn_detect = QPushButton("Auto-Detect Obstructions")
        self.btn_detect.setProperty("variant", "accent")
        self.btn_detect.clicked.connect(self._run_auto_detect)
        r2.addWidget(self.btn_detect)

        self.chk_paint = QCheckBox("Paint / Draw Mode")
        self.chk_paint.setChecked(True)
        self.chk_paint.stateChanged.connect(self._sync_canvas_params)
        r2.addWidget(self.chk_paint)
        lay.addLayout(r2)

        # Canvas
        self.canvas = HorizonPhotoCanvas(self)
        self.canvas.raw_profile = raw_prof
        self.canvas.set_photo(self.photo_path)
        lay.addWidget(self.canvas, 1)
        self._sync_canvas_params()

        # Bottom row: HRZ Import/Export, Smooth, Reset Flat, Cancel/Save
        bot = QHBoxLayout()
        btn_imp = QPushButton("Import .hrz...")
        btn_imp.clicked.connect(self._import_hrz)
        btn_exp = QPushButton("Export .hrz...")
        btn_exp.clicked.connect(self._export_hrz)
        btn_smooth = QPushButton("Smooth")
        btn_smooth.clicked.connect(self._smooth_profile)
        btn_flat = QPushButton("Reset Flat (15°)")
        btn_flat.clicked.connect(self._reset_flat)

        bot.addWidget(btn_imp)
        bot.addWidget(btn_exp)
        bot.addWidget(btn_smooth)
        bot.addWidget(btn_flat)
        bot.addStretch(1)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Save && Apply Horizon")
        btn_save.setProperty("variant", "primary")
        btn_save.clicked.connect(self._save_and_accept)
        bot.addWidget(btn_cancel)
        bot.addWidget(btn_save)
        lay.addLayout(bot)

    def _sync_canvas_params(self):
        proj = self.cb_proj.currentData() or "equirectangular"
        self.sp_top_alt.setEnabled(proj == "panorama")
        if proj == "equirectangular":
            self.sp_top_alt.blockSignals(True)
            self.sp_top_alt.setValue(90)
            self.sp_top_alt.blockSignals(False)
        self.lbl_north.setText(f"{self.sl_north.value()}°")
        self.canvas.projection = proj
        self.canvas.horizon_y_frac = self.sp_yfrac.value() / 100.0
        self.canvas.vfov_top_deg = float(self.sp_top_alt.value())
        self.canvas.north_offset_deg = float(self.sl_north.value())
        self.canvas.paint_enabled = self.chk_paint.isChecked()
        self.canvas.update()

    def _browse_photo(self):
        start = os.path.dirname(self.photo_path) if self.photo_path and os.path.isdir(os.path.dirname(self.photo_path)) else os.path.expanduser("~")
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Select 360° Horizon Photo", start, "Images (*.jpg *.jpeg *.png *.webp *.tif *.tiff);;All Files (*.*)"
        )
        if not chosen:
            return
        self.photo_path = os.path.normpath(chosen)
        self.lbl_photo.setText(os.path.basename(self.photo_path))
        self.canvas.set_photo(self.photo_path)
        self._run_auto_detect()

    def _run_auto_detect(self):
        if not self.photo_path or not os.path.isfile(self.photo_path):
            QMessageBox.information(self, "No 360° Photo", "Please load a 360° photo first, or sketch obstructions directly on the grid.")
            return
        try:
            prof = sp.extract_horizon_from_360_photo(
                self.photo_path,
                projection=self.cb_proj.currentData() or "equirectangular",
                sensitivity=self.sl_sens.value() / 100.0,
                horizon_y_frac=self.sp_yfrac.value() / 100.0,
                vfov_top_deg=float(self.sp_top_alt.value()),
            )
            self.canvas.raw_profile = prof
            self.canvas.update()
        except Exception as e:
            QMessageBox.warning(self, "Auto-Detect Error", f"Could not analyze 360° photo:\n{e}")

    def _smooth_profile(self):
        import numpy as np
        arr = sp._circular_smooth(np.array(self.canvas.raw_profile, dtype=float), window=7)
        self.canvas.raw_profile = [round(float(max(0.0, min(88.0, v))), 1) for v in arr]
        self.canvas.update()

    def _reset_flat(self):
        self.canvas.raw_profile = sp.default_flat_horizon(15.0)
        self.canvas.update()

    def _import_hrz(self):
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Import Horizon File (.hrz)", os.path.expanduser("~"), "Horizon Files (*.hrz *.txt);;All Files (*.*)"
        )
        if not chosen:
            return
        try:
            sky_prof = sp.parse_hrz_file(chosen)
            self.canvas.raw_profile = sp.shift_horizon_profile(sky_prof, -float(self.sl_north.value()))
            self.canvas.update()
        except Exception as e:
            QMessageBox.warning(self, "Import Failed", str(e))

    def _export_hrz(self):
        dest, _ = QFileDialog.getSaveFileName(
            self, "Export Horizon File (.hrz)", os.path.join(os.path.expanduser("~"), "nebulocity_horizon.hrz"), "Horizon Files (*.hrz)"
        )
        if not dest:
            return
        try:
            sky_prof = sp.shift_horizon_profile(self.canvas.raw_profile, float(self.sl_north.value()))
            sp.export_hrz_file(sky_prof, dest)
            QMessageBox.information(self, "Export Complete", f"Saved horizon profile to:\n{dest}")
        except Exception as e:
            QMessageBox.warning(self, "Export Failed", str(e))

    def _save_and_accept(self):
        north = float(self.sl_north.value())
        self._saved_sky_profile = sp.shift_horizon_profile(self.canvas.raw_profile, north)
        self.accept()

    def result_config(self) -> dict:
        return {
            "horizon_profile": list(self._saved_sky_profile),
            "horizon_photo_path": self.photo_path,
            "horizon_projection": self.cb_proj.currentData() or "equirectangular",
            "horizon_north_offset_deg": float(self.sl_north.value()),
            "horizon_sensitivity": round(self.sl_sens.value() / 100.0, 2),
            "horizon_y_frac": round(self.sp_yfrac.value() / 100.0, 2),
            "horizon_vfov_top_deg": float(self.sp_top_alt.value()),
        }


# ---------------------------------------------------------------------------
# Observing Site Manager Dialog
# ---------------------------------------------------------------------------

class SiteManagerDialog(QDialog):
    """Modal dialog for viewing, adding, editing, duplicating, and deleting observing sites."""

    def __init__(self, planner_cfg: dict, pool, default_tz_offset: float = 0.0, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Manage Observing Sites")
        self.setModal(True)
        self.resize(740, 520)
        self._default_tz_offset = float(default_tz_offset)
        self._state = copy.deepcopy(
            sp.normalize_planner_settings(planner_cfg, default_tz_offset=self._default_tz_offset)
        )
        self.pool = pool
        self._workers = set()
        self._closed = False
        self._loading_fields = False
        self._build_ui()
        self._refresh_list(self._state.get("active_site_id"))

    def done(self, r):
        self._closed = True
        super().done(r)

    def closeEvent(self, event):
        self._closed = True
        super().closeEvent(event)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        desc = QLabel(
            "Add, edit, duplicate, or remove observing sites. Coordinates, timezone, and "
            "360° horizon profiles are stored per site."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #94a3b8; font-size: 12px;")
        root.addWidget(desc)

        main_row = QHBoxLayout()
        main_row.setSpacing(12)

        # Left column: Saved sites list + New/Dup/Del
        left_col = QVBoxLayout()
        left_col.setSpacing(8)
        left_w = QWidget()
        left_w.setFixedWidth(225)
        left_w.setStyleSheet("background: transparent;")
        left_w.setLayout(left_col)

        lbl_list = QLabel("Saved Sites")
        lbl_list.setStyleSheet("font-weight: 700; color: #e2e8f0;")
        left_col.addWidget(lbl_list)

        self.list_sites = QListWidget()
        self.list_sites.currentRowChanged.connect(self._on_row_selected)
        left_col.addWidget(self.list_sites, 1)

        btn_list_row = QHBoxLayout()
        btn_list_row.setSpacing(6)
        self.btn_add = QPushButton("+ New")
        self.btn_add.clicked.connect(self._add_site)
        self.btn_dup = QPushButton("Dup")
        self.btn_dup.clicked.connect(self._duplicate_site)
        self.btn_del = QPushButton("Del")
        self.btn_del.setProperty("variant", "danger")
        self.btn_del.clicked.connect(self._delete_site)
        btn_list_row.addWidget(self.btn_add)
        btn_list_row.addWidget(self.btn_dup)
        btn_list_row.addWidget(self.btn_del)
        left_col.addLayout(btn_list_row)
        main_row.addWidget(left_w)

        # Right column: Selected site editor
        right_box = QFrame()
        right_box.setObjectName("SectionBox")
        rl = QVBoxLayout(right_box)
        rl.setContentsMargins(14, 14, 14, 14)
        rl.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.in_name = QLineEdit()
        self.in_name.setPlaceholderText("Observing Site Name")
        self.in_name.textChanged.connect(self._on_field_edited)
        form.addRow("Site Name:", self.in_name)

        addr_row = QHBoxLayout()
        addr_row.setSpacing(6)
        self.in_address = QLineEdit()
        self.in_address.setPlaceholderText("Street address, city, ZIP, or landmark...")
        self.in_address.textChanged.connect(self._on_field_edited)
        self.in_address.returnPressed.connect(self._lookup_address)
        self.btn_lookup_addr = QPushButton("Lookup")
        self.btn_lookup_addr.setToolTip("Look up latitude, longitude, and timezone from this address")
        self.btn_lookup_addr.clicked.connect(self._lookup_address)
        addr_row.addWidget(self.in_address, 1)
        addr_row.addWidget(self.btn_lookup_addr)
        form.addRow("Location / Address:", addr_row)

        self.lbl_geo_status = QLabel("")
        self.lbl_geo_status.setWordWrap(True)
        self.lbl_geo_status.setStyleSheet("color: #38bdf8; font-size: 11px;")
        self.lbl_geo_status.setVisible(False)
        form.addRow("", self.lbl_geo_status)

        self.sp_lat = QDoubleSpinBox()
        self.sp_lat.setRange(-90.0, 90.0)
        self.sp_lat.setDecimals(4)
        self.sp_lat.valueChanged.connect(self._on_field_edited)
        form.addRow("Latitude (°):", self.sp_lat)

        self.sp_lon = QDoubleSpinBox()
        self.sp_lon.setRange(-180.0, 180.0)
        self.sp_lon.setDecimals(4)
        self.sp_lon.valueChanged.connect(self._on_field_edited)
        form.addRow("Longitude (°):", self.sp_lon)

        self.sp_tz = QDoubleSpinBox()
        self.sp_tz.setRange(-12.0, 14.0)
        self.sp_tz.setSingleStep(0.5)
        self.sp_tz.setDecimals(1)
        self.sp_tz.valueChanged.connect(self._on_field_edited)
        form.addRow("UTC Offset (hrs):", self.sp_tz)

        self.sp_min_alt = QSpinBox()
        self.sp_min_alt.setRange(0, 65)
        self.sp_min_alt.setSuffix("°")
        self.sp_min_alt.valueChanged.connect(self._on_field_edited)
        form.addRow("Default Min Alt:", self.sp_min_alt)

        self.in_notes = QPlainTextEdit()
        self.in_notes.setFixedHeight(68)
        self.in_notes.setPlaceholderText("e.g. Bortle class, power access, trees/obstructions, parking notes...")
        self.in_notes.textChanged.connect(self._on_field_edited)
        form.addRow("Notes:", self.in_notes)

        rl.addLayout(form)

        self.lbl_horizon_info = QLabel("")
        self.lbl_horizon_info.setWordWrap(True)
        self.lbl_horizon_info.setStyleSheet(
            "background-color: #0e1424; border: 1px solid rgba(148,163,184,0.2); "
            "border-radius: 6px; padding: 8px 10px; color: #94a3b8; font-size: 12px;"
        )
        rl.addWidget(self.lbl_horizon_info)

        util_row = QHBoxLayout()
        util_row.setSpacing(8)
        self.btn_geolocate = QPushButton("Auto-Detect Location (IP)")
        self.btn_geolocate.clicked.connect(self._auto_detect_location)
        self.btn_horizon = QPushButton("360° Horizon Obstructions...")
        self.btn_horizon.setProperty("variant", "accent")
        self.btn_horizon.clicked.connect(self._open_horizon_dialog)
        util_row.addWidget(self.btn_geolocate)
        util_row.addWidget(self.btn_horizon)
        util_row.addStretch(1)
        rl.addLayout(util_row)
        rl.addStretch(1)

        main_row.addWidget(right_box, 1)
        root.addLayout(main_row, 1)

        bot = QHBoxLayout()
        bot.addStretch(1)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton("Save && Apply")
        self.btn_save.setProperty("variant", "accent")
        self.btn_save.clicked.connect(self._on_save)
        bot.addWidget(btn_cancel)
        bot.addWidget(self.btn_save)
        root.addLayout(bot)

    def _selected_site(self) -> dict:
        row = self.list_sites.currentRow()
        if row >= 0:
            it = self.list_sites.item(row)
            sid = it.data(Qt.UserRole) if it else None
            for s in self._state["sites"]:
                if s["id"] == sid:
                    return s
        active_id = self._state.get("active_site_id")
        return next((s for s in self._state["sites"] if s["id"] == active_id), self._state["sites"][0])

    def _refresh_list(self, select_id=None):
        target_id = select_id or self._state.get("active_site_id")
        self.list_sites.blockSignals(True)
        self.list_sites.clear()
        sel_row = 0
        for i, s in enumerate(self._state["sites"]):
            it = QListWidgetItem(s["name"])
            it.setData(Qt.UserRole, s["id"])
            self.list_sites.addItem(it)
            if s["id"] == target_id:
                sel_row = i
        if self.list_sites.count() > 0:
            self.list_sites.setCurrentRow(sel_row)
            chosen = self.list_sites.item(sel_row)
            if chosen:
                self._state["active_site_id"] = chosen.data(Qt.UserRole)
        self.list_sites.blockSignals(False)
        self.btn_del.setEnabled(len(self._state["sites"]) > 1)
        self._populate_fields(self._selected_site())

    def _update_horizon_info(self, site: dict):
        horizon = site.get("horizon_profile") or sp.default_flat_horizon(15.0)
        photo_path = (site.get("horizon_photo_path") or "").strip()
        has_custom = bool(photo_path) or any(abs(v - 15.0) > 0.2 for v in horizon)
        if photo_path:
            self.lbl_horizon_info.setText(f"Horizon: Custom 360° Horizon ({os.path.basename(photo_path)})")
        elif has_custom:
            self.lbl_horizon_info.setText("Horizon: Custom 360° Horizon profile")
        else:
            self.lbl_horizon_info.setText("Horizon: Flat 15° default horizon")

    def _populate_fields(self, site: dict):
        self._loading_fields = True
        for w in (self.in_name, self.in_address, self.sp_lat, self.sp_lon, self.sp_tz, self.sp_min_alt, self.in_notes):
            w.blockSignals(True)
        self.in_name.setText(str(site.get("name") or ""))
        self.in_address.setText(str(site.get("address") or ""))
        self.sp_lat.setValue(float(site.get("lat") or 40.7128))
        self.sp_lon.setValue(float(site.get("lon") or -74.0060))
        self.sp_tz.setValue(float(site.get("tz_offset_hours") if site.get("tz_offset_hours") is not None else self._default_tz_offset))
        self.sp_min_alt.setValue(int(round(float(site.get("min_alt_deg") or 20.0))))
        self.in_notes.setPlainText(str(site.get("notes") or ""))
        for w in (self.in_name, self.in_address, self.sp_lat, self.sp_lon, self.sp_tz, self.sp_min_alt, self.in_notes):
            w.blockSignals(False)
        self.lbl_geo_status.clear()
        self.lbl_geo_status.setVisible(False)
        self._update_horizon_info(site)
        self._loading_fields = False

    def _on_row_selected(self, row: int):
        if row < 0:
            return
        it = self.list_sites.item(row)
        if it:
            self._state["active_site_id"] = it.data(Qt.UserRole)
        self._populate_fields(self._selected_site())

    def _on_field_edited(self):
        if self._loading_fields:
            return
        site = self._selected_site()
        site["name"] = self.in_name.text()
        site["address"] = self.in_address.text().strip()
        site["lat"] = round(self.sp_lat.value(), 4)
        site["lon"] = round(self.sp_lon.value(), 4)
        site["tz_offset_hours"] = round(self.sp_tz.value(), 2)
        site["min_alt_deg"] = float(self.sp_min_alt.value())
        site["notes"] = self.in_notes.toPlainText().strip()
        it = self.list_sites.currentItem()
        if it:
            it.setText(self.in_name.text().strip() or "Observing Site")

    def _add_site(self):
        cur = self._selected_site()
        new_site = sp.create_site_profile(
            name=f"Site {len(self._state['sites']) + 1}",
            lat=cur["lat"],
            lon=cur["lon"],
            tz_offset_hours=cur["tz_offset_hours"],
            min_alt_deg=cur["min_alt_deg"],
        )
        self._state["sites"].append(new_site)
        self._state["active_site_id"] = new_site["id"]
        self._refresh_list(new_site["id"])
        self.in_name.setFocus()
        self.in_name.selectAll()

    def _duplicate_site(self):
        cur = self._selected_site()
        copy_site = sp.create_site_profile(
            name=f"{(cur.get('name') or 'Observing Site').strip() or 'Observing Site'} (Copy)",
            lat=cur["lat"],
            lon=cur["lon"],
            tz_offset_hours=cur["tz_offset_hours"],
            min_alt_deg=cur["min_alt_deg"],
            horizon_profile=cur.get("horizon_profile"),
            horizon_photo_path=cur.get("horizon_photo_path") or "",
            horizon_projection=cur.get("horizon_projection") or "equirectangular",
            horizon_north_offset_deg=cur.get("horizon_north_offset_deg") or 0.0,
            horizon_sensitivity=cur.get("horizon_sensitivity", 0.50),
            horizon_y_frac=cur.get("horizon_y_frac", 0.50),
            horizon_vfov_top_deg=cur.get("horizon_vfov_top_deg", 90.0),
            address=cur.get("address") or "",
            notes=cur.get("notes") or "",
        )
        self._state["sites"].append(copy_site)
        self._state["active_site_id"] = copy_site["id"]
        self._refresh_list(copy_site["id"])

    def _delete_site(self):
        if len(self._state["sites"]) <= 1:
            return
        cur = self._selected_site()
        ans = QMessageBox.question(
            self,
            "Delete Site",
            f"Remove observing site '{(cur.get('name') or 'Observing Site').strip()}' and its horizon profile?",
        )
        if ans != QMessageBox.Yes:
            return
        self._state["sites"] = [s for s in self._state["sites"] if s["id"] != cur["id"]]
        self._state["active_site_id"] = self._state["sites"][0]["id"]
        self._refresh_list(self._state["active_site_id"])

    def _lookup_address(self):
        from nebulocity_qt_ui import AsyncWorker
        q = self.in_address.text().strip()
        if not q:
            self.lbl_geo_status.setStyleSheet("color: #fbbf24; font-size: 11px;")
            self.lbl_geo_status.setText("Enter an address, city, or ZIP code to look up.")
            self.lbl_geo_status.setVisible(True)
            return

        self.btn_lookup_addr.setEnabled(False)
        self.btn_lookup_addr.setText("Looking up...")
        self.lbl_geo_status.setStyleSheet("color: #94a3b8; font-size: 11px;")
        self.lbl_geo_status.setText("Resolving location...")
        self.lbl_geo_status.setVisible(True)
        w = AsyncWorker(lambda query=q: sp.geocode_location(query))
        self._workers.add(w)

        def _done(res):
            self._workers.discard(w)
            if self._closed:
                return
            self.btn_lookup_addr.setEnabled(True)
            self.btn_lookup_addr.setText("Lookup")
            if res and res.get("ok"):
                site = self._selected_site()
                site["lat"] = round(float(res["lat"]), 4)
                site["lon"] = round(float(res["lon"]), 4)
                site["tz_offset_hours"] = round(
                    float(res.get("tz_offset_hours", site.get("tz_offset_hours", self._default_tz_offset))), 2
                )
                site["address"] = q
                cur_name = (site.get("name") or "").strip()
                if (not cur_name or cur_name.startswith("Home Site") or cur_name.startswith("Site ")) and res.get("short_name"):
                    site["name"] = str(res["short_name"])
                self._refresh_list(site["id"])
                self.lbl_geo_status.setStyleSheet("color: #38bdf8; font-size: 11px;")
                self.lbl_geo_status.setText(
                    f"Found: {res.get('display_name')} ({site['lat']:.4f}°, {site['lon']:.4f}°, UTC {site['tz_offset_hours']:+.1f})"
                )
                self.lbl_geo_status.setVisible(True)
            else:
                self.lbl_geo_status.setStyleSheet("color: #f87171; font-size: 11px;")
                self.lbl_geo_status.setText(f"Lookup failed: {(res or {}).get('error') or 'Location not found.'}")
                self.lbl_geo_status.setVisible(True)

        def _err(m):
            self._workers.discard(w)
            if self._closed:
                return
            self.btn_lookup_addr.setEnabled(True)
            self.btn_lookup_addr.setText("Lookup")
            self.lbl_geo_status.setStyleSheet("color: #f87171; font-size: 11px;")
            self.lbl_geo_status.setText(f"Lookup error: {m}")
            self.lbl_geo_status.setVisible(True)

        w.signals.finished.connect(_done)
        w.signals.error.connect(_err)
        self.pool.start(w)

    def _auto_detect_location(self):
        from nebulocity_qt_ui import AsyncWorker
        self.btn_geolocate.setEnabled(False)
        self.btn_geolocate.setText("Detecting...")
        w = AsyncWorker(sp.detect_location_by_ip)
        self._workers.add(w)

        def _done(res):
            self._workers.discard(w)
            if self._closed:
                return
            self.btn_geolocate.setEnabled(True)
            self.btn_geolocate.setText("Auto-Detect Location (IP)")
            if res and res.get("ok"):
                site = self._selected_site()
                site["lat"] = round(float(res["lat"]), 4)
                site["lon"] = round(float(res["lon"]), 4)
                site["tz_offset_hours"] = round(float(res.get("tz_offset_hours", site.get("tz_offset_hours", 0.0))), 2)
                cur_name = (site.get("name") or "").strip()
                if (not cur_name or cur_name.startswith("Home Site") or cur_name.startswith("Site ")) and res.get("location_name"):
                    site["name"] = str(res["location_name"])
                self._refresh_list(site["id"])
            else:
                QMessageBox.warning(self, "Location Lookup", f"Could not auto-detect location: {(res or {}).get('error')}")

        def _err(m):
            self._workers.discard(w)
            if self._closed:
                return
            self.btn_geolocate.setEnabled(True)
            self.btn_geolocate.setText("Auto-Detect Location (IP)")
            QMessageBox.warning(self, "Location Lookup", m)

        w.signals.finished.connect(_done)
        w.signals.error.connect(_err)
        self.pool.start(w)

    def _open_horizon_dialog(self):
        site = self._selected_site()
        dlg = Horizon360Dialog(site, parent=self)
        if dlg.exec() == QDialog.Accepted:
            site.update(dlg.result_config())
            self._update_horizon_info(site)

    def _on_save(self):
        for s in self._state["sites"]:
            s["name"] = str(s.get("name") or "").strip() or "Observing Site"
        cur = self._selected_site()
        self._state["active_site_id"] = cur["id"]
        self.accept()

    def result_planner_cfg(self) -> dict:
        return sp.normalize_planner_settings(self._state, default_tz_offset=self._default_tz_offset)


# ---------------------------------------------------------------------------
# Telescope & Camera Optics Configuration Dialog
# ---------------------------------------------------------------------------

class OpticsConfigDialog(QDialog):
    def __init__(self, optics_cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Telescope & Camera Optics (Polar / EQ Framing)")
        self.resize(840, 560)
        self._state = copy.deepcopy(sp.normalize_optics_settings(optics_cfg))
        self._loading = False
        self._build_ui()
        self._refresh_list(self._state.get("active_rig_id"))

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        hdr = QLabel(
            "Configure your telescope/lens & camera sensor. The Sky Planner renders this FOV box in "
            "Polar (Equatorial / EQ) orientation at your selected target."
        )
        hdr.setWordWrap(True)
        hdr.setStyleSheet("color: #94a3b8; font-size: 12px;")
        root.addWidget(hdr)

        main_row = QHBoxLayout()
        main_row.setSpacing(12)

        # Left pane: Rigs list (Custom rigs + Built-in Smart Telescopes)
        left_box = QFrame()
        left_box.setObjectName("SectionBox")
        ll = QVBoxLayout(left_box)
        ll.setContentsMargins(10, 10, 10, 10)
        ll.setSpacing(8)
        lbl_list = QLabel("Telescope / Camera Rigs")
        lbl_list.setStyleSheet("font-weight: 700; color: #e2e8f0;")
        ll.addWidget(lbl_list)

        self.list_rigs = QListWidget()
        self.list_rigs.setMinimumWidth(245)
        self.list_rigs.currentRowChanged.connect(self._on_list_row_changed)
        ll.addWidget(self.list_rigs, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        btn_new = QPushButton("+ New Custom")
        btn_new.clicked.connect(self._add_custom_rig)
        btn_clone = QPushButton("Clone")
        btn_clone.clicked.connect(self._clone_selected_rig)
        self.btn_del = QPushButton("Delete")
        self.btn_del.setProperty("variant", "danger")
        self.btn_del.clicked.connect(self._delete_selected_rig)
        btn_row.addWidget(btn_new)
        btn_row.addWidget(btn_clone)
        btn_row.addWidget(self.btn_del)
        ll.addLayout(btn_row)
        main_row.addWidget(left_box)

        # Right pane: Modular preset builder + specs form + live FOV summary
        right_box = QFrame()
        right_box.setObjectName("SectionBox")
        rl = QVBoxLayout(right_box)
        rl.setContentsMargins(12, 12, 12, 12)
        rl.setSpacing(10)

        lbl_builder = QLabel("Quick Telescope + Camera Pairing (Creates / Updates Custom Rig)")
        lbl_builder.setStyleSheet("font-weight: 700; color: #38bdf8; font-size: 12px;")
        rl.addWidget(lbl_builder)

        pair_grid = QGridLayout()
        pair_grid.setSpacing(6)
        self.cb_tel_preset = QComboBox()
        for t in sp.TELESCOPE_PRESETS:
            eff = round(t["focal_mm"] * t["reducer"], 0)
            self.cb_tel_preset.addItem(f"{t['name']} ({eff:.0f}mm)", t["id"])
        self.cb_cam_preset = QComboBox()
        for c in sp.CAMERA_PRESETS:
            self.cb_cam_preset.addItem(f"{c['name']} ({c['sensor_w_mm']:.1f}×{c['sensor_h_mm']:.1f}mm)", c["id"])
        self.btn_apply_pair = QPushButton("Apply Pairing")
        self.btn_apply_pair.clicked.connect(self._apply_tel_cam_pairing)
        pair_grid.addWidget(QLabel("Telescope:"), 0, 0)
        pair_grid.addWidget(self.cb_tel_preset, 0, 1)
        pair_grid.addWidget(QLabel("Camera:"), 1, 0)
        pair_grid.addWidget(self.cb_cam_preset, 1, 1)
        pair_grid.addWidget(self.btn_apply_pair, 0, 2, 2, 1)
        pair_grid.setColumnStretch(1, 1)
        rl.addLayout(pair_grid)

        self.lbl_preset_note = QLabel("")
        self.lbl_preset_note.setWordWrap(True)
        self.lbl_preset_note.setStyleSheet("color: #fbbf24; font-size: 11px;")
        rl.addWidget(self.lbl_preset_note)

        form = QFormLayout()
        form.setSpacing(8)

        self.in_name = QLineEdit()
        self.in_name.textChanged.connect(self._on_field_edited)
        form.addRow("Rig Name:", self.in_name)

        self.sp_focal = QDoubleSpinBox()
        self.sp_focal.setRange(10.0, 10000.0)
        self.sp_focal.setDecimals(1)
        self.sp_focal.setSuffix(" mm")
        self.sp_focal.valueChanged.connect(self._on_field_edited)
        form.addRow("Focal Length:", self.sp_focal)

        self.sp_reducer = QDoubleSpinBox()
        self.sp_reducer.setRange(0.20, 5.00)
        self.sp_reducer.setSingleStep(0.05)
        self.sp_reducer.setDecimals(2)
        self.sp_reducer.setSuffix("×")
        self.sp_reducer.valueChanged.connect(self._on_field_edited)
        form.addRow("Reducer / Barlow:", self.sp_reducer)

        sens_row = QHBoxLayout()
        sens_row.setSpacing(6)
        self.sp_sw = QDoubleSpinBox()
        self.sp_sw.setRange(1.0, 120.0)
        self.sp_sw.setDecimals(2)
        self.sp_sw.setSuffix(" mm")
        self.sp_sw.valueChanged.connect(self._on_field_edited)
        self.sp_sh = QDoubleSpinBox()
        self.sp_sh.setRange(1.0, 120.0)
        self.sp_sh.setDecimals(2)
        self.sp_sh.setSuffix(" mm")
        self.sp_sh.valueChanged.connect(self._on_field_edited)
        self.btn_swap = QPushButton("Swap W/H")
        self.btn_swap.setToolTip("Rotate sensor orientation 90° (landscape ↔ portrait)")
        self.btn_swap.clicked.connect(self._swap_sensor_wh)
        sens_row.addWidget(QLabel("W:"))
        sens_row.addWidget(self.sp_sw)
        sens_row.addWidget(QLabel("H:"))
        sens_row.addWidget(self.sp_sh)
        sens_row.addWidget(self.btn_swap)
        form.addRow("Sensor Size:", sens_row)

        self.sp_pix = QDoubleSpinBox()
        self.sp_pix.setRange(0.0, 50.0)
        self.sp_pix.setSingleStep(0.1)
        self.sp_pix.setDecimals(2)
        self.sp_pix.setSuffix(" µm")
        self.sp_pix.valueChanged.connect(self._on_field_edited)
        form.addRow("Pixel Size:", self.sp_pix)

        self.sp_pa = QDoubleSpinBox()
        self.sp_pa.setRange(0.0, 359.5)
        self.sp_pa.setSingleStep(5.0)
        self.sp_pa.setDecimals(1)
        self.sp_pa.setSuffix("°")
        self.sp_pa.setWrapping(True)
        self.sp_pa.valueChanged.connect(self._on_global_opt_changed)
        form.addRow("Polar (EQ) PA:", self.sp_pa)

        self.chk_show_fov = QCheckBox("Show Polar (EQ) FOV Framing Box on Sky View")
        self.chk_show_fov.stateChanged.connect(self._on_global_opt_changed)
        form.addRow("", self.chk_show_fov)

        self.cb_dlg_survey = QComboBox()
        for sid, slbl, _ in sp.SKY_SURVEY_PRESETS:
            self.cb_dlg_survey.addItem(slbl, sid)
        self.cb_dlg_survey.currentIndexChanged.connect(self._on_global_opt_changed)
        form.addRow("Sky Imagery:", self.cb_dlg_survey)

        rl.addLayout(form)

        self.lbl_summary = QLabel("")
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setStyleSheet(
            "background-color: #0e1424; border: 1px solid rgba(34,211,238,0.28); "
            "border-radius: 6px; padding: 10px 12px; color: #e2e8f0; font-size: 12px;"
        )
        rl.addWidget(self.lbl_summary)
        rl.addStretch(1)

        main_row.addWidget(right_box, 1)
        root.addLayout(main_row, 1)

        bot = QHBoxLayout()
        bot.addStretch(1)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton("Save && Apply")
        self.btn_save.setProperty("variant", "accent")
        self.btn_save.clicked.connect(self._on_save)
        bot.addWidget(btn_cancel)
        bot.addWidget(self.btn_save)
        root.addLayout(bot)

    def _selected_rig(self) -> dict:
        aid = self._state.get("active_rig_id")
        all_rigs = sp.get_all_rig_profiles(self._state)
        return next((r for r in all_rigs if r["id"] == aid), dict(sp.SMART_RIG_PRESETS[0]))

    def _is_custom_rig(self, rig_id: str) -> bool:
        return any(r["id"] == rig_id for r in self._state["custom_rigs"])

    def _refresh_list(self, select_id=None):
        target_id = select_id or self._state.get("active_rig_id")
        all_rigs = sp.get_all_rig_profiles(self._state)
        self.list_rigs.blockSignals(True)
        self.list_rigs.clear()
        sel_row = 0
        for i, r in enumerate(all_rigs):
            tag = "[Custom] " if r.get("category") == "custom" else "[Smart] "
            it = QListWidgetItem(f"{tag}{r['name']}")
            it.setData(Qt.UserRole, r["id"])
            self.list_rigs.addItem(it)
            if r["id"] == target_id:
                sel_row = i
        if self.list_rigs.count() > 0:
            self.list_rigs.setCurrentRow(sel_row)
            chosen = self.list_rigs.item(sel_row)
            if chosen:
                self._state["active_rig_id"] = chosen.data(Qt.UserRole)
        self.list_rigs.blockSignals(False)
        self._populate_fields(self._selected_rig())

    def _populate_fields(self, rig: dict):
        self._loading = True
        is_custom = self._is_custom_rig(rig["id"])
        self.btn_del.setEnabled(is_custom)
        for w in (self.in_name, self.sp_focal, self.sp_reducer, self.sp_sw, self.sp_sh, self.sp_pix):
            w.setEnabled(is_custom)
        self.btn_swap.setEnabled(is_custom)
        self.lbl_preset_note.setText(
            "Editing custom rig." if is_custom
            else "Built-in preset (read-only). Click 'Clone' or 'Apply Pairing' to customize dimensions."
        )
        self.in_name.setText(str(rig.get("name") or ""))
        self.sp_focal.setValue(float(rig.get("focal_mm") or 150.0))
        self.sp_reducer.setValue(float(rig.get("reducer") or 1.0))
        self.sp_sw.setValue(float(rig.get("sensor_w_mm") or 7.68))
        self.sp_sh.setValue(float(rig.get("sensor_h_mm") or 4.32))
        self.sp_pix.setValue(float(rig.get("pixel_um") or 2.0))
        self.sp_pa.setValue(float(self._state.get("pa_deg") or 0.0))
        self.chk_show_fov.setChecked(bool(self._state.get("show_fov", True)))
        s_idx = self.cb_dlg_survey.findData(self._state.get("sky_survey") or "dss2_color")
        if s_idx >= 0:
            self.cb_dlg_survey.setCurrentIndex(s_idx)
        self._loading = False
        self._update_summary(rig)

    def _update_summary(self, rig: dict):
        m = sp.compute_fov_metrics(rig)
        self.lbl_summary.setText(
            f"Effective Focal Length: {m['eff_focal_mm']:.1f} mm  •  "
            f"Image FOV: {m['fov_deg_label']}  ({m['fov_arcmin_label']})\n"
            f"Diagonal FOV: {m['fov_diag_deg']:.2f}°  •  Pixel Scale: {m['scale_label']}  •  "
            f"Orientation: Polar (EQ, PA {float(self._state.get('pa_deg') or 0.0):.1f}°)"
        )

    def _on_list_row_changed(self, row: int):
        if row < 0:
            return
        it = self.list_rigs.item(row)
        if not it:
            return
        self._state["active_rig_id"] = it.data(Qt.UserRole)
        self._populate_fields(self._selected_rig())

    def _on_field_edited(self):
        if self._loading:
            return
        rig = self._selected_rig()
        if not self._is_custom_rig(rig["id"]):
            return
        for r in self._state["custom_rigs"]:
            if r["id"] == rig["id"]:
                r["name"] = self.in_name.text().strip() or "Custom Rig"
                r["focal_mm"] = round(self.sp_focal.value(), 2)
                r["reducer"] = round(self.sp_reducer.value(), 3)
                r["sensor_w_mm"] = round(self.sp_sw.value(), 3)
                r["sensor_h_mm"] = round(self.sp_sh.value(), 3)
                r["pixel_um"] = round(self.sp_pix.value(), 3)
                cur_row = self.list_rigs.currentRow()
                if cur_row >= 0 and self.list_rigs.item(cur_row):
                    self.list_rigs.item(cur_row).setText(f"[Custom] {r['name']}")
                self._update_summary(r)
                break

    def _on_global_opt_changed(self):
        if self._loading:
            return
        self._state["pa_deg"] = round(self.sp_pa.value() % 360.0, 1)
        self._state["show_fov"] = self.chk_show_fov.isChecked()
        self._state["sky_survey"] = self.cb_dlg_survey.currentData() or "dss2_color"
        self._update_summary(self._selected_rig())

    def _swap_sensor_wh(self):
        sw, sh = self.sp_sw.value(), self.sp_sh.value()
        self._loading = True
        self.sp_sw.setValue(sh)
        self.sp_sh.setValue(sw)
        self._loading = False
        self._on_field_edited()

    def _add_custom_rig(self):
        new_r = sp.create_rig_profile(
            name=f"Custom Rig {len(self._state['custom_rigs']) + 1}",
            focal_mm=400.0,
            reducer=1.0,
            sensor_w_mm=23.5,
            sensor_h_mm=15.7,
            pixel_um=3.76,
            res_w=6248,
            res_h=4176,
        )
        self._state["custom_rigs"].append(new_r)
        self._state["active_rig_id"] = new_r["id"]
        self._refresh_list(new_r["id"])

    def _clone_selected_rig(self):
        src = self._selected_rig()
        cloned = sp.create_rig_profile(
            name=f"{src['name']} (Copy)",
            focal_mm=src["focal_mm"],
            reducer=src.get("reducer", 1.0),
            sensor_w_mm=src["sensor_w_mm"],
            sensor_h_mm=src["sensor_h_mm"],
            pixel_um=src.get("pixel_um", 0.0),
            res_w=src.get("res_w", 0),
            res_h=src.get("res_h", 0),
        )
        self._state["custom_rigs"].append(cloned)
        self._state["active_rig_id"] = cloned["id"]
        self._refresh_list(cloned["id"])

    def _delete_selected_rig(self):
        aid = self._state.get("active_rig_id")
        if not self._is_custom_rig(aid):
            return
        self._state["custom_rigs"] = [r for r in self._state["custom_rigs"] if r["id"] != aid]
        self._state["active_rig_id"] = (
            self._state["custom_rigs"][0]["id"] if self._state["custom_rigs"] else sp.SMART_RIG_PRESETS[0]["id"]
        )
        self._refresh_list(self._state["active_rig_id"])

    def _apply_tel_cam_pairing(self):
        tid = self.cb_tel_preset.currentData()
        cid = self.cb_cam_preset.currentData()
        t_p = next((t for t in sp.TELESCOPE_PRESETS if t["id"] == tid), sp.TELESCOPE_PRESETS[0])
        c_p = next((c for c in sp.CAMERA_PRESETS if c["id"] == cid), sp.CAMERA_PRESETS[0])
        pair_name = f"{t_p['name']} + {c_p['name'].split('(')[0].strip()}"

        aid = self._state.get("active_rig_id")
        if self._is_custom_rig(aid):
            for r in self._state["custom_rigs"]:
                if r["id"] == aid:
                    r.update({
                        "name": pair_name,
                        "focal_mm": float(t_p["focal_mm"]),
                        "reducer": float(t_p.get("reducer", 1.0)),
                        "sensor_w_mm": float(c_p["sensor_w_mm"]),
                        "sensor_h_mm": float(c_p["sensor_h_mm"]),
                        "pixel_um": float(c_p["pixel_um"]),
                        "res_w": int(c_p["res_w"]),
                        "res_h": int(c_p["res_h"]),
                    })
                    break
            self._refresh_list(aid)
        else:
            new_r = sp.create_rig_profile(
                name=pair_name,
                focal_mm=t_p["focal_mm"],
                reducer=t_p.get("reducer", 1.0),
                sensor_w_mm=c_p["sensor_w_mm"],
                sensor_h_mm=c_p["sensor_h_mm"],
                pixel_um=c_p["pixel_um"],
                res_w=c_p["res_w"],
                res_h=c_p["res_h"],
            )
            self._state["custom_rigs"].append(new_r)
            self._state["active_rig_id"] = new_r["id"]
            self._refresh_list(new_r["id"])

    def _on_save(self):
        for r in self._state["custom_rigs"]:
            r["name"] = str(r.get("name") or "").strip() or "Custom Rig"
        self.accept()

    def result_optics_cfg(self) -> dict:
        return sp.normalize_optics_settings(self._state)


# ---------------------------------------------------------------------------
# Full Sky Planner Tab Widget
# ---------------------------------------------------------------------------

class SkyPlannerWidget(QWidget):
    def __init__(self, backend, pool, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.pool = pool
        self.night_info = None
        self.planned_targets = []
        self.filtered_targets = []
        self.selected_id = None
        self.filter_mode = "ALL_CLEAR"
        self._cutout_cache = {}  # (survey_id, q_ra, q_dec, bucket_fov) -> cutout dict w/ QPixmap
        self._cutout_req_token = 0
        self._active_cutout = None
        self._cutout_loading = False
        self._workers = set()
        self._closing = False
        self._cutout_pool = QThreadPool(self)
        self._cutout_pool.setMaxThreadCount(2)

        self._cutout_debounce = QTimer(self)
        self._cutout_debounce.setSingleShot(True)
        self._cutout_debounce.setInterval(120)
        self._cutout_debounce.timeout.connect(self._start_sky_cutout_fetch)

        self._play_timer = QTimer(self)
        self._play_timer.setInterval(450)
        self._play_timer.timeout.connect(self._advance_scrubber)

        self._build_ui()
        self.load_from_settings_and_recompute()

    def shutdown(self):
        self._closing = True
        self._cutout_debounce.stop()
        self._play_timer.stop()
        self._cutout_pool.waitForDone(1500)

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(8)

        # Top Site, Rig & Night Controls Bar (clean single row; coords & specs tucked in dialogs)
        top_bar = QFrame()
        top_bar.setObjectName("SectionBox")
        tbox = QHBoxLayout(top_bar)
        tbox.setContentsMargins(10, 8, 10, 8)
        tbox.setSpacing(7)

        tbox.addWidget(QLabel("Site:"))
        self.cb_site = QComboBox()
        self.cb_site.setFixedWidth(155)
        self.cb_site.currentIndexChanged.connect(self._on_site_selected)
        tbox.addWidget(self.cb_site)

        self.btn_edit_sites = QPushButton("Edit...")
        self.btn_edit_sites.setToolTip("Add, edit, or view observing site coordinates & horizons")
        self.btn_edit_sites.clicked.connect(self._open_site_manager)
        tbox.addWidget(self.btn_edit_sites)

        tbox.addWidget(QLabel("Rig:"))
        self.cb_rig = QComboBox()
        self.cb_rig.setFixedWidth(175)
        self.cb_rig.currentIndexChanged.connect(self._on_rig_selected)
        tbox.addWidget(self.cb_rig)

        self.btn_optics = QPushButton("Optics...")
        self.btn_optics.setToolTip("Configure telescope/camera focal length, sensor size & Polar (EQ) FOV box")
        self.btn_optics.clicked.connect(self._open_optics_dialog)
        tbox.addWidget(self.btn_optics)

        tbox.addWidget(QLabel("Night:"))
        self.dt_edit = QDateEdit()
        self.dt_edit.setCalendarPopup(True)
        self.dt_edit.setMinimumWidth(118)
        self.dt_edit.setDate(QDate.currentDate())
        self.dt_edit.dateChanged.connect(self.recompute_plan)
        tbox.addWidget(self.dt_edit)

        btn_tonight = QPushButton("Tonight")
        btn_tonight.clicked.connect(lambda: self.dt_edit.setDate(QDate.currentDate()))
        tbox.addWidget(btn_tonight)

        tbox.addWidget(QLabel("Min Alt:"))
        self.sp_min_alt = QSpinBox()
        self.sp_min_alt.setRange(0, 65)
        self.sp_min_alt.setSuffix("°")
        self.sp_min_alt.setFixedWidth(70)
        self.sp_min_alt.valueChanged.connect(self._on_min_alt_changed)
        tbox.addWidget(self.sp_min_alt)

        self.btn_comm_sync = QPushButton("Sync Community")
        self.btn_comm_sync.clicked.connect(self._refresh_community_async)
        tbox.addWidget(self.btn_comm_sync)
        tbox.addStretch(1)
        root.addWidget(top_bar)

        # Night Summary Strip
        self.lbl_night_summary = QLabel("Computing sky window...")
        self.lbl_night_summary.setStyleSheet(
            "background-color: #0e1424; border: 1px solid rgba(148,163,184,0.2); "
            "border-radius: 6px; padding: 6px 12px; color: #cbd5e1; font-size: 12px;"
        )
        root.addWidget(self.lbl_night_summary)

        # Main Splitter: Left (Sky View + Time Scrubber + Altitude Chart) | Right (Target Table + Detail)
        split = QSplitter(Qt.Horizontal)

        # Left column
        left_w = QWidget()
        ll = QVBoxLayout(left_w)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.setSpacing(6)

        # Sky View Mode & Polar (EQ) Framing Controls Row
        view_bar = QHBoxLayout()
        view_bar.setSpacing(4)
        self.sky_view_group = QButtonGroup(self)
        self.sky_view_group.setExclusive(True)
        self.btn_view_dome = QPushButton("All-Sky Dome")
        self.btn_view_dome.setCheckable(True)
        self.btn_view_dome.setProperty("variant", "chip")
        self.btn_view_dome.setChecked(True)
        self.btn_view_dome.setStyleSheet("padding: 4px 8px;")
        self.btn_view_dome.clicked.connect(lambda: self._set_sky_view_mode(0))

        self.btn_view_framing = QPushButton("EQ Framing")
        self.btn_view_framing.setCheckable(True)
        self.btn_view_framing.setProperty("variant", "chip")
        self.btn_view_framing.setStyleSheet("padding: 4px 8px;")
        self.btn_view_framing.clicked.connect(lambda: self._set_sky_view_mode(1))

        self.sky_view_group.addButton(self.btn_view_dome)
        self.sky_view_group.addButton(self.btn_view_framing)
        view_bar.addWidget(self.btn_view_dome)
        view_bar.addWidget(self.btn_view_framing)

        view_bar.addWidget(QLabel("PA:"))
        self.sp_pa = QSpinBox()
        self.sp_pa.setRange(0, 359)
        self.sp_pa.setSuffix("°")
        self.sp_pa.setWrapping(True)
        self.sp_pa.setFixedWidth(62)
        self.sp_pa.setToolTip("Polar (EQ) camera position angle East of North")
        self.sp_pa.valueChanged.connect(self._on_pa_changed)
        view_bar.addWidget(self.sp_pa)

        self.btn_rot90 = QPushButton("+90°")
        self.btn_rot90.setStyleSheet("padding: 4px 8px;")
        self.btn_rot90.setToolTip("Rotate Polar (EQ) framing box by 90°")
        self.btn_rot90.clicked.connect(self._rotate_pa_90)
        view_bar.addWidget(self.btn_rot90)

        self.btn_horizon_up = QPushButton("Sky Up")
        self.btn_horizon_up.setCheckable(True)
        self.btn_horizon_up.setChecked(True)
        self.btn_horizon_up.setProperty("variant", "chip")
        self.btn_horizon_up.setStyleSheet("padding: 4px 9px;")
        self.btn_horizon_up.setToolTip("Toggle Sky Alt/Az (horizon-up showing parallactic tilt) vs Celestial North-Up")
        self.btn_horizon_up.clicked.connect(self._on_orient_toggled)
        self.btn_horizon_up.setVisible(False)
        view_bar.addWidget(self.btn_horizon_up)

        self.btn_fit_zoom = QPushButton("Fit")
        self.btn_fit_zoom.setStyleSheet("padding: 4px 8px;")
        self.btn_fit_zoom.setToolTip("Reset EQ Framing zoom to fit target & camera FOV")
        self.btn_fit_zoom.clicked.connect(lambda: self.framing_view.reset_zoom())
        self.btn_fit_zoom.setVisible(False)
        view_bar.addWidget(self.btn_fit_zoom)

        self.cb_survey = QComboBox()
        self.cb_survey.setFixedWidth(128)
        for sid, slbl, _ in sp.SKY_SURVEY_PRESETS:
            self.cb_survey.addItem(slbl, sid)
        self.cb_survey.setToolTip("Sky imagery background overlay for EQ Framing & PiP preview")
        self.cb_survey.currentIndexChanged.connect(self._on_survey_changed)
        self.cb_survey.setVisible(False)
        view_bar.addWidget(self.cb_survey)

        view_bar.addStretch(1)
        self.lbl_fov_badge = QLabel("")
        self.lbl_fov_badge.setStyleSheet("color: #22d3ee; font-size: 11px; font-weight: 600;")
        view_bar.addWidget(self.lbl_fov_badge)
        ll.addLayout(view_bar)

        self.sky_stack = QStackedWidget()
        self.dome = SkyDomeWidget()
        self.dome.targetSelected.connect(self._select_target)
        self.dome.framingInsetClicked.connect(lambda: self._set_sky_view_mode(1))
        self.framing_view = SkyFramingWidget()
        self.framing_view.targetSelected.connect(self._select_target)
        self.framing_view.viewportSpanChanged.connect(lambda _s: self._request_sky_cutout())
        self.sky_stack.addWidget(self.dome)
        self.sky_stack.addWidget(self.framing_view)
        ll.addWidget(self.sky_stack, 1)

        scrub_row = QHBoxLayout()
        self.btn_play = QPushButton("Play")
        self.btn_play.setFixedWidth(60)
        self.btn_play.clicked.connect(self._toggle_play)
        self.sl_time = QSlider(Qt.Horizontal)
        self.sl_time.setRange(0, 10)
        self.sl_time.valueChanged.connect(self._on_time_scrubbed)
        self.lbl_scrub_time = QLabel("Dusk")
        self.lbl_scrub_time.setFixedWidth(72)
        self.lbl_scrub_time.setStyleSheet("color: #22d3ee; font-weight: 700; font-family: Consolas, monospace;")
        btn_now = QPushButton("Now")
        btn_now.setFixedWidth(52)
        btn_now.clicked.connect(self._jump_to_now)
        scrub_row.addWidget(self.btn_play)
        scrub_row.addWidget(self.sl_time, 1)
        scrub_row.addWidget(self.lbl_scrub_time)
        scrub_row.addWidget(btn_now)
        ll.addLayout(scrub_row)

        # Legend row
        leg = QLabel(
            "Legend:  ● Gold = Community Gap   ● Emerald = Community Captured (New for You)   "
            "● Cyan = Local/Needs More   ● Violet = Your Captured   Shaded Rim = 360° Obstructions"
        )
        leg.setWordWrap(True)
        leg.setStyleSheet("color: #94a3b8; font-size: 11px;")
        ll.addWidget(leg)

        self.alt_chart = TargetAltitudeChartWidget()
        ll.addWidget(self.alt_chart)
        split.addWidget(left_w)

        # Right column
        right_w = QWidget()
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(6, 0, 0, 0)
        rl.setSpacing(6)

        # Filter chips row
        chip_row = QHBoxLayout()
        chip_row.setSpacing(4)
        self.plan_chip_group = QButtonGroup(self)
        self.plan_chip_group.setExclusive(True)
        self.plan_chips = {}
        for mode_id, lbl in (
            ("ALL_CLEAR", "All Clear"),
            ("COMMUNITY_GAP", "Community Gaps"),
            ("NOT_MINE", "New for Me"),
            ("COMMUNITY_POPULAR", "Community Popular"),
            ("MINE", "My Captured"),
            ("BLOCKED", "Horizon Blocked"),
        ):
            b = QPushButton(lbl)
            b.setCheckable(True)
            b.setProperty("variant", "chip")
            b.setChecked(mode_id == "ALL_CLEAR")
            b.clicked.connect(lambda _chk, m=mode_id: self._set_filter_mode(m))
            self.plan_chip_group.addButton(b)
            self.plan_chips[mode_id] = b
            chip_row.addWidget(b)
        chip_row.addStretch(1)
        rl.addLayout(chip_row)

        # Search + Type + Sort bar
        f_row = QHBoxLayout()
        self.in_search = QLineEdit()
        self.in_search.setPlaceholderText("Search M42, NGC, Cygnus, nebula...")
        self.in_search.textChanged.connect(self._apply_filters)
        self.cb_type = QComboBox()
        for v, l in (
            ("DSO", "Deep-Sky Only"),
            ("NEBULA", "Nebulae & Remnants"),
            ("GALAXY", "Galaxies"),
            ("CLUSTER", "Clusters"),
            ("ALL_WITH_STARS", "Include Bright Stars"),
        ):
            self.cb_type.addItem(l, v)
        self.cb_type.currentIndexChanged.connect(self._apply_filters)
        self.cb_sort = QComboBox()
        for v, l in (
            ("score", "Sort: Best Plan Score"),
            ("clear", "Sort: Longest Clear Window"),
            ("alt", "Sort: Peak Clear Altitude"),
            ("moon", "Sort: Furthest from Moon"),
            ("name", "Sort: Name (A-Z)"),
        ):
            self.cb_sort.addItem(l, v)
        self.cb_sort.currentIndexChanged.connect(self._apply_filters)
        f_row.addWidget(self.in_search, 1)
        f_row.addWidget(self.cb_type)
        f_row.addWidget(self.cb_sort)
        rl.addLayout(f_row)

        # Targets Table
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([
            "Target", "Type", "Best Clear Window", "Clear", "Peak Alt", "Moon Sep", "My / Community Status"
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._on_table_selection)
        rl.addWidget(self.table, 1)

        # Target Detail Card
        self.detail_box = QFrame()
        self.detail_box.setObjectName("SectionBox")
        dl = QVBoxLayout(self.detail_box)
        dl.setContentsMargins(10, 8, 10, 8)
        dl.setSpacing(4)
        self.lbl_det_title = QLabel("Select a target to see visibility & community history")
        self.lbl_det_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #2dd4bf;")
        self.lbl_det_meta = QLabel("")
        self.lbl_det_meta.setWordWrap(True)
        self.lbl_det_meta.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        self.lbl_det_optics = QLabel("")
        self.lbl_det_optics.setWordWrap(True)
        self.lbl_det_optics.setStyleSheet("color: #67e8f9; font-size: 12px;")
        self.lbl_det_comm = QLabel("")
        self.lbl_det_comm.setWordWrap(True)
        self.lbl_det_comm.setStyleSheet("color: #94a3b8; font-size: 11px;")

        det_btns = QHBoxLayout()
        self.btn_copy_coords = QPushButton("Copy RA / Dec")
        self.btn_copy_coords.clicked.connect(self._copy_selected_coords)
        self.btn_open_web = QPushButton("View on nebulocity.space")
        self.btn_open_web.clicked.connect(self._open_selected_on_web)
        det_btns.addWidget(self.btn_copy_coords)
        det_btns.addWidget(self.btn_open_web)
        det_btns.addStretch(1)

        dl.addWidget(self.lbl_det_title)
        dl.addWidget(self.lbl_det_meta)
        dl.addWidget(self.lbl_det_optics)
        dl.addWidget(self.lbl_det_comm)
        dl.addLayout(det_btns)
        rl.addWidget(self.detail_box)

        split.addWidget(right_w)
        split.setSizes([490, 740])
        root.addWidget(split, 1)

    def _get_planner_state(self):
        local_offset = round((datetime.now() - datetime.utcnow()).total_seconds() / 3600.0, 2)
        return sp.get_active_site(self.backend.settings.get("planner") or {}, default_tz_offset=local_offset)

    def _get_optics_state(self):
        norm_cfg, _ = self._get_planner_state()
        opt = sp.normalize_optics_settings(norm_cfg.get("optics"))
        rig = sp.get_active_rig(opt)
        return norm_cfg, opt, rig

    def _update_fov_badge(self, opt: dict, rig: dict):
        m = sp.compute_fov_metrics(rig)
        pa = float(opt.get("pa_deg") or 0.0)
        self.lbl_fov_badge.setText(f"{m['fov_deg_label']} • {m['scale_label']}")
        self.lbl_fov_badge.setToolTip(f"{rig['name']}: {m['fov_deg_label']} ({m['fov_arcmin_label']}), {m['scale_label']}, Polar EQ PA {pa:.0f}°")
        self.cb_rig.setToolTip(
            f"{rig['name']}\nEffective Focal: {m['eff_focal_mm']:.1f} mm\n"
            f"Sensor: {rig['sensor_w_mm']:.2f} × {rig['sensor_h_mm']:.2f} mm\n"
            f"FOV (Polar / EQ PA {pa:.0f}°): {m['fov_deg_label']} ({m['scale_label']})"
        )

    def load_from_settings_and_recompute(self):
        norm_cfg, site = self._get_planner_state()
        opt = sp.normalize_optics_settings(norm_cfg.get("optics"))
        all_rigs = sp.get_all_rig_profiles(opt)
        active_rig = sp.get_active_rig(opt)

        for w in (self.cb_site, self.sp_min_alt, self.cb_rig, self.sp_pa, self.cb_survey):
            w.blockSignals(True)
        self.cb_site.clear()
        for s in norm_cfg["sites"]:
            self.cb_site.addItem(s["name"], s["id"])
        idx = self.cb_site.findData(site["id"])
        if idx >= 0:
            self.cb_site.setCurrentIndex(idx)
        self.sp_min_alt.setValue(int(round(float(site["min_alt_deg"]))))

        self.cb_rig.clear()
        for r in all_rigs:
            label = f"★ {r['name']}" if r.get("category") == "custom" else r["name"]
            self.cb_rig.addItem(label, r["id"])
        r_idx = self.cb_rig.findData(active_rig["id"])
        if r_idx >= 0:
            self.cb_rig.setCurrentIndex(r_idx)
        self.sp_pa.setValue(int(round(float(opt.get("pa_deg") or 0.0))) % 360)
        sv_idx = self.cb_survey.findData(opt.get("sky_survey") or "dss2_color")
        if sv_idx >= 0:
            self.cb_survey.setCurrentIndex(sv_idx)

        for w in (self.cb_site, self.sp_min_alt, self.cb_rig, self.sp_pa, self.cb_survey):
            w.blockSignals(False)

        site_notes = str(site.get("notes") or "").strip()
        if site_notes:
            self.cb_site.setToolTip(f"{site['name']}\nNotes: {site_notes}")
        else:
            self.cb_site.setToolTip(f"Active site: {site['name']} (click Edit... to manage sites & coordinates)")
        self._update_fov_badge(opt, active_rig)
        self.recompute_plan()

    def _current_planner_cfg(self) -> dict:
        _, site = self._get_planner_state()
        site = dict(site)
        site["min_alt_deg"] = float(self.sp_min_alt.value())
        return site

    def _save_active_site_updates(self, updates: dict):
        norm_cfg, active_site = self._get_planner_state()
        for s in norm_cfg["sites"]:
            if s["id"] == active_site["id"]:
                s.update(updates)
                break
        self.backend.save_planner_settings(norm_cfg)
        return norm_cfg

    def _on_site_selected(self, idx: int):
        if idx < 0:
            return
        new_id = self.cb_site.itemData(idx)
        if not new_id:
            return
        norm_cfg, _ = self._get_planner_state()
        norm_cfg["active_site_id"] = str(new_id)
        self.backend.save_planner_settings(norm_cfg)
        self.load_from_settings_and_recompute()

    def _on_rig_selected(self, idx: int):
        if idx < 0:
            return
        new_id = self.cb_rig.itemData(idx)
        if not new_id:
            return
        norm_cfg, opt, _ = self._get_optics_state()
        opt["active_rig_id"] = str(new_id)
        norm_cfg["optics"] = sp.normalize_optics_settings(opt)
        self.backend.save_planner_settings(norm_cfg)
        rig = sp.get_active_rig(norm_cfg["optics"])
        self._update_fov_badge(norm_cfg["optics"], rig)
        self.framing_view.reset_zoom()
        self._refresh_dome_and_chart()
        self._render_detail_card()
        self._request_sky_cutout()

    def _on_survey_changed(self, idx: int):
        if idx < 0:
            return
        sid = self.cb_survey.itemData(idx) or "dss2_color"
        norm_cfg, opt, _ = self._get_optics_state()
        opt["sky_survey"] = str(sid)
        norm_cfg["optics"] = sp.normalize_optics_settings(opt)
        self.backend.save_planner_settings(norm_cfg)
        self._request_sky_cutout()

    def _on_pa_changed(self):
        norm_cfg, opt, rig = self._get_optics_state()
        opt["pa_deg"] = float(self.sp_pa.value() % 360)
        norm_cfg["optics"] = sp.normalize_optics_settings(opt)
        self.backend.save_planner_settings(norm_cfg)
        self._update_fov_badge(norm_cfg["optics"], rig)
        self._refresh_dome_and_chart()
        self._render_detail_card()

    def _rotate_pa_90(self):
        self.sp_pa.setValue((self.sp_pa.value() + 90) % 360)

    def _set_sky_view_mode(self, mode_idx: int):
        idx = 1 if mode_idx == 1 else 0
        self.sky_stack.setCurrentIndex(idx)
        self.btn_view_dome.setChecked(idx == 0)
        self.btn_view_framing.setChecked(idx == 1)
        self.btn_horizon_up.setVisible(idx == 1)
        self.btn_fit_zoom.setVisible(idx == 1)
        self.cb_survey.setVisible(idx == 1)
        self.lbl_fov_badge.setVisible(idx == 0)
        self._refresh_dome_and_chart()
        self._request_sky_cutout()

    def _on_orient_toggled(self):
        h_up = self.btn_horizon_up.isChecked()
        self.btn_horizon_up.setText("Sky Up" if h_up else "North Up")
        self.framing_view.set_horizon_up(h_up)

    def _on_min_alt_changed(self):
        self._save_active_site_updates({"min_alt_deg": float(self.sp_min_alt.value())})
        self.recompute_plan()

    def _open_site_manager(self):
        norm_cfg, _ = self._get_planner_state()
        local_offset = round((datetime.now() - datetime.utcnow()).total_seconds() / 3600.0, 2)
        dlg = SiteManagerDialog(norm_cfg, self.pool, default_tz_offset=local_offset, parent=self)
        if dlg.exec() == QDialog.Accepted:
            merged = dlg.result_planner_cfg()
            merged["optics"] = sp.normalize_optics_settings(norm_cfg.get("optics"))
            self.backend.save_planner_settings(merged)
            self.load_from_settings_and_recompute()

    def _open_optics_dialog(self):
        norm_cfg, opt, _ = self._get_optics_state()
        dlg = OpticsConfigDialog(opt, parent=self)
        if dlg.exec() == QDialog.Accepted:
            norm_cfg["optics"] = dlg.result_optics_cfg()
            self.backend.save_planner_settings(norm_cfg)
            self.framing_view.reset_zoom()
            self.load_from_settings_and_recompute()

    def _refresh_community_async(self):
        from nebulocity_qt_ui import AsyncWorker
        self.btn_comm_sync.setEnabled(False)
        self.btn_comm_sync.setText("Syncing...")
        w = AsyncWorker(self.backend.refresh_community_catalog)
        self._workers.add(w)

        def _done(_res):
            self._workers.discard(w)
            if self._closing:
                return
            self.btn_comm_sync.setEnabled(True)
            self.btn_comm_sync.setText("Sync Community")
            self.recompute_plan()

        def _err(_e):
            self._workers.discard(w)
            if self._closing:
                return
            self.btn_comm_sync.setEnabled(True)
            self.btn_comm_sync.setText("Sync Community")

        w.signals.finished.connect(_done)
        w.signals.error.connect(_err)
        self.pool.start(w)

    def recompute_plan(self):
        cfg = self._current_planner_cfg()
        qdate = self.dt_edit.date()
        obs_date = date(qdate.year(), qdate.month(), qdate.day())
        tz_off = float(cfg.get("tz_offset_hours") if cfg.get("tz_offset_hours") is not None else 0.0)
        lat = float(cfg.get("lat") or 40.7128)
        lon = float(cfg.get("lon") or -74.0060)
        min_alt = float(cfg.get("min_alt_deg") or 20.0)
        horizon = cfg.get("horizon_profile") or sp.default_flat_horizon(15.0)
        has_custom_h = bool(cfg.get("horizon_photo_path")) or any(abs(v - 15.0) > 0.2 for v in horizon)
        h_badge = "Custom 360° Horizon" if has_custom_h else "Flat 15° Horizon"

        self.night_info = sp.compute_night_window(obs_date, lat, lon, tz_off)
        user_caps, comm_caps = self.backend.get_planner_capture_maps()
        self.planned_targets = sp.plan_night_targets(
            self.backend.gazetteer.entries,
            self.night_info,
            lat,
            lon,
            horizon,
            min_alt_deg=min_alt,
            user_captures=user_caps,
            community_captures=comm_caps,
            include_stars=True,
        )

        # Update scrubber bounds to match dusk..dawn grid
        n_dark = max(1, len(self.night_info["dark_times_utc"]))
        self.sl_time.blockSignals(True)
        self.sl_time.setRange(0, n_dark - 1)
        self.sl_time.setValue(n_dark // 2)
        self.sl_time.blockSignals(False)

        moon = self.night_info["moon_mid"]
        n_clear = sum(1 for t in self.planned_targets if t["clear_minutes"] > 0 and not t["is_star"])
        n_gaps = sum(1 for t in self.planned_targets if t["clear_minutes"] > 0 and t["capture_category"] == "community_gap" and not t["is_star"])
        n_blocked = sum(1 for t in self.planned_targets if t["blocked_by_horizon"] and not t["is_star"])
        self.lbl_night_summary.setText(
            f"[{cfg['name']} • {h_badge}]  Sunset {self.night_info['sunset_local']}  •  Dark {self.night_info['dusk_local']} → {self.night_info['dawn_local']} "
            f"({self.night_info['dark_hours']}h)  •  Moon: {moon['phase_name']} ({moon['illumination_pct']}%)  •  "
            f"Clear DSOs: {n_clear}  •  Gaps: {n_gaps}  •  Blocked: {n_blocked}"
        )
        self._apply_filters()

    def _set_filter_mode(self, mode_id: str):
        self.filter_mode = mode_id
        self._apply_filters()

    def _apply_filters(self):
        q = self.in_search.text().strip().lower()
        t_filter = self.cb_type.currentData() or "DSO"
        sort_by = self.cb_sort.currentData() or "score"

        out = []
        for t in self.planned_targets:
            if t_filter == "DSO" and t["is_star"]:
                continue
            elif t_filter == "NEBULA" and not any(k in t["type"].lower() for k in ("nebula", "remnant")):
                continue
            elif t_filter == "GALAXY" and "galaxy" not in t["type"].lower():
                continue
            elif t_filter == "CLUSTER" and "cluster" not in t["type"].lower():
                continue

            if self.filter_mode == "BLOCKED":
                if not t["blocked_by_horizon"]:
                    continue
            else:
                if t["clear_minutes"] <= 0:
                    continue
                if self.filter_mode == "COMMUNITY_GAP" and t["capture_category"] != "community_gap":
                    continue
                elif self.filter_mode == "NOT_MINE" and t["capture_category"] == "captured":
                    continue
                elif self.filter_mode == "COMMUNITY_POPULAR" and t["capture_category"] != "community_popular":
                    continue
                elif self.filter_mode == "MINE" and t["capture_category"] not in ("captured", "needs_more_data"):
                    continue

            if q:
                hay = f"{t['name']} {t['type']} {t['constellation']} {' '.join(t.get('catalogs') or [])}".lower()
                if q not in hay:
                    continue
            out.append(t)

        if sort_by == "clear":
            out.sort(key=lambda r: (r["clear_minutes"], r["max_clear_alt_deg"]), reverse=True)
        elif sort_by == "alt":
            out.sort(key=lambda r: (r["max_clear_alt_deg"], r["clear_minutes"]), reverse=True)
        elif sort_by == "moon":
            out.sort(key=lambda r: (r["moon_sep_deg"], r["clear_minutes"]), reverse=True)
        elif sort_by == "name":
            out.sort(key=lambda r: r["name"].lower())
        else:
            out.sort(key=lambda r: (r["score"], r["clear_minutes"], r["max_clear_alt_deg"]), reverse=True)

        self.filtered_targets = out
        self._render_table()

        if self.filtered_targets:
            if not self.selected_id or not any(x["id"] == self.selected_id for x in self.filtered_targets):
                self._select_target(self.filtered_targets[0]["id"])
            else:
                self._refresh_dome_and_chart()
        else:
            self.selected_id = None
            self._refresh_dome_and_chart()

    def _render_table(self):
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.filtered_targets))
        for r, t in enumerate(self.filtered_targets):
            ucap = t.get("user_capture")
            ccap = t.get("community_capture")
            u_part = f"You: {ucap['total_formatted']}" if ucap else "You: —"
            c_part = f"Site: {ccap['count']} obs" if ccap else "Site: 0 (Gap)"
            status_txt = f"{u_part} | {c_part}"
            if t["blocked_by_horizon"]:
                status_txt = f"Horizon Blocked | {status_txt}"

            hrs = t["clear_minutes"] / 60.0
            clr_str = f"{hrs:.1f}h" if t["clear_minutes"] >= 60 else f"{t['clear_minutes']}m"
            row_vals = [
                (t["name"], t["name"].lower()),
                (t["type"], t["type"].lower()),
                (t["best_window_str"], t["best_window_str"]),
                (clr_str, t["clear_minutes"]),
                (f"{t['max_clear_alt_deg']:.0f}°" if t["clear_minutes"] > 0 else f"({t['max_alt_deg']:.0f}°)", t["max_clear_alt_deg"]),
                (f"{t['moon_sep_deg']:.0f}°", t["moon_sep_deg"]),
                (status_txt, (t["score"], ccap["count"] if ccap else 0)),
            ]
            fg_col = CATEGORY_COLORS.get(t["capture_category"], QColor("#e2e8f0"))
            for c_idx, (disp, _skey) in enumerate(row_vals):
                it = QTableWidgetItem(str(disp))
                it.setData(Qt.UserRole, t["id"])
                if c_idx == 6:
                    it.setForeground(QBrush(fg_col if not t["blocked_by_horizon"] else QColor("#f87171")))
                self.table.setItem(r, c_idx, it)
        self.table.setSortingEnabled(False)

    def _on_table_selection(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        it = self.table.item(rows[0].row(), 0)
        if it:
            self._select_target(it.data(Qt.UserRole), from_table=True)

    def _select_target(self, target_id: str, from_table: bool = False):
        self.selected_id = target_id
        if not from_table:
            for r in range(self.table.rowCount()):
                it = self.table.item(r, 0)
                if it and it.data(Qt.UserRole) == target_id:
                    self.table.blockSignals(True)
                    self.table.selectRow(r)
                    self.table.blockSignals(False)
                    break
        self.framing_view.reset_zoom()
        self._refresh_dome_and_chart()
        self._render_detail_card()
        self._request_sky_cutout()

    def _request_sky_cutout(self):
        if self._closing:
            return
        sel_obj = next((x for x in self.planned_targets if x["id"] == self.selected_id), None)
        _, opt, _ = self._get_optics_state()
        survey_id = opt.get("sky_survey") or "dss2_color"
        if not sel_obj or survey_id == "off":
            self._cutout_debounce.stop()
            self._cutout_req_token += 1
            self._active_cutout = None
            self._cutout_loading = False
            self._refresh_dome_and_chart()
            return

        ra0 = float(sel_obj["ra_deg"])
        dec0 = float(sel_obj["dec_deg"])
        span_deg = self.framing_view.current_span_deg()
        bucket_fov = sp.select_cutout_fov_bucket(span_deg)
        q_ra = round(ra0 % 360.0, 3)
        q_dec = round(max(-89.9, min(89.9, dec0)), 3)
        cache_key = (survey_id, q_ra, q_dec, bucket_fov)

        if cache_key in self._cutout_cache:
            self._cutout_debounce.stop()
            self._cutout_req_token += 1
            self._active_cutout = self._cutout_cache[cache_key]
            self._cutout_loading = False
            self._refresh_dome_and_chart()
            return

        self._cutout_req_token += 1
        self._cutout_loading = True
        self.framing_view.set_sky_cutout(self._active_cutout, loading=True, survey_id=survey_id)
        self._cutout_debounce.start()

    def _start_sky_cutout_fetch(self):
        if self._closing:
            return
        sel_obj = next((x for x in self.planned_targets if x["id"] == self.selected_id), None)
        _, opt, _ = self._get_optics_state()
        survey_id = opt.get("sky_survey") or "dss2_color"
        if not sel_obj or survey_id == "off":
            return

        ra0 = float(sel_obj["ra_deg"])
        dec0 = float(sel_obj["dec_deg"])
        span_deg = self.framing_view.current_span_deg()
        bucket_fov = sp.select_cutout_fov_bucket(span_deg)
        q_ra = round(ra0 % 360.0, 3)
        q_dec = round(max(-89.9, min(89.9, dec0)), 3)
        cache_key = (survey_id, q_ra, q_dec, bucket_fov)
        if cache_key in self._cutout_cache:
            self._active_cutout = self._cutout_cache[cache_key]
            self._cutout_loading = False
            self._refresh_dome_and_chart()
            return

        from nebulocity_qt_ui import AsyncWorker
        req_tok = self._cutout_req_token
        w = AsyncWorker(sp.fetch_sky_survey_cutout, ra0, dec0, span_deg, survey_id, 600)
        self._workers.add(w)

        def _done(res):
            self._workers.discard(w)
            if self._closing or req_tok != self._cutout_req_token:
                return
            self._cutout_loading = False
            if res and res.get("ok") and res.get("bytes"):
                pix = QPixmap()
                if pix.loadFromData(res["bytes"]):
                    cut_entry = {
                        "pixmap": pix,
                        "ra_deg": float(res["ra_deg"]),
                        "dec_deg": float(res["dec_deg"]),
                        "fov_deg": float(res["fov_deg"]),
                        "survey_id": str(res["survey_id"]),
                    }
                    if len(self._cutout_cache) >= 48:
                        self._cutout_cache.pop(next(iter(self._cutout_cache)))
                    self._cutout_cache[cache_key] = cut_entry
                    self._active_cutout = cut_entry
            self._refresh_dome_and_chart()

        def _err(_msg):
            self._workers.discard(w)
            if self._closing or req_tok != self._cutout_req_token:
                return
            self._cutout_loading = False
            self.framing_view.set_sky_cutout(self._active_cutout, loading=False, survey_id=survey_id)

        w.signals.finished.connect(_done)
        w.signals.error.connect(_err)
        self._cutout_pool.start(w)

    def _current_preview_utc(self):
        if not self.night_info or not self.night_info.get("dark_times_utc"):
            return datetime.utcnow()
        times = self.night_info["dark_times_utc"]
        idx = max(0, min(len(times) - 1, self.sl_time.value()))
        return times[idx]

    def _on_time_scrubbed(self):
        cur_utc = self._current_preview_utc()
        tz_delta = timedelta(hours=float((self.night_info or {}).get("tz_offset_hours", 0.0)))
        self.lbl_scrub_time.setText((cur_utc + tz_delta).strftime("%H:%M"))
        self._refresh_dome_and_chart()

    def _toggle_play(self):
        if self._play_timer.isActive():
            self._play_timer.stop()
            self.btn_play.setText("Play")
        else:
            self._play_timer.start()
            self.btn_play.setText("Pause")

    def _advance_scrubber(self):
        nxt = self.sl_time.value() + 1
        if nxt > self.sl_time.maximum():
            nxt = self.sl_time.minimum()
        self.sl_time.setValue(nxt)

    def _jump_to_now(self):
        if not self.night_info or not self.night_info.get("dark_times_utc"):
            return
        now_utc = datetime.utcnow()
        times = self.night_info["dark_times_utc"]
        best_i = min(range(len(times)), key=lambda i: abs((times[i] - now_utc).total_seconds()))
        self.sl_time.setValue(best_i)

    def _refresh_dome_and_chart(self):
        if not self.night_info:
            return
        cfg = self._current_planner_cfg()
        _, opt, rig = self._get_optics_state()
        survey_id = opt.get("sky_survey") or "dss2_color"
        cur_utc = self._current_preview_utc()
        tz_delta = timedelta(hours=float(self.night_info.get("tz_offset_hours", 0.0)))
        self.lbl_scrub_time.setText((cur_utc + tz_delta).strftime("%H:%M"))

        vis_ids = {t["id"] for t in self.filtered_targets[:120]}
        scene_args = (
            self.planned_targets,
            vis_ids,
            cfg.get("horizon_profile"),
            float(cfg.get("min_alt_deg") or 20.0),
            self.night_info,
            float(cfg.get("lat") or 40.7128),
            float(cfg.get("lon") or -74.0060),
            cur_utc,
        )
        scene_kw = {
            "selected_id": self.selected_id,
            "optics_rig": rig,
            "show_fov": bool(opt.get("show_fov", True)),
            "pa_deg": float(opt.get("pa_deg") or 0.0),
            "sky_cutout": self._active_cutout if survey_id != "off" else None,
        }
        self.dome.set_scene(*scene_args, **scene_kw)
        self.framing_view.set_scene(
            *scene_args,
            **scene_kw,
            cutout_loading=self._cutout_loading,
            survey_id=survey_id,
        )
        sel_obj = next((t for t in self.planned_targets if t["id"] == self.selected_id), None)
        self.alt_chart.set_data(sel_obj, self.night_info, float(cfg.get("min_alt_deg") or 20.0), cur_utc)

    def _render_detail_card(self):
        t = next((x for x in self.planned_targets if x["id"] == self.selected_id), None)
        if not t:
            self.lbl_det_title.setText("No target selected")
            self.lbl_det_meta.setText("")
            self.lbl_det_optics.setText("")
            self.lbl_det_comm.setText("")
            return
        cats = ", ".join(t.get("catalogs") or [])
        diam_arcmin = float(t.get("radius_deg") or 0.5) * 120.0
        self.lbl_det_title.setText(f"{t['name']}" + (f"  [{cats}]" if cats else ""))
        self.lbl_det_meta.setText(
            f"{t['type']} in {t['constellation']}  •  RA {t['ra_deg']:.3f}°, Dec {t['dec_deg']:+.3f}°  •  "
            f"Size: ~{diam_arcmin:.0f}'  •  Clear Window: {t['best_window_str']} ({t['clear_minutes']} min)  •  "
            f"Peak Alt: {t['max_clear_alt_deg']}°  •  Moon Sep: {t['moon_sep_deg']}°"
        )
        _, opt, rig = self._get_optics_state()
        m = sp.compute_fov_metrics(rig)
        pa = float(opt.get("pa_deg") or 0.0)
        fit_w = (diam_arcmin / max(1.0, m["fov_w_arcmin"])) * 100.0
        fit_h = (diam_arcmin / max(1.0, m["fov_h_arcmin"])) * 100.0
        max_fill = max(fit_w, fit_h)
        if max_fill > 105.0:
            fit_note = f"Mosaic recommended (~{fit_w:.0f}%×{fit_h:.0f}% of frame)"
        elif max_fill >= 25.0:
            fit_note = f"Fits cleanly (~{fit_w:.0f}%×{fit_h:.0f}% of frame)"
        else:
            fit_note = f"Widefield / Small target (~{fit_w:.0f}%×{fit_h:.0f}% of frame)"
        self.lbl_det_optics.setText(
            f"Rig: {rig['name']} ({m['eff_focal_mm']:.0f}mm)  •  "
            f"FOV: {m['fov_deg_label']} ({m['fov_arcmin_label']})  •  {m['scale_label']}  •  "
            f"Polar (EQ) PA {pa:.0f}°  •  {fit_note}"
        )
        ucap = t.get("user_capture")
        ccap = t.get("community_capture")
        u_txt = (
            f"Your Captures: {ucap['session_count']} local session(s), {ucap['web_count']} on Nebulocity ({ucap['total_formatted']})"
            if ucap else "Your Captures: None yet"
        )
        if ccap:
            users_str = ", ".join(ccap.get("users") or [])
            c_txt = f"Community Captures on Nebulocity: {ccap['count']} observation(s) by {users_str}"
        else:
            c_txt = "Community Captures on Nebulocity: 0 (Uncaptured Community Target!)"
        self.lbl_det_comm.setText(f"{u_txt}   |   {c_txt}")

    def _copy_selected_coords(self):
        t = next((x for x in self.planned_targets if x["id"] == self.selected_id), None)
        if t:
            QApplication.clipboard().setText(f"{t['ra_deg']:.4f}, {t['dec_deg']:+.4f}")

    def _open_selected_on_web(self):
        t = next((x for x in self.planned_targets if x["id"] == self.selected_id), None)
        base = (self.backend.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
        if t:
            q = (t.get("catalogs") or [t["name"]])[0]
            import urllib.parse
            webbrowser.open(f"{base}/?search={urllib.parse.quote(q)}")
        else:
            webbrowser.open(base)
