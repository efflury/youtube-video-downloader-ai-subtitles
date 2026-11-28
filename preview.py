"""Native clip preview and full-length trim timeline.

YouTube's embedded iframe can fail inside desktop WebViews (e.g. 152-4).
Instead, explicitly requested 30-second samples from videos the user has
permission to download are saved temporarily with yt-dlp, then played using
Qt Multimedia. The entire video is never downloaded just to preview it.
"""
from __future__ import annotations

import tempfile
import threading
import re
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QThread, QUrl, QRectF
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from core import VideoEntry, clip_range, format_duration, timeline_x_to_seconds, preview_sample_range, browser_cookie_options
from subtitles import (Cue, LANGUAGES, ENGINES, prepare_cues, find_download,
                       parse_captions, visible_cue, save_sidecar)


class PreviewClipWorker(QThread):
    """Retrieve one low-resolution sample in a worker, never on the UI thread."""

    ready = Signal(str, int, int)  # local file, absolute sample start/end
    failed = Signal(str)

    def __init__(self, video: VideoEntry, start: int, end: int, folder: str, parent=None, *, browser: str = "Kapalı"):
        super().__init__(parent)
        self.video = video
        self.start_sec = start
        self.end_sec = end
        self.folder = folder
        self.browser = browser
        self.cancelled = threading.Event()

    def stop(self):
        self.cancelled.set()

    def run(self):
        try:
            import yt_dlp
            from yt_dlp.utils import download_range_func

            def hook(_info):
                if self.cancelled.is_set():
                    raise RuntimeError("Önizleme iptal edildi")

            options = {
                "format": (
                    "b[height<=480][ext=mp4]/"
                    "bv[height<=480][ext=mp4]+ba[ext=m4a]/"
                    "b[height<=480]/bv[height<=480]+ba"
                ),
                "outtmpl": "preview.%(ext)s",
                "paths": {"home": self.folder},
                "download_ranges": download_range_func(None, [(self.start_sec, self.end_sec)]),
                "force_keyframes_at_cuts": True,
                "merge_output_format": "mp4",
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "socket_timeout": 20,
                "retries": 2,
                "fragment_retries": 2,
                "overwrites": True,
                "progress_hooks": [hook],
                **browser_cookie_options(self.browser),
            }
            if self.cancelled.is_set():
                return
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([self.video.url])
            if self.cancelled.is_set():
                return
            # yt-dlp can choose MP4, MKV, or WebM depending on available formats.
            files = [p for p in Path(self.folder).glob("preview.*")
                     if p.is_file() and p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")]
            if not files:
                raise RuntimeError("Önizleme dosyası üretilemedi. FFmpeg ve Deno kurulumunu kontrol et.")
            self.ready.emit(str(max(files, key=lambda p: p.stat().st_size)), self.start_sec, self.end_sec)
        except Exception as exc:
            if not self.cancelled.is_set():
                self.failed.emit(str(exc).strip() or "Önizleme oluşturulamadı")


class SubtitlePreviewWorker(QThread):
    """Fetch English captions then translate the visible preview interval."""

    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, video: VideoEntry, language: str, engine: str,
                 start: int, end: int, parent=None,
                 *, full_download: bool = False, download_folder: Path | None = None, browser: str = "Kapalı"):
        super().__init__(parent)
        self.video = video
        self.language = language
        self.engine = engine
        self.start_sec = start
        self.end_sec = end
        self.full_download = full_download
        self.download_folder = download_folder
        self.browser = browser
        self.cancelled = threading.Event()

    def stop(self):
        self.cancelled.set()

    def run(self):
        try:
            if self.full_download:
                if self.download_folder is None or not self.download_folder.is_dir():
                    raise RuntimeError("İndirilmiş video klasörü bulunamadı.")
                media = find_download(self.download_folder, self.video.video_id)
                if media is None:
                    raise RuntimeError("İndirilmiş video bulunamadı.")
                match = re.search(r"\[kesit (\d+)-(\d+)\]", media.stem)
                start = int(match.group(1)) if match else None
                end = int(match.group(2)) if match else None
                clip_suffix = f" [kesit {start}-{end}]" if match else ""
                out = save_sidecar(
                    self.download_folder, self.video.video_id, self.video.url,
                    self.language, self.engine, clip_start=start, clip_end=end,
                    clip_suffix=clip_suffix, browser=self.browser,
                )
                if not self.cancelled.is_set():
                    self.ready.emit({"saved": str(out)})
            else:
                captions = prepare_cues(
                    self.video.url, self.video.video_id, self.language, self.engine,
                    start=self.start_sec, end=self.end_sec, browser=self.browser,
                )
                if not self.cancelled.is_set():
                    self.ready.emit(captions)
        except Exception as exc:
            if not self.cancelled.is_set():
                self.failed.emit(str(exc))


