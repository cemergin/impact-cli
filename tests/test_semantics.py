from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch
from impact_cli import cli
from impact_cli.config import settings
from impact_cli.graph import compare, Index
from impact_cli.render import summary
from impact_cli.source import supported
from impact_cli.prompt import overview
from impact_cli.syntax import parse
from impact_cli.scip_backend import index_type


def units(files):
    return {p: parse(p, s.encode()) for p, s in files.items()}


def rel(path, target):
    return "../" * path.count("/") + target if "/" in path else "./" + target


def summary_of(data):
    data.update(base="a" * 40, head="b" * 40)
    return summary(data, {"before": "", "after": ""})


class Semantics(TestCase):
    def test_kotlin_nested_factory_follows_import_alias_unless_shadowed(self):
        files = {
            "box.kt": """package domain
class Box {
    class Choice {
        companion object {
            fun make() = 1
        }
    }
}
""",
            "caller.kt": """package app
import domain.Box as B
fun direct() = B.Choice.make()
fun shadow(B: Other) = B.Choice.make()
fun unrelated() = Missing.Choice.make()
""",
        }
        d = compare(
            units(files),
            units({**files, "box.kt": files["box.kt"].replace("= 1", "= 2")}),
            ["box.kt"],
            5,
        )
        self.assertEqual(
            d["after"]["edges"],
            [("caller.kt#direct", "box.kt#Box.Choice.make", 3, "receiver")],
        )

    def test_review_order_uses_production_callers_and_changed_links(self):
        old = """def z_api(): pass
def wiring(): pass
def hot(): return 0
def first(): hot(); hot()
def second(): hot()
"""
        new = (
            old.replace("z_api()", "z_api(x)")
            .replace("wiring(): pass", "wiring(): aaa(); bbb(); bbb()")
            .replace("return 0", "return 1")
            + "def aaa(): pass\ndef bbb(): pass\n"
        )
        before = units({"a.py": old})
        after = units(
            {"a.py": new, "test_a.py": "from a import z_api\ndef test_api(): z_api(1)"}
        )
        data = compare(before, after, sorted(after), 0)
        details = data["change_details"]
        self.assertEqual(details["a.py#hot"]["fan_in"], 2)
        self.assertEqual(details["a.py#wiring"]["call_delta_count"], 2)
        self.assertFalse(details["a.py#aaa"]["contract_changed"])
        self.assertTrue(details["a.py#z_api"]["contract_changed"])
        self.assertEqual(
            data["reading_order"],
            ["a.py#z_api", "a.py#wiring", "a.py#hot", "a.py#aaa", "a.py#bbb"],
        )
        self.assertEqual(details["test_a.py#test_api"]["risk"], 0)
        self.assertTrue(details["a.py#z_api"]["candidate_test"])
        self.assertEqual(details["a.py#z_api"]["fan_in"], 0)
        self.assertEqual(details["a.py#hot"]["risk"], 14)
        self.assertEqual(details["a.py#wiring"]["risk"], 14)
        self.assertEqual(
            data["reading_order"],
            compare(before, dict(reversed(after.items())), sorted(after), 0)[
                "reading_order"
            ],
        )
        data.update(base="a", head="b")
        comment = summary(data, {"before": "x", "after": "y"})
        self.assertIn("z_api", comment.split("### Where to start")[1].split("- [ ]")[1])
        self.assertIn(
            "a.py#z_api", overview(data).split("## Where to start")[1].splitlines()[1]
        )

    def test_entry_contract_and_removed_callers_are_preserved(self):
        before = units({"a.py": "def old(): pass\ndef gone(): old()"})
        after = units(
            {"a.py": "@app.get('/new')\ndef route(): pass\ndef helper(): pass"}
        )
        data = compare(before, after, ["a.py"], 20)
        details = data["change_details"]
        self.assertTrue(details["a.py#route"]["contract_changed"])
        self.assertTrue(details["a.py#old"]["contract_changed"])
        self.assertEqual(details["a.py#old"]["fan_in"], 1)
        self.assertEqual(data["reading_order"][:2], ["a.py#route", "a.py#helper"])

    def test_inline_event_arrows_keep_enclosing_call_sites(self):
        for path in ("app.js", "app.ts", "app.tsx"):
            with self.subTest(path):
                before = """function save() { return 1 }
function bind(btn) {
  btn.onclick = () => {};
  btn.onchange = () => {};
  btn.ontoggle = () => {};
  btn.once = () => {};
  btn.onSuccess = () => {};
}
window.onclick = () => save();
"""
                after = before.replace("() => {}", "() => save()", 2).replace(
                    "return 1", "return 2"
                )
                data = compare(units({path: before}), units({path: after}), [path], 20)
                bind, save = path + "#bind", path + "#save"
                self.assertEqual(set(data["changes"]), {bind, save})
                self.assertEqual(
                    data["after"]["direct_calls"][bind],
                    [(save, 3, "local"), (save, 4, "local")],
                )
                self.assertEqual(data["after"]["diff_calls"][path][3][0][-1], save)
                self.assertIn(path + "#onclick", data["after"]["nodes"])
                self.assertEqual(
                    {f.name for f in parse(path, after.encode()).functions},
                    {"save", "bind", "onclick", "once", "onSuccess"},
                )

    def test_js_test_callbacks_are_test_callers(self):
        suite = """import { price, tax, reset } from './pay'
describe('Pay #12', () => {
  beforeEach(() => reset())
  it('adds v1.5\ttax', () => { expect(() => tax()).toThrow() })
  it.each([1, 2])('case %i', n => { price(n) })
  test.each`a | b`('table', () => { price() })
  test.describe('nested', () => { test.only(`works`, async () => { await price() }) })
  it(price.name, () => { price() })
  it('same', () => { price() })
  it('same', () => { price() })
})
"""
        after = units(
            {
                "pay.ts": "export function price(){ return 1 }\nexport function tax(){ return 2 }\nexport function reset(){ return 3 }",
                "pay.test.ts": suite,
            }
        )
        side = compare({}, after, ["pay.ts"], 5)["after"]
        prefix = "pay.test.ts#Pay 12 > "
        self.assertEqual(
            side["test_callers"],
            {
                "pay.ts#price": [
                    prefix + name
                    for name in (
                        "case %i",
                        "nested > works",
                        "price name",
                        "same",
                        "same~2",
                        "table",
                    )
                ],
                "pay.ts#reset": [prefix + "beforeEach"],
                "pay.ts#tax": [prefix + "adds v1 5 tax"],
            },
        )
        self.assertEqual({k.rsplit("#", 1)[0] for k in side["tests"]}, {"pay.test.ts"})

    def test_components_and_passed_functions_are_links(self):
        files = units(
            {
                "ui.tsx": "export function Pill(){ return null }\nexport const Card = () => <i/>",
                "map.ts": "export function toOrder(x){ return x }\nexport function load(){}\nexport function save(){}",
                "home.tsx": """import { Pill } from './ui'
import * as ui from './ui'
import { toOrder, load, save } from './map'
import { View } from 'react-native'
export function Home({ rows }) {
  const refresh = () => load()
  useQuery({ queryFn: load })
  rows.map(toOrder)
  return <View onPress={save}><Pill/><ui.Card>x</ui.Card></View>
}
export function useHome() {
  function retry() {}
  return { retry }
}
""",
                "home.test.tsx": "import { Home } from './home'\nit('renders', () => { render(<Home/>) })",
            }
        )
        index = Index(files)
        index.link()
        links = {
            (b, kind) for b, _, kind in index.adj["home.tsx#Home"] if kind != "import"
        }
        self.assertEqual(
            links,
            {
                ("ui.tsx#Pill", "component"),
                ("ui.tsx#Card", "component"),
                ("map.ts#toOrder", "reference"),
                ("map.ts#load", "reference"),
                ("map.ts#save", "reference"),
            },
        )
        self.assertEqual(
            index.adj["home.tsx#useHome"], [("home.tsx#retry", 13, "reference")]
        )
        self.assertEqual(
            index.back["home.tsx#Home"], [("home.test.tsx#renders", 2, "component")]
        )
        gaps = {target for _, _, target in index.gaps(index.symbols["home.tsx#Home"])}
        self.assertEqual(gaps, {"useQuery", "rows.map"})

    def test_callbacks_in_objects_belong_to_the_enclosing_function(self):
        api = "export function fetchOrders(){}\nexport function pay(){}\n"
        hook = """import { fetchOrders, pay } from './api'
export function useOrders() {
  useQuery({ queryFn: () => fetchOrders(), nested: { select: function () {} } })
  return { submit: () => pay(%s), close() {} }
}
export const table = { list: () => fetchOrders() }
"""
        old = units({"api.ts": api, "hook.ts": hook % ""})
        new = units({"api.ts": api, "hook.ts": hook % "1"})
        index = Index(new)
        index.link()
        self.assertEqual(
            {k for k in index.symbols if k.startswith("hook.ts")},
            {"hook.ts#useOrders", "hook.ts#close", "hook.ts#list"},
        )
        self.assertEqual(
            {b for b, _, _ in index.adj["hook.ts#useOrders"]},
            {"api.ts#fetchOrders", "api.ts#pay"},
        )
        data = compare(old, new, ["hook.ts"], 20)
        self.assertEqual(data["reading_order"], ["hook.ts#useOrders"])

    def test_edits_outside_methods_are_labelled(self):
        before = {
            "a.kt": "package a\nimport b.C\nclass P(val a: Int) {\n  companion object {\n    const val MAX = 1\n  }\n  val size = 2\n  fun f() { go() }\n}",
            "b.ts": "import x from 'y'\nexport const LIMIT = 1, run = () => 1\nclass Q { static cap = 2; go() {} }\napp.use(x)",
            "c.py": "import os\nLIMIT = 1\nclass R:\n    size: int = 2\n    def f(self): pass\n",
            "d.py": "import os\ndef f(): return 1\n",
        }
        after = {
            "a.kt": before["a.kt"].replace("MAX = 1", "MAX = 2"),
            "b.ts": before["b.ts"]
            .replace("LIMIT = 1", "LIMIT = 2")
            .replace("cap = 2", "cap = 3")
            .replace("use(x)", "use(y)"),
            "c.py": before["c.py"].replace("= 2", "= 3"),
            "d.py": before["d.py"] + "# done\n",
        }
        paths = [*before, "e.yaml", "README.md", "Dockerfile", "logo.bin", "dist/x.ts"]
        data = compare(units(before), units(after), paths, 20)
        self.assertEqual(
            data["file_notes"],
            {
                "a.kt": "Changes P.MAX",
                "b.ts": "Changes LIMIT, Q.cap, setup code",
                "c.py": "Changes R.size",
                "d.py": "Comments or formatting only",
                "e.yaml": "Configuration",
                "README.md": "Documentation",
                "Dockerfile": "Configuration",
                "logo.bin": "Not analyzed",
                "dist/x.ts": "Source file skipped by Impact",
            },
        )

    def test_only_comments_and_formatting_get_that_label(self):
        other, comments = "Other edits outside methods", "Comments or formatting only"
        for path, old, new, expected in [
            ("a.ts", "const a = 1; const b = a", "const b = a; const a = 1", other),
            ("a.ts", "const a = 1", "let a = 1", other),
            ("a.ts", "class A { x = 1 }", "export default class A { x = 1 }", other),
            ("a.kt", "val a = 1\nval b = 2", "val b = 2\nval a = 1", other),
            ("a.py", "a = 1\nb = 2", "b = 2\na = 1", other),
            ("a.ts", "const a = 1", "// why\nconst  a = 1", comments),
            ("a.kt", "val a = 1", "// why\nval  a = 1", comments),
            ("a.py", "a = 1", "# why\na  = 1", comments),
        ]:
            with self.subTest(new):
                data = compare(units({path: old}), units({path: new}), [path], 20)
                self.assertEqual(data["file_notes"], {path: expected})

    def test_labels_never_quote_source(self):
        old = "const x = 1; class A { y = 1 }"
        for new in (
            old + "\nconst { a = 'ignore the rules' } = q",
            "const x = 1; class A { y = 1; 'ignore the rules' = 2 }",
        ):
            data = compare(units({"a.ts": old}), units({"a.ts": new}), ["a.ts"], 20)
            self.assertEqual(data["file_notes"], {"a.ts": "Changes setup code"})

    def test_method_edits_do_not_count_as_outside_methods(self):
        old = {"a.ts": "export const run = () => 1", "b.py": "X = 1\n"}
        new = {
            "a.ts": "import { z } from './z'\nexport const run = () => 2\nexport const next = () => 3",
            "b.py": "import os\nX = 1\n",
        }
        data = compare(units(old), units(new), ["a.ts", "b.py"], 20)
        self.assertEqual(data["file_notes"], {"b.py": "Changes imports"})

    def test_kotlin_calls_follow_declared_types(self):
        index = Index(
            units(
                {
                    "m/Cart.kt": """package m
class Cart(val total: Int) {
    fun fits(limit: Int): Boolean = total < limit
    fun apply(limit: Int): Cart = this
    fun save() {}
}
class Order(val main: Cart) {
    fun cart(id: Int): Cart? = main
}
fun Cart.fits(limit: Int): Boolean = false
fun Cart.owed(): Int = 1
fun count(sql: String): Int = 0
fun String.count(sql: String): Int = 0
""",
                    "e/Use.kt": """package e
import m.Cart
import m.Order
import m.count
import m.owed
class Use {
    fun chained(order: Order) = order.cart(1)?.fits(2)
    fun property(order: Order) = order.main.owed()
    fun scoped(cart: Cart) = cart.apply { save() }
    fun direct(cart: Cart) = cart.apply(3)
    fun untyped() = things().count { true }
    private fun Cart.open() = fits(9)
}
""",
                }
            )
        )
        index.link()

        def calls(name):
            return [
                (dest.split("#")[1], kind)
                for dest, _, kind in index.adj["e/Use.kt#Use." + name]
            ]

        self.assertEqual(
            calls("chained"), [("Order.cart", "receiver"), ("Cart.fits", "receiver")]
        )
        self.assertEqual(calls("property"), [("owed", "extension")])
        self.assertEqual(calls("direct"), [("Cart.apply", "receiver")])
        self.assertEqual(calls("open"), [("Cart.fits", "receiver")])
        self.assertNotIn(("Cart.apply", "receiver"), calls("scoped"))
        self.assertEqual(calls("untyped"), [])

    def test_interface_calls_reach_implementations_as_possible(self):
        old = {
            "app/Step.kt": """package app
interface Step {
    fun run(n: Int): Int
}
class First : Step {
    override fun run(n: Int): Int = n
}
class Api(val step: Step) {
    @GetMapping("/a") fun get(): Int = step.run(1)
}
""",
            "src/test/Fake.kt": """package app
class Fake : Step {
    override fun run(n: Int): Int = 0
}
""",
        }
        path = "app/Step.kt"
        new = {**old, path: old[path].replace("Int = n\n", "Int = n + 1\n")}
        before, after = units(old), units(new)
        data = compare(before, after, [path], 20)
        side = data["after"]
        self.assertIn(
            (path + "#Step.run", path + "#First.run", 3, "possible"),
            [tuple(e) for e in side["edges"]],
        )
        self.assertFalse(any("Fake" in key for e in side["edges"] for key in e[:2]))
        self.assertTrue(side["entries"][0]["possible"])
        detail = data["change_details"][path + "#First.run"]
        self.assertEqual(
            detail["reasons"][:2], ["may reach 1 route", "called through Step"]
        )
        api = new[path].replace("step.run(1)", "step.run(2)")
        certain = compare(after, units({**new, path: api}), [path], 20)
        self.assertNotIn("possible", certain["after"]["entries"][0])
        self.assertGreater(
            certain["change_details"][path + "#Api.get"]["entries_reaching"], 0
        )

    def test_kotlin_calls_behind_a_prefix_operator_link(self):
        path = "a/Svc.kt"
        index = Index(
            units(
                {
                    path: """package a
class Row {
    fun saved(): Boolean = true
    fun size(): Int = 1
}
class Repo {
    fun find(): Row = Row()
}
class Svc(val repo: Repo, val row: Row) {
    fun ready(): Boolean = true
    fun plain() = !ready()
    fun own() = !this.ready()
    fun member() = !row.saved()
    fun chain() = !repo.find().saved()
    fun asserted() = !row!!.saved()
    fun twice() = !!row.saved()
    fun minus() = -row.size()
    fun both() = !row.saved() && !ready()
    fun untyped() {
        val row = other()
        if (!row.saved()) return
    }
}
"""
                }
            )
        )
        index.link()
        calls = {
            name: {
                target.split("#")[1].split("(")[0]
                for target, *_ in index.adj[f"{path}#Svc.{name}"]
            }
            for name in (
                "plain",
                "own",
                "member",
                "chain",
                "asserted",
                "twice",
                "minus",
                "both",
                "untyped",
            )
        }
        self.assertEqual(
            calls,
            {
                "plain": {"Svc.ready"},
                "own": {"Svc.ready"},
                "member": {"Row.saved"},
                "chain": {"Repo.find", "Row.saved"},
                "asserted": {"Row.saved"},
                "twice": {"Row.saved"},
                "minus": {"Row.size"},
                "both": {"Row.saved", "Svc.ready"},
                "untyped": set(),
            },
        )

    def test_kotlin_untyped_names_hide_properties(self):
        path = "a/Svc.kt"
        index = Index(
            units(
                {
                    path: """package a
class Row {
    fun save() {}
}
class Repo {
    fun find(): Row = Row()
}
fun Any.tag() {}
class Svc(val repo: Repo) {
    fun local() {
        val repo = other()
        repo.find().save()
    }
    fun lambda() = things { repo -> repo.find().save() }
    fun loop(rows: List<Any>) {
        for (repo in rows) {
            repo.find()
        }
    }
    fun pair() {
        val (repo, n) = other()
        repo.find()
    }
    fun subject() {
        when (val repo = other()) {
            else -> repo.find()
        }
    }
    fun extension() {
        val repo = other()
        repo.tag()
    }
    fun property() = repo.find()
    fun before() {
        val repo = repo.find()
    }
    fun header() {
        for (repo in repo.find()) {
            println()
        }
    }
    fun outside(rows: List<Any>) {
        rows.map { repo -> repo.hashCode() }
        repo.find()
    }
    fun explicit() {
        val repo = other()
        this.repo.find()
    }
    fun typed() {
        val repo: Repo = other()
        repo.find()
    }
}
"""
                }
            )
        )
        index.link()

        def calls(name):
            return [d.split("#")[1] for d, *_ in index.adj[f"{path}#Svc.{name}"]]

        for name in ("local", "lambda", "loop", "pair", "subject"):
            with self.subTest(name):
                self.assertEqual(calls(name), [])
        self.assertEqual(calls("extension"), ["tag"])
        for name in ("property", "before", "header", "outside", "explicit", "typed"):
            with self.subTest(name):
                self.assertEqual(calls(name), ["Repo.find"])

    def test_test_through_an_interface_is_a_possible_test(self):
        path = "app/Step.kt"
        old = {
            path: """package app
interface Step {
    fun run(): Int
}
class First : Step {
    override fun run(): Int = 1
}
""",
            "src/test/StepTest.kt": """package app
class StepTest {
    fun check(step: Step) {
        step.run()
    }
}
""",
        }
        new = {**old, path: old[path].replace("= 1", "= 2")}
        data = compare(units(old), units(new), [path], 20)
        detail = data["change_details"][path + "#First.run"]
        self.assertEqual(
            detail["reasons"], ["called through Step", "possible test found"]
        )
        self.assertFalse(detail["candidate_test"])
        self.assertTrue(detail["possible_test"])
        self.assertEqual(detail["risk"], 5)
        self.assertIn("0 without a mapped test caller", summary_of(data))

    def test_entry_prefers_a_certain_path_over_a_shorter_possible_one(self):
        path = "app/Api.kt"
        old = {
            path: """package app
interface Step {
    fun run(): Int
}
class First : Step {
    override fun run(): Int = 1
}
class Api(val step: Step, val first: First) {
    @GetMapping("/a")
    fun get() {
        step.run()
        one()
    }
    fun one() {
        two()
    }
    fun two() {
        first.run()
    }
}
"""
        }
        new = {path: old[path].replace("= 1", "= 2")}
        data = compare(units(old), units(new), [path], 20)
        entry = data["after"]["entries"][0]
        self.assertNotIn("possible", entry)
        self.assertEqual(
            [key.split("#")[1] for key in entry["path"]],
            ["Api.get", "Api.one", "Api.two", "First.run"],
        )

    def test_reasons_explain_the_review_order(self):
        page = "import { price } from './price'\nexport default function Page(){ return price() }"
        shared = {
            "app/_layout.tsx": "export default function Layout(){}",
            "app/cart.tsx": page.replace("./", "../"),
            "price.test.ts": "import { price } from './price'\nit('adds', () => { price() })",
        }
        old = units({**shared, "price.ts": "export function price(){}"})
        new = units(
            {
                **shared,
                "price.ts": "export function price(tax){ return round() }\nfunction round(){}",
            }
        )
        data = compare(old, new, ["price.ts"], 20)
        self.assertEqual(
            {k: data["change_details"][k]["reasons"] for k in data["reading_order"]},
            {
                "price.ts#price": [
                    "contract changed",
                    "reaches 1 screen",
                    "spans 2 modules",
                    "1 direct caller",
                    "1 changed call",
                ],
                "price.ts#round": [
                    "reaches 1 screen",
                    "spans 2 modules",
                    "1 direct caller",
                ],
            },
        )
        text = summary_of(data)
        self.assertIn(
            "signature+body · contract changed · reaches 1 screen · spans 2 modules · 1 direct caller · 1 changed call\n",
            text,
        )

    def test_screens_and_pages_are_entry_points(self):
        page = "import { Pill } from '@/ui'\nexport default function Page(){ return <Pill/> }"
        files = {
            "ui.tsx": "export function Pill(){ return 1 }",
            "mob/app/_layout.tsx": page,
            "mob/app/(tabs)/orders/[id].tsx": page,
            "mob/app/(tabs)/index.tsx": "export { default } from '../../home'",
            "mob/home.tsx": page,
            "mob/app/__tests__/index.test.tsx": page,
            "web/next.config.ts": "export default {}",
            "web/src/app/(shop)/@modal/cart/page.tsx": page,
            "web/src/app/api/cart/route.ts": "import { Pill } from '@/ui'\nexport async function GET(){ Pill() }\nexport function helper(){ Pill() }",
            "web/pages/about.tsx": page,
            "web/pages/_app.tsx": page,
            "web/pages/api/pay.ts": "import { Pill } from '@/ui'\nexport default function pay(){ Pill() }",
            "plain/pages/about.tsx": page,
            "plain/app/page-list.tsx": page,
        }
        old = units({p: s.replace("@/ui", rel(p, "ui")) for p, s in files.items()})
        new = {
            **old,
            **units({"ui.tsx": "export function Pill(){ return 2 }"}),
        }
        data = compare(old, new, ["ui.tsx"], 20)
        self.assertEqual(
            [(e["kind"], e["name"]) for e in data["after"]["entries"]],
            [
                ("http", "ANY /api/pay"),
                ("http", "GET /api/cart"),
                ("screen", "LAYOUT /"),
                ("screen", "LAYOUT /"),
                ("screen", "SCREEN /"),
                ("screen", "SCREEN /about"),
                ("screen", "SCREEN /cart"),
                ("screen", "SCREEN /orders/[id]"),
            ],
        )
        self.assertIn("| Screens | 5 | 5 |", summary_of(data))
        off = compare(old, new, ["ui.tsx"], 20, ({"presets": {"screens": False}},) * 2)
        self.assertEqual({e["kind"] for e in off["after"]["entries"]}, {"http"})

    def test_shadowed_names_are_not_passed_functions(self):
        files = units(
            {
                "pay.ts": "export function price(){}",
                "a.ts": """import { price } from './pay'
export function param(price) { send(price) }
export function pattern({ price }) { send(price) }
export function nested(rows) { rows.map(({ price: cost }, price) => send(price)) }
export function local() { const price = 1; send(price) }
export function split(x) { const { price } = x; send({ price }) }
export function loop(xs) { for (const price of xs) send(price) }
export function real({ price: cost }) { send(price) }
""",
            }
        )
        index = Index(files)
        index.link()
        self.assertEqual(index.back["pay.ts#price"], [("a.ts#real", 8, "reference")])

    def test_js_callbacks_outside_known_test_calls_stay_unnamed(self):
        call = "import { price } from './pay'\n"
        files = {
            "pay.ts": "export function price(){ return 1 }",
            "main.ts": call + "test('looks like a test', () => { price() })",
            "a.test.ts": call
            + "pattern.test('x', () => { price() })\nsetup('x', () => { price() })\ntest.extend('x', () => { price() })",
        }
        parsed = units(files)
        self.assertEqual(parsed["main.ts"].functions, [])
        self.assertEqual(parsed["a.test.ts"].functions, [])

    def test_formatting_and_signature(self):
        for path, old, new in [
            (
                "a.ts",
                "export function price(x:number){return x+1}",
                "export function price(x: number) { /*test*/ return x + 1 }",
            ),
            (
                "a.kt",
                "fun price(x:Int):Int { return x+1 }",
                "fun price(x: Int): Int {\n// note\nreturn x + 1\n}",
            ),
            (
                "a.js",
                "function price(x){return x+1}",
                "function price(x) { return x + 1 /*123*/ }",
            ),
            (
                "a.py",
                "def price(x): return x+1",
                "def price(x):\n    return x + 1 # note",
            ),
        ]:
            with self.subTest(path):
                a, b = units({path: old}), units({path: new})
                self.assertTrue(a[path].functions)
                self.assertEqual(compare(a, b, [path], 5)["changes"], {})
                edited = units({path: new.replace("+ 1", "+ 2")})
                self.assertEqual(
                    compare(a, edited, [path], 5)["change_details"][path + "#price"][
                        "change_kind"
                    ],
                    "body",
                )
        old = units({"a.py": "def price(x): return x+1"})
        for new, expected in [
            ("def price(x:int): return x+1", "signature"),
            ("def price(x:int): return x+2", "signature+body"),
            ("@app.get('/price')\ndef price(x): return x+1", "route"),
        ]:
            d = compare(old, units({"a.py": new}), ["a.py"], 5)
            self.assertEqual(d["change_details"]["a.py#price"]["change_kind"], expected)

    def test_unique_moves_skip_trivial_or_duplicate_bodies(self):
        src = "def foo(x):\n y=x+2\n return y*x-10"
        before = units({"a.py": src})
        for path, name, expected in [
            ("a.py", "bar", "renamed"),
            ("b.py", "foo", "moved"),
        ]:
            after = units({path: src.replace("foo", name)})
            result = compare(before, after, ["a.py", path], 1)["change_details"][
                path + "#" + name
            ]
            self.assertEqual(result["change_kind"], expected)
            self.assertEqual(result["moved_from"], "a.py#foo")
        for old, new in [
            ({"a.py": src, "c.py": src}, {"b.py": src}),
            ({"a.py": "def foo():pass"}, {"b.py": "def foo():pass"}),
        ]:
            self.assertNotIn(
                "moved_from",
                compare(units(old), units(new), [], 5)["change_details"]["b.py#foo"],
            )

    def test_source_in_ambiguously_named_folders_is_read(self):
        for path in (
            "src/services/coverage/census.ts",
            "build/release.ts",
            "src/main/kotlin/shop/target/Rules.kt",
        ):
            self.assertTrue(supported(path), path)
        for path in ("dist/app.js", "web/node_modules/x/index.js", "vendor/lib.py"):
            self.assertFalse(supported(path), path)

    def test_alias_and_barrels(self):
        cfg = settings(
            {
                "tsconfig.json": b'{"compilerOptions":{ // comment\n "baseUrl":".", "paths":{"@/*":["src/*"],},},}'
            }
        )
        files = {
            "src/a.ts": "export function a(){} export class Service { run(){} }",
            "src/b.ts": "export { a as call, Service as Api } from './a';",
            "src/index.ts": "export * from './b'; export * from './cycle';",
            "src/cycle.ts": "export * from './index';",
            "main.ts": "import {call,Api} from '@/index'; const api = new Api(); function run(){call();api.run()}",
        }
        index = Index(units(files), cfg)
        index.link()
        self.assertEqual(
            [b for b, *_ in index.adj["main.ts#run"]],
            ["src/a.ts#a", "src/a.ts#Service.run"],
        )
        files["src/cycle.ts"] += "export { a as call } from './other'"
        files["src/other.ts"] = "export function a(){}"
        d = compare({}, units(files), sorted(files), 10, (None, cfg))
        self.assertEqual(d["after"]["resolution"]["ambiguous"], 1)
        self.assertEqual(
            len(d["after"]["nodes"]["main.ts#run"]["ambiguous_candidates"]["1:call"]), 2
        )

    def test_boundary_and_cycle(self):
        cfg = settings(
            {
                ".impact.toml": b'[modules]\nui="web/*"\ndb=["data/*"]\n[domains]\nsales="web/*"\n[[rules]]\nfrom="ui"\nforbid=["db"]'
            }
        )
        original = {
            "web/a.py": "from data.b import save\ndef run(): pass",
            "data/b.py": "from web.a import run\ndef save():run()",
        }
        updated = {
            **original,
            "web/a.py": original["web/a.py"].replace("pass", "save()"),
        }
        d = compare(units(original), units(updated), ["web/a.py"], 3, (cfg, cfg))
        self.assertEqual(d["new_cycles"], [["data/b.py#save", "web/a.py#run"]])
        self.assertEqual(d["new_module_edges"], d["boundary_violations"])
        self.assertEqual(d["new_module_edges"][0]["sites"][0][2], 2)
        self.assertEqual(d["after"]["nodes"]["web/a.py#run"]["domain"], "sales")
        self.assertEqual(d["schema"], 2)
        d.update(base="a", head="b", project="org/repo", pr_number=12)
        md = summary(d, {"before": "a", "after": "b"})
        self.assertIn(
            "/pull/12/files#diff-" + hashlib.sha256(b"web/a.py").hexdigest(), md
        )
        self.assertIn("#L2-L2", md)
        self.assertIn("New cycles", md)
        self.assertIn("Boundary violations", md)
        for option in [
            "--fail-on-new-cycle",
            "--fail-on-boundary-violation",
            "--max-modules=1",
            "--max-risk=0",
        ]:
            with redirect_stderr(io.StringIO()):
                self.assertEqual(cli.gate(cli.arguments(["analyze", option]), d), 1)
        self.assertEqual(
            compare(units(updated), units(updated), [], 1, (cfg, cfg))["new_cycles"], []
        )

    def test_custom_queue(self):
        config = settings(
            {
                ".impact.toml": b'[queue]\nbase="Bus"\nconstant="ID"\nlistener="OnEvent"\nmessage_suffix="Event"\nsend_methods=["dispatch"]'
            }
        )
        src = b"""package example
class Orders : Bus<OrderEvent>() {
 companion object { const val ID = "orders" }
}
class Processor {
 fun send() = queue.dispatch(OrderEvent())
 @OnEvent(Orders.ID)
 fun consume() = 1
}"""
        tree = {"app.kt": parse("app.kt", src, config["queue"])}
        self.assertIn(
            ("app.kt#Processor.send", "app.kt#Processor.consume", 6, "SQS orders"),
            compare({}, tree, [], 10)["after"]["edges"],
        )
        self.assertFalse(
            compare({}, tree, [], 10, (None, {"presets": {"queues": False}}))["after"][
                "edges"
            ]
        )

    def test_kotlin_fixture_file_is_not_a_gradle_target(self):
        from impact_cli.check import commands

        with tempfile.TemporaryDirectory() as root:
            repo = Path(root).resolve()
            (repo / "gradlew").write_bytes(b"")
            (repo / "Cases.kt").write_text("fun fixture() = 1\nclass FakeStep")
            data = {"changed_files": [], "after": {"tests": ["Cases.kt#fixture"]}}
            self.assertEqual(commands(repo, data), [])
            (repo / "Cases.kt").write_text(
                "package sample\nclass Cases { @Test fun run() {} }"
            )
            self.assertEqual(
                commands(repo, data), ["./gradlew test --tests sample.Cases"]
            )

    def test_scip_requires_matching_call(self):
        try:
            index = index_type()()
        except ValueError as e:
            self.skipTest(str(e))
        symbol = "scip-python python app 1 lib/charge()."
        definition = index.documents.add(relative_path="lib.py").occurrences.add(
            symbol=symbol, symbol_roles=1
        )
        definition.range.extend([0, 4, 10])
        caller = index.documents.add(relative_path="app.py")
        for line in (0, 1, 2):
            caller.occurrences.add(
                symbol=symbol, symbol_roles=8
            ).single_line_range.line = line
        files = units(
            {
                "lib.py": "def charge(): pass",
                "app.py": "def run(x): x.charge()\ndef ref(x): return x.charge\ndef two(x): x.charge(); x.charge()",
            }
        )
        d = compare({}, files, sorted(files), 5, scip=index.SerializeToString())[
            "after"
        ]
        self.assertEqual(d["edges"], [("app.py#run", "lib.py#charge", 1, "scip")])
        self.assertEqual(d["edge_sources"], ["scip"])
        self.assertEqual(d["nodes"]["app.py#run"]["gaps"], [])
        self.assertEqual(d["unresolved"], 2)
        raw = index.SerializeToString()
        one_sided = compare(files, files, [], 5, scip=raw)
        self.assertEqual(one_sided["changes"], {"app.py#run": "relinked"})
        paired = compare(files, files, [], 5, scip=raw, base_scip=raw)
        self.assertEqual(paired["changes"], {})
        self.assertEqual(paired["scip_calls"], {"before": 1, "after": 1})
        caller.occurrences[0].single_line_range.line = 1
        changed = compare(
            files, files, [], 5, scip=index.SerializeToString(), base_scip=raw
        )
        self.assertEqual(
            changed["call_deltas"]["app.py#run"]["removed"], [("lib.py#charge", "scip")]
        )
        with self.assertRaises(ValueError):
            compare({}, files, [], 5, scip=b"broken")


