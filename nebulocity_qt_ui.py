#!/usr/bin/env python3
"""
Nebulocity Desktop Session & Pipeline Manager — Native PySide6 UI
=================================================================
Pure-Python Qt GUI replacing the legacy Edge/HTML/JS wrapper while
preserving every workflow feature and the deep-space dark theme.
"""

import os
import io
import sys
import json
import webbrowser
from functools import partial

try:
    from PIL import Image, ImageOps
    HAS_PIL = True
except ImportError:
    Image = None
    ImageOps = None
    HAS_PIL = False

from photo_aligner import align_photo_pair, has_sky_orientation

from PySide6.QtCore import (
    Qt, QSize, QTimer, QObject, Signal, Slot, QRunnable, QThreadPool, QEvent, QRect
)
from PySide6.QtGui import (
    QPixmap, QImage, QPainter, QPen, QBrush, QIcon, QAction, QColor, QFont, QCursor, QPalette, QShortcut, QKeySequence
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton,
    QLineEdit, QComboBox, QCheckBox, QProgressBar, QScrollArea,
    QVBoxLayout, QHBoxLayout, QGridLayout, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
    QHeaderView, QAbstractItemView, QSlider, QListWidget, QListWidgetItem,
    QSplitter, QDialog, QFileDialog, QMessageBox, QMenu, QSizePolicy,
    QButtonGroup, QToolButton, QPlainTextEdit
)

from sky_planner_ui import SkyPlannerWidget


DARK_QSS = """
QWidget {
    background-color: #07080d;
    color: #e2e8f0;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog {
    background-color: #07080d;
}
QLabel, QCheckBox, QSlider {
    background-color: transparent;
}
QWidget#qt_scrollarea_viewport {
    background-color: transparent;
}
QScrollArea {
    border: none;
    background: transparent;
}
QScrollBar:vertical {
    background: #0b0e17;
    width: 10px;
    margin: 0;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #1e293b;
    min-height: 28px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #334155;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: #0b0e17;
    height: 10px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #1e293b;
    min-width: 28px;
    border-radius: 5px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

/* Header & Panels */
#AppHeader {
    background-color: #0b0f19;
    border-bottom: 1px solid rgba(148, 163, 184, 0.16);
}
#KpiBanner {
    background-color: rgba(7, 8, 13, 0.96);
    border-bottom: 1px solid rgba(148, 163, 184, 0.14);
}
#Sidebar {
    background-color: #0b0f19;
    border-right: 1px solid rgba(148, 163, 184, 0.14);
}
#InspectorDock {
    background-color: #0b0f19;
    border-left: 1px solid rgba(148, 163, 184, 0.14);
}
#CenterToolbar {
    background-color: #0b0e17;
    border-bottom: 1px solid rgba(148, 163, 184, 0.14);
}
#AuthBanner {
    background-color: rgba(245, 158, 11, 0.14);
    border-bottom: 1px solid rgba(245, 158, 11, 0.38);
}

/* Buttons */
QPushButton {
    background-color: #131926;
    color: #e2e8f0;
    border: 1px solid rgba(148, 163, 184, 0.24);
    border-radius: 7px;
    padding: 6px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #1b2336;
    border-color: rgba(34, 211, 238, 0.55);
}
QPushButton:disabled {
    color: #64748b;
    background-color: #0c101a;
    border-color: rgba(148, 163, 184, 0.10);
}
QPushButton[variant="primary"] {
    background-color: #0d9488;
    border-color: #14b8a6;
    color: #ffffff;
}
QPushButton[variant="primary"]:hover {
    background-color: #14b8a6;
}
QPushButton[variant="primary"]:disabled {
    background-color: #113a38;
    border-color: rgba(20, 184, 166, 0.2);
    color: #64748b;
}
QPushButton[variant="accent"] {
    background-color: rgba(56, 189, 248, 0.16);
    border-color: rgba(56, 189, 248, 0.45);
    color: #38bdf8;
}
QPushButton[variant="accent"]:hover {
    background-color: rgba(56, 189, 248, 0.26);
}
QPushButton[variant="accent"]:disabled {
    background-color: #0c101a;
    border-color: rgba(148, 163, 184, 0.1);
    color: #64748b;
}
QPushButton[variant="upload"] {
    background-color: rgba(16, 185, 129, 0.20);
    border-color: rgba(16, 185, 129, 0.52);
    color: #34d399;
}
QPushButton[variant="upload"]:hover {
    background-color: rgba(16, 185, 129, 0.30);
}
QPushButton[variant="upload"]:disabled {
    background-color: #0c101a;
    border-color: rgba(148, 163, 184, 0.1);
    color: #64748b;
}
QPushButton[variant="danger"] {
    background-color: transparent;
    border-color: rgba(239, 68, 68, 0.45);
    color: #f87171;
}
QPushButton[variant="danger"]:hover {
    background-color: rgba(239, 68, 68, 0.14);
}
QPushButton[variant="tab"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 6px 12px;
    color: #94a3b8;
}
QPushButton[variant="tab"]:hover {
    color: #e2e8f0;
    background-color: rgba(255, 255, 255, 0.05);
}
QPushButton[variant="tab"]:checked {
    background-color: rgba(20, 184, 166, 0.18);
    border-color: rgba(20, 184, 166, 0.55);
    color: #2dd4bf;
}
QPushButton[variant="chip"] {
    text-align: left;
    background-color: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 7px;
    padding: 6px 10px;
    font-size: 12px;
    color: #cbd5e1;
}
QPushButton[variant="chip"]:hover {
    border-color: rgba(45, 212, 191, 0.5);
}
QPushButton[variant="chip"]:checked {
    background-color: rgba(20, 184, 166, 0.2);
    border-color: #14b8a6;
    color: #2dd4bf;
}
#StateFilterBar {
    background-color: rgba(15, 23, 42, 0.72);
    border-bottom: 1px solid rgba(148, 163, 184, 0.14);
}
QPushButton[variant="statechip"] {
    background-color: rgba(30, 41, 59, 0.55);
    border: 1.5px solid rgba(148, 163, 184, 0.22);
    border-radius: 8px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 700;
    color: #cbd5e1;
}
QPushButton[variant="statechip"]:hover {
    background-color: rgba(30, 41, 59, 0.85);
    border-color: rgba(148, 163, 184, 0.45);
}
QPushButton[variant="statechip"][statekey="ALL"] { color: #2dd4bf; }
QPushButton[variant="statechip"][statekey="ALL"]:checked {
    background-color: rgba(45, 212, 191, 0.14);
    border-color: #2dd4bf;
}
QPushButton[variant="statechip"][statekey="RAW"] { color: #fbbf24; }
QPushButton[variant="statechip"][statekey="RAW"]:checked {
    background-color: rgba(251, 191, 36, 0.14);
    border-color: #fbbf24;
}
QPushButton[variant="statechip"][statekey="STACKED"] { color: #38bdf8; }
QPushButton[variant="statechip"][statekey="STACKED"]:checked {
    background-color: rgba(56, 189, 248, 0.14);
    border-color: #38bdf8;
}
QPushButton[variant="statechip"][statekey="EDITS"] { color: #a5b4fc; }
QPushButton[variant="statechip"][statekey="EDITS"]:checked {
    background-color: rgba(165, 180, 252, 0.14);
    border-color: #a5b4fc;
}

/* Inputs & Combos */
QLineEdit, QComboBox, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QDateEdit {
    background-color: #0a0d16;
    border: 1px solid rgba(148, 163, 184, 0.24);
    border-radius: 6px;
    padding: 5px 9px;
    color: #f1f5f9;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus {
    border-color: #22d3ee;
}
QAbstractSpinBox QLineEdit {
    background-color: transparent;
    border: none;
    padding: 0px;
    color: #f1f5f9;
}
QListWidget {
    background-color: #0a0d16;
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 6px;
    padding: 4px;
    color: #f1f5f9;
    outline: none;
}
QListWidget::item {
    padding: 7px 10px;
    border-radius: 5px;
    color: #e2e8f0;
}
QListWidget::item:hover {
    background-color: rgba(255, 255, 255, 0.06);
}
QListWidget::item:selected {
    background-color: rgba(20, 184, 166, 0.24);
    border: 1px solid rgba(45, 212, 191, 0.5);
    color: #ffffff;
}
QCalendarWidget QWidget {
    alternate-background-color: #0e1320;
    background-color: #0a0d16;
    color: #e2e8f0;
}
QCalendarWidget QAbstractItemView {
    background-color: #0a0d16;
    color: #e2e8f0;
    selection-background-color: #0d9488;
    selection-color: #ffffff;
}
QComboBox QAbstractItemView {
    background-color: #0e121d;
    border: 1px solid #334155;
    selection-background-color: #0d9488;
    color: #f1f5f9;
}
QCheckBox {
    spacing: 8px;
    color: #cbd5e1;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid rgba(148, 163, 184, 0.4);
    background-color: #0a0d16;
}
QCheckBox::indicator:checked {
    background-color: #14b8a6;
    border-color: #2dd4bf;
}

/* Cards */
#KpiCard {
    background-color: #0e1320;
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 10px;
}
#KpiCard:hover {
    border-color: rgba(34, 211, 238, 0.55);
    background-color: #121829;
}
#SessionCard {
    background-color: #0e1320;
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 10px;
}
#SessionCard:hover {
    border-color: rgba(45, 212, 191, 0.55);
}
#SessionCard[selected="true"] {
    border: 2px solid #22d3ee;
    background-color: #111a2c;
}
#SessionCard[combined="true"] {
    border: 1.5px solid rgba(168, 85, 247, 0.65);
    background-color: #161129;
}
#SessionCard[combined="true"][selected="true"] {
    border: 2px solid #c084fc;
}

/* Boxes */
#SectionBox {
    background-color: #0e1320;
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 8px;
}
#MetaCell {
    background-color: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 6px;
}

/* Tables & Trees */
QTableWidget, QTreeWidget {
    background-color: #080b12;
    alternate-background-color: #0c101b;
    gridline-color: rgba(148, 163, 184, 0.09);
    border: none;
    selection-background-color: rgba(20, 184, 166, 0.24);
    selection-color: #ffffff;
    outline: none;
}
QHeaderView::section {
    background-color: #0d121f;
    color: #2dd4bf;
    padding: 7px 8px;
    border: none;
    border-bottom: 1px solid rgba(148, 163, 184, 0.22);
    font-weight: 700;
    font-size: 11px;
    text-transform: uppercase;
}
QHeaderView::section:hover {
    background-color: #131b2e;
    color: #5eead4;
}
QTableWidget::item, QTreeWidget::item {
    padding: 6px 8px;
}

QProgressBar {
    background-color: rgba(255, 255, 255, 0.08);
    border: none;
    border-radius: 5px;
    height: 10px;
    text-align: center;
}
QProgressBar::chunk {
    background-color: #14b8a6;
    border-radius: 5px;
}
QMenu {
    background-color: #0e1320;
    border: 1px solid rgba(148, 163, 184, 0.28);
    padding: 4px;
}
QMenu::item {
    padding: 6px 16px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: rgba(20, 184, 166, 0.24);
}
"""


def pill_style(kind):
    palettes = {
        "UPLOADED_SESSION": ("#34d399", "rgba(6, 78, 59, 0.78)", "rgba(16, 185, 129, 0.5)"),
        "UPLOADED_MANUAL": ("#34d399", "rgba(6, 78, 59, 0.78)", "rgba(16, 185, 129, 0.5)"),
        "ALL_UPLOADED": ("#34d399", "rgba(6, 78, 59, 0.78)", "rgba(16, 185, 129, 0.5)"),
        "TARGET_ON_SITE": ("#38bdf8", "rgba(12, 74, 110, 0.78)", "rgba(56, 189, 248, 0.5)"),
        "PARTIAL": ("#38bdf8", "rgba(12, 74, 110, 0.78)", "rgba(56, 189, 248, 0.5)"),
        "NOT_UPLOADED": ("#fbbf24", "rgba(120, 53, 15, 0.80)", "rgba(245, 158, 11, 0.55)"),
        "MISSING": ("#fbbf24", "rgba(120, 53, 15, 0.80)", "rgba(245, 158, 11, 0.55)"),
        "3_EDITED": ("#e9d5ff", "rgba(107, 33, 168, 0.78)", "rgba(192, 132, 252, 0.55)"),
        "EDITED": ("#e9d5ff", "rgba(107, 33, 168, 0.78)", "rgba(192, 132, 252, 0.55)"),
        "2_STACKED": ("#38bdf8", "rgba(12, 74, 110, 0.78)", "rgba(56, 189, 248, 0.5)"),
        "STACKED": ("#38bdf8", "rgba(12, 74, 110, 0.78)", "rgba(56, 189, 248, 0.5)"),
        "COMBINED": ("#c084fc", "rgba(88, 28, 135, 0.72)", "rgba(168, 85, 247, 0.55)"),
        "STARRED": ("#fbbf24", "rgba(120, 53, 15, 0.85)", "rgba(251, 191, 36, 0.65)"),
        "REFERENCE": ("#22d3ee", "rgba(8, 51, 68, 0.85)", "rgba(34, 211, 238, 0.55)"),
        "MATCH": ("#34d399", "rgba(6, 78, 59, 0.85)", "rgba(16, 185, 129, 0.55)"),
        "SLIGHT_ROTATION": ("#fbbf24", "rgba(120, 53, 15, 0.85)", "rgba(245, 158, 11, 0.55)"),
        "ROTATED": ("#fb923c", "rgba(124, 45, 18, 0.85)", "rgba(249, 115, 22, 0.55)"),
        "FLIPPED": ("#f87171", "rgba(127, 29, 29, 0.85)", "rgba(239, 68, 68, 0.55)"),
        "UNRESOLVED": ("#94a3b8", "rgba(30, 41, 59, 0.85)", "rgba(148, 163, 184, 0.35)"),
        "INCOMPLETE": ("#94a3b8", "rgba(30, 41, 59, 0.85)", "rgba(148, 163, 184, 0.30)"),
        "IGNORED": ("#94a3b8", "rgba(30, 41, 59, 0.85)", "rgba(148, 163, 184, 0.30)"),
    }
    fg, bg, border = palettes.get(kind, ("#cbd5e1", "rgba(15, 23, 42, 0.85)", "rgba(148, 163, 184, 0.3)"))
    return (
        f"color: {fg}; background-color: {bg}; border: 1px solid {border}; "
        f"border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
    )


def make_pill(text, kind="INCOMPLETE"):
    lbl = QLabel(text)
    lbl.setStyleSheet(pill_style(kind))
    lbl.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return lbl


# ---------------------------------------------------------------------------
# Background Workers & Async Thumbnail Loader
# ---------------------------------------------------------------------------

class WorkerSignals(QObject):
    finished = Signal(object)
    error = Signal(str)


class AsyncWorker(QRunnable):
    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.setAutoDelete(False)
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()

    @Slot()
    def run(self):
        try:
            res = self.fn(*self.args, **self.kwargs)
            try:
                self.signals.finished.emit(res)
            except RuntimeError:
                pass
        except Exception as e:
            try:
                self.signals.error.emit(str(e))
            except RuntimeError:
                pass