class PlaybackTimeline(QWidget):
    """Media-player-style seek bar. Dragging updates the time label immediately."""

    positionChanged = Signal(int)
    seekRequested = Signal(int)
    dragStarted = Signal()

    def __init__(self, duration: int | None, parent=None):
        super().__init__(parent)
        self.duration = max(0, int(duration or 0))
        self.position = 0
        self._dragging = False
        self.setMinimumHeight(34)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Önizleme konumunu seçmek için tıkla veya yuvarlak imleci sürükle.")

    def _limits(self):
        return 16, max(17, self.width() - 16)

    def _x(self, seconds):
        left, right = self._limits()
        if self.duration <= 0:
            return left
        return left + (right - left) * max(0, min(self.duration, seconds)) / self.duration

    def _time(self, x):
        left, right = self._limits()
        return timeline_x_to_seconds(x, left, right, self.duration)

    def isDragging(self):
        return self._dragging

    def setPosition(self, seconds: int, notify: bool = False):
        pos = max(0, min(self.duration, int(seconds)))
        changed = pos != self.position
        if changed:
            self.position = pos
            self.update()
        if changed and notify:
            self.positionChanged.emit(pos)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        left, right = self._limits()
        y = self.height() // 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3A4A63"))
        p.drawRoundedRect(QRectF(left, y - 4, right - left, 8), 4, 4)
        if self.duration:
            px = self._x(self.position)
            p.setBrush(QColor("#4C9EFF"))
            p.drawRoundedRect(QRectF(left, y - 4, max(0, px-left), 8), 4, 4)
            p.setBrush(QColor("#F4FAFF"))
            p.setPen(QPen(QColor("#307DDA"), 2))
            p.drawEllipse(QRectF(px - 9, y - 9, 18, 18))
        p.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self.duration <= 0:
            return super().mousePressEvent(event)
        self._dragging = True
        self.dragStarted.emit()
        self.setPosition(self._time(event.position().x()), notify=True)
        event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging:
            self.setPosition(self._time(event.position().x()), notify=True)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragging and event.button() == Qt.LeftButton:
            self.setPosition(self._time(event.position().x()), notify=True)
            self._dragging = False
            self.seekRequested.emit(self.position)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if not self.duration:
            return super().keyPressEvent(event)
        step = 10 if event.modifiers() & Qt.ShiftModifier else 1
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            delta = -step if event.key() == Qt.Key_Left else step
            self.dragStarted.emit()
            self.setPosition(self.position + delta, notify=True)
            self.seekRequested.emit(self.position)
            event.accept()
        else:
            super().keyPressEvent(event)


