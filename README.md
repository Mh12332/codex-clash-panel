# Codex Clash Panel · 分流控制台

面向 **Windows + Clash Verge Rev** 的本地工具。用一个窗口管理 Codex 启动代理、ChatGPT 与 Skydive 分流，以及按组开关的网站直连名单。

[**下载 Windows x64 版**](https://github.com/Mh12332/codex-clash-panel/releases/latest/download/CodexClashPanel.exe) · [版本说明与 SHA-256](https://github.com/Mh12332/codex-clash-panel/releases/latest) · [常见问题](#常见问题) · [从源码构建](#从源码构建)

## 它能帮你排查什么

| 遇到的现象 | 可以先做什么 | 怎样判断是否生效 |
| --- | --- | --- |
| 浏览器能用，Codex 却反复显示 `Reconnecting…`，重试到 5/5 | 开启 **Codex 启动代理**，让 Codex 使用当前 Clash 的本地端口 | 完全退出并重开 Codex，发起新请求，再点「刷新状态」查看连接数 |
| 开启 TUN 时 Skydive 较顺畅，切回系统代理后连接困难 | 在规则模式开启 **Skydive 优先代理**，必要时点「选择出口」 | 重新发起会话，在「连接明细」中查找 `Skydive.exe` 的出口和进程规则 |
| 部分网站需要使用本机网络，切换整套代理很麻烦 | 在 **自定义直连** 里按用途建组，单独开关 | 新建连接，检查目标命中了直连规则还是订阅规则 |

代理入口或分流选错时，这些设置可以帮助恢复连接。节点故障、网络丢包、账号异常和服务端故障也可能引起重连。**重试到 5/5 本身无法确定原因。**

<p align="center"><img src="docs/panel.png" width="720" alt="控制台示例，显示当前订阅、代理出口、Codex 启动代理及三个分流开关"></p>

> 截图使用模拟数据。程序不提供代理节点或订阅，无需安装 Python、Node.js，也不会自动开启整机 TUN。

## 快速开始

1. 先在 Clash Verge Rev 中选好可用订阅，切换到**规则模式**。使用系统代理时，请确认需要代理的应用确实使用了它。首次使用建议先做一份 Clash 本地备份。
2. 至少启动一次 Codex，让它创建自己的配置目录。下载并运行 [CodexClashPanel.exe](https://github.com/Mh12332/codex-clash-panel/releases/latest/download/CodexClashPanel.exe)。
3. **只处理 Codex 重连**时，可以单独打开「Codex 启动代理」。想同时启用应用分流，点「一键启用推荐」。若已有自定义启动配置，也可以选「仅开启分流」。
4. 如果改动了启动代理，请完全退出并重开 Codex。发起一次新请求，回到面板点「刷新状态」或「连接明细」。

控制台只在操作时运行。设置保存后可关闭窗口，Clash Verge Rev 仍需保持运行。初始直连名单为空。

**适用环境**　开发与验证环境为 Windows 11 x64 和 Clash Verge Rev 2.6.0。程序依赖此客户端的本地管理管道和配置目录。其他 Clash 客户端、便携版目录或不同版本可能不兼容。项目为独立工具，与 OpenAI 和 Clash Verge Rev 官方没有隶属关系。

## 四个开关分别管什么

| 开关 | 开启时 | 关闭时 |
| --- | --- | --- |
| Codex 启动代理 | 根据实际监听端口管理 Codex 的 `.env` | 停用受管理的启动代理，重启后生效。系统代理仍可能生效 |
| Skydive | 对进入 Clash 的 `Skydive.exe` 流量优先应用指定出口 | 跟随订阅 |
| ChatGPT 和 Codex | 进程与 OpenAI 服务域名同时匹配时使用优先出口 | 跟随订阅，保留启动代理设置 |
| 自定义直连 | 合并已开启分组的名单，去重后直连 | 暂停所有名单规则，保留组内开关和条目 |

**启动代理决定 Codex 如何连接到 Clash。分流规则决定 Clash 收到连接后从哪里出去。** 因此，仅开启分流未必能修复 Codex 根本没有进入 Clash 的情况。

切换订阅后，全局脚本会尝试匹配 OpenAI 专用组、默认代理组或其他可用出口。无法可靠判断时，请检查提示和「选择出口」。自动匹配依据是订阅规则和代理组结构，不测量实际延迟。

规则按 Skydive、ChatGPT/Codex、自定义直连、原订阅的顺序匹配。ChatGPT/Codex 规则限定于 `ChatGPT.exe` 或 `codex.exe`，并匹配 `chatgpt.com`、`openai.com`、`oaistatic.com`、`oaiusercontent.com` 及其子域名。浏览器访问这些域名时不会仅因域名相同而命中这条进程规则。

## 按组管理网站直连

在「自定义直连 → 管理分组」中新建分组，输入域名或网址，多个目标用空格分隔。可独立开关、改名、筛选和删除分组，也可按组增删网站。

<p align="center"><img src="docs/groups.png" width="820" alt="管理分组示例，展示不同分组的开关、网站列表和精确匹配选项"></p>

- 输入 `example.org`，默认包含 `example.org` 及其全部子域名。
- 勾选「精确匹配」再输入 `docs.example.org`，只匹配这个主机。
- 粘贴完整网址时只提取主机名。路径和查询参数不作为分流条件。同域名下不同页面会共用规则。
- 同一目标在多个开启的组里只生成一条相同规则。关闭一个组后，其他开启的组仍可使它直连。

直连流量使用本地网络出口。请只添加确实需要直连的网站。关闭分组后请求回到订阅规则，订阅仍有可能选择直连。

## 如何暂停和还原

| 操作 | 影响 |
| --- | --- |
| 关闭额外分流 | 暂停三项分流，保留 Codex 启动代理和组内开关 |
| 恢复推荐 | 启用启动代理和三项分流，保留各直连组先前的选择 |
| 还原分流设置 | 恢复这台电脑上保存的初始全局脚本，保留 Codex 启动代理 |
| 单独关闭 Codex 启动代理 | 将可识别的代理文件改名为 `.env.off`，完全退出并重开 Codex 后生效 |

**退出 Clash 前**，如果希望 Codex 不再依赖本机代理端口，请先单独关闭启动代理并重启 Codex。删除 EXE 不会撤销已经保存的设置。

## 常见问题

### 为什么显示已开启，连接仍然失败？

先确认 Clash 节点本身能正常访问目标服务。若更改过混合端口，点「刷新状态 → 匹配端口」，然后重启 Codex。连接数只说明面板观察到 Codex 进入 Clash，不代表某次请求已成功。旧连接也可能沿用原来的出口。

### 不开 TUN 能覆盖所有 Skydive 连接吗？

只有已经进入 Clash、且内核能识别进程的连接才能命中进程规则。应用直接发出的连接或未被系统代理接管的 UDP 流量可能绕过 Clash。面板不会强制接管这些流量，也不保证复现 TUN 下的体验。

### 已有自己的脚本或 .env 怎么办？

面板只接管空白或可识别的默认全局脚本，以及本版本自己生成的脚本。遇到其他脚本时保留原内容，Codex 启动代理仍可单独管理。已有混合用途的 `.env`、异常代理配置或 `.env` 与 `.env.off` 并存时，面板会拒绝自动改写。

### 换电脑时需要带走什么？

单独复制 EXE 可以在新电脑上重新配置，程序本身不携带个人名单。要迁移分组，可在兼容的 Clash Verge Rev 中恢复包含本工具全局脚本的完整备份，再打开面板刷新。Codex 启动代理和初始脚本备份保存在各自电脑上，请在新电脑上单独核对。完整 Clash 备份可能包含订阅凭据，请勿公开分享。

## 数据与隐私

- 通过本机命名管道与运行中的 Clash Verge Rev 内核通信。应用分流时更新全局脚本及当前运行配置，核对规则、节点选择、模式、端口和 TUN 状态，核对失败时尝试回退。
- 启动代理优先使用 `CODEX_HOME`，未设置时使用 `%USERPROFILE%\.codex`。开启时管理 `HTTP_PROXY`、`HTTPS_PROXY` 和本机回环地址的 `NO_PROXY`，不写系统级代理变量。
- 分组和开关保存在 Clash 的全局脚本中。原脚本备份、命令行结果和按需生成的连接快照保存在 `%LOCALAPPDATA%\CodexClashPanel`。
- 点击「连接明细」会通过本机 PowerShell 读取进程和 TCP 连接并生成本地 HTML。快照、截图及复制给 Agent 的说明可能包含本机路径、组名或其他网络信息。提交问题前请先脱敏，切勿上传订阅、完整配置、连接快照或 `.env`。

## 从源码构建

使用 Windows x64 和 Python 3.12，在仓库根目录运行以下 PowerShell 命令。Node.js 仅用于核对 JavaScript 与 Python 的分流结果。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe tests\test_proxy_env.py
.\.venv\Scripts\python.exe tests\test_groups.py
.\.venv\Scripts\python.exe tests\test_routes.py
.\.venv\Scripts\python.exe build.py
```

生成的程序位于 `dist\CodexClashPanel.exe`。发布版未使用代码签名。可用 `Get-FileHash .\CodexClashPanel.exe -Algorithm SHA256` 计算下载文件的校验值，与同一 Release 的 `SHA256SUMS.txt` 核对。
