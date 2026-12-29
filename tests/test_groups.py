"""Offline integration tests for the panel's direct routing groups.

Run with python -I -B tests/test_groups.py on Windows.
"""

import contextlib
import io
import json
import os
import runpy
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

WORK = Path(__file__).resolve().parent
PANEL = WORK.parent / "src" / "panel.py"
sys.path.insert(0, str(PANEL.parent))
VANILLA = (
    b"// Define main function (script entry)\r\n\r\n"
    b"function main(config, profileName) {\r\n  return config;\r\n}\r\n"
)
SUB = {
    "mixed-port": 17893,
    "mode": "rule",
    "tun": {"enable": False},
    "proxies": [dict(type="ss", name="N1")],
    "proxy-groups": [dict(name="ProxySelect", type="select", proxies=["N1"])],
    "rules": ["MATCH,ProxySelect"],
}


class Fake:
    def __init__(self, yaml, raw):
        self.yaml, self.fail = yaml, False
        self.load(raw)

    def load(self, raw):
        if self.fail:
            self.fail = False
            raise RuntimeError("mock kernel rejected this change")
        self.conf = self.yaml.safe_load(raw)
        self.rs = []
        for rule in self.conf["rules"]:
            parts = rule.removesuffix(",no-resolve").split(",")
            kind = {"MATCH": "Match", "PROCESS-NAME": "ProcessName"}.get(parts[0], parts[0])
            self.rs.append(dict(type=kind, payload=",".join(parts[1:-1]), proxy=parts[-1]))
        self.ps = {p["name"]: p for p in self.conf["proxies"]}
        for gr in self.conf["proxy-groups"]:
            self.ps[gr["name"]] = dict(
                type="Selector", now=gr["proxies"][0], all=gr["proxies"], hidden=gr.get("hidden", False)
            )

    def get(self, path):
        return {
            "/rules": {"rules": self.rs},
            "/proxies": {"proxies": self.ps},
            "/connections": {"connections": []},
            "/configs": self.conf,
        }[path]

    def select(self, key, value):
        self.ps[key]["now"] = value


