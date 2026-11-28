"""YouTube Video Downloader – Windows-friendly YouTube video and playlist manager.

Run with Python 3.12+ after: pip install -r requirements.txt
FFmpeg and FFprobe must be installed and available on PATH.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import sys
import re
import threading

from PySide6.QtCore import Qt, QSettings, QThread, QUrl, Signal, QSize, QEvent, QPointF, QRectF, QTimer
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap, QColor, QPainter, QPen
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QDialog, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar,
    QPushButton, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
    QMenu, QHeaderView, QStyledItemDelegate, QStyle,
)

from preview import VideoPreviewDialog
from subtitles import LANGUAGES, ENGINES, save_sidecar

from core import (
    DownloadJob, QUALITIES, VideoEntry, clip_range, format_duration,
    format_selector, normalize_videos, percent_from_hook, valid_youtube_url, is_checked_state,
    format_progress_text, normalize_input_url, is_playlist_input, BROWSER_OPTIONS, browser_cookie_options, strip_terminal_codes,
)


class CancelledDownload(Exception):
    pass


class MetadataLogger:
    """Capture yt-dlp's real error instead of silently reporting an empty list."""

    def __init__(self):
        self.errors: list[str] = []

    def debug(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        clean = strip_terminal_codes(msg)
        if clean and len(self.errors) < 5:
            self.errors.append(clean)


class MetaWorker(QThread):
    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, url: str, parent=None, *, browser: str = "Kapalı"):
        super().__init__(parent)
        self.url = url
        self.browser = browser

    def run(self) -> None:
        logger = MetadataLogger()
        url = normalize_input_url(self.url)
        is_playlist = is_playlist_input(url)
        try:
            import yt_dlp
            with yt_dlp.YoutubeDL({
                "extract_flat": "in_playlist",
                "skip_download": True,
                "quiet": True,
                "no_warnings": False,
                # A single video's error must be raised instead of silently
                # turning into `None`. For playlists, skip unavailable items.
                "ignoreerrors": is_playlist,
                "noplaylist": not is_playlist,
                "socket_timeout": 20,
                "retries": 3,
                "logger": logger,
                **browser_cookie_options(self.browser),
            }) as ydl:
                info = ydl.extract_info(url, download=False)
            videos = normalize_videos(info or {})
            if not videos:
                if logger.errors:
                    raise RuntimeError("YouTube erişim hatası: " + logger.errors[-1])
                raise RuntimeError(
                    "Bu bağlantıdan video bilgisi alınamadı. "
                    "Video özel, silinmiş, yayın henüz işlenmemiş veya erişime kapalı olabilir."
                )
            self.loaded.emit(videos)
        except Exception as exc:
            detail = strip_terminal_codes(exc)
            if logger.errors and (not detail or "Bu bağlantıdan video bilgisi" in detail):
                detail = logger.errors[-1]
            self.failed.emit(detail or "Bilinmeyen YouTube erişim hatası")


class DownloadWorker(QThread):
    item_started = Signal(int, str)
    progress = Signal(int, str)
    item_progress = Signal(int, int, str)
    item_finished = Signal(int, bool, str)
    completed = Signal(int, int, bool)
    log = Signal(str)

    def __init__(self, jobs: list[DownloadJob], quality: str, folder: Path, parent=None,
                 subtitle_lang: str = "", subtitle_engine: str = ENGINES[0], browser: str = "Kapalı"):
        super().__init__(parent)
        self.jobs = jobs
        self.quality = quality
        self.folder = folder
        self.subtitle_lang = subtitle_lang
        self.subtitle_engine = subtitle_engine
        self.browser = browser
        self.cancel_event = threading.Event()
        self.subtitle_successes = 0
        self.subtitle_errors = 0

    def stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        import yt_dlp
        from yt_dlp.utils import download_range_func

        successful = failed = 0
        total_jobs = len(self.jobs)
        for job_number, job in enumerate(self.jobs):
            if self.cancel_event.is_set():
                break
            video = job.video
            self.item_started.emit(job_number, video.title)
            self.log.emit(f"[{job_number + 1}/{total_jobs}] {video.title}")
            clip_suffix = ""
            if job.start is not None and job.end is not None:
                clip_suffix = f" [kesit {int(job.start)}-{int(job.end)}]"

            def progress_hook(d: dict, index=job_number) -> None:
                if self.cancel_event.is_set():
                    raise CancelledDownload("Kullanıcı durdurdu")
                if d.get("status") == "downloading":
                    this_video = percent_from_hook(d)
                    total_pct = int((index + this_video / 100) / total_jobs * 100)
                    # _speed_str can contain ANSI escape codes intended for a
                    # console, which appear as broken text inside a Qt label.
                    # Use structured numeric fields instead.
                    label = format_progress_text(index, total_jobs, this_video, d)
                    self.progress.emit(total_pct, label)
                    self.item_progress.emit(index, this_video, "İndiriliyor")
                elif d.get("status") == "finished":
                    self.progress.emit(int((index + 0.95) / total_jobs * 100), "İndirildi; dosya işleniyor…")
                    self.item_progress.emit(index, 95, "İşleniyor")

            options = {
                "format": format_selector(self.quality),
                # yt-dlp ignores paths["home"] when outtmpl is absolute.
                # Keep the filename template relative; paths sets the folder.
                "outtmpl": "%(title).150B [%(id)s]" + clip_suffix + ".%(ext)s",
                "paths": {"home": str(self.folder.resolve())},
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "ignoreerrors": False,
                "merge_output_format": "mp4/mkv",
                "windowsfilenames": True,
                "overwrites": False,
                "continuedl": True,
                "retries": 5,
                "fragment_retries": 5,
                "socket_timeout": 25,
                "progress_hooks": [progress_hook],
                "logger": DownloadLogger(self.log.emit),
                **browser_cookie_options(self.browser),
            }
            if self.quality == "Sadece ses (MP3)":
                options["postprocessors"] = [{
                    "key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192",
                }]
            if job.start is not None and job.end is not None:
                options["download_ranges"] = download_range_func(None, [(job.start, job.end)])
                options["force_keyframes_at_cuts"] = True

            try:
                with yt_dlp.YoutubeDL(options) as ydl:
                    ydl.download([video.url])
                subtitle_failed_this_job = False
                if self.subtitle_lang and not self.cancel_event.is_set():
                    self.log.emit(f"Altyazı hazırlanıyor: {video.title}")
                    try:
                        saved = save_sidecar(
                            self.folder, video.video_id, video.url, self.subtitle_lang,
                            self.subtitle_engine, clip_start=job.start, clip_end=job.end,
                            clip_suffix=clip_suffix, browser=self.browser,
                        )
                        self.subtitle_successes += 1
                        self.log.emit(f"Altyazı kaydedildi: {saved.name}")
                    except Exception as sub_exc:
                        # A missing caption/model should never erase an already downloaded video.
                        self.subtitle_errors += 1
                        subtitle_failed_this_job = True
                        self.log.emit(f"Altyazı uyarısı ({video.title}): {sub_exc}")
                successful += 1
                self.item_finished.emit(job_number, True,
                                        "Video indi • Altyazı hatası" if subtitle_failed_this_job
                                        else "Tamamlandı")
                self.progress.emit(int((job_number + 1) / total_jobs * 100), f"{job_number + 1}/{total_jobs} tamamlandı")
            except CancelledDownload:
                self.item_finished.emit(job_number, False, "Durduruldu")
                break
            except Exception as exc:
                if self.cancel_event.is_set():
                    self.item_finished.emit(job_number, False, "Durduruldu")
                    break
                failed += 1
                message = strip_terminal_codes(exc) or type(exc).__name__
                self.log.emit(f"HATA: {message}")
                self.item_finished.emit(job_number, False, "Hata")
        self.completed.emit(successful, failed, self.cancel_event.is_set())


