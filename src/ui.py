def run_panel(panel_call):
    """Open the local Windows controls. The host supplies panel_call()."""
    import ctypes
    import queue
    import threading
    import time
    import tkinter as tk
    from tkinter import font as tkfont
    from tkinter import messagebox, ttk

    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    root.withdraw()
    root.title("分流控制台  ·  Clash Verge")
    bg, ink, gray = "#F2F5F8", "#142F40", "#536B7C"
    teal, seal, white = "#00776B", "#005F56", "#FFFFFF"
    root.configure(bg=bg)
    scale = max(0.85, min(3.5, root.winfo_fpixels("1i") / 96))
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    try:
        from ctypes.wintypes import RECT

        rect = RECT()
        if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
            sw, sh = rect.right - rect.left, rect.bottom - rect.top
    except (AttributeError, OSError):
        pass
    scale = max(0.77, min(scale, sw / 588))

    def px(v):
        return round(v * scale)

    width, height = min(px(744), sw - px(24)), min(px(722), sh - px(56))
    root.geometry(f"{width}x{height}+{max(0, (sw - width) // 2)}+{max(0, (sh - height - px(36)) // 2)}")
    root.minsize(min(px(552), width), min(px(410), height))
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    cv = tk.Canvas(root, bg=bg, highlightthickness=0, bd=0, takefocus=True)
    bar = ttk.Scrollbar(root, orient="vertical", command=cv.yview)
    cv.configure(yscrollcommand=bar.set)
    cv.grid(row=0, column=0, sticky="nsew")

    fonts = {}

    def font(size, bold=False):
        key = size, bold
        if key not in fonts:
            fonts[key] = tkfont.Font(
                root=root,
                family="Microsoft YaHei UI",
                size=-px(size),
                weight="bold" if bold else "normal",
            )
        return fonts[key]

    def text(x, y, value, size=14, color=ink, bold=False, anchor="w", limit=0):
        f = font(size, bold)
        s = " ".join(str(value or "").split())
        if limit and f.measure(s) > px(limit):
            low, high = 0, len(s)
            while low < high:
                mid = (low + high + 1) // 2
                if f.measure(s[:mid] + "…") <= px(limit):
                    low = mid
                else:
                    high = mid - 1
            s = s[:low] + "…"
        cv.create_text(px(x), px(y), text=s, font=f, fill=color, anchor=anchor)

    def box(x, y, w, h, color, radius=10):
        r = min(radius, w / 2, h / 2)
        a, b = x + w, y + h
        coords = (
            x + r,
            y,
            a - r,
            y,
            a,
            y,
            a,
            y + r,
            a,
            b - r,
            a,
            b,
            a - r,
            b,
            x + r,
            b,
            x,
            b,
            x,
            b - r,
            x,
            y + r,
            x,
            y,
        )
        cv.create_polygon(*map(px, coords), smooth=True, splinesteps=16, fill=color, outline="")

    def dot(x, y, r, color):
        cv.create_oval(px(x - r), px(y - r), px(x + r), px(y + r), fill=color, outline="")

    def line(color, *coords, thickness=1):
        cv.create_line(
            *map(px, coords), fill=color, width=max(1, px(thickness)), capstyle="round", joinstyle="round"
        )

    def info(y, message, warning=False):
        fill = "#FFF0D3" if warning else "#DEEEEF"
        color = "#824F0B" if warning else "#1B555A"
        item = cv.create_text(
            px(left + 15),
            px(y + 11),
            text=str(message),
            width=px(w - 30),
            anchor="nw",
            font=font(13),
            fill=color,
        )
        height = (cv.bbox(item)[3] - px(y)) / scale + 11
        box(left, y, w, height, fill, 9)
        cv.tag_raise(item)
        return y + height + 12

    # Keyboard, mouse and scroll handling use the same list of enabled controls.
    hits, results = {}, queue.Queue()
    left, w = 24, 680
    state, busy, failure, note = {}, "", "", ""
    hover = pressed = focus = None
    total = 0
    closing = False
    keys = ("sky", "gpt", "sites")

    def hit(key, x, y, a, b):
        hits[key] = (x, y, a, b)
        if focus == key:
            cv.create_rectangle(
                px(x + 1),
                px(y + 1),
                px(a - 1),
                px(b - 1),
                outline="#4DAAFF",
                dash=(4, 2),
                width=max(1, px(2)),
            )

    def button(key, x, y, length, caption, style="plain", enabled=True, h=40):
        can = enabled and not busy
        active = can and hover == key
        foreground = ink
        if style == "primary":
            fill, foreground = (seal if active else teal), white
        elif style == "restore":
            fill, foreground = ("#FCE6E4" if active else bg), "#98413B"
        else:
            fill = "#E3EBF2" if active else white
        if not can:
            fill, foreground = "#E5EBEF", "#80919B"
        if style == "plain":
            box(x, y, length, h, "#C6D4DF", 9)
            box(x + 1, y + 1, length - 2, h - 2, fill, 8)
        else:
            box(x, y, length, h, fill, 9)
        text(x + length / 2, y + h / 2, caption, 14, foreground, True, "center")
        if can:
            hit(key, x, y, x + length, y + h)

    def switch(x, y, on, enabled, color=teal):
        fill = color if on else "#A0B3C1"
        if not enabled or busy:
            fill = "#97BFBF" if on else "#D3DFE4"
        box(x - 24, y - 13, 48, 26, fill, 13)
        dot(x + (11 if on else -11), y, 10, white)

    def icon(key, x, y):
        c, tint = {
            "env": (teal, "#DFF4EF"),
            "sky": ("#1F64A8", "#E3F0FD"),
            "gpt": ("#00776B", "#DFF4EF"),
            "sites": ("#7757AC", "#F0EAFB"),
        }[key]
        box(x - 20, y - 20, 40, 40, tint, 12)
        if key == "env":
            line(c, x - 5, y - 10, x - 5, y - 4, thickness=2)
            line(c, x + 5, y - 10, x + 5, y - 4, thickness=2)
            line(c, x - 10, y - 4, x + 10, y - 4, thickness=2)
            line(
                c,
                x - 8,
                y - 4,
                x - 8,
                y + 1,
                x - 4,
                y + 6,
                x + 4,
                y + 6,
                x + 8,
                y + 1,
                x + 8,
                y - 4,
                thickness=2,
            )
            line(c, x, y + 6, x, y + 11, thickness=2)
        elif key == "sky":
            line(
                c, x - 11, y - 3, x + 11, y - 10, x + 4, y + 11, x - 1, y + 2, x - 11, y - 3, thickness=2
            )
            line(c, x - 1, y + 2, x + 10, y - 9, thickness=2)
        elif key == "gpt":
            line(
                c,
                x - 10,
                y - 8,
                x + 10,
                y - 8,
                x + 10,
                y + 5,
                x,
                y + 5,
                x - 6,
                y + 10,
                x - 6,
                y + 5,
                x - 10,
                y + 5,
                x - 10,
                y - 8,
                thickness=2,
            )
            for dx in (-5, 0, 5):
                dot(x + dx, y - 1, 1.3, c)
        else:
            for dy in (-7, 0, 7):
                dot(x - 9, y + dy, 1.7, c)
                line(c, x - 3, y + dy, x + 10, y + dy, thickness=2)

    def draw(event=None):
        nonlocal left, w, total
        cv.delete("all")
        hits.clear()
        vw = cv.winfo_width() / scale
        w = min(864, vw - (48 if vw >= 630 else 28))
        if w < 240:
            return
        left = (vw - w) / 2
        right = left + w
        known = bool(state)
        offline, locked = state.get("offline", False), state.get("locked", False)
        installed = state.get("installed", False) and not offline and not locked
        env = state.get("env") or {}
        env_mode = env.get("mode", "blocked")
        port = env.get("port")
        direct_count = state.get("direct_count") or 0
        direct_enabled = bool(state.get("direct_enabled", state.get("sites")))
        groups = state.get("direct_groups") or []
        group_on = sum(bool(g.get("enabled")) for g in groups)
        current_rules = state.get("direct_active_count", direct_count) if direct_enabled else 0
        direct_title = f"{group_on}/{len(groups)} 组开启 · " + (
            f"{current_rules} 条直连" if direct_enabled else f"保留 {direct_count} 条"
        )
        can_recommend = bool(port and env_mode != "blocked" and not (offline or locked or failure))
        ready = installed and not failure
        can_proxy = state.get("can_proxy", False)
        mode = state.get("mode", "")
        profile = "未连接 Clash Verge" if offline else state.get("profile") or "未识别订阅"
        mode_label = {"rule": "规则模式", "global": "全局模式", "direct": "直连模式"}.get(
            mode, "模式未知"
        )
        # Header and current routing summary.
        box(left, 20, 39, 39, teal, 11)
        for dy, dx in ((13, 15), (26, 25)):
            line(white, left + 9, 20 + dy, left + 30, 20 + dy, thickness=2)
            dot(left + dx, 20 + dy, 4.5, white)
            dot(left + dx, 20 + dy, 2, teal)
        text(left + 52, 39, "分流控制台", 23, ink, True)
        button(
            "report", right - 198, 21, 96, "连接明细", enabled=known and not (offline or failure), h=36
        )
        button("read", right - 92, 21, 92, "刷新状态", h=36)
        box(left, 77, w, 145, "#163749", 16)
        text(left + 20, 102, "当前订阅", 13, "#B6CFDB")
        text(left + 93, 102, profile if known else "等待连接", 16, white, True, limit=w - 300)
        if known and not offline and mode:
            box(right - 189, 89, 82, 26, "#155E5F" if mode == "rule" else "#745021", 14)
            text(right - 148, 102, mode_label, 13, white, True, "center")
            box(right - 98, 89, 79, 26, "#305469", 14)
            text(
                right - 58.5,
                102,
                "TUN 已开" if state.get("tun") else "TUN 关闭",
                13,
                "#E8F2F7",
                False,
                "center",
            )
        line("#355565", left + 20, 126, right - 20, 126)
        part = min(w * 0.47, 307)
        text(left + 20, 151, "代理组", 13, "#B6CFDB")
        text(left + 78, 151, state.get("group") or "—", 15, white, True, limit=part - 90)
        line("#486776", left + part, 141, left + part, 161)
        text(left + part + 18, 151, "节点", 13, "#B6CFDB")
        text(left + part + 60, 151, state.get("node") or "—", 15, white, True, limit=w - part - 75)
        line("#355565", left + 20, 174, right - 20, 174)
        live = state.get("codex_live")
        subtitle = (
            "连接数未知" if live is None else f"当前有 {live} 条连接" if live else "当前未观察到连接"
        )
        text(left + 20, 197, "Codex → Clash", 13, "#B6CFDB")
        text(left + 131, 197, subtitle, 14, "#C7F3E9", True, limit=w - 262)
        if ready and state.get("outlet"):
            button("outlet", right - 114, 182, 96, "选择出口", h=31)
        y = 238
        warnings = []
        if failure:
            warnings.append(failure + (" 显示的是上次读取的状态，请刷新。" if known else ""))
        elif known:
            if state.get("warning"):
                warnings.append(state["warning"])
            if state.get("feedback"):
                warnings.append(state["feedback"])
            if mode and mode != "rule" and not offline:
                warnings.append("当前未使用规则模式。请在 Clash Verge 切回规则模式后再检查分流。")
            if installed and not can_proxy and not state.get("warning"):
                warnings.append("没有识别到可用的代理组，Skydive 和 GPT 暂时跟随订阅。")
        if env:
            on = env_mode in ("on", "mismatch")
            mismatch = env_mode == "mismatch"
            can_change = not failure and (on or (env_mode == "off" and port))
            cy = y + 41
            shade = "#F1FBF9" if can_change and hover == "env" and not busy else white
            box(left, y, w, 82, "#AED9D3" if on else "#D0DFE8", 15)
            box(left + 1, y + 1, w - 2, 80, shade, 14)
            icon("env", left + 39, cy)
            text(left + 75, cy - 13, "Codex 启动代理 · .env", 16, ink, True)
            if mismatch:
                hint = f"文件端口 {env.get('file_port')}，Clash 端口 {port}。匹配后请重启 Codex。"
                button(
                    "match",
                    right - 178,
                    cy - 29,
                    98,
                    "匹配端口",
                    enabled=bool(port and not failure),
                    h=30,
                )
            else:
                hint = "更改后，请完全退出并重新打开 Codex。"
                if not port:
                    hint = "请先启动 Clash Verge，再刷新状态。"
                if env_mode == "off" and port:
                    hint = f"开启后使用本机 Clash 端口 {port}，重启 Codex 生效。"
                label = {"on": f"已开启 · {env.get('file_port') or port}", "off": "已关闭"}.get(
                    env_mode, "已保护"
                )
                text(right - 85, cy - 13, label, 13, teal if on else gray, True, "e")
            text(left + 75, cy + 14, hint, 13, gray, limit=w - 161)
            switch(right - 46, cy, on, can_change, "#B66D17" if mismatch else teal)
            if can_change and not busy:
                hit("env", right - 75 if mismatch else left + 3, cy - 37, right - 3, cy + 37)
            y += 94
            if env.get("detail") and env["detail"] not in warnings:
                warnings.append(env["detail"])
            if state.get("env_changed") and not failure:
                y = info(y, "已更新 .env。请完全退出并重新打开 Codex，新的启动代理设置才会生效。")
        if warnings:
            y = info(y, "  ".join(warnings), True)
        if not installed:
            if known and not (failure or locked or offline):
                text(left, y + 14, "额外分流尚未启用", 18, ink, True)
                y = info(
                    y + 38,
                    "推荐同时开启 Codex 启动代理和三项分流。Skydive、ChatGPT 和 Codex 优先使用代理，自定义名单中的网站直连。更换订阅后自动匹配出口。",
                )
                button("list", left, y, 96, "管理分组")
                button("install", right - 287, y, 126, "仅开启分流")
                button("recommend", right - 148, y, 148, "一键启用推荐", "primary", can_recommend)
                y += 57
            else:
                y += 7
        else:
            text(left, y + 14, "额外分流", 18, ink, True)
            count = int(direct_enabled) + sum(bool(state.get(k)) and can_proxy for k in ("sky", "gpt"))
            text(right, y + 14, f"已开启 {count} / 3 项", 14, teal if count else gray, True, "e")
            text(
                left,
                y + 41,
                "换订阅自动匹配。关闭额外分流后按订阅规则走，保留上方的启动代理。",
                13,
                gray,
                limit=w,
            )
            y += 61
            rows = [
                ("sky", "Skydive", "电脑控制与实时交互优先使用代理", "优先代理"),
                ("gpt", "ChatGPT 和 Codex", "访问 OpenAI 相关服务时优先使用代理", "优先代理"),
                ("sites", "自定义直连", direct_title if groups else "新建分组，添加直连网站", "总开关开"),
            ]
            box(left, y, w, 216, "#DBE4EB", 15)
            box(left + 1, y + 1, w - 2, 214, white, 14)
            for i, (k, name, brief, on_label) in enumerate(rows):
                cy = y + 36 + i * 72
                enabled = ready and (k == "sites" or can_proxy)
                on = direct_enabled if k == "sites" else bool(state.get(k)) and can_proxy
                if i:
                    line("#E3EAEE", left + 19, cy - 36, right - 19, cy - 36)
                if hover == k and enabled and not busy:
                    box(left + 4, cy - 33, w - 8, 66, "#F1F8F8", 11)
                icon(k, left + 39, cy)
                text(left + 75, cy - 12, name, 16, ink, True, limit=w - 240)
                text(left + 75, cy + 13, brief, 13, gray, limit=w - (324 if k == "sites" else 232))
                active_label = (
                    "待选出口" if k != "sites" and not state.get("using_proxy", True) else on_label
                )
                label = active_label if on else "跟随订阅"
                if k == "sites":
                    label = "总开关"
                    button("list", right - 238, cy - 16, 82, "管理分组", enabled=not failure, h=32)
                text(right - 85, cy, label, 13, teal if on else gray, True, "e")
                switch(right - 46, cy, on, enabled)
                if enabled and not busy:
                    hit(k, right - 149 if k == "sites" else left + 3, cy - 35, right - 3, cy + 35)
            y += 233
            button("restore", left, y, 118, "还原分流设置", "restore", ready)
            button("off", right - 264, y, 130, "关闭额外分流", "plain", ready)
            button("recommend", right - 122, y, 122, "恢复推荐", "primary", can_recommend)
            y += 57
        if busy:
            text(left, y + 9, busy, 13, teal, True, limit=w)
        elif not failure:
            text(left, y + 9, note, 13, teal, True, limit=w)
            if installed:
                text(
                    right,
                    y + 9,
                    "恢复推荐会同时开启启动代理和三项分流。",
                    12,
                    gray,
                    False,
                    "e",
                    limit=w - 168,
                )
        total = px(y + 39)
        visible = cv.winfo_height()
        cv.configure(scrollregion=(0, 0, cv.winfo_width(), max(visible, total)))
        if total > visible + 2:
            bar.grid(row=0, column=1, sticky="ns")
        else:
            bar.grid_remove()
            cv.yview_moveto(0)
        cv.configure(cursor="hand2" if hover in hits else "")

    def submit(action, arg=None):
        nonlocal busy, hover, focus
        if busy:
            return
        busy = {
            "read": "正在读取 Clash 状态…",
            "set": "正在保存并核对开关…",
            "outlet": "正在核对出口…",
            "report": "正在更新本机连接明细…",
            "env": "正在核对并保存 Codex 启动代理…",
            "recommend": "正在启用启动代理和额外分流…",
            "restore": "正在还原分流设置…",
            "install": "正在启用额外分流…",
        }[action]
        hover = focus = None
        draw()

        def worker():
            try:
                data = panel_call(action, arg)
                if not isinstance(data, dict) or "installed" not in data:
                    raise RuntimeError("未能读取控制台状态，请点击“刷新状态”重试。")
                results.put((action, data, ""))
            except RuntimeError as error:
                results.put((action, None, str(error) or "操作未完成，请刷新后重试。"))
            except Exception:
                results.put((action, None, "未能完成操作，请确认 Clash Verge 正在运行后刷新。"))

        threading.Thread(target=worker, daemon=True).start()
        root.after(75, finish)

    def finish():
        nonlocal busy, state, failure, note, closing
        try:
            action, data, failure = results.get_nowait()
        except queue.Empty:
            root.after(75, finish)
            return
        busy = ""
        if not failure:
            state = data
            label = {
                "read": "已刷新",
                "set": "已保存",
                "restore": "已还原",
                "install": "已启用",
                "report": "已打开明细",
                "env": "已保存",
                "recommend": "已应用推荐",
                "outlet": "已切换出口",
            }[action]
            if state.get("feedback"):
                label = "请查看提示"
            note = label + "    " + time.strftime("%H:%M:%S")
        if closing and not (failure or state.get("feedback") or state.get("env_changed")):
            root.destroy()
            return
        closing = False
        if (
            failure
            or state.get("warning")
            or state.get("feedback")
            or action in ("install", "restore", "env", "recommend")
        ):
            cv.yview_moveto(0)
        draw()

    def choose_outlet():
        data = state.get("outlet")
        if not data or not data.get("entries"):
            return
        win = tk.Toplevel(root)
        win.title("选择 GPT 与 Skydive 出口")
        win.transient(root)
        win.configure(bg=white)
        win.resizable(False, False)
        win.geometry(f"+{root.winfo_rootx() + px(35)}+{root.winfo_rooty() + px(120)}")
        pad = px(22)
        tk.Label(win, text="GPT 与 Skydive 出口", font=font(18, True), fg=ink, bg=white).pack(
            anchor="w", padx=pad, pady=(pad, px(6))
        )
        tk.Label(
            win,
            text="只影响已开启优先代理的项目，其他软件仍按原订阅分流。",
            font=font(13),
            fg=gray,
            bg=white,
        ).pack(anchor="w", padx=pad)
        opts = ttk.Combobox(
            win,
            state="readonly",
            font=font(14),
            width=39,
            height=10,
            values=[x[1] for x in data["entries"]],
        )
        opts.pack(fill="x", padx=pad, pady=px(16))
        opts.current(next((i for i, pair in enumerate(data["entries"]) if pair[0] == data["current"]), 0))
        row = tk.Frame(win, bg=white)
        row.pack(fill="x", padx=pad, pady=(0, pad))

        def save(event=None):
            idx = opts.current()
            if idx < 0:
                return
            name = data["entries"][idx][0]
            win.destroy()
            submit("outlet", {"uid": data["uid"], "name": name, "previous": data["current"]})

        tk.Button(
            row,
            text="应用",
            font=font(14, True),
            bg=teal,
            fg=white,
            bd=0,
            padx=px(22),
            pady=px(6),
            command=save,
        ).pack(side="right")
        tk.Button(
            row,
            text="取消",
            font=font(14),
            bg=bg,
            fg=ink,
            bd=0,
            padx=px(18),
            pady=px(6),
            command=win.destroy,
        ).pack(side="right", padx=px(10))
        win.bind("<Escape>", lambda e: win.destroy())
        win.bind("<Return>", save)
        win.grab_set()
        opts.focus_set()

    def direct_list():
        from tkinter import simpledialog

        win = tk.Toplevel(root)
        win.title("自定义直连 · 管理分组")
        win.transient(root)
        win.configure(bg=white)
        factor = min(scale, (sw - 26) / 690, (sh - 56) / 450)

        def unit(value):
            return max(1, round(factor * value))

        def ft(size, bold=False):
            return font(size * factor / scale, bold)

        ww, wh = min(unit(846), sw - unit(26)), min(unit(592), sh - unit(56))
        x = max(0, min(sw - ww - unit(10), root.winfo_rootx() + (root.winfo_width() - ww) // 2))
        y = max(0, min(sh - wh - unit(42), root.winfo_rooty() + (root.winfo_height() - wh) // 2))
        win.geometry(f"{ww}x{wh}+{x}+{y}")
        win.minsize(min(ww, unit(690)), min(wh, unit(450)))
        win.columnconfigure(1, weight=1)
        win.rowconfigure(1, weight=1)
        pad = unit(16)

        def label(parent, value="", size=13, color=gray, bold=False, **options):
            return tk.Label(
                parent, text=value, font=ft(size, bold), fg=color, bg=white, anchor="w", **options
            )

        def btn(parent, caption, action, style=""):
            bright = style == "primary"
            return tk.Button(
                parent,
                text=caption,
                font=ft(13, True),
                bg=teal if bright else bg,
                fg=white if bright else "#993D37" if style == "danger" else ink,
                bd=0,
                disabledforeground="#8FA2AC",
                activebackground=seal if bright else "#DFEBF2",
                activeforeground=white if bright else ink,
                cursor="hand2",
                padx=unit(12),
                pady=unit(5),
                command=action,
            )

        heading = tk.Frame(win, bg=white)
        heading.grid(row=0, column=0, columnspan=2, sticky="ew", padx=pad, pady=unit(12))
        label(heading, "自定义直连", 19, ink, True).pack(side="left")
        summary = label(heading)
        summary.pack(side="left", padx=unit(10), fill="x", expand=True)
        refresh = btn(heading, "刷新", lambda: send("read"))
        refresh.pack(side="right")

        # Selecting a row filters the sites on the right. Its own switch changes only that group.
        left_pane = tk.Frame(win, bg=white, width=unit(218))
        left_pane.grid(row=1, column=0, sticky="nsew", padx=(pad, 0))
        left_pane.grid_propagate(False)
        left_pane.columnconfigure(0, weight=1)
        left_pane.rowconfigure(1, weight=1)
        top = tk.Frame(left_pane, bg=white)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, unit(8)))
        group_label = label(top, "分组", 14, ink, True)
        group_label.pack(side="left")
        create = btn(top, "＋ 新建分组", lambda: ask_name(False), "primary")
        create.pack(side="right")
        chooser = tk.Canvas(left_pane, bg=bg, highlightthickness=0, width=unit(185), takefocus=True)
        scroll = ttk.Scrollbar(left_pane, orient="vertical", command=chooser.yview)
        chooser.config(yscrollcommand=scroll.set)
        chooser.grid(row=1, column=0, sticky="nsew")
        scroll.grid(row=1, column=1, sticky="ns")
        group_actions = tk.Frame(left_pane, bg=white)
        group_actions.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(unit(8), 0))
        rename = btn(group_actions, "改名", lambda: ask_name(True))
        rename.pack(side="left", expand=True, fill="x", padx=(0, unit(6)))
        delete = btn(group_actions, "删除分组", lambda: delete_group(), "danger")
        delete.pack(side="left", expand=True, fill="x")

        right_pane = tk.Frame(win, bg=white)
        right_pane.grid(row=1, column=1, sticky="nsew", padx=pad)
        right_pane.columnconfigure(0, weight=1)
        right_pane.rowconfigure(2, weight=1)
        title = label(right_pane, "", 16, ink, True, width=1)
        title.grid(row=0, column=0, sticky="ew", pady=(unit(2), unit(7)))
        search = tk.Frame(right_pane, bg=white)
        search.grid(row=1, column=0, sticky="ew", pady=(0, unit(8)))
        label(search, "筛选").pack(side="left", padx=(0, unit(6)))
        query = tk.StringVar(win)
        field = ttk.Entry(search, textvariable=query, font=ft(13), width=10)
        field.pack(side="left", fill="x", expand=True, ipady=unit(3))
        btn(search, "清空筛选", lambda: query.set("")).pack(side="left", padx=unit(6))
        count = label(search)
        count.pack(side="right")
        body = tk.Frame(right_pane, bg=white)
        body.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        style = ttk.Style(win)
        style.configure("Direct.Treeview", font=ft(13), rowheight=unit(27), foreground=ink)
        style.configure("Direct.Treeview.Heading", font=ft(13, True))
        table = ttk.Treeview(body, columns=("kind", "site"), show="headings", style="Direct.Treeview")
        table.heading("kind", text="匹配方式", anchor="w")
        table.heading("site", text="域名或 IP 地址", anchor="w")
        table.column("kind", width=unit(118), minwidth=unit(102), stretch=False)
        table.column("site", width=unit(206), minwidth=unit(180), stretch=True)
        table.tag_configure("stripe", background=bg)
        vertical = ttk.Scrollbar(body, orient="vertical", command=table.yview)
        across = ttk.Scrollbar(body, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=vertical.set, xscrollcommand=across.set)
        table.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        across.grid(row=1, column=0, sticky="ew")
        empty = label(body)
        label(right_pane, "输入域名或网址，多个用空格分隔。默认包含子域名。", 12).grid(
            row=3, column=0, sticky="w", pady=(unit(6), unit(4))
        )
        actions = tk.Frame(right_pane, bg=white)
        actions.grid(row=4, column=0, sticky="ew")
        site = tk.StringVar(win)
        editor = ttk.Entry(actions, textvariable=site, font=ft(13), width=8)
        editor.pack(side="left", fill="x", expand=True, ipady=unit(4))
        exact = tk.BooleanVar(win, value=False)
        precision = tk.Checkbutton(
            actions, text="精确匹配", font=ft(12), fg=gray, bg=white, variable=exact
        )
        precision.pack(side="left", padx=unit(3))
        add = btn(actions, "添加", lambda: add_sites(), "primary")
        add.pack(side="left")
        remove = btn(actions, "移除所选", lambda: remove_sites(), "danger")
        remove.pack(side="left", padx=(unit(6), 0))
        footer = tk.Frame(win, bg=white)
        footer.grid(row=2, column=0, columnspan=2, sticky="ew", padx=pad, pady=unit(14))
        copy_btn = btn(footer, "复制给 Agent 的说明", lambda: copy_prompt())
        copy_btn.pack(side="left")
        close = btn(footer, "关闭", lambda: close_list())
        close.pack(side="right")
        status = label(footer, "可粘贴给 Agent，告诉它要在哪一组增删网站。", 12, width=1)
        status.pack(side="left", fill="x", expand=True, padx=unit(10))
        selected = ""
        pending = False
        response = queue.Queue()
        row_h = unit(58)
        labels = {
            "DOMAIN-SUFFIX": "域名及子域名",
            "DOMAIN": "精确匹配",
            "IP-CIDR": "IP 地址段",
            "IP-CIDR6": "IPv6 地址段",
        }

        def groups():
            return state.get("direct_groups") or []

        def current():
            return next((g for g in groups() if g["name"] == selected), None)

        def editable():
            return bool(
                state.get("installed")
                and not state.get("locked")
                and not state.get("offline")
                and state.get("groups_token")
                and not pending
            )

        def tell(value, error=False):
            status.config(text=value, fg="#A03930" if error else teal)

        def controls(*args):
            can = editable()
            has = can and current() is not None
            for widget, ok in (
                (create, can),
                (rename, has),
                (delete, has),
                (editor, has),
                (precision, has),
                (add, has and site.get().strip()),
                (remove, has and table.selection()),
                (copy_btn, not pending and state.get("agent_prompt")),
                (close, not pending),
                (refresh, not pending),
            ):
                widget.config(state="normal" if ok else "disabled")

        def render_groups(*args):
            chooser.delete("all")
            width = chooser.winfo_width()
            group_label.config(text=f"分组 · {len(groups())}")
            chooser.config(scrollregion=(0, 0, width, max(chooser.winfo_height(), len(groups()) * row_h)))
            if not groups():
                chooser.create_text(width // 2, unit(30), text="还没有分组", font=ft(13), fill=gray)
            for i, g in enumerate(groups()):
                top = i * row_h
                cy = top + row_h // 2
                name = g["name"]
                on = g["enabled"]
                if name == selected:
                    chooser.create_rectangle(0, top, width, top + row_h, fill="#D9F0ED", outline="")
                    chooser.create_rectangle(0, top, unit(3), top + row_h, fill=teal, outline="")
                face = ft(14, True)
                caption = name
                while caption and face.measure(caption + "…") > width - unit(72):
                    caption = caption[:-1]
                chooser.create_text(
                    unit(12),
                    cy - unit(10),
                    text=caption + ("…" if caption != name else ""),
                    anchor="w",
                    font=face,
                    fill=ink,
                )
                extra = "开启" if on else "关闭"
                chooser.create_text(
                    unit(12),
                    cy + unit(11),
                    text=f"{len(g['entries'])} 条 · {extra}",
                    anchor="w",
                    font=ft(12),
                    fill=gray,
                )
                cx = width - unit(30)
                color = (teal if editable() else "#80A9A6") if on else "#A4B6C0"
                chooser.create_line(
                    cx - unit(9), cy, cx + unit(9), cy, capstyle="round", width=unit(21), fill=color
                )
                x = cx + (unit(9) if on else -unit(9))
                r = unit(8)
                chooser.create_oval(x - r, cy - r, x + r, cy + r, fill=white, outline="")
                chooser.create_line(0, top + row_h - 1, width, top + row_h - 1, fill=white)

        def filter_rows(*args):
            term = query.get().strip().casefold()
            entries = (current() or {}).get("entries", [])
            table.delete(*table.get_children())
            n = 0
            widest = unit(185)
            for i, raw in enumerate(entries):
                kind, _, addr = raw.partition(",")
                kind = labels.get(kind, kind)
                if term not in (raw + " " + kind).casefold():
                    continue
                table.insert(
                    "", "end", iid=str(i), values=(kind, addr), tags=("stripe",) if n % 2 else ()
                )
                widest = max(widest, ft(13).measure(addr) + unit(18))
                n += 1
            table.column("site", minwidth=widest, width=max(widest, table.winfo_width() - unit(122)))
            count.config(text=f"{n} / {len(entries)} 条" if term else f"共 {len(entries)} 条")
            empty.place_forget()
            if not n:
                empty.config(text="没有匹配项" if entries else "分组为空" if selected else "请先新建分组")
                empty.place(relx=0.5, rely=0.5, anchor="center")
            controls()

        def select(name):
            nonlocal selected
            prev = selected
            selected = next(
                (g["name"] for g in groups() if g["name"] == name),
                groups()[0]["name"] if groups() else "",
            )
            if prev != selected:
                site.set("")
                query.set("")
            if not editable():
                msg = "当前为只读模式。启用额外分流后可管理分组。"
            elif not state.get("direct_enabled"):
                msg = "总开关已关闭。分组设置会保留，打开总开关后生效。"
            else:
                msg = f"总开关已开启  ·  {sum(bool(g['enabled']) for g in groups())} 组开启  ·  {state.get('direct_active_count', 0)} 条直连"
            summary.config(text=msg, fg=teal if editable() and state.get("direct_enabled") else "#935A0B")
            title.config(text=selected or "直连网站")
            render_groups()
            filter_rows()
            if selected:
                index = next(i for i, g in enumerate(groups()) if g["name"] == selected)
                top, view = index * row_h, chooser.winfo_height()
                if view > row_h and (top < chooser.canvasy(0) or top + row_h > chooser.canvasy(view)):
                    chooser.yview_moveto(top / (row_h * len(groups())))

        def choose(event):
            if pending:
                return
            i = int(chooser.canvasy(event.y) // row_h)
            if 0 <= i < len(groups()):
                chooser.focus_set()
                select(groups()[i]["name"])
                if event.x >= chooser.winfo_width() - unit(56) and editable():
                    send("toggle", enabled=not current()["enabled"])

        def step(delta):
            if groups() and not pending:
                idx = next((i for i, g in enumerate(groups()) if g["name"] == selected), 0)
                select(groups()[max(0, min(idx + delta, len(groups()) - 1))]["name"])
            return "break"

        def ask_name(changing):
            if not editable() or (changing and not selected):
                return
            value = simpledialog.askstring(
                "修改组名" if changing else "新建分组",
                "分组名称",
                initialvalue=selected if changing else "",
                parent=win,
            )
            if value is None:
                return
            value = value.strip()
            if not value:
                return tell("组名不能为空。", True)
            if changing and value == selected:
                return
            if any(g["name"] == value for g in groups()):
                return tell("该名称已存在。", True)
            if changing:
                send("rename", new_name=value)
            else:
                send("create", name=value)

        def delete_group():
            if not editable() or not selected:
                return
            n = len(current()["entries"])
            if messagebox.askyesno(
                "确认删除分组",
                f"确定删除「{selected}」吗？\n\n该组的 {n} 条规则将一并删除，无法撤销。"
                "\n如需暂时停用，请关闭分组开关。",
                parent=win,
                icon="warning",
                default="no",
            ):
                send("delete")

        def add_sites():
            if not editable() or not selected:
                return
            values = site.get().split()
            if values:
                send("add", values=values, exact=bool(exact.get()))

        def remove_sites():
            if not editable() or not selected:
                return
            entries = [current()["entries"][int(i)] for i in table.selection()]
            if entries and messagebox.askyesno(
                "确认移除",
                f"从「{selected}」中移除选中的 {len(entries)} 条规则？",
                parent=win,
                icon="warning",
                default="no",
            ):
                send("remove", entries=entries)

        def send(op, **args):
            nonlocal pending, busy
            if busy or pending or (op != "read" and not editable()):
                return
            data = {"name": selected, "token": state.get("groups_token"), "op": op, **args}
            target = data.get("new_name", data["name"])
            pending = True
            busy = "正在刷新…" if op == "read" else "正在保存分组并核对…"
            controls()
            render_groups()
            tell(busy)
            draw()

            def worker():
                try:
                    value = panel_call("read") if op == "read" else panel_call("group", data)
                    if not isinstance(value, dict) or "installed" not in value:
                        raise RuntimeError("未能核对最新设置，请刷新。")
                    response.put((value, value.get("feedback") or ""))
                except Exception as exc:
                    response.put(
                        (
                            None,
                            str(exc)
                            if isinstance(exc, RuntimeError) and str(exc)
                            else "未能核对分组，请刷新后重试。",
                        )
                    )

            def done():
                nonlocal pending, busy, state, note, failure, closing
                try:
                    value, error = response.get_nowait()
                except queue.Empty:
                    win.after(70, done)
                    return
                pending = False
                busy = ""
                closing = False
                if value is not None:
                    state = value
                    failure = ""
                if op == "add" and not error:
                    site.set("")
                    query.set("")
                select(selected if error else target)
                note = (
                    ("请核对分组" if error else "已刷新" if op == "read" else "分组已保存")
                    + "    "
                    + time.strftime("%H:%M:%S")
                )
                draw()
                if error:
                    tell("操作未完成，请检查提示并刷新。", True)
                    messagebox.showwarning("请核对分组", error, parent=win)
                else:
                    tell("已刷新。" if op == "read" else "分组设置已保存。")

            threading.Thread(target=worker, daemon=True).start()
            win.after(70, done)

        def copy_prompt():
            prompt = state.get("agent_prompt") or ""
            name = selected or "新分组"
            prompt = (
                prompt.replace("「当前分组」", "「" + name + "」")
                if "「当前分组」" in prompt
                else prompt.replace("当前分组", name)
            )
            if not prompt:
                return
            try:
                root.clipboard_clear()
                root.clipboard_append(prompt)
                tell("已复制。粘贴给 Agent 并说明要增删的网站。")
            except tk.TclError:
                tell("暂时无法使用剪贴板，请稍后重试。", True)

        def close_list(event=None):
            if pending:
                return
            win.destroy()
            submit("read")

        chooser.bind("<Configure>", render_groups)
        chooser.bind("<Button-1>", choose)
        chooser.bind("<MouseWheel>", lambda e: chooser.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        chooser.bind("<Down>", lambda e: step(1))
        chooser.bind("<Up>", lambda e: step(-1))
        chooser.bind(
            "<space>", lambda e: send("toggle", enabled=not current()["enabled"]) if current() else None
        )
        chooser.bind(
            "<Motion>",
            lambda e: chooser.configure(
                cursor="hand2" if chooser.canvasy(e.y) < len(groups()) * row_h else ""
            ),
        )
        table.bind("<<TreeviewSelect>>", controls)
        editor.bind("<Return>", lambda e: add_sites())
        query.trace_add("write", filter_rows)
        site.trace_add("write", controls)
        win.bind("<Escape>", close_list)
        win.protocol("WM_DELETE_WINDOW", close_list)
        select("")
        win.grab_set()
        field.focus_set()

    def invoke(key):
        if busy or key not in hits:
            return
        if key == "outlet":
            choose_outlet()
        elif key == "list":
            direct_list()
        elif key == "sites":
            submit("set", {"sites": not state.get("direct_enabled", state.get("sites"))})
        elif key in keys:
            submit("set", {key: not state.get(key)})
        elif key == "off":
            submit("set", {k: False for k in keys})
        elif key == "recommend":
            submit("recommend", {"token": state["env"]["token"]})
        elif key in ("env", "match"):
            env = state["env"]
            enable = key == "match" or env.get("mode") == "off"
            if not enable and not messagebox.askyesno(
                "关闭 Codex 启动代理？",
                "关闭后，Codex 可能无法联网，即使已开启额外分流。\n\n如果只想按订阅规则联网，保留此项并点击“关闭额外分流”即可。"
                "\n\n确定关闭启动代理吗？更改后需要完全退出并重新打开 Codex。",
                icon="warning",
                default="no",
                parent=root,
            ):
                return
            submit("env", {"enable": enable, "token": env["token"]})
        elif key == "restore":
            if messagebox.askyesno(
                "还原分流设置？",
                "将停用跨订阅分流，恢复原有的分流配置。保留 Codex 启动代理（.env）的当前设置。"
                "\n\n如果只想暂时停用额外规则，请选择“否”，再点“关闭额外分流”。\n\n确定还原吗？",
                icon="warning",
                default="no",
                parent=root,
            ):
                submit("restore")
        else:
            submit(key)

    def target(e):
        x, y = e.x / scale, cv.canvasy(e.y) / scale
        return next((k for k, (l, t, r, b) in hits.items() if l <= x <= r and t <= y <= b), None)

    def move(e):
        nonlocal hover
        new = target(e) if e is not None else None
        if new != hover:
            hover = new
            draw()

    def press(e):
        nonlocal pressed, focus
        cv.focus_set()
        focus = None
        pressed = target(e)

    def release(e):
        nonlocal pressed
        item, pressed = pressed, None
        if item and item == target(e):
            invoke(item)

    def navigate(step):
        nonlocal focus
        order = list(hits)
        if order:
            index = (order.index(focus) + step) if focus in order else (0 if step == 1 else -1)
            focus = order[index % len(order)]
            _, top, _, bottom = hits[focus]
            viewport = cv.winfo_height()
            if px(top) < cv.canvasy(0):
                cv.yview_moveto(max(0, px(top - 8)) / max(total, 1))
            elif px(bottom) > cv.canvasy(viewport):
                cv.yview_moveto((px(bottom + 8) - viewport) / max(total, 1))
            draw()
        return "break"

    def quit_panel():
        nonlocal closing, busy
        if busy and not busy.startswith("正在读取"):
            closing = True
            busy = "正在保存，完成后将自动关闭…"
            draw()
        else:
            root.destroy()

    cv.bind("<Configure>", draw)
    cv.bind("<Motion>", move)
    cv.bind("<Leave>", lambda e: move(None))
    cv.bind("<ButtonPress-1>", press)
    cv.bind("<ButtonRelease-1>", release)
    root.bind("<MouseWheel>", lambda e: cv.yview_scroll(-1 if e.delta > 0 else 1, "units"))
    root.bind("<Tab>", lambda e: navigate(-1 if e.state & 1 else 1))
    root.bind("<Shift-Tab>", lambda e: navigate(-1))
    root.bind("<space>", lambda e: invoke(focus))
    root.bind("<Return>", lambda e: invoke(focus))
    root.bind("<F5>", lambda e: submit("read"))
    root.bind("<Escape>", lambda e: quit_panel())
    root.protocol("WM_DELETE_WINDOW", quit_panel)
    root.deiconify()
    cv.focus_set()
    root.after(35, lambda: submit("read"))
    root.mainloop()