class TrimTimeline(QWidget):
    """Independent clip range control; blue handles edit start/end, not seek."""

    selectionChanged = Signal(int, int)

    def __init__(self, duration: int | None, parent=None):
        super().__init__(parent)
        self.duration = max(0, int(duration or 0))
        self.start = 0
        self.end = self.duration
        self._drag = None
        self.setMinimumHeight(79)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip("Mavi başlangıç ve bitiş tutamaçlarını sürükle. Saatler hemen güncellenir.")

    def _track_limits(self):
        return 18, max(19, self.width() - 18)

    def _x(self, seconds):
        left, right = self._track_limits()
        if self.duration <= 0:
            return left
        return left + (right - left) * max(0, min(self.duration, seconds)) / self.duration

    def _time(self, x):
        left, right = self._track_limits()
        return timeline_x_to_seconds(x, left, right, self.duration)

    def setRange(self, start: int, end: int, notify=False):
        if self.duration <= 0:
            return
        a = max(0, min(self.duration - 1, int(start)))
        b = max(a + 1, min(self.duration, int(end)))
        changed = (a, b) != (self.start, self.end)
        self.start, self.end = a, b
        self.update()
        if changed and notify:
            self.selectionChanged.emit(a, b)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        left, right = self._track_limits()
        y = 27
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3A4A63"))
        p.drawRoundedRect(QRectF(left, y - 5, right - left, 10), 5, 5)
        if self.duration:
            a, b = self._x(self.start), self._x(self.end)
            p.setBrush(QColor("#327FDE"))
            p.drawRoundedRect(QRectF(a, y - 5, max(0, b-a), 10), 5, 5)
            for x in (a, b):
                p.setBrush(QColor("#64B1FF"))
                p.setPen(QPen(QColor("#EDF6FF"), 2))
                p.drawRoundedRect(QRectF(x - 8, y - 15, 16, 30), 5, 5)
                p.setPen(QPen(QColor("#F8FCFF"), 2))
                p.drawLine(round(x), y - 7, round(x), y + 7)
            # Always show the SELECTED times, never static video endpoints.
            p.setPen(QColor("#D9E8FF"))
            half = max(10, (right - left) / 2)
            p.drawText(QRectF(left, 55, half, 19), Qt.AlignLeft,
                       "Başlangıç: " + format_duration(self.start))
            p.drawText(QRectF(left + half, 55, half, 19), Qt.AlignRight,
                       "Bitiş: " + format_duration(self.end))
        else:
            p.setPen(QColor("#A5B6D1"))
            p.drawText(self.rect(), Qt.AlignCenter, "Süre bilinmiyor: saatleri elle gir")
        p.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self.duration <= 0:
            return super().mousePressEvent(event)
        x = event.position().x()
        # Separate from playback seek: clicking the range moves the nearest edge.
        self._drag = "start" if abs(x-self._x(self.start)) <= abs(x-self._x(self.end)) else "end"
        self._drag_to(x)
        event.accept()

    def mouseMoveEvent(self, event):
        if self._drag:
            self._drag_to(event.position().x())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag and event.button() == Qt.LeftButton:
            self._drag_to(event.position().x())
            self._drag = None
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _drag_to(self, x):
        t = self._time(x)
        if self._drag == "start":
            self.setRange(min(t, self.end - 1), self.end, notify=True)
        elif self._drag == "end":
            self.setRange(self.start, max(self.start + 1, t), notify=True)

    def keyPressEvent(self, event):
        if not self.duration:
            return super().keyPressEvent(event)
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            step = 10 if event.modifiers() & Qt.ShiftModifier else 1
            delta = -step if event.key() == Qt.Key_Left else step
            # Keyboard edits the most recently selected handle, defaulting to start.
            edge = self._drag or "start"
            if edge == "start":
                self.setRange(min(max(0, self.start + delta), self.end-1), self.end, notify=True)
            else:
                self.setRange(self.start, max(self.start+1, min(self.duration, self.end+delta)), notify=True)
            event.accept()
        else:
            super().keyPressEvent(event)


