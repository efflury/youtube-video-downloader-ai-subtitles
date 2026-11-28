"""UI wiring regression tests that do not require Qt on the build host."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (ROOT / 'preview.py').read_text(encoding='utf-8')
TREE = ast.parse(SOURCE)


def class_methods(name):
    klass = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == name)
    return {n.name: ast.get_source_segment(SOURCE, n) or ''
            for n in klass.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


class TwoTimelineTests(unittest.TestCase):
    def test_preview_and_trim_are_independent_controls(self):
        self.assertIn('class PlaybackTimeline(QWidget):', SOURCE)
        self.assertIn('class TrimTimeline(QWidget):', SOURCE)
        self.assertIn('self.seek_bar = PlaybackTimeline(video.duration, self)', SOURCE)
        self.assertIn('self.timeline = TrimTimeline(video.duration, self)', SOURCE)

    def test_live_seek_updates_time_label_on_drag(self):
        seek = class_methods('PlaybackTimeline')
        for method in ('mousePressEvent', 'mouseMoveEvent', 'mouseReleaseEvent'):
            self.assertIn('notify=True', seek[method])
        self.assertIn('self.positionChanged.emit(pos)', seek['setPosition'])
        self.assertIn('self.seek_bar.positionChanged.connect(self._seek_position_changed)', SOURCE)
        dialog = class_methods('VideoPreviewDialog')
        self.assertIn('self.now_label.setText("Konum: " + format_duration(seconds))',
                      dialog['_seek_position_changed'])

    def test_seek_bar_controls_sample_location(self):
        dialog = class_methods('VideoPreviewDialog')
        self.assertIn('preview_sample_range(self.seek_bar.position', dialog['_preview_at_cursor'])
        self.assertIn('current = self.seek_bar.position', dialog['_set_current_time'])
        self.assertIn('self.seek_bar.seekRequested.connect(self._seek)', SOURCE)
        self.assertNotIn('self.timeline.seekRequested', SOURCE)

    def test_trim_update_immediately_updates_two_time_fields(self):
        trim = class_methods('TrimTimeline')
        self.assertIn('self.selectionChanged.emit(a, b)', trim['setRange'])
        self.assertIn('notify=True', trim['_drag_to'])
        dialog = class_methods('VideoPreviewDialog')
        self.assertIn('self.start_input.setText(format_duration(a))', dialog['_timeline_changed'])
        self.assertIn('self.end_input.setText(format_duration(b))', dialog['_timeline_changed'])

    def test_dynamic_range_labels_are_not_static_video_endpoints(self):
        paint = class_methods('TrimTimeline')['paintEvent']
        self.assertIn('"Başlangıç: " + format_duration(self.start)', paint)
        self.assertIn('"Bitiş: " + format_duration(self.end)', paint)
        self.assertNotIn('format_duration(0)', paint)
        self.assertNotIn('format_duration(self.duration)', paint)

    def test_pause_during_seek_to_prevent_position_fighting(self):
        dialog = class_methods('VideoPreviewDialog')
        self.assertIn('self.seek_bar.isDragging()', dialog['_position_changed'])
        self.assertIn('self.player.pause()', dialog['_pause_for_seek'])
        self.assertIn('self.seek_bar.dragStarted.connect(self._pause_for_seek)', SOURCE)

    def test_previous_local_preview_and_main_downloader_preserved(self):
        self.assertIn('PreviewClipWorker', SOURCE)
        self.assertIn('download_range_func', SOURCE)
        self.assertIn('self.selected_range = ', SOURCE)
        self.assertIn('QMediaPlayer', SOURCE)
        self.assertIn('QDesktopServices.openUrl', SOURCE)


if __name__ == '__main__':
    unittest.main()
