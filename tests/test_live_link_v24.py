import unittest
from core import normalize_input_url, is_playlist_input, normalize_videos

class LiveLinkTests(unittest.TestCase):
    def test_live_share_link(self):
        self.assertEqual(
            normalize_input_url('https://www.youtube.com/live/ZkLc4-adodg?si=Gr2qAJVV88pn6_cT'),
            'https://www.youtube.com/watch?v=ZkLc4-adodg'
        )
    def test_live_playlist_preserved(self):
        self.assertEqual(
            normalize_input_url('https://www.youtube.com/live/ZkLc4-adodg?list=PL123&si=xxx'),
            'https://www.youtube.com/watch?v=ZkLc4-adodg&list=PL123'
        )
        self.assertTrue(is_playlist_input('https://www.youtube.com/watch?v=ZkLc4-adodg&list=PL123'))
    def test_single_video_not_playlist(self):
        self.assertFalse(is_playlist_input('https://www.youtube.com/live/ZkLc4-adodg?si=abc'))
        self.assertFalse(is_playlist_input('https://www.youtube.com/watch?v=ZkLc4-adodg'))
        self.assertTrue(is_playlist_input('https://www.youtube.com/playlist?list=PL123'))
    def test_unknown_url_unmodified(self):
        self.assertEqual(normalize_input_url('https://www.youtube.com/@channel/live'), 'https://www.youtube.com/@channel/live')
        self.assertEqual(normalize_input_url('https://evil.example/live/ZkLc4-adodg'), 'https://evil.example/live/ZkLc4-adodg')
    def test_video_metadata_still_lists(self):
        self.assertEqual(len(normalize_videos({'id':'ZkLc4-adodg','title':'Live archive'})),1)