class VideoPreviewDialog(QDialog):
    """Select a clip while watching short, permissioned local samples."""

    def __init__(self, video: VideoEntry, start_text: str, end_text: str, parent=None,
                 *, subtitle_lang: str = "", subtitle_engine: str = ENGINES[0],
                 download_folder: Path | None = None, browser: str = "Kapalı"):
        super().__init__(parent)
        self.video = video
        self.selected_range = None
        self.subtitle_lang = subtitle_lang
        self.subtitle_engine = subtitle_engine
        self.download_folder = download_folder
        self.browser = browser
        self._subtitle_cues: list[Cue] = []
        self.subtitle_worker: SubtitlePreviewWorker | None = None
        self._subtitle_close_requested = False
        self.worker: PreviewClipWorker | None = None
        self._temp_dir: tempfile.TemporaryDirectory | None = None
        self._sample_start = 0
        self._sample_end = 0
        self._close_after_worker = False
        self._pending_result: int | None = None
        self.setWindowTitle("YouTube Video Downloader — Önizleme ve Kesit Seçimi • AI Altyazı")
        self.resize(1020, 820)
        self.setMinimumSize(800, 690)
        self.setStyleSheet("""
            QDialog { background:#10131B;color:#E3EBFC; }
            QLabel { color:#E3EBFC;font-family:'Segoe UI';font-size:12px; }
            QLabel#muted { color:#B6C6E1; }
            QLineEdit { background:#111723;color:#EEF5FF;border:1px solid #3C4B64;
                        border-radius:7px;padding:8px;min-width:100px; }
            QPushButton { background:#26354C;color:white;border:1px solid #4F6584;
                          border-radius:8px;padding:9px 12px; }
            QPushButton:hover { background:#365373; }
            QPushButton:disabled { color:#8796AD;background:#202936; }
            QPushButton#apply { background:#20A979;border:0;font-weight:bold; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)
        title = QLabel(video.title)
        title.setWordWrap(True)
        title.setStyleSheet("font-size:17px;font-weight:700;color:white;")
        layout.addWidget(title)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.audio.setVolume(0.8)
        video_frame = QFrame()
        video_frame.setStyleSheet("background:#05080F;border:1px solid #2D405C;border-radius:7px;")
        video_frame_layout = QVBoxLayout(video_frame)
        self.video_widget = QVideoWidget(video_frame)
        self.video_widget.setMinimumHeight(240)
        video_frame_layout.setContentsMargins(5, 5, 5, 5)
        video_frame_layout.addWidget(self.video_widget, 1)
        # An in-frame subtitle strip remains visible on Windows even when
        # QVideoWidget is backed by a native hardware video surface.
        self.subtitle_display = QLabel("Altyazı hazır değil" if subtitle_lang else "Altyazı kapalı")
        self.subtitle_display.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
        self.subtitle_display.setWordWrap(True)
        self.subtitle_display.setMinimumHeight(55)
        self.subtitle_display.setMaximumHeight(96)
        self.subtitle_display.setStyleSheet(
            "QLabel { color: #FFFFFF; background: #05080F; border: 0; "
            "font-size: 15px; font-weight: 600; padding: 6px 12px; }"
        )
        video_frame_layout.addWidget(self.subtitle_display)
        self.player.setVideoOutput(self.video_widget)
        layout.addWidget(video_frame, 1)

        self.status = QLabel(
            "Önizleme için bir konum seçip 'Konumdan 30 sn önizle'ye bas. "
            "Video geçici olarak düşük kalitede hazırlanır.", objectName="muted"
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        # Top seek bar: behaves like a normal media player; does not edit the clip.
        seek_title = QLabel("ÖNİZLEME KONUMU  •  Çubuğa tıkla veya sürükle", objectName="muted")
        layout.addWidget(seek_title)
        self.seek_bar = PlaybackTimeline(video.duration, self)
        self.seek_bar.dragStarted.connect(self._pause_for_seek)
        self.seek_bar.positionChanged.connect(self._seek_position_changed)
        self.seek_bar.seekRequested.connect(self._seek)
        layout.addWidget(self.seek_bar)
        seek_times = QHBoxLayout()
        self.now_label = QLabel("Konum: 00:00", objectName="muted")
        seek_times.addWidget(self.now_label)
        seek_times.addStretch()
        seek_times.addWidget(QLabel("Video süresi: " + format_duration(video.duration) if video.duration else "Video süresi bilinmiyor", objectName="muted"))
        layout.addLayout(seek_times)

        # Bottom bar: only start and end of the DOWNLOAD range.
        layout.addWidget(QLabel("İNDİRİLECEK KESİT  •  Mavi uçları sürükle", objectName="muted"))
        self.timeline = TrimTimeline(video.duration, self)
        self.timeline.selectionChanged.connect(self._timeline_changed)
        layout.addWidget(self.timeline)

        timing = QHBoxLayout()
        timing.addWidget(QLabel("Başlangıç"))
        self.start_input = QLineEdit()
        timing.addWidget(self.start_input)
        timing.addWidget(QLabel("Bitiş"))
        self.end_input = QLineEdit()
        timing.addWidget(self.end_input)
        timing.addStretch()
        layout.addLayout(timing)

        buttons = QHBoxLayout()
        self.start_here = QPushButton("◀ Başlangıcı burada al")
        self.end_here = QPushButton("Bitişi burada al ▶")
        self.start_here.clicked.connect(lambda: self._set_current_time("start"))
        self.end_here.clicked.connect(lambda: self._set_current_time("end"))
        buttons.addWidget(self.start_here)
        buttons.addWidget(self.end_here)
        self.sample_btn = QPushButton("▶ Konumdan 30 sn önizle")
        self.sample_btn.clicked.connect(self._preview_at_cursor)
        buttons.addWidget(self.sample_btn)
        self.play_clip_btn = QPushButton("▶ Kesitin ilk 30 sn'si")
        self.play_clip_btn.clicked.connect(self._play_clip)
        buttons.addWidget(self.play_clip_btn)
        self.pause_btn = QPushButton("Duraklat / Devam")
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self._toggle_pause)
        buttons.addWidget(self.pause_btn)
        layout.addLayout(buttons)

        subtitle_row = QHBoxLayout()
        subtitle_name = next((name for name, code in LANGUAGES.items() if code == subtitle_lang), "Kapalı")
        subtitle_row.addWidget(QLabel(f"AI altyazı dili: {subtitle_name} • Kaynak: İngilizce", objectName="muted"))
        subtitle_row.addStretch()
        self.subtitle_btn = QPushButton("AI altyazıyı hazırla (30 sn)")
        self.subtitle_btn.setEnabled(bool(subtitle_lang))
        self.subtitle_btn.setToolTip("Önizleme konumundan 30 sn için İngilizce altyazıyı alıp çevirir.")
        self.subtitle_btn.clicked.connect(self._prepare_subtitle_sample)
        subtitle_row.addWidget(self.subtitle_btn)
        self.full_subtitle_btn = QPushButton("İndirilmiş videoya tam SRT hazırla")
        self.full_subtitle_btn.setToolTip("Videoyu yeniden indirmeden mevcut dosyasına tam uzunlukta çevrilmiş SRT oluştur.")
        self.full_subtitle_btn.setEnabled(bool(subtitle_lang))
        self.full_subtitle_btn.clicked.connect(self._prepare_full_subtitles)
        subtitle_row.addWidget(self.full_subtitle_btn)
        self.local_file_btn = QPushButton("İndirilmiş videoyu oynat")
        self.local_file_btn.setToolTip("Önceden indirilmiş dosyayı tam uzunlukta aç; yanındaki .srt altyazıyı da yükler.")
        self.local_file_btn.clicked.connect(self._open_downloaded_video)
        subtitle_row.addWidget(self.local_file_btn)
        layout.addLayout(subtitle_row)

        foot = QHBoxLayout()
        browser = QPushButton("Tarayıcıda Aç")
        browser.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.video.url)))
        foot.addWidget(browser)
        foot.addStretch()
        cancel = QPushButton("Vazgeç")
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        reset = QPushButton("Tam Videoyu Seç")
        reset.clicked.connect(self._reset)
        foot.addWidget(reset)
        apply = QPushButton("Kesiti Uygula", objectName="apply")
        apply.clicked.connect(self._apply)
        foot.addWidget(apply)
        layout.addLayout(foot)

        self.start_input.editingFinished.connect(self._sync_text)
        self.end_input.editingFinished.connect(self._sync_text)
        self.player.positionChanged.connect(self._position_changed)
        self.player.errorOccurred.connect(self._on_playback_error)
        self._resume_after_seek = False
        self._initial_values(start_text, end_text)

    def _initial_values(self, start, end):
        if start.strip() and end.strip():
            self.start_input.setText(start.strip())
            self.end_input.setText(end.strip())
            self._sync_text()
        else:
            self.start_input.setText("00:00" if self.video.duration else "")
            self.end_input.setText(format_duration(self.video.duration) if self.video.duration else "")

    def _timeline_changed(self, a, b):
        self.start_input.setText(format_duration(a))
        self.end_input.setText(format_duration(b))

    def _sync_text(self):
        a, b = self.start_input.text().strip(), self.end_input.text().strip()
        if not a or not b:
            return
        try:
            start, end = clip_range(a, b, self.timeline.duration or None)
        except ValueError:
            return
        if self.timeline.duration:
            self.timeline.setRange(start, end)

    def _set_current_time(self, marker):
        if not self.timeline.duration:
            QMessageBox.information(self, "Konum bilinmiyor", "Video süresi bilinmiyor; zamanı elle gir.")
            return
        current = self.seek_bar.position
        if marker == "start":
            self.start_input.setText(format_duration(current))
        else:
            self.end_input.setText(format_duration(current))
        self._sync_text()

    def _pause_for_seek(self):
        self._resume_after_seek = self.player.playbackState() == QMediaPlayer.PlayingState
        if self._resume_after_seek:
            self.player.pause()

    def _seek_position_changed(self, seconds):
        # Update while the mouse is moving, not only when released.
        self.now_label.setText("Konum: " + format_duration(seconds))

    def _seek(self, seconds):
        self.now_label.setText("Konum: " + format_duration(seconds))
        if self._sample_start <= seconds < self._sample_end and self.player.source().isValid():
            self.player.setPosition(max(0, int((seconds - self._sample_start) * 1000)))
            if self._resume_after_seek:
                self.player.play()
        else:
            self.status.setText(
                f"{format_duration(seconds)} konumu seçildi. Yeni noktayı izlemek için 'Konumdan 30 sn önizle'ye bas."
            )
        self._resume_after_seek = False

    def _position_changed(self, position_ms):
        if self._sample_end <= self._sample_start:
            return
        current = min(self._sample_end, self._sample_start + max(0, int(position_ms)) / 1000)
        self._render_subtitle(current)
        if not self.seek_bar.isDragging():
            self.seek_bar.setPosition(int(current))
            self.now_label.setText("Konum: " + format_duration(int(current)))

    def _preview_at_cursor(self):
        start, end = preview_sample_range(self.seek_bar.position, self.video.duration, 30)
        self._fetch_sample(start, end)

    def _play_clip(self):
        self._sync_text()
        try:
            start, end = clip_range(
                self.start_input.text().strip(), self.end_input.text().strip(), self.video.duration or None
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Kesit hatası", str(exc))
            return
        if start is None or end is None:
            QMessageBox.information(self, "Kesit seç", "Önce başlangıç ve bitiş gir veya konumdan örnek izle.")
            return
        start, end = preview_sample_range(start, self.video.duration, 30, end)
        self.seek_bar.setPosition(start)
        self._seek_position_changed(start)
        self._fetch_sample(start, end)

    def _fetch_sample(self, start, end):
        if self.worker and self.worker.isRunning():
            return
        if end <= start:
            QMessageBox.warning(self, "Kesit hatası", "Önizleme aralığı boş.")
            return
        self.player.stop()
        self.player.setSource(QUrl())
        if self._temp_dir is not None:
            try:
                self._temp_dir.cleanup()
            except OSError:
                pass  # Decoder may briefly retain a file handle on Windows.
        self._temp_dir = tempfile.TemporaryDirectory(prefix="youtube_video_downloader_preview_")
        self._sample_start = start
        self._sample_end = end
        self.status.setText(f"Önizleme hazırlanıyor: {format_duration(start)} – {format_duration(end)} (30 sn'ye kadar).")
        self.sample_btn.setEnabled(False)
        self.play_clip_btn.setEnabled(False)
        self.pause_btn.setEnabled(False)
        self.worker = PreviewClipWorker(self.video, start, end, self._temp_dir.name, self, browser=self.browser)
        self.worker.ready.connect(self._sample_ready)
        self.worker.failed.connect(self._sample_failed)
        self.worker.finished.connect(self._worker_finished)
        self.worker.start()

    def _sample_ready(self, filename, start, end):
        self._sample_start, self._sample_end = start, end
        self._render_subtitle(start)
        self.player.setSource(QUrl.fromLocalFile(filename))
        self.status.setText(
            f"Önizleme: {format_duration(start)}–{format_duration(end)}. "
            "Bu yalnızca geçici örnektir; 'Kesiti Uygula' seçtiğin aralığı ana listeye aktarır."
        )
        self.pause_btn.setEnabled(True)
        self.player.play()

    def _render_subtitle(self, current_time: float):
        text = visible_cue(self._subtitle_cues, current_time)
        self.subtitle_display.setText(text or ("" if self._subtitle_cues else
                                                "AI altyazı için ilgili düğmeye bas" if self.subtitle_lang else
                                                "Altyazı kapalı"))

    def _prepare_subtitle_sample(self):
        if not self.subtitle_lang:
            QMessageBox.information(self, "Altyazı kapalı", "Ana pencereden AI altyazı dilini seç.")
            return
        if self.subtitle_worker and self.subtitle_worker.isRunning():
            return
        start, end = preview_sample_range(self.seek_bar.position, self.video.duration, 30)
        self.subtitle_btn.setEnabled(False)
        self.status.setText(
            f"İngilizce altyazı alınıyor ve {format_duration(start)}–{format_duration(end)} "
            "aralığı AI ile çevriliyor…"
        )
        self._launch_subtitle_worker(start, end)

    def _prepare_full_subtitles(self):
        if not self.subtitle_lang or (self.subtitle_worker and self.subtitle_worker.isRunning()):
            return
        if not self.download_folder or find_download(self.download_folder, self.video.video_id) is None:
            QMessageBox.information(self, "Dosya bulunamadı", "Önce bu videoyu indir; yerel dosya bulunamadı.")
            return
        self._launch_subtitle_worker(0, int(self.video.duration or 0), full_download=True)

    def _launch_subtitle_worker(self, start, end, *, full_download=False):
        self.subtitle_btn.setEnabled(False)
        self.full_subtitle_btn.setEnabled(False)
        self.subtitle_worker = SubtitlePreviewWorker(
            self.video, self.subtitle_lang, self.subtitle_engine, start, end, self,
            full_download=full_download, download_folder=self.download_folder, browser=self.browser,
        )
        self.subtitle_worker.ready.connect(self._subtitle_ready)
        self.subtitle_worker.failed.connect(self._subtitle_failed)
        self.subtitle_worker.finished.connect(self._subtitle_finished)
        self.subtitle_worker.start()

    def _subtitle_ready(self, cues):
        if isinstance(cues, dict) and "saved" in cues:
            self._open_downloaded_video()
            self.status.setText("Tam AI altyazı hazır: " + Path(cues["saved"]).name)
            return
        self._subtitle_cues = cues
        self._render_subtitle(self._sample_start + self.player.position() / 1000)
        self.status.setText(
            f"AI altyazı hazır ({len(cues)} bölüm). Önizlemeyi oynat; yazılar alttaki şeritte görünecek."
        )

    def _subtitle_failed(self, message):
        self.status.setText("Altyazı hazırlanamadı: " + message)
        self.subtitle_display.setText("Altyazı hazırlanamadı")

    def _subtitle_finished(self):
        self.subtitle_btn.setEnabled(bool(self.subtitle_lang))
        self.full_subtitle_btn.setEnabled(bool(self.subtitle_lang))
        if self._subtitle_close_requested:
            self._close_after_worker = True
            self._finish_pending_close()

    def _open_downloaded_video(self):
        if not self.download_folder or not self.download_folder.is_dir():
            QMessageBox.information(self, "Dosya bulunamadı", "Henüz seçilen kayıt klasörü yok.")
            return
        file = find_download(self.download_folder, self.video.video_id)
        if file is None or file.suffix.lower() == ".mp3":
            QMessageBox.information(self, "Dosya bulunamadı", "Bu videonun indirilmiş görüntüsü kayıt klasöründe bulunamadı.")
            return
        self.player.stop()
        clip_match = re.search(r"\[kesit (\d+)-(\d+)\]", file.stem)
        offset = int(clip_match.group(1)) if clip_match else 0
        self._sample_start = offset
        self._sample_end = int(clip_match.group(2)) if clip_match else int(self.video.duration or 0)
        self.seek_bar.setPosition(offset)
        lang = self.subtitle_lang or "tr"
        sidecar = file.with_name(f"{file.stem}.{lang}.srt")
        self._subtitle_cues = []
        if sidecar.is_file():
            parsed = parse_captions(sidecar.read_text(encoding="utf-8-sig"))
            self._subtitle_cues = [Cue(c.start + offset, c.end + offset, c.text) for c in parsed]
            self.status.setText(f"Yerel video ve {lang.upper()} altyazı açıldı: {file.name}")
        else:
            self.status.setText(f"Yerel video açıldı, {lang.upper()} altyazı dosyası bulunamadı: {file.name}")
        self._render_subtitle(offset)
        self.player.setSource(QUrl.fromLocalFile(str(file)))
        self.pause_btn.setEnabled(True)
        self.player.play()

    def _finish_pending_close(self):
        if ((self.worker and self.worker.isRunning()) or
            (self.subtitle_worker and self.subtitle_worker.isRunning())):
            return
        if self._close_after_worker:
            self._close_after_worker = False
            if self._pending_result is None:
                self.close()
            else:
                self.done(self._pending_result)

    def _sample_failed(self, message):
        self.status.setText("Önizleme oluşturulamadı: " + message + ". Kesiti zaman çizelgesinden seçebilirsin.")

    def _worker_finished(self):
        self.sample_btn.setEnabled(True)
        self.play_clip_btn.setEnabled(True)
        self._finish_pending_close()

    def _toggle_pause(self):
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _on_playback_error(self, _error, text):
        if text:
            self.status.setText("Yerel oynatma hatası: " + text + ". Tarayıcıda Aç seçeneğini kullanabilirsin.")

    def _reset(self):
        self.start_input.setText("00:00" if self.timeline.duration else "")
        self.end_input.setText(format_duration(self.timeline.duration) if self.timeline.duration else "")
        if self.timeline.duration:
            self.timeline.setRange(0, self.timeline.duration)

    def _apply(self):
        a, b = self.start_input.text().strip(), self.end_input.text().strip()
        if not a and not b:
            self.selected_range = (None, None)
            self.accept()
            return
        try:
            start, end = clip_range(a, b, self.video.duration or None)
        except ValueError as exc:
            QMessageBox.warning(self, "Kesit hatası", str(exc))
            return
        self.selected_range = (None, None) if self.video.duration and start == 0 and end == self.video.duration else (start, end)
        self.accept()

    def _cleanup_media(self):
        self.player.stop()
        self.player.setSource(QUrl())
        if self._temp_dir is not None:
            try:
                self._temp_dir.cleanup()
            except OSError:
                pass  # Windows may still hold a video decoder handle momentarily.
            self._temp_dir = None

    def _stop_pending(self, result):
        pending = False
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            pending = True
        if self.subtitle_worker and self.subtitle_worker.isRunning():
            self.subtitle_worker.stop()
            self._subtitle_close_requested = True
            pending = True
        if pending:
            self._close_after_worker = True
            self._pending_result = result
            self.status.setText("Aktif işlem durduruluyor; tamamlandığında pencere kapanacak…")
        return pending

    def closeEvent(self, event):
        if self._stop_pending(None):
            event.ignore()
            return
        self._cleanup_media()
        super().closeEvent(event)

    def done(self, result):
        if self._stop_pending(result):
            return
        self._cleanup_media()
        super().done(result)
