#!/usr/bin/env python3
"""zune manager — desktop app for loading albums onto a Zune HD.

Drop album folders in; each one is looked up (MusicBrainz + Cover Art
Archive) and shown as a card you can correct. "Send to Zune" converts, tags
and uploads them one after another, then merges any duplicate artist.

All device and network work runs on one background worker, one job at a
time (MusicBrainz asks for one request a second, and the Zune can only do
one thing at once).
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import sys
import traceback

from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
                               QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

import pipeline
import zunelib as z

APP_ID = "io.github.mnavas.ZuneManager"
HERE = os.path.dirname(os.path.abspath(__file__))
ACCENT = "#e5197c"        # magenta
ACCENT2 = "#f5822a"       # orange
OK = "#3ecf8e"
WARN = "#f2b33d"
BAD = "#f2545b"

STYLE = f"""
QMainWindow, QWidget#root {{ background: #121016; }}
QWidget {{ color: #ece9f1; font-size: 13px; }}
QLabel#h1 {{ font-size: 30px; font-weight: 300; letter-spacing: -0.5px; }}
QLabel#h2 {{ font-size: 20px; font-weight: 300; color: #ece9f1; }}
QLabel#dim {{ color: #9a94a6; }}
QLabel#faint {{ color: #6d6778; font-size: 12px; }}
QLabel#note {{ color: {WARN}; font-size: 12px; }}
QFrame#card {{ background: #1b1820; border: 1px solid #2a2631; border-radius: 12px; }}
QFrame#card[state="done"] {{ border-color: #2c6b52; }}
QFrame#card[state="failed"] {{ border-color: #7a2f35; }}
QFrame#card[state="busy"] {{ border-color: {ACCENT}; }}
QFrame#drop {{ border: 2px dashed #3a3442; border-radius: 16px; background: #16131b; }}
QFrame#drop[hover="true"] {{ border-color: {ACCENT}; background: #1f1520; }}
QFrame#bar {{ background: #17141c; border-top: 1px solid #26222d; }}
QFrame#top {{ background: #121016; }}
QLineEdit {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 3px 6px; }}
QLineEdit:hover {{ border-color: #3a3442; }}
QLineEdit:focus {{ border-color: {ACCENT}; background: #221e28; }}
QLineEdit#big {{ font-size: 18px; font-weight: 600; }}
QPushButton {{ background: #26222d; border: 1px solid #332e3b; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ background: #2f2a37; }}
QPushButton:disabled {{ color: #5d5866; background: #1c1a21; border-color: #24212a; }}
QPushButton#primary {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 {ACCENT2});
                       border: none; color: white; font-weight: 600; padding: 9px 22px; font-size: 14px; }}
QPushButton#primary:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #f02a8b, stop:1 #ff9440); }}
QPushButton#primary:disabled {{ background: #2a2530; color: #6d6778; }}
QPushButton#link {{ background: transparent; border: none; color: #9a94a6; padding: 4px 6px; }}
QPushButton#link:hover {{ color: #ece9f1; }}
QToolButton {{ background: transparent; border: none; color: #8a8496; font-size: 15px; padding: 2px 6px; }}
QToolButton:hover {{ color: #ece9f1; }}
QProgressBar {{ background: #332d3b; border: none; border-radius: 3px; height: 6px; }}
QProgressBar::chunk {{ border-radius: 3px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                       stop:0 {ACCENT}, stop:1 {ACCENT2}); }}
QTableWidget {{ background: #16131b; border: 1px solid #26222d; border-radius: 8px; gridline-color: transparent; }}
QTableWidget::item {{ padding: 3px; }}
QTableWidget::item:selected {{ background: #2a2030; }}
QHeaderView::section {{ background: #16131b; color: #6d6778; border: none; padding: 4px; font-size: 11px; }}
QPlainTextEdit {{ background: #0e0c11; border: none; color: #b9b3c4;
                  font-family: monospace; font-size: 12px; }}
QCheckBox {{ color: #b9b3c4; spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #4a4453; background: #1b1820; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QScrollArea {{ border: none; background: transparent; }}
QWidget#listInner {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #332e3b; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""


# ── background worker ────────────────────────────────────────────────────────

class Worker(QObject):
    """Runs jobs one at a time on its own thread; talks back through signals."""
    log = Signal(str)
    analyzed = Signal(int, object, str)          # card id, plan or None, error
    progress = Signal(int, str, int, int)        # card id, phase, done, total
    sent = Signal(int, bool, str)                # card id, ok, message
    library = Signal(object, str)                # stats dict or None, error
    idle = Signal()

    def __init__(self):
        super().__init__()
        self.jobs: queue.Queue = queue.Queue()

    def run(self):
        z.set_log_sink(self.log.emit)
        while True:
            job = self.jobs.get()
            if job is None:
                return
            kind, args = job
            try:
                getattr(self, "_" + kind)(*args)
            except Exception as e:  # never let one job kill the worker
                self.log.emit(traceback.format_exc())
                if kind == "analyze":
                    self.analyzed.emit(args[0], None, str(e))
                elif kind == "send":
                    self.sent.emit(args[0], False, str(e))
                elif kind == "read_library":
                    self.library.emit(None, str(e))
            if self.jobs.empty():
                self.idle.emit()

    def _analyze(self, cid, folder, artist, album, online):
        self.progress.emit(cid, "Looking up…", 0, 0)
        try:
            plan = pipeline.analyze(folder, artist=artist, album=album, online=online)
        except ValueError as e:
            self.analyzed.emit(cid, None, str(e))
            return
        self.analyzed.emit(cid, plan, "")

    def _send(self, cid, plan, replace, prepare_only):
        self.progress.emit(cid, "Converting and tagging…", 0, len(plan.tracks))
        stage_dir = pipeline.stage(plan, progress=lambda d, t: self.progress.emit(cid, "Converting and tagging…", d, t))
        if prepare_only:
            self.sent.emit(cid, True, f"Prepared in {stage_dir}")
            return
        try:
            self.progress.emit(cid, "Sending to your Zune…", 0, 0)
            ok = pipeline.send(plan, stage_dir, replace=replace)
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)
        self.sent.emit(cid, ok, "On your Zune" if ok else "Upload failed: see the log")

    def _read_library(self):
        if not z.prepare_device():
            self.library.emit(None, "The Zune isn't ready. Unlock its screen and try again.")
            return
        rc, out = z._run_tool([os.path.join(z.XUNE_BUILD, "zune_library")], 180)
        stats = {}
        for key, label in (("tracks", "Tracks"), ("albums", "Albums"), ("artists", "Artists"),
                           ("playlists", "Playlists")):
            m = re.search(rf"^{label}\s*:\s*(\d+)", out, re.M)
            if m:
                stats[key] = int(m.group(1))
        m = re.search(r"Connected to:\s*(.+?)\s*\(", out)
        if m:
            stats["name"] = m.group(1)
        if rc != 0 or "tracks" not in stats:
            self.log.emit(out[-1500:])
            self.library.emit(None, "Couldn't read the library: see the log.")
            return
        self.library.emit(stats, "")


# ── widgets ───────────────────────────────────────────────────────────────────

def _has_audio(folder: str) -> bool:
    """True if any audio file is under folder (stops at the first one)."""
    for _root, _dirs, files in os.walk(folder):
        if any(os.path.splitext(f)[1].lower() in z.AUDIO_EXT for f in files):
            return True
    return False


def cover_pixmap(data: bytes | None, size: int) -> QPixmap:
    pm = QPixmap()
    if data:
        pm.loadFromData(data)
    if pm.isNull():
        pm = QPixmap(size, size)
        pm.fill(QColor("#26222d"))
        p = QPainter(pm)
        p.setPen(QColor("#5d5866"))
        f = QFont()
        f.setPixelSize(size // 3)
        p.setFont(f)
        p.drawText(pm.rect(), Qt.AlignCenter, "♪")
        p.end()
        return pm
    return pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)


class AlbumCard(QFrame):
    def __init__(self, cid: int, folder: str, app: "MainWindow"):
        super().__init__()
        self.cid, self.folder, self.app = cid, folder, app
        self.plan: pipeline.AlbumPlan | None = None
        self.state = "analyzing"            # analyzing | ready | error | queued | busy | done | failed
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(14)
        outer.addLayout(row)

        self.cover = QLabel()
        self.cover.setFixedSize(104, 104)
        self.cover.setPixmap(cover_pixmap(None, 104))
        row.addWidget(self.cover, 0, Qt.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(2)
        row.addLayout(info, 1)
        self.album_edit = QLineEdit(os.path.basename(folder))
        self.album_edit.setObjectName("big")
        self.album_edit.setPlaceholderText("Album")
        self.artist_edit = QLineEdit()
        self.artist_edit.setPlaceholderText("Artist")
        sub = QHBoxLayout()
        sub.setSpacing(4)
        self.year_edit = QLineEdit()
        self.year_edit.setPlaceholderText("Year")
        self.year_edit.setFixedWidth(64)
        self.genre_edit = QLineEdit()
        self.genre_edit.setPlaceholderText("Genre")
        sub.addWidget(self.artist_edit, 3)
        sub.addWidget(self.year_edit)
        sub.addWidget(self.genre_edit, 2)
        info.addWidget(self.album_edit)
        info.addLayout(sub)
        self.meta = QLabel("Looking up…")
        self.meta.setObjectName("dim")
        info.addWidget(self.meta)
        self.notes = QLabel()
        self.notes.setObjectName("note")
        self.notes.setWordWrap(True)
        self.notes.hide()
        info.addWidget(self.notes)
        for e in (self.album_edit, self.artist_edit, self.year_edit, self.genre_edit):
            e.textEdited.connect(self._edited)
            e.setEnabled(False)

        side = QVBoxLayout()
        side.setSpacing(6)
        row.addLayout(side)
        top = QHBoxLayout()
        top.addStretch(1)
        self.remove_btn = QToolButton(text="✕", toolTip="Remove from the list")
        self.remove_btn.clicked.connect(lambda: self.app.remove_card(self))
        top.addWidget(self.remove_btn)
        side.addLayout(top)
        self.lookup_btn = QPushButton("Look up again")
        self.lookup_btn.setObjectName("link")
        self.lookup_btn.setToolTip("Search MusicBrainz again using the artist and album typed here")
        self.lookup_btn.clicked.connect(self._lookup_again)
        self.lookup_btn.setEnabled(False)
        side.addWidget(self.lookup_btn, 0, Qt.AlignRight)
        self.tracks_btn = QPushButton("Tracks ▾")
        self.tracks_btn.setObjectName("link")
        self.tracks_btn.clicked.connect(self._toggle_tracks)
        self.tracks_btn.setEnabled(False)
        side.addWidget(self.tracks_btn, 0, Qt.AlignRight)
        side.addStretch(1)

        status = QHBoxLayout()
        self.replace_box = QCheckBox("Replace this artist on the Zune")
        self.replace_box.setToolTip("Deletes everything by this artist from the Zune first, then uploads.\n"
                                    "Only use it when this folder has everything you want for the artist.")
        self.replace_box.toggled.connect(self._replace_toggled)
        status.addWidget(self.replace_box)
        status.addStretch(1)
        self.status = QLabel()
        self.status.setObjectName("dim")
        status.addWidget(self.status)
        outer.addLayout(status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setRange(0, 0)
        outer.addWidget(self.bar)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["#", "TITLE", "FORMAT"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.itemChanged.connect(self._title_changed)
        self.table.hide()
        outer.addWidget(self.table)
        self._set_state("analyzing", "Looking up…")

    # -- state --
    def _set_state(self, state: str, text: str = "", color: str | None = None):
        self.state = state
        self.setProperty("state", state)
        self.style().unpolish(self)
        self.style().polish(self)
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {color};" if color else "")
        busy = state in ("analyzing", "busy")
        self.bar.setVisible(busy)
        editable = state in ("ready", "failed", "done") and self.plan is not None
        for e in (self.year_edit, self.genre_edit):
            e.setEnabled(editable)
        for e in (self.album_edit, self.artist_edit):   # also fixable when the lookup failed
            e.setEnabled(editable or state == "error")
        self.lookup_btn.setEnabled(state in ("ready", "error", "failed"))
        self.replace_box.setEnabled(state in ("ready", "failed"))
        self.remove_btn.setEnabled(state not in ("busy",))
        self.tracks_btn.setEnabled(self.plan is not None)
        self.table.setEnabled(editable)
        self.app.update_actions()

    def sendable(self) -> bool:
        return self.state in ("ready", "failed") and self.plan is not None

    # -- results from the worker --
    def show_plan(self, plan: pipeline.AlbumPlan | None, error: str):
        if plan is None:
            self.plan = None
            self.meta.setText(error or "Couldn't read this folder.")
            self._set_state("error", "Couldn't prepare this album", BAD)
            return
        self.plan = plan
        self.cover.setPixmap(cover_pixmap(plan.cover, 104))
        self.album_edit.setText(plan.album)
        self.artist_edit.setText(plan.artist)
        self.year_edit.setText(plan.year)
        self.genre_edit.setText(plan.genre)
        n = len(plan.tracks)
        bits = [f"{n} track{'s' if n != 1 else ''}"]
        if plan.conversions:
            bits.append(f"{plan.conversions} to convert to MP3")
        bits.append("matched on MusicBrainz" if plan.matched_online else "from the files' tags")
        if plan.cover_source:
            bits.append(f"cover from {plan.cover_source}")
        self.meta.setText(" · ".join(bits))
        self.notes.setText("\n".join(plan.notes))
        self.notes.setVisible(bool(plan.notes))
        self.table.blockSignals(True)
        self.table.setRowCount(n)
        for i, t in enumerate(plan.tracks):
            a = QTableWidgetItem(str(t.pos))
            a.setFlags(Qt.ItemIsEnabled)
            b = QTableWidgetItem(t.title)
            c = QTableWidgetItem(("→ MP3 · " if t.convert else "") + os.path.splitext(t.src)[1][1:].upper())
            c.setFlags(Qt.ItemIsEnabled)
            for col, it in enumerate((a, b, c)):
                self.table.setItem(i, col, it)
        self.table.blockSignals(False)
        self.table.setFixedHeight(min(320, 30 + 28 * n))
        self._set_state("ready", "Ready to send")

    def show_progress(self, phase: str, done: int, total: int):
        if self.state != "analyzing":
            self._set_state("busy", phase + (f" {done}/{total}" if total else ""), ACCENT)
        self.bar.setRange(0, total if total else 0)
        if total:
            self.bar.setValue(done)

    def show_sent(self, ok: bool, msg: str):
        if ok:
            self._set_state("done", "✓ " + msg, OK)
        else:
            self._set_state("failed", "✕ " + msg, BAD)

    def mark_queued(self):
        self._set_state("queued", "Waiting…")

    # -- edits --
    def _edited(self):
        if self.plan:
            self.plan.album = self.album_edit.text().strip()
            self.plan.artist = self.artist_edit.text().strip()
            self.plan.year = self.year_edit.text().strip()
            self.plan.genre = self.genre_edit.text().strip()
            if self.state == "done":
                self._set_state("ready", "Changed: send again to update")

    def _title_changed(self, item: QTableWidgetItem):
        if self.plan and item.column() == 1:
            self.plan.tracks[item.row()].title = item.text().strip()

    def _toggle_tracks(self):
        vis = not self.table.isVisible()
        self.table.setVisible(vis)
        self.tracks_btn.setText("Tracks ▴" if vis else "Tracks ▾")

    def _replace_toggled(self, on: bool):
        if on:
            artist = self.artist_edit.text().strip() or "this artist"
            r = QMessageBox.warning(
                self, "Replace artist?",
                f"Sending this album will first delete everything by “{artist}” from your Zune, "
                "then upload this folder.\n\nOnly use this when the folder has everything you want for that artist.",
                QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Cancel)
            if r != QMessageBox.Ok:
                self.replace_box.setChecked(False)

    def _lookup_again(self):
        self.plan = None
        self.app.analyze(self, artist=self.artist_edit.text().strip() or None,
                         album=self.album_edit.text().strip() or None)


class DropArea(QFrame):
    def __init__(self, app: "MainWindow"):
        super().__init__()
        self.app = app
        self.setObjectName("drop")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 50, 40, 50)
        lay.setSpacing(10)
        t = QLabel("drop album folders here")
        t.setObjectName("h2")
        t.setAlignment(Qt.AlignCenter)
        s = QLabel("Each folder is one album. FLAC and other formats are converted to MP3,\n"
                   "and the cover, titles and year are looked up for you.")
        s.setObjectName("dim")
        s.setAlignment(Qt.AlignCenter)
        b = QPushButton("Add albums…")
        b.clicked.connect(app.pick_folders)
        lay.addWidget(t)
        lay.addWidget(s)
        lay.addWidget(b, 0, Qt.AlignCenter)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("zune manager")
        self.resize(980, 760)
        self.setAcceptDrops(True)
        self.settings = QSettings("mnavas", "zune-manager")
        self.cards: list[AlbumCard] = []
        self._next_id = 1
        self.sending = False
        self.reading = False
        self.connected = False
        self.library_stats: dict | None = None

        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        # top: title + device
        top = QFrame(objectName="top")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(28, 22, 28, 12)
        title = QLabel("zune manager", objectName="h1")
        tl.addWidget(title)
        tl.addStretch(1)
        dev = QVBoxLayout()
        dev.setSpacing(2)
        self.device_label = QLabel(objectName="h2")
        self.device_label.setAlignment(Qt.AlignRight)
        self.device_sub = QLabel(objectName="faint")
        self.device_sub.setAlignment(Qt.AlignRight)
        dev.addWidget(self.device_label)
        dev.addWidget(self.device_sub)
        tl.addLayout(dev)
        self.read_btn = QPushButton("Read library")
        self.read_btn.setToolTip("Count the songs, albums and artists on the Zune (read-only)")
        self.read_btn.clicked.connect(self.read_library)
        tl.addSpacing(12)
        tl.addWidget(self.read_btn)
        main.addWidget(top)

        # middle: queue + log
        self.split = QSplitter(Qt.Vertical)
        main.addWidget(self.split, 1)
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(28, 8, 28, 8)
        head = QHBoxLayout()
        self.queue_title = QLabel("albums", objectName="h2")
        head.addWidget(self.queue_title)
        head.addStretch(1)
        self.clear_btn = QPushButton("Clear sent", objectName="link")
        self.clear_btn.clicked.connect(self.clear_done)
        head.addWidget(self.clear_btn)
        self.add_btn = QPushButton("Add albums…")
        self.add_btn.clicked.connect(self.pick_folders)
        head.addWidget(self.add_btn)
        ml.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        inner = QWidget(objectName="listInner")
        self.scroll.viewport().setStyleSheet("background: transparent;")
        self.list_lay = QVBoxLayout(inner)
        self.list_lay.setContentsMargins(0, 6, 8, 6)
        self.list_lay.setSpacing(12)
        self.drop = DropArea(self)
        self.list_lay.addWidget(self.drop)
        self.list_lay.addStretch(1)
        self.scroll.setWidget(inner)
        ml.addWidget(self.scroll, 1)
        self.split.addWidget(mid)
        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setMaximumBlockCount(5000)
        self.split.addWidget(self.log_view)
        self.split.setSizes([600, 0])

        # bottom bar
        bar = QFrame(objectName="bar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(28, 12, 28, 12)
        self.online_box = QCheckBox("Look up on MusicBrainz")
        self.online_box.setChecked(self.settings.value("online", True, type=bool))
        self.online_box.toggled.connect(lambda v: self.settings.setValue("online", v))
        self.online_box.setToolTip("Find the correct titles, year and cover online for new albums")
        bl.addWidget(self.online_box)
        self.prepare_box = QCheckBox("Prepare only")
        self.prepare_box.setToolTip("Convert and tag into a folder without sending anything to the Zune")
        self.prepare_box.toggled.connect(lambda _v: self.update_actions())
        bl.addWidget(self.prepare_box)
        self.log_btn = QPushButton("Show log", objectName="link")
        self.log_btn.clicked.connect(self.toggle_log)
        bl.addWidget(self.log_btn)
        bl.addStretch(1)
        self.summary = QLabel(objectName="dim")
        bl.addWidget(self.summary)
        bl.addSpacing(12)
        self.send_btn = QPushButton("Send to Zune", objectName="primary")
        self.send_btn.clicked.connect(self.send_all)
        bl.addWidget(self.send_btn)
        main.addWidget(bar)

        quit_act = QAction("Quit", self, shortcut=QKeySequence.Quit, triggered=self.close)
        open_act = QAction("Add albums", self, shortcut=QKeySequence.Open, triggered=self.pick_folders)
        self.addActions([quit_act, open_act])

        # worker
        self.thread = QThread()
        self.worker = Worker()
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.log.connect(self.append_log)
        self.worker.analyzed.connect(self._on_analyzed)
        self.worker.progress.connect(self._on_progress)
        self.worker.sent.connect(self._on_sent)
        self.worker.library.connect(self._on_library)
        self.worker.idle.connect(self._on_idle)
        self.thread.start()

        self.poll = QTimer(self, interval=2000, timeout=self.poll_device)
        self.poll.start()
        self.poll_device()
        self.update_actions()

    # -- device --
    def poll_device(self):
        was = self.connected
        self.connected = z.zune_usb_node() is not None
        if self.connected:
            name = (self.library_stats or {}).get("name", "Zune HD")
            self.device_label.setText(f"<span style='color:{OK}'>●</span> {name}")
            if self.library_stats:
                s = self.library_stats
                self.device_sub.setText(f"{s.get('tracks', '?')} songs · {s.get('albums', '?')} albums · "
                                        f"{s.get('artists', '?')} artists")
            else:
                self.device_sub.setText("connected · unlock its screen before sending")
        else:
            self.device_label.setText("<span style='color:#5d5866'>○</span> no Zune")
            self.device_sub.setText("plug in your Zune HD with its USB cable")
            if was:
                self.library_stats = None
        if was != self.connected:
            self.update_actions()

    def read_library(self):
        self.reading = True
        self.read_btn.setText("Reading…")
        self.update_actions()
        self.worker.jobs.put(("read_library", ()))

    def _on_library(self, stats, error):
        self.reading = False
        self.read_btn.setText("Read library")
        if stats:
            self.library_stats = stats
        else:
            QMessageBox.information(self, "Read library", error)
        self.poll_device()
        self.update_actions()

    # -- adding albums --
    def pick_folders(self):
        start = self.settings.value("last_dir", os.path.expanduser("~/Music"))
        dlg = QFileDialog(self, "Choose album folders", start)
        dlg.setFileMode(QFileDialog.Directory)
        dlg.setOption(QFileDialog.DontUseNativeDialog, True)
        dlg.setOption(QFileDialog.ShowDirsOnly, True)
        for view in dlg.findChildren(QAbstractItemView):   # allow picking several folders at once
            view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        if dlg.exec():
            self.add_folders(dlg.selectedFiles())

    def add_folders(self, paths: list[str]):
        added = 0
        for p in paths:
            p = os.path.abspath(p)
            if not os.path.isdir(p):
                continue
            # A folder of album folders: add each album inside (only the ones with music).
            has_audio_here = any(os.path.splitext(f)[1].lower() in z.AUDIO_EXT for f in os.listdir(p))
            if has_audio_here:
                targets = [p]
            else:
                subs = [os.path.join(p, d) for d in sorted(os.listdir(p)) if os.path.isdir(os.path.join(p, d))]
                targets = [d for d in subs if _has_audio(d)] or [p]
            for t in targets:
                if any(c.folder == t for c in self.cards):
                    continue
                card = AlbumCard(self._next_id, t, self)
                self._next_id += 1
                self.cards.append(card)
                self.list_lay.insertWidget(self.list_lay.count() - 2, card)
                self.analyze(card)
                added += 1
            self.settings.setValue("last_dir", os.path.dirname(p))
        self.update_actions()
        return added

    def analyze(self, card: AlbumCard, artist=None, album=None):
        card._set_state("analyzing", "Looking up…")
        card.bar.setRange(0, 0)
        self.worker.jobs.put(("analyze", (card.cid, card.folder, artist, album, self.online_box.isChecked())))

    def remove_card(self, card: AlbumCard):
        if card in self.cards:
            self.cards.remove(card)
            card.setParent(None)
            card.deleteLater()
        self.update_actions()

    def clear_done(self):
        for c in [c for c in self.cards if c.state == "done"]:
            self.remove_card(c)

    def _card(self, cid) -> AlbumCard | None:
        return next((c for c in self.cards if c.cid == cid), None)

    def _on_analyzed(self, cid, plan, error):
        c = self._card(cid)
        if c:
            c.show_plan(plan, error)

    def _on_progress(self, cid, phase, done, total):
        c = self._card(cid)
        if c:
            c.show_progress(phase, done, total)

    # -- sending --
    def send_all(self):
        cards = [c for c in self.cards if c.sendable()]
        if not cards:
            return
        prepare = self.prepare_box.isChecked()
        if not prepare and not self.connected:
            QMessageBox.information(self, "No Zune", "Plug in your Zune HD and unlock its screen, then try again.")
            return
        self.sending = True
        for c in cards:
            c.mark_queued()
            self.worker.jobs.put(("send", (c.cid, c.plan, c.replace_box.isChecked(), prepare)))
        self.update_actions()

    def _on_sent(self, cid, ok, msg):
        c = self._card(cid)
        if c:
            c.show_sent(ok, msg)
            if not ok:
                self.split.setSizes([500, 200])
                self.log_btn.setText("Hide log")

    def _on_idle(self):
        if self.sending:
            self.sending = False
            if not self.prepare_box.isChecked():
                self.library_stats = None     # counts changed
            self.update_actions()

    # -- misc --
    def append_log(self, msg: str):
        self.log_view.appendPlainText(msg)

    def toggle_log(self):
        open_ = self.split.sizes()[1] > 0
        self.split.setSizes([600, 0] if open_ else [480, 220])
        self.log_btn.setText("Show log" if open_ else "Hide log")

    def update_actions(self):
        if not hasattr(self, "send_btn"):
            return
        ready = [c for c in self.cards if c.sendable()]
        busy = any(c.state in ("busy", "queued", "analyzing") for c in self.cards)
        self.drop.setVisible(not self.cards)
        n = len(ready)
        prepare = self.prepare_box.isChecked()
        verb = "Prepare" if prepare else "Send"
        self.send_btn.setText(f"{verb} {n} album{'s' if n != 1 else ''}" + ("" if prepare else " to Zune")
                              if n else (f"{verb} to Zune" if not prepare else "Prepare"))
        self.send_btn.setEnabled(bool(n) and not self.sending and not self.reading
                                 and (prepare or self.connected))
        tracks = sum(len(c.plan.tracks) for c in ready if c.plan)
        if self.sending:
            self.summary.setText("Working… keep the Zune connected")
        elif n:
            self.summary.setText(f"{tracks} songs ready" + ("" if prepare or self.connected else " · plug in your Zune"))
        else:
            self.summary.setText("")
        self.read_btn.setEnabled(self.connected and not self.sending and not self.reading and not busy)
        self.clear_btn.setVisible(any(c.state == "done" for c in self.cards))
        total = len(self.cards)
        self.queue_title.setText("albums" + (f"  ·  {total}" if total else ""))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.drop.setProperty("hover", True)
            self.drop.style().polish(self.drop)

    def dragLeaveEvent(self, e):
        self.drop.setProperty("hover", False)
        self.drop.style().polish(self.drop)

    def dropEvent(self, e):
        self.dragLeaveEvent(e)
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        # a dropped file means "the album it's in"
        paths = [p if os.path.isdir(p) else os.path.dirname(p) for p in paths]
        if self.add_folders(paths) == 0:
            self.statusBar().showMessage("Nothing new to add — those albums are already in the list", 4000)

    def closeEvent(self, e):
        if self.sending:
            r = QMessageBox.question(self, "Still sending",
                                     "Albums are still being sent to your Zune. Quitting now can leave an album half "
                                     "uploaded. Quit anyway?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                e.ignore()
                return
        self.worker.jobs.put(None)
        self.thread.quit()
        self.thread.wait(2000)
        e.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("zune manager")
    app.setDesktopFileName(APP_ID)      # GNOME matches the launcher icon
    icon = os.path.join(HERE, "assets", APP_ID + ".svg")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    app.setStyleSheet(STYLE)
    w = MainWindow()
    w.show()
    w.add_folders([p for p in sys.argv[1:] if os.path.isdir(p)])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
