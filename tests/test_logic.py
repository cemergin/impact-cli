import json
from pathlib import Path
import shutil
import subprocess
import unittest

from impact_cli.graph import compare
from impact_cli.logic import (
    checks_before,
    compare_steps,
    hop_checks,
    logic,
    read_functions,
)
from impact_cli.render import report_files
from impact_cli.syntax import parse

PATH = "shop/Refunds.kt"
CLASS = """package shop
class Refunds(val repo: Repo, val ledger: Ledger, val gateway: Gateway) {
%s
}
"""


def steps(body):
    source = CLASS % body
    found = next(iter(read_functions(source.encode()).values()))
    return [("  " * s.depth + s.text, s.kind) for s in found]


def words(body):
    return [text for text, _ in steps(body)]


def rows(old, new):
    sides = [
        next(iter(read_functions((CLASS % body).encode()).values()))
        for body in (old, new)
    ]
    return [
        (state, a and a.text, b and b.text) for state, a, b in compare_steps(*sides)
    ]


def changed(old, new):
    return [row for row in rows(old, new) if row[0] != "same"]


class ReadSteps(unittest.TestCase):
    def test_checks_calls_and_exits_in_reading_order(self):
        self.assertEqual(
            steps(
                """fun refund(id: String, user: User): Result {
    val order = repo.load(id) ?: return notFound()
    if (!user.isAdmin || user.blocked) return forbidden()
    require(order.total > 0) { "empty" }
    gateway.refund(order.paymentId, order.total)
    order.refunded = true
    return ok()
}"""
            ),
            [
                ("if repo.load(id) is null", "check"),
                ("  return notFound()", "exit"),
                ("if !user.isAdmin || user.blocked", "check"),
                ("  return forbidden()", "exit"),
                ("require(order.total > 0)", "check"),
                ("gateway.refund(order.paymentId, order.total)", "call"),
                ("order.refunded = true", "set"),
                ("return ok()", "exit"),
            ],
        )

    def test_branches_loops_and_failures_nest(self):
        self.assertEqual(
            words(
                """fun settle(orders: List<Order>) {
    for (order in orders) {
        if (order.paid) continue else if (order.late) remind(order) else charge(order)
    }
    when (val s = status()) {
        is Open, Held -> ledger.hold(s)
        else -> ledger.close()
    }
    try {
        gateway.flush()
    } catch (e: Timeout) {
        throw Unavailable(e)
    } finally {
        ledger.unlock()
    }
}"""
            ),
            [
                "for (order in orders)",
                "  if order.paid",
                "    continue",
                "  else if order.late",
                "    remind(order)",
                "  else",
                "    charge(order)",
                "when val s = status()",
                "  is Open, Held",
                "    ledger.hold(s)",
                "  else",
                "    ledger.close()",
                "try",
                "  gateway.flush()",
                "catch (e: Timeout)",
                "  throw Unavailable(e)",
                "finally",
                "  ledger.unlock()",
            ],
        )

    def test_work_inside_a_lambda_is_nested_and_helpers_are_quiet(self):
        self.assertEqual(
            words(
                """fun notify(orders: List<Order>) {
    val ids = orders.map { it.id }.toList()
    queue.later {
        email.send(ids)
    }
    orders.forEach { ledger.record(it) }
    repo.find(ids)
    if (!repo.ready()) return
}"""
            ),
            [
                "queue.later { … }",
                "  email.send(ids)",
                "orders.forEach { ledger.record(it) }",
                "  ledger.record(it)",
                "repo.find(ids)",
                "if !repo.ready()",
                "  return",
            ],
        )

    def test_expression_bodies_return_their_value(self):
        self.assertEqual(words("fun total() = repo.sum()"), ["return repo.sum()"])
        self.assertEqual(
            words("fun fee(a: Int) = if (a > 9) 0 else 1"),
            ["if a > 9", "else", "return if (a > 9) 0 else 1"],
        )

    def test_unread_code_is_named(self):
        self.assertEqual(
            steps(
                """fun watch() {
    gateway.listen(object : Listener {
        override fun hit() { ledger.record() }
    })
}"""
            )[0],
            ("object : Listener { … }", "unread"),
        )

    def test_a_broken_function_is_not_read(self):
        found = read_functions((CLASS % "fun bad() { x.go( = ) }").encode())
        self.assertEqual(list(found.values()), [None])


