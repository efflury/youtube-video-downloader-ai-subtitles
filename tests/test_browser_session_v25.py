import unittest
from core import browser_cookie_options, BROWSER_OPTIONS, strip_terminal_codes

class BrowserSessionTests(unittest.TestCase):
    def test_default_does_not_load_cookies(self):
        self.assertEqual(browser_cookie_options("Kapalı"), {})
        self.assertEqual(browser_cookie_options(""), {})

    def test_browsers_have_correct_api_tuple(self):
        for name in ("Chrome", "Edge", "Firefox", "Brave"):
            with self.subTest(browser=name):
                self.assertEqual(browser_cookie_options(name),
                                 {"cookiesfrombrowser": (name.lower(), None, None, None)})

    def test_ansi_stripping(self):
        self.assertEqual(strip_terminal_codes("\x1b[0;31mERROR\x1b[0m: verification"), "ERROR: verification")

    def test_only_known_browsers(self):
        self.assertEqual(BROWSER_OPTIONS[0], "Kapalı")
        with self.assertRaises(ValueError):
            browser_cookie_options("file:somewhere")

    def test_all_youtube_workflows_use_same_opt_in(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        app = (root / "app.py").read_text(encoding="utf-8")
        preview = (root / "preview.py").read_text(encoding="utf-8")
        subtitles = (root / "subtitles.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(app.count("**browser_cookie_options(self.browser)"), 2)
        self.assertIn("self.meta_worker = MetaWorker(url, self, browser=", app)
        self.assertIn("browser=self.browser_combo.currentText()", app)
        self.assertIn("**browser_cookie_options(self.browser)", preview)
        self.assertIn("browser=self.browser", preview)
        self.assertIn("**browser_cookie_options(browser)", subtitles)
        self.assertNotIn('cookiefile', app)
