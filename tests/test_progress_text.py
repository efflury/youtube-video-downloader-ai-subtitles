"""Regression tests for clean yt-dlp progress text in the Qt UI."""
import math
import unittest

from core import format_transfer_speed, format_eta, format_progress_text


class ProgressTextTests(unittest.TestCase):
    def test_speed_is_derived_from_numeric_bytes_per_second(self):
        self.assertEqual(format_transfer_speed(438 * 1024), "438.0 KiB/sn")
        self.assertEqual(format_transfer_speed(4.38 * 1024 * 1024), "4.4 MiB/sn")
        self.assertEqual(format_transfer_speed(512), "512.0 B/sn")

    def test_never_uses_ansi_tainted_preformatted_speed(self):
        data = {"_speed_str": "\x1b[0;32m4.38MiB/s\x1b[0m", "speed": 4.38 * 1024 * 1024, "eta": 70}
        text = format_progress_text(0, 31, 2, data)
        self.assertEqual(text, "1/31 • %2 • Hız: 4.4 MiB/sn • Kalan: 01:10 (bu video)")
        self.assertNotIn("\x1b", text)
        self.assertNotIn("[0;32m", text)

    def test_missing_speed_eta_keeps_percent_readable(self):
        self.assertEqual(format_progress_text(1, 31, 42, {}), "2/31 • %42")
        self.assertEqual(format_eta(None), "")
        self.assertEqual(format_eta(0), "00:00")

    def test_invalid_speed_eta_safely_omitted(self):
        for bad in (None, "unknown", float('nan'), float('inf'), -1, []):
            self.assertEqual(format_transfer_speed(bad), "")
            self.assertEqual(format_eta(bad), "")

if __name__ == "__main__":
    unittest.main()
