# -*- coding: utf-8 -*-
"""Clash Verge Rev · Windows 本地分流控制台。使用当前用户的路径和本机内核。"""

import contextlib
import ctypes
import hashlib
import http.client
import io
import json
import msvcrt
import os
import re
import sys
import tempfile
import time
import urllib.parse
from ctypes import wintypes
from pathlib import Path

import yaml

from report import refresh_report
from ui import run_panel

FROZEN = bool(getattr(sys, "frozen", False))
APP = Path(sys.executable if FROZEN else __file__).resolve()
DATA = Path(os.environ["LOCALAPPDATA"]) / "CodexClashPanel"
ROOT = Path(os.environ["APPDATA"]) / "io.github.clash-verge-rev.clash-verge-rev"
ACTIVE = ROOT / "clash-verge.yaml"
PROFILES = ROOT / "profiles.yaml"
SCRIPT = ROOT / "profiles" / "Script.js"
TEMPLATE = (Path(__file__).resolve().parent / "templates" / "routes.js").read_text("utf-8")
BASE_RULES = [
    "PROCESS-NAME,Skydive.exe,订阅代理",
    "AND,((DOMAIN-SUFFIX,chatgpt.com),(OR,((PROCESS-NAME,ChatGPT.exe),(PROCESS-NAME,codex.exe)))),订阅代理",
    "AND,((DOMAIN-SUFFIX,openai.com),(OR,((PROCESS-NAME,ChatGPT.exe),(PROCESS-NAME,codex.exe)))),订阅代理",
    "AND,((DOMAIN-SUFFIX,oaistatic.com),(OR,((PROCESS-NAME,ChatGPT.exe),(PROCESS-NAME,codex.exe)))),订阅代理",
    "AND,((DOMAIN-SUFFIX,oaiusercontent.com),(OR,((PROCESS-NAME,ChatGPT.exe),(PROCESS-NAME,codex.exe)))),订阅代理",
]
LA, AU, PA = "GPT 与 Skydive 出口", "自动 · 订阅代理", "自动 · 跟随订阅"
SC = "自定义直连"
DIRECT_GROUP = {"name": SC, "type": "select", "proxies": ["DIRECT"], "hidden": True}
KEYS = ("sky", "gpt", "sites")
ON = {k: True for k in KEYS}
PIPE_DIR = "\\\\.\\pipe\\"
DIRECT_LIST = []
DIRECT_SETS = []
BACKUP = DATA / "before-panel.js"
SAVED_LIST = DATA / "direct-saved.json"


def need(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def remember(f, data):
    f.parent.mkdir(parents=True, exist_ok=True)
    need(not f.is_symlink() and not f.is_junction(), "配置备份路径无法核实，未写入。")
    if f.exists():
        replace_checked(f, f.read_bytes(), data)
    else:
        with f.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())


def defaults(raw):
    txt = raw.decode("utf-8-sig").strip()
    return not txt or bool(
        re.fullmatch(
            r"(?:// Define main function \(script entry\)[ \t]*\r?\n\s*)?function\s+main\s*\(\s*config\s*(?:,\s*profileName\s*)?\)\s*\{\s*return\s+config\s*;?\s*\}",
            txt,
        )
    )


def stored_profile():
    f = yaml.safe_load(PROFILES.read_bytes())
    entry = next(
        (x for x in f["items"] if x["uid"] == f["current"] and x["type"] in ("remote", "local")), None
    )
    need(entry, "请先在 Clash Verge 选择一个可用订阅。")
    return f["current"], str(entry.get("name") or "本地配置")


def validate_list(values):
    need(isinstance(values, list) and len(values) <= 5000, "直连名单格式或数量异常，未改动。")
    for val in values:
        need(
            isinstance(val, str)
            and re.fullmatch(
                r"(?:DOMAIN(?:-SUFFIX)?,[a-zA-Z0-9._-]{1,253}|IP-CIDR,[0-9.]{7,15}/32)", val
            ),
            "直连名单格式异常，未改动。",
        )
    return values


def direct_rules(values):
    return [r + "," + SC + (",no-resolve" if r.startswith("IP-CIDR,") else "") for r in values]


def script(flags, sets=None):
    if sets is None:
        sets = DIRECT_SETS
    body = TEMPLATE.replace(
        "@@FLAGS@@", json.dumps({k: bool(flags[k]) for k in KEYS}, separators=(",", ":"))
    )
    body = body.replace("@@RULES@@", json.dumps(BASE_RULES, ensure_ascii=False, indent=2))
    return body.replace("@@SETS@@", encoded_groups(sets)).encode("utf-8")


def read_flags(raw):
    if defaults(raw):
        set_metadata(saved_groups())
        return None
    msg = "全局脚本已有其他自定义内容。已保留原脚本，仍可单独管理 Codex 启动代理。"
    norm = raw.decode("utf-8-sig").replace("\r\n", "\n").strip()

    def field(name):
        match = re.search(r"(?m)^var " + name + r" = ", norm)
        need(match, msg)
        try:
            return json.JSONDecoder().raw_decode(norm, match.end())[0]
        except (ValueError, TypeError):
            raise RuntimeError(msg)

    opts = field("LOCAL_FLAGS")
    need(
        type(opts) == dict and set(opts) == set(KEYS) and all(type(x) == bool for x in opts.values()), msg
    )
    set_metadata(field("DIRECT_SETS"))
    need(norm == script(opts).decode("utf8").strip(), msg)
    return opts


def original_script():
    if BACKUP.is_file():
        raw = BACKUP.read_bytes()
        need(defaults(raw), "初始脚本备份有改动，已保留原文件。")
        return raw
    raise RuntimeError("当前电脑没有初始脚本备份。已保留现有配置，可用“关闭额外分流”停用附加规则。")


DEFAULT_SET = "默认分组"


def clean_group_name(name):
    import unicodedata

    need(isinstance(name, str), "请填写分组名称。")
    name = unicodedata.normalize("NFC", name.strip())
    need(1 <= len(name) <= 36, "分组名请填写 1 至 36 个字符。")
    need(
        not name.startswith("-")
        and not any(
            unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp")
            or c in '"\\/\u202a\u202b\u202d\u202e\u2066\u2067\u2068\u2069'
            for c in name
        ),
        "组名请勿使用双引号、斜杠、控制符或开头的短横线。",
    )
    return name


def group_record(name, entries=None):
    return {"name": clean_group_name(name), "enabled": True, "entries": list(entries or [])}


