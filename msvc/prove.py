"""Drive the local Riffle build over HTTP and print what it returns. python prove.py river|flop|wide|r315 ..."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib import request
from urllib.error import HTTPError
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
RIVER = {"board": "AsKd7c2c9d", "pot": 500, "stack": 9000, "ranges": [{"AhKh": 1, "QdQc": 1}, {"AhJh": 1, "6d5d": 1}],
         "iterations": 300, "tree": {s: {"bet_sizes": [50]} for s in ("flop", "turn", "river")}}
# app/desktop/smoke.py
RANGES = [{"AA": 1, "KK": 1, "AKs": 0.5, "QJs": 1, "T9s": 1, "76s": 1, "55": 1},
          {"77": 1, "AQs": 1, "KQs": 1, "JTs": 1, "98s": 1, "QQ": 0.5, "A5s": 1}]
SPOT = dict(board="AsKd7c", pot=2000, stack=9000, ranges=RANGES)


class Server:
    def __enter__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        assert self.port != 8765
        self.base = f"http://127.0.0.1:{self.port}"
        self.data = tempfile.TemporaryDirectory(dir=HERE / "obj", ignore_cleanup_errors=True)
        env = dict(os.environ, SOLVER_DATA_DIR=self.data.name)
        self.p = subprocess.Popen([sys.executable, str(HERE / "serve.py"), "--serve", str(self.port)], env=env)
        for _ in range(100):
            assert self.p.poll() is None, "server stopped"
            try:
                request.urlopen(self.base + "/", timeout=2).read()
                return self
            except OSError:
                time.sleep(0.1)
        raise AssertionError("no answer")

    def __exit__(self, *_):
        self.p.terminate()
        self.p.wait()
        time.sleep(0.3)
        self.data.cleanup()

    def __call__(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        start = time.perf_counter()
        try:
            with request.urlopen(request.Request(self.base + path, data, {"Content-Type": "application/json"}), timeout=900) as r:
                out = json.loads(r.read())
        except HTTPError as e:
            raise SystemExit(f"FAILED {path}: HTTP {e.code} {e.read().decode(errors='replace')}")
        self.wall = time.perf_counter() - start
        return out


def node(api, solve, path=""):
    return api(f"/api/node?id={solve['id']}&path={quote(path)}")


def show(name, view):
    total = sum(a["freq"] for a in view["actions"])
    print(f"  {name}: seat {view['player']}, " + ", ".join(f"{a['label']} {a['freq']:.4f} (EV {a.get('ev')})" for a in view["actions"])
          + f"; sum {total:.6f}, EV {view['summary'][view['player']].get('ev')}")
    assert abs(total - 1) < 1e-3
    for c in view["combos"]:
        assert abs(sum(c["strategy"]) - 1) < 1e-3, c


def judged(api, solve, pot):
    r = api(f"/api/accuracy?id={solve['id']}")["result"]
    print("  accuracy:", r)
    if "ev" in r:
        print(f"  EV sum {sum(r['ev']):.6f} vs pot {pot}")
        assert abs(sum(r["ev"]) - pot) < 1
    return r


def river(api):
    a = api("/api/solve", RIVER)
    print(f"river: {a['updates']} iterations, engine wall {a['wall_s']} s, request {api.wall:.2f} s, scope {a['scope']}, has_ev {a['has_ev']}")
    assert a["has_ev"] and a["updates"] == 300
    root = node(api, a)
    show("root", root)
    reply = next(x["next"]["path"] for x in root["actions"] if x["next"]["type"] == "node")
    second = node(api, a, reply)
    show(f"after {reply!r}", second)
    for x in second["combos"]:
        print("   ", x["hand"], x["strategy"], "EV", x["ev"], x["action_ev"])
    r = judged(api, a, RIVER["pot"])
    assert r["exploitability_pct"] < 0.5
    assert abs(root["summary"][0]["ev"] - r["ev"][0]) < 1
    first = api(f"/api/export?format=json&id={a['id']}")
    print("  export:", first["format"], first["street"], len(first["nodes"]), "nodes")
    b = api("/api/solve", dict(RIVER, fresh=True))
    assert not b["cached"]
    again = api(f"/api/export?format=json&id={b['id']}")
    print("  second fresh solve gives the same export:", again == first)
    assert again == first


def last_lock(api, solve, view, seconds):
    k = len(view["actions"])
    return api("/api/lock", dict(id=solve["id"], set={"": {c["hand"]: [0.] * (k - 1) + [1.] for c in view["combos"]}}, **seconds))


def flop(api):
    f = api("/api/solve", dict(SPOT, seconds=5.0))
    print(f"narrow flop: {f['updates']} iterations, wall {f['wall_s']} s, scope {f['scope']}, has_ev {f['has_ev']}")
    show("root", node(api, f))
    judged(api, f, SPOT["pot"])
    t = api("/api/deal", dict(id=f["id"], path="x x", card="2c", seconds=2.0))
    print(f"turn 2c after x x: {t['updates']} iterations, wall {t['wall_s']} s, scope {t['scope']}")
    view = node(api, t)
    show("root", view)
    judged(api, t, view["pot"])
    k = len(view["actions"])
    held = api("/api/lock", dict(id=t["id"], set={"": {"AA": [0.] * (k - 1) + [1.]}}, seconds=2.0))
    lv = node(api, held)
    aces = [c["strategy"] for c in lv["combos"] if c["hand"][0] == c["hand"][2] == "A"]
    print(f"turn lock (AA always {lv['actions'][-1]['label']}): locked {lv['locked']}, change {held['lock_change']}, AA {aces}")
    assert lv["locked"] and aces and all(abs(s[-1] - 1) < 2e-3 for s in aces)
    show("locked root", lv)
    judged(api, held, view["pot"])
    r = api("/api/deal", dict(id=t["id"], path="x x", card="9d", seconds=1.0))
    print(f"river 9d after x x: {r['updates']} iterations, wall {r['wall_s']} s")
    rv = node(api, r)
    show("root", rv)
    judged(api, r, rv["pot"])


def wide(api):
    f = api("/api/solve", dict(SPOT, seconds=5.0))
    base = node(api, f)
    lock = last_lock(api, f, base, dict(seconds=5.0))
    v = node(api, lock)
    print(f"flop lock: {lock['updates']} iterations, wall {lock['wall_s']} s, flop_ev {lock['flop_ev']}, change {lock['lock_change']}")
    show("locked root", v)
    assert v["locked"] and abs(v["actions"][-1]["freq"] - 1) < 1e-3
    print("  accuracy:", api(f"/api/accuracy?id={lock['id']}")["result"])
    meta = api("/api/presets")
    three = next(x for x in meta["presets"] if x["id"].endswith("3bp"))
    deep = api("/api/solve", dict(board="Ks7h2d", pot=three["pot"], stack=three["stack"], ranges=three["ranges"], seconds=meta["default_seconds"]))
    print(f"wide 3-bet flop {three['id']}: {deep['updates']} iterations, wall {deep['wall_s']} s, flop_ev {deep['flop_ev']}")
    root = node(api, deep)
    assert root["has_ev"]
    show("root", root)
    print("  accuracy:", api(f"/api/accuracy?id={deep['id']}")["result"])


def r315(api):
    meta = api("/api/presets")
    first = next(x for x in meta["presets"] if x["id"] == "6max-250-BTN-srp")
    s = api("/api/solve", dict(board="Ks7h2d", pot=first["pot"], stack=first["stack"], ranges=first["ranges"], seconds=meta["default_seconds"]))
    print(f"wide single-raised flop {first['id']}: {s['updates']} iterations, wall {s['wall_s']} s, has_ev {s['has_ev']}")
    show("root", node(api, s))


if __name__ == "__main__":
    for name in sys.argv[1:] or ("river", "flop", "wide", "r315"):
        with Server() as api:
            globals()[name](api)
        print(f"{name}: ok", flush=True)