class DownloadLogger:
    """Keep yt-dlp debug noise out of the user-facing log."""

    def __init__(self, writer):
        self.writer = writer

    def debug(self, msg):
        return None

    def warning(self, msg):
        self.writer("Uyarı: " + strip_terminal_codes(msg))

    def error(self, msg):
        self.writer("Hata: " + strip_terminal_codes(msg))


STYLE = """
QMainWindow, QWidget#root { background-color: #10131B; color: #EBF1FF; }
QWidget { font-family: 'Segoe UI'; font-size: 12px; color: #E3EBFC; }
QLabel#mainTitle { font-size: 26px; font-weight: 750; color: #FFFFFF; }
QLabel#subtitle { color: #96A4BC; font-size: 12px; }
QLabel#smallText { color: #96A4BC; }
QFrame#panel { background-color: #181E2A; border-radius: 14px; }
QLineEdit, QTextEdit, QTableWidget {
    background-color: #111723; border: 1px solid #303B51;
    border-radius: 8px; padding: 7px; selection-background-color: #2E5C9C;
}
QLineEdit:focus { border: 1px solid #5EA6FF; }
/* This is a standard pushbutton with a QMenu, not a QComboBox.
   It avoids Windows/Qt pop-up item clipping and high-contrast errors. */
QPushButton#qualityChoice {
    background-color: #111723; color: #E3EBFC;
    border: 1px solid #303B51; border-radius: 8px;
    padding: 8px 12px; text-align: left; font-weight: 400;
}
QPushButton#qualityChoice:hover { border: 1px solid #5EA6FF; }

QPushButton { border: 1px solid #38465D; border-radius: 8px;
    background: #232D41; padding: 9px 14px; font-weight: 550; }
QPushButton:hover { background: #31415D; }
QPushButton:disabled { color: #748196; background: #202734; }
QPushButton#primary { background: #348BFA; color: white; border: 0; font-weight: 700; }
QPushButton#primary:hover { background: #57A0FF; }
QPushButton#start { background: #20A979; color: white; border: 0; font-weight: 700; }
QPushButton#start:hover { background: #28BD8A; }
QPushButton#stop { background: #6C3440; border: 1px solid #A75164; }
QTableWidget { gridline-color: #283143; padding: 0px; alternate-background-color: #192132;
    selection-background-color: #294A70; selection-color: #FFFFFF; }
QTableWidget::item { padding: 5px; }
QHeaderView::section { background: #242E40; color: #C5D4EE; border: 0;
    border-bottom: 1px solid #3A4860; padding: 11px; font-weight: 650; }
QProgressBar { border: 1px solid #37445B; border-radius: 7px; height: 16px;
    background: #202B3B; text-align: center; }
QProgressBar::chunk { background: #319BE8; border-radius: 5px; }
QProgressBar#itemProgress { background-color: #192335; border: 1px solid #405372;
    border-radius: 6px; min-height: 23px; color: #F5F8FF; text-align: center; }
QProgressBar#itemProgress::chunk { background-color: #286FA9; border-radius: 5px; }

/* Windows can otherwise render a native white QMessageBox on top of our
   light text palette. Style the entire dialog, including both text labels. */
QMessageBox { background-color: #192335; color: #F4F7FF; }
QMessageBox QLabel { background: transparent; color: #F4F7FF;
    font-size: 13px; min-width: 320px; }
QMessageBox QPushButton { background: #283851; color: #F4F7FF;
    border: 1px solid #607391; border-radius: 7px;
    min-width: 82px; padding: 8px 14px; }
QMessageBox QPushButton:hover { background: #355379; color: #FFFFFF; }
QMessageBox QPushButton:default { background: #348BFA; color: #FFFFFF; }
"""