def check_groups(groups):
    msg = "直连分组格式异常，已保留原数据。"
    need(isinstance(groups, list), msg)
    names = set()
    size = 0
    for group in groups:
        need(
            isinstance(group, dict)
            and set(group) == {"name", "enabled", "entries"}
            and type(group["enabled"]) is bool,
            msg,
        )
        name = clean_group_name(group["name"])
        need(group["name"] == name and name.casefold() not in names, "组名已存在，请换一个名称。")
        names.add(name.casefold())
        entries = validate_list(group["entries"])
        need(len(entries) == len(set(entries)), msg)
        size += len(entries)
    need(size <= 5000, "所有分组目前最多共保存 5000 条规则。")
    return groups


def merged_sites(groups, all_groups=False):
    return list(dict.fromkeys(x for g in groups if all_groups or g["enabled"] for x in g["entries"]))


def encoded_groups(groups):
    return json.dumps(groups, ensure_ascii=True, separators=(",", ":"))


def groups_token():
    return hashlib.sha256(encoded_groups(DIRECT_SETS).encode()).hexdigest()


def set_metadata(groups):
    global DIRECT_LIST, DIRECT_SETS
    DIRECT_SETS = check_groups(groups)
    DIRECT_LIST = merged_sites(groups)


def saved_groups():
    if not SAVED_LIST.is_file():
        return []
    data = json.loads(SAVED_LIST.read_bytes())
    need(isinstance(data, dict) and data.get("version") == 4, "直连分组备份格式不匹配，已保留原文件。")
    return check_groups(data.get("groups"))


def find_group(groups, name):
    key = clean_group_name(name).casefold()
    return next((g for g in groups if g["name"].casefold() == key), None)


def edit_groups(arg, agent=False):
    import copy

    if not agent:
        need(arg.get("token") == groups_token(), "名单有新变化，请刷新后再操作。")
    groups = copy.deepcopy(DIRECT_SETS)
    op = arg.get("op")
    name = clean_group_name(arg["name"])
    group = find_group(groups, name)
    if op == "create":
        need(group is None, "组名已存在，请换一个名称。")
        groups.append(group_record(name))
        return check_groups(groups)
    if group is None and op == "add" and agent:
        group = group_record(name)
        groups.append(group)
    need(group is not None, "未找到这个直连分组，请刷新后核对。")
    if op == "rename":
        group["name"] = clean_group_name(arg["new_name"])
    elif op == "toggle":
        need(type(arg.get("enabled")) is bool, "开关状态有误，请刷新。")
        group["enabled"] = arg["enabled"]
    elif op == "delete":
        groups.remove(group)
    elif op == "add":
        need(
            type(arg.get("exact", False)) is bool
            and isinstance(arg.get("values"), list)
            and arg["values"],
            "请输入要添加的网站。",
        )
        additions = [direct_entry(v, arg.get("exact", False)) for v in arg["values"]]
        group["entries"] = list(dict.fromkeys(group["entries"] + additions))
    elif op == "remove":
        gone = set(validate_list(arg["entries"]))
        need(gone, "请选择要移除的网站。")
        if not agent:
            need(gone.issubset(group["entries"]), "条目有变化，请刷新后再试。")
        group["entries"] = [v for v in group["entries"] if v not in gone]
    else:
        raise RuntimeError("无法识别该分组操作。")
    return check_groups(groups)


def agent_text():
    cmd = (
        '"' + str(APP) + '"'
        if FROZEN
        else '"' + str(Path(sys.executable).with_name("python.exe")) + '" "' + str(APP) + '"'
    )
    return (
        "请用本机分流控制台维护自定义直连，程序为 "
        + cmd
        + "。我会告诉你网站和分组。当前选中的是「当前分组」。\n"
        '先用 --list-groups 核对。查看组内网站用 --list-direct --group "组名"。'
        '添加用 --add-direct 域名 [域名...] --group "组名"，不存在的组会自动新建并开启。'
        '移除用 --remove-direct 域名 [域名...] --group "组名"。默认包含子域名，仅匹配单个主机时用 --add-exact 或 --remove-exact。'
        '只传域名，不传账号或路径。仅在我明确要求时才用 --enable-group "组名" 或 --disable-group "组名"。'
        "等待程序退出，检查退出码和 %LOCALAPPDATA%\\CodexClashPanel\\result.json，核对实际分组与开关状态。"
        "保留其他组、总开关、订阅、TUN 和 .env。"
    )


def visible(s):
    s = str(s or "")
    return "名称已隐藏" if re.search(r"://|@|[A-Za-z0-9_-]{38,}|[\r\n]", s) else s[:80]


class Proc(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("usage", wintypes.DWORD),
        ("pid", wintypes.DWORD),
        ("heap", ctypes.c_void_p),
        ("module", wintypes.DWORD),
        ("threads", wintypes.DWORD),
        ("ppid", wintypes.DWORD),
        ("priority", wintypes.LONG),
        ("flags", wintypes.DWORD),
        ("exe", wintypes.WCHAR * 260),
    ]


def core_id():
    k = ctypes.WinDLL("kernel32")
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    handle = wintypes.HANDLE(k.CreateToolhelp32Snapshot(2, 0))
    x = Proc()
    x.size = ctypes.sizeof(x)
    cores = set()
    try:
        ok = k.Process32FirstW(handle, ctypes.byref(x))
        while ok:
            if x.exe.lower() in ("verge-mihomo.exe", "verge-mihomo-alpha.exe"):
                cores.add(x.pid)
            ok = k.Process32NextW(handle, ctypes.byref(x))
    finally:
        k.CloseHandle(handle)
    need(len(cores) == 1, "请先打开 Clash Verge，等代理启动后再点击“刷新状态”。")
    return cores.pop()


def verify_listener(pid, port):
    import socket

    for af, stride, offset in [(2, 24, 8)]:
        size = wintypes.DWORD(256 * 1024)
        buf = ctypes.create_string_buffer(size.value)
        err = ctypes.windll.iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(size), False, af, 3, 0)
        if err:
            continue
        for i in range(wintypes.DWORD.from_buffer(buf).value):
            pos = 4 + stride * i
            if (
                buf[pos + 4 : pos + 8] in (bytes(4), bytes([127, 0, 0, 1]))
                and wintypes.DWORD.from_buffer(buf, pos + stride - 4).value == pid
                and socket.ntohs(wintypes.DWORD.from_buffer(buf, pos + offset).value) == port
            ):
                return
    raise RuntimeError("未核对到当前 Clash 内核的监听端口，请稍后刷新。")


