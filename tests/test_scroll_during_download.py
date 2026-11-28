"""Regression checks for playlist scrolling while a download is running.

These tests inspect the Qt code without requiring a display server in CI.
"""
import ast
from pathlib import Path
import unittest


SOURCE = (Path(__file__).parents[1] / "app.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


def method(class_name, method_name):
    cls = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    return next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == method_name)


class ScrollWhileDownloadingTests(unittest.TestCase):
    def test_download_does_not_disable_entire_table(self):
        # setEnabled(False) on QTableWidget disables its scrollbar too.
        self.assertNotIn("self.table.setEnabled(False)", SOURCE)
        start = ast.unparse(method("MainWindow", "_begin_download"))
        end = ast.unparse(method("MainWindow", "_on_completed"))
        self.assertIn("self._set_download_interaction(True)", start)
        self.assertIn("self._set_download_interaction(False)", end)

    def test_time_edits_lock_without_disabling_scrolling(self):
        src = ast.unparse(method("VideoSelectionTable", "setDownloadActive"))
        self.assertIn("editor.setReadOnly(self._download_active)", src)
        self.assertNotIn("setEnabled(False)", src)

    def test_clicks_and_selection_buttons_are_locked(self):
        delegate = ast.unparse(method("VisibleCheckboxDelegate", "editorEvent"))
        self.assertIn("_download_active", delegate)
        for name in ("mousePressEvent", "mouseReleaseEvent"):
            self.assertIn("_download_active", ast.unparse(method("VideoSelectionTable", name)))
        start = ast.unparse(method("MainWindow", "_set_download_interaction"))
        self.assertIn("self.all_button.setEnabled(not active)", start)
        self.assertIn("self.none_button.setEnabled(not active)", start)


if __name__ == "__main__":
    unittest.main()