class CompareSteps(unittest.TestCase):
    def test_added_check_and_changed_argument(self):
        self.assertEqual(
            changed(
                "fun a() { gateway.refund(id)\n ledger.record(id) }",
                "fun a() { if (amount > LIMIT) return\n gateway.refund(id, amount)\n ledger.record(id) }",
            ),
            [
                ("added", None, "if amount > LIMIT"),
                ("added", None, "return"),
                ("edited", "gateway.refund(id)", "gateway.refund(id, amount)"),
            ],
        )

    def test_swapped_calls_are_moved_not_new(self):
        self.assertEqual(
            {
                row[0]
                for row in changed(
                    "fun a() { ledger.record(id)\n gateway.refund(id) }",
                    "fun a() { gateway.refund(id)\n ledger.record(id) }",
                )
            },
            {"moved"},
        )

    def test_an_exit_belongs_to_its_check(self):
        self.assertEqual(
            changed(
                "fun a(): Boolean { if (user.blocked) return false\n return true }",
                "fun a(): Boolean { if (cart.total > 50) return false\n return true }",
            ),
            [
                ("removed", "if user.blocked", None),
                ("removed", "return false", None),
                ("added", None, "if cart.total > 50"),
                ("added", None, "return false"),
            ],
        )

    def test_an_edited_check_keeps_its_exit(self):
        self.assertEqual(
            changed(
                "fun a(): Boolean { if (order.paid) return false\n return true }",
                "fun a(): Boolean { if (order.paid && order.sent) return false\n return true }",
            ),
            [("edited", "if order.paid", "if order.paid && order.sent")],
        )

    def test_layout_and_comments_are_not_changes(self):
        self.assertEqual(
            changed(
                "fun a() { if (a && b) return\n x.go(1, 2) }",
                "fun a() {\n // why\n if (a &&\n b) return\n x\n .go(\n 1, // one\n 2\n )\n}",
            ),
            [],
        )

    def test_a_renamed_loop_variable_reads_as_edited(self):
        self.assertEqual(
            changed(
                "fun a() { for (o in orders) { send(o) } }",
                "fun a() { for (order in orders) { send(order) } }",
            ),
            [
                ("edited", "for (o in orders)", "for (order in orders)"),
                ("edited", "send(o)", "send(order)"),
            ],
        )