class Reader:
    def __init__(self, stream):
        self.stream = stream

    def makefile(self, *a, **kw):
        return self.stream


class Local:
    def __init__(self):
        self.pid = core_id()
        pipes = [
            x
            for x in os.listdir(PIPE_DIR)
            if re.fullmatch(r"verge-mihomo-(production|sidecar-release)-[a-fA-F0-9]{12,}", x)
        ]
        need(len(pipes) == 1, "暂未找到唯一的 Clash Verge 本地接口，请刷新。")
        self.pipe = PIPE_DIR + pipes[0]
        self.conf = self.get("/configs")
        verify_listener(self.pid, self.conf.get("mixed-port"))

    def get(self, path, data=None):
        verb = "GET" if data is None else "PUT"
        b = (
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
            if data is not None
            else b""
        )
        header = (
            f"{verb} {path} HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(b)}\r\nConnection: close\r\n\r\n"
        ).encode()
        with open(self.pipe, "r+b", buffering=0) as f:
            pid = ctypes.c_ulong()
            need(
                ctypes.windll.kernel32.GetNamedPipeServerProcessId(
                    ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno())), ctypes.byref(pid)
                )
                and pid.value == self.pid,
                "Clash 内核已变更，请稍后刷新。",
            )
            raw = memoryview(header + b)
            while raw:
                n = f.write(raw[:32768])
                if not n:
                    raise OSError("pipe")
                raw = raw[n:]
            resp = http.client.HTTPResponse(Reader(io.BufferedReader(f, 65536)))
            resp.begin()
            body = resp.read()
            need(200 <= resp.status < 300, "Clash 未接受该配置（HTTP " + str(resp.status) + "）。")
            return json.loads(body) if body else {}

    def load(self, value):
        self.get("/configs?force=false", {"payload": value.decode("utf-8-sig")})

    def select(self, name, target):
        self.get("/proxies/" + urllib.parse.quote(name, safe=""), {"name": target})


def trace(ps, name):
    path = []
    while name and name not in path and len(path) < 32:
        path.append(name)
        name = ps.get(name, {}).get("now")
    return path


def outlet_info(ps, uid, opts, rules):
    info = ps.get(LA, {})
    if not (
        opts
        and (opts["sky"] or opts["gpt"])
        and info.get("hidden")
        and info.get("type") == "Selector"
        and any(r["proxy"] == LA for r in rules[:5])
    ):
        return {}
    choices = list(info.get("all", []))
    if not choices or choices[0] not in (AU, PA):
        return {}
    entries = []
    for n in choices:
        path = trace(ps, n)
        end = path[-1] if path else n
        target = {"PASS": "跟随订阅", "DIRECT": "直连", "REJECT": "拦截"}.get(end, visible(end))
        title = "自动匹配" if n == AU else "跟随订阅" if n == PA else visible(n)
        entries.append((n, title if title == target else title + "  →  " + target))
    return dict(uid=uid, entries=entries, current=info.get("now"))


def change_outlet(local, opts, arg):
    uid = stored_profile()[0]
    ps = local.get("/proxies")["proxies"]
    rs = local.get("/rules")["rules"]
    o = outlet_info(ps, uid, opts, rs)
    need(
        o
        and o["uid"] == arg["uid"]
        and arg["previous"] == o["current"]
        and arg["name"] in [e[0] for e in o["entries"]],
        "订阅或出口已变化，请刷新后重试。",
    )
    name = arg["name"]
    need(name not in (LA, SC) and name in ps, "所选项不可用，请刷新。")
    if name != o["current"]:
        try:
            local.select(LA, name)
            need(
                stored_profile()[0] == uid and local.get("/proxies")["proxies"][LA]["now"] == name,
                "出口切换未能核实，请刷新。",
            )
        except Exception:
            if stored_profile()[0] == uid and o["current"] in ps[LA]["all"]:
                local.select(LA, o["current"])
            raise
    return summarize(local, opts)


def report_page():
    DATA.mkdir(exist_ok=True, parents=True)
    report = DATA / "本机分流快照.html"
    refresh_report(report, PIPE_DIR)
    os.startfile(str(report))


def live_count(local):
    try:
        return sum(
            1
            for c in (local.get("/connections").get("connections") or [])
            if (c.get("metadata", {}).get("process") or "").lower() == "codex.exe"
        )
    except Exception:
        return None


