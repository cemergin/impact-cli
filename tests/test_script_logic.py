import unittest

from impact_cli.graph import compare
from impact_cli.logic import (
    checks_before,
    compare_steps,
    hop_checks,
    logic,
    read_functions,
)
from impact_cli.syntax import parse


def read(source, lang="tsx"):
    return next(iter(read_functions(source.encode(), lang).values()))


def words(source, lang="tsx"):
    return ["  " * s.depth + s.text for s in read(source, lang)]


class ReadSteps(unittest.TestCase):
    def test_statements_in_reading_order(self):
        self.assertEqual(
            words(
                """async function refund(id: string) {
  const order = await repo.load(id);
  if (!order) return null;
  else if (order.late) { remind(order) } else charge(order);
  for (const item of order.items) { if (item.free) continue; await pay(item); }
  try { flush() } catch (e) { throw new Error('x') } finally { unlock() }
  order.paid = true; count += 1; tries++;
  while (busy()) wait();
  do { poll() } while (open);
  return ok();
}""",
                "typescript",
            ),
            [
                "repo.load(id)",
                "if !order",
                "  return null",
                "else if order.late",
                "  remind(order)",
                "else",
                "  charge(order)",
                "for (const item of order.items)",
                "  if item.free",
                "    continue",
                "  pay(item)",
                "try",
                "  flush()",
                "catch (e)",
                "  throw new Error('x')",
                "finally",
                "  unlock()",
                "order.paid = true",
                "count += 1",
                "tries++",
                "while (busy())",
                "  wait()",
                "do while (open)",
                "  poll()",
                "return ok()",
            ],
        )

    def test_switch_joins_cases_that_share_or_fall_into_a_body(self):
        self.assertEqual(
            words(
                """function a() {
  switch (order.kind) {
    case 'a': open(); break;
    case 'b':
    case 'c': return 1;
    case 'd': warn();
    case 'e': { stop(); break; }
    default: log();
  }
}"""
            ),
            [
                "switch order.kind",
                "  case 'a'",
                "    open()",
                "  case 'b', case 'c'",
                "    return 1",
                "  case 'd'",
                "    warn()",
                "  case 'd', case 'e'",
                "    stop()",
                "  default",
                "    log()",
            ],
        )

    def test_values_that_choose_what_runs_are_checks(self):
        self.assertEqual(
            words(
                """function a() {
  ready && run(1);
  const x = cache.get(id) ?? load(id);
  const y = big ? slow() : fast();
  const label = big ? 'a' : 'b';
  const z = a || b;
}"""
            ),
            [
                "if ready",
                "  run(1)",
                "if cache.get(id) == null",
                "  load(id)",
                "if big",
                "  slow()",
                "else",
                "  fast()",
            ],
        )

    def test_callbacks_nest_and_named_functions_stand_alone(self):
        self.assertEqual(
            words(
                """function useOrder(id) {
  const save = async () => {
    await api.save(id);
  };
  useEffect(() => {
    const stop = api.listen(id);
    return () => {
      stop();
    };
  }, [id]);
  const query = useQuery({ queryFn: () => api.load(id) });
  const names = orders.map(o => o.name).filter(o => o);
  orders.forEach(o => ship(o));
}"""
            ),
            [
                "save = async () => { … }",
                "useEffect(() => { … }, [id])",
                "  api.listen(id)",
                "  return () => { … }",
                "    stop()",
                "useQuery({ queryFn: () => api.load(id) })",
                "  api.load(id)",
                "orders.forEach(o => ship(o))",
                "  ship(o)",
            ],
        )

    def test_rendered_elements_with_their_conditions(self):
        self.assertEqual(
            words(
                """const Card = ({ order }) => (
  <>
    <Row gap={2}>
      <Text>Total</Text>
      {order.late && <Badge tone="red" />}
      {order.items.map(item => <Item key={item.id} item={item} />)}
      {order.paid ? <Paid /> : (
        <Button onPress={() => { pay(order) }}>Pay</Button>
      )}
    </Row>
  </>
);"""
            ),
            [
                "return <>…</>",
                "  <Row gap={2}>",
                "    <Text>Total</Text>",
                "    if order.late",
                '      <Badge tone="red" />',
                "    order.items.map(item => <Item key={item.id} item={item} />)",
                "      <Item key={item.id} item={item} />",
                "    if order.paid",
                "      <Paid />",
                "    else",
                "      <Button onPress={() => { pay(order) }}>Pay</Button>",
                "        pay(order)",
            ],
        )

    def test_an_element_spread_over_lines(self):
        self.assertEqual(
            words(
                """function A() {
  return (
    <Row
      gap={2}
    >
      {total()}
    </Row>
  );
}"""
            ),
            ["return (<Row>…</Row>)", "  <Row gap={2}>", "    total()"],
        )
        self.assertEqual(
            words(
                """function A() {
  return (
    <Pay
      order={order}
      onPress={() => {
        pay(order);
      }}
      icon={
        <Icon
          name="card"
        />
      }
    />
  );
}"""
            ),
            [
                'return (<Pay order={order} onPress={() => { … }} icon={ <Icon name="card" /> } />)',
                '  <Pay order={order} onPress={() => { … }} icon={ <Icon name="card" /> } />',
                "    pay(order)",
                '    <Icon name="card" />',
            ],
        )

    def test_checks_inside_a_returned_or_passed_value(self):
        self.assertEqual(
            words(
                """function a() {
  const note = late ? warn() : null;
  send(ready && build(1));
  const go = big ? null : fast();
  return ok ? first() : second();
}"""
            ),
            [
                "if late",
                "  warn()",
                "send(ready && build(1))",
                "  if ready",
                "    build(1)",
                "if big",
                "else",
                "  fast()",
                "return ok ? first() : second()",
                "  if ok",
                "    first()",
                "  else",
                "    second()",
            ],
        )

    def test_a_short_arrow_returns_its_value(self):
        self.assertEqual(
            words("const load = id => api.load(id)"), ["return api.load(id)"]
        )

    def test_broken_code_is_not_read(self):
        self.assertIsNone(read("function a() { x.go( = ) }"))


