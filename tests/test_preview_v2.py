"""Native local-preview tests; no Qt or YouTube connection required."""
import ast
import unittest
from pathlib import Path

from core import clip_range, format_duration, timeline_x_to_seconds, preview_sample_range


class TimelineMathTests(unittest.TestCase):
    def test_center_and_edges(self):
        self.assertEqual(timeline_x_to_seconds(20, 20, 520, 600), 0)
        self.assertEqual(timeline_x_to_seconds(270, 20, 520, 600), 300)
        self.assertEqual(timeline_x_to_seconds(520, 20, 520, 600), 600)

    def test_clamped_edges(self):
        self.assertEqual(timeline_x_to_seconds(-200, 20, 520, 600), 0)
        self.assertEqual(timeline_x_to_seconds(800, 20, 520, 600), 600)

    def test_unknown_duration_or_narrow_widget(self):
        self.assertEqual(timeline_x_to_seconds(50, 50, 50, 600), 0)
        self.assertEqual(timeline_x_to_seconds(50, 0, 100, 0), 0)
        self.assertEqual(timeline_x_to_seconds(float('nan'), 0, 100, 600), 0)

    def test_clip_values_round_trip(self):
        a, b = clip_range(format_duration(65), format_duration(95), 600)
        self.assertEqual((a, b), (65, 95))
        with self.assertRaises(ValueError):
            clip_range('09:00', '05:00', 600)


class LocalSampleMathTests(unittest.TestCase):
    def test_regular_30_second_sample(self):
        self.assertEqual(preview_sample_range(90, 7200), (90, 120))

    def test_near_video_end_is_clamped(self):
        self.assertEqual(preview_sample_range(7190, 7200), (7190, 7200))

    def test_sample_never_passes_selected_clip_end(self):
        self.assertEqual(preview_sample_range(90, 7200, 30, 100), (90, 100))

    def test_sample_at_negative_time_starts_at_zero(self):
        self.assertEqual(preview_sample_range(-5, 7200), (0, 30))

    def test_unknown_duration_still_limits_sample(self):
        self.assertEqual(preview_sample_range(100, None), (100, 130))

    def test_past_video_end_clamped(self):
        self.assertEqual(preview_sample_range(9999, 300), (299, 300))


class IntegrationWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        project = Path(__file__).parent.parent
        cls.source = (project / 'app.py').read_text(encoding='utf-8')
        cls.preview = (project / 'preview.py').read_text(encoding='utf-8')
        cls.tree = ast.parse(cls.preview)

    def test_per_item_progress_from_worker_connected(self):
        self.assertIn('item_progress = Signal(int, int, str)', self.source)
        self.assertIn('item_progress.emit(index, this_video', self.source)
        self.assertIn('self.download_worker.item_progress.connect(self._on_item_progress)', self.source)
        self.assertIn('self.table.setCellWidget(row, 5, status)', self.source)

    def test_selection_and_close_preserved(self):
        self.assertIn('self.table.rangeRequested.connect(self._select_range)', self.source)
        self.assertIn('self._set_download_interaction(True)', self.source)
        self.assertIn('dialog.setText("İndirmeyi durdurup YouTube Video Downloader', self.source)

    def test_native_media_player_replaces_embed(self):
        self.assertIn('QMediaPlayer', self.preview)
        self.assertIn('QVideoWidget', self.preview)
        self.assertIn('PreviewClipWorker', self.preview)
        self.assertNotIn('QWebEngineView', self.preview)

    def test_preview_requires_user_action_and_limited_section(self):
        self.assertIn('self.sample_btn.clicked.connect(self._preview_at_cursor)', self.preview)
        self.assertIn('"download_ranges": download_range_func(None, [(self.start_sec, self.end_sec)])', self.preview)
        self.assertIn('self.player.setSource(QUrl.fromLocalFile(filename))', self.preview)

    def test_worker_signals_and_window_cancellation(self):
        self.assertIn('self.worker.ready.connect(self._sample_ready)', self.preview)
        self.assertIn('self.worker.failed.connect(self._sample_failed)', self.preview)
        self.assertIn('self.worker.finished.connect(self._worker_finished)', self.preview)
        self.assertIn('self.worker.stop()', self.preview)
        self.assertIn('event.ignore()', self.preview)

    def test_fallback_still_available(self):
        self.assertIn('"Tarayıcıda Aç"', self.preview)
        self.assertIn('self._timeline_changed', self.preview)

    def test_visible_app_name_changed(self):
        self.assertIn('app.setApplicationName("YouTube Video Downloader")', self.source)
        self.assertIn('QLabel("YouTube Video Downloader", objectName="mainTitle")', self.source)
        self.assertIn('YouTube Video Downloader — Önizleme ve Kesit Seçimi', self.preview)


if __name__ == '__main__':
    unittest.main()