class ThumbManager(QObject):
    ready = Signal(str, QPixmap)

    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.cache = {}      # cache_key -> QPixmap
        self.pending = set()
        self._workers = set()
        self.pool = QThreadPool.globalInstance()

    def clear(self):
        self.cache.clear()
        self.pending.clear()

    def get_session_pixmap(self, session, max_dim=480, prefer_edits=True):
        sk = session["session_key"]
        prefix = "s" if prefer_edits else "sr"
        ck = f"{prefix}|{sk}|{max_dim}"
        if ck in self.cache:
            return self.cache[ck]

        if prefer_edits:
            src = self.backend.get_tile_preview_source(session)
            if src:
                self._enqueue(ck, (src[0], src[1], max_dim))
            return None

        preview_p = self.backend.get_preview_path(session)
        if preview_p and os.path.isfile(preview_p):
            self._enqueue(ck, ("file", preview_p, max_dim))
            return None

        fits_p = self.backend.orientation_analyzer.get_representative_fits(session)
        if fits_p and os.path.isfile(fits_p):
            self._enqueue(ck, ("fits", fits_p, max_dim))
        return None

    def get_edited_pixmap(self, edited, max_dim=480):
        ek = edited["edited_key"]
        ck = f"e|{ek}|{max_dim}"
        if ck in self.cache:
            return self.cache[ck]
        p = edited.get("preview_path")
        if p and os.path.isfile(p):
            self._enqueue(ck, ("file", p, max_dim))
            return None
        fp = edited.get("file_path")
        if fp and os.path.isfile(fp):
            fl = fp.lower()
            if fl.endswith((".fits", ".fit", ".fts")):
                self._enqueue(ck, ("fits", fp, max_dim))
            elif fl.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp")):
                self._enqueue(ck, ("file", fp, max_dim))
        return None

    def _enqueue(self, ck, spec):
        if ck in self.pending:
            return
        self.pending.add(ck)

        def _load():
            kind, path, max_dim = spec
            if kind == "file":
                img = QImage(path)
                if img.isNull():
                    return None
                if max(img.width(), img.height()) > max_dim:
                    img = img.scaled(max_dim, max_dim, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                return img
            jpeg_bytes = self.backend.render_fits_thumbnail(path, max_dim=max_dim)
            if not jpeg_bytes:
                return None
            img = QImage.fromData(jpeg_bytes, "JPEG")
            return None if img.isNull() else img

        w = AsyncWorker(_load)
        self._workers.add(w)

        def _done(img):
            self._workers.discard(w)
            self.pending.discard(ck)
            if img is not None:
                if len(self.cache) > 250:
                    self.cache.clear()
                pix = QPixmap.fromImage(img)
                self.cache[ck] = pix
                self.ready.emit(ck, pix)

        def _err(_msg):
            self._workers.discard(w)
            self.pending.discard(ck)

        w.signals.finished.connect(_done)
        w.signals.error.connect(_err)
        self.pool.start(w)


def _apply_cover_pixmap(lbl, pix):
    if pix is None or pix.isNull():
        return
    w = lbl.width()
    h = lbl.height()
    if w < 10 or h < 10:
        return
    scaled = pix.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x = max(0, (scaled.width() - w) // 2)
    y = max(0, (scaled.height() - h) // 2)
    lbl.setPixmap(scaled.copy(x, y, min(w, scaled.width()), min(h, scaled.height())))


def _make_card_label(text, style, bold=False):
    lbl = QLabel(text)
    lbl.setStyleSheet(style)
    lbl.setMinimumWidth(0)
    lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    lbl.setToolTip(str(text))
    return lbl


def _wrap_breakable(text):
    return str(text).replace("\\", "\\\u200b").replace("/", "/\u200b").replace("_", "_\u200b")


# ---------------------------------------------------------------------------
# Clickable Cards & Inspector Helpers
# ---------------------------------------------------------------------------

class KpiCard(QFrame):
    clicked = Signal()

    def __init__(self, title_label, accent="#2dd4bf", parent=None):
        super().__init__(parent)
        self.setObjectName("KpiCard")
        self.setCursor(QCursor(Qt.PointingHandCursor))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        self.val_lbl = QLabel("—")
        self.val_lbl.setStyleSheet(f"font-size: 20px; font-weight: 800; color: {accent}; background: transparent;")
        self.sub_lbl = _make_card_label(title_label, "font-size: 11px; color: #94a3b8; background: transparent;")
        lay.addWidget(self.val_lbl)
        lay.addWidget(self.sub_lbl)

    def set_value(self, val_str, sub_str=None):
        self.val_lbl.setText(str(val_str))
        if sub_str is not None:
            self.sub_lbl.setText(sub_str)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class SessionCard(QFrame):
    selected = Signal(str)
    activated = Signal(str)

    def __init__(self, session, thumb_mgr, is_selected=False, parent=None):
        super().__init__(parent)
        self.session_key = session["session_key"]
        self.thumb_key = f"s|{self.session_key}|480"
        self._raw_pix = None
        self.setObjectName("SessionCard")
        self.setProperty("selected", "true" if is_selected else "false")
        self.setProperty("combined", "true" if session.get("is_combined") else "false")
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(200)
        self.setMaximumWidth(320)
        self.setFixedHeight(318)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top preview area
        self.thumb_wrap = QFrame()
        self.thumb_wrap.setMinimumWidth(1)
        self.thumb_wrap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.thumb_wrap.setFixedHeight(168)
        self.thumb_wrap.setStyleSheet(
            "background-color: #04060a; border-top-left-radius: 9px; border-top-right-radius: 9px;"
        )
        tlay = QVBoxLayout(self.thumb_wrap)
        tlay.setContentsMargins(0, 0, 0, 0)
        self.thumb_lbl = QLabel("No Image")
        self.thumb_lbl.setMinimumSize(1, 1)
        self.thumb_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.thumb_lbl.setAlignment(Qt.AlignCenter)
        self.thumb_lbl.setStyleSheet("color: #64748b; font-size: 11px; background: transparent;")
        tlay.addWidget(self.thumb_lbl)
        root.addWidget(self.thumb_wrap)

        # Card body
        body = QWidget()
        body.setMinimumWidth(0)
        body.setStyleSheet("background: transparent;")
        blay = QVBoxLayout(body)
        blay.setContentsMargins(10, 8, 10, 8)
        blay.setSpacing(4)

        badges_row = QHBoxLayout()
        badges_row.setContentsMargins(0, 0, 0, 0)
        badges_row.setSpacing(4)
        badges_row.addWidget(make_pill(session["pipeline_label"], _stage_to_kind(session["pipeline_stage"])))
        badges_row.addStretch(1)
        badges_row.addWidget(make_pill(session["status_short"], session["match_status"]))
        blay.addLayout(badges_row)

        eds_list = session.get("linked_edited_files") or []
        ws_list = session.get("linked_wizardstacks") or []
        if session.get("is_combined") or session.get("part_of_combined") or len(eds_list) > 1 or len(ws_list) > 1:
            comb_row = QHBoxLayout()
            comb_row.setContentsMargins(0, 0, 0, 0)
            comb_row.setSpacing(4)
            if session.get("is_combined"):
                cnt = session.get("constituent_count") or len(session.get("constituent_sessions") or []) or 2
                comb_row.addWidget(make_pill(f"Combined ({cnt} Sessions)", "COMBINED"))
            if session.get("part_of_combined"):
                comb_row.addWidget(make_pill("In Combined Stack", "COMBINED"))
            if len(eds_list) > 1:
                comb_row.addWidget(make_pill(f"{len(eds_list)} Edits", "3_EDITED"))
            if len(ws_list) > 1:
                comb_row.addWidget(make_pill(f"{len(ws_list)} Stacks", "2_STACKED"))
            comb_row.addStretch(1)
            blay.addLayout(comb_row)

        title = _make_card_label(
            session["display_name"],
            "font-weight: 700; font-size: 13px; color: #f8fafc; background: transparent;",
        )
        blay.addWidget(title)

        meta1 = QHBoxLayout()
        meta1.setContentsMargins(0, 0, 0, 0)
        l_date = _make_card_label(
            f"{session['date_iso']} • {session['session_kind']}",
            "font-size: 11px; color: #94a3b8; background: transparent;",
        )
        l_int = QLabel(session["integration_formatted"])
        l_int.setMinimumWidth(0)
        l_int.setStyleSheet("font-size: 11px; font-weight: 700; color: #2dd4bf; background: transparent;")
        meta1.addWidget(l_date, 1)
        meta1.addWidget(l_int)
        blay.addLayout(meta1)

        l_subs = _make_card_label(
            f"{session['shots_stacked']}/{session['shots_taken']} frames • {session['filter']}",
            "font-size: 11px; color: #94a3b8; background: transparent;",
        )
        blay.addWidget(l_subs)

        footer_text, footer_color = _session_footer_summary(session)
        l_foot = _make_card_label(
            footer_text,
            f"font-size: 11px; color: {footer_color}; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 4px; background: transparent;",
        )
        blay.addWidget(l_foot)
        blay.addStretch(1)
        root.addWidget(body)

        pix = thumb_mgr.get_session_pixmap(session, 480)
        if pix:
            self.set_thumb(pix)

    def set_thumb(self, pix):
        self._raw_pix = pix
        if self.thumb_lbl.isVisible():
            _apply_cover_pixmap(self.thumb_lbl, pix)

    def showEvent(self, event):
        super().showEvent(event)
        if self._raw_pix is not None:
            _apply_cover_pixmap(self.thumb_lbl, self._raw_pix)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._raw_pix is not None:
            _apply_cover_pixmap(self.thumb_lbl, self._raw_pix)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.selected.emit(self.session_key)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.activated.emit(self.session_key)
        super().mouseDoubleClickEvent(event)


class EditedCard(QFrame):
    selected = Signal(str)
    activated = Signal(str)
    upload_clicked = Signal(str)

    def __init__(self, edited, thumb_mgr, is_selected=False, parent=None):
        super().__init__(parent)
        self.edited_key = edited["edited_key"]
        self.thumb_key = f"e|{self.edited_key}|480"
        self._raw_pix = None
        self.setObjectName("SessionCard")
        self.setProperty("selected", "true" if is_selected else "false")
        self.setProperty("combined", "true" if edited.get("is_combined") else "false")
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(200)
        self.setMaximumWidth(320)
        self.setFixedHeight(296)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.thumb_wrap = QFrame()
        self.thumb_wrap.setMinimumWidth(1)
        self.thumb_wrap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.thumb_wrap.setFixedHeight(168)
        self.thumb_wrap.setStyleSheet(
            "background-color: #04060a; border-top-left-radius: 9px; border-top-right-radius: 9px;"
        )
        tlay = QVBoxLayout(self.thumb_wrap)
        tlay.setContentsMargins(0, 0, 0, 0)
        self.thumb_lbl = QLabel("No Preview")
        self.thumb_lbl.setMinimumSize(1, 1)
        self.thumb_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.thumb_lbl.setAlignment(Qt.AlignCenter)
        self.thumb_lbl.setStyleSheet("color: #64748b; font-size: 11px; background: transparent;")
        tlay.addWidget(self.thumb_lbl)
        root.addWidget(self.thumb_wrap)

        body = QWidget()
        body.setMinimumWidth(0)
        body.setStyleSheet("background: transparent;")
        blay = QVBoxLayout(body)
        blay.setContentsMargins(10, 8, 10, 8)
        blay.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        if edited.get("is_combined"):
            top_row.addWidget(make_pill(edited.get("combined_label") or "Combined Edit", "COMBINED"))
        top_row.addStretch(1)
        top_row.addWidget(make_pill(edited["status_short"], edited["match_status"]))
        blay.addLayout(top_row)

        title = _make_card_label(
            edited["display_name"],
            "font-weight: 700; font-size: 13px; color: #f8fafc; background: transparent;",
        )
        blay.addWidget(title)

        fn_lbl = _make_card_label(
            f"Edited: {edited['filename']} ({edited['target_subfolder']})",
            "font-size: 11px; color: #a5b4fc; background: transparent;",
        )
        blay.addWidget(fn_lbl)

        sub_lbl = _make_card_label(
            f"{edited.get('session_date_label') or edited['date_iso']} • {edited['integration_formatted']}",
            "font-size: 11px; color: #94a3b8; background: transparent;",
        )
        blay.addWidget(sub_lbl)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 4, 0, 0)
        web_items = edited.get("matched_web_items") or []
        if web_items:
            w_lbl = _make_card_label(
                f"Web: {web_items[0].get('filename', 'Uploaded')}",
                "font-size: 11px; color: #34d399; background: transparent;",
            )
            foot.addWidget(w_lbl, 1)
        else:
            w_lbl = _make_card_label(
                "Ready to upload",
                "font-size: 11px; color: #fbbf24; background: transparent;",
            )
            foot.addWidget(w_lbl, 1)
            up_btn = QPushButton("Upload")
            up_btn.setProperty("variant", "upload")
            up_btn.setStyleSheet("padding: 3px 9px; font-size: 11px;")
            up_btn.clicked.connect(lambda: self.upload_clicked.emit(self.edited_key))
            foot.addWidget(up_btn)
        blay.addLayout(foot)
        blay.addStretch(1)
        root.addWidget(body)

        pix = thumb_mgr.get_edited_pixmap(edited, 480)
        if pix:
            self.set_thumb(pix)

    def set_thumb(self, pix):
        self._raw_pix = pix
        if self.thumb_lbl.isVisible():
            _apply_cover_pixmap(self.thumb_lbl, pix)

    def showEvent(self, event):
        super().showEvent(event)
        if self._raw_pix is not None:
            _apply_cover_pixmap(self.thumb_lbl, self._raw_pix)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._raw_pix is not None:
            _apply_cover_pixmap(self.thumb_lbl, self._raw_pix)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.selected.emit(self.edited_key)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.activated.emit(self.edited_key)
        super().mouseDoubleClickEvent(event)


def _stage_to_kind(stage):
    return {
        "4_UPLOADED": "UPLOADED_SESSION",
        "3_EDITED": "TARGET_ON_SITE",
        "2_STACKED": "TARGET_ON_SITE",
        "1_RAW": "NOT_UPLOADED",
    }.get(stage, "INCOMPLETE")


def _session_footer_summary(s):
    web = s.get("matched_web_items") or []
    eds = s.get("linked_edited_files") or []
    ws = s.get("linked_wizardstacks") or []
    if web:
        ed_note = f" ({len(eds)} edits)" if len(eds) > 1 else ""
        return f"On Nebulocity{ed_note}: {web[0].get('filename', '')}", "#34d399"
    if eds:
        if len(eds) > 1:
            return f"Edited ({len(eds)} edits): {eds[0].get('filename', '')} — Ready to Upload", "#a5b4fc"
        return f"Edited: {eds[0].get('filename', '')} — Ready to Upload", "#a5b4fc"
    if ws:
        if len(ws) > 1:
            return f"Stacked ({len(ws)} stacks): {os.path.basename(ws[0])}", "#38bdf8"
        return f"Stacked: {os.path.basename(ws[0])}", "#38bdf8"
    return "Raw only — Ready for AstroStacker", "#fbbf24"


# ---------------------------------------------------------------------------
# Dialogs: Shot Lightbox, Auth, Settings, Combine & Orientations, Upload
# ---------------------------------------------------------------------------

class ShotLightboxDialog(QDialog):
    def __init__(self, title, caption, badge_text="", badge_kind="INCOMPLETE", pixmap=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title or "Shot Preview")
        self.resize(860, 680)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc;")
        head.addWidget(t_lbl, 1)
        if badge_text:
            head.addWidget(make_pill(badge_text, badge_kind))
        lay.addLayout(head)

        self.img_lbl = QLabel("Loading preview...")
        self.img_lbl.setAlignment(Qt.AlignCenter)
        self.img_lbl.setStyleSheet("background-color: #030508; border: 1px solid #1e293b; border-radius: 8px;")
        self.img_lbl.setMinimumSize(640, 480)
        lay.addWidget(self.img_lbl, 1)
        self._pix = pixmap
        if pixmap:
            self._update_scaled()

        foot = QHBoxLayout()
        c_lbl = QLabel(caption)
        c_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        c_lbl.setWordWrap(True)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        foot.addWidget(c_lbl, 1)
        foot.addWidget(close_btn)
        lay.addLayout(foot)

    def set_pixmap(self, pix):
        self._pix = pix
        self._update_scaled()

    def _update_scaled(self):
        if self._pix and not self._pix.isNull():
            scaled = self._pix.scaled(self.img_lbl.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.img_lbl.setPixmap(scaled)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_scaled()


class _SafeAsyncDialog(QDialog):
    """Base dialog tracking lifecycle state so background workers ignore closed windows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._closed = False
        self._workers = set()

    def _mark_closed(self):
        self._closed = True
        for attr in ("upd_timer", "poll_timer"):
            tmr = getattr(self, attr, None)
            if tmr is not None:
                try:
                    tmr.stop()
                except Exception:
                    pass

    def done(self, result):
        self._mark_closed()
        super().done(result)

    def closeEvent(self, event):
        self._mark_closed()
        super().closeEvent(event)


class _ZoomableImageView(QScrollArea):
    """Scrollable, zoomable & drag-pannable image canvas for full-resolution inspection."""

    zoom_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("background-color: #030508; border: 1px solid #1e293b; border-radius: 8px;")
        self._lbl = QLabel("Loading full-resolution image...")
        self._lbl.setAlignment(Qt.AlignCenter)
        self._lbl.setStyleSheet("color: #94a3b8; background: transparent;")
        self.setWidget(self._lbl)
        self._pix = None
        self._scale = 1.0
        self._fit_mode = True
        self._panning = False
        self._pan_start = None
        self._lbl.resize(600, 400)

    def set_pixmap(self, pix):
        self._pix = pix
        self._fit_mode = True
        self._render()

    def set_fit(self):
        self._fit_mode = True
        self._render()

    def set_zoom(self, scale):
        self._fit_mode = False
        self._scale = max(0.15, min(6.0, float(scale)))
        self._render()

    def zoom_by(self, factor):
        base = self._current_effective_scale()
        self.set_zoom(base * factor)

    def _current_effective_scale(self):
        if not self._pix or self._pix.isNull() or self._pix.width() <= 0:
            return 1.0
        if self._fit_mode:
            vp = self.viewport().size()
            if vp.width() < 20 or vp.height() < 20:
                return 1.0
            return min(vp.width() / float(self._pix.width()), vp.height() / float(self._pix.height()))
        return self._scale

    def _render(self):
        if not self._pix or self._pix.isNull():
            return
        scale = self._current_effective_scale()
        w = max(1, int(round(self._pix.width() * scale)))
        h = max(1, int(round(self._pix.height() * scale)))
        scaled = self._pix.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._lbl.setPixmap(scaled)
        self._lbl.resize(scaled.size())
        self.zoom_changed.emit(scale)

    def wheelEvent(self, event):
        if self._pix and not self._pix.isNull():
            delta = event.angleDelta().y()
            if delta != 0:
                self.zoom_by(1.18 if delta > 0 else (1.0 / 1.18))
                event.accept()
                return
        super().wheelEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._panning = True
            self._pan_start = event.position().toPoint()
            self.setCursor(QCursor(Qt.ClosedHandCursor))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._panning and self._pan_start is not None:
            cur = event.position().toPoint()
            diff = cur - self._pan_start
            self._pan_start = cur
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - diff.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - diff.y())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._panning:
            self._panning = False
            self.setCursor(QCursor(Qt.OpenHandCursor))
        super().mouseReleaseEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit_mode and self._pix is not None:
            self._render()


class _WipeCanvas(QWidget):
    """Split-wipe canvas separating Shot A (left) and Shot B (right)."""

    split_moved = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pix_a = None
        self._pix_b = None
        self._label_a = "Reference"
        self._label_b = "Comparison"
        self._split_pct = 50
        self._dragging = False
        self.setMinimumSize(520, 380)
        self.setCursor(QCursor(Qt.SplitHCursor))

    def set_data(self, pix_a, pix_b, label_a="Shot A", label_b="Shot B"):
        self._pix_a = pix_a
        self._pix_b = pix_b
        self._label_a = label_a
        self._label_b = label_b
        self.update()

    def set_split_pct(self, pct):
        self._split_pct = max(0, min(100, int(pct)))
        self.update()

    def _update_from_x(self, x):
        w = max(1, self.width())
        pct = max(0, min(100, int(round((x / float(w)) * 100.0))))
        if pct != self._split_pct:
            self._split_pct = pct
            self.split_moved.emit(pct)
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._update_from_x(event.position().x())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._update_from_x(event.position().x())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = False
        super().mouseReleaseEvent(event)

    def _draw_fit_pixmap(self, painter, pix, target_rect):
        if pix is None or pix.isNull():
            painter.setPen(QColor("#64748b"))
            painter.drawText(target_rect, Qt.AlignCenter, "Image Loading / Unavailable")
            return
        scaled = pix.scaled(target_rect.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x = target_rect.x() + (target_rect.width() - scaled.width()) // 2
        y = target_rect.y() + (target_rect.height() - scaled.height()) // 2
        painter.drawPixmap(x, y, scaled)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#030508"))
        r = self.rect().adjusted(6, 6, -6, -6)
        split_x = r.x() + int(round(r.width() * (self._split_pct / 100.0)))

        p.save()
        p.setClipRect(QRect(r.x(), r.y(), max(0, split_x - r.x()), r.height()))
        self._draw_fit_pixmap(p, self._pix_a, r)
        p.restore()

        p.save()
        p.setClipRect(QRect(split_x, r.y(), max(0, r.right() - split_x + 1), r.height()))
        self._draw_fit_pixmap(p, self._pix_b, r)
        p.restore()

        p.setPen(QPen(QColor("#2dd4bf"), 2))
        p.drawLine(split_x, r.y(), split_x, r.bottom())
        cy = r.y() + r.height() // 2
        p.setBrush(QColor("#0f172a"))
        p.drawEllipse(split_x - 10, cy - 10, 20, 20)

        p.setPen(QColor("#e2e8f0"))
        p.fillRect(r.x() + 8, r.y() + 8, 220, 22, QColor(10, 14, 24, 195))
        p.drawText(r.x() + 14, r.y() + 23, f"A: {self._label_a[:28]}")
        p.fillRect(r.right() - 228, r.y() + 8, 220, 22, QColor(10, 14, 24, 195))
        p.drawText(r.right() - 222, r.y() + 23, f"B: {self._label_b[:28]}")


class WebFullSizeDialog(_SafeAsyncDialog):
    """Full-resolution Web Catalog viewer with pan/zoom, starring, and multi-format download."""

    def __init__(self, backend, pool, web_item, on_download_cb=None, on_star_cb=None, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.pool = pool
        self.web_item = web_item
        self.on_download_cb = on_download_cb
        self.on_star_cb = on_star_cb

        title = web_item.get("title") or "Observation"
        uploader = web_item.get("uploaded_by") or "Astronomer"
        self.setWindowTitle(f"{title} — Full Size Preview (@{uploader})")
        self.resize(1180, 820)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        hdr = QHBoxLayout()
        t_lbl = QLabel(f"{title}  •  @{uploader}")
        t_lbl.setStyleSheet("font-size: 15px; font-weight: 700; color: #f8fafc;")
        self.lbl_zoom = make_pill("Fit", "INCOMPLETE")
        hdr.addWidget(t_lbl, 1)
        hdr.addWidget(self.lbl_zoom)
        lay.addLayout(hdr)

        self.viewer = _ZoomableImageView(self)
        self.viewer.zoom_changed.connect(lambda sc: self.lbl_zoom.setText(f"{int(round(sc * 100))}%"))
        lay.addWidget(self.viewer, 1)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        btn_fit = QPushButton("Fit")
        btn_100 = QPushButton("100%")
        btn_zo = QPushButton("Zoom -")
        btn_zi = QPushButton("Zoom +")
        btn_fit.clicked.connect(self.viewer.set_fit)
        btn_100.clicked.connect(lambda: self.viewer.set_zoom(1.0))
        btn_zo.clicked.connect(lambda: self.viewer.zoom_by(1.0 / 1.25))
        btn_zi.clicked.connect(lambda: self.viewer.zoom_by(1.25))
        for b in (btn_fit, btn_100, btn_zo, btn_zi):
            bar.addWidget(b)

        bar.addStretch(1)

        self.btn_star = QPushButton("★ Star")
        self.btn_star.clicked.connect(self._on_star_click)
        self._refresh_star_btn()
        bar.addWidget(self.btn_star)

        self.cb_fmt = QComboBox()
        for fval, flbl in (
            ("original", "Original (FITS / Source)"),
            ("jpg", "Web JPEG"),
            ("png", "PNG (Lossless)"),
            ("tiff", "TIFF"),
            ("web_fits", "Plate-Solved FITS"),
        ):
            self.cb_fmt.addItem(flbl, fval)
        bar.addWidget(self.cb_fmt)

        btn_dl = QPushButton("Download...")
        btn_dl.setProperty("variant", "primary")
        btn_dl.clicked.connect(self._on_dl_click)
        bar.addWidget(btn_dl)

        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        bar.addWidget(btn_close)
        lay.addLayout(bar)

        self._load_full_image()

    def _is_own_photo(self):
        auth = self.backend.settings.get("auth_user") or {}
        cu = str(auth.get("username") or "").strip().lower()
        ow = str(self.web_item.get("uploaded_by") or "").strip().lower()
        return bool(cu and ow and cu == ow)

    def _refresh_star_btn(self):
        cnt = int(self.web_item.get("star_count") or 0)
        starred = bool(self.web_item.get("starred_by_me"))
        own = self._is_own_photo()
        self.btn_star.setEnabled(not own)
        if own:
            self.btn_star.setText(f"★ {cnt} Stars")
            self.btn_star.setToolTip("You cannot star your own observation")
            self.btn_star.setStyleSheet("")
        elif starred:
            self.btn_star.setText(f"★ Starred ({cnt})")
            self.btn_star.setStyleSheet("color: #fbbf24; border-color: rgba(251,191,36,0.7); background-color: rgba(251,191,36,0.16); font-weight: 700;")
        else:
            self.btn_star.setText(f"★ Star ({cnt})" if cnt > 0 else "★ Star")
            self.btn_star.setStyleSheet("")

    def _on_star_click(self):
        if callable(self.on_star_cb):
            self.on_star_cb(self.web_item.get("id"), on_done=lambda _res: None if self._closed else self._refresh_star_btn())

    def _on_dl_click(self):
        if callable(self.on_download_cb):
            self.on_download_cb(self.web_item, self.cb_fmt.currentData() or "original", parent_dlg=self)

    def _load_full_image(self):
        assets = self.web_item.get("assets") or {}
        rel = assets.get("full") or assets.get("thumb")
        if not rel:
            self.viewer._lbl.setText("No web preview image available.")
            return

        def _fetch():
            raw = self.backend.fetch_web_image_bytes(rel, timeout=35)
            img = QImage.fromData(raw)
            return None if img.isNull() else img

        w = AsyncWorker(_fetch)
        self._workers.add(w)

        def _ok(img):
            self._workers.discard(w)
            if self._closed:
                return
            if img is not None:
                self.viewer.set_pixmap(QPixmap.fromImage(img))
            else:
                self.viewer._lbl.setText("Failed to decode full-resolution image.")

        def _err(msg):
            self._workers.discard(w)
            if not self._closed:
                self.viewer._lbl.setText(f"Could not load image: {msg}")

        w.signals.finished.connect(_ok)
        w.signals.error.connect(_err)
        self.pool.start(w)


def _pil_to_qimage(pil_img):
    if pil_img is None:
        return None
    rgb = pil_img if pil_img.mode == "RGB" else pil_img.convert("RGB")
    w, h = rgb.size
    raw = rgb.tobytes("raw", "RGB")
    qimg = QImage(raw, w, h, w * 3, QImage.Format_RGB888)
    return qimg.copy()


def _load_pil_and_qimage_from_bytes(raw_bytes, max_dim=1600):
    if not raw_bytes:
        return None, None
    if HAS_PIL:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as im0:
                im = ImageOps.exif_transpose(im0).convert("RGB")
                if max_dim and max(im.size) > max_dim:
                    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
                    im.thumbnail((max_dim, max_dim), resample)
                return im, _pil_to_qimage(im)
        except Exception:
            pass
    img = QImage.fromData(raw_bytes)
    return None, (None if img.isNull() else img)


def _load_pil_and_qimage_from_file(path, max_dim=1600):
    if not path:
        return None, None
    if HAS_PIL:
        try:
            with Image.open(path) as im0:
                im = ImageOps.exif_transpose(im0).convert("RGB")
                if max_dim and max(im.size) > max_dim:
                    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
                    im.thumbnail((max_dim, max_dim), resample)
                return im, _pil_to_qimage(im)
        except Exception:
            pass
    img = QImage(path)
    return None, (None if img.isNull() else img)


class SimilarShotsComparatorDialog(_SafeAsyncDialog):
    """Compare a Web Catalog shot against similar community web shots or local Desktop sessions."""

    def __init__(self, backend, thumb_mgr, pool, ref_web_item, on_star_cb=None, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.thumb_mgr = thumb_mgr
        self.pool = pool
        self.ref_item = ref_web_item
        self.on_star_cb = on_star_cb
        self.candidates = self.backend.find_similar_observations(ref_web_item)
        self._raw_pil_a = None
        self._raw_pil_b = None
        self._raw_pix_a = None
        self._raw_pix_b = None
        self._pix_a = None
        self._pix_b = None
        self._cur_cand_meta = None
        self._align_req_id = 0
        self._align_cache = {}
        self._blink_state = "A"
        self._cur_cand = self.candidates[0] if self.candidates else None

        ref_title = ref_web_item.get("title") or "Observation"
        self.setWindowTitle(f"Compare Similar Sessions — {ref_title}")
        self.resize(1260, 820)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        h_lbl = QLabel(f"Comparing: <b>{ref_title}</b> (@{ref_web_item.get('uploaded_by') or 'Astronomer'})")
        h_lbl.setStyleSheet("font-size: 14px; color: #f8fafc;")
        hdr.addWidget(h_lbl, 1)

        self.mode_grp = QButtonGroup(self)
        self.mode_grp.setExclusive(True)
        self.mode_btns = {}
        for mid, mlbl in (("side", "Side-by-Side"), ("wipe", "Split Wipe"), ("blink", "Blink (Space)")):
            mb = QPushButton(mlbl)
            mb.setCheckable(True)
            mb.setChecked(mid == "side")
            mb.setProperty("variant", "tab")
            mb.clicked.connect(partial(self._set_mode, mid))
            self.mode_grp.addButton(mb)
            self.mode_btns[mid] = mb
            hdr.addWidget(mb)
        root.addLayout(hdr)

        align_bar = QFrame()
        align_bar.setObjectName("SectionBox")
        abl = QHBoxLayout(align_bar)
        abl.setContentsMargins(10, 6, 10, 6)
        abl.setSpacing(14)

        self.chk_auto_align = QCheckBox("Auto-Align & Orient")
        self.chk_auto_align.setChecked(True)
        self.chk_auto_align.setToolTip("Automatically match stars / sky WCS to rotate, scale, and orient Shot B onto Shot A")
        self.chk_auto_align.toggled.connect(self._on_align_options_changed)
        abl.addWidget(self.chk_auto_align)

        self.chk_fit_overlap = QCheckBox("Zoom to Overlap")
        self.chk_fit_overlap.setChecked(True)
        self.chk_fit_overlap.setToolTip("Crop both shots cleanly to their common overlapping sky region")
        self.chk_fit_overlap.toggled.connect(self._on_align_options_changed)
        abl.addWidget(self.chk_fit_overlap)

        self._ref_has_sky = has_sky_orientation(self.ref_item)
        self.chk_north_up = QCheckBox("North Up")
        self.chk_north_up.setChecked(False)
        self.chk_north_up.setEnabled(self._ref_has_sky)
        self.chk_north_up.setToolTip(
            "Orient both aligned frames with Celestial North straight up"
            if self._ref_has_sky
            else "Requires sky WCS corner coordinates on the reference shot"
        )
        self.chk_north_up.toggled.connect(self._on_align_options_changed)
        abl.addWidget(self.chk_north_up)

        abl.addStretch(1)
        self.lbl_align_status = QLabel("Loading images...")
        self.lbl_align_status.setStyleSheet("font-size: 12px; color: #94a3b8;")
        abl.addWidget(self.lbl_align_status)
        root.addWidget(align_bar)

        body = QHBoxLayout()
        body.setSpacing(10)

        left = QFrame()
        left.setObjectName("SectionBox")
        left.setFixedWidth(305)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(10, 10, 10, 10)
        ll.setSpacing(6)
        ll_hdr = QLabel(f"SIMILAR SHOTS ({len(self.candidates)})")
        ll_hdr.setStyleSheet("font-size: 11px; font-weight: 700; color: #2dd4bf;")
        ll.addWidget(ll_hdr)

        self.cand_list = QListWidget()
        self.cand_list.currentRowChanged.connect(self._on_candidate_selected)
        for c in self.candidates:
            sub = f"{c['source_label']} • {c['date_obs'][:10]} • {c['integration']}"
            txt = f"{c['title']} [{c['match_reason']}]\n{sub}"
            self.cand_list.addItem(QListWidgetItem(txt))
        ll.addWidget(self.cand_list, 1)

        self.btn_star_b = QPushButton("★ Star Selected Shot")
        self.btn_star_b.setVisible(False)
        self.btn_star_b.clicked.connect(self._on_star_selected_b)
        ll.addWidget(self.btn_star_b)
        body.addWidget(left)

        self.cmp_stack = QStackedWidget()

        pg_side = QWidget()
        psl = QHBoxLayout(pg_side)
        psl.setContentsMargins(0, 0, 0, 0)
        psl.setSpacing(10)

        def _make_side_pane(tag_text, tag_kind):
            fr = QFrame()
            fr.setObjectName("SectionBox")
            fl = QVBoxLayout(fr)
            fl.setContentsMargins(10, 10, 10, 10)
            fl.setSpacing(6)
            top = QHBoxLayout()
            pill = make_pill(tag_text, tag_kind)
            title_l = QLabel("—")
            title_l.setMinimumWidth(0)
            title_l.setStyleSheet("font-weight: 700; color: #f8fafc;")
            title_l.setWordWrap(True)
            top.addWidget(pill)
            top.addWidget(title_l, 1)
            fl.addLayout(top)
            img_l = QLabel("Loading...")
            img_l.setAlignment(Qt.AlignCenter)
            img_l.setMinimumSize(1, 340)
            img_l.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            img_l.setStyleSheet("background-color: #030508; border: 1px solid #1e293b; border-radius: 6px; color: #64748b;")
            fl.addWidget(img_l, 1)
            meta_l = QLabel("—")
            meta_l.setMinimumWidth(0)
            meta_l.setWordWrap(True)
            meta_l.setStyleSheet("font-size: 12px; color: #cbd5e1;")
            fl.addWidget(meta_l)
            return fr, title_l, img_l, meta_l

        fr_a, self.lbl_title_a, self.img_side_a, self.meta_side_a = _make_side_pane("SHOT A (REF)", "REFERENCE")
        fr_b, self.lbl_title_b, self.img_side_b, self.meta_side_b = _make_side_pane("SHOT B (MATCH)", "STACKED")
        psl.addWidget(fr_a, 1)
        psl.addWidget(fr_b, 1)
        self.cmp_stack.addWidget(pg_side)

        pg_wipe = QWidget()
        pwl = QVBoxLayout(pg_wipe)
        pwl.setContentsMargins(0, 0, 0, 0)
        pwl.setSpacing(8)
        self.wipe_canvas = _WipeCanvas(pg_wipe)
        pwl.addWidget(self.wipe_canvas, 1)
        srow = QHBoxLayout()
        srow.addWidget(QLabel("Shot A"))
        self.wipe_slider = QSlider(Qt.Horizontal)
        self.wipe_slider.setRange(0, 100)
        self.wipe_slider.setValue(50)
        self.wipe_slider.valueChanged.connect(self.wipe_canvas.set_split_pct)
        self.wipe_canvas.split_moved.connect(self.wipe_slider.setValue)
        srow.addWidget(self.wipe_slider, 1)
        srow.addWidget(QLabel("Shot B"))
        pwl.addLayout(srow)
        self.cmp_stack.addWidget(pg_wipe)

        pg_blink = QWidget()
        pbl = QVBoxLayout(pg_blink)
        pbl.setContentsMargins(0, 0, 0, 0)
        pbl.setSpacing(8)
        self.lbl_blink_banner = QLabel("Showing: Shot A (Reference)")
        self.lbl_blink_banner.setStyleSheet("font-weight: 700; color: #2dd4bf;")
        pbl.addWidget(self.lbl_blink_banner)
        self.img_blink = QLabel("Loading...")
        self.img_blink.setAlignment(Qt.AlignCenter)
        self.img_blink.setMinimumSize(1, 340)
        self.img_blink.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.img_blink.setStyleSheet("background-color: #030508; border: 1px solid #1e293b; border-radius: 8px; color: #64748b;")
        pbl.addWidget(self.img_blink, 1)
        self.btn_blink_toggle = QPushButton("Toggle A <-> B  (Space)")
        self.btn_blink_toggle.setProperty("variant", "primary")
        self.btn_blink_toggle.clicked.connect(self._toggle_blink)
        pbl.addWidget(self.btn_blink_toggle)
        self.cmp_stack.addWidget(pg_blink)

        body.addWidget(self.cmp_stack, 1)
        root.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        root.addLayout(foot)

        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self._toggle_blink)

        self._populate_ref_meta()
        self._load_ref_pixmap()
        if self.candidates:
            self.cand_list.setCurrentRow(0)
        else:
            self.lbl_title_b.setText("No Similar Shots Found")
            self.img_side_b.setText("No other observations within 2.0° or sharing this target were found.")
            self.meta_side_b.setText("Try refreshing or browsing the Community Web Catalog.")

    def _set_mode(self, mode):
        self.cmp_stack.setCurrentIndex({"side": 0, "wipe": 1, "blink": 2}.get(mode, 0))
        self._refresh_canvases()

    def _toggle_blink(self):
        self._blink_state = "B" if self._blink_state == "A" else "A"
        self._refresh_canvases()

    def _populate_ref_meta(self):
        r = self.ref_item
        self.lbl_title_a.setText(r.get("title") or "Reference")
        fov_lbl = (r.get("fov") or {}).get("label") or "—"
        self.meta_side_a.setText(
            f"Astronomer: @{r.get('uploaded_by') or 'Astronomer'}  •  Date: {r.get('date_obs') or '—'}\n"
            f"Rig: {r.get('telescope') or '—'}  •  Filter: {r.get('filter') or '—'}  •  Integration: {r.get('exposure_formatted') or '—'}\n"
            f"FOV: {fov_lbl}  •  Stars: {int(r.get('star_count') or 0)}"
        )

    def _set_align_status(self, text, color="#94a3b8"):
        if hasattr(self, "lbl_align_status") and self.lbl_align_status is not None:
            self.lbl_align_status.setText(text)
            self.lbl_align_status.setStyleSheet(f"font-size: 12px; color: {color}; font-weight: 600;")

    def _on_align_options_changed(self):
        auto_on = self.chk_auto_align.isChecked()
        self.chk_fit_overlap.setEnabled(auto_on)
        self.chk_north_up.setEnabled(auto_on and self._ref_has_sky)
        self._schedule_alignment()

    def _load_ref_pixmap(self):
        assets = self.ref_item.get("assets") or {}
        rel = assets.get("full") or assets.get("thumb")
        if not rel:
            self.img_side_a.setText("No web preview")
            self._set_align_status("No reference preview available", "#f59e0b")
            return

        def _fetch():
            raw = self.backend.fetch_web_image_bytes(rel, timeout=25)
            return _load_pil_and_qimage_from_bytes(raw, max_dim=1600)

        w = AsyncWorker(_fetch)
        self._workers.add(w)
        w.signals.finished.connect(lambda res: (self._workers.discard(w), self._on_pix_a(res)))
        w.signals.error.connect(lambda _m: self._workers.discard(w))
        self.pool.start(w)

    def _on_pix_a(self, res):
        if self._closed or not res:
            return
        pil_a, qimg_a = res
        if qimg_a is None or qimg_a.isNull():
            return
        self._raw_pil_a = pil_a
        self._raw_pix_a = QPixmap.fromImage(qimg_a)
        self._pix_a = self._raw_pix_a
        self._refresh_canvases()
        if self._raw_pil_b is not None:
            self._schedule_alignment()

    def _on_candidate_selected(self, row):
        if row < 0 or row >= len(self.candidates):
            return
        self._cur_cand = self.candidates[row]
        c = self._cur_cand
        self.lbl_title_b.setText(f"{c['title']} ({c['match_reason']})")
        star_txt = f"  •  Stars: {c['star_count']}" if c.get("star_count") is not None else ""
        self.meta_side_b.setText(
            f"Source: {c['source_label']}  •  Date: {c['date_obs']}\n"
            f"Rig: {c['telescope']}  •  Filter: {c['filter']}  •  Integration: {c['integration']}\n"
            f"FOV: {c['fov']}{star_txt}"
        )
        self._refresh_star_b_btn()
        self._align_req_id += 1
        self._raw_pil_b = None
        self._raw_pix_b = None
        self._cur_cand_meta = None
        self._pix_a = self._raw_pix_a
        self._pix_b = None
        self.img_side_b.setPixmap(QPixmap())
        self.img_side_b.setText("Loading comparison preview...")
        self._set_align_status("Loading comparison preview...", "#94a3b8")
        self._refresh_canvases()
        self._load_candidate_pixmap(c)

    def _refresh_star_b_btn(self):
        c = self._cur_cand
        if not c or c.get("kind") != "web":
            self.btn_star_b.setVisible(False)
            return
        wi = c["web_item"]
        auth = self.backend.settings.get("auth_user") or {}
        cu = str(auth.get("username") or "").strip().lower()
        ow = str(wi.get("uploaded_by") or "").strip().lower()
        own = bool(cu and ow and cu == ow)
        self.btn_star_b.setVisible(not own)
        cnt = int(wi.get("star_count") or 0)
        starred = bool(wi.get("starred_by_me"))
        self.btn_star_b.setText(f"★ Starred ({cnt})" if starred else (f"★ Star Selected ({cnt})" if cnt else "★ Star Selected"))

    def _on_star_selected_b(self):
        if not self._cur_cand or self._cur_cand.get("kind") != "web":
            return
        if callable(self.on_star_cb):
            cand = self._cur_cand
            def _after(_res):
                if self._closed:
                    return
                wi = cand["web_item"]
                cand["star_count"] = int(wi.get("star_count") or 0)
                cand["starred_by_me"] = bool(wi.get("starred_by_me"))
                if self._cur_cand is cand:
                    self._on_candidate_selected(self.cand_list.currentRow())
            self.on_star_cb(cand["key"], on_done=_after)

    def _load_candidate_pixmap(self, cand):
        def _fetch():
            if cand["kind"] == "web":
                wi = cand["web_item"]
                assets = wi.get("assets") or {}
                rel = assets.get("full") or assets.get("thumb")
                if not rel:
                    return None
                pil_b, qimg_b = _load_pil_and_qimage_from_bytes(
                    self.backend.fetch_web_image_bytes(rel, timeout=25), max_dim=1600
                )
                return pil_b, qimg_b, dict(wi)

            src = self.backend.get_tile_preview_source(cand["session"])
            if not src:
                return None
            meta_b = {}
            if src[0] == "file":
                pil_b, qimg_b = _load_pil_and_qimage_from_file(src[1], max_dim=1600)
                return pil_b, qimg_b, meta_b

            meta_b["_preview_fits_path"] = src[1]
            jpg = self.backend.render_fits_thumbnail(src[1], max_dim=1200)
            if not jpg:
                return None
            pil_b, qimg_b = _load_pil_and_qimage_from_bytes(jpg, max_dim=1600)
            return pil_b, qimg_b, meta_b

        w = AsyncWorker(_fetch)
        self._workers.add(w)
        key = cand["key"]
        w.signals.finished.connect(lambda res, k=key: (self._workers.discard(w), self._on_pix_b(k, res)))
        w.signals.error.connect(lambda _m: self._workers.discard(w))
        self.pool.start(w)

    def _on_pix_b(self, cand_key, res):
        if self._closed or not self._cur_cand or self._cur_cand["key"] != cand_key:
            return
        pil_b, qimg_b, meta_b = res if res else (None, None, None)
        if qimg_b is not None and not qimg_b.isNull():
            self._raw_pil_b = pil_b
            self._raw_pix_b = QPixmap.fromImage(qimg_b)
            self._cur_cand_meta = meta_b
            self._pix_b = self._raw_pix_b
            self._refresh_canvases()
            self._schedule_alignment()
        else:
            self._raw_pil_b = None
            self._raw_pix_b = None
            self._pix_b = None
            self.img_side_b.setText("No preview available")
            self._set_align_status("No preview available for Shot B", "#f59e0b")
            self._refresh_canvases()

    def _schedule_alignment(self):
        self._align_req_id += 1
        req_id = self._align_req_id

        if not self.chk_auto_align.isChecked():
            self._pix_a = self._raw_pix_a
            self._pix_b = self._raw_pix_b
            self._set_align_status("Auto-Align Off (original framing)", "#94a3b8")
            self._refresh_canvases()
            return

        if self._raw_pil_a is None or self._raw_pil_b is None or not self._cur_cand:
            return

        cand_key = self._cur_cand["key"]
        north_up = self.chk_north_up.isChecked() and self._ref_has_sky
        fit_overlap = self.chk_fit_overlap.isChecked()
        cache_key = (cand_key, north_up, fit_overlap)

        cached = self._align_cache.get(cache_key)
        if cached is not None:
            self._apply_alignment_result(cached)
            return

        self._set_align_status("Aligning & orienting photos...", "#38bdf8")
        pil_a = self._raw_pil_a
        pil_b = self._raw_pil_b
        meta_a = self.ref_item
        meta_b = self._cur_cand_meta

        def _work():
            res = align_photo_pair(
                pil_a,
                pil_b,
                meta_a=meta_a,
                meta_b=meta_b,
                north_up=north_up,
                fit_overlap=fit_overlap,
                max_output_dim=1600,
            )
            if not res.get("ok"):
                return {"ok": False, "summary": res.get("summary") or "Alignment unavailable."}
            qa = _pil_to_qimage(res["aligned_a"])
            qb = _pil_to_qimage(res["aligned_b"])
            if qa is None or qb is None or qa.isNull() or qb.isNull():
                return {"ok": False, "summary": "Aligned image conversion failed."}
            return {"ok": True, "qimg_a": qa, "qimg_b": qb, "summary": res.get("summary") or "Aligned"}

        w = AsyncWorker(_work)
        self._workers.add(w)
        w.signals.finished.connect(
            lambda out, rid=req_id, ck=cache_key: (self._workers.discard(w), self._on_align_done(rid, ck, out))
        )
        w.signals.error.connect(
            lambda _m, rid=req_id: (self._workers.discard(w), self._on_align_err(rid))
        )
        self.pool.start(w)

    def _on_align_err(self, req_id):
        if self._closed or req_id != self._align_req_id:
            return
        self._pix_a = self._raw_pix_a
        self._pix_b = self._raw_pix_b
        self._set_align_status("Alignment error — showing original framing", "#f59e0b")
        self._refresh_canvases()

    def _on_align_done(self, req_id, cache_key, out):
        if self._closed or req_id != self._align_req_id or not out:
            return
        if len(self._align_cache) >= 24:
            self._align_cache.pop(next(iter(self._align_cache)))
        self._align_cache[cache_key] = out
        self._apply_alignment_result(out)

    def _apply_alignment_result(self, out):
        if out.get("ok"):
            self._pix_a = QPixmap.fromImage(out["qimg_a"])
            self._pix_b = QPixmap.fromImage(out["qimg_b"])
            self._set_align_status(out.get("summary") or "Aligned", "#2dd4bf")
        else:
            self._pix_a = self._raw_pix_a
            self._pix_b = self._raw_pix_b
            self._set_align_status(out.get("summary") or "Original framing", "#f59e0b")
        self._refresh_canvases()

    @staticmethod
    def _scale_pixmap_to_label(lbl, pix):
        if not pix or pix.isNull():
            return
        cr = lbl.contentsRect()
        tw = max(1, cr.width() - 2)
        th = max(1, cr.height() - 2)
        if tw <= 20 or th <= 20:
            return
        lbl.setPixmap(pix.scaled(tw, th, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _refresh_canvases(self):
        if self._pix_a and not self._pix_a.isNull():
            self._scale_pixmap_to_label(self.img_side_a, self._pix_a)
        if self._pix_b and not self._pix_b.isNull():
            self._scale_pixmap_to_label(self.img_side_b, self._pix_b)
        la = f"{self.ref_item.get('title', 'Ref')} (@{self.ref_item.get('uploaded_by', 'Web')})"
        lb = self._cur_cand["source_label"] if self._cur_cand else "None"
        self.wipe_canvas.set_data(self._pix_a, self._pix_b, la, lb)
        show_b = (self._blink_state == "B")
        pix = self._pix_b if show_b else self._pix_a
        self.lbl_blink_banner.setText(f"Showing: Shot B — {lb}" if show_b else f"Showing: Shot A — {la}")
        if pix and not pix.isNull():
            self._scale_pixmap_to_label(self.img_blink, pix)
        else:
            self.img_blink.setPixmap(QPixmap())
            self.img_blink.setText("Loading comparison preview..." if show_b else "Loading...")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_canvases()


class AuthDialog(_SafeAsyncDialog):
    def __init__(self, backend, pool, parent=None, message=None, prefill_identifier=None):
        super().__init__(parent)
        self.backend = backend
        self.pool = pool
        self.result_state = None
        self.setWindowTitle("Nebulocity Account Login")
        self.setFixedWidth(420)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)

        title = QLabel("Nebulocity Account Login")
        title.setStyleSheet("font-size: 17px; font-weight: 700; color: #2dd4bf;")
        sub = QLabel("Sign in with your nebulocity.space account so the desktop manager tracks only your uploaded photos.")
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(title)
        lay.addWidget(sub)

        self.alert_lbl = QLabel("")
        self.alert_lbl.setWordWrap(True)
        self.alert_lbl.setVisible(False)
        self.alert_lbl.setStyleSheet(
            "background-color: rgba(239, 68, 68, 0.16); border: 1px solid rgba(239, 68, 68, 0.5); "
            "color: #fca5a5; border-radius: 6px; padding: 8px;"
        )
        if message:
            self.alert_lbl.setText(str(message))
            self.alert_lbl.setVisible(True)
        lay.addWidget(self.alert_lbl)

        lay.addWidget(QLabel("Username or Email"))
        self.ident_in = QLineEdit()
        self.ident_in.setPlaceholderText("e.g. username or your@email.com")
        auth_user = (self.backend.settings.get("auth_user") or {})
        ident_val = prefill_identifier or (auth_user.get("username") if isinstance(auth_user, dict) else None)
        if ident_val:
            self.ident_in.setText(str(ident_val))
        lay.addWidget(self.ident_in)

        lay.addWidget(QLabel("Password"))
        pw_row = QHBoxLayout()
        self.pass_in = QLineEdit()
        self.pass_in.setEchoMode(QLineEdit.Password)
        self.pass_in.setPlaceholderText("Enter your nebulocity.space password")
        self.pass_in.returnPressed.connect(self._on_submit)
        self.eye_btn = QPushButton("Show")
        self.eye_btn.setFixedWidth(60)
        self.eye_btn.clicked.connect(self._toggle_pw)
        pw_row.addWidget(self.pass_in, 1)
        pw_row.addWidget(self.eye_btn)
        lay.addLayout(pw_row)

        btn_row = QHBoxLayout()
        reg_btn = QPushButton("Open nebulocity.space")
        reg_btn.clicked.connect(lambda: webbrowser.open(self.backend.settings.get("website_url") or "https://nebulocity.space"))
        self.submit_btn = QPushButton("Sign In && Sync My Photos")
        self.submit_btn.setProperty("variant", "primary")
        self.submit_btn.clicked.connect(self._on_submit)
        btn_row.addWidget(reg_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.submit_btn)
        lay.addLayout(btn_row)

    def _toggle_pw(self):
        if self.pass_in.echoMode() == QLineEdit.Password:
            self.pass_in.setEchoMode(QLineEdit.Normal)
            self.eye_btn.setText("Hide")
        else:
            self.pass_in.setEchoMode(QLineEdit.Password)
            self.eye_btn.setText("Show")

    def _on_submit(self):
        ident = self.ident_in.text().strip()
        pw = self.pass_in.text()
        if not ident or not pw:
            self.alert_lbl.setText("Please enter both username/email and password.")
            self.alert_lbl.setVisible(True)
            return
        self.alert_lbl.setVisible(False)
        self.submit_btn.setEnabled(False)
        self.submit_btn.setText("Signing in && syncing...")

        w = AsyncWorker(self.backend.login_website_user, ident, pw)
        self._workers.add(w)
        w.signals.finished.connect(lambda res: self._on_done(w, res))
        w.signals.error.connect(lambda msg: self._on_err(w, msg))
        self.pool.start(w)

    def _on_done(self, w, res):
        self._workers.discard(w)
        if self._closed:
            return
        self.submit_btn.setEnabled(True)
        self.submit_btn.setText("Sign In && Sync My Photos")
        if res and res.get("ok"):
            self.result_state = res.get("state")
            self.accept()
        else:
            self.alert_lbl.setText((res or {}).get("error") or "Login failed.")
            self.alert_lbl.setVisible(True)

    def _on_err(self, w, msg):
        self._workers.discard(w)
        if self._closed:
            return
        self.submit_btn.setEnabled(True)
        self.submit_btn.setText("Sign In && Sync My Photos")
        self.alert_lbl.setText(f"Connection error: {msg}")
        self.alert_lbl.setVisible(True)


class SettingsDialog(_SafeAsyncDialog):
    def __init__(self, backend, pool, main_win, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.pool = pool
        self.main_win = main_win
        self.saved_and_rescanned = False
        self.setWindowTitle("Folders & Processing Pipeline Settings")
        self.resize(740, 720)

        s = self.backend.settings
        self.draft_raw = list(s.get("scan_folders") or [])
        self.draft_edited = list(s.get("edited_folders") or [])

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(10)

        title = QLabel("Folders & Processing Pipeline Settings")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #2dd4bf;")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        blay = QVBoxLayout(body)
        blay.setSpacing(12)

        # 1. Raw folders
        raw_box = QFrame()
        raw_box.setObjectName("SectionBox")
        rl = QVBoxLayout(raw_box)
        r_hdr = QHBoxLayout()
        r_hdr.addWidget(QLabel("1. Telescope Raw Sessions Folder(s)"))
        r_add = QPushButton("Add Raw Folder...")
        r_add.setProperty("variant", "accent")
        r_add.clicked.connect(lambda: self._add_folder("raw"))
        r_hdr.addStretch(1)
        r_hdr.addWidget(r_add)
        rl.addLayout(r_hdr)
        self.raw_list_lay = QVBoxLayout()
        rl.addLayout(self.raw_list_lay)
        blay.addWidget(raw_box)

        # 2. Edited folders
        ed_box = QFrame()
        ed_box.setObjectName("SectionBox")
        el = QVBoxLayout(ed_box)
        e_hdr = QHBoxLayout()
        e_hdr.addWidget(QLabel("2. Edited Photos Folder(s) (Sent to Website)"))
        e_add = QPushButton("Add Edited Folder...")
        e_add.setProperty("variant", "accent")
        e_add.clicked.connect(lambda: self._add_folder("edited"))
        e_hdr.addStretch(1)
        e_hdr.addWidget(e_add)
        el.addLayout(e_hdr)
        self.ed_list_lay = QVBoxLayout()
        el.addLayout(self.ed_list_lay)
        blay.addWidget(ed_box)

        # 3. Apps & Auto-Updater
        tools_box = QFrame()
        tools_box.setObjectName("SectionBox")
        tl = QVBoxLayout(tools_box)
        t_hdr = QHBoxLayout()
        t_hdr.addWidget(QLabel("3. Programs & Auto-Updater"))
        t_hdr.addStretch(1)
        self.btn_check_tools = QPushButton("Check for Updates")
        self.btn_check_tools.clicked.connect(self._check_updates)
        self.btn_update_outdated = QPushButton("Update Outdated Exes")
        self.btn_update_outdated.setProperty("variant", "primary")
        self.btn_update_outdated.setEnabled(False)
        self.btn_update_outdated.clicked.connect(lambda: self._trigger_update("outdated", False))
        t_hdr.addWidget(self.btn_check_tools)
        t_hdr.addWidget(self.btn_update_outdated)
        tl.addLayout(t_hdr)

        neb_row_hdr = QHBoxLayout()
        neb_row_hdr.addWidget(QLabel("Nebulocity Desktop (Nebulocity.exe)"))
        neb_row_hdr.addStretch(1)
        self.badge_nebulocity = make_pill("—")
        neb_row_hdr.addWidget(self.badge_nebulocity)
        tl.addLayout(neb_row_hdr)

        neb_row = QHBoxLayout()
        self.in_nebulocity = QLineEdit(self.backend.get_nebulocity_exe_path())
        self.in_nebulocity.setReadOnly(True)
        u_neb = QPushButton("Update Exe")
        u_neb.setProperty("variant", "accent")
        u_neb.clicked.connect(lambda: self._trigger_update("nebulocity", True))
        neb_row.addWidget(self.in_nebulocity, 1)
        neb_row.addWidget(u_neb)
        tl.addLayout(neb_row)

        st_row_hdr = QHBoxLayout()
        st_row_hdr.addWidget(QLabel("AstroStacker (StackingWizard.exe)"))
        st_row_hdr.addStretch(1)
        self.badge_stacker = make_pill("—")
        st_row_hdr.addWidget(self.badge_stacker)
        tl.addLayout(st_row_hdr)

        st_row = QHBoxLayout()
        self.in_stacker = QLineEdit(s.get("stacker_exe") or "")
        b_st = QPushButton("Browse...")
        b_st.clicked.connect(lambda: self._browse_exe("stacker"))
        u_st = QPushButton("Update Exe")
        u_st.setProperty("variant", "accent")
        u_st.clicked.connect(lambda: self._trigger_update("stacker", True))
        st_row.addWidget(self.in_stacker, 1)
        st_row.addWidget(b_st)
        st_row.addWidget(u_st)
        tl.addLayout(st_row)

        ed_row_hdr = QHBoxLayout()
        ed_row_hdr.addWidget(QLabel("AstroWizard (AstroWizard.exe)"))
        ed_row_hdr.addStretch(1)
        self.badge_editor = make_pill("—")
        ed_row_hdr.addWidget(self.badge_editor)
        tl.addLayout(ed_row_hdr)

        ed_row = QHBoxLayout()
        self.in_editor = QLineEdit(s.get("editor_exe") or "")
        b_ed = QPushButton("Browse...")
        b_ed.clicked.connect(lambda: self._browse_exe("editor"))
        u_ed = QPushButton("Update Exe")
        u_ed.setProperty("variant", "accent")
        u_ed.clicked.connect(lambda: self._trigger_update("editor", True))
        ed_row.addWidget(self.in_editor, 1)
        ed_row.addWidget(b_ed)
        ed_row.addWidget(u_ed)
        tl.addLayout(ed_row)

        self.upd_prog_wrap = QWidget()
        self.upd_prog_wrap.setVisible(False)
        upl = QVBoxLayout(self.upd_prog_wrap)
        upl.setContentsMargins(0, 6, 0, 0)
        self.upd_msg = QLabel("Checking...")
        self.upd_msg.setStyleSheet("color: #22d3ee; font-size: 12px;")
        self.upd_bar = QProgressBar()
        self.upd_bar.setRange(0, 100)
        upl.addWidget(self.upd_msg)
        upl.addWidget(self.upd_bar)
        tl.addWidget(self.upd_prog_wrap)
        blay.addWidget(tools_box)

        # 4. Rules & URL
        rules_box = QFrame()
        rules_box.setObjectName("SectionBox")
        rul = QVBoxLayout(rules_box)
        rul.addWidget(QLabel("4. Folder Scanning Rules & Website URL"))
        self.chk_restacked = QCheckBox("Automatically scan RESTACKED subfolder inside DWARF Astronomy folder")
        self.chk_restacked.setChecked(bool(s.get("include_restacked_subfolder", True)))
        rul.addWidget(self.chk_restacked)

        grid = QGridLayout()
        grid.addWidget(QLabel("Live Website URL"), 0, 0)
        grid.addWidget(QLabel("Ignored Subfolder Names"), 0, 1)
        self.in_url = QLineEdit(s.get("website_url") or "https://nebulocity.space")
        self.in_ignore = QLineEdit(", ".join(s.get("ignore_dirs") or []))
        grid.addWidget(self.in_url, 1, 0)
        grid.addWidget(self.in_ignore, 1, 1)
        rul.addLayout(grid)
        blay.addWidget(rules_box)

        # 5. Saved Nebulocity Account Login
        acct_box = QFrame()
        acct_box.setObjectName("SectionBox")
        al = QVBoxLayout(acct_box)
        al.addWidget(QLabel("5. Nebulocity Account & Saved Login"))
        acct_row = QHBoxLayout()
        self.lbl_saved_acct = QLabel("")
        self.lbl_saved_acct.setWordWrap(True)
        self.lbl_saved_acct.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        self.btn_change_login = QPushButton("Change Login...")
        self.btn_change_login.setProperty("variant", "accent")
        self.btn_change_login.clicked.connect(self._change_saved_login)
        self.btn_clear_login = QPushButton("Clear Saved Login")
        self.btn_clear_login.clicked.connect(self._clear_saved_login)
        acct_row.addWidget(self.lbl_saved_acct, 1)
        acct_row.addWidget(self.btn_change_login)
        acct_row.addWidget(self.btn_clear_login)
        al.addLayout(acct_row)
        blay.addWidget(acct_box)
        self._refresh_saved_login_ui()

        blay.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        footer = QHBoxLayout()
        btn_sc = QPushButton("Desktop Shortcut")
        btn_sc.clicked.connect(self._create_shortcut)
        btn_csv = QPushButton("Export CSV")
        btn_csv.clicked.connect(self._export_csv)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton("Save && Rescan Now")
        self.btn_save.setProperty("variant", "primary")
        self.btn_save.clicked.connect(self._save_and_close)
        footer.addWidget(btn_sc)
        footer.addWidget(btn_csv)
        footer.addStretch(1)
        footer.addWidget(btn_cancel)
        footer.addWidget(self.btn_save)
        outer.addLayout(footer)

        self.upd_timer = QTimer(self)
        self.upd_timer.setInterval(300)
        self.upd_timer.timeout.connect(self._poll_update_progress)

        self._render_folders()
        self._render_tools_status(self.backend.tools_status or self.backend.get_local_tools_summary())
        self._check_updates(silent=True)

    def _clear_layout(self, lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _render_folders(self):
        self._clear_layout(self.raw_list_lay)
        if not self.draft_raw:
            lbl = QLabel("No Raw folders configured.")
            lbl.setStyleSheet("color: #64748b;")
            self.raw_list_lay.addWidget(lbl)
        for idx, path in enumerate(self.draft_raw):
            row = QHBoxLayout()
            l = QLabel(path)
            l.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
            rm = QPushButton("Remove")
            rm.setProperty("variant", "danger")
            rm.clicked.connect(partial(self._remove_folder, "raw", idx))
            row.addWidget(l, 1)
            row.addWidget(rm)
            wrap = QWidget()
            wrap.setLayout(row)
            self.raw_list_lay.addWidget(wrap)

        self._clear_layout(self.ed_list_lay)
        if not self.draft_edited:
            lbl = QLabel("No Edited Photos folders configured.")
            lbl.setStyleSheet("color: #64748b;")
            self.ed_list_lay.addWidget(lbl)
        for idx, path in enumerate(self.draft_edited):
            row = QHBoxLayout()
            l = QLabel(path)
            l.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
            rm = QPushButton("Remove")
            rm.setProperty("variant", "danger")
            rm.clicked.connect(partial(self._remove_folder, "edited", idx))
            row.addWidget(l, 1)
            row.addWidget(rm)
            wrap = QWidget()
            wrap.setLayout(row)
            self.ed_list_lay.addWidget(wrap)

    def _remove_folder(self, kind, idx):
        lst = self.draft_raw if kind == "raw" else self.draft_edited
        if 0 <= idx < len(lst):
            lst.pop(idx)
            self._render_folders()

    def _add_folder(self, kind):
        title = (
            "Select Telescope Raw Sessions Folder"
            if kind == "raw"
            else "Select Edited Photos Folder"
        )
        lst = self.draft_raw if kind == "raw" else self.draft_edited
        existing = next((p for p in lst if p and os.path.isdir(p)), None)
        pics = os.path.join(os.path.expanduser("~"), "Pictures")
        start = existing or (pics if os.path.isdir(pics) else os.path.expanduser("~"))
        chosen = QFileDialog.getExistingDirectory(self, title, start)
        if not chosen:
            return
        chosen = os.path.normpath(chosen)
        if chosen not in lst:
            lst.append(chosen)
            self._render_folders()

    def _browse_exe(self, kind):
        cur = self.in_stacker.text().strip() if kind == "stacker" else self.in_editor.text().strip()
        cur_dir = os.path.dirname(cur) if cur and os.path.isdir(os.path.dirname(cur)) else ""
        neb_dir = os.path.dirname(self.backend.get_nebulocity_exe_path())
        start = cur_dir or (neb_dir if os.path.isdir(neb_dir) else os.path.expanduser("~"))
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Select Executable (.exe)", start, "Executable Files (*.exe);;All Files (*.*)"
        )
        if not chosen:
            return
        chosen = os.path.normpath(chosen)
        if kind == "stacker":
            self.in_stacker.setText(chosen)
        else:
            self.in_editor.setText(chosen)

    def _render_tools_status(self, ts):
        if not ts:
            return
        checked = bool(ts.get("checked_remote"))
        for key, lbl in (
            ("nebulocity", self.badge_nebulocity),
            ("stacker", self.badge_stacker),
            ("editor", self.badge_editor),
        ):
            t = ts.get(key) or {}
            loc_ver = t.get("local_version") or ""
            rem_ver = t.get("remote_version") or ""
            loc_bld = t.get("local_build") or ""
            rem_bld = t.get("remote_build") or ""
            if key == "nebulocity":
                loc_label = f"v{loc_ver}" if loc_ver else (loc_bld or "installed")
                rem_label = f"v{rem_ver}" if rem_ver else (rem_bld or "Newer")
            else:
                if loc_ver and rem_ver and loc_ver == rem_ver and t.get("up_to_date") is False and rem_bld and loc_bld:
                    loc_label = f"v{loc_ver} ({loc_bld})"
                    rem_label = f"v{rem_ver} ({rem_bld})"
                else:
                    loc_label = f"v{loc_ver}" if loc_ver else (loc_bld or "installed")
                    rem_label = f"v{rem_ver}" if rem_ver else (rem_bld or "Newer")

            if not t.get("installed"):
                txt, kind = "Not Found — Click Update Exe", "NOT_UPLOADED"
            elif not checked or t.get("up_to_date") is None:
                txt, kind = f"Installed: {loc_label} ({t.get('size_mb')} MB)", "TARGET_ON_SITE"
            elif t.get("up_to_date"):
                txt, kind = f"Up to Date ({loc_label})", "UPLOADED_SESSION"
            else:
                txt, kind = f"Update: {rem_label} (Local: {loc_label})", "NOT_UPLOADED"
            lbl.setText(txt)
            lbl.setStyleSheet(pill_style(kind))

        neb_i = ts.get("nebulocity") or {}
        st_i = ts.get("stacker") or {}
        ed_i = ts.get("editor") or {}
        has_outdated = (
            neb_i.get("up_to_date") is False or not neb_i.get("installed")
            or st_i.get("up_to_date") is False or not st_i.get("installed")
            or ed_i.get("up_to_date") is False or not ed_i.get("installed")
        )
        self.btn_update_outdated.setEnabled(has_outdated)

    def _draft_exe_paths(self):
        return {
            "stacker_exe": self.in_stacker.text().strip(),
            "editor_exe": self.in_editor.text().strip(),
        }

    def _check_updates(self, silent=False):
        self.btn_check_tools.setEnabled(False)
        self.btn_check_tools.setText("Checking...")
        w = AsyncWorker(self.backend.check_tools_updates, exe_paths=self._draft_exe_paths())
        self._workers.add(w)

        def _ok(res):
            self._workers.discard(w)
            if self._closed:
                return
            self.btn_check_tools.setEnabled(True)
            self.btn_check_tools.setText("Check for Updates")
            self._render_tools_status(res)

        def _err(msg):
            self._workers.discard(w)
            if self._closed:
                return
            self.btn_check_tools.setEnabled(True)
            self.btn_check_tools.setText("Check for Updates")
            if not silent:
                QMessageBox.warning(self, "Update Check", f"Could not check for updates: {msg}")

        w.signals.finished.connect(_ok)
        w.signals.error.connect(_err)
        self.pool.start(w)

    def _trigger_update(self, target, force):
        res = self.backend.start_tool_update(target=target, force=force, exe_paths=self._draft_exe_paths())
        if not res.get("ok"):
            QMessageBox.warning(self, "Updater", res.get("error") or "Update failed.")
            return
        if res.get("already_up_to_date"):
            QMessageBox.information(self, "Updater", res.get("message") or "Already up to date.")
            return
        self.upd_prog_wrap.setVisible(True)
        self.upd_bar.setValue(0)
        self.upd_msg.setText("Starting download...")
        self.upd_timer.start()

    def _poll_update_progress(self):
        if self._closed:
            return
        prog = dict(self.backend.tool_update_progress)
        pct = int(prog.get("percent") or 0)
        self.upd_bar.setValue(pct)
        self.upd_msg.setText(prog.get("message") or "Downloading...")
        if not prog.get("active"):
            self.upd_timer.stop()
            ts = self.backend.tools_status or self.backend.get_local_tools_summary(exe_paths=self._draft_exe_paths())
            self._render_tools_status(ts)
            if prog.get("status") == "completed":
                st_p = (ts.get("stacker") or {}).get("exe_path") or ""
                ed_p = (ts.get("editor") or {}).get("exe_path") or ""
                if not self.in_stacker.text().strip() and st_p and os.path.isfile(st_p):
                    self.in_stacker.setText(st_p)
                if not self.in_editor.text().strip() and ed_p and os.path.isfile(ed_p):
                    self.in_editor.setText(ed_p)
            if prog.get("status") == "error":
                QMessageBox.warning(self, "Update Failed", prog.get("error") or prog.get("message") or "Error")
            elif prog.get("status") == "completed":
                if prog.get("self_updated") and getattr(sys, "frozen", False) and prog.get("self_exe_path") and os.path.isfile(prog["self_exe_path"]):
                    ans = QMessageBox.question(
                        self,
                        "Nebulocity Updated",
                        f"{prog.get('message') or 'Updated!'}\n\nRestart Nebulocity now to launch the updated version?",
                    )
                    if ans == QMessageBox.Yes:
                        import subprocess
                        clean_env = os.environ.copy()
                        for pyi_var in ("_MEIPASS2", "_PYI_APPLICATION_HOME_DIR", "_PYI_PARENT_PROCESS_LEVEL", "_PYI_ARCHIVE_FILE"):
                            clean_env.pop(pyi_var, None)
                        exe_p = prog["self_exe_path"]
                        # Delay launch briefly in a detached shell so the old PyInstaller process exits
                        # and removes its _MEI temp directory cleanly before the new exe starts.
                        subprocess.Popen(
                            f'cmd.exe /c ping -n 2 127.0.0.1 >nul && start "" "{exe_p}"',
                            cwd=os.path.dirname(exe_p),
                            env=clean_env,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            close_fds=True,
                            creationflags=(
                                getattr(subprocess, "DETACHED_PROCESS", 0)
                                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                            ),
                        )
                        self.accept()
                        QApplication.quit()
                else:
                    QMessageBox.information(self, "Update Complete", prog.get("message") or "Updated!")

    def _create_shortcut(self):
        res = self.backend.create_desktop_shortcut()
        if res.get("ok"):
            QMessageBox.information(self, "Shortcut Created", f"Created Desktop shortcut:\n{res['path']}")
        else:
            QMessageBox.warning(self, "Shortcut Error", res.get("error") or "Failed to create shortcut.")

    def _export_csv(self):
        default_path = os.path.join(os.path.expanduser("~"), "Desktop", "nebulocity_sessions.csv")
        dest, _ = QFileDialog.getSaveFileName(self, "Export Sessions CSV", default_path, "CSV Files (*.csv)")
        if not dest:
            return
        try:
            self.backend.export_csv_file(dest)
            QMessageBox.information(self, "Export Complete", f"Saved CSV to:\n{dest}")
        except Exception as e:
            QMessageBox.warning(self, "Export Failed", str(e))

    def _save_and_close(self):
        with self.backend._state_lock:
            self.backend.settings["scan_folders"] = self.draft_raw
            self.backend.settings["edited_folders"] = self.draft_edited
            self.backend.settings["stacker_exe"] = self.in_stacker.text().strip()
            self.backend.settings["editor_exe"] = self.in_editor.text().strip()
            self.backend.settings["include_restacked_subfolder"] = self.chk_restacked.isChecked()
            self.backend.settings["website_url"] = self.in_url.text().strip() or "https://nebulocity.space"
            self.backend.settings["ignore_dirs"] = [
                x.strip() for x in self.in_ignore.text().split(",") if x.strip()
            ]
            self.backend.save_current_settings()

        self.btn_save.setEnabled(False)
        self.btn_save.setText("Rescanning...")
        w = AsyncWorker(self.backend.rescan)
        self._workers.add(w)
        w.signals.finished.connect(lambda _r: self._finish_save(w))
        w.signals.error.connect(lambda _e: self._finish_save(w))
        self.pool.start(w)

    def _finish_save(self, w):
        self._workers.discard(w)
        if self._closed:
            return
        self.saved_and_rescanned = True
        self.accept()

    def _refresh_saved_login_ui(self):
        info = self.backend.get_saved_login_info()
        if info.get("has_saved"):
            uname = info.get("username") or info.get("identifier")
            self.lbl_saved_acct.setText(
                f"Saved login: @{uname} (encrypted locally; auto-renews when session expires)"
            )
            self.btn_change_login.setText("Change Login...")
            self.btn_clear_login.setEnabled(True)
        else:
            self.lbl_saved_acct.setText("No saved login configured yet. Sign in once to save locally.")
            self.btn_change_login.setText("Set Up Login...")
            self.btn_clear_login.setEnabled(False)

    def _change_saved_login(self):
        info = self.backend.get_saved_login_info()
        dlg = AuthDialog(
            self.backend,
            self.pool,
            parent=self,
            prefill_identifier=info.get("identifier") or info.get("username") or None,
        )
        if dlg.exec() == QDialog.Accepted:
            self.saved_and_rescanned = True
            self._refresh_saved_login_ui()

    def _clear_saved_login(self):
        self.backend.clear_saved_login()
        self.saved_and_rescanned = True
        self._refresh_saved_login_ui()


class CombineSessionsDialog(QDialog):
    def __init__(self, backend, thumb_mgr, pool, target_cid=None, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.thumb_mgr = thumb_mgr
        self.pool = pool
        self._workers = set()
        self._orient_seq = 0
        self.created_session_key = None
        self.created_message = None
        self.avail_sessions = []
        self.orient_map = {}
        self.chk_by_key = {}
        self.pill_by_key = {}
        self.thumb_by_key = {}

        self.setWindowTitle("Combine Multiple Sessions & Check Orientation")
        self.resize(880, 740)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        t = QLabel("Combine Multiple Sessions (Same Target)")
        t.setStyleSheet("font-size: 16px; font-weight: 700; color: #c084fc;")
        sub = QLabel(
            "Select 2 or more single observation sessions of the same target. "
            "Nebulocity analyzes framing rotation using star patterns & WCS headers and shows shot previews."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(t)
        lay.addWidget(sub)

        # Target selector
        t_row = QHBoxLayout()
        t_row.addWidget(QLabel("Select Astronomical Target:"))
        self.target_combo = QComboBox()
        self.target_combo.currentIndexChanged.connect(self._on_target_changed)
        t_row.addWidget(self.target_combo, 1)
        lay.addLayout(t_row)

        # Checklist scroll area
        self.list_scroll = QScrollArea()
        self.list_scroll.setWidgetResizable(True)
        self.list_scroll.setMinimumHeight(230)
        self.list_container = QWidget()
        self.list_lay = QVBoxLayout(self.list_container)
        self.list_lay.setSpacing(6)
        self.list_scroll.setWidget(self.list_container)
        lay.addWidget(self.list_scroll, 1)

        # Orientation banner + strip
        self.orient_box = QFrame()
        self.orient_box.setObjectName("SectionBox")
        ol = QVBoxLayout(self.orient_box)
        ol.setContentsMargins(12, 10, 12, 10)
        ol.setSpacing(6)
        self.orient_title = QLabel("Select at least 2 sessions to check sky orientation")
        self.orient_title.setStyleSheet("font-weight: 700; color: #e2e8f0;")
        self.orient_desc = QLabel("Compares camera rotation angle & framing overlap.")
        self.orient_desc.setWordWrap(True)
        self.orient_desc.setStyleSheet("font-size: 12px; color: #94a3b8;")
        ol.addWidget(self.orient_title)
        ol.addWidget(self.orient_desc)

        self.strip_scroll = QScrollArea()
        self.strip_scroll.setWidgetResizable(True)
        self.strip_scroll.setFixedHeight(148)
        self.strip_scroll.setVisible(False)
        self.strip_container = QWidget()
        self.strip_lay = QHBoxLayout(self.strip_container)
        self.strip_lay.setContentsMargins(0, 4, 0, 4)
        self.strip_lay.setSpacing(8)
        self.strip_scroll.setWidget(self.strip_container)
        ol.addWidget(self.strip_scroll)
        lay.addWidget(self.orient_box)

        # Folder name + launch stacker
        opts = QHBoxLayout()
        opts.addWidget(QLabel("Combined Name:"))
        self.in_name = QLineEdit()
        self.in_name.setPlaceholderText("Auto-generated folder name if left blank")
        self.chk_launch = QCheckBox("Automatically launch AstroStacker (StackingWizard)")
        self.chk_launch.setChecked(True)
        opts.addWidget(self.in_name, 1)
        opts.addWidget(self.chk_launch)
        lay.addLayout(opts)

        footer = QHBoxLayout()
        footer.addStretch(1)
        b_cancel = QPushButton("Cancel")
        b_cancel.clicked.connect(self.reject)
        self.btn_submit = QPushButton("Create Combined Session")
        self.btn_submit.setProperty("variant", "primary")
        self.btn_submit.clicked.connect(self._on_submit)
        footer.addWidget(b_cancel)
        footer.addWidget(self.btn_submit)
        lay.addLayout(footer)

        self.thumb_mgr.ready.connect(self._on_thumb_ready)
        self._populate_targets(target_cid)

    def _populate_targets(self, preferred_cid):
        groups = {}
        for s in self.backend.local_sessions:
            if s.get("is_combined") or s.get("is_restacked"):
                continue
            if (s.get("sub_fits_on_disk") or 0) <= 0 and (s.get("shots_taken") or 0) <= 0:
                continue
            cid = s["canonical_id"]
            if cid in ("sun", "moon"):
                continue
            groups.setdefault(cid, []).append(s)

        multi = [
            (cid, lst)
            for cid, lst in groups.items()
            if len(lst) >= 2 or (preferred_cid and cid == preferred_cid)
        ]
        multi.sort(key=lambda pair: (-len(pair[1]), pair[1][0]["display_name"]))

        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        if not multi:
            self.target_combo.addItem("No multi-session targets found", None)
            self.target_combo.blockSignals(False)
            return

        sel_idx = 0
        for i, (cid, lst) in enumerate(multi):
            tot_sec = sum(x.get("integration_seconds") or 0 for x in lst)
            label = f"{lst[0]['display_name']} — {len(lst)} Sessions ({tot_sec/3600:.1f}h total)"
            self.target_combo.addItem(label, cid)
            if preferred_cid and cid == preferred_cid:
                sel_idx = i
        self.target_combo.setCurrentIndex(sel_idx)
        self.target_combo.blockSignals(False)
        self._on_target_changed()

    def _clear_layout(self, lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _on_target_changed(self):
        cid = self.target_combo.currentData()
        self._clear_layout(self.list_lay)
        self.chk_by_key.clear()
        self.pill_by_key.clear()
        self.thumb_by_key.clear()
        self.orient_map.clear()

        if not cid:
            return
        self.avail_sessions = [
            s for s in self.backend.local_sessions
            if s["canonical_id"] == cid and not s.get("is_combined") and not s.get("is_restacked")
        ]
        self.avail_sessions.sort(key=lambda x: x.get("date_iso") or "", reverse=True)

        if self.avail_sessions:
            self.in_name.setText(f"{self.avail_sessions[0]['raw_target']} ({len(self.avail_sessions)} Sessions)")

        for s in self.avail_sessions:
            sk = s["session_key"]
            row_frame = QFrame()
            row_frame.setObjectName("MetaCell")
            rl = QHBoxLayout(row_frame)
            rl.setContentsMargins(8, 6, 8, 6)
            rl.setSpacing(10)

            chk = QCheckBox()
            chk.setChecked(True)
            chk.stateChanged.connect(self._schedule_orientation_check)
            self.chk_by_key[sk] = chk

            th = QPushButton("?")
            th.setFixedSize(72, 48)
            th.setStyleSheet("background-color: #030508; border: 1px solid #334155; border-radius: 5px; padding: 0;")
            th.setCursor(QCursor(Qt.PointingHandCursor))
            th.clicked.connect(partial(self._open_lightbox, sk))
            self.thumb_by_key[sk] = th
            pix = self.thumb_mgr.get_session_pixmap(s, 360, prefer_edits=False)
            if pix:
                self._set_btn_icon(th, pix)

            info = QVBoxLayout()
            l1 = QLabel(f"{s['folder_name']}  •  {s['date_iso']}")
            l1.setStyleSheet("font-weight: 700; font-size: 12px;")
            l2 = QLabel(f"{s['shots_stacked']}/{s['shots_taken']} subs ({s['exp_str']}s)  •  {s['integration_formatted']}  •  {s['filter']}")
            l2.setStyleSheet("font-size: 11px; color: #94a3b8;")
            info.addWidget(l1)
            info.addWidget(l2)

            pill = make_pill("Checking...", "INCOMPLETE")
            self.pill_by_key[sk] = pill

            rl.addWidget(chk)
            rl.addWidget(th)
            rl.addLayout(info, 1)
            rl.addWidget(pill)
            self.list_lay.addWidget(row_frame)

        self.list_lay.addStretch(1)
        self._schedule_orientation_check()

    def _set_btn_icon(self, btn, pix):
        btn.setText("")
        btn.setIcon(QIcon(pix.scaled(70, 46, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        btn.setIconSize(QSize(70, 46))

    @Slot(str, QPixmap)
    def _on_thumb_ready(self, ck, pix):
        for sk, btn in self.thumb_by_key.items():
            if ck == f"sr|{sk}|360":
                self._set_btn_icon(btn, pix)

    def _schedule_orientation_check(self):
        selected = [sk for sk, c in self.chk_by_key.items() if c.isChecked()]
        if len(selected) < 2:
            self._orient_seq += 1
            self.orient_title.setText("Select at least 2 sessions to check sky orientation")
            self.orient_desc.setText("Need 2 or more checked sessions to compare rotation.")
            self.strip_scroll.setVisible(False)
            for sk, pill in self.pill_by_key.items():
                pill.setText("Unchecked" if sk not in selected else "Single")
                pill.setStyleSheet(pill_style("INCOMPLETE"))
            return

        self._orient_seq += 1
        seq = self._orient_seq
        self.orient_title.setText(f"Analyzing sky orientation across {len(selected)} sessions...")
        self.orient_desc.setText("Matching stars & WCS Position Angle...")
        for sk in selected:
            if sk in self.pill_by_key:
                self.pill_by_key[sk].setText("Analyzing...")
                self.pill_by_key[sk].setStyleSheet(pill_style("INCOMPLETE"))

        w = AsyncWorker(self.backend.check_combine_orientations, selected)
        self._workers.add(w)
        w.signals.finished.connect(lambda res: self._on_orient_done(w, seq, selected, res))
        w.signals.error.connect(lambda msg: self._on_orient_err(w, seq, msg))
        self.pool.start(w)

    def _on_orient_done(self, w, seq, selected, data):
        self._workers.discard(w)
        if seq != self._orient_seq:
            return
        if not data or not data.get("ok"):
            self.orient_title.setText("Could not analyze session orientations")
            self.orient_desc.setText((data or {}).get("error") or "Check failed.")
            return

        self.orient_map = data.get("sessions") or {}
        for sk, pill in self.pill_by_key.items():
            info = self.orient_map.get(sk)
            if not info:
                pill.setText("Unchecked")
                pill.setStyleSheet(pill_style("INCOMPLETE"))
            else:
                pill.setText(info.get("badge_text") or "—")
                pill.setStyleSheet(pill_style(info.get("status") or "INCOMPLETE"))
                pill.setToolTip(info.get("detail") or "")

        st = data.get("overall_status")
        mx = data.get("max_offset_deg")
        if st == "ALIGNED":
            self.orient_title.setText(f"Orientations Match ({mx}° max offset)")
            self.orient_title.setStyleSheet("font-weight: 700; color: #34d399;")
        elif st == "WARN_FLIPPED":
            self.orient_title.setText(f"Flipped Orientation Detected (~{mx}° off)")
            self.orient_title.setStyleSheet("font-weight: 700; color: #f87171;")
        elif st == "WARN_ROTATED":
            self.orient_title.setText(f"Rotation Offset Detected ({mx}° off)")
            self.orient_title.setStyleSheet("font-weight: 700; color: #fbbf24;")
        else:
            self.orient_title.setText("Orientation Check Complete")
            self.orient_title.setStyleSheet("font-weight: 700; color: #e2e8f0;")
        self.orient_desc.setText(data.get("summary_text") or "")

        # Populate strip
        self._clear_layout(self.strip_lay)
        s_map = {s["session_key"]: s for s in self.avail_sessions}
        for sk in selected:
            s = s_map.get(sk)
            if not s:
                continue
            info = self.orient_map.get(sk) or {}
            card = QFrame()
            card.setObjectName("MetaCell")
            card.setFixedSize(164, 132)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(6, 6, 6, 6)
            cl.setSpacing(3)
            b = QPushButton("View")
            b.setFixedSize(150, 82)
            b.setStyleSheet("background-color: #030508; border: 1px solid #334155; padding: 0;")
            b.clicked.connect(partial(self._open_lightbox, sk))
            pix = self.thumb_mgr.cache.get(f"sr|{sk}|360") or self.thumb_mgr.cache.get(f"s|{sk}|480")
            if pix:
                b.setText("")
                b.setIcon(QIcon(pix.scaled(148, 80, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
                b.setIconSize(QSize(148, 80))
            lbl = QLabel(f"{s['date_iso'][:10]} • {info.get('badge_text') or ''}")
            lbl.setStyleSheet("font-size: 10px; color: #cbd5e1;")
            cl.addWidget(b)
            cl.addWidget(lbl)
            self.strip_lay.addWidget(card)
        self.strip_lay.addStretch(1)
        self.strip_scroll.setVisible(len(selected) > 0)

    def _on_orient_err(self, w, seq, msg):
        self._workers.discard(w)
        if seq == self._orient_seq:
            self.orient_title.setText("Orientation check error")
            self.orient_desc.setText(msg)

    def _open_lightbox(self, sk):
        s = next((x for x in self.avail_sessions if x["session_key"] == sk), None)
        if not s:
            return
        info = self.orient_map.get(sk) or {}
        caption = f"{s['folder_name']} • {s['date_iso']} • {s['shots_stacked']}/{s['shots_taken']} subs • {s['integration_formatted']}"
        if info.get("detail"):
            caption += f"\n{info['detail']}"
        dlg = ShotLightboxDialog(
            s["display_name"],
            caption,
            badge_text=info.get("badge_text") or "",
            badge_kind=info.get("status") or "INCOMPLETE",
            parent=self,
        )
        # Render high-res preview cleanly in background
        def _load_hi():
            p = self.backend.get_preview_path(s)
            if p and os.path.isfile(p):
                img = QImage(p)
                return None if img.isNull() else img
            fp = self.backend.orientation_analyzer.get_representative_fits(s)
            jb = self.backend.render_fits_thumbnail(fp, max_dim=1100)
            if not jb:
                return None
            img = QImage.fromData(jb, "JPEG")
            return None if img.isNull() else img

        w = AsyncWorker(_load_hi)
        self._workers.add(w)
        w.signals.finished.connect(lambda img: (self._workers.discard(w), img and dlg.set_pixmap(QPixmap.fromImage(img))))
        w.signals.error.connect(lambda _e: self._workers.discard(w))
        self.pool.start(w)
        dlg.exec()

    def _on_submit(self):
        selected = [sk for sk, c in self.chk_by_key.items() if c.isChecked()]
        if len(selected) < 2:
            QMessageBox.warning(self, "Combine Sessions", "Please select at least 2 sessions to combine.")
            return
        self.btn_submit.setEnabled(False)
        self.btn_submit.setText("Creating Hardlinks...")
        name = self.in_name.text().strip()
        launch = self.chk_launch.isChecked()

        w = AsyncWorker(self.backend.combine_sessions, selected, name, launch)
        self._workers.add(w)

        def _ok(res):
            self._workers.discard(w)
            self.btn_submit.setEnabled(True)
            self.btn_submit.setText("Create Combined Session")
            if not res or not res.get("ok"):
                QMessageBox.warning(self, "Combine Failed", (res or {}).get("error") or "Failed.")
                return
            self.created_session_key = res.get("session_key")
            self.created_message = res.get("message")
            self.accept()

        def _err(msg):
            self._workers.discard(w)
            self.btn_submit.setEnabled(True)
            self.btn_submit.setText("Create Combined Session")
            QMessageBox.warning(self, "Combine Error", msg)

        w.signals.finished.connect(_ok)
        w.signals.error.connect(_err)
        self.pool.start(w)


class UploadObservationDialog(_SafeAsyncDialog):
    def __init__(self, backend, pool, file_path=None, session_key=None, edited_key=None, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.pool = pool
        self._session_key = session_key
        self._uploaded_paths = set()
        self._thumb_req_id = 0
        self.did_upload = False
        self.chosen_file_path = ""
        self.chosen_preview_path = ""
        self.is_raster = False
        self.uploaded_title = ""
        self.uploaded_message = ""

        self.setWindowTitle("Upload Observation to Nebulocity.space")
        self.resize(650, 720)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        t = QLabel("Upload Observation to Nebulocity.space")
        t.setStyleSheet("font-size: 16px; font-weight: 700; color: #34d399;")
        lay.addWidget(t)

        self.alert_lbl = QLabel("")
        self.alert_lbl.setWordWrap(True)
        self.alert_lbl.setVisible(False)
        self.alert_lbl.setStyleSheet(
            "background-color: rgba(239, 68, 68, 0.16); border: 1px solid rgba(239, 68, 68, 0.5); "
            "color: #fca5a5; border-radius: 6px; padding: 8px;"
        )
        lay.addWidget(self.alert_lbl)

        # File chooser box
        fbox = QFrame()
        fbox.setObjectName("SectionBox")
        fl = QVBoxLayout(fbox)

        self.cand_row = QWidget()
        crow = QHBoxLayout(self.cand_row)
        crow.setContentsMargins(0, 0, 0, 4)
        crow.addWidget(QLabel("Choose Edit / Stack:"))
        self.cb_candidate = QComboBox()
        self.cb_candidate.currentIndexChanged.connect(self._on_candidate_changed)
        crow.addWidget(self.cb_candidate, 1)
        self.cand_row.setVisible(False)
        fl.addWidget(self.cand_row)

        f_content_row = QHBoxLayout()
        f_content_row.setSpacing(10)

        self.lbl_thumb = QLabel("No\nPreview")
        self.lbl_thumb.setFixedSize(96, 68)
        self.lbl_thumb.setAlignment(Qt.AlignCenter)
        self.lbl_thumb.setStyleSheet(
            "background-color: #04060a; border: 1px solid #1e293b; border-radius: 6px; "
            "color: #64748b; font-size: 10px;"
        )
        f_content_row.addWidget(self.lbl_thumb)

        f_info_col = QVBoxLayout()
        f_info_col.setSpacing(4)

        row1 = QHBoxLayout()
        self.lbl_file = QLabel("Inspecting candidate...")
        self.lbl_file.setStyleSheet("color: #2dd4bf; font-family: Consolas, monospace; font-size: 12px;")
        self.lbl_file.setWordWrap(True)
        btn_browse_f = QPushButton("Browse File...")
        btn_browse_f.clicked.connect(self._browse_file)
        row1.addWidget(self.lbl_file, 1)
        row1.addWidget(btn_browse_f)
        f_info_col.addLayout(row1)

        self.prev_row_widget = QWidget()
        row2 = QHBoxLayout(self.prev_row_widget)
        row2.setContentsMargins(0, 2, 0, 0)
        self.lbl_prev = QLabel("Auto-stretch FITS preview (or attach companion JPG/PNG)")
        self.lbl_prev.setStyleSheet("color: #94a3b8; font-size: 12px;")
        btn_prev = QPushButton("Custom Preview...")
        btn_prev.clicked.connect(self._browse_preview)
        self.btn_clear_prev = QPushButton("Clear")
        self.btn_clear_prev.setVisible(False)
        self.btn_clear_prev.clicked.connect(self._clear_preview)
        row2.addWidget(self.lbl_prev, 1)
        row2.addWidget(btn_prev)
        row2.addWidget(self.btn_clear_prev)
        f_info_col.addWidget(self.prev_row_widget)

        self.chk_keep_open = QCheckBox("Keep dialog open after upload to upload another edit")
        self.chk_keep_open.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        self.chk_keep_open.setVisible(False)
        f_info_col.addWidget(self.chk_keep_open)

        f_content_row.addLayout(f_info_col, 1)
        fl.addLayout(f_content_row)
        lay.addWidget(fbox)

        # Form grid
        form = QGridLayout()
        form.setSpacing(8)
        form.addWidget(QLabel("Observation Title *"), 0, 0, 1, 2)
        self.in_title = QLineEdit()
        form.addWidget(self.in_title, 1, 0, 1, 2)

        form.addWidget(QLabel("Telescope / Rig *"), 2, 0)
        form.addWidget(QLabel("Optical Filter *"), 2, 1)
        self.cb_equipment = QComboBox()
        self.cb_equipment.setEditable(True)
        self.cb_filter = QComboBox()
        self.cb_filter.setEditable(True)
        form.addWidget(self.cb_equipment, 3, 0)
        form.addWidget(self.cb_filter, 3, 1)

        form.addWidget(QLabel("Object Type"), 4, 0)
        form.addWidget(QLabel("Constellation"), 4, 1)
        self.cb_type = QComboBox()
        self.cb_type.addItems([
            "Nebula", "Emission Nebula", "Planetary Nebula", "Reflection Nebula",
            "Dark Nebula", "Supernova Remnant", "Galaxy", "Spiral Galaxy",
            "Open Cluster", "Globular Cluster", "Star Cluster", "Double Star",
            "Comet", "Solar System", "Deep Sky"
        ])
        self.in_const = QLineEdit()
        form.addWidget(self.cb_type, 5, 0)
        form.addWidget(self.in_const, 5, 1)

        form.addWidget(QLabel("Total Integration / Exposure"), 6, 0)
        form.addWidget(QLabel("Observation Date"), 6, 1)
        self.in_exp = QLineEdit()
        self.in_date = QLineEdit()
        form.addWidget(self.in_exp, 7, 0)
        form.addWidget(self.in_date, 7, 1)

        form.addWidget(QLabel("Focal Length (mm)"), 8, 0)
        form.addWidget(QLabel("Visibility"), 8, 1)
        self.in_focal = QLineEdit()
        self.cb_vis = QComboBox()
        self.cb_vis.addItem("Public Gallery & Sky Map", "0")
        self.cb_vis.addItem("Private (Only Me & Admins)", "1")
        form.addWidget(self.in_focal, 9, 0)
        form.addWidget(self.cb_vis, 9, 1)

        form.addWidget(QLabel("Sky Coordinates / Plate-Solve Hint"), 10, 0, 1, 2)
        self.in_hint = QLineEdit()
        form.addWidget(self.in_hint, 11, 0, 1, 2)
        lay.addLayout(form)

        # Progress bar
        self.prog_wrap = QWidget()
        self.prog_wrap.setVisible(False)
        pl = QVBoxLayout(self.prog_wrap)
        pl.setContentsMargins(0, 4, 0, 0)
        self.prog_lbl = QLabel("Preparing upload...")
        self.prog_lbl.setStyleSheet("color: #2dd4bf; font-size: 12px;")
        self.prog_bar = QProgressBar()
        self.prog_bar.setRange(0, 100)
        pl.addWidget(self.prog_lbl)
        pl.addWidget(self.prog_bar)
        lay.addWidget(self.prog_wrap)

        lay.addStretch(1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        b_cancel = QPushButton("Cancel")
        b_cancel.clicked.connect(self.reject)
        self.btn_upload = QPushButton("Upload to Nebulocity")
        self.btn_upload.setProperty("variant", "primary")
        self.btn_upload.clicked.connect(self._on_submit)
        btns.addWidget(b_cancel)
        btns.addWidget(self.btn_upload)
        lay.addLayout(btns)

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(300)
        self.poll_timer.timeout.connect(self._poll_upload)

        self._inspect_async(file_path=file_path, session_key=session_key, edited_key=edited_key)

    def _on_candidate_changed(self, idx):
        if idx < 0:
            return
        path = self.cb_candidate.itemData(idx)
        if path and path != self.chosen_file_path:
            self._inspect_async(file_path=path, session_key=self._session_key)

    def _inspect_async(self, **kwargs):
        w = AsyncWorker(self.backend.inspect_upload_candidate, **kwargs)
        self._workers.add(w)
        def _done(res):
            self._workers.discard(w)
            if not self._closed:
                self._populate(res)
        w.signals.finished.connect(_done)
        w.signals.error.connect(lambda _e: self._workers.discard(w))
        self.pool.start(w)

    def _populate(self, data):
        if not data:
            return
        if data.get("session_key") and not self._session_key:
            self._session_key = data["session_key"]
        meta = data.get("metadata") or {}
        self.chosen_file_path = data.get("file_path") or ""
        self.chosen_preview_path = data.get("preview_path") or ""
        self.is_raster = bool(data.get("is_raster"))

        cands = data.get("candidate_files") or []
        if len(cands) > 1:
            self.cb_candidate.blockSignals(True)
            self.cb_candidate.clear()
            for c in cands:
                c_path = c.get("path") or ""
                lbl = c.get("label") or os.path.basename(c_path)
                norm_cp = os.path.normcase(os.path.abspath(c_path)) if c_path else ""
                if norm_cp and norm_cp in self._uploaded_paths and "[✓ Uploaded]" not in lbl:
                    lbl = lbl.replace("[Ready to Upload]", "[✓ Uploaded]")
                    if "[✓ Uploaded]" not in lbl:
                        lbl = f"[✓ Uploaded] {lbl}"
                self.cb_candidate.addItem(lbl, c_path)
            cur_idx = self.cb_candidate.findData(self.chosen_file_path)
            if cur_idx < 0 and self.chosen_file_path:
                norm_chosen = os.path.normcase(os.path.abspath(self.chosen_file_path))
                for i in range(self.cb_candidate.count()):
                    ip = self.cb_candidate.itemData(i)
                    if ip and os.path.normcase(os.path.abspath(ip)) == norm_chosen:
                        cur_idx = i
                        break
            if cur_idx >= 0:
                self.cb_candidate.setCurrentIndex(cur_idx)
            self.cb_candidate.blockSignals(False)
            self.cand_row.setVisible(True)
            self.chk_keep_open.setVisible(True)
        else:
            self.cand_row.setVisible(False)
            self.chk_keep_open.setVisible(False)

        self._load_thumb_async()

        if self.chosen_file_path:
            badge = f"{data.get('source_badge')} • " if data.get("source_badge") else ""
            self.lbl_file.setText(f"{badge}{data.get('file_name')} ({data.get('file_size_mb')} MB)")
            self.lbl_file.setToolTip(self.chosen_file_path)
            col = "#fbbf24" if data.get("file_source") == "raw_master" else "#2dd4bf"
            self.lbl_file.setStyleSheet(f"color: {col}; font-family: Consolas, monospace; font-size: 12px;")
        else:
            self.lbl_file.setText("No file selected — click Browse File...")
            self.lbl_file.setStyleSheet("color: #fbbf24; font-size: 12px;")

        self.prev_row_widget.setVisible(not self.is_raster)
        self._update_prev_display()

        self.in_title.setText(meta.get("title") or "")
        self.cb_equipment.clear()
        self.cb_equipment.addItems(data.get("known_equipment") or ["DWARF 3"])
        self.cb_equipment.setCurrentText(meta.get("equipment") or "DWARF 3")

        self.cb_filter.clear()
        self.cb_filter.addItems(data.get("known_filters") or ["Duo-Band"])
        self.cb_filter.setCurrentText(meta.get("filter") or "Duo-Band")

        otype = meta.get("object_type") or ""
        idx = self.cb_type.findText(otype, Qt.MatchFixedString)
        if idx >= 0:
            self.cb_type.setCurrentIndex(idx)

        self.in_const.setText(meta.get("constellation") or "")
        self.in_exp.setText(meta.get("exposure") or "")
        self.in_date.setText(meta.get("date_obs") or "")
        self.in_focal.setText(meta.get("focal_length") or "")
        self.in_hint.setText(meta.get("plate_hint") or "")
        is_priv = str(meta.get("is_private") or "0") in ("1", "true", "True")
        self.cb_vis.setCurrentIndex(1 if is_priv else 0)

    def _update_prev_display(self):
        if self.chosen_preview_path:
            self.lbl_prev.setText(os.path.basename(self.chosen_preview_path))
            self.lbl_prev.setStyleSheet("color: #34d399; font-size: 12px;")
            self.btn_clear_prev.setVisible(True)
        else:
            self.lbl_prev.setText("Auto-stretch FITS preview (or attach companion JPG/PNG)")
            self.lbl_prev.setStyleSheet("color: #94a3b8; font-size: 12px;")
            self.btn_clear_prev.setVisible(False)

    def _browse_file(self):
        eds = self.backend.settings.get("edited_folders") or []
        pics = os.path.join(os.path.expanduser("~"), "Pictures")
        start = eds[0] if (eds and os.path.isdir(eds[0])) else (pics if os.path.isdir(pics) else os.path.expanduser("~"))
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Observation to Upload",
            start,
            "Astronomy Images (*.fits *.fit *.fts *.tif *.tiff *.png *.jpg *.jpeg);;All Files (*.*)",
        )
        if chosen:
            self._inspect_async(file_path=os.path.normpath(chosen))

    def _load_thumb_async(self):
        self._thumb_req_id += 1
        req_id = self._thumb_req_id
        src_path = self.chosen_preview_path or self.chosen_file_path
        if not src_path or not os.path.isfile(src_path):
            self.lbl_thumb.clear()
            self.lbl_thumb.setText("No\nPreview")
            return
        self.lbl_thumb.clear()
        self.lbl_thumb.setText("Loading...")

        def _render():
            ext_l = os.path.splitext(src_path)[1].lower()
            if ext_l in (".fits", ".fit", ".fts"):
                jb = self.backend.render_fits_thumbnail(src_path, max_dim=240)
                if not jb:
                    return None
                img = QImage.fromData(jb, "JPEG")
                return None if img.isNull() else img
            img = QImage(src_path)
            if img.isNull():
                return None
            return img.scaled(192, 136, Qt.KeepAspectRatio, Qt.SmoothTransformation)

        w = AsyncWorker(_render)
        self._workers.add(w)

        def _done(img):
            self._workers.discard(w)
            if self._closed or req_id != self._thumb_req_id:
                return
            if img is not None and not img.isNull():
                pix = QPixmap.fromImage(img)
                _apply_cover_pixmap(self.lbl_thumb, pix)
            else:
                self.lbl_thumb.clear()
                self.lbl_thumb.setText("No\nPreview")

        def _err(_msg):
            self._workers.discard(w)
            if not self._closed and req_id == self._thumb_req_id:
                self.lbl_thumb.clear()
                self.lbl_thumb.setText("No\nPreview")

        w.signals.finished.connect(_done)
        w.signals.error.connect(_err)
        self.pool.start(w)

    def _browse_preview(self):
        start = os.path.dirname(self.chosen_file_path) if self.chosen_file_path else os.path.expanduser("~")
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Select Custom Preview Image", start, "Preview Images (*.jpg *.jpeg *.png);;All Files (*.*)"
        )
        if chosen:
            self.chosen_preview_path = os.path.normpath(chosen)
            self._update_prev_display()
            self._load_thumb_async()

    def _clear_preview(self):
        self.chosen_preview_path = ""
        self._update_prev_display()
        self._load_thumb_async()

    def _on_submit(self):
        self.alert_lbl.setVisible(False)
        if not self.chosen_file_path or not os.path.isfile(self.chosen_file_path):
            self.alert_lbl.setText("Please select a valid observation file to upload.")
            self.alert_lbl.setVisible(True)
            return
        payload = {
            "file_path": self.chosen_file_path,
            "preview_path": self.chosen_preview_path,
            "title": self.in_title.text().strip(),
            "equipment": self.cb_equipment.currentText().strip(),
            "filter": self.cb_filter.currentText().strip(),
            "object_type": self.cb_type.currentText(),
            "constellation": self.in_const.text().strip(),
            "exposure": self.in_exp.text().strip(),
            "date_obs": self.in_date.text().strip(),
            "focal_length": self.in_focal.text().strip(),
            "plate_hint": self.in_hint.text().strip(),
            "is_private": self.cb_vis.currentData() or "0",
        }
        if not payload["title"] or not payload["equipment"] or not payload["filter"]:
            self.alert_lbl.setText("Title, Telescope/Rig, and Optical Filter are required.")
            self.alert_lbl.setVisible(True)
            return

        res = self.backend.start_upload_to_nebulocity(payload)
        if not res.get("ok"):
            if res.get("needs_auth"):
                if self._prompt_reauth(res.get("error") or "Your Nebulocity login session expired. Please sign in again."):
                    self._on_submit()
                return
            self.alert_lbl.setText(res.get("error") or "Failed to start upload.")
            self.alert_lbl.setVisible(True)
            return

        self.btn_upload.setEnabled(False)
        self.btn_upload.setText("Uploading...")
        self.prog_wrap.setVisible(True)
        self.prog_lbl.setStyleSheet("color: #2dd4bf; font-size: 12px;")
        self.prog_bar.setValue(0)
        self.poll_timer.start()

    def _prompt_reauth(self, message):
        auth_user = self.backend.settings.get("auth_user")
        prefill = auth_user.get("username") if isinstance(auth_user, dict) else None
        dlg = AuthDialog(self.backend, self.pool, parent=self, message=message, prefill_identifier=prefill)
        if dlg.exec() == QDialog.Accepted:
            self.alert_lbl.setVisible(False)
            return True
        self.alert_lbl.setText(message)
        self.alert_lbl.setVisible(True)
        return False

    def _poll_upload(self):
        if self._closed:
            return
        prog = dict(self.backend.upload_progress)
        self.prog_bar.setValue(int(prog.get("percent") or 0))
        self.prog_lbl.setText(prog.get("message") or "Uploading...")
        st = prog.get("status")
        if st == "done":
            self.poll_timer.stop()
            self.did_upload = True
            self.uploaded_title = (prog.get("item") or {}).get("title") or self.in_title.text().strip()
            self.uploaded_message = prog.get("message") or ""
            if self.chosen_file_path:
                self._uploaded_paths.add(os.path.normcase(os.path.abspath(self.chosen_file_path)))
            if self.chk_keep_open.isChecked() and self.cb_candidate.count() > 1:
                self.btn_upload.setEnabled(True)
                self.btn_upload.setText("Upload to Nebulocity")
                self.prog_bar.setValue(100)
                self.prog_lbl.setStyleSheet("color: #34d399; font-size: 12px; font-weight: 600;")
                done_txt = self.uploaded_message or f"Uploaded '{self.uploaded_title}'!"
                self.prog_lbl.setText(f"✓ {done_txt} Select another edit above to upload it too.")
                cur_idx = self.cb_candidate.currentIndex()
                if cur_idx >= 0:
                    cur_txt = self.cb_candidate.itemText(cur_idx)
                    if "[✓ Uploaded]" not in cur_txt:
                        cur_txt = cur_txt.replace("[Ready to Upload]", "[✓ Uploaded]")
                        if "[✓ Uploaded]" not in cur_txt:
                            cur_txt = f"[✓ Uploaded] {cur_txt}"
                        self.cb_candidate.setItemText(cur_idx, cur_txt)
                # Advance automatically to the next unuploaded candidate if available
                next_idx = -1
                for i in range(self.cb_candidate.count()):
                    if i == cur_idx:
                        continue
                    ip = self.cb_candidate.itemData(i)
                    itxt = self.cb_candidate.itemText(i)
                    norm_ip = os.path.normcase(os.path.abspath(ip)) if ip else ""
                    if norm_ip not in self._uploaded_paths and "[✓ Uploaded]" not in itxt:
                        next_idx = i
                        break
                if next_idx >= 0:
                    self.cb_candidate.setCurrentIndex(next_idx)
                return
            self.accept()
        elif st == "error":
            self.poll_timer.stop()
            self.btn_upload.setEnabled(True)
            self.btn_upload.setText("Retry Upload")
            err_msg = prog.get("error") or prog.get("message") or "Upload failed."
            if prog.get("needs_auth"):
                if self._prompt_reauth(err_msg):
                    self._on_submit()
                return
            self.alert_lbl.setText(err_msg)
            self.alert_lbl.setVisible(True)


class HelpGuideDialog(QDialog):
    def __init__(self, backend, parent=None, on_open_feedback=None):
        super().__init__(parent)
        self.backend = backend
        self.on_open_feedback = on_open_feedback
        self.setWindowTitle("Nebulocity Desktop — User Guide & Shortcuts")
        self.resize(620, 560)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr = QLabel("Nebulocity Desktop — Quick Start & Pipeline Guide")
        hdr.setStyleSheet("font-size: 16px; font-weight: 700; color: #2dd4bf;")
        lay.addWidget(hdr)

        body = QLabel(
            "<b>Supported Telescopes & Rigs</b><br>"
            "Auto-detects sessions from <b>DWARF II / DWARF 3</b>, <b>ZWO Seestar S50 / S30</b>, "
            "<b>Vaonis Vespera / Stellina</b>, <b>Celestron Origin</b>, <b>Unistellar eVscope / Odyssey</b>, "
            "<b>ZWO ASIAIR</b>, <b>N.I.N.A.</b>, <b>Siril</b>, and any standard FITS folder.<br><br>"
            "<b>1. Sessions -> AstroStacker</b><br>"
            "Select any session (or right-click it) and click <b>1. Stack in AstroStacker</b>. "
            "Nebulocity automatically excludes autostacked masters and attaches matching biases, darks, and flats.<br><br>"
            "<b>2. Stacked -> AstroWizard</b><br>"
            "Click <b>2. Edit in AstroWizard</b> to stretch, denoise, and export your final image or FITS into your Edited Photos folder.<br><br>"
            "<b>3. Upload & Automatic Sky Map Plate-Solving</b><br>"
            "Click <b>3. Upload to Nebulocity</b> from the Session Inspector (or pick any matched edit in Available Edits). "
            "After upload, Nebulocity automatically runs on-server plate solving to place your image accurately on the Sky Map.<br><br>"
            "<b>4. Multi-Session Combining, Sky Planner & In-App Renaming</b><br>"
            "Use <b>Combine Sessions...</b> (or right-click a target in <b>Targets</b>) to align and stack multiple nights together. "
            "Use <b>Sky Planner</b> (with 360° photo horizon obstruction mapping) to plan tonight's unobstructed targets and discover community gaps on Nebulocity. "
            "Use <b>Rename</b> in the Inspector or right-click menu to give any session a custom display name without touching files on disk.<br><br>"
            "<b>5. Keyboard Shortcuts & Context Menus</b><br>"
            "<b>F5</b> Sync & Rescan • <b>Ctrl+F</b> Search • <b>Ctrl+,</b> Settings • <b>F1</b> User Guide.<br>"
            "Right-click any card or table row for quick actions and issue reporting."
        )
        body.setWordWrap(True)
        body.setStyleSheet("color: #cbd5e1; font-size: 13px; line-height: 1.45;")
        lay.addWidget(body, 1)

        btns = QHBoxLayout()
        btn_fb = QPushButton("Report Issue / Send Feedback...")
        btn_fb.setProperty("variant", "accent")
        def _go_fb():
            self.accept()
            if callable(self.on_open_feedback):
                self.on_open_feedback()
        btn_fb.clicked.connect(_go_fb)
        btn_site = QPushButton("Open nebulocity.space")
        btn_site.clicked.connect(lambda: webbrowser.open(self.backend.settings.get("website_url") or "https://nebulocity.space"))
        btn_close = QPushButton("Close")
        btn_close.setProperty("variant", "primary")
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_fb)
        btns.addWidget(btn_site)
        btns.addStretch(1)
        btns.addWidget(btn_close)
        lay.addLayout(btns)


class FeedbackDialog(_SafeAsyncDialog):
    def __init__(self, backend, pool, category="feedback", title="", context_info="", parent=None):
        super().__init__(parent)
        self.backend = backend
        self.pool = pool
        self.setWindowTitle("Report Issue, Feature Request, or Feedback")
        self.resize(560, 560)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr = QLabel("Send Feedback to Nebulocity")
        hdr.setStyleSheet("font-size: 16px; font-weight: 700; color: #2dd4bf;")
        lay.addWidget(hdr)

        sub = QLabel("Report a bug, suggest a new feature, or share feedback to help improve Nebulocity.")
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(sub)

        self.alert_lbl = QLabel("")
        self.alert_lbl.setWordWrap(True)
        self.alert_lbl.setVisible(False)
        lay.addWidget(self.alert_lbl)

        lay.addWidget(QLabel("Category"))
        self.cb_cat = QComboBox()
        self.cb_cat.addItem("Bug / Issue", "bug")
        self.cb_cat.addItem("Feature Request", "feature")
        self.cb_cat.addItem("General Feedback", "feedback")
        idx_c = self.cb_cat.findData(category)
        if idx_c >= 0:
            self.cb_cat.setCurrentIndex(idx_c)
        lay.addWidget(self.cb_cat)

        self.in_ctx = QLineEdit(str(context_info or "").strip())
        self.in_ctx.setPlaceholderText("Optional context (session, file, or observation)")
        if context_info:
            lay.addWidget(QLabel("Context"))
            lay.addWidget(self.in_ctx)
        else:
            self.in_ctx.setVisible(False)

        lay.addWidget(QLabel("Summary / Title *"))
        self.in_title = QLineEdit(str(title or "").strip())
        self.in_title.setPlaceholderText("Short summary of the issue or idea")
        lay.addWidget(self.in_title)

        lay.addWidget(QLabel("Details *"))
        self.in_desc = QPlainTextEdit()
        self.in_desc.setPlaceholderText("Describe what happened, steps to reproduce, or what you would like to see...")
        self.in_desc.setMinimumHeight(110)
        lay.addWidget(self.in_desc, 1)

        auth_user = self.backend.settings.get("auth_user")
        has_email = isinstance(auth_user, dict) and bool(auth_user.get("email"))
        self.lbl_email = QLabel("Contact Email (optional)")
        self.in_email = QLineEdit()
        self.in_email.setPlaceholderText("you@example.com (if you'd like a reply)")
        if has_email:
            self.lbl_email.setVisible(False)
            self.in_email.setVisible(False)
        lay.addWidget(self.lbl_email)
        lay.addWidget(self.in_email)

        hist_row = QHBoxLayout()
        self.hist_lbl = QLabel("Recent Submissions")
        self.hist_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #cbd5e1; margin-top: 4px;")
        self.hist_lbl.setVisible(False)
        self.btn_refresh_hist = QPushButton("Refresh")
        self.btn_refresh_hist.setFixedHeight(24)
        self.btn_refresh_hist.setVisible(False)
        self.btn_refresh_hist.clicked.connect(self._load_history_async)
        hist_row.addWidget(self.hist_lbl)
        hist_row.addStretch(1)
        hist_row.addWidget(self.btn_refresh_hist)
        lay.addLayout(hist_row)

        self.hist_box = QPlainTextEdit()
        self.hist_box.setReadOnly(True)
        self.hist_box.setMaximumHeight(130)
        self.hist_box.setVisible(False)
        self.hist_box.setStyleSheet("font-size: 11px; color: #cbd5e1;")
        lay.addWidget(self.hist_box)

        btns = QHBoxLayout()
        b_kofi = QPushButton("Support on Ko-fi")
        b_kofi.setToolTip("Support Nebulocity development and hosting on Ko-fi (ko-fi.com/aafuni)")
        b_kofi.setStyleSheet(
            "QPushButton { border: 1px solid rgba(244, 114, 182, 0.48); color: #f472b6; "
            "background-color: rgba(244, 114, 182, 0.10); border-radius: 7px; padding: 6px 12px; font-weight: 600; }"
            "QPushButton:hover { background-color: rgba(244, 114, 182, 0.20); border-color: #f472b6; }"
        )
        b_kofi.clicked.connect(lambda: webbrowser.open("https://ko-fi.com/aafuni"))
        btns.addWidget(b_kofi)
        btns.addStretch(1)
        b_cancel = QPushButton("Close")
        b_cancel.clicked.connect(self.reject)
        self.btn_submit = QPushButton("Submit Feedback")
        self.btn_submit.setProperty("variant", "primary")
        self.btn_submit.clicked.connect(self._on_submit)
        btns.addWidget(b_cancel)
        btns.addWidget(self.btn_submit)
        lay.addLayout(btns)

        self._load_history_async()

    def _show_alert(self, msg, is_error=True):
        if is_error:
            self.alert_lbl.setStyleSheet(
                "background-color: rgba(239, 68, 68, 0.16); border: 1px solid rgba(239, 68, 68, 0.5); "
                "color: #fca5a5; border-radius: 6px; padding: 8px;"
            )
        else:
            self.alert_lbl.setStyleSheet(
                "background-color: rgba(16, 185, 129, 0.16); border: 1px solid rgba(16, 185, 129, 0.5); "
                "color: #6ee7b7; border-radius: 6px; padding: 8px;"
            )
        self.alert_lbl.setText(msg)
        self.alert_lbl.setVisible(True)

    def _load_history_async(self):
        if not self.backend.settings.get("auth_cookie"):
            return
        self.btn_refresh_hist.setEnabled(False)
        w = AsyncWorker(self.backend.fetch_feedback_history)
        self._workers.add(w)
        def _done(res):
            self._workers.discard(w)
            if self._closed:
                return
            self.btn_refresh_hist.setEnabled(True)
            items = (res or {}).get("items") or []
            if res and res.get("ok") and res.get("authenticated") and items:
                lines = []
                for it in items[:15]:
                    lines.append(
                        f"#{it.get('id')} [{str(it.get('status') or 'open').upper()}] {it.get('title')} ({str(it.get('created_at') or '')[:10]})"
                    )
                    notes = str(it.get("admin_notes") or "").strip()
                    if notes:
                        lines.append(f"   Reply: {notes}")
                self.hist_lbl.setText(f"Recent Submissions ({len(items)})")
                self.hist_box.setPlainText("\n".join(lines))
                self.hist_lbl.setVisible(True)
                self.btn_refresh_hist.setVisible(True)
                self.hist_box.setVisible(True)
        def _err(_e):
            self._workers.discard(w)
            if not self._closed:
                self.btn_refresh_hist.setEnabled(True)
        w.signals.finished.connect(_done)
        w.signals.error.connect(_err)
        self.pool.start(w)

    def _on_submit(self):
        title = self.in_title.text().strip()
        desc = self.in_desc.toPlainText().strip()
        if not title:
            self._show_alert("Please enter a short summary/title.")
            return
        if not desc:
            self._show_alert("Please enter details describing your issue, request, or feedback.")
            return
        self.btn_submit.setEnabled(False)
        self.btn_submit.setText("Submitting...")
        self.alert_lbl.setVisible(False)
        payload = {
            "category": self.cb_cat.currentData() or "feedback",
            "title": title,
            "description": desc,
            "email": self.in_email.text().strip(),
            "context_info": self.in_ctx.text().strip(),
        }
        w = AsyncWorker(self.backend.submit_feedback, payload)
        self._workers.add(w)
        def _done(res):
            self._workers.discard(w)
            if self._closed:
                return
            self.btn_submit.setEnabled(True)
            self.btn_submit.setText("Submit Feedback")
            if res and res.get("ok"):
                self.in_title.clear()
                self.in_desc.clear()
                self._show_alert(res.get("message") or "Submitted! Thank you.", is_error=False)
                self._load_history_async()
            else:
                self._show_alert((res or {}).get("error") or "Could not submit feedback.")
        def _err(msg):
            self._workers.discard(w)
            if self._closed:
                return
            self.btn_submit.setEnabled(True)
            self.btn_submit.setText("Submit Feedback")
            self._show_alert(f"Connection error: {msg}")
        w.signals.finished.connect(_done)
        w.signals.error.connect(_err)
        self.pool.start(w)


# ---------------------------------------------------------------------------
# Main Window
# ---------------------------------------------------------------------------

SORT_KEY_ROLE = Qt.UserRole + 1


class SortableTableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts by an explicit numeric/tuple key when provided, else case-insensitive text."""

    def __init__(self, text, sort_key=None):
        super().__init__(str(text))
        if sort_key is not None:
            self.setData(SORT_KEY_ROLE, sort_key)

    def __lt__(self, other):
        if isinstance(other, QTableWidgetItem):
            k1 = self.data(SORT_KEY_ROLE)
            k2 = other.data(SORT_KEY_ROLE)
            if k1 is not None and k2 is not None:
                try:
                    return k1 < k2
                except TypeError:
                    pass
            return self.text().lower() < other.text().lower()
        return super().__lt__(other)


class SortableTreeWidgetItem(QTreeWidgetItem):
    """QTreeWidgetItem supporting explicit numeric/tuple sort keys per column."""

    def set_sort_key(self, col, key):
        self.setData(col, SORT_KEY_ROLE, key)

    def __lt__(self, other):
        tw = self.treeWidget()
        col = tw.sortColumn() if tw else 0
        k1 = self.data(col, SORT_KEY_ROLE)
        k2 = other.data(col, SORT_KEY_ROLE)
        if k1 is not None and k2 is not None:
            try:
                return k1 < k2
            except TypeError:
                pass
        return self.text(col).lower() < other.text(col).lower()


class NebulocityMainWindow(QMainWindow):
    def __init__(self, backend, icon_path=None):
        super().__init__()
        self.backend = backend
        self.pool = QThreadPool.globalInstance()
        self.thumb_mgr = ThumbManager(self.backend, self)
        self.thumb_mgr.ready.connect(self._on_thumb_ready)
        self._workers = set()
        self._card_widgets = {}     # thumb_key -> SessionCard / EditedCard
        self._web_pix_cache = {}    # photo_id -> QPixmap
        self._insp_pix = None
        self._web_insp_pix = None
        self._active_edit_preview_key = None
        self._inspected_preview_override = None

        self.active_tab = "sessions"     # sessions | targets | website | planner
        self.session_layout = "cards"    # cards | table
        self.status_filter = "ALL"
        self.state_filter = "ALL"
        self.target_filter = "ALL"
        auth_u = self.backend.settings.get("auth_user") if isinstance(self.backend.settings.get("auth_user"), dict) else None
        self.web_scope_filter = "MINE" if (auth_u and auth_u.get("username")) else "ALL"
        self.selected_web_author = None
        self.selected_type = "session"   # session | edited | web
        self.selected_key = None
        self.selected_web_id = None
        self.has_prompted_login = False

        self.setWindowTitle("Nebulocity — Desktop Session & Pipeline Manager")
        if icon_path and os.path.isfile(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.resize(1520, 920)

        self._build_ui()
        self._setup_shortcuts()
        self._apply_backend_state()
        QTimer.singleShot(3000, self._check_startup_updates)

    # ------------------------------------------------------------------ UI Build
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        header = QFrame()
        header.setObjectName("AppHeader")
        header.setFixedHeight(60)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 8, 16, 8)
        hl.setSpacing(12)

        brand = QVBoxLayout()
        brand.setSpacing(0)
        b_title = QLabel("Nebulocity")
        b_title.setStyleSheet("font-size: 18px; font-weight: 800; color: #f8fafc; background: transparent;")
        b_sub = QLabel("Telescope -> AstroStacker -> AstroWizard -> Web")
        b_sub.setStyleSheet("font-size: 10px; color: #94a3b8; background: transparent;")
        brand.addWidget(b_title)
        brand.addWidget(b_sub)
        hl.addLayout(brand)

        # Top navigation tabs (single authoritative view selector with live counts)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_btns = {}
        self._tab_base_labels = {
            "sessions": "Sessions",
            "targets": "Targets",
            "website": "Web Catalog",
            "planner": "Sky Planner",
        }
        for tid in ("sessions", "targets", "website", "planner"):
            label = self._tab_base_labels[tid]
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("variant", "tab")
            btn.setChecked(tid == "sessions")
            btn.clicked.connect(partial(self.switch_tab, tid))
            self.tab_group.addButton(btn)
            self.tab_btns[tid] = btn
            hl.addWidget(btn)

        hl.addStretch(1)

        # Transient scan / error status pill (hidden when idle to avoid duplicating tab counts)
        self.sync_pill = _make_card_label(
            "Scanning folders...",
            "background-color: #111827; border: 1px solid rgba(148,163,184,0.22); "
            "border-radius: 12px; padding: 4px 12px; color: #2dd4bf; font-size: 12px;",
        )
        self.sync_pill.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.sync_pill.setMaximumWidth(280)
        self.sync_pill.setVisible(False)
        hl.addWidget(self.sync_pill)

        self.btn_hdr_update = QPushButton("Update Available")
        self.btn_hdr_update.setProperty("variant", "accent")
        self.btn_hdr_update.setVisible(False)
        self.btn_hdr_update.clicked.connect(self.open_settings)
        self.btn_hdr_sync = QPushButton("Sync")
        self.btn_hdr_sync.clicked.connect(self.trigger_sync)
        self.btn_hdr_settings = QPushButton("Settings")
        self.btn_hdr_settings.clicked.connect(self.open_settings)
        self.btn_hdr_help = QPushButton("Help")
        self.btn_hdr_help.clicked.connect(self._on_help_clicked)
        self.btn_auth = QPushButton("Sign In")
        self.btn_auth.setProperty("variant", "accent")
        self.btn_auth.clicked.connect(self._on_auth_clicked)

        hl.addWidget(self.btn_hdr_update)
        hl.addWidget(self.btn_hdr_sync)
        hl.addWidget(self.btn_hdr_settings)
        hl.addWidget(self.btn_hdr_help)
        hl.addWidget(self.btn_auth)
        root.addWidget(header)

        # Unauthenticated Banner
        self.auth_banner = QFrame()
        self.auth_banner.setObjectName("AuthBanner")
        abl = QHBoxLayout(self.auth_banner)
        abl.setContentsMargins(16, 6, 16, 6)
        ab_lbl = _make_card_label(
            "Sign in to your Nebulocity account so the desktop manager checks only your uploaded photos on nebulocity.space.",
            "color: #fde68a; background: transparent;",
        )
        ab_btn = QPushButton("Sign In to Nebulocity")
        ab_btn.setProperty("variant", "primary")
        ab_btn.clicked.connect(self.open_auth_dialog)
        abl.addWidget(ab_lbl, 1)
        abl.addWidget(ab_btn)
        root.addWidget(self.auth_banner)

        # First-Run Setup Banner (shown when no scan folders are configured)
        self.setup_banner = QFrame()
        self.setup_banner.setObjectName("AuthBanner")
        self.setup_banner.setVisible(False)
        sbl_top = QHBoxLayout(self.setup_banner)
        sbl_top.setContentsMargins(16, 6, 16, 6)
        sb_lbl_txt = _make_card_label(
            "Welcome to Nebulocity! Add your Telescope Raw Sessions folder "
            "(DWARF, Seestar, Vespera, Origin, Unistellar, ASIAIR, N.I.N.A., or FITS) and Edited Photos folder.",
            "color: #a5f3fc; font-weight: 600;",
        )
        sb_btn = QPushButton("Configure Folders...")
        sb_btn.setProperty("variant", "primary")
        sb_btn.clicked.connect(self.open_settings)
        sbl_top.addWidget(sb_lbl_txt, 1)
        sbl_top.addWidget(sb_btn)
        root.addWidget(self.setup_banner)

        # 3-Column Workspace
        ws = QHBoxLayout()
        ws.setContentsMargins(0, 0, 0, 0)
        ws.setSpacing(0)

        # Left Sidebar
        sidebar = QFrame()
        self.sidebar_widget = sidebar
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(268)
        self.sb_scroll = QScrollArea()
        self.sb_scroll.setWidgetResizable(True)
        self.sb_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sb_inner = QWidget()
        self.sb_inner.setMinimumWidth(0)
        sbl = QVBoxLayout(self.sb_inner)
        sbl.setContentsMargins(12, 12, 12, 12)
        sbl.setSpacing(8)

        f_hdr = QHBoxLayout()
        fh_lbl = QLabel("Filter View")
        fh_lbl.setStyleSheet("font-weight: 700; font-size: 14px; color: #2dd4bf;")
        b_reset = QPushButton("Reset")
        b_reset.clicked.connect(self.reset_filters)
        f_hdr.addWidget(fh_lbl)
        f_hdr.addStretch(1)
        f_hdr.addWidget(b_reset)
        sbl.addLayout(f_hdr)

        srch_row = QHBoxLayout()
        self.in_search = QLineEdit()
        self.in_search.setPlaceholderText("Search target, M31, IC 1805, date...")
        self.in_search.textChanged.connect(self._on_filter_changed)
        self.btn_clear_srch = QPushButton("x")
        self.btn_clear_srch.setFixedWidth(28)
        self.btn_clear_srch.setVisible(False)
        self.btn_clear_srch.clicked.connect(lambda: self.in_search.setText(""))
        srch_row.addWidget(self.in_search, 1)
        srch_row.addWidget(self.btn_clear_srch)
        sbl.addLayout(srch_row)

        def _build_chip_group(layout, hdr_text, items, on_click, store_btns, store_labels, default_id="ALL"):
            grp = QButtonGroup(self)
            grp.setExclusive(True)
            hdr = QLabel(hdr_text)
            hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #94a3b8; margin-top: 4px;")
            layout.addWidget(hdr)
            for item_id, label, tip in items:
                cb = QPushButton(label)
                cb.setCheckable(True)
                cb.setMinimumWidth(0)
                cb.setProperty("variant", "chip")
                cb.setToolTip(tip)
                cb.setChecked(item_id == default_id)
                cb.clicked.connect(partial(on_click, item_id))
                grp.addButton(cb)
                store_btns[item_id] = cb
                store_labels[item_id] = label
                layout.addWidget(cb)
            return grp

        self.sb_mode_stack = QStackedWidget()

        # Page 0: Sessions filters (Status chips + Source + Sort)
        p_sess = QWidget()
        p_sess_l = QVBoxLayout(p_sess)
        p_sess_l.setContentsMargins(0, 0, 0, 0)
        p_sess_l.setSpacing(7)

        self.chip_btns = {}
        self._chip_base_labels = {}
        self.chip_group = _build_chip_group(
            p_sess_l,
            "UPLOAD STATUS",
            (
                ("ALL", "All Sessions", "Show all capture sessions"),
                ("UPLOADED", "On Nebulocity", "Sessions uploaded and synced with nebulocity.space"),
                ("UNUPLOADED", "Not on Nebulocity", "Sessions not yet uploaded to nebulocity.space"),
            ),
            self.set_status_filter,
            self.chip_btns,
            self._chip_base_labels,
        )

        p_sess_l.addWidget(QLabel("Camera / Source"))
        self.cb_source = QComboBox()
        self.cb_source.setMinimumWidth(0)
        self.cb_source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_source.setMinimumContentsLength(10)
        for val, lbl in (
            ("ALL", "All Sources & Kinds"),
            ("SINGLE_ONLY", "Single Sessions Only"),
            ("COMBINED_ONLY", "Combined Sessions Only"),
            ("DWARF TELE", "DWARF TELE"),
            ("DWARF WIDE", "DWARF WIDE"),
            ("Restacked", "Restacked"),
        ):
            self.cb_source.addItem(lbl, val)
        self.cb_source.currentIndexChanged.connect(self._on_filter_changed)
        p_sess_l.addWidget(self.cb_source)

        p_sess_l.addWidget(QLabel("Sort By"))
        self.cb_sort = QComboBox()
        self.cb_sort.setMinimumWidth(0)
        self.cb_sort.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_sort.setMinimumContentsLength(10)
        for val, lbl in (
            ("date-desc", "Date (Newest First)"),
            ("date-asc", "Date (Oldest First)"),
            ("exp-desc", "Integration (High to Low)"),
            ("subs-desc", "Stacked Frames (High to Low)"),
            ("name-asc", "Target Name (A-Z)"),
        ):
            self.cb_sort.addItem(lbl, val)
        self.cb_sort.currentIndexChanged.connect(self._on_filter_changed)
        p_sess_l.addWidget(self.cb_sort)

        # Page 1: Targets Rollup contextual filters
        p_tgt = QWidget()
        p_tgt_l = QVBoxLayout(p_tgt)
        p_tgt_l.setContentsMargins(0, 0, 0, 0)
        p_tgt_l.setSpacing(7)
        self.tgt_chip_btns = {}
        self._tgt_chip_base_labels = {}
        self.tgt_chip_group = _build_chip_group(
            p_tgt_l,
            "TARGET COVERAGE",
            (
                ("ALL", "All Targets", "Show every astronomical target across raw, edited, and web"),
                ("NEEDS_UPLOAD", "Needs Upload", "Targets with unuploaded capture nights or pending edits"),
                ("NOT_ON_SITE", "Not on Site Yet", "Targets never published to nebulocity.space yet"),
                ("ALL_UPLOADED", "All Uploaded", "Targets with every capture night uploaded"),
            ),
            self.set_target_filter,
            self.tgt_chip_btns,
            self._tgt_chip_base_labels,
        )

        # Page 2: Web Catalog contextual filters (My Uploads / Community / Other Astronomers dropdown / Starred)
        p_web = QWidget()
        p_web_l = QVBoxLayout(p_web)
        p_web_l.setContentsMargins(0, 0, 0, 0)
        p_web_l.setSpacing(7)
        self.web_chip_btns = {}
        self._web_chip_base_labels = {}
        self.web_chip_group = _build_chip_group(
            p_web_l,
            "CATALOG SCOPE",
            (
                ("MINE", "My Uploads", "Show only observations uploaded by your account"),
                ("ALL", "All Astronomers", "Show all public observations across nebulocity.space"),
                ("OTHERS", "Other Astronomers", "Choose all other astronomers or pick a specific contributor"),
                ("STARRED", "Starred by Me", "Show observations you have starred"),
            ),
            self.set_web_scope_filter,
            self.web_chip_btns,
            self._web_chip_base_labels,
            default_id=self.web_scope_filter,
        )
        other_btn = self.web_chip_btns.get("OTHERS")
        if other_btn is not None:
            try:
                other_btn.clicked.disconnect()
            except Exception:
                pass
            other_btn.clicked.connect(self._on_other_astronomers_clicked)

        self._sb_pages = (p_sess, p_tgt, p_web)
        for idx_p, pg in enumerate(self._sb_pages):
            pg.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred if idx_p == 0 else QSizePolicy.Ignored)
            self.sb_mode_stack.addWidget(pg)
        sbl.addWidget(self.sb_mode_stack)

        t_box = QFrame()
        self.display_opts_box = t_box
        t_box.setObjectName("SectionBox")
        t_box.setMinimumWidth(0)
        tl = QVBoxLayout(t_box)
        tl.setContentsMargins(10, 8, 10, 8)
        tl.setSpacing(6)
        tl.addWidget(QLabel("Display Options"))
        self.chk_hide_solar = QCheckBox("Hide Solar && Lunar (Sun / Moon)")
        self.chk_hide_dups = QCheckBox("Hide Restacked Duplicates")
        self.chk_hide_zero = QCheckBox("Hide 0-Stacked Aborted Runs")
        for c in (self.chk_hide_solar, self.chk_hide_dups, self.chk_hide_zero):
            c.setMinimumWidth(0)
            c.stateChanged.connect(self._on_display_toggles_changed)
            tl.addWidget(c)
        sbl.addWidget(t_box)
        sbl.addStretch(1)

        self.sb_scroll.setWidget(self.sb_inner)
        sb_outer = QVBoxLayout(sidebar)
        sb_outer.setContentsMargins(0, 0, 0, 0)
        sb_outer.addWidget(self.sb_scroll)
        ws.addWidget(sidebar)

        # Center Stack
        self.center_stack = QStackedWidget()
        self.center_stack.addWidget(self._build_sessions_page())
        self.center_stack.addWidget(self._build_targets_page())
        self.center_stack.addWidget(self._build_website_page())
        self.planner_widget = SkyPlannerWidget(self.backend, self.pool, self)
        self.center_stack.addWidget(self.planner_widget)
        ws.addWidget(self.center_stack, 1)

        # Right Inspector Dock (Stacked: 0 = Pipeline Inspector, 1 = Web Photo Inspector)
        self.inspector_stack = QStackedWidget()
        self.inspector_stack.setFixedWidth(385)
        self.pipeline_inspector_widget = self._build_inspector()
        self.web_inspector_widget = self._build_web_inspector()
        self.inspector_stack.addWidget(self.pipeline_inspector_widget)
        self.inspector_stack.addWidget(self.web_inspector_widget)
        self.inspector_widget = self.inspector_stack
        ws.addWidget(self.inspector_stack)
        root.addLayout(ws, 1)

        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(lambda: self.insp_toast.setVisible(False))

        self.web_toast_timer = QTimer(self)
        self.web_toast_timer.setSingleShot(True)
        self.web_toast_timer.timeout.connect(lambda: self.web_insp_toast.setVisible(False))

        self._proc_poll_timer = QTimer(self)
        self._proc_poll_timer.setInterval(2500)
        self._proc_poll_timer.timeout.connect(self._poll_external_tools)
        self._proc_poll_timer.start()

        self._last_grid_cols_by_tab = {}
        self._reflow_timer = QTimer(self)
        self._reflow_timer.setSingleShot(True)
        self._reflow_timer.timeout.connect(self._reflow_cards_if_needed)
        self.sess_scroll.viewport().installEventFilter(self)
        self.sb_scroll.viewport().installEventFilter(self)
        self.insp_scroll.viewport().installEventFilter(self)
        self.web_insp_scroll.viewport().installEventFilter(self)

    def _build_sessions_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Top Local Processing State Bar (orthogonal to left Upload Status)
        state_bar = QFrame()
        state_bar.setObjectName("StateFilterBar")
        state_bar.setFixedHeight(52)
        sbl = QHBoxLayout(state_bar)
        sbl.setContentsMargins(14, 8, 14, 8)
        sbl.setSpacing(8)
        self.state_group = QButtonGroup(state_bar)
        self.state_group.setExclusive(True)
        self.state_btns = {}
        self._state_base_labels = {}
        for sid, sname, stip in (
            ("ALL", "All States", "Show sessions in any local processing state"),
            ("RAW", "Raw Only", "Sessions with no AstroStacker stack or edited output yet"),
            ("STACKED", "Stacked, Unedited", "Sessions stacked in AstroStacker without a finished edit yet"),
            ("EDITS", "Edits", "Sessions with one or more matched edited outputs"),
        ):
            sb = QPushButton(sname)
            sb.setCheckable(True)
            sb.setChecked(sid == "ALL")
            sb.setMinimumHeight(34)
            sb.setProperty("variant", "statechip")
            sb.setProperty("statekey", sid)
            sb.setCursor(QCursor(Qt.PointingHandCursor))
            sb.setToolTip(stip)
            sb.clicked.connect(partial(self.set_state_filter, sid))
            self.state_group.addButton(sb)
            self.state_btns[sid] = sb
            self._state_base_labels[sid] = sname
            sbl.addWidget(sb, 1)
        lay.addWidget(state_bar)

        bar = QFrame()
        bar.setObjectName("CenterToolbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 8, 14, 8)
        self.lbl_sess_count = QLabel("Showing 0 sessions")
        self.lbl_sess_count.setStyleSheet("font-weight: 700;")
        btn_comb = QPushButton("Combine Sessions...")
        btn_comb.clicked.connect(lambda: self.open_combine_dialog(None))
        bl.addWidget(self.lbl_sess_count)
        bl.addWidget(btn_comb)
        bl.addStretch(1)

        self.btn_cards = QPushButton("Cards")
        self.btn_cards.setCheckable(True)
        self.btn_cards.setChecked(True)
        self.btn_cards.setProperty("variant", "tab")
        self.btn_table = QPushButton("Table")
        self.btn_table.setCheckable(True)
        self.btn_table.setProperty("variant", "tab")
        self.btn_cards.clicked.connect(lambda: self.set_session_layout("cards"))
        self.btn_table.clicked.connect(lambda: self.set_session_layout("table"))
        bl.addWidget(self.btn_cards)
        bl.addWidget(self.btn_table)
        lay.addWidget(bar)

        self.sess_view_stack = QStackedWidget()
        self.sess_scroll = QScrollArea()
        self.sess_scroll.setWidgetResizable(True)
        self.sess_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sess_grid_host = QWidget()
        self.sess_grid = QGridLayout(self.sess_grid_host)
        self.sess_grid.setContentsMargins(14, 14, 14, 14)
        self.sess_grid.setSpacing(12)
        self.sess_grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.sess_scroll.setWidget(self.sess_grid_host)
        self.sess_view_stack.addWidget(self.sess_scroll)

        self.sess_table = QTableWidget(0, 9)
        self.sess_table.setHorizontalHeaderLabels([
            "Sync Status", "Pipeline Stage", "Session Date", "Target Name",
            "Catalog", "Filter", "Stacked / Taken", "Integration", "Edited / Website Match"
        ])
        self._prep_table(self.sess_table)
        self.sess_table.itemClicked.connect(self._on_sess_table_click)
        self.sess_table.itemDoubleClicked.connect(lambda _it: self.open_selected_folder())
        self.sess_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sess_table.customContextMenuRequested.connect(self._on_sess_table_context_menu)
        self.sess_view_stack.addWidget(self.sess_table)

        lay.addWidget(self.sess_view_stack, 1)
        return page

    def _build_edited_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("CenterToolbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 8, 14, 8)
        self.lbl_edited_count = QLabel("Edited Photos Folder")
        self.lbl_edited_count.setStyleSheet("font-weight: 700;")
        bl.addWidget(self.lbl_edited_count)
        bl.addStretch(1)
        lay.addWidget(bar)

        self.ed_scroll = QScrollArea()
        self.ed_scroll.setWidgetResizable(True)
        self.ed_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ed_grid_host = QWidget()
        self.ed_grid = QGridLayout(self.ed_grid_host)
        self.ed_grid.setContentsMargins(14, 14, 14, 14)
        self.ed_grid.setSpacing(12)
        self.ed_grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.ed_scroll.setWidget(self.ed_grid_host)
        lay.addWidget(self.ed_scroll, 1)
        return page

    def _build_targets_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("CenterToolbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 8, 14, 8)
        lbl = QLabel("Astronomical Target Rollup — Raw -> Edited -> Website")
        lbl.setStyleSheet("font-weight: 700;")
        hint = _make_card_label(
            "Click any target to inspect (multi-session targets expand to pick a session)",
            "color: #94a3b8; font-size: 12px;",
        )
        bl.addWidget(lbl)
        bl.addStretch(1)
        bl.addWidget(hint, 1)
        lay.addWidget(bar)

        self.targets_tree = QTreeWidget()
        self.targets_tree.setColumnCount(10)
        self.targets_tree.setHeaderLabels([
            "Coverage Status", "Astronomical Target", "Primary ID", "Constellation",
            "Single", "Combined", "Total Capture", "Edited", "Website", "Action"
        ])
        self.targets_tree.setAlternatingRowColors(True)
        self.targets_tree.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.targets_tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.targets_tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.targets_tree.setRootIsDecorated(True)
        self.targets_tree.setIndentation(18)
        self.targets_tree.header().setStretchLastSection(True)
        self.targets_tree.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.targets_tree.header().setSortIndicatorShown(True)
        self.targets_tree.setSortingEnabled(True)
        self.targets_tree.itemClicked.connect(self._on_target_tree_click)
        self.targets_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.targets_tree.customContextMenuRequested.connect(self._on_targets_tree_context_menu)
        lay.addWidget(self.targets_tree, 1)
        return page

    def _build_website_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("CenterToolbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 8, 14, 8)
        self.lbl_web_count = QLabel("Published Observations on https://nebulocity.space")
        self.lbl_web_count.setStyleSheet("font-weight: 700;")
        bl.addWidget(self.lbl_web_count)
        bl.addStretch(1)
        lay.addWidget(bar)

        self.web_table = QTableWidget(0, 8)
        self.web_table.setHorizontalHeaderLabels([
            "Date-Obs", "Published Title", "Astronomer", "★ Stars",
            "Integration", "Rig / Filter", "Filename", "Local Match"
        ])
        self._prep_table(self.web_table)
        self.web_table.itemClicked.connect(self._on_web_row_selected)
        self.web_table.currentItemChanged.connect(lambda cur, _prev: self._on_web_row_selected(cur) if cur else None)
        self.web_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.web_table.customContextMenuRequested.connect(self._on_web_table_context_menu)
        lay.addWidget(self.web_table, 1)
        return page

    def _prep_table(self, tbl):
        tbl.setAlternatingRowColors(True)
        tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        tbl.setSelectionMode(QAbstractItemView.SingleSelection)
        tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tbl.verticalHeader().setVisible(False)
        tbl.horizontalHeader().setStretchLastSection(True)
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        tbl.horizontalHeader().setSortIndicatorShown(True)
        tbl.horizontalHeader().setSortIndicator(-1, Qt.DescendingOrder)
        tbl.setSortingEnabled(True)

    def _build_inspector(self):
        dock = QFrame()
        dock.setObjectName("InspectorDock")
        dock.setFixedWidth(385)
        outer = QVBoxLayout(dock)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        ihdr = QFrame()
        ihdr.setStyleSheet("background-color: rgba(0,0,0,0.25); border-bottom: 1px solid rgba(148,163,184,0.14);")
        ihl = QHBoxLayout(ihdr)
        ihl.setContentsMargins(12, 10, 12, 10)
        eyebrow = QLabel("PIPELINE INSPECTOR")
        eyebrow.setStyleSheet("font-weight: 700; font-size: 11px; color: #2dd4bf; letter-spacing: 0.6px; background: transparent;")
        self.insp_badge = make_pill("—")
        ihl.addWidget(eyebrow)
        ihl.addStretch(1)
        ihl.addWidget(self.insp_badge)
        outer.addWidget(ihdr)

        self.insp_scroll = QScrollArea()
        self.insp_scroll.setWidgetResizable(True)
        self.insp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.insp_inner = QWidget()
        self.insp_inner.setMinimumWidth(0)
        il = QVBoxLayout(self.insp_inner)
        il.setContentsMargins(12, 10, 12, 14)
        il.setSpacing(8)

        self.insp_preview = QLabel("Select a session or edited photo")
        self.insp_preview.setAlignment(Qt.AlignCenter)
        self.insp_preview.setMinimumSize(1, 200)
        self.insp_preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.insp_preview.setFixedHeight(200)
        self.insp_preview.setStyleSheet("background-color: #04060a; border: 1px solid #1e293b; border-radius: 8px; color: #64748b;")
        self.insp_preview.setCursor(QCursor(Qt.PointingHandCursor))
        self.insp_preview.mousePressEvent = self._on_insp_preview_click
        il.addWidget(self.insp_preview)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(6)
        self.insp_title = QLabel("Select a Session")
        self.insp_title.setMinimumWidth(0)
        self.insp_title.setWordWrap(True)
        self.insp_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #f8fafc;")
        self.btn_rename_session = QPushButton("✎ Rename")
        self.btn_rename_session.setToolTip(
            "Set a custom display name for this session inside the program (never renames files on disk)"
        )
        self.btn_rename_session.setFixedHeight(26)
        self.btn_rename_session.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.btn_rename_session.setVisible(False)
        self.btn_rename_session.clicked.connect(self.rename_selected_session)
        title_row.addWidget(self.insp_title, 1)
        title_row.addWidget(self.btn_rename_session)

        self.insp_subtitle = QLabel("Click any card or row to inspect.")
        self.insp_subtitle.setMinimumWidth(0)
        self.insp_subtitle.setWordWrap(True)
        self.insp_subtitle.setStyleSheet("font-size: 12px; color: #94a3b8;")
        il.addLayout(title_row)
        il.addWidget(self.insp_subtitle)

        # 4-Step Stepper
        step_box = QFrame()
        step_box.setObjectName("SectionBox")
        step_box.setMinimumWidth(0)
        sl = QHBoxLayout(step_box)
        sl.setContentsMargins(6, 6, 6, 6)
        sl.setSpacing(2)
        self.step_lbls = {}
        for idx, (sid, sname) in enumerate((
            ("raw", "1 Raw"),
            ("stack", "2 Stacked"),
            ("edit", "3 Edited"),
            ("web", "4 Website"),
        )):
            lbl = QLabel(sname)
            lbl.setMinimumWidth(0)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #64748b; background: transparent;")
            self.step_lbls[sid] = lbl
            sl.addWidget(lbl, 1)
        il.addWidget(step_box)

        # Pipeline Action buttons
        act_grid = QGridLayout()
        act_grid.setSpacing(6)
        act_grid.setColumnStretch(0, 1)
        act_grid.setColumnStretch(1, 1)
        self.btn_stacker = QPushButton("1. Stack in AstroStacker")
        self.btn_stacker.setProperty("variant", "primary")
        self.btn_stacker.setEnabled(False)
        self.btn_stacker.clicked.connect(self.launch_stacker)

        self.btn_wizard = QPushButton("2. Edit in AstroWizard")
        self.btn_wizard.setProperty("variant", "accent")
        self.btn_wizard.setEnabled(False)
        self.btn_wizard.clicked.connect(self.launch_wizard)

        self.btn_upload = QPushButton("3. Upload to Nebulocity")
        self.btn_upload.setProperty("variant", "upload")
        self.btn_upload.setEnabled(False)
        self.btn_upload.clicked.connect(self.open_upload_selected)

        self.btn_folder = QPushButton("Open Raw Folder")
        self.btn_folder.setEnabled(False)
        self.btn_folder.clicked.connect(self.open_selected_folder)

        self.btn_master = QPushButton("Open Edit Folder")
        self.btn_master.setEnabled(False)
        self.btn_master.clicked.connect(self.open_selected_edit_folder)

        for ab in (self.btn_stacker, self.btn_wizard, self.btn_upload, self.btn_folder, self.btn_master):
            ab.setMinimumWidth(0)
            ab.setStyleSheet("padding: 6px 6px; font-size: 12px;")

        act_grid.addWidget(self.btn_stacker, 0, 0)
        act_grid.addWidget(self.btn_wizard, 0, 1)
        act_grid.addWidget(self.btn_upload, 1, 0, 1, 2)
        act_grid.addWidget(self.btn_folder, 2, 0)
        act_grid.addWidget(self.btn_master, 2, 1)
        il.addLayout(act_grid)

        self.btn_uncombine = QPushButton("Uncombine / Delete Combined Session")
        self.btn_uncombine.setMinimumWidth(0)
        self.btn_uncombine.setProperty("variant", "danger")
        self.btn_uncombine.setVisible(False)
        self.btn_uncombine.clicked.connect(self.uncombine_selected)
        il.addWidget(self.btn_uncombine)

        self.insp_toast = QLabel("")
        self.insp_toast.setMinimumWidth(0)
        self.insp_toast.setWordWrap(True)
        self.insp_toast.setVisible(False)
        self.insp_toast.setStyleSheet(
            "background-color: rgba(20, 184, 166, 0.16); border: 1px solid rgba(20, 184, 166, 0.5); "
            "border-radius: 6px; padding: 7px; color: #22d3ee; font-size: 12px;"
        )
        il.addWidget(self.insp_toast)

        # Dynamic combine box
        self.comb_box = QFrame()
        self.comb_box.setObjectName("SectionBox")
        self.comb_box.setMinimumWidth(0)
        self.comb_box.setVisible(False)
        self.comb_box_lay = QVBoxLayout(self.comb_box)
        self.comb_box_lay.setContentsMargins(10, 8, 10, 8)
        self.comb_box_lay.setSpacing(4)
        il.addWidget(self.comb_box)

        # Available Edits for This Session Box
        self.edits_box = QFrame()
        self.edits_box.setObjectName("SectionBox")
        self.edits_box.setMinimumWidth(0)
        self.edits_box.setVisible(False)
        ebl = QVBoxLayout(self.edits_box)
        ebl.setContentsMargins(10, 8, 10, 8)
        ebl.setSpacing(6)
        self.edits_hdr_lbl = QLabel("AVAILABLE EDITS FOR THIS SESSION")
        self.edits_hdr_lbl.setMinimumWidth(0)
        self.edits_hdr_lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #c084fc;")
        ebl.addWidget(self.edits_hdr_lbl)
        self.edits_list_lay = QVBoxLayout()
        self.edits_list_lay.setContentsMargins(0, 0, 0, 0)
        self.edits_list_lay.setSpacing(6)
        ebl.addLayout(self.edits_list_lay)
        il.addWidget(self.edits_box)

        # Pipeline & Website Status Box
        web_box = QFrame()
        web_box.setObjectName("SectionBox")
        web_box.setMinimumWidth(0)
        wbl = QVBoxLayout(web_box)
        wbl.setContentsMargins(10, 8, 10, 8)
        w_hdr = QLabel("PIPELINE & WEBSITE STATUS")
        w_hdr.setMinimumWidth(0)
        w_hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #2dd4bf;")
        self.insp_web_lbl = QLabel("No session selected.")
        self.insp_web_lbl.setMinimumWidth(0)
        self.insp_web_lbl.setWordWrap(True)
        self.insp_web_lbl.setStyleSheet("font-size: 12px; color: #cbd5e1;")
        wbl.addWidget(w_hdr)
        wbl.addWidget(self.insp_web_lbl)
        il.addWidget(web_box)

        # 8-cell Metadata Grid
        meta_grid = QGridLayout()
        meta_grid.setSpacing(6)
        meta_grid.setColumnStretch(0, 1)
        meta_grid.setColumnStretch(1, 1)
        self.meta_vals = {}
        meta_specs = [
            ("date", "Capture Date"), ("night", "Observing Night"),
            ("integration", "Integration"), ("subs", "Sub-Exposures"),
            ("filter", "Filter & Gain"), ("coords", "Coordinates (J2000)"),
            ("disk", "FITS on Disk"), ("temp", "Sensor Temp"),
        ]
        for idx, (mkey, mlabel) in enumerate(meta_specs):
            cell = QFrame()
            cell.setObjectName("MetaCell")
            cell.setMinimumWidth(0)
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(8, 5, 8, 5)
            cl.setSpacing(1)
            k_lbl = QLabel(mlabel.upper())
            k_lbl.setMinimumWidth(0)
            k_lbl.setStyleSheet("font-size: 9px; color: #64748b; background: transparent;")
            v_lbl = QLabel("—")
            v_lbl.setMinimumWidth(0)
            v_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #f1f5f9; background: transparent;")
            v_lbl.setWordWrap(True)
            cl.addWidget(k_lbl)
            cl.addWidget(v_lbl)
            self.meta_vals[mkey] = v_lbl
            meta_grid.addWidget(cell, idx // 2, idx % 2)
        il.addLayout(meta_grid)

        self.lbl_path = QLabel("—")
        self.lbl_path.setMinimumWidth(0)
        self.lbl_path.setWordWrap(True)
        self.lbl_path.setStyleSheet(
            "font-family: Consolas, monospace; font-size: 11px; color: #94a3b8; "
            "background-color: rgba(0,0,0,0.35); border: 1px solid #1e293b; border-radius: 6px; padding: 6px;"
        )
        il.addWidget(self.lbl_path)

        # Manual Override Controls (compact menu button to keep inspector uncluttered)
        self.btn_manual_override = QPushButton("Manual Status Override ▾")
        self.btn_manual_override.setMinimumWidth(0)
        self.btn_manual_override.setStyleSheet("padding: 5px 8px; font-size: 12px;")
        self.btn_manual_override.setEnabled(False)
        ov_menu = QMenu(self)
        ov_menu.addAction("Mark Uploaded", partial(self.set_manual_status, "uploaded"))
        ov_menu.addAction("Ignore Session", partial(self.set_manual_status, "ignored"))
        ov_menu.addSeparator()
        ov_menu.addAction("Reset to Auto", partial(self.set_manual_status, None))
        self.btn_manual_override.setMenu(ov_menu)
        il.addWidget(self.btn_manual_override)
        il.addStretch(1)

        self.insp_scroll.setWidget(self.insp_inner)
        outer.addWidget(self.insp_scroll, 1)
        return dock

    def _build_web_inspector(self):
        dock = QFrame()
        dock.setObjectName("InspectorDock")
        outer = QVBoxLayout(dock)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        ihdr = QFrame()
        ihdr.setStyleSheet("background-color: rgba(0,0,0,0.25); border-bottom: 1px solid rgba(148,163,184,0.14);")
        ihl = QHBoxLayout(ihdr)
        ihl.setContentsMargins(12, 10, 12, 10)
        eyebrow = QLabel("WEB PHOTO INSPECTOR")
        eyebrow.setStyleSheet("font-weight: 700; font-size: 11px; color: #38bdf8; letter-spacing: 0.6px; background: transparent;")
        self.web_insp_star_badge = make_pill("★ 0", "STARRED")
        ihl.addWidget(eyebrow)
        ihl.addStretch(1)
        ihl.addWidget(self.web_insp_star_badge)
        outer.addWidget(ihdr)

        self.web_insp_scroll = QScrollArea()
        self.web_insp_scroll.setWidgetResizable(True)
        self.web_insp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.web_insp_inner = QWidget()
        self.web_insp_inner.setMinimumWidth(0)
        il = QVBoxLayout(self.web_insp_inner)
        il.setContentsMargins(12, 10, 12, 14)
        il.setSpacing(8)

        self.web_insp_preview = QLabel("Select a Web Catalog observation")
        self.web_insp_preview.setAlignment(Qt.AlignCenter)
        self.web_insp_preview.setMinimumSize(1, 215)
        self.web_insp_preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.web_insp_preview.setFixedHeight(215)
        self.web_insp_preview.setStyleSheet("background-color: #04060a; border: 1px solid #1e293b; border-radius: 8px; color: #64748b;")
        self.web_insp_preview.setCursor(QCursor(Qt.PointingHandCursor))
        self.web_insp_preview.mousePressEvent = self._on_web_preview_click
        il.addWidget(self.web_insp_preview)

        self.web_insp_title = QLabel("Select an Observation")
        self.web_insp_title.setMinimumWidth(0)
        self.web_insp_title.setWordWrap(True)
        self.web_insp_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #f8fafc;")
        self.web_insp_subtitle = QLabel("Click any row in Web Catalog to view preview, download options, stars, and comparisons.")
        self.web_insp_subtitle.setMinimumWidth(0)
        self.web_insp_subtitle.setWordWrap(True)
        self.web_insp_subtitle.setStyleSheet("font-size: 12px; color: #94a3b8;")
        il.addWidget(self.web_insp_title)
        il.addWidget(self.web_insp_subtitle)

        # Action Row 1: Star + Full Size
        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.btn_web_star = QPushButton("★ Star")
        self.btn_web_star.setMinimumWidth(0)
        self.btn_web_star.setEnabled(False)
        self.btn_web_star.clicked.connect(self._on_web_star_clicked)
        self.btn_web_fullsize = QPushButton("View Full Size")
        self.btn_web_fullsize.setMinimumWidth(0)
        self.btn_web_fullsize.setEnabled(False)
        self.btn_web_fullsize.clicked.connect(self._on_web_preview_click)
        row1.addWidget(self.btn_web_star, 1)
        row1.addWidget(self.btn_web_fullsize, 1)
        il.addLayout(row1)

        # Action Row 2: Format Download
        dl_box = QFrame()
        dl_box.setObjectName("SectionBox")
        dl_box.setMinimumWidth(0)
        dbl = QVBoxLayout(dl_box)
        dbl.setContentsMargins(10, 8, 10, 8)
        dbl.setSpacing(6)
        dl_hdr = QLabel("DOWNLOAD IN FORMAT")
        dl_hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #38bdf8;")
        dbl.addWidget(dl_hdr)
        dl_row = QHBoxLayout()
        dl_row.setSpacing(6)
        self.cb_web_dl_fmt = QComboBox()
        self.cb_web_dl_fmt.setMinimumWidth(0)
        for fval, flbl in (
            ("original", "Original (FITS / Source)"),
            ("jpg", "Web JPEG (High Quality)"),
            ("png", "PNG (Lossless)"),
            ("tiff", "TIFF (Image)"),
            ("web_fits", "Plate-Solved Web FITS"),
        ):
            self.cb_web_dl_fmt.addItem(flbl, fval)
        self.btn_web_download = QPushButton("Download...")
        self.btn_web_download.setProperty("variant", "primary")
        self.btn_web_download.setEnabled(False)
        self.btn_web_download.clicked.connect(self._on_web_download_clicked)
        dl_row.addWidget(self.cb_web_dl_fmt, 1)
        dl_row.addWidget(self.btn_web_download)
        dbl.addLayout(dl_row)
        il.addWidget(dl_box)

        # Action Row 3: Compare to Similar Sessions
        self.btn_web_compare = QPushButton("Compare to Similar Sessions...")
        self.btn_web_compare.setProperty("variant", "accent")
        self.btn_web_compare.setMinimumWidth(0)
        self.btn_web_compare.setEnabled(False)
        self.btn_web_compare.clicked.connect(self.open_similar_shots_comparator)
        il.addWidget(self.btn_web_compare)

        self.web_insp_toast = QLabel("")
        self.web_insp_toast.setWordWrap(True)
        self.web_insp_toast.setVisible(False)
        self.web_insp_toast.setStyleSheet(
            "background-color: rgba(6, 78, 59, 0.85); color: #34d399; "
            "border: 1px solid rgba(16, 185, 129, 0.4); border-radius: 6px; padding: 8px; font-size: 12px;"
        )
        il.addWidget(self.web_insp_toast)

        # 8-cell Metadata Grid
        wgrid = QGridLayout()
        wgrid.setSpacing(6)
        wgrid.setColumnStretch(0, 1)
        wgrid.setColumnStretch(1, 1)
        self.web_meta_vals = {}
        wspecs = [
            ("date", "Capture Date"), ("author", "Astronomer"),
            ("integration", "Integration"), ("filter", "Filter & Gain"),
            ("rig", "Telescope & FL"), ("coords", "Coordinates (J2000)"),
            ("fov", "Field of View"), ("dims", "Dimensions / Stars"),
        ]
        for idx_w, (mkey, mlabel) in enumerate(wspecs):
            cell = QFrame()
            cell.setObjectName("MetaCell")
            cell.setMinimumWidth(0)
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(8, 5, 8, 5)
            cl.setSpacing(1)
            k_lbl = QLabel(mlabel.upper())
            k_lbl.setMinimumWidth(0)
            k_lbl.setStyleSheet("font-size: 9px; color: #64748b; background: transparent;")
            v_lbl = QLabel("—")
            v_lbl.setMinimumWidth(0)
            v_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #f1f5f9; background: transparent;")
            v_lbl.setWordWrap(True)
            cl.addWidget(k_lbl)
            cl.addWidget(v_lbl)
            self.web_meta_vals[mkey] = v_lbl
            wgrid.addWidget(cell, idx_w // 2, idx_w % 2)
        il.addLayout(wgrid)

        self.btn_web_open_site = QPushButton("Open on nebulocity.space")
        self.btn_web_open_site.setMinimumWidth(0)
        self.btn_web_open_site.clicked.connect(self.open_selected_web_on_site)
        il.addWidget(self.btn_web_open_site)
        il.addStretch(1)

        self.web_insp_scroll.setWidget(self.web_insp_inner)
        outer.addWidget(self.web_insp_scroll, 1)
        return dock

    # ------------------------------------------------------------------ State & Filtering
    def _apply_backend_state(self):
        s = self.backend.settings
        self.chk_hide_solar.blockSignals(True)
        self.chk_hide_dups.blockSignals(True)
        self.chk_hide_zero.blockSignals(True)
        self.chk_hide_solar.setChecked(bool(s.get("hide_solar_lunar", True)))
        self.chk_hide_dups.setChecked(bool(s.get("hide_restacked_duplicates", True)))
        self.chk_hide_zero.setChecked(bool(s.get("hide_zero_stacked", False)))
        self.chk_hide_solar.blockSignals(False)
        self.chk_hide_dups.blockSignals(False)
        self.chk_hide_zero.blockSignals(False)

        auth_user = s.get("auth_user") if isinstance(s.get("auth_user"), dict) else None
        self.setup_banner.setVisible(not bool(s.get("scan_folders")))
        self._refresh_source_filter_options()
        self._refresh_web_author_options()
        if auth_user and auth_user.get("username"):
            self.btn_auth.setText(f"@{auth_user['username']}")
            self.auth_banner.setVisible(False)
        else:
            self.btn_auth.setText("Sign In")
            self.auth_banner.setVisible(True)
            if self.web_scope_filter == "MINE":
                self.web_scope_filter = "ALL"
                if "ALL" in self.web_chip_btns:
                    self.web_chip_btns["ALL"].setChecked(True)

        if self.backend.last_error:
            self.sync_pill.setText(f"Warning: {self.backend.last_error}")
            self.sync_pill.setVisible(True)
        else:
            self.sync_pill.setVisible(False)

        self._render_all()
        if hasattr(self, "planner_widget") and self.planner_widget is not None:
            self.planner_widget.recompute_plan()

        # Re-select current item cleanly
        if self.selected_type == "edited" and self.selected_key in self.backend.edited_by_key:
            self.select_edited(self.selected_key)
        elif self.selected_type == "session" and self.selected_key in self.backend.session_by_key:
            self.select_session(self.selected_key)
        elif self.backend.local_sessions:
            base = self._get_base_sessions()
            if base:
                self.select_session(base[0]["session_key"])

        if not auth_user and not self.has_prompted_login:
            self.has_prompted_login = True
            QTimer.singleShot(250, self.open_auth_dialog)

    def _setup_shortcuts(self):
        QShortcut(QKeySequence("F5"), self, activated=self.trigger_sync)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=self.open_settings)
        QShortcut(QKeySequence("F1"), self, activated=self.open_help_guide)

    def _focus_search(self):
        self.in_search.setFocus()
        self.in_search.selectAll()

    def _refresh_source_filter_options(self):
        cur_val = self.cb_source.currentData() or "ALL"
        fixed = [
            ("ALL", "All Sources & Kinds"),
            ("SINGLE_ONLY", "Single Sessions Only"),
            ("COMBINED_ONLY", "Combined Sessions Only"),
            ("Restacked", "Restacked"),
        ]
        kinds = sorted({
            str(s.get("session_kind")).strip()
            for s in (self.backend.local_sessions or [])
            if s.get("session_kind") and not s.get("is_combined") and not s.get("is_restacked")
        })
        if not kinds:
            kinds = ["DWARF TELE", "DWARF WIDE"]

        self.cb_source.blockSignals(True)
        self.cb_source.clear()
        for val, lbl in fixed:
            self.cb_source.addItem(lbl, val)
        for k in kinds:
            self.cb_source.addItem(k, k)
        idx = self.cb_source.findData(cur_val)
        self.cb_source.setCurrentIndex(idx if idx >= 0 else 0)
        self.cb_source.blockSignals(False)

    def _get_web_catalog_source(self):
        comm = getattr(self.backend, "community_catalog", None) or []
        return comm if comm else (self.backend.web_catalog or [])

    def _is_own_web_item(self, w):
        auth = self.backend.settings.get("auth_user") or {}
        cu = str(auth.get("username") or "").strip().lower()
        ow = str((w or {}).get("uploaded_by") or "").strip().lower()
        return bool(cu and ow and cu == ow)

    def _get_other_astronomer_counts(self):
        counts = {}
        for w in self._get_web_catalog_source():
            if self._is_own_web_item(w):
                continue
            author = str(w.get("uploaded_by") or "").strip()
            if not author:
                continue
            counts[author] = counts.get(author, 0) + 1
        return sorted(counts.items(), key=lambda kv: kv[0].lower())

    def _refresh_web_author_options(self):
        other_authors = {a.lower(): a for a, _cnt in self._get_other_astronomer_counts()}
        if self.selected_web_author:
            matched = other_authors.get(self.selected_web_author.lower())
            self.selected_web_author = matched
        self._update_web_scope_chip_labels()

    def _update_web_scope_chip_labels(self):
        if not hasattr(self, "web_chip_btns"):
            return
        wc_all = self._get_web_catalog_source()
        w_mine = sum(1 for w in wc_all if self._is_own_web_item(w))
        w_others = sum(1 for w in wc_all if not self._is_own_web_item(w))
        w_starred = sum(1 for w in wc_all if bool(w.get("starred_by_me")))
        web_counts = {"MINE": w_mine, "ALL": len(wc_all), "OTHERS": w_others, "STARRED": w_starred}
        for wid_k, btn in self.web_chip_btns.items():
            if wid_k == "OTHERS":
                if self.web_scope_filter == "OTHERS" and self.selected_web_author:
                    a_low = self.selected_web_author.lower()
                    a_cnt = sum(
                        1 for w in wc_all
                        if not self._is_own_web_item(w)
                        and str(w.get("uploaded_by") or "").strip().lower() == a_low
                    )
                    btn.setText(f"Other: @{self.selected_web_author} ({a_cnt}) ▾")
                else:
                    btn.setText(f"{self._web_chip_base_labels.get('OTHERS', 'Other Astronomers')} ({w_others}) ▾")
            else:
                btn.setText(f"{self._web_chip_base_labels.get(wid_k, wid_k)} ({web_counts.get(wid_k, 0)})")

    def _on_other_astronomers_clicked(self):
        btn = self.web_chip_btns.get("OTHERS")
        authors = self._get_other_astronomer_counts()
        total_other = sum(cnt for _a, cnt in authors)

        menu = QMenu(self)
        if btn is not None:
            menu.setMinimumWidth(max(190, btn.width()))
        act_all_other = menu.addAction(f"All Other Astronomers ({total_other})")
        act_all_other.setCheckable(True)
        act_all_other.setChecked(self.web_scope_filter == "OTHERS" and not self.selected_web_author)
        act_all_other.setData(None)

        if authors:
            menu.addSeparator()
            for author, cnt in authors:
                act = menu.addAction(f"@{author} ({cnt})")
                act.setCheckable(True)
                act.setChecked(
                    self.web_scope_filter == "OTHERS"
                    and bool(self.selected_web_author)
                    and self.selected_web_author.lower() == author.lower()
                )
                act.setData(author)

        pos = btn.mapToGlobal(btn.rect().bottomLeft()) if btn is not None else QCursor.pos()
        chosen = menu.exec(pos)
        if chosen is None:
            if self.web_scope_filter in self.web_chip_btns:
                self.web_chip_btns[self.web_scope_filter].setChecked(True)
            return
        self.set_web_other_author(chosen.data())

    def set_web_other_author(self, author=None):
        self.web_scope_filter = "OTHERS"
        self.selected_web_author = author
        if hasattr(self, "web_chip_btns") and "OTHERS" in self.web_chip_btns:
            self.web_chip_btns["OTHERS"].setChecked(True)
        self._render_kpis()
        self._render_website()

    def set_web_scope_filter(self, scope):
        self.web_scope_filter = scope
        if scope != "OTHERS":
            self.selected_web_author = None
        if hasattr(self, "web_chip_btns") and scope in self.web_chip_btns:
            self.web_chip_btns[scope].setChecked(True)
        self._render_kpis()
        self._render_website()

    def _get_filtered_website_items(self):
        wc_all = self._get_web_catalog_source()
        scope = getattr(self, "web_scope_filter", "ALL") or "ALL"
        author = self.selected_web_author if scope == "OTHERS" else None
        q = self.in_search.text().strip().lower()
        out = []
        for w in wc_all:
            if scope == "MINE" and not self._is_own_web_item(w):
                continue
            elif scope == "OTHERS" and self._is_own_web_item(w):
                continue
            elif scope == "STARRED" and not bool(w.get("starred_by_me")):
                continue
            if author:
                if str(w.get("uploaded_by") or "").strip().lower() != str(author).strip().lower():
                    continue
            if q:
                hay = " ".join([
                    w.get("title") or "",
                    w.get("filename") or "",
                    w.get("uploaded_by") or "",
                    w.get("date_obs") or "",
                    w.get("telescope") or "",
                    w.get("filter") or "",
                    " ".join(w.get("_matched_edited_files") or []),
                    " ".join(w.get("_matched_local_folders") or []),
                ]).lower()
                if q not in hay:
                    continue
            out.append(w)
        return out

    def _check_startup_updates(self):
        w = AsyncWorker(self.backend.check_tools_updates)
        self._workers.add(w)

        def _ok(ts):
            self._workers.discard(w)
            if not ts:
                return
            outdated = []
            for key, label in (("nebulocity", "Nebulocity"), ("stacker", "AstroStacker"), ("editor", "AstroWizard")):
                t = ts.get(key) or {}
                if t.get("up_to_date") is False:
                    outdated.append(label)
            if outdated:
                self.btn_hdr_update.setText(f"Update ({len(outdated)})" if len(outdated) > 1 else "Update Available")
                self.btn_hdr_update.setToolTip(f"Updates available for: {', '.join(outdated)}. Click to open Settings.")
                self.btn_hdr_update.setVisible(True)
            else:
                self.btn_hdr_update.setVisible(False)

        w.signals.finished.connect(_ok)
        w.signals.error.connect(lambda _e: self._workers.discard(w))
        self.pool.start(w)

    def _get_base_sessions(self):
        hs = self.chk_hide_solar.isChecked()
        hd = self.chk_hide_dups.isChecked()
        hz = self.chk_hide_zero.isChecked()
        out = []
        for s in self.backend.local_sessions:
            if hs and s.get("canonical_id") in ("sun", "moon"):
                continue
            if hd and s.get("is_restacked") and s.get("has_raw_counterpart"):
                continue
            if hz and (s.get("shots_stacked") or 0) == 0:
                continue
            out.append(s)
        return out

    def _session_local_state(self, s):
        if s.get("linked_edited_files"):
            return "EDITS"
        if s.get("linked_wizardstacks"):
            return "STACKED"
        return "RAW"

    def _matches_upload_filter(self, s, filt):
        st = s.get("match_status")
        if filt == "UPLOADED":
            return st in ("UPLOADED_SESSION", "UPLOADED_MANUAL")
        if filt in ("UNUPLOADED", "UNUPLOADED_ANY"):
            return st not in ("UPLOADED_SESSION", "UPLOADED_MANUAL", "IGNORED")
        return True

    def _get_filtered_sessions(self):
        q = self.in_search.text().strip().lower()
        src = self.cb_source.currentData() or "ALL"
        sort_by = self.cb_sort.currentData() or "date-desc"

        items = []
        for s in self._get_base_sessions():
            if not self._matches_upload_filter(s, self.status_filter):
                continue
            if self.state_filter != "ALL" and self._session_local_state(s) != self.state_filter:
                continue

            if src == "SINGLE_ONLY" and s.get("is_combined"):
                continue
            if src == "COMBINED_ONLY" and not s.get("is_combined"):
                continue
            if src == "Restacked" and not s.get("is_restacked"):
                continue
            if src not in ("ALL", "SINGLE_ONLY", "COMBINED_ONLY", "Restacked"):
                sk = s.get("session_kind") or ""
                tel = s.get("telescope") or ""
                if sk != src and tel != src:
                    continue

            if q:
                hay = " ".join([
                    s.get("display_name") or "", s.get("auto_display_name") or "",
                    s.get("custom_name") or "", s.get("raw_target") or "",
                    s.get("catalog_code") or "", s.get("constellation") or "",
                    s.get("date_iso") or "", s.get("folder_name") or "",
                    s.get("filter") or "",
                ]).lower()
                if q not in hay:
                    continue
            items.append(s)

        if sort_by == "date-asc":
            items.sort(key=lambda x: x.get("date_iso") or "")
        elif sort_by == "exp-desc":
            items.sort(key=lambda x: x.get("integration_seconds") or 0, reverse=True)
        elif sort_by == "subs-desc":
            items.sort(key=lambda x: x.get("shots_stacked") or 0, reverse=True)
        elif sort_by == "name-asc":
            items.sort(key=lambda x: x.get("display_name") or "")
        else:
            items.sort(key=lambda x: x.get("date_iso") or "", reverse=True)
        return items

    def _render_all(self):
        self._render_kpis()
        self._render_sessions()
        self._render_targets()
        self._render_website()

    def _get_targets_rollup(self):
        return self.backend.engine.build_target_rollup(
            self.backend.local_sessions,
            self.backend.edited_items,
            self.backend.web_catalog,
            hide_solar=self.chk_hide_solar.isChecked(),
            hide_restacked_dups=self.chk_hide_dups.isChecked(),
        )

    def _render_kpis(self):
        base = self._get_base_sessions()
        uploaded = sum(1 for s in base if s.get("match_status") in ("UPLOADED_SESSION", "UPLOADED_MANUAL"))
        unup = sum(1 for s in base if s.get("match_status") not in ("UPLOADED_SESSION", "UPLOADED_MANUAL", "IGNORED"))

        rollup = self._get_targets_rollup()
        tgt_uploaded = sum(1 for r in rollup if r.get("coverage_status") == "All Nights Uploaded")
        tgt_needs_up = len(rollup) - tgt_uploaded
        tgt_not_on_site = sum(1 for r in rollup if int(r.get("web_count") or 0) == 0)

        # Update top navigation tabs with live counts
        wc_all = self._get_web_catalog_source()
        tab_counts = {
            "sessions": len(base),
            "targets": len(rollup),
            "website": len(wc_all),
        }
        for tid, btn in self.tab_btns.items():
            base_lbl = self._tab_base_labels.get(tid, btn.text())
            if tid in tab_counts:
                btn.setText(f"{base_lbl} ({tab_counts[tid]})")
            else:
                btn.setText(base_lbl)

        # Sessions sidebar upload status chips
        sess_counts = {
            "ALL": len(base),
            "UPLOADED": uploaded,
            "UNUPLOADED": unup,
        }
        for st_id, btn in self.chip_btns.items():
            base_lbl = self._chip_base_labels.get(st_id, btn.text())
            btn.setText(f"{base_lbl} ({sess_counts.get(st_id, 0)})")

        # Sessions top processing state bar counts (scoped to active Upload Status)
        state_pool = [s for s in base if self._matches_upload_filter(s, self.status_filter)]
        state_counts = {"ALL": len(state_pool), "RAW": 0, "STACKED": 0, "EDITS": 0}
        for s in state_pool:
            st_k = self._session_local_state(s)
            state_counts[st_k] = state_counts.get(st_k, 0) + 1
        for sid, btn in self.state_btns.items():
            base_lbl = self._state_base_labels.get(sid, sid)
            btn.setText(f"{base_lbl} ({state_counts.get(sid, 0)})")

        # Targets contextual sidebar chip counts
        tgt_counts = {
            "ALL": len(rollup),
            "NEEDS_UPLOAD": tgt_needs_up,
            "NOT_ON_SITE": tgt_not_on_site,
            "ALL_UPLOADED": tgt_uploaded,
        }
        for tid_k, btn in self.tgt_chip_btns.items():
            btn.setText(f"{self._tgt_chip_base_labels.get(tid_k, tid_k)} ({tgt_counts.get(tid_k, 0)})")

        # Web Catalog contextual sidebar chip counts
        self._update_web_scope_chip_labels()

    def _clear_grid(self, grid):
        while grid.count():
            item = grid.takeAt(0)
            w = item.widget()
            if w:
                self._card_widgets.pop(getattr(w, "thumb_key", None), None)
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _compute_grid_cols(self, scroll):
        vp_w = scroll.viewport().width()
        if vp_w < 120:
            vp_w = max(500, self.width() - 275 - 365 - 24)
        avail = max(240, vp_w - 28)
        # Target ~240-300px cards so thumbnails keep balanced proportions and never overflow horizontally
        return max(1, (avail + 12) // (238 + 12))

    def _populate_card_grid(self, grid, cards, cols):
        for c in range(max(12, grid.columnCount())):
            grid.setColumnStretch(c, 0)
        for r in range(max(2, grid.rowCount())):
            grid.setRowStretch(r, 0)
        for idx, card in enumerate(cards):
            grid.addWidget(card, idx // cols, idx % cols, Qt.AlignTop)
        for c in range(cols):
            grid.setColumnStretch(c, 1)
        rows = ((len(cards) + cols - 1) // cols) if cards else 0
        grid.setRowStretch(rows, 1)

    def _render_sessions(self):
        items = self._get_filtered_sessions()
        self.lbl_sess_count.setText(f"Showing {len(items)} sessions")

        # Cards
        self._clear_grid(self.sess_grid)
        cols = self._compute_grid_cols(self.sess_scroll)
        self._last_grid_cols_by_tab["sessions"] = cols
        cards = []
        for s in items:
            is_sel = (self.selected_type == "session" and self.selected_key == s["session_key"])
            card = SessionCard(s, self.thumb_mgr, is_selected=is_sel)
            card.selected.connect(self.select_session)
            card.activated.connect(lambda k: (self.select_session(k), self.open_selected_folder()))
            card.setContextMenuPolicy(Qt.CustomContextMenu)
            card.customContextMenuRequested.connect(
                lambda pos, k=s["session_key"], c=card: self._show_session_context_menu(k, c.mapToGlobal(pos))
            )
            self._card_widgets[card.thumb_key] = card
            cards.append(card)
        self._populate_card_grid(self.sess_grid, cards, cols)

        # Table
        self.sess_table.setSortingEnabled(False)
        self.sess_table.setRowCount(len(items))
        for r, s in enumerate(items):
            foot_txt, _ = _session_footer_summary(s)
            vals = [
                (s["status_short"], None),
                (s["pipeline_label"], None),
                (s["date_iso"], None),
                (s["display_name"] + (" [Combined]" if s.get("is_combined") else ""), None),
                (s["catalog_code"], None),
                (s["filter"], None),
                (f"{s['shots_stacked']} / {s['shots_taken']}", (int(s.get("shots_stacked") or 0), int(s.get("shots_taken") or 0))),
                (s["integration_formatted"], float(s.get("integration_seconds") or 0.0)),
                (foot_txt, None),
            ]
            for c, (val, sort_key) in enumerate(vals):
                it = SortableTableItem(val, sort_key=sort_key)
                if c == 0:
                    it.setData(Qt.UserRole, s["session_key"])
                self.sess_table.setItem(r, c, it)
        self.sess_table.setSortingEnabled(True)

    def _render_edited(self):
        q = self.in_search.text().strip().lower()
        all_ed = self.backend.edited_items or []
        items = []
        for ed in all_ed:
            is_up = ed.get("match_status") == "UPLOADED_SESSION"
            if self.edited_filter == "UNUPLOADED" and is_up:
                continue
            if self.edited_filter == "UPLOADED" and not is_up:
                continue
            if q:
                hay = " ".join([ed.get("display_name") or "", ed.get("filename") or "", ed.get("target_subfolder") or ""]).lower()
                if q not in hay:
                    continue
            items.append(ed)

        cnt_txt = (
            f"Edited Photos Folder ({len(items)} of {len(all_ed)} files)"
            if (q or self.edited_filter != "ALL")
            else f"Edited Photos Folder ({len(items)} files)"
        )
        self.lbl_edited_count.setText(cnt_txt)
        self._clear_grid(self.ed_grid)
        cols = self._compute_grid_cols(self.ed_scroll)
        self._last_grid_cols_by_tab["edited"] = cols
        cards = []
        for ed in items:
            is_sel = (self.selected_type == "edited" and self.selected_key == ed["edited_key"])
            card = EditedCard(ed, self.thumb_mgr, is_selected=is_sel)
            card.selected.connect(self.select_edited)
            card.activated.connect(lambda k: (self.select_edited(k), self.open_selected_edit_folder()))
            card.upload_clicked.connect(lambda k: self.open_upload_dialog(edited_key=k))
            card.setContextMenuPolicy(Qt.CustomContextMenu)
            card.customContextMenuRequested.connect(
                lambda pos, k=ed["edited_key"], c=card: self._show_edited_context_menu(k, c.mapToGlobal(pos))
            )
            self._card_widgets[card.thumb_key] = card
            cards.append(card)
        self._populate_card_grid(self.ed_grid, cards, cols)

    def _render_targets(self):
        rollup = self._get_targets_rollup()
        if self.target_filter == "NEEDS_UPLOAD":
            rollup = [r for r in rollup if r.get("coverage_status") != "All Nights Uploaded"]
        elif self.target_filter == "NOT_ON_SITE":
            rollup = [r for r in rollup if int(r.get("web_count") or 0) == 0]
        elif self.target_filter == "ALL_UPLOADED":
            rollup = [r for r in rollup if r.get("coverage_status") == "All Nights Uploaded"]

        q = self.in_search.text().strip().lower()
        if q:
            rollup = [
                row for row in rollup
                if q in " ".join([
                    row.get("display_name") or "",
                    row.get("catalog_code") or "",
                    row.get("constellation") or "",
                    row.get("coverage_status") or "",
                ]).lower()
            ]
        self.targets_tree.setSortingEnabled(False)
        self.targets_tree.clear()
        for row in rollup:
            skeys = list(dict.fromkeys(
                (row.get("session_keys") or [])
                + (row.get("combined_session_keys") or [])
                + (row.get("single_session_keys") or [])
            ))
            matched_sessions = [
                self.backend.session_by_key[sk]
                for sk in skeys
                if sk in self.backend.session_by_key
            ]
            matched_sessions.sort(
                key=lambda s: (1 if s.get("is_combined") else 0, s.get("date_iso") or ""),
                reverse=True,
            )
            primary_sk = matched_sessions[0]["session_key"] if matched_sessions else None

            top_vals = [
                (row["coverage_status"], None),
                (row["display_name"], None),
                (row["catalog_code"], None),
                (row["constellation"], None),
                (row["single_sessions"], int(row.get("single_sessions") or 0)),
                (row["combined_sessions"] or "—", int(row.get("combined_sessions") or 0)),
                (row["local_formatted"], float(row.get("local_seconds") or 0.0)),
                (row["edited_count"], int(row.get("edited_count") or 0)),
                (row["web_count"], int(row.get("web_count") or 0)),
            ]
            top_it = SortableTreeWidgetItem([str(v[0]) for v in top_vals] + [""])
            for c, (_val, sort_key) in enumerate(top_vals):
                if sort_key is not None:
                    top_it.set_sort_key(c, sort_key)
                if c in (4, 5, 6, 7, 8):
                    top_it.setTextAlignment(c, Qt.AlignRight | Qt.AlignVCenter)

            cat_code = (row.get("catalog_code") or "").strip()
            search_tok = cat_code if (cat_code and cat_code != "—") else (row.get("display_name") or "")
            top_it.setData(0, Qt.UserRole, {
                "is_child": False,
                "canonical_id": row["canonical_id"],
                "display_name": row["display_name"],
                "catalog_code": cat_code,
                "search_tok": search_tok,
                "single_sessions": int(row.get("single_sessions") or 0),
                "session_keys": [s["session_key"] for s in matched_sessions],
                "primary_session_key": primary_sk,
            })

            if len(matched_sessions) >= 2:
                for ms in matched_sessions:
                    is_comb = bool(ms.get("is_combined"))
                    sess_label = (
                        f"[Combined] {ms.get('display_name') or 'Combined Session'}"
                        if is_comb
                        else f"{ms.get('date_iso') or '—'} • {ms.get('display_name') or ms.get('folder_name')}"
                    )
                    ed_cnt = len(ms.get("linked_edited_files") or [])
                    web_cnt = len(ms.get("matched_web_items") or [])
                    c_vals = [
                        (f"  ↳ {ms.get('status_short') or 'Session'}", None),
                        (sess_label, None),
                        (ms.get("session_kind") or "—", None),
                        (ms.get("filter") or "—", None),
                        ("—" if is_comb else "1", 0 if is_comb else 1),
                        ("1" if is_comb else "—", 1 if is_comb else 0),
                        (ms.get("integration_formatted") or "—", float(ms.get("integration_seconds") or 0.0)),
                        (ed_cnt, ed_cnt),
                        (web_cnt, web_cnt),
                        ("Inspect →", None),
                    ]
                    ch_it = SortableTreeWidgetItem([str(v[0]) for v in c_vals])
                    for cc, (_cv, csk) in enumerate(c_vals):
                        if csk is not None:
                            ch_it.set_sort_key(cc, csk)
                        if cc in (4, 5, 6, 7, 8):
                            ch_it.setTextAlignment(cc, Qt.AlignRight | Qt.AlignVCenter)
                    ch_it.setForeground(0, QBrush(QColor("#94a3b8")))
                    ch_it.setForeground(1, QBrush(QColor("#38bdf8" if is_comb else "#e2e8f0")))
                    ch_it.setForeground(9, QBrush(QColor("#2dd4bf")))
                    ch_it.setData(0, Qt.UserRole, {
                        "is_child": True,
                        "session_key": ms["session_key"],
                        "canonical_id": row["canonical_id"],
                        "display_name": ms.get("display_name") or row["display_name"],
                    })
                    top_it.addChild(ch_it)

            self.targets_tree.addTopLevelItem(top_it)

            if row["single_sessions"] >= 2:
                btn = QPushButton(f"Combine ({row['single_sessions']})")
                btn.setProperty("variant", "accent")
                btn.setStyleSheet("padding: 2px 8px; font-size: 11px;")
                btn.clicked.connect(partial(self.open_combine_dialog, row["canonical_id"]))
                self.targets_tree.setItemWidget(top_it, 9, btn)
            elif row["combined_sessions"] > 0:
                top_it.setText(9, f"{row['combined_sessions']} Combined")
                top_it.set_sort_key(9, int(row["combined_sessions"]))
            else:
                top_it.setText(9, "—")
                top_it.set_sort_key(9, 0)
        self.targets_tree.setSortingEnabled(True)

    def _render_website(self):
        wc_all = self._get_web_catalog_source()
        wc = self._get_filtered_website_items()
        url = self.backend.settings.get("website_url") or "https://nebulocity.space"
        scope = getattr(self, "web_scope_filter", "ALL") or "ALL"
        if scope == "OTHERS" and self.selected_web_author:
            scope_lbl = f"@{self.selected_web_author}"
        else:
            scope_lbl = {
                "MINE": "My Uploads",
                "ALL": "Community Catalog",
                "OTHERS": "Other Astronomers",
                "STARRED": "Starred by Me",
            }.get(scope, "Web Catalog")
        self.lbl_web_count.setText(
            f"Showing {len(wc)} of {len(wc_all)} Observations ({scope_lbl}) • {url}"
        )
        self.web_table.setSortingEnabled(False)
        self.web_table.setRowCount(len(wc))
        sel_row = -1
        for r, w in enumerate(wc):
            ed_files = w.get("_matched_edited_files") or []
            raw_dirs = w.get("_matched_local_folders") or []
            if ed_files:
                local_match = f"Edited: {', '.join(ed_files)}"
            elif raw_dirs:
                local_match = f"Raw: {', '.join(raw_dirs)}"
            else:
                local_match = "—"
            rig_parts = [p for p in (w.get("telescope"), w.get("filter")) if p and str(p).strip() not in ("", "—")]
            rig_str = " • ".join(rig_parts) if rig_parts else "—"
            scnt = int(w.get("star_count") or 0)
            star_str = f"★ {scnt}" if w.get("starred_by_me") else (f"☆ {scnt}" if scnt > 0 else "0")
            author_str = f"@{w.get('uploaded_by') or '—'}"
            vals = [
                (w.get("date_obs") or "—", None),
                (w.get("title") or "Untitled", None),
                (author_str, None),
                (star_str, scnt),
                (w.get("exposure_formatted") or "—", float(w.get("exposure_seconds") or 0.0)),
                (rig_str, None),
                (w.get("filename") or "—", None),
                (local_match, None),
            ]
            for c, (val, sort_key) in enumerate(vals):
                it = SortableTableItem(val, sort_key=sort_key)
                if c == 0:
                    it.setData(Qt.UserRole, {
                        "id": w.get("id"),
                        "title": w.get("title") or "Untitled",
                        "filename": w.get("filename") or "",
                        "uploaded_by": w.get("uploaded_by") or "",
                    })
                if c == 3:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    if w.get("starred_by_me"):
                        it.setForeground(QBrush(QColor("#fbbf24")))
                self.web_table.setItem(r, c, it)
            if w.get("id") and w.get("id") == self.selected_web_id:
                sel_row = r
        self.web_table.setSortingEnabled(True)
        if sel_row >= 0:
            self.web_table.selectRow(sel_row)
            if getattr(self, "active_tab", "") == "website":
                self.select_web_item(self.selected_web_id)
        elif wc and getattr(self, "active_tab", "") == "website":
            first_item = self.web_table.item(0, 0)
            meta = (first_item.data(Qt.UserRole) if first_item else None) or {}
            if meta.get("id"):
                self.web_table.selectRow(0)
                self.select_web_item(meta["id"])
        elif not wc and getattr(self, "active_tab", "") == "website":
            self.select_web_item(None)

    # ------------------------------------------------------------------ Selection & Inspector
    def select_session(self, session_key):
        s = self.backend.session_by_key.get(session_key)
        if not s:
            return
        self.selected_type = "session"
        self.selected_key = session_key
        self._active_edit_preview_key = None
        self._inspected_preview_override = None
        for tk, card in self._card_widgets.items():
            if isinstance(card, SessionCard):
                sel = (card.session_key == session_key)
                card.setProperty("selected", "true" if sel else "false")
                card.style().unpolish(card)
                card.style().polish(card)

        self.insp_badge.setText(s["status_short"])
        self.insp_badge.setStyleSheet(pill_style(s["match_status"]))
        self.insp_title.setText(s["display_name"])
        self.btn_rename_session.setVisible(True)
        auto_name = s.get("auto_display_name") or s["display_name"]
        custom_name = (s.get("custom_name") or "").strip()
        if custom_name and auto_name and custom_name != auto_name:
            self.insp_subtitle.setText(f"Target: {auto_name} • {s['object_type']} in {s['constellation']} • {s['session_kind']}")
        else:
            self.insp_subtitle.setText(f"{s['object_type']} in {s['constellation']} • {s['session_kind']}")
        self._update_stepper(s["pipeline_stage"])

        pix = self.thumb_mgr.get_session_pixmap(s, 480)
        self._set_insp_pixmap(pix, "No preview available")

        for b in (self.btn_stacker, self.btn_wizard, self.btn_upload, self.btn_folder, self.btn_manual_override):
            b.setEnabled(True)
        ws_list = s.get("linked_wizardstacks") or []
        eds_list = s.get("linked_edited_files") or []
        has_stack_or_edit = bool(ws_list or eds_list)
        is_ed_comb = bool(s.get("is_edits_only_combined"))
        self.btn_stacker.setEnabled(not is_ed_comb)
        self.btn_stacker.setText("1. Restack in AstroStacker" if ws_list else "1. Stack in AstroStacker")
        self.btn_stacker.setToolTip(
            "No raw COMBINED staging folder on disk — re-combine original sessions to restack"
            if is_ed_comb
            else "Launch AstroStacker on this session"
        )
        self.btn_wizard.setText("2. Re-edit in AstroWizard" if eds_list else "2. Edit in AstroWizard")
        self.btn_folder.setToolTip("Open combined edits folder" if is_ed_comb else "Open raw session folder")
        self.btn_master.setEnabled(has_stack_or_edit)
        self.btn_master.setToolTip(
            "Open target's Edit folder" if has_stack_or_edit
            else "No stack or edited file in the Edit folder yet"
        )
        self.btn_uncombine.setVisible(bool(s.get("is_combined") and not is_ed_comb))

        # Pipeline & web text
        lines = []
        if ws_list:
            if len(ws_list) == 1:
                lines.append(f"AstroStacker Stack: {os.path.basename(ws_list[0])}")
            else:
                lines.append(f"AstroStacker Stacks ({len(ws_list)}):")
                for p in ws_list:
                    lines.append(f"  • {os.path.basename(p)}")
        else:
            lines.append("AstroStacker: Not stacked with WizardStack yet")
        if eds_list:
            lines.append(
                f"AstroWizard Edit: {eds_list[0]['filename']}"
                if len(eds_list) == 1
                else f"AstroWizard Edits: {len(eds_list)} edit sessions (see above)"
            )
        else:
            lines.append("AstroWizard Edit: No edited file in Edited Folder yet")
        if s.get("matched_web_items"):
            lines.append(f"On Nebulocity.space: {s['matched_web_items'][0].get('filename', '')}")
        else:
            lines.append("Website Status: Not uploaded to nebulocity.space yet")
        self.insp_web_lbl.setText(_wrap_breakable("\n".join(lines)))

        self.meta_vals["date"].setText(s["date_iso"])
        self.meta_vals["night"].setText(s.get("obs_night") or "—")
        self.meta_vals["integration"].setText(f"{s['integration_formatted']} ({int(round(s['integration_seconds']))}s)")
        self.meta_vals["subs"].setText(f"{s['shots_stacked']} stacked / {s['shots_taken']} taken ({s['exp_str']}s)")
        self.meta_vals["filter"].setText(f"{s['filter']} • Gain {s['gain']}")
        coords = f"{s['ra_deg']:.3f}°, {s['dec_deg']:+.3f}°" if (s.get("ra_deg") is not None and s.get("dec_deg") is not None) else "—"
        self.meta_vals["coords"].setText(coords)
        self.meta_vals["disk"].setText(f"{s['sub_fits_on_disk']} subs ({s['failed_fits_on_disk']} failed)")
        temp = f"{s['min_temp']}°C - {s['max_temp']}°C" if s.get("min_temp") is not None else "—"
        self.meta_vals["temp"].setText(temp)
        self.lbl_path.setText(_wrap_breakable(s["folder_path"]))
        self.lbl_path.setToolTip(s["folder_path"])

        self._populate_comb_box(s)
        self._populate_edits_box(s)

    def select_edited(self, edited_key):
        ed = self.backend.edited_by_key.get(edited_key)
        if not ed:
            return
        self.selected_type = "edited"
        self.selected_key = edited_key
        self._active_edit_preview_key = None
        self._inspected_preview_override = None
        for card in self._card_widgets.values():
            if isinstance(card, EditedCard):
                sel = (card.edited_key == edited_key)
                card.setProperty("selected", "true" if sel else "false")
                card.style().unpolish(card)
                card.style().polish(card)

        self.insp_badge.setText(ed["status_short"])
        self.insp_badge.setStyleSheet(pill_style(ed["match_status"]))
        self.insp_title.setText(ed["display_name"])
        self.btn_rename_session.setVisible(False)
        self.insp_subtitle.setText(f"Edited Photo ({ed['filename']}) in {ed['target_subfolder']}")
        self._update_stepper("4_UPLOADED" if ed["match_status"] == "UPLOADED_SESSION" else "3_EDITED")

        pix = self.thumb_mgr.get_edited_pixmap(ed, 480)
        self._set_insp_pixmap(pix, "No preview available")

        linked_sk = ed.get("matched_session_key")
        linked_sess = self.backend.session_by_key.get(linked_sk) if linked_sk else None
        has_raw = bool(linked_sess)
        self.btn_stacker.setText(
            "1. Restack in AstroStacker" if (linked_sess and linked_sess.get("linked_wizardstacks")) else "1. Stack in AstroStacker"
        )
        self.btn_wizard.setText("2. Re-edit in AstroWizard")
        self.btn_stacker.setEnabled(has_raw)
        self.btn_folder.setEnabled(has_raw)
        self.btn_folder.setToolTip("Open linked raw session folder" if has_raw else "No linked local raw session found")
        for b in (self.btn_wizard, self.btn_upload, self.btn_master):
            b.setEnabled(True)
        self.btn_master.setToolTip("Reveal edited file in Explorer")
        self.btn_manual_override.setEnabled(False)
        self.btn_uncombine.setVisible(False)
        self.comb_box.setVisible(False)
        if linked_sess and linked_sess.get("linked_edited_files"):
            self._populate_edits_box(linked_sess)
        else:
            self.edits_box.setVisible(False)

        lines = [f"Edited File: {ed['filename']}"]
        if ed.get("source_wizardstack"):
            lines.append(f"Source Stack: {os.path.basename(ed['source_wizardstack'])}")
        if ed.get("matched_web_items"):
            lines.append(f"Uploaded to Nebulocity.space as {ed['matched_web_items'][0].get('filename', '')}")
        else:
            lines.append("Ready to Upload to Nebulocity.space")
        self.insp_web_lbl.setText(_wrap_breakable("\n".join(lines)))

        self.meta_vals["date"].setText(ed["date_iso"])
        self.meta_vals["night"].setText(ed.get("session_date_label") or ed.get("obs_night") or "—")
        self.meta_vals["integration"].setText(ed["integration_formatted"])
        self.meta_vals["subs"].setText(f"{ed['shots_stacked']} frames" if ed.get("shots_stacked") else "—")
        self.meta_vals["filter"].setText(ed["filter"])
        self.meta_vals["coords"].setText("—")
        self.meta_vals["disk"].setText(_wrap_breakable(ed["target_subfolder"]))
        self.meta_vals["temp"].setText("—")
        self.lbl_path.setText(_wrap_breakable(ed["file_path"]))
        self.lbl_path.setToolTip(ed["file_path"])

    def _populate_comb_box(self, s):
        while self.comb_box_lay.count():
            it = self.comb_box_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        if s.get("is_combined"):
            const = s.get("constituent_sessions") or []
            hdr = QLabel(f"Multi-Session Dataset ({s.get('constituent_count') or len(const)} Sessions)")
            hdr.setWordWrap(True)
            hdr.setMinimumWidth(0)
            hdr.setStyleSheet("font-weight: 700; color: #c084fc;")
            self.comb_box_lay.addWidget(hdr)
            for cs in const:
                btn = QPushButton(f"{cs.get('date_iso') or cs.get('obs_night')} • {cs.get('sub_frames_linked') or cs.get('shots_stacked') or 0} subs")
                btn.setMinimumWidth(0)
                btn.clicked.connect(partial(self.select_session, cs.get("session_key")))
                self.comb_box_lay.addWidget(btn)
            self.comb_box.setVisible(True)
        elif s.get("part_of_combined") and s.get("combined_keys"):
            hdr = QLabel("Part of Combined Session:")
            hdr.setWordWrap(True)
            hdr.setMinimumWidth(0)
            hdr.setStyleSheet("font-weight: 700; color: #c084fc;")
            self.comb_box_lay.addWidget(hdr)
            names = s.get("combined_names") or []
            for idx, ck in enumerate(s["combined_keys"]):
                btn = QPushButton(names[idx] if idx < len(names) else "View Combined Session")
                btn.setMinimumWidth(0)
                btn.clicked.connect(partial(self.select_session, ck))
                self.comb_box_lay.addWidget(btn)
            self.comb_box.setVisible(True)
        else:
            others = [
                x for x in self.backend.local_sessions
                if not x.get("is_combined") and x["canonical_id"] == s["canonical_id"] and x["session_key"] != s["session_key"]
            ]
            if others:
                hdr = QLabel(f"{len(others)} other session(s) available for {s['display_name']}")
                hdr.setWordWrap(True)
                hdr.setMinimumWidth(0)
                hdr.setStyleSheet("font-size: 12px; color: #c084fc; font-weight: 600;")
                b = QPushButton(f"Combine All ({len(others) + 1})")
                b.setMinimumWidth(0)
                b.setProperty("variant", "accent")
                b.clicked.connect(partial(self.open_combine_dialog, s["canonical_id"]))
                self.comb_box_lay.addWidget(hdr)
                self.comb_box_lay.addWidget(b)
                self.comb_box.setVisible(True)
            else:
                self.comb_box.setVisible(False)

    def _populate_edits_box(self, s):
        while self.edits_list_lay.count():
            it = self.edits_list_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        eds_list = s.get("linked_edited_files") or []
        if not eds_list:
            self.edits_box.setVisible(False)
            return

        self.edits_box.setVisible(True)
        self.edits_hdr_lbl.setText(f"AVAILABLE EDITS ({len(eds_list)}) — PREVIEW OR UPLOAD")

        for idx_e, e_ref in enumerate(eds_list, 1):
            ek = e_ref.get("edited_key")
            ed_full = self.backend.edited_by_key.get(ek) if ek else None
            ed = ed_full or e_ref
            is_up = (ed.get("match_status") == "UPLOADED_SESSION")
            badge_txt = "✓ Uploaded" if is_up else "Ready to Upload"
            badge_kind = "UPLOADED_SESSION" if is_up else "NOT_UPLOADED"

            row_frame = QFrame()
            row_frame.setStyleSheet(
                "background-color: rgba(15, 23, 42, 0.72); border: 1px solid rgba(148, 163, 184, 0.22); "
                "border-radius: 6px;"
            )
            rlay = QVBoxLayout(row_frame)
            rlay.setContentsMargins(8, 6, 8, 6)
            rlay.setSpacing(4)

            top_r = QHBoxLayout()
            top_r.setContentsMargins(0, 0, 0, 0)
            top_r.setSpacing(6)
            fn_lbl = QLabel(f"#{idx_e}  {ed.get('filename') or os.path.basename(ed.get('file_path', ''))}")
            fn_lbl.setWordWrap(True)
            fn_lbl.setMinimumWidth(0)
            fn_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #f1f5f9; border: none; background: transparent;")
            top_r.addWidget(fn_lbl, 1)
            st_pill = make_pill(badge_txt, badge_kind)
            top_r.addWidget(st_pill)
            rlay.addLayout(top_r)

            bot_r = QHBoxLayout()
            bot_r.setContentsMargins(0, 0, 0, 0)
            bot_r.setSpacing(6)
            dt_str = ed.get("date_iso") or ""
            ext_str = os.path.splitext(ed.get("filename") or "")[1].upper().lstrip(".")
            sub_parts = [p for p in (ext_str, dt_str) if p]
            sub_lbl = QLabel(" • ".join(sub_parts) if sub_parts else "Edited output")
            sub_lbl.setMinimumWidth(0)
            sub_lbl.setStyleSheet("font-size: 11px; color: #94a3b8; border: none; background: transparent;")
            bot_r.addWidget(sub_lbl, 1)

            btn_prev = QPushButton("Preview")
            btn_prev.setFixedHeight(24)
            btn_prev.setStyleSheet("padding: 2px 8px; font-size: 11px;")
            btn_prev.clicked.connect(partial(self._preview_session_edit, s, ed))

            btn_up = QPushButton("Re-upload" if is_up else "Upload")
            btn_up.setFixedHeight(24)
            if not is_up:
                btn_up.setProperty("variant", "upload")
            btn_up.setStyleSheet("padding: 2px 10px; font-size: 11px;")
            btn_up.clicked.connect(
                partial(self.open_upload_dialog, session_key=s["session_key"], edited_key=ek)
            )

            bot_r.addWidget(btn_prev)
            bot_r.addWidget(btn_up)
            rlay.addLayout(bot_r)
            self.edits_list_lay.addWidget(row_frame)

    def _preview_session_edit(self, s, ed):
        ek = ed.get("edited_key")
        self._active_edit_preview_key = ek
        self._inspected_preview_override = ed
        ed_full = self.backend.edited_by_key.get(ek) if ek else None
        pix = self.thumb_mgr.get_edited_pixmap(ed_full or ed, 480)
        if pix:
            self._set_insp_pixmap(pix, "No preview available")
        else:
            self.insp_preview.clear()
            self.insp_preview.setText(f"Loading {ed.get('filename', 'edit')}...")
        self.show_toast(f"Previewing edit: {ed.get('filename', '')}")

    def rename_selected_session(self):
        if self.selected_type != "session" or not self.selected_key:
            return
        s = self.backend.session_by_key.get(self.selected_key)
        if not s:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Rename Session (In-App Only)")
        dlg.setMinimumWidth(440)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr = QLabel("Set Session Name in Nebulocity")
        hdr.setStyleSheet("font-size: 15px; font-weight: 700; color: #2dd4bf;")
        lay.addWidget(hdr)

        auto_name = s.get("auto_display_name") or s["display_name"]
        info = QLabel(
            f"Raw Folder: {s['folder_name']}\n"
            f"Auto-Detected Target: {auto_name}\n\n"
            "Note: Original files and folders in your raw input folder are never renamed or modified."
        )
        info.setWordWrap(True)
        info.setStyleSheet("font-size: 12px; color: #94a3b8;")
        lay.addWidget(info)

        in_name = QLineEdit()
        in_name.setText(s.get("custom_name") or s.get("display_name") or "")
        in_name.setPlaceholderText(auto_name)
        in_name.selectAll()
        lay.addWidget(in_name)

        btns = QHBoxLayout()
        btn_reset = QPushButton("Reset to Default")
        btn_cancel = QPushButton("Cancel")
        btn_save = QPushButton("Save Name")
        btn_save.setProperty("variant", "primary")
        btn_save.setDefault(True)

        def _apply_name(val):
            res = self.backend.set_session_custom_name(s["session_key"], val)
            if not res.get("ok"):
                QMessageBox.warning(dlg, "Rename Session", res.get("error") or "Failed to save session name.")
                return
            dlg.accept()
            self._apply_backend_state()
            self.select_session(s["session_key"])
            if val.strip():
                self.show_toast(f"Session renamed in-app to '{val.strip()}'")
            else:
                self.show_toast(f"Session name reset to '{auto_name}'")

        btn_reset.clicked.connect(lambda: _apply_name(""))
        btn_cancel.clicked.connect(dlg.reject)
        btn_save.clicked.connect(lambda: _apply_name(in_name.text()))
        in_name.returnPressed.connect(lambda: _apply_name(in_name.text()))

        btns.addWidget(btn_reset)
        btns.addStretch(1)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        lay.addLayout(btns)
        dlg.exec()

    def _update_stepper(self, stage):
        order = ["raw", "stack", "edit", "web"]
        cur = {"1_RAW": 0, "2_STACKED": 1, "3_EDITED": 2, "4_UPLOADED": 3}.get(stage, 0)
        for i, sid in enumerate(order):
            lbl = self.step_lbls[sid]
            if i < cur or (cur == 3 and i == 3):
                lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #34d399; background: transparent;")
            elif i == cur:
                lbl.setStyleSheet("font-size: 11px; font-weight: 800; color: #22d3ee; background: transparent;")
            else:
                lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748b; background: transparent;")

    def _set_insp_pixmap(self, pix, fallback_text):
        self._insp_pix = pix
        if pix and not pix.isNull():
            _apply_cover_pixmap(self.insp_preview, pix)
        else:
            self.insp_preview.clear()
            self.insp_preview.setText(fallback_text)

    @Slot(str, QPixmap)
    def _on_thumb_ready(self, ck, pix):
        card = self._card_widgets.get(ck)
        if card:
            card.set_thumb(pix)
        if self.selected_type == "session" and self._active_edit_preview_key and ck == f"e|{self._active_edit_preview_key}|480":
            self._set_insp_pixmap(pix, "No preview")
        elif self.selected_type == "session" and not self._active_edit_preview_key and ck == f"s|{self.selected_key}|480":
            self._set_insp_pixmap(pix, "No preview")
        elif self.selected_type == "edited" and ck == f"e|{self.selected_key}|480":
            self._set_insp_pixmap(pix, "No preview")

    def _on_insp_preview_click(self, _event):
        if self._insp_pix:
            title = self.insp_title.text()
            if self.selected_type == "session" and isinstance(self._inspected_preview_override, dict):
                fn = self._inspected_preview_override.get("filename")
                if fn:
                    title = f"{title} — {fn}"
            ShotLightboxDialog(title, self.insp_subtitle.text(), pixmap=self._insp_pix, parent=self).exec()

    # ------------------------------------------------------------------ Web Photo Inspector & Actions
    def _set_web_insp_pixmap(self, pix, fallback_text="Select a Web Catalog observation"):
        self._web_insp_pix = pix
        if pix and not pix.isNull():
            _apply_cover_pixmap(self.web_insp_preview, pix)
        else:
            self.web_insp_preview.clear()
            self.web_insp_preview.setText(fallback_text)

    def _find_web_item_by_id(self, photo_id):
        if not photo_id:
            return None
        for w in self._get_web_catalog_source():
            if w.get("id") == photo_id:
                return w
        return None

    def show_web_toast(self, msg):
        if hasattr(self, "web_insp_toast"):
            self.web_insp_toast.setText(msg)
            self.web_insp_toast.setVisible(True)
            self.web_toast_timer.start(6500)

    def select_web_item(self, photo_id):
        w = self._find_web_item_by_id(photo_id)
        if not w:
            self.selected_web_id = None
            self.web_insp_star_badge.setText("★ 0")
            self.web_insp_star_badge.setStyleSheet(pill_style("INCOMPLETE"))
            self._set_web_insp_pixmap(None, "Select a Web Catalog observation")
            self.web_insp_title.setText("Select an Observation")
            self.web_insp_subtitle.setText("Click any row in Web Catalog to view preview, download options, stars, and comparisons.")
            self.btn_web_star.setEnabled(False)
            self.btn_web_star.setText("★ Star")
            self.btn_web_star.setStyleSheet("")
            self.btn_web_fullsize.setEnabled(False)
            self.btn_web_download.setEnabled(False)
            self.btn_web_compare.setEnabled(False)
            for lbl in self.web_meta_vals.values():
                lbl.setText("—")
            return

        self.selected_web_id = photo_id
        cnt = int(w.get("star_count") or 0)
        starred = bool(w.get("starred_by_me"))
        own = self._is_own_web_item(w)

        self.web_insp_star_badge.setText(f"★ {cnt}")
        self.web_insp_star_badge.setStyleSheet(pill_style("STARRED" if (starred or cnt > 0) else "INCOMPLETE"))
        self.web_insp_title.setText(w.get("title") or "Untitled Observation")

        author = w.get("uploaded_by") or "Astronomer"
        local_notes = []
        if w.get("_matched_edited_files"):
            local_notes.append(f"Edited: {', '.join(w['_matched_edited_files'])}")
        if w.get("_matched_local_folders"):
            local_notes.append(f"Raw: {', '.join(w['_matched_local_folders'])}")
        sub_parts = [f"@{author}", w.get("date_obs") or "—", w.get("filename") or ""]
        if local_notes:
            sub_parts.append(" | ".join(local_notes))
        self.web_insp_subtitle.setText(" • ".join(p for p in sub_parts if p))

        self.btn_web_star.setEnabled(not own)
        if own:
            self.btn_web_star.setText(f"★ {cnt} Stars (Yours)")
            self.btn_web_star.setToolTip("You cannot star your own observation")
            self.btn_web_star.setStyleSheet("")
        elif starred:
            self.btn_web_star.setText(f"★ Starred ({cnt})")
            self.btn_web_star.setToolTip("Click to remove your star")
            self.btn_web_star.setStyleSheet(
                "color: #fbbf24; border-color: rgba(251,191,36,0.7); "
                "background-color: rgba(251,191,36,0.16); font-weight: 700;"
            )
        else:
            self.btn_web_star.setText(f"★ Star ({cnt})" if cnt > 0 else "★ Star")
            self.btn_web_star.setToolTip("Star this observation")
            self.btn_web_star.setStyleSheet("")

        self.btn_web_fullsize.setEnabled(True)
        self.btn_web_download.setEnabled(True)
        self.btn_web_compare.setEnabled(True)

        self.web_meta_vals["date"].setText(w.get("date_obs") or "—")
        self.web_meta_vals["author"].setText(f"@{author}")
        self.web_meta_vals["integration"].setText(w.get("exposure_formatted") or "—")
        flt = w.get("filter") or "—"
        gain = w.get("gain")
        self.web_meta_vals["filter"].setText(f"{flt} • Gain {gain}" if gain not in (None, "", "—") else flt)
        rig = w.get("telescope") or "—"
        fl = w.get("focal_len_mm") or w.get("focal_length")
        self.web_meta_vals["rig"].setText(f"{rig} ({fl}mm)" if fl else rig)
        ra = w.get("_ra_deg")
        dec = w.get("_dec_deg")
        self.web_meta_vals["coords"].setText(
            f"{ra:.3f}°, {dec:+.3f}°" if (ra is not None and dec is not None) else "—"
        )
        fov_lbl = (w.get("fov") or {}).get("label") or "—"
        self.web_meta_vals["fov"].setText(fov_lbl)
        dims = w.get("dimensions") or (
            f"{w['width_px']} × {w['height_px']}"
            if w.get("width_px") and w.get("height_px")
            else "—"
        )
        self.web_meta_vals["dims"].setText(f"{dims} • ★ {cnt}")

        assets = w.get("assets") or {}
        rel = assets.get("thumb") or assets.get("full")
        if not rel:
            self._set_web_insp_pixmap(None, "No web preview available")
            return
        cache_key = f"{photo_id}|{rel}"
        cached = self._web_pix_cache.get(cache_key)
        if cached and not cached.isNull():
            self._set_web_insp_pixmap(cached, "No preview")
            return

        self._set_web_insp_pixmap(None, "Loading preview...")

        def _fetch():
            raw = self.backend.fetch_web_image_bytes(rel, timeout=25)
            img = QImage.fromData(raw)
            return None if img.isNull() else img

        worker = AsyncWorker(_fetch)
        self._workers.add(worker)

        def _ok(img):
            self._workers.discard(worker)
            if img is not None:
                pix = QPixmap.fromImage(img)
                if len(self._web_pix_cache) > 120:
                    self._web_pix_cache.clear()
                self._web_pix_cache[cache_key] = pix
                if self.selected_web_id == photo_id:
                    self._set_web_insp_pixmap(pix, "No preview")
            elif self.selected_web_id == photo_id:
                self._set_web_insp_pixmap(None, "Preview unavailable")

        def _err(_msg):
            self._workers.discard(worker)
            if self.selected_web_id == photo_id:
                self._set_web_insp_pixmap(None, "Could not load preview")

        worker.signals.finished.connect(_ok)
        worker.signals.error.connect(_err)
        self.pool.start(worker)

    def _on_web_row_selected(self, item):
        if not item:
            return
        first = self.web_table.item(item.row(), 0)
        meta = (first.data(Qt.UserRole) if first else None) or {}
        pid = meta.get("id")
        if pid:
            self.select_web_item(pid)

    def _on_web_preview_click(self, _event=None):
        w = self._find_web_item_by_id(self.selected_web_id)
        if not w:
            return
        WebFullSizeDialog(
            self.backend,
            self.pool,
            w,
            on_download_cb=self._download_web_photo_dialog,
            on_star_cb=self._toggle_web_star,
            parent=self,
        ).exec()

    def _on_web_star_clicked(self):
        if self.selected_web_id:
            self._toggle_web_star(self.selected_web_id)

    def _toggle_web_star(self, photo_id, on_done=None):
        if not photo_id:
            return
        if not self.backend.settings.get("auth_cookie"):
            if not self.open_auth_dialog(message="Sign in to star other astronomers' observations on nebulocity.space."):
                return

        w = self._find_web_item_by_id(photo_id)
        if w and self._is_own_web_item(w):
            self.show_web_toast("You cannot star your own observation.")
            return

        self.btn_web_star.setEnabled(False)
        worker = AsyncWorker(lambda: self.backend.toggle_web_star(photo_id))
        self._workers.add(worker)

        def _ok(res):
            self._workers.discard(worker)
            if isinstance(res, dict) and res.get("auth_required"):
                self.select_web_item(self.selected_web_id)
                self.open_auth_dialog(message=res.get("error") or "Please sign in to star images.")
                if callable(on_done):
                    on_done(res)
                return
            if not (isinstance(res, dict) and res.get("ok")):
                err = (res.get("error") if isinstance(res, dict) else None) or "Could not update star."
                self.select_web_item(self.selected_web_id)
                self.show_web_toast(err)
                if callable(on_done):
                    on_done(res)
                return
            self._render_kpis()
            self._render_website()
            if self.selected_web_id:
                self.select_web_item(self.selected_web_id)
            starred = bool(res.get("starred"))
            cnt = int(res.get("star_count") or 0)
            self.show_web_toast(f"{'Starred' if starred else 'Removed star'} (★ {cnt})")
            if callable(on_done):
                on_done(res)

        def _err(msg):
            self._workers.discard(worker)
            self.select_web_item(self.selected_web_id)
            self.show_web_toast(f"Star error: {msg}")
            if callable(on_done):
                on_done({"ok": False, "error": msg})

        worker.signals.finished.connect(_ok)
        worker.signals.error.connect(_err)
        self.pool.start(worker)

    def _on_web_download_clicked(self):
        w = self._find_web_item_by_id(self.selected_web_id)
        if not w:
            return
        fmt = self.cb_web_dl_fmt.currentData() or "original"
        self._download_web_photo_dialog(w, fmt, parent_dlg=self)

    def _download_web_photo_dialog(self, web_item, fmt="original", parent_dlg=None):
        if not web_item:
            return
        parent_w = parent_dlg or self
        fmt_key = str(fmt or "original").lower().strip()
        src_name = web_item.get("filename") or web_item.get("title") or "observation"
        stem = os.path.splitext(str(src_name))[0]
        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "observation"
        if fmt_key == "original":
            assets = web_item.get("assets") or {}
            rel = assets.get("original_fits") or assets.get("web_fits") or assets.get("full") or ""
            orig_ext = os.path.splitext(rel.split("?")[0])[1] or ".fits"
            default_name = f"{stem}{orig_ext}"
            file_filter = f"Original File (*{orig_ext});;All Files (*)"
        elif fmt_key == "web_fits":
            default_name = f"{stem}_solved.fits"
            file_filter = "FITS Image (*.fits *.fit);;All Files (*)"
        elif fmt_key == "png":
            default_name = f"{stem}.png"
            file_filter = "PNG Image (*.png)"
        elif fmt_key == "tiff":
            default_name = f"{stem}.tiff"
            file_filter = "TIFF Image (*.tiff *.tif)"
        else:
            default_name = f"{stem}.jpg"
            file_filter = "JPEG Image (*.jpg *.jpeg)"

        dl_dir = self.backend.settings.get("edited_folder") or os.path.expanduser("~")
        dest_path, _ = QFileDialog.getSaveFileName(
            parent_w,
            f"Download Observation ({fmt_key.upper()})",
            os.path.join(dl_dir, default_name),
            file_filter,
        )
        if not dest_path:
            return

        self.show_web_toast(f"Downloading {os.path.basename(dest_path)}...")
        self.btn_web_download.setEnabled(False)
        worker = AsyncWorker(lambda: self.backend.download_web_photo(web_item, fmt_key, dest_path))
        self._workers.add(worker)

        def _ok(res):
            self._workers.discard(worker)
            self.btn_web_download.setEnabled(bool(self.selected_web_id))
            if isinstance(res, dict) and res.get("ok"):
                kb = round(float(res.get("size_bytes") or 0) / 1024.0, 1)
                self.show_web_toast(f"Saved {os.path.basename(dest_path)} ({kb} KB)")
            else:
                err = (res.get("error") if isinstance(res, dict) else None) or "Download failed."
                QMessageBox.warning(parent_w, "Download Failed", str(err))

        def _err(msg):
            self._workers.discard(worker)
            self.btn_web_download.setEnabled(bool(self.selected_web_id))
            QMessageBox.warning(parent_w, "Download Failed", str(msg))

        worker.signals.finished.connect(_ok)
        worker.signals.error.connect(_err)
        self.pool.start(worker)

    def open_similar_shots_comparator(self):
        w = self._find_web_item_by_id(self.selected_web_id)
        if not w:
            return
        SimilarShotsComparatorDialog(
            self.backend,
            self.thumb_mgr,
            self.pool,
            w,
            on_star_cb=self._toggle_web_star,
            parent=self,
        ).exec()

    def open_selected_web_on_site(self):
        base = (self.backend.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
        w = self._find_web_item_by_id(self.selected_web_id)
        if w and w.get("id"):
            webbrowser.open(f"{base}/?photo={w['id']}")
        else:
            webbrowser.open(base)

    # ------------------------------------------------------------------ Actions
    def switch_tab(self, tab_id):
        if tab_id == "edited":
            tab_id = "sessions"
        self.active_tab = tab_id
        if tab_id in self.tab_btns:
            self.tab_btns[tab_id].setChecked(True)
        idx = {"sessions": 0, "targets": 1, "website": 2, "planner": 3}.get(tab_id, 0)
        self.center_stack.setCurrentIndex(idx)
        is_planner = (tab_id == "planner")
        if hasattr(self, "sidebar_widget"):
            self.sidebar_widget.setVisible(not is_planner)
        if hasattr(self, "inspector_widget"):
            self.inspector_widget.setVisible(not is_planner)
        if hasattr(self, "inspector_stack"):
            self.inspector_stack.setCurrentIndex(1 if tab_id == "website" else 0)

        if not is_planner and hasattr(self, "sb_mode_stack"):
            sb_idx = {"sessions": 0, "targets": 1, "website": 2}.get(tab_id, 0)
            for i_pg, pg in enumerate(self._sb_pages):
                pg.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred if i_pg == sb_idx else QSizePolicy.Ignored)
            self.sb_mode_stack.setCurrentIndex(sb_idx)
            self.display_opts_box.setVisible(tab_id in ("sessions", "targets"))
            self.chk_hide_zero.setVisible(tab_id == "sessions")
            placeholders = {
                "sessions": "Search target, M31, IC 1805, date...",
                "targets": "Search target name, catalog ID...",
                "website": "Search web target, astronomer, rig, filename...",
            }
            self.in_search.setPlaceholderText(placeholders.get(tab_id, "Search..."))

        if is_planner and hasattr(self, "planner_widget"):
            self.planner_widget.recompute_plan()
        if tab_id == "sessions" and self.backend.local_sessions and self.selected_type != "session":
            base = self._get_base_sessions()
            if base:
                self.select_session(base[0]["session_key"])
        elif tab_id == "website":
            if self.selected_web_id and self._find_web_item_by_id(self.selected_web_id):
                self.select_web_item(self.selected_web_id)
            else:
                self._render_website()
        if tab_id == "sessions":
            QTimer.singleShot(0, self._reflow_cards_if_needed)

    def set_session_layout(self, mode):
        self.session_layout = mode
        self.btn_cards.setChecked(mode == "cards")
        self.btn_table.setChecked(mode == "table")
        self.sess_view_stack.setCurrentIndex(0 if mode == "cards" else 1)

    def set_status_filter(self, st):
        self.status_filter = st
        if st in self.chip_btns:
            self.chip_btns[st].setChecked(True)
        if self.active_tab != "sessions":
            self.switch_tab("sessions")
        self._render_kpis()
        self._render_sessions()

    def set_state_filter(self, sf):
        self.state_filter = sf
        if sf in self.state_btns:
            self.state_btns[sf].setChecked(True)
        if self.active_tab != "sessions":
            self.switch_tab("sessions")
        self._render_sessions()

    def set_target_filter(self, tf):
        self.target_filter = tf
        if tf in self.tgt_chip_btns:
            self.tgt_chip_btns[tf].setChecked(True)
        self._render_targets()

    def reset_filters(self):
        self.in_search.setText("")
        if self.active_tab == "targets":
            self.set_target_filter("ALL")
        elif self.active_tab == "website":
            self.selected_web_author = None
            auth_user = self.backend.settings.get("auth_user") if isinstance(self.backend.settings.get("auth_user"), dict) else None
            self.set_web_scope_filter("MINE" if (auth_user and auth_user.get("username")) else "ALL")
        else:
            self.state_filter = "ALL"
            if "ALL" in self.state_btns:
                self.state_btns["ALL"].setChecked(True)
            self.cb_source.blockSignals(True)
            self.cb_source.setCurrentIndex(0)
            self.cb_source.blockSignals(False)
            self.cb_sort.blockSignals(True)
            self.cb_sort.setCurrentIndex(0)
            self.cb_sort.blockSignals(False)
            self.set_status_filter("ALL")

    def _on_filter_changed(self):
        self.btn_clear_srch.setVisible(bool(self.in_search.text()))
        self._render_sessions()
        self._render_targets()
        self._render_website()

    def _on_display_toggles_changed(self):
        with self.backend._state_lock:
            self.backend.settings["hide_solar_lunar"] = self.chk_hide_solar.isChecked()
            self.backend.settings["hide_restacked_duplicates"] = self.chk_hide_dups.isChecked()
            self.backend.settings["hide_zero_stacked"] = self.chk_hide_zero.isChecked()
            self.backend.save_current_settings()
        self._render_all()
        if hasattr(self, "planner_widget") and self.planner_widget is not None:
            self.planner_widget.recompute_plan()

    def _on_sess_table_click(self, item):
        row = item.row()
        first = self.sess_table.item(row, 0)
        if first:
            sk = first.data(Qt.UserRole)
            if sk:
                self.select_session(sk)

    def _on_target_tree_click(self, item, _col):
        if not item:
            return
        meta = item.data(0, Qt.UserRole) or {}
        if meta.get("is_child"):
            sk = meta.get("session_key")
            if sk:
                if hasattr(self, "inspector_stack"):
                    self.inspector_stack.setCurrentIndex(0)
                self.select_session(sk)
            return
        if item.childCount() > 0:
            item.setExpanded(not item.isExpanded())
        psk = meta.get("primary_session_key")
        if psk:
            if hasattr(self, "inspector_stack"):
                self.inspector_stack.setCurrentIndex(0)
            self.select_session(psk)

    def show_toast(self, msg):
        self.insp_toast.setText(msg)
        self.insp_toast.setVisible(True)
        self.toast_timer.start(6500)

    def trigger_sync(self):
        self.btn_hdr_sync.setEnabled(False)
        self.btn_hdr_sync.setText("Syncing...")
        self.sync_pill.setText("Scanning Raw & Edited folders...")
        self.sync_pill.setVisible(True)
        def _sync_task():
            auth_check = None
            if self.backend.settings.get("auth_user") or self.backend.settings.get("auth_cookie"):
                auth_check = self.backend.check_website_auth()
            self.backend.rescan()
            return auth_check
        w = AsyncWorker(_sync_task)
        self._workers.add(w)
        w.signals.finished.connect(lambda res: self._on_sync_done(w, res))
        w.signals.error.connect(lambda _e: self._on_sync_done(w, None))
        self.pool.start(w)

    def _on_sync_done(self, w, auth_check=None):
        self._workers.discard(w)
        self.btn_hdr_sync.setEnabled(True)
        self.btn_hdr_sync.setText("Sync")
        self.thumb_mgr.clear()
        self._apply_backend_state()
        if isinstance(auth_check, dict) and auth_check.get("expired") and not auth_check.get("authenticated"):
            self.open_auth_dialog(
                message="Your Nebulocity login session expired. Please sign in again.",
                prefill_identifier=auth_check.get("username"),
            )

    def _on_auth_clicked(self):
        auth_user = self.backend.settings.get("auth_user")
        if isinstance(auth_user, dict) and auth_user.get("username"):
            menu = QMenu(self)
            act_web = menu.addAction("Open nebulocity.space")
            act_wiki = menu.addAction("Documentation Wiki")
            act_kofi = menu.addAction("Support on Ko-fi")
            act_sw = menu.addAction("Switch Account...")
            menu.addSeparator()
            act_out = menu.addAction("Log Out")
            chosen = menu.exec(self.btn_auth.mapToGlobal(self.btn_auth.rect().bottomLeft()))
            if chosen == act_web:
                self.open_website()
            elif chosen == act_wiki:
                self.open_wiki()
            elif chosen == act_kofi:
                webbrowser.open("https://ko-fi.com/aafuni")
            elif chosen == act_sw:
                self.open_auth_dialog()
            elif chosen == act_out:
                self.backend.logout_website_user()
                self._apply_backend_state()
        else:
            self.open_auth_dialog()

    def _on_help_clicked(self):
        menu = QMenu(self)
        act_guide = menu.addAction("User Guide && Pipeline Overview")
        act_wiki = menu.addAction("Documentation Wiki")
        act_fb = menu.addAction("Report Issue / Feature Request / Feedback...")
        menu.addSeparator()
        act_upd = menu.addAction("Check for Updates...")
        act_site = menu.addAction("Open nebulocity.space")
        act_kofi = menu.addAction("Support on Ko-fi")
        menu.addSeparator()
        act_about = menu.addAction("About Nebulocity")
        chosen = menu.exec(self.btn_hdr_help.mapToGlobal(self.btn_hdr_help.rect().bottomLeft()))
        if chosen == act_guide:
            self.open_help_guide()
        elif chosen == act_wiki:
            self.open_wiki()
        elif chosen == act_fb:
            self.open_feedback_dialog()
        elif chosen == act_upd:
            self.open_settings()
        elif chosen == act_site:
            self.open_website()
        elif chosen == act_kofi:
            webbrowser.open("https://ko-fi.com/aafuni")
        elif chosen == act_about:
            ver = getattr(self.backend.get_local_tools_summary().get("nebulocity") or {}, "get", lambda _k, d="": d)("local_version", "") or "2.4.9"
            QMessageBox.information(
                self,
                "About Nebulocity Desktop",
                f"Nebulocity Desktop Session Manager v{ver}\n\n"
                f"Website: {self.backend.settings.get('website_url') or 'https://nebulocity.space'}\n"
                f"Executable: {self.backend.get_nebulocity_exe_path()}",
            )

    def open_help_guide(self):
        dlg = HelpGuideDialog(self.backend, parent=self, on_open_feedback=self.open_feedback_dialog)
        dlg.exec()

    def open_feedback_dialog(self, category="feedback", title="", context_info=""):
        dlg = FeedbackDialog(
            self.backend, self.pool, category=category, title=title, context_info=context_info, parent=self
        )
        dlg.exec()

    def _show_session_context_menu(self, session_key, global_pos):
        s = self.backend.session_by_key.get(session_key)
        if not s:
            return
        self.select_session(session_key)
        ws_list = s.get("linked_wizardstacks") or []
        eds_list = s.get("linked_edited_files") or []
        has_stack_or_edit = bool(ws_list or eds_list)

        menu = QMenu(self)
        act_stack = menu.addAction("1. Restack in AstroStacker" if ws_list else "1. Stack in AstroStacker")
        act_edit = menu.addAction("2. Re-edit in AstroWizard" if eds_list else "2. Edit in AstroWizard")
        act_up = menu.addAction("3. Upload to Nebulocity...")
        menu.addSeparator()
        act_raw = menu.addAction("Open Raw Folder")
        act_ed_fld = menu.addAction("Open Edit Folder")
        act_ed_fld.setEnabled(has_stack_or_edit)
        menu.addSeparator()
        act_rename = menu.addAction("Rename Session (In-App)...")
        ovr_menu = menu.addMenu("Manual Status Override")
        act_mark_up = ovr_menu.addAction("Mark as Uploaded")
        act_mark_ign = ovr_menu.addAction("Ignore Session")
        act_mark_auto = ovr_menu.addAction("Reset to Auto-Match")
        act_uncomb = menu.addAction("Uncombine / Delete Combined Session") if s.get("is_combined") else None
        menu.addSeparator()
        act_fb = menu.addAction("Report Issue with This Session...")

        chosen = menu.exec(global_pos)
        if not chosen:
            return
        if chosen == act_stack:
            self.launch_stacker()
        elif chosen == act_edit:
            self.launch_wizard()
        elif chosen == act_up:
            self.open_upload_selected()
        elif chosen == act_raw:
            self.open_selected_folder()
        elif chosen == act_ed_fld:
            self.open_selected_edit_folder()
        elif chosen == act_rename:
            self.rename_selected_session()
        elif chosen == act_mark_up:
            self.set_manual_override("uploaded")
        elif chosen == act_mark_ign:
            self.set_manual_override("ignored")
        elif chosen == act_mark_auto:
            self.set_manual_override(None)
        elif act_uncomb and chosen == act_uncomb:
            self.uncombine_selected()
        elif chosen == act_fb:
            self.open_feedback_dialog(
                category="bug",
                context_info=f"Session: {s.get('display_name')} ({s.get('folder_name')})",
            )

    def _on_sess_table_context_menu(self, pos):
        it = self.sess_table.itemAt(pos)
        if not it:
            return
        first = self.sess_table.item(it.row(), 0)
        sk = first.data(Qt.UserRole) if first else None
        if sk:
            self._show_session_context_menu(sk, self.sess_table.viewport().mapToGlobal(pos))

    def _show_edited_context_menu(self, edited_key, global_pos):
        ed = self.backend.edited_by_key.get(edited_key)
        if not ed:
            return
        self.select_edited(edited_key)
        has_raw = bool(ed.get("matched_session_key") and ed["matched_session_key"] in self.backend.session_by_key)

        menu = QMenu(self)
        act_stack = menu.addAction("1. Stack Linked Session in AstroStacker")
        act_stack.setEnabled(has_raw)
        act_edit = menu.addAction("2. Re-edit in AstroWizard")
        act_up = menu.addAction("3. Upload to Nebulocity...")
        menu.addSeparator()
        act_raw = menu.addAction("Open Linked Raw Folder")
        act_raw.setEnabled(has_raw)
        act_ed_fld = menu.addAction("Reveal Edited File in Explorer")
        menu.addSeparator()
        act_fb = menu.addAction("Report Issue with This Photo...")

        chosen = menu.exec(global_pos)
        if not chosen:
            return
        if chosen == act_stack:
            self.launch_stacker()
        elif chosen == act_edit:
            self.launch_wizard()
        elif chosen == act_up:
            self.open_upload_selected()
        elif chosen == act_raw:
            self.open_selected_folder()
        elif chosen == act_ed_fld:
            self.open_selected_edit_folder()
        elif chosen == act_fb:
            self.open_feedback_dialog(
                category="bug",
                context_info=f"Edited Photo: {ed.get('filename')} ({ed.get('display_name')})",
            )

    def _on_targets_tree_context_menu(self, pos):
        it = self.targets_tree.itemAt(pos)
        if not it:
            return
        meta = it.data(0, Qt.UserRole) or {}
        sk = meta.get("session_key") or meta.get("primary_session_key")
        menu = QMenu(self)
        act_insp = menu.addAction("Inspect in Pipeline Inspector") if sk else None
        act_filter = menu.addAction("Filter Sessions in Sessions Tab") if not meta.get("is_child") else None
        act_comb = (
            menu.addAction(f"Combine Sessions ({meta.get('single_sessions', 0)})...")
            if (not meta.get("is_child") and meta.get("single_sessions", 0) >= 2)
            else None
        )
        menu.addSeparator()
        act_fb = menu.addAction("Report Target / Gazetteer Issue...")
        chosen = menu.exec(self.targets_tree.viewport().mapToGlobal(pos))
        if act_insp and chosen == act_insp:
            self.select_session(sk)
        elif act_filter and chosen == act_filter:
            tok = meta.get("search_tok") or meta.get("display_name") or ""
            if tok and str(tok).strip() != "—":
                self.in_search.setText(str(tok))
                self.state_filter = "ALL"
                if "ALL" in self.state_btns:
                    self.state_btns["ALL"].setChecked(True)
                self.set_status_filter("ALL")
        elif act_comb and chosen == act_comb:
            self.open_combine_dialog(meta.get("canonical_id"))
        elif chosen == act_fb:
            self.open_feedback_dialog(
                category="bug",
                context_info=f"Target Rollup: {meta.get('display_name') or meta.get('search_tok')}",
            )

    def _on_web_table_context_menu(self, pos):
        it = self.web_table.itemAt(pos)
        if not it:
            return
        first = self.web_table.item(it.row(), 0)
        meta = (first.data(Qt.UserRole) if first else None) or {}
        pid = meta.get("id")
        if pid:
            self.select_web_item(pid)
        w = self._find_web_item_by_id(pid)
        menu = QMenu(self)
        act_full = menu.addAction("View Full Size...") if w else None
        act_cmp = menu.addAction("Compare to Similar Sessions...") if w else None
        act_star = None
        if w and not self._is_own_web_item(w):
            act_star = menu.addAction("Remove Star" if w.get("starred_by_me") else "★ Star This Observation")
        act_dl = menu.addAction("Download Observation...") if w else None
        menu.addSeparator()
        act_site = menu.addAction("Open on nebulocity.space")
        act_fb = menu.addAction("Report Issue with This Observation...")
        chosen = menu.exec(self.web_table.viewport().mapToGlobal(pos))
        if act_full and chosen == act_full:
            self._on_web_preview_click()
        elif act_cmp and chosen == act_cmp:
            self.open_similar_shots_comparator()
        elif act_star and chosen == act_star:
            self._toggle_web_star(pid)
        elif act_dl and chosen == act_dl:
            self._on_web_download_clicked()
        elif chosen == act_site:
            self.open_selected_web_on_site()
        elif chosen == act_fb:
            self.open_feedback_dialog(
                category="bug",
                context_info=f"Website Observation: {meta.get('title') or ''} ({meta.get('id') or meta.get('filename') or ''})",
            )

    def open_auth_dialog(self, message=None, prefill_identifier=None):
        dlg = AuthDialog(self.backend, self.pool, self, message=message, prefill_identifier=prefill_identifier)
        if dlg.exec() == QDialog.Accepted:
            self._apply_backend_state()
            return True
        return False

    def open_settings(self):
        dlg = SettingsDialog(self.backend, self.pool, self, self)
        res = dlg.exec()
        if (res == QDialog.Accepted and dlg.saved_and_rescanned) or dlg.saved_and_rescanned:
            self.thumb_mgr.clear()
            self._apply_backend_state()

    def open_combine_dialog(self, target_cid=None):
        dlg = CombineSessionsDialog(self.backend, self.thumb_mgr, self.pool, target_cid=target_cid, parent=self)
        if dlg.exec() == QDialog.Accepted:
            self._apply_backend_state()
            if dlg.created_session_key:
                self.select_session(dlg.created_session_key)
            if dlg.created_message:
                self.show_toast(dlg.created_message)

    def open_upload_selected(self):
        if not self.selected_key:
            self.open_upload_dialog()
        elif self.selected_type == "edited":
            self.open_upload_dialog(edited_key=self.selected_key)
        else:
            self.open_upload_dialog(session_key=self.selected_key)

    def open_upload_dialog(self, file_path=None, session_key=None, edited_key=None):
        auth_user = self.backend.settings.get("auth_user")
        auth_cookie = self.backend.settings.get("auth_cookie")
        if not (isinstance(auth_user, dict) and auth_user.get("username")) or not auth_cookie:
            prev_user = auth_user.get("username") if isinstance(auth_user, dict) else None
            if not self.open_auth_dialog(
                message="Please sign in to your Nebulocity account to upload photos.",
                prefill_identifier=prev_user,
            ):
                return
        else:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                auth_check = self.backend.check_website_auth()
            finally:
                QApplication.restoreOverrideCursor()
            if not auth_check.get("authenticated"):
                self._apply_backend_state()
                if not self.open_auth_dialog(
                    message="Your Nebulocity login session expired. Please sign in again.",
                    prefill_identifier=auth_check.get("username"),
                ):
                    return
        dlg = UploadObservationDialog(
            self.backend, self.pool, file_path=file_path, session_key=session_key, edited_key=edited_key, parent=self
        )
        res_code = dlg.exec()
        if res_code == QDialog.Accepted or getattr(dlg, "did_upload", False):
            self._apply_backend_state()
            if getattr(dlg, "uploaded_message", ""):
                self.show_toast(dlg.uploaded_message)
            elif getattr(dlg, "uploaded_title", ""):
                self.show_toast(f"Uploaded '{dlg.uploaded_title}' to nebulocity.space!")

    def launch_stacker(self):
        if self.selected_type == "session":
            key = self.selected_key
        elif self.selected_type == "edited":
            ed = self.backend.edited_by_key.get(self.selected_key)
            key = ed.get("matched_session_key") if ed else None
        else:
            key = None
        res = self.backend.launch_astrostacker(key)
        if res.get("ok"):
            self.show_toast(res["message"])
        else:
            QMessageBox.warning(self, "AstroStacker", res.get("error") or "Could not launch AstroStacker.")

    def launch_wizard(self):
        if self.selected_type == "edited":
            res = self.backend.launch_astrowizard(edited_key=self.selected_key)
        else:
            s = self.backend.session_by_key.get(self.selected_key) if self.selected_key else None
            ws_list = (s.get("linked_wizardstacks") or []) if s else []
            eds_list = (s.get("linked_edited_files") or []) if s else []
            target_file = None
            if s and (len(ws_list) + len(eds_list) > 1):
                menu = QMenu(self)
                act_map = {}
                for p in ws_list:
                    act = menu.addAction(f"Stack: {os.path.basename(p)}")
                    act_map[act] = p
                if ws_list and eds_list:
                    menu.addSeparator()
                for e in eds_list:
                    act = menu.addAction(f"Edit: {e['filename']}")
                    act_map[act] = e["file_path"]
                if s.get("master_fits") and os.path.isfile(s["master_fits"]):
                    menu.addSeparator()
                    act = menu.addAction(f"Raw Master: {os.path.basename(s['master_fits'])}")
                    act_map[act] = s["master_fits"]
                menu.addSeparator()
                act_blank = menu.addAction("Blank AstroWizard Workspace")
                act_map[act_blank] = "__BLANK__"
                chosen = menu.exec(self.btn_wizard.mapToGlobal(self.btn_wizard.rect().bottomLeft()))
                if not chosen:
                    return
                target_file = act_map.get(chosen)
            res = self.backend.launch_astrowizard(session_key=self.selected_key, target_file=target_file)
        if res.get("ok"):
            self.show_toast(res["message"])
        else:
            QMessageBox.warning(self, "AstroWizard", res.get("error") or "Could not launch AstroWizard.")

    def _poll_external_tools(self):
        if self.backend.poll_watched_processes():
            self.trigger_sync()
            self.show_toast("External tool closed — refreshing sessions...")

    def open_selected_folder(self):
        if not self.selected_key:
            return
        if self.selected_type == "edited":
            res = self.backend.open_item_folder(edited_key=self.selected_key)
        else:
            res = self.backend.open_item_folder(session_key=self.selected_key)
        if isinstance(res, dict) and not res.get("ok", True):
            QMessageBox.warning(self, "Open Raw Folder", res.get("error") or "Folder not found.")

    def open_selected_edit_folder(self):
        if not self.selected_key:
            return
        if self.selected_type == "edited":
            res = self.backend.open_item_edit_folder(edited_key=self.selected_key)
        else:
            res = self.backend.open_item_edit_folder(session_key=self.selected_key)
        if isinstance(res, dict) and not res.get("ok", True):
            QMessageBox.warning(self, "Open Edit Folder", res.get("error") or "Edit folder not found.")

    def uncombine_selected(self):
        if self.selected_type != "session" or not self.selected_key:
            return
        s = self.backend.session_by_key.get(self.selected_key)
        if not s or not s.get("is_combined"):
            return
        extra = ""
        if s.get("linked_wizardstacks") or s.get("linked_edited_files"):
            extra = (
                "\n\nNote: Stacked and edited files in your Edits folder will be preserved "
                "and will remain visible as a Combined Session."
            )
        ans = QMessageBox.question(
            self,
            "Uncombine Combined Session",
            f"Uncombine and delete this combined staging folder?\n\n{s['folder_name']}\n\nAll original single session files remain untouched.{extra}",
        )
        if ans != QMessageBox.Yes:
            return
        res = self.backend.uncombine_session(s["session_key"])
        if res.get("ok"):
            self.selected_key = None
            self._apply_backend_state()
            self.show_toast(res["message"])
        else:
            QMessageBox.warning(self, "Uncombine Error", res.get("error") or "Failed.")

    def set_manual_status(self, status_val):
        if self.selected_type != "session" or not self.selected_key:
            return
        self.backend.set_manual_status(self.selected_key, status_val)
        self._apply_backend_state()

    def open_website(self):
        webbrowser.open(self.backend.settings.get("website_url") or "https://nebulocity.space")

    def open_wiki(self, section: str = ""):
        base = (self.backend.settings.get("website_url") or "https://nebulocity.space").rstrip("/")
        url = f"{base}/wiki/" + (f"#{section}" if section else "")
        webbrowser.open(url)

    def closeEvent(self, event):
        if hasattr(self, "planner_widget") and self.planner_widget is not None:
            self.planner_widget.shutdown()
        self.pool.waitForDone(2000)
        super().closeEvent(event)

    def _sync_side_widths(self):
        if hasattr(self, "sb_scroll") and hasattr(self, "sb_inner"):
            vw = self.sb_scroll.viewport().width()
            if vw > 40:
                self.sb_inner.setMaximumWidth(vw)
        if hasattr(self, "insp_scroll") and hasattr(self, "insp_inner"):
            vw = self.insp_scroll.viewport().width()
            if vw > 40:
                self.insp_inner.setMaximumWidth(vw)
        if hasattr(self, "web_insp_scroll") and hasattr(self, "web_insp_inner"):
            vw = self.web_insp_scroll.viewport().width()
            if vw > 40:
                self.web_insp_inner.setMaximumWidth(vw)
        if getattr(self, "_web_insp_pix", None) and hasattr(self, "web_insp_preview"):
            _apply_cover_pixmap(self.web_insp_preview, self._web_insp_pix)

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_side_widths()
        QTimer.singleShot(0, self._reflow_cards_if_needed)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            if obj is self.sb_scroll.viewport():
                self._sync_side_widths()
            elif obj is self.insp_scroll.viewport():
                self._sync_side_widths()
            elif hasattr(self, "web_insp_scroll") and obj is self.web_insp_scroll.viewport():
                self._sync_side_widths()
            elif obj is self.sess_scroll.viewport() and self.active_tab == "sessions" and self.session_layout == "cards":
                cols = self._compute_grid_cols(self.sess_scroll)
                if cols != self._last_grid_cols_by_tab.get("sessions"):
                    self._reflow_timer.start(35)
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.active_tab == "sessions" and self.session_layout == "cards":
            cols = self._compute_grid_cols(self.sess_scroll)
            if cols != self._last_grid_cols_by_tab.get("sessions"):
                self._reflow_timer.start(35)

    def _reflow_cards_if_needed(self):
        if self.active_tab == "sessions" and self.session_layout == "cards":
            cols = self._compute_grid_cols(self.sess_scroll)
            if cols != self._last_grid_cols_by_tab.get("sessions"):
                self._render_sessions()


def _ensure_spin_arrow_icons():
    """Generate tiny anti-aliased light arrow PNGs for dark QSpinBox / QDoubleSpinBox buttons."""
    import tempfile
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainter, QPolygonF

    tmp = tempfile.gettempdir()
    up_path = os.path.join(tmp, "nebulocity_spin_up.png")
    down_path = os.path.join(tmp, "nebulocity_spin_down.png")

    def _draw_tri(pts, out_path):
        img = QImage(12, 8, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#cbd5e1"))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
        p.end()
        img.save(out_path, "PNG")

    _draw_tri([(6.0, 1.5), (10.0, 6.0), (2.0, 6.0)], up_path)
    _draw_tri([(2.0, 2.0), (10.0, 2.0), (6.0, 6.5)], down_path)
    return up_path.replace("\\", "/"), down_path.replace("\\", "/")


def apply_dark_theme(app):
    """Apply dark Fusion palette + stylesheet so spinboxes, dates, and menus stay dark."""
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor("#07080d"))
    pal.setColor(QPalette.WindowText, QColor("#e2e8f0"))
    pal.setColor(QPalette.Base, QColor("#0a0d16"))
    pal.setColor(QPalette.AlternateBase, QColor("#0e1320"))
    pal.setColor(QPalette.ToolTipBase, QColor("#0e1320"))
    pal.setColor(QPalette.ToolTipText, QColor("#e2e8f0"))
    pal.setColor(QPalette.Text, QColor("#f1f5f9"))
    pal.setColor(QPalette.Button, QColor("#131926"))
    pal.setColor(QPalette.ButtonText, QColor("#e2e8f0"))
    pal.setColor(QPalette.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.Highlight, QColor("#0d9488"))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.PlaceholderText, QColor("#64748b"))
    app.setPalette(pal)

    up_url, down_url = _ensure_spin_arrow_icons()
    spin_qss = f"""
QComboBox, QDateEdit {{
    padding: 5px 26px 5px 9px;
}}
QComboBox::drop-down, QDateEdit::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
    border-top-right-radius: 5px;
    border-bottom-right-radius: 5px;
    background: transparent;
}}
QComboBox::down-arrow, QDateEdit::down-arrow {{
    image: url("{down_url}");
    width: 12px;
    height: 8px;
}}
QSpinBox, QDoubleSpinBox {{
    padding: 5px 24px 5px 9px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 18px;
    background-color: rgba(148, 163, 184, 0.10);
    border-left: 1px solid rgba(148, 163, 184, 0.16);
    border-top-right-radius: 5px;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: padding;
    subcontrol-position: bottom right;
    width: 18px;
    background-color: rgba(148, 163, 184, 0.10);
    border-left: 1px solid rgba(148, 163, 184, 0.16);
    border-bottom-right-radius: 5px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: rgba(34, 211, 238, 0.24);
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{up_url}");
    width: 12px;
    height: 8px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("{down_url}");
    width: 12px;
    height: 8px;
}}
"""
    app.setStyleSheet(DARK_QSS + spin_qss)


def launch_qt_app(backend_cls, icon_path=None):
    app = QApplication.instance() or QApplication(sys.argv)
    apply_dark_theme(app)
    if icon_path and os.path.isfile(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    backend = backend_cls()
    win = NebulocityMainWindow(backend, icon_path=icon_path)
    win.showMaximized()
    rc = app.exec()
    QThreadPool.globalInstance().waitForDone(2000)
    sys.exit(rc)