class CompareAndLocate(unittest.TestCase):
    def changed(self, old, new):
        return [
            (s, a and a.text, b and b.text)
            for s, a, b in compare_steps(read(old), read(new))
            if s != "same"
        ]

    def test_a_new_condition_around_an_element(self):
        view = "function A() {\n return (\n <Box>\n %s\n </Box>\n )\n}"
        self.assertEqual(
            self.changed(
                view % "<Pay order={order} />",
                view % "{user.admin && <Pay order={order} />}",
            ),
            [("added", None, "if user.admin")],
        )

    def test_changed_props_stay_on_one_row(self):
        view = "function A() {\n return (\n <Box>\n <Pay %s />\n {x}\n </Box>\n )\n}"
        self.assertEqual(
            self.changed(view % "a={1}", view % "a={1} off={busy}"),
            [("edited", "<Pay a={1} />", "<Pay a={1} off={busy} />")],
        )

    def test_checks_in_front_of_calls_and_elements(self):
        def before(source, name):
            line = next(i for i, row in enumerate(source.split("\n"), 1) if name in row)
            return [c.text for c in checks_before(read(source), line, name)]

        self.assertEqual(
            before(
                """function A() {
  if (!user) return null;
  switch (kind) {
    case 'a': note(); break;
    case 'b': return 0;
  }
  return (
    <Box>
      {user.admin && <Pay />}
    </Box>
  );
}""",
                "Pay",
            ),
            [
                "if !user → return null",
                "switch kind → case 'b' → return 0",
                "if user.admin",
            ],
        )

    def test_report_covers_routes_and_components(self):
        old = {
            "api.ts": "export function pay(id: string) { return bank.send(id) }\n",
            "Card.tsx": "import {pay} from './api'\nexport function Card() {\n  const go = () => { pay('1') }\n  return <Button onPress={go} />\n}\n",
        }
        new = dict(
            old,
            **{
                "api.ts": "export function pay(id: string) {\n  if (!id) return null\n  return bank.send(id)\n}\n",
                "Card.tsx": old["Card.tsx"].replace("{ pay(", "{ if (ok) pay("),
            },
        )
        sides = [
            {p: parse(p, s.encode()) for p, s in files.items()} for files in (old, new)
        ]
        data = compare(*sides, sorted(old), 20)
        sources = {p: (old[p].encode(), new[p].encode()) for p in old}
        found = logic(data, sources)
        self.assertEqual(
            [r[0] for r in found["api.ts#pay"]["rows"]], ["added", "added", "same"]
        )
        (hop,) = [
            hop
            for targets in hop_checks(data, sources).values()
            for target, hop in targets.items()
            if target == "api.ts#pay"
        ]
        self.assertEqual(
            [(s, b["text"]) for s, _, b in hop["rows"]], [("added", "if ok")]
        )


if __name__ == "__main__":
    unittest.main()
