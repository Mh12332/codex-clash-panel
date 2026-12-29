import ctypes
import http.client
import ipaddress
import json
import msvcrt
import os
import re
import subprocess
from pathlib import Path


def refresh_report(DEST, PIPE_DIR):
    import winreg
    from collections import Counter
    from datetime import datetime

    TEMPLATE = (Path(__file__).resolve().parent / "templates" / "snapshot.html").read_text("utf8")

    def connections():
        ps = r"""
        $ErrorActionPreference = 'Stop'
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
        $names = @{}
        foreach($p in Get-Process){$names[$p.Id]=$p.ProcessName}
        $items=Get-NetTCPConnection -ErrorAction Stop | Where-Object {
           ($_.State -eq 'Established') -or ($_.State -eq 'Listen' -and $names[[int]$_.OwningProcess] -like '*mihomo*')
        } | ForEach-Object {
            [PSCustomObject]@{name=$names[[int]$_.OwningProcess];pid=[int]$_.OwningProcess;port=[int]$_.LocalPort;remote=$_.RemoteAddress;dest=[int]$_.RemotePort;listen=[bool]($_.State -eq 'Listen')}
        }
        ConvertTo-Json -InputObject @($items) -Compress
        """
        exe = (
            Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        )
        out = subprocess.run(
            [str(exe), "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            timeout=30,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return json.loads(out.stdout.decode("utf-8-sig"))

    class LocalResponse:
        def __init__(self, stream):
            self.stream = stream

        def makefile(self, *args, **kwargs):
            return self.stream

    def local_info(owners):
        possible = [
            x
            for x in os.listdir(PIPE_DIR)
            if re.fullmatch(r"verge-mihomo-(production|sidecar-release)-[0-9a-f]{12,}", x)
        ]
        if len(possible) != 1:
            raise RuntimeError("未找到唯一的 Clash Verge 本机管理接口，请确认 Clash Verge 正在运行。")

        def get(path):
            with open(PIPE_DIR + possible[0], "r+b", buffering=0) as f:
                pid = ctypes.c_ulong()
                if (
                    not ctypes.windll.kernel32.GetNamedPipeServerProcessId(
                        ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno())), ctypes.byref(pid)
                    )
                    or pid.value not in owners
                ):
                    raise RuntimeError("本机端口与 Clash 服务进程不一致，已停止查询。")
                f.write(
                    ("GET " + path + " HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n").encode(
                        "ascii"
                    )
                )
                r = http.client.HTTPResponse(LocalResponse(f))
                r.begin()
                if r.status != 200:
                    raise RuntimeError("Clash 本地接口暂时不可用。")
                return json.loads(r.read())

        conf = get("/configs")
        live = get("/connections").get("connections") or []
        rules = get("/rules")["rules"]
        proxies = get("/proxies")["proxies"]
        return conf, live, rules, proxies

    def sysproxy():
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        ) as reg:

            def get(s):
                try:
                    return winreg.QueryValueEx(reg, s)[0]
                except OSError:
                    return None

            host = str(get("ProxyServer") or "")
            if get("AutoConfigURL"):
                return "自动配置"
            if not get("ProxyEnable"):
                return "关闭"
            return host if re.fullmatch(r"(localhost|127\.0\.0\.1):\d+", host) else "已开启"

    def safe(value):
        text = str(value or "")
        if len(text) > 185 or re.search(
            r"(?i)(://|@|[A-Za-z0-9_-]{36,}|\b(?:\d{1,3}\.){3}\d{1,3}:\d+)", text
        ):
            return "已隐藏"
        return text

    def path_label(value):
        if re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", str(value)):
            return "节点地址已隐藏"
        return safe(value)

    def export():
        rows = connections()
        owners = {r["pid"] for r in rows if r["listen"] and "mihomo" in (r["name"] or "").lower()}
        conf, live, raw, ps = local_info(owners)
        port = conf["mixed-port"]
        if not any(r["pid"] in owners and r["listen"] and r["port"] == port for r in rows):
            raise RuntimeError("Clash 混合端口未就绪。")
        name_map = {}
        for r in rows:
            if r["name"]:
                name_map[r["name"].lower()] = r["name"]

        def app(name):
            n = re.sub(r"(?i)\.exe$", "", name or "")
            if not n:
                return "未识别进程"
            return safe(name_map.get(n.lower(), n)) + ".exe"

        def follow(key):
            path = []
            while key and key not in path and len(path) < 12:
                path.append(key)
                key = ps.get(key, {}).get("now")
            return [path_label(p) for p in path]

        rules = []
        for i, r in enumerate(raw, 1):
            e = r.get("extra") or {}
            hits = e.get("hitCount", 0)
            payload = safe(r.get("payload"))
            val = [
                i,
                safe(r.get("type")),
                payload,
                path_label(r.get("proxy")),
                hits,
                e.get("hitAt", "")[:19].replace("T", " ") if hits else "",
                bool(e.get("disabled")),
            ]
            rules.append(val)
        final = next((r["proxy"] for r in reversed(raw) if r.get("type") == "Match"), "")
        target = {
            path_label(k): follow(k)
            for k in {r["proxy"] for r in raw} | {"GLOBAL", "自定义直连"}
            if k in ps
        }
        targets = {
            path_label(k): [path_label(x) for x in p.get("all", []) if x in ("DIRECT", "PASS", "REJECT")]
            for k, p in ps.items()
            if k in ("自定义直连", "关闭 · 跟随订阅")
        }
        proxyports = {conf.get(k, 0) for k in ["port", "mixed-port", "socks-port"]} - {0, None}
        clients = {}
        items = Counter()
        skipped = {"system", "idle", "registry"}
        for r in rows:
            if r["listen"] or r["pid"] in owners or not r["name"] or r["name"].lower() in skipped:
                continue
            ip = ipaddress.ip_address(r["remote"].split("%")[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
            if ip.is_loopback and r["dest"] in proxyports:
                clients[r["port"]] = app(r["name"])
            elif ip.is_global and not ip.is_multicast and not ip.is_reserved:
                items[
                    (app(r["name"]), "outside", "未见经过本机 Clash", "公网 TCP", "Windows 端口表")
                ] += 1
        domains = "chatgpt.com openai.com oaistatic.com oaiusercontent.com github.com githubusercontent.com google.com microsoft.com".split()
        for c in live:
            m = c.get("metadata") or {}
            label = (
                app(m.get("process"))
                if m.get("process")
                else (clients.get(int(m.get("sourcePort") or 0)) if m.get("network") == "tcp" else None)
                or "未识别进程"
            )
            host = (m.get("host") or "").lower()
            domain = next((h for h in domains if host == h or host.endswith("." + h)), "其他目标")
            chain = [path_label(x) for x in reversed(c.get("chains") or [])]
            if not chain:
                chain = ["未知"]
            typ = (
                "direct"
                if chain[-1] == "DIRECT"
                else "reject"
                if chain[-1].startswith("REJECT")
                else "unknown"
                if chain == ["未知"]
                else "proxy"
            )
            items[(label, typ, " → ".join(chain), domain, safe(c.get("rule")))] += 1
        apps = sorted(
            [list(a) + [n] for a, n in items.items()],
            key=lambda x: (
                ["proxy", "direct", "reject", "outside", "unknown"].index(x[1]),
                x[0].lower(),
                -x[5],
            ),
        )
        return dict(
            at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            mode=conf.get("mode"),
            tun=bool((conf.get("tun") or {}).get("enable")),
            sys=sysproxy(),
            port=port,
            policy=target,
            targets=targets,
            final=path_label(final),
            apps=apps,
            rules=rules,
        )

    snapshot = export()
    encoded = (
        json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    page = TEMPLATE.replace("@@SNAPSHOT@@", encoded)
    if DEST.exists() and 'id="clash-local-snapshot-v1"' not in DEST.read_text("utf-8")[:900]:
        raise RuntimeError("同目录已有同名的其它文件，已保留原文件。")
    tmp = DEST.with_suffix(".html.part")
    tmp.write_text(page, encoding="utf-8")
    os.replace(tmp, DEST)
