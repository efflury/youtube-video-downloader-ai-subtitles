"""Test close decision/control flow without requiring a graphical display.

We compile only MainWindow's close-related methods from the actual source,
then provide lightweight Qt doubles. These check the shutdown contract; a
real Windows Qt visual test is still required for palette and layout.
"""
import ast
from pathlib import Path
import types
import unittest

APP = Path(__file__).resolve().parents[1] / "app.py"


class FakeEvent:
    def __init__(self):
        self.accepted = self.ignored = False

    def accept(self):
        self.accepted = True

    def ignore(self):
        self.ignored = True


class FakeWorker:
    def __init__(self, running=True):
        self.running = running

    def isRunning(self):
        return self.running


class FakeWidget:
    def __init__(self):
        self.enabled = True
        self.text = ""

    def setEnabled(self, enabled):
        self.enabled = enabled

    def setText(self, text):
        self.text = text

    def append(self, text):
        self.text += text


class FakeMessageBox:
    Question = "question"
    YesRole = "yes"
    NoRole = "no"
    response = "no"
    created = 0
    styles = []

    def __init__(self, parent):
        type(self).created += 1
        self.buttons = {}

    def __getattr__(self, name):
        if name in ("setIcon", "setWindowTitle", "setText", "setInformativeText",
                    "setDefaultButton", "setEscapeButton"):
            return lambda *args: None
        raise AttributeError(name)

    def addButton(self, label, role):
        self.buttons[role] = object()
        return self.buttons[role]

    def setStyleSheet(self, style):
        self.styles.append(style)

    def exec(self):
        return None

    def clickedButton(self):
        return self.buttons[self.response]


class FakeTimer:
    @staticmethod
    def singleShot(milliseconds, callback):
        callback()


def actual_close_methods():
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    window_class = next(node for node in tree.body
                        if isinstance(node, ast.ClassDef) and node.name == "MainWindow")
    method_names = {"closeEvent", "_close_if_idle", "_has_active_workers"}
    methods = [node for node in window_class.body
               if isinstance(node, ast.FunctionDef) and node.name in method_names]
    assert len(methods) == len(method_names)
    compiled = compile(ast.fix_missing_locations(ast.Module(body=methods, type_ignores=[])),
                       str(APP), "exec")
    namespace = {
        "QMessageBox": FakeMessageBox,
        "QTimer": FakeTimer,
        "DIALOG_STYLE": "QMessageBox { background-color: #192335; color: #F4F7FF; }",
    }
    exec(compiled, namespace)
    return namespace


CLOSE_METHODS = actual_close_methods()


class FakeWindow:
    def __init__(self, download=True, metadata=False):
        self._close_requested = False
        self.download_worker = FakeWorker() if download else None
        self.meta_worker = FakeWorker() if metadata else None
        self.load_button = FakeWidget()
        self.start_btn = FakeWidget()
        self.cancel_btn = FakeWidget()
        self.progress_label = FakeWidget()
        self.log_view = FakeWidget()
        self.stop_requested = False
        self.closed = False
        for name in ("closeEvent", "_close_if_idle", "_has_active_workers"):
            setattr(self, name, types.MethodType(CLOSE_METHODS[name], self))

    def _cancel_download(self):
        self.stop_requested = True

    def close(self):
        self.closed = True


class CloseConfirmationTests(unittest.TestCase):
    def setUp(self):
        FakeMessageBox.created = 0
        FakeMessageBox.styles.clear()
        FakeMessageBox.response = "no"

    def test_no_keeps_downloading(self):
        window = FakeWindow()
        event = FakeEvent()
        window.closeEvent(event)
        self.assertTrue(event.ignored)
        self.assertFalse(window._close_requested)
        self.assertFalse(window.stop_requested)
        self.assertFalse(window.closed)
        self.assertEqual(FakeMessageBox.created, 1)

    def test_yes_stops_then_closes_only_after_worker_finishes(self):
        window = FakeWindow()
        FakeMessageBox.response = "yes"
        window.closeEvent(FakeEvent())
        self.assertTrue(window._close_requested)
        self.assertTrue(window.stop_requested)
        self.assertFalse(window.closed)  # do NOT destroy a running QThread
        self.assertFalse(window.start_btn.enabled)
        window.download_worker.running = False
        window._close_if_idle()
        self.assertTrue(window.closed)

    def test_repeated_close_while_stopping_does_not_prompt_twice(self):
        window = FakeWindow()
        FakeMessageBox.response = "yes"
        window.closeEvent(FakeEvent())
        window.closeEvent(FakeEvent())
        self.assertEqual(FakeMessageBox.created, 1)

    def test_close_without_worker_accepts_immediately(self):
        window = FakeWindow(download=False)
        event = FakeEvent()
        window.closeEvent(event)
        self.assertTrue(event.accepted)
        self.assertEqual(FakeMessageBox.created, 0)

    def test_metadata_completion_still_required_before_close(self):
        window = FakeWindow(download=False, metadata=True)
        FakeMessageBox.response = "yes"
        window.closeEvent(FakeEvent())
        self.assertFalse(window.closed)
        window.meta_worker.running = False
        window._close_if_idle()
        self.assertTrue(window.closed)

    def test_dialog_has_explicit_dark_style(self):
        window = FakeWindow()
        window.closeEvent(FakeEvent())
        self.assertIn("background-color", FakeMessageBox.styles[-1])
        self.assertIn("#F4F7FF", FakeMessageBox.styles[-1])


if __name__ == "__main__":
    unittest.main()