def exercise(root):
    def load():
        g = runpy.run_path(str(PANEL))["panel_call"].__globals__
        for key in ("ROOT", "ACTIVE", "PROFILES", "SCRIPT", "DATA", "BACKUP", "SAVED_LIST"):
            if key in g and not g[key].resolve().is_relative_to(root):
                raise RuntimeError("unexpected location for " + key)
        g["Local"] = lambda: client
        return g

    g = load()
    yaml = g["yaml"]
    home = Path(os.environ["CODEX_HOME"])
    assert home.parent == root
    home.mkdir()
    g["SCRIPT"].parent.mkdir(parents=True)
    g["SCRIPT"].write_bytes(VANILLA)
    profiles = dict(
        current="test",
        items=[
            dict(type="remote", uid="test", name="Sample", option={}),
            dict(type="script", uid="Script", file="Script.js"),
        ],
    )
    g["PROFILES"].write_text(yaml.safe_dump(profiles), encoding="utf-8")
    raw = yaml.safe_dump(SUB, sort_keys=False).encode()
    g["ACTIVE"].write_bytes(raw)
    client = Fake(yaml, raw)
    call = g["panel_call"]
    state = call("read")
    assert not state["installed"] and not state.get("locked")
    state = call("recommend", {"token": state["env"]["token"]})
    env = (home / ".env").read_bytes()
    assert b"17893" in env

    def verify(expected, master=True):
        assert state["direct_enabled"] == master
        assert state["sky"] and state["gpt"]
        assert len(state["direct_groups"]) == len(expected)
        actual = {x["name"]: (x["enabled"], set(x["entries"])) for x in state["direct_groups"]}
        assert actual == expected, (actual, expected)
        assert state["direct_count"] == sum(len(entries) for _, entries in expected.values())
        assert all(len(x["entries"]) == len(set(x["entries"])) for x in state["direct_groups"])
        active = {
            entry for enabled, entries in expected.values() if enabled and master for entry in entries
        }
        if master:
            assert state["direct_active_count"] == len(active)
        rules = [r for r in client.conf["rules"] if r.endswith("," + g["SC"])]
        assert len(rules) == len(active) and set(rules) == {x + "," + g["SC"] for x in active}
        assert state["sites"] == bool(active)
        assert client.conf["rules"][-1] == SUB["rules"][0]
        assert client.conf["tun"] == SUB["tun"] and client.conf["mode"] == "rule"
        assert all(gr.get("hidden") for gr in client.conf["proxy-groups"][1:])
        assert (home / ".env").read_bytes() == env
        assert yaml.safe_load(g["ACTIVE"].read_bytes()) == client.conf
        again = call("read")
        assert again["direct_groups"] == state["direct_groups"]
        assert again["groups_token"] == state["groups_token"]

    def edit(op, name, **kwargs):
        nonlocal state
        kwargs.setdefault("token", state["groups_token"])
        state = call("group", dict(op=op, name=name, **kwargs))

    def reject(op, name, **kwargs):
        before = (g["SCRIPT"].read_bytes(), g["ACTIVE"].read_bytes(), state["direct_groups"])
        try:
            edit(op, name, **kwargs)
        except RuntimeError:
            pass
        else:
            raise AssertionError("accepted an invalid edit: " + op)
        assert before == (
            g["SCRIPT"].read_bytes(),
            g["ACTIVE"].read_bytes(),
            call("read")["direct_groups"],
        )

    def cli(*args):
        nonlocal state
        with contextlib.redirect_stdout(io.StringIO()):
            code = g["agent_command"](args)
        receipt = json.loads((g["DATA"] / "result.json").read_bytes())
        assert code == 0 and receipt.get("ok"), receipt.get("error")
        state = call("read")
        return receipt

    a, b, c, d = "工作", "工具", "文档", "临时组"
    foo, bar, ziphost = (
        "DOMAIN-SUFFIX,foo.example.org",
        "DOMAIN,www.example.cn",
        "DOMAIN-SUFFIX,zip.example.net",
    )
    verify({})
    edit("create", a)
    verify({a: (True, set())})
    edit("create", b)
    edit("add", a, values=["https://Foo.Example.org/path?discard", "foo.example.org"], exact=False)
    edit("add", a, values=["www.example.cn"], exact=True)
    edit("add", b, values=["foo.example.org", "zip.example.net"], exact=False)
    verify({a: (True, {foo, bar}), b: (True, {foo, ziphost})})
    assert state["direct_count"] == 4 and state["direct_active_count"] == 3
    assert "path?discard" not in g["SCRIPT"].read_text(encoding="utf-8")
    print("PASS clean install, multiple groups, exact/suffix, URL normalization and deduplication")

    stale = state["groups_token"]
    edit("rename", b, new_name=c)
    reject("delete", a, token=stale)
    reject("rename", c, new_name=a)
    reject("create", a)
    reject("add", a, values=["ok.example.org", "bad host"], exact=False)
    verify({a: (True, {foo, bar}), c: (True, {foo, ziphost})})
    client.fail = True
    reject("toggle", a, enabled=False)
    verify({a: (True, {foo, bar}), c: (True, {foo, ziphost})})
    print("PASS rename, stale token, collision, invalid batch and mock refusal rollback")

    edit("toggle", a, enabled=False)
    verify({a: (False, {foo, bar}), c: (True, {foo, ziphost})})
    edit("toggle", c, enabled=False)
    verify({a: (False, {foo, bar}), c: (False, {foo, ziphost})})
    edit("toggle", c, enabled=True)
    state = call("set", {"sites": False})
    verify({a: (False, {foo, bar}), c: (True, {foo, ziphost})}, False)
    edit("remove", c, entries=[foo])
    verify({a: (False, {foo, bar}), c: (True, {ziphost})}, False)
    state = call("set", {"sites": True})
    verify({a: (False, {foo, bar}), c: (True, {ziphost})})
    print("PASS independent switches, master preservation and removal from only one group")

    cli("--add-direct", "foo.example.org", "--group", d)
    verify({a: (False, {foo, bar}), c: (True, {ziphost}), d: (True, {foo})})
    assert cli("--list-direct", "--group", d)["entries"] == [foo]
    assert set(cli("--list-direct", "--group", a)["entries"]) == {foo, bar}
    edit("delete", d)
    verify({a: (False, {foo, bar}), c: (True, {ziphost})})
    print("PASS CLI auto-create, scoped list (including disabled), deletion")

    saved = state["direct_groups"]
    state = call("set", {k: False for k in g["KEYS"]})
    assert state["direct_groups"] == saved and not state["direct_enabled"]
    assert client.conf == SUB and (home / ".env").read_bytes() == env
    state = call("restore")
    assert not state["installed"] and g["SCRIPT"].read_bytes() == VANILLA and client.conf == SUB
    g = load()  # Reload Python globals to ensure saved groups survive closing the panel.
    call = g["panel_call"]
    state = call("install")
    verify({a: (False, {foo, bar}), c: (True, {ziphost})})
    edit("toggle", a, enabled=True)
    verify({a: (True, {foo, bar}), c: (True, {ziphost})})
    print("PASS all off, restore, fresh process reinstall, preserved .env and original subscription")


def main():
    if "groups_token" not in PANEL.read_text(encoding="utf-8-sig"):
        print("Pending group-enabled panel build.")
        return 2
    with tempfile.TemporaryDirectory(dir=WORK, prefix="test-groups-") as tmp:
        root = Path(tmp).resolve()
        if root.parent != WORK:
            raise RuntimeError("sandbox mismatch")
        env = dict(
            HOME=tmp,
            USERPROFILE=tmp,
            APPDATA=str(root / "roaming"),
            LOCALAPPDATA=str(root / "local"),
            CODEX_HOME=str(root / ".codex"),
            TMP=tmp,
            TEMP=tmp,
        )
        with patch.dict(os.environ, env), patch.object(sys, "path", sys.path.copy()):
            exercise(root)
    return 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
