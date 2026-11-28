import unittest
from core import (
    clip_range, format_duration, format_selector, normalize_videos,
    parse_time, valid_youtube_url, percent_from_hook,
)

class CoreTests(unittest.TestCase):
    def test_url_validation(self):
        self.assertTrue(valid_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(valid_youtube_url("https://youtube.com/playlist?list=PL123"))
        self.assertTrue(valid_youtube_url("https://youtu.be/dQw4w9WgXcQ"))
        self.assertFalse(valid_youtube_url("https://evil.youtube.com.attacker.test/watch?v=123"))
        self.assertFalse(valid_youtube_url("file:///c:/secret"))
    def test_flat_playlist(self):
        playlist = {"_type": "playlist", "entries": [
            {"id": "dQw4w9WgXcQ", "title": "One", "duration": 212},
            None,
            {"id": "9bZkp7q19f0", "title": "Two", "url": "https://www.youtube.com/watch?v=9bZkp7q19f0"},
        ]}
        videos = normalize_videos(playlist)
        self.assertEqual(len(videos), 2)
        self.assertEqual(videos[0].duration, 212)
        self.assertIn("mqdefault.jpg", videos[0].thumbnail)
        self.assertEqual(videos[1].duration, None)
    def test_single_video(self):
        info = {"id": "dQw4w9WgXcQ", "title": "A", "duration": 90}
        self.assertEqual(len(normalize_videos(info)), 1)
    def test_time_formats(self):
        self.assertEqual(parse_time("90"), 90)
        self.assertEqual(parse_time("01:30"), 90)
        self.assertEqual(parse_time("1:02:03"), 3723)
        self.assertIsNone(parse_time(""))
        self.assertEqual(format_duration(3723), "01:02:03")
        for invalid in ("01:60", "1:61:00", "-01:20", "a:b"):
            with self.assertRaises(ValueError):
                parse_time(invalid)
    def test_clip_range(self):
        self.assertEqual(clip_range("01:20", "03:45", 260), (80, 225))
        self.assertEqual(clip_range("", "", 260), (None, None))
        for s, e, dur in (("00:10", "", 50), ("20", "10", 50), ("20", "90", 50)):
            with self.assertRaises(ValueError):
                clip_range(s, e, dur)
    def test_quality(self):
        self.assertEqual(format_selector("Sadece ses (MP3)"), "bestaudio/best")
        self.assertIn("height<=1080", format_selector("1080p"))
        with self.assertRaises(ValueError):
            format_selector("whatever")
    def test_progress(self):
        self.assertEqual(percent_from_hook({"total_bytes": 200, "downloaded_bytes": 100}), 50)
        self.assertEqual(percent_from_hook({}), 0)

if __name__ == "__main__":
    unittest.main()