# Set locally as well: native Windows palette can otherwise override the
# application stylesheet for a QMessageBox created during closeEvent.
DIALOG_STYLE = """
QMessageBox { background-color: #192335; color: #F4F7FF; }
QLabel, QLabel#qt_msgbox_label, QLabel#qt_msgbox_informativelabel {
    color: #F4F7FF; background-color: transparent;
    font-size: 13px; min-width: 360px;
}
QPushButton { background-color: #283851; color: #F4F7FF;
    border: 1px solid #607391; border-radius: 7px;
    min-width: 82px; padding: 8px 14px;
}
QPushButton:hover { background-color: #355379; color: #FFFFFF; }
QPushButton:default { background-color: #348BFA; color: #FFFFFF; }
"""


class QualityMenuButton(QPushButton):
    """Quality picker with a QMenu; avoids Windows combo popup clipping."""

    currentTextChanged = Signal(str)

    def __init__(self, options, parent=None):
        super().__init__(parent)
        self.setObjectName("qualityChoice")
        self._options = list(options)
        self._index = -1
        self._actions = []
        self.setMinimumWidth(160)
        self.setMinimumHeight(34)
        self.setToolTip("Kalite veya ses biçimini seç")

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background-color: #182233; color: #E3EBFC;
                    border: 1px solid #40516C; padding: 5px; }
            QMenu::item { color: #E3EBFC; background: transparent;
                          padding: 9px 28px 9px 16px; }
            QMenu::item:selected { color: #FFFFFF; background: #315C9D; }
            QMenu::item:checked { color: #FFFFFF; font-weight: bold; }
        """)
        for i, option in enumerate(self._options):
            action = menu.addAction(option)
            action.setCheckable(True)
            action.triggered.connect(lambda checked=False, index=i: self.setCurrentIndex(index))
            self._actions.append(action)
        self.setMenu(menu)
        if self._options:
            self.setCurrentIndex(0)

    def currentText(self):
        if 0 <= self._index < len(self._options):
            return self._options[self._index]
        return ""

    def findText(self, text):
        try:
            return self._options.index(text)
        except ValueError:
            return -1

    def setCurrentIndex(self, index):
        if not 0 <= index < len(self._options):
            return
        changed = self._index != index
        self._index = index
        self.setText(self._options[index] + "  ▾")
        for i, action in enumerate(self._actions):
            action.setChecked(i == index)
        if changed:
            self.currentTextChanged.emit(self._options[index])


class VisibleCheckboxDelegate(QStyledItemDelegate):
    """Paint an accessible high-contrast checkmark instead of the tiny Windows indicator.

    Drawing it ourselves keeps the checkbox readable on both the dark and the
    selected-blue rows. The underlying table item still owns its Qt.CheckStateRole.
    """

    def paint(self, painter, option, index):
        # Paint the entire cell: delegating to Qt's native painter would render
        # a second, barely visible Windows checkbox underneath our custom one.
        selected = bool(option.state & QStyle.State_Selected)
        background = "#294A70" if selected else ("#192132" if index.row() % 2 else "#111723")
        painter.fillRect(option.rect, QColor(background))

        checked = is_checked_state(index.data(Qt.CheckStateRole))
        hovering = bool(option.state & QStyle.State_MouseOver)
        enabled = bool(index.flags() & Qt.ItemIsEnabled)
        size = 20
        square = QRectF(
            option.rect.center().x() - size / 2,
            option.rect.center().y() - size / 2,
            size,
            size,
        )

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if checked:
            fill, border = "#348BFA", "#B7DEFF"
        elif selected or hovering:
            fill, border = "#1A3556", "#B6D5FA"
        else:
            fill, border = "#1D2C42", "#94AECF"
        if not enabled:
            fill, border = "#29303D", "#68798C"
        painter.setBrush(QColor(fill))
        painter.setPen(QPen(QColor(border), 2))
        painter.drawRoundedRect(square, 4, 4)
        if checked:
            painter.setPen(QPen(QColor("#FFFFFF"), 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawLine(QPointF(square.left() + 4.5, square.top() + 10),
                             QPointF(square.left() + 8.5, square.top() + 14))
            painter.drawLine(QPointF(square.left() + 8.5, square.top() + 14),
                             QPointF(square.left() + 16, square.top() + 6))
        painter.restore()

    def editorEvent(self, event, model, option, index):
        # Keep the table and its scrollbar enabled during downloads, but
        # consume checkbox input so the active download queue is immutable.
        if getattr(self.parent(), "_download_active", False):
            return True
        if not (index.flags() & Qt.ItemIsEnabled and index.flags() & Qt.ItemIsUserCheckable):
            return False
        if event.type() == QEvent.MouseButtonDblClick:
            return True
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            return True
        if event.type() == QEvent.MouseButtonRelease:
            if event.button() != Qt.LeftButton or not option.rect.contains(event.position().toPoint()):
                return False
            checked = is_checked_state(index.data(Qt.CheckStateRole))
            return bool(model.setData(index, Qt.Unchecked if checked else Qt.Checked, Qt.CheckStateRole))
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Space, Qt.Key_Select):
            checked = is_checked_state(index.data(Qt.CheckStateRole))
            return bool(model.setData(index, Qt.Unchecked if checked else Qt.Checked, Qt.CheckStateRole))
        return False


def selection_range_rows(anchor: int, target: int, row_count: int) -> range:
    """Return both endpoints and every intermediate playlist row, in either direction."""
    if not (0 <= anchor < row_count and 0 <= target < row_count):
        return range(0)
    return range(min(anchor, target), max(anchor, target) + 1)


class VideoSelectionTable(QTableWidget):
    """Normal click toggles a row; Shift+click always checks an inclusive range.

    We intentionally don't use QTableWidget's visual row highlight as the
    download selection. Only the checkbox's Qt.CheckStateRole controls it.
    """

    rangeRequested = Signal(int, int, bool)
    rowCheckRequested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._range_anchor = None
        self._ignore_shift_release = False
        self._pending_text_row = None
        self._download_active = False

    def setDownloadActive(self, active: bool):
        """Freeze selection/editing, never the table/scrollbars themselves."""
        self._download_active = bool(active)
        if active:
            self.resetRangeAnchor()
        # Time-range cells are real QLineEdit widgets, so lock them
        # individually while leaving their parent scroll area enabled.
        for row in range(self.rowCount()):
            for column in (3, 4):
                editor = self.cellWidget(row, column)
                if isinstance(editor, QLineEdit):
                    editor.setReadOnly(self._download_active)

    def resetRangeAnchor(self):
        self._range_anchor = None
        self._ignore_shift_release = False
        self._pending_text_row = None

    def mousePressEvent(self, event):
        if self._download_active and event.button() == Qt.LeftButton:
            event.accept()
            return
        self._pending_text_row = None
        if event.button() == Qt.LeftButton:
            clicked = self.indexAt(event.position().toPoint())
            if clicked.isValid() and clicked.column() in (0, 1, 2, 5):
                row = clicked.row()
                if event.modifiers() & Qt.ShiftModifier and self._range_anchor is not None:
                    # Range selection never inherits the anchor's toggle-off
                    # state. Shift+click is always an inclusive CHECK action.
                    self.rangeRequested.emit(self._range_anchor, row, True)
                    self.setCurrentCell(row, clicked.column())
                    self._ignore_shift_release = True
                    event.accept()
                    return
                self._range_anchor = row
                if clicked.column() != 0:
                    self._pending_text_row = row
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._download_active and event.button() == Qt.LeftButton:
            event.accept()
            return
        if self._ignore_shift_release:
            self._ignore_shift_release = False
            event.accept()
            return
        if self._pending_text_row is not None and event.button() == Qt.LeftButton:
            clicked = self.indexAt(event.position().toPoint())
            if (clicked.isValid() and clicked.row() == self._pending_text_row
                    and clicked.column() in (1, 2, 5)):
                self.rowCheckRequested.emit(clicked.row())
        self._pending_text_row = None
        super().mouseReleaseEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("YouTube Video Downloader 2.7 — Bağlamsal AI Altyazı")
        self.resize(1250, 850)
        self.setMinimumSize(950, 650)
        self.settings = QSettings("VideoDock", "VideoDock")
        self.videos: list[VideoEntry] = []
        self.active_jobs: list[DownloadJob] = []
        self.active_job_rows: list[int] = []
        self.meta_worker: MetaWorker | None = None
        self.download_worker: DownloadWorker | None = None
        self._close_requested = False
        self.thumb_generation = 0
        self.network = QNetworkAccessManager(self)
        self._build_ui()
        self._restore_settings()
        self._update_selected()

    def _build_ui(self) -> None:
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(25, 22, 25, 20)
        layout.setSpacing(14)

        top = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("YouTube Video Downloader", objectName="mainTitle")
        subtitle = QLabel("Videolar • Playlist • Kesit • Yapay zekâ altyazı çevirisi", objectName="subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        top.addLayout(titles)
        top.addStretch()
        self.ffmpeg_state = QLabel("FFmpeg kontrol ediliyor…", objectName="smallText")
        top.addWidget(self.ffmpeg_state)
        layout.addLayout(top)

        url_panel = QFrame(objectName="panel")
        url_row = QHBoxLayout(url_panel)
        url_row.setContentsMargins(16, 15, 16, 15)
        self.url_field = QLineEdit()
        self.url_field.setPlaceholderText("YouTube video veya oynatma listesi bağlantısını yapıştır…")
        self.url_field.returnPressed.connect(self.load_url)
        self.load_button = QPushButton("Listeyi Getir", objectName="primary")
        self.load_button.clicked.connect(self.load_url)
        url_row.addWidget(self.url_field, 1)
        url_row.addWidget(self.load_button)
        layout.addWidget(url_panel)

        list_header = QHBoxLayout()
        list_header.addWidget(QLabel("Videolar"))
        self.count_label = QLabel("Henüz liste yüklenmedi", objectName="smallText")
        list_header.addWidget(self.count_label)
        list_header.addStretch()
        self.preview_button = QPushButton("▶ Önizle / Kesit Seç")
        self.preview_button.setToolTip("Bir videonun satırını seç ve burada önizleme penceresini aç")
        self.preview_button.clicked.connect(self._preview_current_video)
        list_header.addWidget(self.preview_button)
        self.all_button = QPushButton("Tümünü Seç")
        self.none_button = QPushButton("Seçimi Kaldır")
        self.all_button.clicked.connect(lambda: self._select_all(True))
        self.none_button.clicked.connect(lambda: self._select_all(False))
        list_header.addWidget(self.all_button)
        list_header.addWidget(self.none_button)
        layout.addLayout(list_header)

        selection_hint = QLabel(
            "Satıra tıkla: seç/kaldır  •  Shift + tıkla: aralık seç  •  Çift tıkla: önizle / kesit seç",
            objectName="smallText",
        )
        layout.addWidget(selection_hint)

        self.table = VideoSelectionTable()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(["Seç", "Video / önizleme (çift tıkla)", "Süre", "Başlangıç", "Bitiş", "İndirme durumu"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setItemDelegateForColumn(0, VisibleCheckboxDelegate(self.table))
        self.table.rangeRequested.connect(self._select_range)
        self.table.rowCheckRequested.connect(self._check_row)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setIconSize(QSize(105, 62))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for column, width in ((0, 65), (2, 92), (3, 112), (4, 112), (5, 175)):
            header.setSectionResizeMode(column, QHeaderView.Fixed)
            self.table.setColumnWidth(column, width)
        self.table.itemChanged.connect(self._table_item_changed)
        self.table.cellDoubleClicked.connect(self._preview_video)
        layout.addWidget(self.table, 1)

        settings_panel = QFrame(objectName="panel")
        options = QGridLayout(settings_panel)
        options.setContentsMargins(16, 14, 16, 14)
        options.setHorizontalSpacing(12)
        options.setVerticalSpacing(11)
        options.addWidget(QLabel("Kalite / biçim"), 0, 0)
        self.quality_combo = QualityMenuButton(QUALITIES)
        options.addWidget(self.quality_combo, 0, 1)
        options.addWidget(QLabel("Kayıt klasörü"), 0, 2)
        self.folder_field = QLineEdit()
        options.addWidget(self.folder_field, 0, 3)
        browse_btn = QPushButton("Gözat…")
        browse_btn.clicked.connect(self._browse_folder)
        options.addWidget(browse_btn, 0, 4)
        self.open_folder_btn = QPushButton("Klasörü Aç")
        self.open_folder_btn.clicked.connect(self._open_folder)
        options.addWidget(self.open_folder_btn, 0, 5)
        options.setColumnStretch(3, 1)
        options.addWidget(QLabel("AI altyazı dili"), 1, 0)
        self.subtitle_combo = QualityMenuButton(list(LANGUAGES))
        self.subtitle_combo.setToolTip("İndirilecek videonun İngilizce altyazısını seçilen dile çevirir ve SRT kaydeder.")
        options.addWidget(self.subtitle_combo, 1, 1)
        options.addWidget(QLabel("Çeviri yöntemi"), 1, 2)
        self.subtitle_engine_combo = QualityMenuButton(ENGINES)
        self.subtitle_engine_combo.setMinimumWidth(295)
        self.subtitle_engine_combo.setToolTip("Ollama: genel konuşma ve teknik içerikte bağlamı anlayan yerel çeviri. Qwen3 modeli ayrıca kurulur.")
        options.addWidget(self.subtitle_engine_combo, 1, 3)
        options.addWidget(QLabel("YouTube oturumu"), 2, 0)
        self.browser_combo = QualityMenuButton(BROWSER_OPTIONS)
        self.browser_combo.setToolTip(
            "İsteğe bağlı: kendi bilgisayarındaki giriş yaptığın tarayıcıdan oturum bilgisi kullanır. "
            "Oturum çerezlerini dosyaya kaydetmez. Tarayıcıyı kapatman gerekebilir."
        )
        options.addWidget(self.browser_combo, 2, 1)
        browser_hint = QLabel(
            "'Bot olmadığını doğrula' uyarısında giriş yaptığın tarayıcıyı seç. "
            "Yalnız kendi hesabında ve izinli videolarda kullan; kesin çözüm değildir.",
            objectName="smallText",
        )
        browser_hint.setWordWrap(True)
        options.addWidget(browser_hint, 2, 2, 1, 4)
        hint = QLabel("Kesit için başlangıç/bitiş yaz veya Önizle'yi aç. AI altyazı için İngilizce kaynak gerekir. Bağlamı anlayan çeviri için Ollama yerel AI seçeneğini kullan.", objectName="smallText")
        hint.setWordWrap(True)
        options.addWidget(hint, 3, 0, 1, 6)
        layout.addWidget(settings_panel)

        actions = QHBoxLayout()
        self.selected_label = QLabel("0 video seçildi", objectName="smallText")
        actions.addWidget(self.selected_label)
        actions.addStretch()
        self.cancel_btn = QPushButton("Durdur", objectName="stop")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_download)
        self.start_btn = QPushButton("Seçilenleri İndir", objectName="start")
        self.start_btn.clicked.connect(self._begin_download)
        actions.addWidget(self.cancel_btn)
        actions.addWidget(self.start_btn)
        layout.addLayout(actions)

        self.progress = QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.progress_label = QLabel("Hazır", objectName="smallText")
        layout.addWidget(self.progress_label)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(100)
        self.log_view.setPlaceholderText("İşlem bilgileri burada görünecek…")
        self.log_view.document().setMaximumBlockCount(300)
        layout.addWidget(self.log_view)
        self._ffmpeg_status()

    def _restore_settings(self):
        default_folder = Path.home() / "Videos" / "VideoDock"
        self.folder_field.setText(str(self.settings.value("folder", str(default_folder))))
        saved_quality = self.settings.value("quality", "1080p")
        index = self.quality_combo.findText(saved_quality)
        if index >= 0:
            self.quality_combo.setCurrentIndex(index)
        self.quality_combo.currentTextChanged.connect(lambda value: self.settings.setValue("quality", value))
        lang_idx = self.subtitle_combo.findText(self.settings.value("subtitle_language", "Kapalı (altyazı yok)"))
        if lang_idx >= 0:
            self.subtitle_combo.setCurrentIndex(lang_idx)
        engine_idx = self.subtitle_engine_combo.findText(self.settings.value("subtitle_engine", ENGINES[0]))
        if engine_idx >= 0:
            self.subtitle_engine_combo.setCurrentIndex(engine_idx)
        self.subtitle_combo.currentTextChanged.connect(lambda value: self.settings.setValue("subtitle_language", value))
        self.subtitle_engine_combo.currentTextChanged.connect(lambda value: self.settings.setValue("subtitle_engine", value))
        browser_idx = self.browser_combo.findText(self.settings.value("browser", "Kapalı"))
        if browser_idx >= 0:
            self.browser_combo.setCurrentIndex(browser_idx)
        self.browser_combo.currentTextChanged.connect(lambda value: self.settings.setValue("browser", value))

    def _ffmpeg_status(self):
        good = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
        deno = bool(shutil.which("deno"))
        ff_text = "FFmpeg ✓" if good else "FFmpeg eksik"
        deno_text = "Deno ✓" if deno else "Deno eksik"
        self.ffmpeg_state.setText(f"● {ff_text}   |   {deno_text}")
        self.ffmpeg_state.setToolTip("YouTube için Deno, indirme/birleştirme/kesme için FFmpeg + FFprobe önerilir.")
        self.ffmpeg_state.setStyleSheet(f"color: {'#51D2A5' if good and deno else '#FFD48D'}")
        return good

    def load_url(self):
        url = self.url_field.text().strip()
        if not valid_youtube_url(url):
            QMessageBox.warning(self, "Bağlantı hatası", "Geçerli bir YouTube video veya oynatma listesi bağlantısı yapıştır.")
            return
        if self.meta_worker and self.meta_worker.isRunning():
            return
        if self.download_worker and self.download_worker.isRunning():
            QMessageBox.information(self, "İndirme sürüyor", "Yeni liste yüklemek için mevcut indirme işleminin bitmesini bekle.")
            return
        self.load_button.setEnabled(False)
        self.load_button.setText("Yükleniyor…")
        self.count_label.setText("Video bilgileri alınıyor…")
        self.log_view.append("YouTube bağlantısı inceleniyor…")
        self.meta_worker = MetaWorker(url, self, browser=self.browser_combo.currentText())
        self.meta_worker.loaded.connect(self._on_loaded)
        self.meta_worker.failed.connect(self._on_load_error)
        self.meta_worker.finished.connect(self._meta_finished)
        self.meta_worker.start()

    def _meta_finished(self):
        if self._close_requested:
            self._close_if_idle()
            return
        self.load_button.setEnabled(True)
        self.load_button.setText("Listeyi Getir")

    def _on_load_error(self, message):
        if self._close_requested:
            return
        self.count_label.setText("Liste okunamadı")
        self.log_view.append("Liste hatası: " + message)
        QMessageBox.warning(self, "Liste yüklenemedi", message + "\n\nGerekirse yt-dlp paketini güncelle (guncelle.bat) ve Deno kurulumunu kontrol et.")

    def _on_loaded(self, videos: list[VideoEntry]):
        if self._close_requested:
            return
        self.thumb_generation += 1
        gen = self.thumb_generation
        self.videos = videos
        self.table.blockSignals(True)
        self.table.resetRangeAnchor()
        self.table.setRowCount(len(videos))
        for row, video in enumerate(videos):
            self.table.setRowHeight(row, 72)
            check = QTableWidgetItem("")
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            # Single videos are immediately ready to download; playlists
            # begin unchecked so users can choose a range without confusion.
            check.setCheckState(Qt.Checked if len(videos) == 1 else Qt.Unchecked)
            self.table.setItem(row, 0, check)

            title = QTableWidgetItem(video.title)
            title.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            title.setToolTip(f"{video.title}\n{video.channel}\n{video.url}\n\nÇift tıklayarak YouTube'da aç")
            title.setData(Qt.UserRole, video.url)
            self.table.setItem(row, 1, title)

            duration = QTableWidgetItem(format_duration(video.duration))
            duration.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(row, 2, duration)

            for column in (3, 4):
                edit = QLineEdit()
                edit.setPlaceholderText("00:00")
                edit.setToolTip("MM:SS veya HH:MM:SS; boşsa tam video")
                self.table.setCellWidget(row, column, edit)

            status = QProgressBar()
            status.setObjectName("itemProgress")
            status.setRange(0, 100)
            status.setValue(0)
            status.setTextVisible(True)
            status.setFormat("Bekliyor")
            status.setToolTip("Bu videonun indirme durumu")
            self.table.setCellWidget(row, 5, status)
        self.table.blockSignals(False)
        self._update_selected()
        self.log_view.append(f"{len(videos)} video listelendi.")
        for row, video in enumerate(videos):
            if video.thumbnail:
                self._request_thumb(video.thumbnail, row, gen)

    def _request_thumb(self, url: str, row: int, generation: int):
        request = QNetworkRequest(QUrl(url))
        reply = self.network.get(request)
        reply.finished.connect(lambda r=reply, row=row, g=generation: self._thumb_arrived(r, row, g))

    def _thumb_arrived(self, reply, row: int, generation: int):
        try:
            if generation != self.thumb_generation or reply.error() or row >= self.table.rowCount():
                return
            img = QPixmap()
            if img.loadFromData(reply.readAll()):
                scaled = img.scaled(105, 59, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                item = self.table.item(row, 1)
                if item:
                    item.setIcon(QIcon(scaled))
        finally:
            reply.deleteLater()

    def _table_item_changed(self, item):
        if item.column() == 0:
            self._update_selected()

    def _update_selected(self):
        count = sum(
            1 for i in range(self.table.rowCount())
            if self.table.item(i, 0) is not None
            and is_checked_state(self.table.item(i, 0).checkState())
        )
        self.selected_label.setText(f"{count} video seçildi")
        self.count_label.setText(f"{len(self.videos)} video listelendi")
        self.start_btn.setEnabled(count > 0 and not (self.download_worker and self.download_worker.isRunning()))

    def _check_row(self, row):
        """Clicking a title/duration/status toggles the checkbox too."""
        if self.table._download_active:
            return
        item = self.table.item(row, 0)
        if item is not None:
            new_state = Qt.Unchecked if is_checked_state(item.checkState()) else Qt.Checked
            item.setCheckState(new_state)

    def _select_range(self, anchor, target, checked):
        """Inclusive Shift selection: 2nd through 8th also checks 3,4,5,6,7."""
        if self.table._download_active:
            return
        self.table.blockSignals(True)
        try:
            for row in selection_range_rows(anchor, target, self.table.rowCount()):
                item = self.table.item(row, 0)
                if item is not None:
                    item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        finally:
            self.table.blockSignals(False)
        self._update_selected()
        self.table.viewport().update()

    def _select_all(self, checked):
        if self.table._download_active:
            return
        self.table.resetRangeAnchor()
        self.table.blockSignals(True)
        try:
            for i in range(self.table.rowCount()):
                item = self.table.item(i, 0)
                if item is not None:
                    item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        finally:
            self.table.blockSignals(False)
        self._update_selected()
        self.table.viewport().update()

    def _preview_current_video(self):
        row = self.table.currentRow()
        if row < 0 and len(self.videos) == 1:
            row = 0
        if row < 0:
            QMessageBox.information(self, "Video seç", "Önizleme için önce listeden bir video satırına tıkla.")
            return
        self._preview_video(row, 1)

    def _preview_video(self, row, column):
        if not 0 <= row < len(self.videos):
            return
        if self.table._download_active:
            QMessageBox.information(self, "İndirme sürüyor", "Kesit değişikliği yapmak için indirme işleminin bitmesini bekle.")
            return
        a_field = self.table.cellWidget(row, 3)
        b_field = self.table.cellWidget(row, 4)
        dialog = VideoPreviewDialog(
            self.videos[row], a_field.text(), b_field.text(), self,
            subtitle_lang=LANGUAGES[self.subtitle_combo.currentText()],
            subtitle_engine=self.subtitle_engine_combo.currentText(),
            download_folder=Path(self.folder_field.text().strip()).expanduser(),
            browser=self.browser_combo.currentText(),
        )
        if dialog.exec() == QDialog.Accepted and dialog.selected_range is not None:
            a, b = dialog.selected_range
            # Leave both blank to download the whole video.
            a_field.setText(format_duration(a) if a is not None else "")
            b_field.setText(format_duration(b) if b is not None else "")
            # Applying a clip does not automatically select an unchecked row.
            # Prevents accidentally changing the queued playlist.

    def _browse_folder(self):
        chosen = QFileDialog.getExistingDirectory(self, "Kayıt klasörünü seç", self.folder_field.text())
        if chosen:
            self.folder_field.setText(chosen)
            self.settings.setValue("folder", chosen)

    def _open_folder(self):
        folder = Path(self.folder_field.text().strip()).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _set_download_interaction(self, active: bool):
        # Disabling QTableWidget disables its scrollbar too, so instead keep
        # it enabled and lock only the edit/select operations.
        self.table.setDownloadActive(active)
        self.all_button.setEnabled(not active)
        self.none_button.setEnabled(not active)
        self.preview_button.setEnabled(not active)

    def _begin_download(self):
        if not self._ffmpeg_status():
            QMessageBox.warning(self, "FFmpeg gerekli", "Kalite birleştirme ve video kesme için FFmpeg + FFprobe kurulu olmalı.\n\nREADME.md dosyasındaki 'FFmpeg' adımını uygula.")
            return
        folder_string = self.folder_field.text().strip()
        if not folder_string:
            QMessageBox.warning(self, "Klasör eksik", "Dosyaların kaydedileceği klasörü seç.")
            return
        jobs: list[DownloadJob] = []
        selected_rows: list[int] = []
        for row, video in enumerate(self.videos):
            if not is_checked_state(self.table.item(row, 0).checkState()):
                continue
            a = self.table.cellWidget(row, 3).text()
            b = self.table.cellWidget(row, 4).text()
            try:
                start, end = clip_range(a, b, video.duration)
            except ValueError as exc:
                QMessageBox.warning(self, "Kesit hatası", f"{video.title}\n\n{exc}")
                self.table.selectRow(row)
                return
            jobs.append(DownloadJob(video, start, end))
            selected_rows.append(row)
        if not jobs:
            QMessageBox.warning(self, "Seçim eksik", "İndirmek için en az bir video seç.")
            return
        folder = Path(folder_string).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "Klasör hatası", str(exc))
            return
        self.settings.setValue("folder", str(folder))
        self.progress.setValue(0)
        self.progress_label.setText("İndirme başlıyor…")
        self.load_button.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.quality_combo.setEnabled(False)
        self.subtitle_combo.setEnabled(False)
        self.subtitle_engine_combo.setEnabled(False)
        self.browser_combo.setEnabled(False)
        self._set_download_interaction(True)
        self.active_jobs = jobs
        self.active_job_rows = selected_rows
        self.download_worker = DownloadWorker(
            jobs, self.quality_combo.currentText(), folder, self,
            subtitle_lang=LANGUAGES[self.subtitle_combo.currentText()],
            subtitle_engine=self.subtitle_engine_combo.currentText(),
            browser=self.browser_combo.currentText(),
        )
        self.download_worker.item_started.connect(self._job_started)
        self.download_worker.progress.connect(self._on_progress)
        self.download_worker.item_progress.connect(self._on_item_progress)
        self.download_worker.item_finished.connect(self._job_finished)
        self.download_worker.log.connect(self.log_view.append)
        self.download_worker.completed.connect(self._on_completed)
        # 'completed' is emitted while run() still executes. Wait for the
        # actual QThread.finished before closing to avoid destroying a live
        # worker ("QThread: Destroyed while thread is still running").
        self.download_worker.finished.connect(self._download_finished)
        self.download_worker.start()

    def _job_started(self, index, title):
        self.progress_label.setText(f"İndiriliyor: {title[:90]}")
        bar = self.table.cellWidget(self.active_job_rows[index], 5)
        if isinstance(bar, QProgressBar):
            bar.setValue(0)
            bar.setFormat("Başlıyor…")

    def _on_progress(self, progress, description):
        self.progress.setValue(progress)
        self.progress_label.setText(description)

    def _on_item_progress(self, index, percent, phase):
        if not 0 <= index < len(self.active_job_rows):
            return
        bar = self.table.cellWidget(self.active_job_rows[index], 5)
        if isinstance(bar, QProgressBar):
            bar.setValue(max(0, min(99, int(percent))))
            bar.setFormat("%p%" if phase == "İndiriliyor" else "İşleniyor…")
            bar.setToolTip(f"{phase}: aktarım ilerlemesi (video/ses akışlarına göre değişebilir)")

    def _job_finished(self, index, ok, status):
        row = self.active_job_rows[index]
        bar = self.table.cellWidget(row, 5)
        if isinstance(bar, QProgressBar):
            bar.setValue(100 if ok else 0)
            bar.setFormat(status)
            bar.setToolTip(status)

    def _cancel_download(self):
        if self.download_worker and self.download_worker.isRunning():
            self.cancel_btn.setEnabled(False)
            self.download_worker.stop()
            self.progress_label.setText("Durdurma talebi gönderildi; mevcut işlem sonlanıyor…")

    def _download_finished(self):
        self._update_selected()
        self._close_if_idle()

    def _on_completed(self, good, bad, stopped):
        msg = f"Video — Başarılı: {good} • Hatalı: {bad}"
        subtitle_bad = getattr(self.download_worker, "subtitle_errors", 0)
        if self.download_worker and self.download_worker.subtitle_lang:
            subtitle_ok = getattr(self.download_worker, "subtitle_successes", 0)
            msg += f" • Altyazı: {subtitle_ok} başarılı / {subtitle_bad} hatalı"
        if stopped:
            msg += " • Kullanıcı durdurdu"
        self.log_view.append(msg)
        if self._close_requested:
            # Never open a second modal 'İşlem sonucu' dialog while the user
            # already confirmed that the window should close.
            return
        self.cancel_btn.setEnabled(False)
        self.load_button.setEnabled(True)
        self.quality_combo.setEnabled(True)
        self.subtitle_combo.setEnabled(True)
        self.subtitle_engine_combo.setEnabled(True)
        self.browser_combo.setEnabled(True)
        self._set_download_interaction(False)
        self._update_selected()
        self.progress_label.setText(msg)
        if bad or stopped or subtitle_bad:
            QMessageBox.information(self, "İşlem sonucu", msg + "\nAyrıntılar alttaki günlükte.")

    def _has_active_workers(self) -> bool:
        return bool(
            (self.meta_worker and self.meta_worker.isRunning())
            or (self.download_worker and self.download_worker.isRunning())
        )

    def _close_if_idle(self):
        # Let both QThreads *finish* naturally before allowing QObject cleanup.
        if self._close_requested and not self._has_active_workers():
            self.close()

    def closeEvent(self, event):
        if not self._has_active_workers():
            event.accept()
            return
        event.ignore()
        if self._close_requested:
            # Confirmation was already given; worker cancellation is pending.
            return

        downloading = bool(self.download_worker and self.download_worker.isRunning())
        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Question)
        dialog.setWindowTitle("İndirme devam ediyor" if downloading else "Liste yükleniyor")
        if downloading:
            dialog.setText("İndirmeyi durdurup YouTube Video Downloader'dan çıkmak istiyor musun?")
            dialog.setInformativeText(
                "Evet: Aktif indirme durdurulur, kalan videolar indirilmez. "
                "Tamamlanan dosyalar korunur.\n"
                "Hayır: İndirme devam eder."
            )
        else:
            dialog.setText("Liste alma işlemi sürüyor. YouTube Video Downloader'dan çıkmak istiyor musun?")
            dialog.setInformativeText(
                "Evet: Mevcut bağlantı analizi sonlanınca pencere kapanır.\n"
                "Hayır: İşlem devam eder."
            )
        yes_button = dialog.addButton("Evet", QMessageBox.YesRole)
        no_button = dialog.addButton("Hayır", QMessageBox.NoRole)
        dialog.setDefaultButton(no_button)
        dialog.setEscapeButton(no_button)
        dialog.setStyleSheet(DIALOG_STYLE)
        dialog.exec()
        if dialog.clickedButton() != yes_button:
            return

        self._close_requested = True
        self.load_button.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        if downloading:
            self._cancel_download()
            self.progress_label.setText("İndirme durduruluyor; işlem güvenle sonlanınca pencere kapanacak…")
            self.log_view.append("Çıkış istendi. İndirme durduruluyor…")
        else:
            self.progress_label.setText("Liste işlemi tamamlanınca pencere kapanacak…")
        # Avoid recursively calling close() while we're still processing the
        # original closeEvent; finished slots will also try when safe.
        QTimer.singleShot(0, self._close_if_idle)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("YouTube Video Downloader")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
