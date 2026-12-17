import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from impact_cli.cli import main
from impact_cli.graph import compare
from impact_cli.syntax import parse


def graph(files, edit, depth=20):
    left = {k: parse(k, v.encode()) for k, v in files.items()}
    right = {
        **left,
        **{k: parse(k, v.encode()) for k, v in edit.items() if v is not None},
    }
    for k, v in edit.items():
        if v is None:
            del right[k]
    return compare(left, right, sorted(edit), depth)


def paths(data, side="after"):
    g = data[side]
    return {
        e["name"]: [g["nodes"][k]["label"] for k in e["path"]] for e in g["entries"]
    }


class Analysis(unittest.TestCase):
    def test_relinked_import_does_not_mix_revisions(self):
        files = {
            "api.py": "from one import find\n@app.get('/a')\ndef get(): return find()",
            "one.py": "def find():return 1",
            "two.py": "def find():return 2",
        }
        result = graph(files, {"api.py": files["api.py"].replace("one", "two")})
        self.assertEqual(result["changes"], {"api.py#get": "relinked"})
        self.assertEqual(
            result["call_deltas"]["api.py#get"],
            {
                "removed": [("one.py#find", "import")],
                "added": [("two.py#find", "import")],
            },
        )

    def test_callback_parameter_shadows_local_function(self):
        files = {
            "api.py": "def find():return 1\n@app.get('/a')\ndef get(find): return find()"
        }
        self.assertFalse(
            paths(graph(files, {"api.py": files["api.py"].replace("1", "2")}))
        )

    def test_kotlin_queue_and_scheduler(self):
        src = """package example
class OrderQueue : TaskQueue<OrderMessage>() {
 companion object { const val QUEUE_NAME = "orders" }
}
class Processor {
 @Scheduled
 fun enqueue() = queue.send(OrderMessage())
 @SqsListener(OrderQueue.QUEUE_NAME)
 fun consume() = applyOrder()
 fun applyOrder() = 1
}"""
        d = graph({"app.kt": src}, {"app.kt": src.replace("= 1", "= 2")})
        self.assertEqual(
            paths(d)["Scheduled Processor.enqueue"],
            ["Processor.enqueue", "Processor.consume", "Processor.applyOrder"],
        )
        self.assertIn("SQS OrderQueue", paths(d))

    def test_default_class_and_client_request(self):
        files = {
            "a.ts": "export default class Service {list(){return 1}}",
            "b.ts": "import S from './a'; const s = new S(); const run = () => s.list(); app.get('/items', run); axios.get('/external',run)",
        }
        self.assertEqual(
            paths(graph(files, {"a.ts": files["a.ts"].replace("1", "2")})),
            {"GET /items": ["app.get /items", "run", "Service.list"]},
        )

    def test_tsx_import_alias_js_route(self):
        files = {
            "price.ts": "export const price = (n: number) => n + 1",
            "card.tsx": "import { price as calc } from './price'; export function card() {return <div>{calc(2)}</div>}",
            "api.js": "import {card} from './card'; app.get('/items', (req,res) => res.send(card()))",
        }
        d = graph(files, {"price.ts": files["price.ts"].replace("1", "2")})
        self.assertEqual(paths(d)["GET /items"], ["app.get /items", "card", "price"])
        self.assertEqual(paths(d), paths(d, "before"))

    def test_commonjs_and_unrelated_same_name(self):
        files = {
            "a.cjs": "exports.lookup = function(){return 1}",
            "other.js": "function lookup(){return 9}",
            "router.js": "const {lookup: find}=require('./a.cjs'); function getItem(){return find()} router.get('/x',getItem)",
        }
        result = graph(files, {"a.cjs": files["a.cjs"].replace("1", "0")})
        self.assertEqual(paths(result)["GET /x"][-1], "lookup")
        self.assertFalse(
            paths(graph(files, {"other.js": "function lookup(){return 10}"}))
        )

    def test_python_class_receiver_and_prefix(self):
        api = """from .billing import Service
router = APIRouter(prefix='/v1')
@router.post('/bill')
async def save(s: Service):
    return s.pay()
"""
        data = graph(
            {
                "app/api.py": api,
                "app/billing.py": "class Service:\n def pay(self): return 1",
            },
            {"app/billing.py": "class Service:\n def pay(self): return 2"},
        )
        self.assertEqual(paths(data), {"POST /v1/bill": ["save", "Service.pay"]})

    def test_kotlin_controller_receiver_alias_and_overload(self):
        files = {
            "Api.kt": """package test
import model.Wallet as W
@RequestMapping("/v1")
class Api(private val wallet: W) {
  @GetMapping("/amount")
  fun balance() = wallet.read()
}""",
            "Wallet.kt": "package model\nclass Wallet {\\n fun read() = 1\\n}".replace(
                "\\n", "\n"
            ),
        }
        self.assertEqual(
            paths(graph(files, {"Wallet.kt": files["Wallet.kt"].replace("1", "2")})),
            {"GET /v1/amount": ["Api.balance", "Wallet.read"]},
        )
        ambiguous = files["Wallet.kt"].replace("}", " fun read(id: Int) = 2\n}")
        self.assertFalse(
            paths(graph(files, {"Wallet.kt": ambiguous})).get("GET /v1/amount", [])[1:]
        )

    def test_nest_controller(self):
        api = """import {Ledger} from './ledger'
@Controller('api')
class API {
 constructor(private readonly ledger: Ledger) {}
 @Post('pay')
 pay(){return this.ledger.post()}
}"""
        files = {"api.ts": api, "ledger.ts": "export class Ledger {post(){return 1}}"}
        self.assertEqual(
            paths(graph(files, {"ledger.ts": files["ledger.ts"].replace("1", "2")})),
            {"POST /api/pay": ["API.pay", "Ledger.post"]},
        )

    def test_no_hybrid_and_deletion(self):
        a = {
            "app.py": "@app.get('/gone')\ndef old():return target()\ndef target():return 3"
        }
        d = graph(a, {"app.py": "def target():return 2"})
        self.assertIn("GET /gone", paths(d, "before"))
        self.assertFalse(paths(d))
        self.assertEqual(d["changes"]["app.py#old"], "removed")

    def test_cycles_depth_and_test_scope(self):
        a = {
            "logic.py": "def a():return b()\ndef b():return a()+1",
            "routes.py": "from logic import a\n@app.get('/x')\ndef get():return a()",
            "test_demo.py": "from logic import b\n@app.get('/fake')\ndef test_double():return b()",
        }
        b = {"logic.py": a["logic.py"].replace("1", "2")}
        self.assertEqual(list(paths(graph(a, b))), ["GET /x"])
        self.assertFalse(paths(graph(a, b, 1)))
        self.assertEqual(graph(a, b, 1)["after"]["frontier"], 1)

    def test_actual_git_local_and_commit_comparison(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp)

            def git(*args):
                return subprocess.check_output(["git", "-C", repo, *args])

            git("init", "-q")
            path = repo / "a.py"
            path.write_text("def x():return 1")
            git("add", "a.py")
            git(
                "-c",
                "user.name=Local",
                "-c",
                "user.email=local@example.org",
                "commit",
                "-qm",
                "start",
            )
            path.write_text("def x():return 2")
            (repo / "new.py").write_text("def y():return 1")
            (repo / "bad.py").write_text("def invalid():(")
            out = repo / ".impact"
            opts = ["analyze", "--repo", str(repo), "--out", str(out)]
            main(opts)
            result = (out / "impact.json").read_bytes()
            self.assertEqual(json.loads(result)["after"]["parse_issues"], ["bad.py"])
            self.assertEqual(
                json.loads(result)["changes"], {"a.py#x": "edited", "new.py#y": "added"}
            )
            self.assertTrue((out / "after.png").read_bytes().startswith(b"\x89PNG"))
            main(opts)
            self.assertEqual(result, (out / "impact.json").read_bytes())
            main(opts + ["--head", "HEAD"])
            self.assertFalse(json.loads((out / "impact.json").read_bytes())["changes"])
