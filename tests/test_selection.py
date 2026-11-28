"""Check the pure range helper without loading optional PySide6 in CI."""
import ast
from enum import Enum, IntEnum
from core import is_checked_state
from pathlib import Path
import unittest


class RangeSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (Path(__file__).parents[1] / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        helper = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                      and node.name == "selection_range_rows")
        code = compile(ast.Module(body=[helper], type_ignores=[]), "app.py", "exec")
        namespace = {}
        exec(code, namespace)
        cls.get_rows = staticmethod(namespace["selection_range_rows"])

    def test_forward_backward_inclusive(self):
        self.assertEqual(list(self.get_rows(1, 7, 10)), [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(list(self.get_rows(7, 1, 10)), [1, 2, 3, 4, 5, 6, 7])

    def test_shift_selection_checks_2_through_8(self):
        selected = {1}  # normal click on video 2
        selected.update(self.get_rows(1, 7, 40))  # Shift+click on video 8
        self.assertEqual(sorted(selected), list(range(1, 8)))
        self.assertEqual(len(selected), 7)

    def test_invalid_or_same_row(self):
        self.assertEqual(list(self.get_rows(2, 2, 10)), [2])
        self.assertEqual(list(self.get_rows(0, 15, 10)), [])
        self.assertEqual(list(self.get_rows(-1, 4, 10)), [])


class CheckStateTests(unittest.TestCase):
    def test_pyside_data_int_and_enum_are_both_checked(self):
        class State(Enum):
            Unchecked = 0
            Checked = 2

        class IntState(IntEnum):
            Unchecked = 0
            Checked = 2

        for checked in (2, State.Checked, IntState.Checked):
            self.assertTrue(is_checked_state(checked))
        for unchecked in (None, 0, 1, State.Unchecked, IntState.Unchecked):
            self.assertFalse(is_checked_state(unchecked))

    def test_checkbox_delegate_uses_state_normalizer(self):
        source = (Path(__file__).parents[1] / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        delegate = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                        and node.name == "VisibleCheckboxDelegate")
        uses = [node for node in ast.walk(delegate) if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name) and node.func.id == "is_checked_state"]
        # paint, mouse release, and keyboard toggle must all normalize states.
        self.assertEqual(len(uses), 3)

    def test_playlist_defaults_unchecked_and_range_selects_checked(self):
        source = (Path(__file__).parents[1] / "app.py").read_text(encoding="utf-8")
        self.assertIn("Qt.Checked if len(videos) == 1 else Qt.Unchecked", source)
        self.assertIn("self.rangeRequested.emit(self._range_anchor, row, True)", source)
        self.assertIn("self.table.viewport().update()", source)


if __name__ == "__main__":
    unittest.main()
