"""Exercise only the Codex .env switch, in a fresh local sandbox for every case.

Run from the project directory with python -I -B tests/test_proxy_env.py
"""

import contextlib
import os
import re
import runpy
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

WORK = Path(__file__).resolve().parent
PANEL = WORK.parent / "src" / "panel.py"
sys.path.insert(0, str(PANEL.parent))
PORT = 17897


def config(port=PORT):
    return (
        f"HTTP_PROXY=http://127.0.0.1:{port}\r\n"
        f"HTTPS_PROXY=http://127.0.0.1:{port}\r\n"
        "NO_PROXY=localhost,127.0.0.1,::1\r\n"
    ).encode()


def check(ok, message):
    if not ok:
        raise AssertionError(message)


@contextlib.contextmanager
def isolated(active=None, disabled=None):
    with tempfile.TemporaryDirectory(prefix="test-proxy-", dir=WORK) as tmp:
        base = Path(tmp).resolve()
        check(base.parent == WORK, "wrong sandbox")
        home = base / ".codex"
        home.mkdir()
        files = {".env": active, ".env.off": disabled}
        for name, raw in files.items():
            if raw is not None:
                (home / name).write_bytes(raw)
        env = dict(
            CODEX_HOME=str(home),
            HOME=tmp,
            USERPROFILE=tmp,
            APPDATA=tmp,
            LOCALAPPDATA=tmp,
            TMP=tmp,
            TEMP=tmp,
        )
        with patch.dict(os.environ, env), patch.object(sys, "path", sys.path.copy()):
            module = runpy.run_path(str(PANEL))
            yield Trial(home, module)


class Trial:
    def __init__(self, home, module):
        self.home = home
        self.active = home / ".env"
        self.disabled = home / ".env.off"
        self.get = module["codex_env_state"]
        self.set = module["set_codex_env"]

    def files(self):
        return {p.name: p.read_bytes() for p in self.home.iterdir() if p.is_file()}

    def status(self, port=PORT):
        check(Path(os.environ["CODEX_HOME"]).resolve() == self.home, "sandbox changed")
        before = self.files()
        state = self.get(port)
        check(self.files() == before, "status wrote files")
        check(state.get("mode") in {"on", "off", "mismatch", "blocked"}, "unknown mode")
        check("token" in state, "missing state token")
        return state

    def switch(self, desired, port=PORT):
        self.set(port, desired, self.status(port)["token"])
        check(self.status(port)["mode"] == ("on" if desired else "off"), "switch state")
        if desired:
            lines = self.active.read_text(encoding="utf-8-sig").splitlines()
            for key in ["HTTP_PROXY", "HTTPS_PROXY"]:
                hits = [line for line in lines if re.match(rf"^\s*{key}\s*=", line, re.I)]
                check(
                    len(hits) == 1 and hits[0].split("=", 1)[1].strip() == f"http://127.0.0.1:{port}",
                    "missing or duplicate active proxy",
                )
            check(
                any(x.startswith("NO_PROXY=") and "localhost" in x and "127.0.0.1" in x for x in lines),
                "local bypass missing",
            )
        elif self.active.exists():
            check(
                not re.search(
                    rb"(?im)^\s*(?:export\s+)?(?:HTTPS?|ALL)_PROXY\s*=", self.active.read_bytes()
                ),
                "active proxy survived disabling",
            )

    def reject(self, desired, token=None, port=PORT):
        before = self.files()
        if token is None:
            token = self.status(port)["token"]
        try:
            self.set(port, desired, token)
        except (RuntimeError, ValueError, OSError):
            pass
        else:
            raise AssertionError("unsafe action accepted")
        check(before == self.files(), "unsafe action changed files")


def existing():
    with isolated(active=config()) as t:
        check(t.status()["mode"] == "on", "installed state")
        t.switch(False)
        t.switch(True)
        check(t.active.read_bytes() == config(), "round trip changed original")


def disabled():
    with isolated(disabled=config()) as t:
        check(t.status()["mode"] == "off", "disabled state")
        t.switch(True)
        check(t.active.read_bytes() == config(), "disabled original lost")
        t.switch(False)
        check(t.disabled.exists() and t.disabled.read_bytes() == config(), "backup lost")


def missing():
    with isolated() as t:
        check(t.status()["mode"] == "off", "missing state")
        t.switch(True)
        t.switch(False)
        t.switch(True)


def mismatch():
    with isolated(active=config(7777)) as t:
        check(t.status()["mode"] == "mismatch", "old port not detected")
        t.switch(True)
        t.switch(True, 7890)
        check(t.status()["mode"] == "mismatch", "port refresh")


def conflicting():
    with isolated(active=config(), disabled=config(7777)) as t:
        check(t.status()["mode"] == "blocked", "both files present")
        t.reject(False)
        t.reject(True)


def malformed():
    for raw in [
        config().replace(b"127.0.0.1:", b"example.invalid:"),
        config() + b"HTTP_PROXY=http://127.0.0.1:8888\r\n",
        config() + b"ALL_PROXY=http://example.invalid:9999\r\n",
        config().replace(b"localhost,127.0.0.1,::1", b"*"),
        b"\xff\xfe" + config(),
    ]:
        with isolated(active=raw) as t:
            check(t.status()["mode"] == "blocked", "unrecognized proxy not blocked")
            t.reject(False)
            t.reject(True)


def mixed():
    extra = b"# important\r\nLOCAL_SETTING=preserve\r\n"
    with isolated(active=extra + config()) as t:
        if t.status()["mode"] == "blocked":
            t.reject(False)
        else:
            t.switch(False)
            check(extra in t.active.read_bytes(), "unrelated setting lost")
            t.switch(True)
            check(extra in t.active.read_bytes(), "unrelated setting lost on restore")
    with isolated(disabled=config() + extra) as t:
        t.reject(True)


def stale():
    with isolated(active=config()) as t:
        token = t.status()["token"]
        t.active.write_bytes(config(7898))
        t.reject(False, token)
    with isolated() as t:
        token = t.status()["token"]
        t.disabled.write_bytes(config())
        t.reject(True, token)


def main():
    if "def codex_env_state(" not in PANEL.read_text(encoding="utf-8-sig"):
        print("Pending panel build.")
        return 2
    failed = 0
    for case in (existing, disabled, missing, mismatch, conflicting, malformed, mixed, stale):
        try:
            case()
        except Exception as error:
            failed += 1
            reason = str(error) if type(error) is AssertionError else type(error).__name__
            print("FAIL", case.__name__, reason)
        else:
            print("PASS", case.__name__)
    return int(failed > 0)


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
