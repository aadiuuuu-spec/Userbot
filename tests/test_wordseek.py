import ast
import re
import unittest
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_wordseek_functions():
    source = (ROOT / "wordseek.py").read_text(encoding="utf-8")
    tree = ast.parse(source, filename="wordseek.py")
    wanted = {
        "_button_text_rows",
        "detect_word_length",
        "_extract_status_tokens",
        "extract_from_raw_bytes",
        "solve_wordseek",
        "get_matches_from_board",
    }
    body = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in wanted
    ]
    namespace = {
        "re": re,
        "Counter": Counter,
        "defaultdict": defaultdict,
        "ALL_WORDS": {"CLANG", "CLEAN", "CRANE", "PLANT", "ALLOT", "APPLE", "BANAL"},
        "_WORD_FREQUENCY": Counter("ETAOINSHRDLU"),
        "MIN_LENGTH": 3,
        "MAX_LENGTH": 7,
        "STATUS_GREEN": {"correct", "match", "green"},
        "STATUS_YELLOW": {"yellow", "present", "misplaced", "wrong_position"},
        "STATUS_RED": {"absent", "red", "wrong", "gray", "grey"},
        "ALL_STATUSES": {
            "correct", "match", "green", "yellow", "present",
            "misplaced", "wrong_position", "absent", "red",
            "wrong", "gray", "grey",
        },
    }
    exec(compile(ast.Module(body=body, type_ignores=[]), "wordseek-tests", "exec"), namespace)
    return namespace


class FakeMessage:
    reply_markup = None
    message = ""

    def __init__(self, raw_text="", payload=b""):
        self.raw_text = raw_text
        self.payload = payload

    def __bytes__(self):
        return self.payload


class WordSeekTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fn = load_wordseek_functions()

    def test_detects_explicit_word_length(self):
        msg = FakeMessage("Find the 6-letter word")
        self.assertEqual(self.fn["detect_word_length"](msg), 6)

    def test_does_not_guess_four_letters_when_unknown(self):
        msg = FakeMessage("A game board without length")
        self.assertEqual(self.fn["detect_word_length"](msg), 0)

    def test_explicit_length_hint_handles_empty_first_board(self):
        msg = FakeMessage("New game")
        rows, length = self.fn["extract_from_raw_bytes"](msg, length_hint=5)
        self.assertEqual(rows, [])
        self.assertEqual(length, 5)

    def test_extracts_status_tokens_from_original_callback_shape(self):
        payload = (
            b"button:green:C button:yellow:A button:red:T "
            b"button:absent:E button:absent:R"
        )
        msg = FakeMessage("5-letter word", payload)
        rows, length = self.fn["extract_from_raw_bytes"](msg)
        self.assertEqual(length, 5)
        self.assertEqual(rows, [[
            ("green", "C"), ("yellow", "A"), ("red", "T"),
            ("absent", "E"), ("absent", "R"),
        ]])

    def test_solver_respects_green_yellow_red_and_positions(self):
        solve = self.fn["solve_wordseek"]
        results = solve(
            5,
            ["C", ".", ".", ".", "."],
            Counter({"A": 1, "C": 1}),
            {"T": 0, "E": 0, "R": 0},
            {1: {"A"}},
        )
        self.assertIn("CLANG", results)
        self.assertNotIn("CRANE", results)
        self.assertNotIn("CLEAN", results)

    def test_board_constraints(self):
        rows = [[
            ("green", "C"),
            ("yellow", "A"),
            ("red", "T"),
            ("absent", "E"),
            ("absent", "R"),
        ]]
        matches, green, yellow, red = self.fn["get_matches_from_board"](rows, 5)
        self.assertEqual(green, ["C", ".", ".", ".", "."])
        self.assertEqual(yellow, {"A"})
        self.assertEqual(red, {"T", "E", "R"})
        self.assertIn("CLANG", matches)
        self.assertNotIn("CRANE", matches)
        self.assertNotIn("CLEAN", matches)

    def test_duplicate_letter_feedback_sets_maximum_count(self):
        rows = [[
            ("yellow", "A"),
            ("red", "O"),
            ("red", "A"),
            ("red", "T"),
            ("red", "S"),
        ]]
        matches, _, _, _ = self.fn["get_matches_from_board"](rows, 5)
        # One yellow plus one grey A caps the answer at one A.
        self.assertNotIn("BANAL", matches)


if __name__ == "__main__":
    unittest.main()
