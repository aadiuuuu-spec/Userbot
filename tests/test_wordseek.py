import ast
import re
import unittest
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_wordseek_functions():
    source = (ROOT / "wordseek.py").read_text(encoding="utf-8")
    tree = ast.parse(source, filename="wordseek.py")
    wanted = {"detect_word_length", "solve_wordseek", "get_matches_from_board"}
    body = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in wanted
    ]
    namespace = {
        "re": re,
        "defaultdict": defaultdict,
        "ALL_WORDS": {"CLANG", "CLEAN", "CRANE", "PLANT"},
    }
    exec(compile(ast.Module(body=body, type_ignores=[]), "wordseek-test-functions", "exec"), namespace)
    return namespace


class FakeMessage:
    reply_markup = None
    message = ""

    def __init__(self, raw_text):
        self.raw_text = raw_text


class WordSeekTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.functions = load_wordseek_functions()

    def test_detects_explicit_word_length(self):
        msg = FakeMessage("Find the 6-letter word")
        self.assertEqual(self.functions["detect_word_length"](msg), 6)

    def test_solver_respects_green_yellow_red_and_bad_positions(self):
        solve = self.functions["solve_wordseek"]
        results = solve(
            5,
            ["C", ".", ".", ".", "."],
            {"A"},
            {"T", "E", "R"},
            {1: {"A"}},
        )
        self.assertEqual(results, ["CLANG"])

    def test_board_constraints_produce_expected_candidate(self):
        get_matches = self.functions["get_matches_from_board"]
        rows = [[
            ("green", "C"),
            ("yellow", "A"),
            ("red", "T"),
            ("absent", "E"),
            ("absent", "R"),
        ]]
        matches, green, yellow, red = get_matches(rows, 5)
        self.assertEqual(green, ["C", ".", ".", ".", "."])
        self.assertEqual(yellow, {"A"})
        self.assertEqual(red, {"T", "E", "R"})
        self.assertIn("CLANG", matches)
        self.assertNotIn("CRANE", matches)
        self.assertNotIn("CLEAN", matches)


if __name__ == "__main__":
    unittest.main()
