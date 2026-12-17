from unittest import TestCase
from xml.etree import ElementTree

from impact_cli.graph import Index, compare
from impact_cli.syntax import parse
from impact_cli.render import render


def linked(files):
    index = Index({path: parse(path, src.encode()) for path, src in files.items()})
    index.link()
    return {k: [t for t, _, _ in edges] for k, edges in index.adj.items()}


class Resolution(TestCase):
    def test_src_imports_and_receiver_types(self):
        files = {
            "src/app/billing.py": "class Ledger:\n def post(self): pass\ndef pay(): pass",
            "tests/test_api.py": """import app.billing
from app.billing import Ledger
service = Ledger()

class Api:
    field: Ledger
    def __init__(self, ledger: Ledger):
        self.ledger: Ledger = ledger
    def charge(self, ledger: Other):
        local: Ledger = resolve()
        self.ledger.post()
        self.field.post()
        local.post()
        service.post()
        app.billing.pay()
    def unknown(self, service):
        service.post()
""",
        }
        edges = linked(files)
        self.assertEqual(
            edges["tests/test_api.py#Api.charge"],
            ["src/app/billing.py#Ledger.post"] * 4 + ["src/app/billing.py#pay"],
        )
        self.assertNotIn("tests/test_api.py#Api.unknown", edges)

    def test_duplicate_module_roots_do_not_guess(self):
        files = {
            "app/pay.py": "def charge(): pass",
            "src/app/pay.py": "def charge(): pass",
            "api.py": "from app.pay import charge\ndef api(): charge()",
        }
        self.assertNotIn("api.py#api", linked(files))

    def test_gaps_are_exhaustive_and_chains_count_both_calls(self):
        units = {
            "app.py": parse(
                "app.py",
                b"""from pathlib import Path
from internal import missing
def work():
    Path("x").read_text()
    return len(data) + missing() + unknown()
""",
            ),
            "internal.py": parse("internal.py", b"def helper(): pass"),
        }
        side = compare({}, units, sorted(units), 10)["after"]
        self.assertEqual(
            side["gap_counts"],
            {"dynamic": 1, "external_or_builtin": 2, "internal": 1, "unknown": 1},
        )
        self.assertEqual(side["unresolved"], sum(side["gap_counts"].values()))
        self.assertIn(("internal", 5, "missing"), side["nodes"]["app.py#work"]["gaps"])

    def test_ambiguous_and_dynamic_js_calls(self):
        src = b"function duplicate(){} function duplicate(){} function run(){duplicate().finish()}"
        side = compare({}, {"a.js": parse("a.js", src)}, ["a.js"], 10)["after"]
        self.assertEqual(side["gap_counts"], {"dynamic": 1, "ambiguous": 1})
        self.assertFalse(side["edges"])

    def test_empty_fastapi_path_and_dynamic_routes(self):
        unit = parse(
            "app.py",
            b"""router=APIRouter(prefix="/orders")
@router.get("")
@router.post(path="")
@router.get(runtime_path)
@router.get()
def list_orders(): pass""",
        )
        self.assertEqual(
            [name for name, _, _ in unit.functions[0].routes],
            ["GET /orders", "POST /orders"],
        )

    def test_named_export_starting_with_default(self):
        files = {
            "a.js": "export function defaultHandler() {}",
            "b.js": "import handler from './a'; function run(){handler()}",
        }
        self.assertFalse(linked(files))
        files["a.js"] = "export default function defaultHandler() {}"
        self.assertEqual(linked(files)["b.js#run"], ["a.js#defaultHandler"])

    def test_ts_optional_and_object_patterns(self):
        files = {
            "api.ts": """class Ledger { post(){} }
class Other { post(){} }
class Api {
 constructor(private ledger: Ledger) {}
 call(ledger?: Other, opts?: {service: Ledger, x: string}){
   this.ledger.post()
   ledger?.post()
   service.post()
 }
}"""
        }
        self.assertEqual(
            linked(files)["api.ts#Api.call"],
            ["api.ts#Ledger.post", "api.ts#Other.post"],
        )

    def test_spring_mapping_attributes(self):
        unit = parse(
            "Shop.kt",
            b"""@RequestMapping(produces = ["application/json"], value = "/v1")
class Shop {
 @GetMapping(produces = ["application/json"], path = ["/items"])
 fun items() = 1
 @PostMapping(consumes = ["application/json"])
 fun create() = 2
 @PutMapping(path = PATH)
 fun unknown() = 3
}""",
        )
        self.assertEqual(
            [name for fn in unit.functions for name, _, _ in fn.routes],
            ["GET /v1/items", "POST /v1"],
        )


class Presentation(TestCase):
    def test_direct_entry_has_clear_lane_and_named_tests(self):
        src = b"""@app.get("/a")
def direct(): return 1
@app.get("/b")
def indirect(): return helper()
def helper(): return 1"""
        before = {
            "api.py": parse("api.py", src),
            "tests/test_api.py": parse(
                "tests/test_api.py",
                b"from api import helper\ndef test_helper(): helper()",
            ),
        }
        after = {
            **before,
            "api.py": parse("api.py", src.replace(b"return 1", b"return 2")),
        }
        side = compare(before, after, ["api.py"], 10)["after"]
        self.assertEqual(
            side["test_callers"], {"api.py#helper": ["tests/test_api.py#test_helper"]}
        )
        svg, _ = render(side, "Proposed", "head")
        root = ElementTree.fromstring(svg)
        cards = [
            (el.attrib["data-id"], float(el[0].attrib["x"]), float(el[0].attrib["y"]))
            for el in root.findall("{*}g")
        ]
        direct = [y for k, x, y in cards if k == "api.py#direct"]
        mid = next(y for k, x, y in cards if x == 423)
        self.assertEqual(len(direct), 2)
        self.assertEqual(direct[0], direct[1])
        self.assertGreater(abs(mid - direct[0]), 108)