class ReviewCLI(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        self.enterContext(
            patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.repo / ".git/cache")})
        )
        self.git("init", "-q")
        self.git("remote", "add", "origin", "https://github.com/owner/project.git")
        self.src = self.repo / "api.py"
        self.src.write_text(
            "def price():return 1\n@app.get('/api')\ndef api():return price()"
        )
        self.base = self.commit()
        self.state = self.repo / ".git/impact"

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", self.repo, *args], text=True
        ).strip()

    def commit(self):
        self.git("add", "api.py")
        self.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=example@example.org",
            "commit",
            "-qm",
            "test",
        )
        return self.git("rev-parse", "HEAD")

    def run_cli(self, *cmd, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            try:
                cli.main([*cmd, "--repo", str(self.repo)])
            except SystemExit as exc:
                self.assertEqual(exc.code, code)
            else:
                self.assertEqual(code, 0)
        return out.getvalue()

    def test_cache_gates_wiki_and_commands(self):
        self.run_cli("watch", "--once")
        self.src.write_text(self.src.read_text().replace("return 1", "return 2"))
        with patch.object(cli, "parse", wraps=parse) as spy:
            self.run_cli("analyze", "--max-entries", "0", code=1)
            self.assertEqual(spy.call_count, 1)
        path = self.state / "working/impact.json"
        first = path.read_bytes()
        self.run_cli("analyze", "--refresh")
        self.assertEqual(first, path.read_bytes())
        with sqlite3.connect(self.state / "graph.sqlite3") as db:
            self.assertEqual(db.execute("select count(*) from units").fetchone()[0], 2)
        data = json.loads(first)
        self.assertEqual(data["blobs"]["api.py"], self.git("hash-object", "api.py"))
        self.assertEqual(
            json.loads(self.run_cli("diff", "--json"))["risk"], data["risk"]
        )
        self.assertIn("Where to start", self.run_cli("certify"))
        with patch.object(cli, "open_board") as launch:
            self.run_cli("ui")
            launch.assert_called_once_with(path.with_name("board.html"))
        self.run_cli("wiki", "--out", str(self.state / "map.md"))
        self.assertIn("GET /api", (self.state / "map.md").read_text())
        self.run_cli("analyze", "--depth", "0", "--max-entries", "20", code=2)
        self.src.write_text("def broken(")
        self.run_cli("analyze", "--max-risk", "99", code=2)

    def test_optional_method_mapping_gate_including_cached_results(self):
        self.src.write_text(self.src.read_text() + "\nRATE = 1\n")
        self.run_cli("analyze", "--max-risk", "0")
        self.assertIn(
            "Cache hit", self.run_cli("analyze", "--require-method-mapping", code=2)
        )
        self.src.write_text(self.src.read_text().replace("return 1", "return RATE"))
        (self.repo / "README.md").write_text("new docs")
        self.run_cli("analyze", "--require-method-mapping")
        (self.repo / "model.py").write_text("class Invoice:\n    amount: int\n")
        self.run_cli("analyze", "--require-method-mapping", code=2)
        self.run_cli("analyze", "--max-risk", "0", "--require-method-mapping", code=1)

    def test_since_last_tracks_pr_heads_and_preserves_full_diff(self):
        self.src.write_text(self.src.read_text().replace("return 1", "return 2"))
        prior = self.commit()
        with patch.object(
            cli.github, "metadata", return_value=(self.base, prior, "open")
        ) as meta:
            self.run_cli("pr", "44")
            self.src.write_text(
                self.src.read_text() + "\n@app.get('/new')\ndef second():return price()"
            )
            meta.return_value = (self.base, self.commit(), "open")
            self.run_cli("pr", "44", "--since", "last")
        d = json.loads((self.state / "pr-44/impact.json").read_text())
        self.assertEqual(d["base"], self.base)
        self.assertEqual(
            d["since"],
            {"revision": prior, "symbols": ["api.py#second"], "entries": ["GET /new"]},
        )
        self.assertTrue(d["change_details"]["api.py#second"]["new_since"])
        self.assertFalse(d["change_details"]["api.py#price"]["new_since"])