class ChecksBefore(unittest.TestCase):
    def before(self, body, name="pay"):
        found = next(iter(read_functions((CLASS % body).encode()).values()))
        line = next(
            i
            for i, row in enumerate((CLASS % body).split("\n"), 1)
            if name + "(" in row
        )
        checks = checks_before(found, line, name)
        return checks if checks is None else [c.text for c in checks]

    def test_early_exits_and_enclosing_branches(self):
        self.assertEqual(
            self.before(
                """fun a() {
    val order = repo.load(id) ?: return missing()
    if (order.late) log(order)
    require(order.total > 0)
    if (order.paid) return
    if (user.admin) {
        for (item in order.items) {
            if (item.free) continue
            pay(item)
        }
    }
    if (order.after) return
}"""
            ),
            [
                "if repo.load(id) is null → return missing()",
                "require(order.total > 0)",
                "if order.paid → return",
                "if user.admin",
                "for (item in order.items)",
                "if item.free → continue",
            ],
        )

    def test_else_and_when_name_the_whole_choice(self):
        self.assertEqual(
            self.before(
                "fun a() {\n if (x) return\n else if (y) stop() else\n pay(1)\n}"
            ),
            ["if x → else if y → else"],
        )
        self.assertEqual(
            self.before(
                """fun a() {
    when (state) {
        Closed -> return
        Open -> note()
    }
    when (kind) {
        Card -> pay(1)
        Cash -> return
    }
}"""
            ),
            ["when state → Closed → return", "when kind → Card"],
        )

    def test_exits_inside_try_and_work_inside_lambdas(self):
        self.assertEqual(
            self.before(
                """fun a() {
    try {
        if (x) return
    } catch (e: Timeout) { retry() }
    queue.later {
        pay(1)
    }
}"""
            ),
            ["if x → return", "queue.later { … }"],
        )

    def test_a_call_inside_a_check_or_return_is_located(self):
        self.assertEqual(
            self.before("fun a(): Int {\n if (x) return 0\n return pay(1)\n}"),
            ["if x → return 0"],
        )
        self.assertEqual(self.before("fun a() {\n if (!r.pay(1)) return\n}"), [])

    def test_a_missing_call_is_unknown_not_unchecked(self):
        found = next(
            iter(read_functions((CLASS % "fun a() { go() }").encode()).values())
        )
        self.assertIsNone(checks_before(found, 3, "pay"))


