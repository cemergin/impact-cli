import json
import unittest
from unittest.mock import patch

from impact_cli.layout import layout
from impact_cli.patches import patches
from impact_cli.render import report_files
from impact_cli.graph import compare
from impact_cli.syntax import parse


class Board(unittest.TestCase):
    def test_long_chain_with_branches_and_recursion(self):
        src = b"""@app.get('/a')
def api(): return service()
def service(): return left()+right()
def left(): return changed()
def right(): return changed()
def changed(): return downstream()
def downstream(): return changed()
"""
        data = compare({}, {"api.py": parse("api.py", src)}, ["api.py"], 20)
        side = data["after"]
        result = layout(side)
        self.assertEqual(result["levels"], 6)
        self.assertEqual(len(result["cards"]), 7)
        self.assertEqual(len(result["links"]), 8)
        self.assertEqual(sum(route is None for _, _, route in result["links"]), 1)
        self.assertEqual(result, layout(json.loads(json.dumps(side, sort_keys=True))))
        self.assertEqual(
            len(result["cards"]), len({(x, y) for _, x, y, _ in result["cards"]})
        )

    def test_diff_is_source_text_only_in_board(self):
        old = b"def amount(): return 1\n"
        new = b"def amount(): return '</script><img src=x onerror=alert(1)>'\n"
        path = "pricing #1.py"
        data = compare({path: parse(path, old)}, {path: parse(path, new)}, [path], 20)
        data.update(base="a", head="b")
        source = patches({path: (old, new)})
        self.assertEqual(source[path]["added"], 1)
        self.assertEqual(source[path]["removed"], 1)
        files = report_files(data, source)
        self.assertNotIn(b"</script><img", files["board.html"])
        self.assertIn(b"onerror=alert", files["board.html"])
        for name, raw in files.items():
            if name != "board.html":
                self.assertNotIn(b"onerror=alert", raw)
        self.assertEqual(files, report_files(data, source))

    def test_added_removed_and_no_newline(self):
        cases = {
            "new": (b"", b"new"),
            "gone": (b"gone\n", b""),
            "binary": (b"\0", b"a"),
            "bad": (b"\xff", b"b"),
            "empty": (b"", b""),
        }
        diffs = patches(cases)
        self.assertEqual(diffs["new"]["hunks"], [[0, 1, ["+new"]]])
        self.assertEqual(diffs["gone"]["hunks"], [[1, 0, ["-gone\n"]]])
        self.assertEqual(diffs["empty"]["hunks"], [])
        self.assertIn("notice", diffs["binary"])
        self.assertIn("notice", diffs["bad"])

    def test_no_huge_payload(self):
        with patch("impact_cli.patches.MAX_PATCH_BYTES", 10):
            self.assertIn("notice", patches({"x": (b"", b"a" * 500)})["x"])