def _env_snapshot(port):
    # Never rename a file with other settings, even if it also contains our proxy.
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    need(home.is_absolute() and home.is_dir(), "请先在这台电脑上运行一次 Codex，再点刷新状态。")
    files = (home / ".env", home / ".env.off")
    content = []
    for f in files:
        try:
            s = f.lstat()
        except FileNotFoundError:
            content.append(None)
            continue
        need(
            not (s.st_file_attributes & 0x400) and s.st_nlink == 1 and f.is_file() and s.st_size <= 8192,
            "发现链接或特殊配置，已保留原文件。",
        )
        content.append(f.read_bytes())
    active, inactive = content
    need(
        active is None or inactive is None, "同时存在 .env 和 .env.off，已保留两个文件。请核对后再刷新。"
    )
    raw = active if active is not None else inactive
    old_port = None
    if raw is not None:
        msg = "检测到自定义 .env 设置。为保护其他内容，控制台不会改动该文件。"
        lines = [x.strip() for x in raw.decode("utf-8-sig").splitlines() if x.strip()]
        values = {}
        for line in lines:
            key, sep, val = line.partition("=")
            need(sep and key in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY") and key not in values, msg)
            values[key] = val
        match = re.fullmatch(
            r"http://(?:localhost|127[.]0[.]0[.]1):([0-9]{1,5})/?", values.get("HTTP_PROXY", "")
        )
        need(
            match
            and values.get("HTTPS_PROXY") == values["HTTP_PROXY"]
            and values.get("NO_PROXY") in ("localhost,127.0.0.1,::1", "127.0.0.1,localhost,::1"),
            msg,
        )
        old_port = int(match[1])
        need(1 <= old_port <= 65535, msg)
    mode = "off" if active is None else "on" if port is None or port == old_port else "mismatch"
    token = hashlib.sha256(repr((str(home), port, content)).encode()).hexdigest()
    status = dict(mode=mode, port=port, file_port=old_port, token=token, detail="")
    return status, files, tuple(content)


def codex_env_state(port):
    try:
        return _env_snapshot(port)[0]
    except (RuntimeError, UnicodeError, OSError) as e:
        msg = str(e) if isinstance(e, RuntimeError) else "无法安全读取 Codex 配置，已保留原文件。"
        return dict(mode="blocked", port=port, file_port=None, token="", detail=msg)


def _env_publish(files, before, after):
    # Windows rename refuses an existing target. A normal on/off round trip
    # therefore keeps the original bytes, permissions and timestamp.
    if before == after:
        return

    def current():
        return tuple(f.read_bytes() if f.exists() else None for f in files)

    stale = "代理配置刚刚发生变化，请刷新后再试。"
    need(current() == before, stale)
    src = next((i for i, b in enumerate(before) if b is not None), None)
    dst = next((i for i, b in enumerate(after) if b is not None), None)
    if src is None:
        fd, tmp = tempfile.mkstemp(prefix=".proxy-", suffix=".tmp", dir=files[dst].parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(after[dst])
                stream.flush()
                os.fsync(stream.fileno())
            need(current() == before, stale)
            os.rename(tmp, files[dst])
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    elif dst is None:
        # Only on rollback of a file created by this same operation.
        need(current() == before, stale)
        files[src].unlink()
    else:
        f = files[src]
        if before[src] != after[dst]:
            replace_checked(f, before[src], after[dst])
        if src != dst:
            try:
                need(f.read_bytes() == after[dst], stale)
                os.rename(f, files[dst])
            except Exception:
                if before[src] != after[dst] and f.exists() and f.read_bytes() == after[dst]:
                    replace_checked(f, after[dst], before[src])
                raise
    need(current() == after, stale)


@contextlib.contextmanager
def _env_change(port, desired, token):
    try:
        state, files, before = _env_snapshot(port)
        need(
            type(desired) == bool and token and state["token"] == token,
            "Codex 配置或 Clash 端口已变化，请刷新后再试。",
        )
        raw = before[0] if before[0] is not None else before[1]
        if desired:
            need(type(port) == int and 0 < port <= 65535, "请先启动 Clash Verge 并刷新状态。")
            if raw is None:
                raw = (
                    f"HTTP_PROXY=http://127.0.0.1:{port}\r\nHTTPS_PROXY=http://127.0.0.1:{port}\r\n"
                    "NO_PROXY=localhost,127.0.0.1,::1\r\n"
                ).encode()
            elif state["file_port"] != port:
                raw, n = re.subn(
                    rb"(http://(?:127[.]0[.]0[.]1|localhost):)[0-9]+",
                    lambda m: m[1] + str(port).encode(),
                    raw,
                )
                need(n == 2, "无法安全匹配本地代理端口，保留原文件。")
            after = (raw, None)
        else:
            after = (None, raw)
        _env_publish(files, before, after)
    except (OSError, UnicodeError) as e:
        raise RuntimeError("Codex 配置可能被占用或无法写入，请刷新检查。") from e
    try:
        check = _env_snapshot(port)
        need(
            check[0]["mode"] == ("on" if desired else "off") and check[2] == after,
            "Codex 启动代理核对失败。",
        )
        yield before != after
    except Exception:
        if before != after:
            try:
                _env_publish(files, after, before)
            except Exception as error:
                raise RuntimeError("Codex 配置同时发生了变化，未能还原，请刷新核对启动代理。") from error
        raise


def set_codex_env(port, desired, token):
    with _env_change(port, desired, token) as changed:
        return changed


def direct_entry(value, exact=False):
    """只保存规范化后的主机名。离线拦截常见公共后缀，不做联网查询。"""
    import re
    from urllib.parse import urlsplit

    message = "请输入单个完整域名或 http(s) 网址，不含账号、密码、空格、通配符或 IP 地址。"
    raw = value.strip(" ") if isinstance(value, str) else ""
    if not raw or re.search(r"[\s\x00-\x1f\x7f-\x9f\\]", raw):
        raise RuntimeError(message)
    try:
        if "://" in raw:
            url = urlsplit(raw)
            if (
                url.scheme not in ("http", "https")
                or not url.hostname
                or "@" in url.netloc
                or "[" in url.netloc
                or url.netloc.endswith(":")
                or url.port == 0
            ):
                raise ValueError()
            raw = url.hostname
        host = re.sub("[。．｡]", ".", raw).lower().removesuffix(".")
        labels = []
        for part in host.split("."):
            ascii_name = part.encode("idna").decode("ascii")
            if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", ascii_name):
                raise ValueError()
            # 校验手工输入的 punycode，避免把歧义字符静默映射到另一个站点。
            decoded = ascii_name.encode("ascii").decode("idna")
            if not part.isascii() and decoded != part:
                raise ValueError()
            labels.append(ascii_name)
        host = ".".join(labels)
        if len(host) > 253 or not re.fullmatch(r"[a-z]{2,63}|xn--[a-z0-9-]+", labels[-1]):
            raise ValueError()
    except ValueError:
        raise RuntimeError(message) from None

    common_cc = (
        "ac ad asn biz co com ed edu firm gen go gob gov govt gr id info int lg ltd me med mil "
        "ne net nic nom or org plc pro res sch school web"
    ).split()
    cn_regions = "ah bj cq fj gd gs gx gz ha hb he hi hk hl hn jl js jx ln mo nm nx qh sc sd sh sn sx tj tw xj xz yn zj".split()
    shared = (
        "github.io gitlab.io pages.dev workers.dev vercel.app netlify.app appspot.com blogspot.com "
        "wordpress.com cloudfront.net amazonaws.com s3.amazonaws.com azurewebsites.net herokuapp.com "
        "web.app firebaseapp.com uk.com us.com eu.com cn.com"
    ).split()
    if (
        len(labels) < 2
        or host in shared
        or (
            len(labels) == 2
            and (len(labels[-1]) == 2 or labels[-1].startswith("xn--"))
            and (labels[0] in common_cc or labels[0] in ("xn--55qx5d", "xn--io0a7i"))
        )
        or (len(labels) == 2 and labels[-1] == "cn" and labels[0] in cn_regions)
        or re.fullmatch(r"k12\.[a-z]{2}\.us", host)
    ):
        raise RuntimeError("这个范围过大，请填写具体网站的完整域名，例如 www.example.com。")
    return ("DOMAIN," if exact else "DOMAIN-SUFFIX,") + host


def summarize(local, opts):
    uid, label = stored_profile()
    ps = local.get("/proxies")["proxies"]
    rules = local.get("/rules")["rules"]
    default = next((r["proxy"] for r in rules if r["type"] == "Match"), "")
    installed = opts is not None
    gpt_chain = trace(ps, LA) if LA in ps else []
    chain = gpt_chain or trace(ps, default)
    actual = chain[-1] if chain else ""
    group = next((s for s in chain if s not in (LA, AU, PA)), default)
    tag = SC
    direct_path = trace(ps, tag)
    warns = []
    env = codex_env_state(local.conf["mixed-port"])
    outlet = outlet_info(ps, uid, opts, rules)
    is_proxy = bool(
        actual
        and actual.upper() not in ("DIRECT", "PASS", "REJECT", "REJECT-DROP", "COMPATIBLE", "GLOBAL", "")
        and str(ps.get(actual, {}).get("type", "")).lower()
        not in ("direct", "pass", "reject", "rejectdrop", "compatible", "dns")
    )
    relevant = [r for r in rules[: len(DIRECT_LIST) + 5] if not r.get("extra", {}).get("disabled")]
    sky = any(
        r["proxy"] == LA and r["type"] == "ProcessName" and r["payload"].lower() == "skydive.exe"
        for r in relevant
    )
    gpt = (
        sum(
            r["proxy"] == LA and r["type"].upper() == "AND" and "codex.exe" in r["payload"].lower()
            for r in relevant
        )
        == 4
    )
    sites = bool(
        opts
        and opts["sites"]
        and DIRECT_LIST
        and sum(r["proxy"] == tag for r in relevant) == len(DIRECT_LIST)
        and direct_path
        and direct_path[-1] == "DIRECT"
    )
    can_proxy = True
    if installed:
        if (opts["sky"] or opts["gpt"]) and not gpt_chain:
            can_proxy = False
            warns.append("未找到可用的代理组或存在同名组，GPT 和 Skydive 跟随原订阅。")
        elif gpt_chain and not is_proxy:
            warns.append("当前出口没有指向代理节点。请点“选择出口”查看可用的线路。")
        elif gpt_chain and len(gpt_chain) > 1 and gpt_chain[1] != AU:
            warns.append("GPT 和 Skydive 使用手选出口。可在“选择出口”中恢复自动匹配。")
        if opts["sites"] and DIRECT_LIST and not sites:
            warns.append("自定义直连未生效，可能有同名代理组或规则冲突。")
        if gpt_chain and (sky != opts["sky"] or gpt != opts["gpt"]):
            warns.append("当前订阅的其他规则可能调整了优先级，请检查 Clash 的规则页。")
    return {
        "installed": installed,
        "profile": visible(label),
        "mode": local.conf["mode"],
        "tun": local.conf.get("tun", {}).get("enable", False),
        "group": visible(group),
        "node": {"DIRECT": "直连", "PASS": "跟随订阅", "REJECT": "拦截"}.get(actual, visible(actual)),
        "sky": sky,
        "gpt": gpt,
        "sites": sites,
        "warning": " ".join(warns),
        "can_proxy": can_proxy,
        "outlet": outlet,
        "env": env,
        "using_proxy": is_proxy,
        "codex_live": live_count(local),
        "direct_enabled": bool(opts and opts["sites"]),
        "direct_count": sum(len(g["entries"]) for g in DIRECT_SETS),
        "direct_active_count": len(DIRECT_LIST) if sites and local.conf["mode"] == "rule" else 0,
        "direct_groups": json.loads(encoded_groups(DIRECT_SETS)),
        "groups_token": groups_token(),
        "direct_entries": merged_sites(DIRECT_SETS, True),
        "agent_prompt": agent_text(),
    }


def plan_routes(cfg, flags, entries=None):
    if entries is None:
        entries = DIRECT_LIST
    """与全局脚本 plan() 同步。控制台只解析配置数据，无须安装 Node.js。"""

    def seq(v):
        return v if isinstance(v, list) else []

    def js_keys(mapping):
        # JavaScript 的 Object.keys 对整数形式的名称先按索引排序。
        indices, others = [], []
        for k in mapping:
            k = str(k)
            if re.fullmatch(r"0|[1-9][0-9]{0,9}", k) and int(k) < 4294967295:
                indices.append(k)
            else:
                others.append(k)
        return sorted(indices, key=int) + others

    fields = {
        "name",
        "type",
        "proxies",
        "hidden",
        "use",
        "include-all",
        "include-all-proxies",
        "include-all-providers",
    }
    groups = [
        {k: v for k, v in g.items() if k in fields}
        for g in seq(cfg.get("proxy-groups"))
        if isinstance(g, dict)
    ]
    rules = seq(cfg.get("rules"))

    def safe_name(n):
        return (
            isinstance(n, str)
            and n.strip()
            and not re.search(r"[,()\r\n]", n)
            and not re.fullmatch(
                r"global|direct|reject.*|pass.*|compatible|dns|block|drop|bypass", n.strip(), re.I
            )
            and not re.search(
                r"直连|直連|拒绝|拒絕|拦截|攔截|广告|廣告|去广|去廣|屏蔽|回国|回國|国内专用|中国大陆|"
                r"剩余流量|距离下次|到期时间|流量重置|blocklist|direct|reject|bypass|adblock",
                n,
                re.I,
            )
        )

    proxies = [p for p in seq(cfg.get("proxies")) if isinstance(p, dict)]
    nodes = {
        p["name"]: True
        for p in proxies
        if safe_name(p.get("name"))
        and not re.fullmatch(
            r"direct|reject|reject-drop|pass|dns|compatible", str(p.get("type") or ""), re.I
        )
    }
    providers = js_keys(cfg.get("proxy-providers") or {})
    by_name = {g["name"]: g for g in groups if g.get("name")}
    occupied = {p.get("name") for p in proxies + groups}.union(providers)
    confirmed = set()

    def reachable(n, seen=()):
        if not safe_name(n) or n in seen or len(seen) > 32:
            return False
        if n in nodes or n in confirmed:
            return True
        g = by_name.get(n)
        if not g or not re.fullmatch(
            r"select|url-test|fallback|load-balance|relay", str(g.get("type") or ""), re.I
        ):
            return False
        if (
            ((g.get("include-all") or g.get("include-all-proxies")) and nodes)
            or ((g.get("include-all") or g.get("include-all-providers")) and providers)
            or any(u in providers for u in seq(g.get("use")))
            or any(reachable(p, seen + (n,)) for p in seq(g.get("proxies")))
        ):
            confirmed.add(n)
            return True
        return False

    names = [g["name"] for g in groups if reachable(g.get("name"))]
    late = hint = ai = ""
    for rule in rules:
        if not isinstance(rule, str):
            continue
        parts = rule.split(",")
        kind = parts[0].lower()
        if kind.strip() in ("match", "final") and len(parts) > 1 and parts[1]:
            target = parts[1].strip()
            if reachable(target):
                late = target
            break
        if len(parts) < 3:
            continue
        key = parts[1].lower()
        target = parts[2].strip()
        if (
            not ai
            and kind in ("domain-suffix", "domain", "geosite", "rule-set")
            and key in ("openai", "chatgpt", "chatgpt.com", "openai.com", "openai-chatgpt")
            and reachable(target)
        ):
            ai = target
        if (
            not hint
            and kind in ("geosite", "rule-set")
            and key in ("geolocation-!cn", "gfw", "proxy")
            and reachable(target)
        ):
            hint = target

    def find(pattern):
        return next((n for n in names if re.search(pattern, n, re.I)), "")

    choice = (
        ai
        or find(r"open[\s_-]?ai|chat[\s_-]?gpt")
        or late
        or hint
        or find(
            r"国外默认|國外默認|节点选择|節點選擇|代理选择|代理選擇|代理节点|境外代理|国外代理|国际出口|国外流量|海外流量|手动选择|手動選擇|"
            r"(^|[^a-z])(proxy|proxies|select|outbound|global proxy)([^a-z]|$)"
        )
        or find(r"自动选择|自動選擇|故障转移|自動測速|自动测速|url-test|auto.select|fallback")
    )
    if (
        not choice
        and len(names) == 1
        and not find(r"视频|流媒|媒体|游戏|下载|电视|影音|港台|netflix|telegram|disney|steam|game|media")
    ):
        if not any(
            re.fullmatch(r"DIRECT|REJECT.*|PASS.*|GLOBAL", str(x), re.I)
            for x in seq(by_name[names[0]].get("proxies"))
        ):
            choice = names[0]
    if not choice and not groups and len(nodes) == 1:
        choice = next(iter(nodes))
    options = names or js_keys(nodes)
    conflict = bool(occupied.intersection((LA, AU, PA)))
    direct_conflict = SC in occupied
    extra, added = [], []
    if (flags["sky"] or flags["gpt"]) and not conflict and (choice or options or providers):
        auto = AU if choice else PA
        route = dict(name=LA, type="select", proxies=[auto] + options)
        if not names and providers:
            route["use"] = providers
        added.extend([route, dict(name=auto, type="select", hidden=True, proxies=[choice or "PASS"])])
        for i, rule in enumerate(BASE_RULES[:5]):
            if flags["sky" if i == 0 else "gpt"]:
                extra.append(rule.rsplit(",", 1)[0] + "," + LA)
    if flags["sites"] and entries and not direct_conflict:
        extra.extend(direct_rules(entries))
        added.extend([DIRECT_GROUP])
    return dict(
        rules=extra,
        groups=[dict(g, hidden=True) for g in added],
        chosen=choice,
        conflict=conflict,
        directConflict=direct_conflict,
    )


def plain_config(conf, opts):
    # 移除本工具的前缀后重新生成并核对完整配置。
    base = dict(conf)
    rules = (conf.get("rules") or [])[:]
    groups = (conf.get("proxy-groups") or [])[:]
    reserved = []
    if opts is not None:
        head = []
        if opts["sky"]:
            head.append(BASE_RULES[0].rsplit(",", 1)[0] + "," + LA)
        if opts["gpt"]:
            head.extend(x.rsplit(",", 1)[0] + "," + LA for x in BASE_RULES[1:5])
        if head and rules[: len(head)] == head:
            rules = rules[len(head) :]
            reserved.extend([LA, AU, PA])
        direct = direct_rules(DIRECT_LIST)
        if opts["sites"] and direct and rules[: len(direct)] == direct:
            rules = rules[len(direct) :]
            reserved.extend([SC])
        groups = [g for g in groups if g.get("name") not in reserved]
    base["rules"] = rules
    base["proxy-groups"] = groups
    return base


def apply_plan(base, opts, entries=None):
    if opts is None:
        return {"rules": [], "groups": []}
    return plan_routes(base, opts, entries)


def is_plan(conf, base, p):
    return (conf.get("rules") or []) == p["rules"] + base["rules"] and (
        conf.get("proxy-groups") or []
    ) == base["proxy-groups"] + p["groups"]


def make_bytes(data, conf, base, old, new):
    # 仅更新 rules 和 proxy-groups 的前后缀。其他 YAML 项包括节点密钥逐字保留。
    need(is_plan(conf, base, old), "订阅或局部扩展改动了生效规则。为保留这些改动，控制台没有覆盖配置。")
    src = data.decode("utf-8-sig")
    eol = "\r\n" if "\r\n" in src else "\n"

    def dumpseq(seq):
        if not seq:
            return ""
        return yaml.safe_dump(
            seq, allow_unicode=True, sort_keys=False, width=1000000, default_flow_style=False
        ).replace("\n", eol)

    for key in ("rules", "proxy-groups"):
        k = "rules" if key == "rules" else "groups"
        if old[k] == new[k]:
            continue
        found = re.search("(?m)^" + key + r":[^\n]*(?:\n|$)", src)
        if found:
            m = re.search(r"(?m)^[^\s\-\#][^:\n]*:", src[found.end() :])
            end = found.end() + m.start() if m else len(src)
            start = found.start()
            orig = src[found.end() : end]
            offsets = [m.start() for m in re.finditer(r"(?m)^-(?: |\r?$)", orig)]
            offsets.append(len(orig))
            need(len(offsets) - 1 == len(conf.get(key) or []), "Clash 运行文件的列表格式已变化，未写入。")
            if k == "rules":
                content = dumpseq(new[k]) + orig[offsets[len(old[k])] :]
            else:
                content = orig[: offsets[len(base[key])]] + dumpseq(new[k])
        else:
            need(not old[k] and not base[key], "当前配置缺少必要字段。")
            if not src.endswith("\n"):
                src += eol
            start = end = len(src)
            content = dumpseq(new[k])
        piece = key + ":" + (eol + content if content else " []" + eol)
        src = src[:start] + piece + src[end:]
    result = src.encode("utf8")
    check = yaml.safe_load(result)
    need(
        is_plan(check, base, new)
        and all(check.get(k) == conf[k] for k in conf if k not in ("rules", "proxy-groups")),
        "核对发现订阅其他设置有变化，已取消保存。",
    )
    return result


def replace_checked(f, before, after):
    if before == after:
        return
    fd, tmp = tempfile.mkstemp(prefix=".local-route-", suffix=".tmp", dir=f.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(after)
            stream.flush()
            os.fsync(stream.fileno())
        for pause in (0, 0.04, 0.09, 0.18, 0.3, 0.5, 0.75):
            if pause:
                time.sleep(pause)
            try:
                need(f.read_bytes() == before, "文件有其他变化，请刷新后重试。")
                os.replace(tmp, f)
                break
            except PermissionError as err:
                if pause == 0.75 or getattr(err, "winerror", 0) not in (5, 32, 33):
                    raise RuntimeError("配置文件正在被占用或不可写，请刷新后重试。") from err
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def signature(rs):
    return [(r["type"], r["payload"], r["proxy"]) for r in rs]


def reconcile(local, uid, source, opts, want, sets):
    entries = merged_sites(sets)
    raw = ACTIVE.read_bytes()
    cfg = yaml.safe_load(raw)
    need(
        cfg.get("mode", "rule") == local.conf["mode"]
        and bool((cfg.get("tun") or {}).get("enable"))
        == bool((local.conf.get("tun") or {}).get("enable"))
        and cfg.get("mixed-port") == local.conf.get("mixed-port"),
        "Clash 模式或端口刚发生变化，请刷新。",
    )
    base = plain_config(cfg, opts)
    prior = apply_plan(base, opts)
    new = apply_plan(base, want, entries)
    if want and want["sites"] and entries:
        need(not new.get("directConflict"), "订阅有同名的自定义直连组，已保留原配置。")
    after = make_bytes(raw, cfg, base, prior, new)
    newsource = original_script() if want is None else script(want, sets=sets)
    rs = local.get("/rules")["rules"]
    orig = signature(rs)
    need(
        len(rs) == len(cfg.get("rules", []))
        and not any((r.get("extra") or {}).get("disabled") for r in rs),
        "当前内核有临时禁用的规则或正在更新。请先确认后刷新。",
    )
    ps = local.get("/proxies")["proxies"]
    prevchoice = {
        g["name"]: ps.get(g["name"], {}).get("now")
        for g in base["proxy-groups"]
        if g.get("type") == "select"
    }
    was = {
        g["name"]: ps.get(g["name"], {}).get("now") for g in prior["groups"] if g.get("type") == "select"
    }
    if LA in was and any(g.get("name") == LA and was[LA] in g.get("proxies", []) for g in new["groups"]):
        prevchoice[LA] = was[LA]
    need(
        stored_profile()[0] == uid and ACTIVE.read_bytes() == raw and SCRIPT.read_bytes() == source,
        "订阅已变化，请重新打开控制台。",
    )
    changed = False
    try:
        replace_checked(SCRIPT, source, newsource)
        replace_checked(ACTIVE, raw, after)
        if after != raw:
            changed = True
            local.load(after)
        final = local.get("/rules")["rules"]
        need(
            signature(final)[len(new["rules"]) :] == orig[len(prior["rules"]) :]
            and [r["proxy"] for r in final[: len(new["rules"])]]
            == [x.replace(",no-resolve", "").rsplit(",", 1)[1] for x in new["rules"]],
            "原订阅规则或优先级核对未通过。",
        )
        active_ps = local.get("/proxies")["proxies"]
        for name, choice in prevchoice.items():
            p = active_ps.get(name, {})
            if choice and p.get("now") != choice and choice in p.get("all", []):
                local.select(name, choice)
        verify = local.get("/configs")
        need(
            verify["mode"] == local.conf["mode"]
            and verify["tun"]["enable"] == local.conf["tun"]["enable"]
            and verify["mixed-port"] == local.conf["mixed-port"],
            "网络模式核对未通过。",
        )
        need(
            stored_profile()[0] == uid
            and SCRIPT.read_bytes() == newsource
            and ACTIVE.read_bytes() == after,
            "订阅加载过程中发生变化。",
        )
        verify_ps = local.get("/proxies")["proxies"]
        need(
            all(not c or verify_ps.get(n, {}).get("now") == c for n, c in prevchoice.items()),
            "原订阅的代理选择未能保留。",
        )
        need(read_flags(newsource) == want and DIRECT_SETS == sets, "分组保存核对未通过。")
        result = summarize(local, want)
        if want and want["sites"] and entries:
            need(result["sites"], "名单规则未全部生效。")
        return result
    except Exception as err:
        try:
            if SCRIPT.read_bytes() == newsource:
                replace_checked(SCRIPT, newsource, source)
            if not changed and ACTIVE.read_bytes() == raw and SCRIPT.read_bytes() == source:
                read_flags(source)
            elif stored_profile()[0] == uid and ACTIVE.read_bytes() == after:
                replace_checked(ACTIVE, after, raw)
                if changed:
                    local.load(raw)
                restored = local.get("/proxies")["proxies"]
                for n, c in {**prevchoice, **was}.items():
                    if (
                        c
                        and c != restored.get(n, {}).get("now")
                        and c in restored.get(n, {}).get("all", [])
                    ):
                        local.select(n, c)
                read_flags(source)
                need(signature(local.get("/rules")["rules"]) == orig, "无法确认原规则。")
            else:
                raise RuntimeError("订阅已切换。")
        except Exception:
            raise RuntimeError(
                "同时检测到其他配置变化，未覆盖新变动。请在 Clash Verge 重新应用当前订阅并刷新。"
            ) from err
        raise RuntimeError(
            "本次修改已撤回。"
            + (str(err) if isinstance(err, RuntimeError) else "本地接口连接异常，请刷新。")
        ) from err


def read_panel(local, offline=""):
    if not local:
        return dict(installed=False, offline=True, env=codex_env_state(None), warning=offline)
    port = local.conf["mixed-port"]
    try:
        return summarize(local, read_flags(SCRIPT.read_bytes()))
    except Exception as e:
        message = (
            str(e)
            if isinstance(e, RuntimeError)
            else "无法读取分流设置，请确认 Clash Verge Rev 已选择订阅。"
        )
        return dict(
            installed=False,
            locked=True,
            env=codex_env_state(port),
            mode=local.conf.get("mode"),
            tun=local.conf.get("tun", {}).get("enable", False),
            warning=message,
        )


def panel_call(action, arg=None):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    lock = wintypes.HANDLE(kernel.CreateMutexW(None, False, "Local\\ClashVergeLocalSwitchPanelV1"))
    need(
        lock.value and kernel.WaitForSingleObject(lock, 4500) in (0, 128),
        "另一个控制台正在保存，请稍后刷新。",
    )
    try:
        error = ""
        try:
            local = Local()
        except (RuntimeError, OSError) as e:
            if action not in ("read", "env"):
                raise
            error = (
                str(e) if isinstance(e, RuntimeError) else "请先启动 Clash Verge Rev，等内核启动后刷新。"
            )
            local = None
        if action == "read":
            return read_panel(local, error)
        if action == "report":
            report_page()
            return read_panel(local)
        port = local.conf["mixed-port"] if local else None
        if action == "env":
            changed = set_codex_env(port, arg["enable"], arg["token"])
            return dict(read_panel(local, error), env_changed=changed)
        source = SCRIPT.read_bytes()
        opts = read_flags(source)
        if action == "outlet":
            return change_outlet(local, opts, arg)
        uid = stored_profile()[0]
        sets = DIRECT_SETS
        if action == "set":
            need(
                opts is not None
                and isinstance(arg, dict)
                and all(k in KEYS and type(v) == bool for k, v in arg.items()),
                "请刷新后重试。",
            )
            new = {**opts, **arg}
        elif action == "restore":
            need(opts is not None, "已还原，请刷新。")
            new = None
        elif action in ("install", "recommend"):
            need(opts is None or action == "recommend", "通用配置已开启，请刷新。")
            new = ON.copy()
        elif action in ("group", "agent_group"):
            need(opts is not None, "请先在分流控制台启用额外分流。")
            sets = edit_groups(arg, agent=action == "agent_group")
            if sets == DIRECT_SETS:
                return summarize(local, opts)
            new = opts.copy()
        else:
            raise RuntimeError("无法识别该操作。")
        cfg = yaml.safe_load(PROFILES.read_bytes())
        need(
            any(
                x.get("type") == "script" and x.get("uid") == "Script" and x.get("file") == "Script.js"
                for x in cfg["items"]
            )
            and not SCRIPT.is_symlink()
            and not ACTIVE.is_symlink(),
            "未识别全局脚本位置，已保留原配置。",
        )
        if opts is None:
            need(defaults(source), "请先确认原全局脚本。")
            remember(BACKUP, source)
        if action == "restore":
            remember(
                SAVED_LIST,
                json.dumps(dict(version=4, groups=sets), ensure_ascii=False, indent=2).encode(),
            )
        ctx = (
            _env_change(port, True, arg["token"])
            if action == "recommend"
            else contextlib.nullcontext(False)
        )
        with ctx as changed:
            result = reconcile(local, uid, source, opts, new, sets)
            return dict(result, env_changed=bool(changed))
    finally:
        kernel.ReleaseMutex(lock)
        kernel.CloseHandle(lock)


def agent_command(args):
    # Use the same validation and mutex as the graphical controls.
    try:
        cmd, params = args[0], list(args[1:])
        name = None
        if "--group" in params:
            i = params.index("--group")
            need(i + 1 < len(params) and params.count("--group") == 1, "请指定一个分组。")
            name = clean_group_name(params[i + 1])
            del params[i : i + 2]
        checked = []
        if cmd in ("--status", "--list-groups", "--list-direct"):
            need(not params and (cmd == "--list-direct" or not name), "请核对查询选项。")
            data = panel_call("read")
        elif cmd in ("--enable-group", "--disable-group", "--create-group", "--rename-group"):
            need(
                not name and len(params) == (2 if cmd == "--rename-group" else 1),
                "请提供正确的分组名称。",
            )
            name = clean_group_name(params[0])
            arg = {"name": name}
            if cmd == "--create-group":
                arg["op"] = "create"
            elif cmd == "--rename-group":
                name = clean_group_name(params[1])
                arg.update(op="rename", new_name=name)
            else:
                arg.update(op="toggle", enabled=cmd == "--enable-group")
            data = panel_call("agent_group", arg)
        elif cmd in ("--add-direct", "--remove-direct", "--add-exact", "--remove-exact"):
            need(params, "请输入要操作的域名。")
            exact = cmd.endswith("-exact")
            checked = list(dict.fromkeys(direct_entry(v, exact) for v in params))
            name = name or DEFAULT_SET
            if cmd.startswith("--add-"):
                arg = dict(op="add", name=name, values=params, exact=exact)
            else:
                arg = dict(op="remove", name=name, entries=checked)
            data = panel_call("agent_group", arg)
        else:
            raise RuntimeError(
                '可使用 --status、--list-groups、--list-direct 或 --add-direct 域名 --group "组名"。'
            )
        need(
            not data.get("locked") and not data.get("offline"),
            data.get("warning") or "请先启动 Clash Verge Rev。",
        )
        groups = data["direct_groups"]
        result = dict(
            ok=True,
            installed=data["installed"],
            mode=data["mode"],
            tun=data["tun"],
            port=data["env"]["port"],
            codex_env=data["env"]["mode"],
            codex_connections=data.get("codex_live"),
            skydive=data["sky"],
            gpt=data["gpt"],
            direct_enabled=data["direct_enabled"],
            direct_active=bool(data["direct_active_count"]),
            direct_count=data["direct_count"],
            direct_active_count=data["direct_active_count"],
            group_count=len(groups),
            warning=data["warning"],
        )
        group = find_group(groups, name) if name else None
        if name:
            need(group is not None, "找不到该分组，请先用 --list-groups 查询。")
            result.update(
                group=group["name"],
                group_enabled=group["enabled"],
                group_count_entries=len(group["entries"]),
            )
        if cmd == "--list-groups":
            result["groups"] = [
                dict(name=g["name"], enabled=g["enabled"], count=len(g["entries"])) for g in groups
            ]
        if cmd == "--list-direct":
            result["entries"] = group["entries"] if group else data["direct_entries"]
        if checked:
            need(
                all((v in group["entries"]) == cmd.startswith("--add-") for v in checked),
                "分组名单未通过核对。",
            )
            result["checked"] = checked
    except Exception as e:
        result = dict(
            ok=False,
            error=str(e) if isinstance(e, RuntimeError) else "无法完成操作，请在本机控制台刷新检查。",
        )
    result["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    text = json.dumps(result, ensure_ascii=False, indent=2)
    try:
        remember(DATA / "result.json", text.encode("utf-8"))
    except Exception:
        return 2
    if sys.stdout:
        try:
            print(text, flush=True)
        except Exception:
            pass
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit(agent_command(sys.argv[1:]))
    run_panel(panel_call)