class Report(unittest.TestCase):
    def hops(self, old, new):
        ports = "\nclass Repo { fun save() { log(%d) } }\nclass Ledger\nclass Gateway\n"
        pair = [
            ((CLASS % body) + ports % i).encode() for i, body in enumerate((old, new))
        ]
        units = [{PATH: parse(PATH, raw)} for raw in pair]
        data = compare(*units, [PATH], 20)
        found = hop_checks(data, {PATH: tuple(pair)})
        return found.get(PATH + "#Refunds.a", {}).get(PATH + "#Repo.save")

    def test_hops_compare_checks_in_front_of_the_same_call(self):
        hop = self.hops(
            "fun a() { if (x) return\n repo.save() }",
            "fun a() { if (x || y) return\n if (z) return\n repo.save() }",
        )
        self.assertEqual(
            [(s, a and a["text"], b and b["text"]) for s, a, b in hop["rows"]],
            [
                ("edited", "if x → return", "if x || y → return"),
                ("added", None, "if z → return"),
            ],
        )

    def test_a_link_to_an_override_is_not_a_call(self):
        source = b"""package a
interface Port {
    fun send()
}
class Mail : Port {
    override fun send() { smtp() }
}
class Use(val port: Port) {
    fun go() { port.send() }
}
"""
        data = compare({}, {PATH: parse(PATH, source)}, [PATH], 20)
        self.assertIn("possible", {edge[3] for edge in data["after"]["edges"]})
        found = hop_checks(data, {PATH: (b"", source)})
        self.assertEqual(list(found), [PATH + "#Use.go"])

    def test_a_call_in_one_revision_has_no_comparison(self):
        hop = self.hops("fun a() { }", "fun a() { if (x) return\n repo.save() }")
        self.assertEqual(hop["only"], "after")
        self.assertEqual([row[0] for row in hop["rows"]], ["same"])

    def report(self, old, new, path=PATH):
        units = [{path: parse(path, raw)} if raw else {} for raw in (old, new)]
        data = compare(*units, [path], 20)
        data.update(base="a", head="b")
        return data, logic(data, {path: (old, new)})

    def test_only_changed_production_functions_are_read(self):
        body = "fun a() { %s }\n fun same() { ledger.record() }"
        old, new = ((CLASS % (body % c)).encode() for c in ("x.go()", "x.stop()"))
        _, found = self.report(old, new)
        self.assertEqual(list(found), [PATH + "#Refunds.a"])
        self.assertEqual(
            [row[0] for row in found[PATH + "#Refunds.a"]["rows"]],
            ["removed", "added"],
        )
        _, found = self.report(old, new, "src/test/RefundsTest.kt")
        self.assertEqual(found, {})
        _, found = self.report(b"def a(): x()\n", b"def a(): y()\n", "a.py")
        self.assertEqual(found, {})

    def test_a_function_renamed_and_edited_in_place_is_compared(self):
        body = """fun first() { x.go() }
    fun %s(%s) {
        if (%s) return
        x.stop()
    }
    fun last() { x.go() }"""
        old, new = (
            (CLASS % (body % c)).encode()
            for c in (
                ("canPay", "", "order.paid"),
                ("canPayNow", "b: Int", "order.paid || b > 1"),
            )
        )
        _, found = self.report(old, new)
        both = found[PATH + "#Refunds.canPayNow"]
        self.assertEqual(both["was"], "canPay")
        self.assertEqual([r[0] for r in both["rows"]], ["edited", "same", "same"])

    def test_a_new_function_elsewhere_is_not_a_rename(self):
        old = (CLASS % "fun a() {\n x.go()\n }\n fun mid() {\n y()\n }").encode()
        new = (CLASS % "fun mid() {\n y()\n }\n fun b() {\n x.go()\n z()\n }").encode()
        _, found = self.report(old, new)
        self.assertNotIn("was", found[PATH + "#Refunds.b"])

    def test_added_and_removed_functions_have_one_side(self):
        source = (CLASS % "fun a() { x.go() }").encode()
        for old, new, state in ((b"", source, "added"), (source, b"", "removed")):
            _, found = self.report(old, new)
            self.assertEqual(
                [r[0] for r in found[PATH + "#Refunds.a"]["rows"]], [state]
            )

    def test_source_text_reaches_only_the_board_and_is_escaped(self):
        body = 'fun a() { if (name == "%s") return }'
        old, new = (
            (CLASS % (body % c)).encode() for c in ("x", "</script><img src=x>")
        )
        data, found = self.report(old, new)
        files = report_files(data, logic={"functions": found})
        self.assertNotIn(b"</script><img", files["board.html"])
        self.assertIn(b"img src=x", files["board.html"])
        self.assertNotIn(b"img src=x", files["impact.json"])
        self.assertNotIn("logic", json.loads(files["impact.json"]))

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run browser logic")
    def test_folding_keeps_changes_with_the_checks_around_them(self):
        script = (Path(__file__).parents[1] / "src/impact_cli/logic.js").read_text()
        setup = """
const assert=require('node:assert/strict');
const $=()=>({textContent:'{}'}),matchMedia=()=>({matches:false});
"""
        harness = """
const row=(state,depth,text)=>[state,{depth,text},state==='added'?null:{depth,text}];
const rows=[row('same',0,'y'),row('same',0,'z'),row('same',0,'if x'),row('same',1,'b'),row('same',1,'c'),
  row('added',1,'d'),row('same',1,'e'),row('same',0,'f'),row('same',0,'g')];
const out=foldLogic(rows);
assert.deepEqual(out.map(r=>r.hidden?r.hidden.map(h=>h[1].text).join(''):r[1].text),
  ['yz','if x','b','c','d','e','fg']);
assert.deepEqual(out.flatMap(r=>r.hidden||[r]),rows);
"""
        harness += """
assert.deepEqual(changedPart('send(id, a)','send(id, b, a)'),[9,9,12]);
assert.deepEqual(changedPart('if order.paid','if order.paid && sent'),[13,13,21]);
assert.deepEqual(changedPart('aa','aaa'),[0,2,3]);
logicData.hops={a:{b:{rows:[['edited',{kind:'check'},{kind:'check'}],['same',{kind:'check'},{kind:'check'}],['added',null,{kind:'call'}]]}},b:{c:{unread:true}}};
assert.equal(hopChanges(['a','b','c','d']),1);
"""
        subprocess.run(
            ["node", "-"], input=setup + script + harness, text=True, check=True
        )


if __name__ == "__main__":
    unittest.main()
