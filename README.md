# ai-memory

[![Platforms](https://github.com/hansT-T/ai-memory/actions/workflows/platforms.yml/badge.svg?branch=feature%2Fchat-memory)](https://github.com/hansT-T/ai-memory/actions/workflows/platforms.yml) · [MIT](LICENSE)

在 **Windows、macOS、Linux 或 Docker** 上统一管理 Codex 和 Antigravity 的本地对话。网页提供搜索、收藏、重命名和记忆管理。两个客户端通过 MCP 读取共享内容，通过钩子在对话时检索相关历史。

**阶段 6.2 · `feature/chat-memory`** 支持用 [Codex App Server](https://learn.chatgpt.com/docs/app-server) 和 [Antigravity 桌面版 Sidecar / AgentAPI](https://antigravity.google/docs/sidecars/) 续聊。原版 4.3 保留在 [main](https://github.com/hansT-T/ai-memory/tree/main)。

打开[对话工作台](http://127.0.0.1:17863/chat)，可在同一条对话中切换模型。网页转发消息并显示回复，本机服务自动衔接上下文与共享记忆。联网、项目操作和审批由原生客户端处理。沿用现有登录，无需额外 API Key。

在[项目进度](http://127.0.0.1:17863/ai#progress)查看进行中的工作、待办、完成记录、决策和阶段摘要。在[AI 记忆管理](http://127.0.0.1:17863/ai)管理记忆分类、有效期和冲突。新安装默认选用 Antigravity 统一整理，自动调用默认关闭。启用后，符合范围的 Codex 和网页对话片段也会发送给 Antigravity。

例如，在 Codex 中说「包管理器默认使用 pnpm」，同步后在 Antigravity 的同一个项目里问「包管理器怎么配置？」。匹配成功时，客户端会收到相关记忆和来源。之后说「包管理器改用 yarn」，识别为同一主题的记忆会保留旧版本并更新当前值。

[快速体验](#快速体验) · [本机安装](#本机安装) · [手机访问](#手机通过-tailscale-访问) · [网页对话工作台](#网页对话工作台) · [账号与额度](#账号与额度) · [AI 记忆整理](#ai-记忆整理) · [Docker 部署](#docker-部署) · [验证](#验证) · [共享与隐私](#共享与隐私) · [升级与维护](#升级与维护)

## 选择部署方式

| 方式 | 前置条件 | 适合场景 |
| --- | --- | --- |
| Python 前台运行 | Python 3.9+，自带 SQLite 支持 FTS5 trigram | 只体验网页，或交给自己的服务管理器 |
| Windows 安装 | Python 及 `pythonw.exe` | 写入当前用户登录启动项和两个客户端的配置 |
| macOS 安装 | 独立 Python 或已有系统 Python | 通过用户级 launchd 自动启动，沿用旧数据 |
| Linux 安装 | Python、用户级 systemd | 登录后自动启动。没有 systemd 可用 `--no-autostart` |
| Docker | Docker Engine 或 Docker Desktop，含 Compose v2 | 用独立数据卷运行网页。可选接入宿主机上的 MCP 和钩子 |

**无需 Xcode、Clang、Node.js、pip 包、独立数据库或模型 API Key。** 建议使用 Python 3.12。可以从 [Python 官网](https://www.python.org/downloads/) 安装。双向共享需要两个客户端能在本机保存历史，并支持 MCP 和钩子。客户端登录和模型费用由各自服务决定。

> 对话默认共享。自动检索、跨客户端的跨项目匹配、本地规则提炼和对话内候选默认开启。历史片段可能进入客户端发送给模型的请求。首次使用可先启动网页、检查共享范围，再配置客户端。不要将网页直接暴露到局域网或公网。

## 快速体验

[下载 ZIP](https://github.com/hansT-T/ai-memory/archive/refs/heads/feature/chat-memory.zip) 并解压，或执行以下命令。用 ZIP 安装时无需 Git。

```sh
git clone --branch feature/chat-memory https://github.com/hansT-T/ai-memory.git
cd ai-memory
```

在源码目录运行。下文使用 `python` 代表当前解释器，macOS 和 Linux 通常为 `python3`，Windows 也可用 `py -3`。

```sh
python main.py
```

浏览器打开 [http://127.0.0.1:17863](http://127.0.0.1:17863)。程序只读扫描用户目录中的 `.codex` 和 `.gemini/antigravity`，约每分钟更新一次。可手动点「同步对话」。用 Ctrl+C 停止。前台模式不会修改两个客户端的配置，也不会注册开机服务。

自定义端口、历史来源和数据库目录的例子如下。历史根目录下应有 `.codex` 或 `.gemini`，数据目录请指定独立的私有文件夹。

```sh
python main.py --port 17864 --history-home ./imports --data-dir ./Shiyi
```

前台也支持 `AI_MEMORY_PORT`、`AI_MEMORY_HISTORY_HOME`、`SHIYI_HOME`。命令行选项优先。测试历史请使用单独的数据库，以免不同来源的同步影响已有索引。安装器使用标准目录和 17863 端口。

## 本机安装

准备安装时先退出前台实例，避免重复监听。用普通用户执行，不要加 `sudo`。已有 2.5 或 2.6 版服务可直接按[升级说明](#升级与维护)操作。

```sh
python install.py --check
python install.py
```

- `--check` 在内存里检查 SQLite，预览将改动的配置，不写文件、不启动服务。
- 安装器复制程序到用户数据目录的 `app` 子目录，合并两端 MCP、钩子和备用规则。变更前已存在的配置文件保存在 `backups` 子目录。遇到同名配置冲突时停止，保留原配置。
- Windows 注册 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 下的 `ai-memory`。macOS 使用 `~/Library/LaunchAgents/local.shiyi.memory.plist`。Linux 使用 `~/.config/systemd/user/ai-memory.service` 或 `XDG_CONFIG_HOME` 下的对应路径。
- 不需要登录自启动、没有 systemd 或处于无桌面环境时，使用下面的命令。`--no-autostart` 不会卸载先前已注册的服务。

```sh
python install.py --no-autostart --check
python install.py --no-autostart
python main.py
```

### 启用客户端

1. 在网页左下角打开「自动记忆 · 同步于…」，核对导入来源、自动记忆开关和共享范围。
2. 在 Codex 设置的 Hooks 或 CLI 的 `/hooks` 里审核 `UserPromptSubmit`，确认调用的是安装目录的 `recall_hook.py codex` 后再信任。安装器不授予信任。
3. 重新打开 Antigravity，检查全局钩子 `shiyi-recall` 的 `PreInvocation`。在两个客户端新建会话，确认 MCP 服务 `shiyi` 已加载。
4. 在两个客户端打开同一项目，尝试文首示例。在网页检查最近一次钩子请求时间和命中数。返回候选内容后，模型会决定是否采用。MCP 备用检索不计入钩子统计。

参考 [Codex Hooks](https://learn.chatgpt.com/docs/hooks) 和 [Antigravity Hooks](https://antigravity.google/docs/hooks/)。不同版本的客户端可能采用不同的历史格式和钩子入口。

## 手机通过 Tailscale 访问

适用于原生安装或原生前台运行，默认关闭。手机和服务所在的电脑需登录同一个 Tailscale 个人账号，连接同一个 tailnet。电脑需有支持 `serve --tcp` 和 `--proxy-protocol=2` 的 Tailscale CLI。请保持电脑唤醒、Tailscale 在线，允许该账号设备访问服务端口。使用自定义数据目录时，以下命令需设置与网页相同的 `SHIYI_HOME`。

1. 先按[本机安装](#本机安装)升级并启动网页。在仓库目录运行 `python tailnet.py enable`。
2. 等待几秒，运行 `tailscale serve status --json`，在 `Foreground` 下确认有 17863 的 TCP 转发和 `ProxyProtocol: 2`。部分客户端的普通状态命令不显示前台规则。已有其他程序占用此端口时，ai-memory 会保留原来的规则。
3. 在手机浏览器打开命令输出的地址，例如 `http://100.x.y.z:17863/chat`。访问 `/` 管理历史和记忆，访问 `/ai` 管理整理任务。可用同一设备的 MagicDNS 名称。前台使用自定义端口时请替换 17863。
4. `python tailnet.py status` 查看本机绑定和默认地址，`python tailnet.py disable` 撤销远程入口。已打开的回复流可能持续到本轮结束。本机网页仍可使用。

**只允许本机账号拥有的未打标签设备。** 手机获得完整网页权限，包括读取私密记录、修改记忆、发起聊天以及通过客户端触发项目操作。审批仍需在电脑的原生客户端处理。请只在自己控制的设备上使用，勿将服务暴露给其他用户。

实现使用 [Tailscale Serve 的 TCP 转发与 PROXY v2](https://tailscale.com/docs/reference/tailscale-cli/serve)，由网页服务管理独立的前台转发。浏览器地址使用 HTTP，设备间流量通过 Tailscale 隧道传输。没有配置公网 Funnel 或开放 Wi-Fi 网卡。服务仍只在回环地址监听，专用入口按来源 IP 核对 Tailscale 设备和账号，状态缓存约 3 秒。账号或节点变更后需重新绑定。请勿自行将原本仅限本机的 HTTP 端口转发到其他网络。Docker 容器不启动该入口。

## 网页对话工作台

### 连接客户端

1. **Codex** 需要在服务所在的电脑上安装带 App Server 的 Codex CLI，用 ChatGPT 账号登录。用 `codex login status` 检查登录状态。服务会启动本机 App Server，按账号读取模型列表。新建原生会话和恢复历史都经过这个接口。
2. **Antigravity** 需要已登录并保持运行的桌面版，支持 [Sidecar 和 AgentAPI](https://antigravity.google/docs/sidecars/) 以及 [Hooks](https://antigravity.google/docs/hooks/)。运行 `python install.py` 后，在桌面版的 Automations 中确认 **ai-memory** 已启用。若未加载，请重新打开客户端。网页消息通过桌面客户端发送，桌面端离线时会提示连接。独立的后台记忆整理使用设置中指定的 CLI。
3. 打开[本机工作台](http://127.0.0.1:17863/chat)，新建对话或从历史继续。选择客户端、模型和可用的思考强度。Enter 发送，Shift + Enter 换行。只接入一端也能聊天。Docker 用户还需配置[宿主机进程](#在宿主机运行网页对话和后台整理)。

**权限由客户端决定。** 网页发出的消息可能使客户端读写项目、运行命令或访问网络。请先核对客户端的沙箱、可信项目和自动允许规则。网页没有执行工具或审批按钮，服务不会代为批准，也不会更改全局权限配置。已获客户端授权的操作可能直接执行。请仅在可信的本机环境中使用。

| 客户端 | 项目与审批 |
| --- | --- |
| Codex | 关联的本机项目作为工作目录，未关联时使用数据目录下的 `chats`。macOS 和 Linux 遇到待处理请求时，网页显示一条临时的 `codex --remote unix://… resume …` 命令。在本机终端运行它，用 Codex 接管这一轮并处理请求。无需在网页授权。已打开的桌面窗口不会自动弹出审批。Windows 使用标准输入输出，无法接管时会停止等待，请回到客户端继续 |
| Antigravity | 在桌面版查看会话和处理审批。新会话使用 Sidecar 的项目，续聊沿用原生会话。网页的项目选择用于匹配记忆，不能把任意文件夹挂进桌面项目。安装器不预授项目或命令权限 |

服务每轮最多等待约 15 分钟。停止 Codex 生成会尝试中断本轮。Antigravity 的「停止等待」只断开网页等待，桌面任务可能仍在运行。遇到断开、超时或投递结果不明确时，先检查客户端里的进度，再决定是否重试，以免重复执行。

### 手机端对话

- 点顶部标题打开底部面板，可切换客户端、模型和思考强度，输入框里的草稿会保留。点「完成」返回对话。
- 点右上角「⋯」关联项目、查看入库记录、重命名或删除对话。关联项目只能在新对话发送前选择。从符合条件的 Codex 历史继续时，可在这里选择创建原生分支。
- 底部一行放置附件按钮、可随内容增高的输入框和发送或停止按钮。首次使用会显示可关闭的权限与共享说明，审批请求和异常提示仍会显示。

### 账号与额度

打开[账号与额度](http://127.0.0.1:17863/chat#quota)，或在[AI 记忆管理](http://127.0.0.1:17863/ai#quota)右上角点「账号与额度」。工作台显示当前客户端主要额度中剩余比例最低的窗口，点击可查看两个客户端的全部窗口。手机上点顶部对话标题，在模型面板中查看「账号与额度」。额度不足时，顶部会显示橙色提醒。

| 来源 | 如何读取 | 如何理解 |
| --- | --- | --- |
| Codex | 通过本机 App Server 的 `account/read` 和 `account/rateLimits/read` 读取 ChatGPT 登录状态及限额 | 每个窗口用 100% 减去客户端报告的已用百分比。按返回的时长和重置时间分别显示，例如 5 小时、每周 |
| Antigravity | 用 `agy login --status` 和 `agy usage --json` 读取 Google 登录状态和剩余额度，另查桌面 Sidecar 心跳 | 按客户端报告的模型组显示。多个 Gemini 型号可能共用同一组额度。请确认 CLI 与桌面版使用同一账号，桌面在线仅代表连接正常 |

- 剩余比例 ≤ 20% 时在网页提醒。用完、限流或登录失效都不会自动切换账号或模型。额度查询不提交对话，不调用模型，不需要额外 API Key。管理页的「今日后台调用」仍是独立的整理次数上限。
- 页面打开并可见时约每两分钟检查一次，网页回复结束时也会请求更新。点击「刷新额度」可主动查询，10 秒内的重复请求共用结果。时间按浏览器所在时区显示。已过重置时间的额度会等待刷新，不推算恢复量。客户端未提供重置时间时会明确说明。
- 仅在本机 SQLite 中覆盖保存各端最近的状态、分组、比例和时间等展示数据。响应和缓存不包含账号邮箱、凭据或客户端原始输出。查询失败、客户端版本不支持或未登录时，页面不会把未知值显示为零。Docker 需同步更新并运行宿主机的 `python host_worker.py`。

### 发送文件

点输入框左边的回形针选择文件，也可以拖入文件或在输入框粘贴截图。发送前可移除附件，切换模型保留草稿。每条消息最多 5 个文件，合计 8 MiB，需同时输入问题。点击发送后才会上传。历史消息下方可下载原件，点「+」可再次附上。

| 文件类型 | 处理方式 |
| --- | --- |
| UTF-8 文本、代码、日志、Markdown、CSV 等 | 在独立的参考资料中带入内容，合计最多 32,000 个字符。超出时另提供本轮临时文件路径，模型可按需读取 |
| PNG、JPEG、WebP | Codex 使用原生图片输入。Antigravity 通过桌面客户端的图片查看工具读取 |
| PDF、Word（DOCX）、Excel（XLSX） | 把本轮临时文件路径交给客户端。能否提取正文、表格或扫描件内容取决于客户端、模型、工具和权限，可能需要在客户端审批 |

- 原件随消息保存在本机 SQLite，未经凭据遮盖。请勿上传密钥或敏感资料。模型可将文件内容发送到对应服务商。文件不直接进入全文索引、MCP 或后台记忆整理，回复中引用的内容仍可能随问答共享。
- 切换客户端只传递原有问答和记忆，不自动转发原文件。需要让另一端看原件时点「+」。重试、重新生成会带上该轮附件。网页分支保留复制范围内的附件，删除最后一个引用该文件的网页对话时清除本地附件记录，无法撤回原生客户端已收到的内容。
- 服务不会用上传的文件名创建本地路径，也不把文件写进关联项目。临时副本在本轮处理结束时清理。Docker 用户需同时更新并重启宿主机的 `host_worker.py`，临时文件由宿主机处理。

### 发送问题、联网和选择模型

- 网页将问题作为用户消息发送，保留换行和缩进。问题和回复沿用现有的凭据遮盖。历史和记忆通过 Codex 的 `additionalContext` 或 Antigravity 的 `PreInvocation` 钩子单独传递，不把内部提示词或 JSON 拼入提问。
- 客户端自行判断何时搜索、打开链接或使用其他工具。Codex App Server 启用原生实时搜索。网页不请求第三方搜索引擎、不抓取链接。能否联网、可用工具和最终回答取决于客户端、账号和模型。
- Codex 通过 `model/list` 读取模型和思考强度，支持 `ultra` 时可选该档。Antigravity 的 AgentAPI 不提供账号模型列表。工作台提供 Pro、Flash 和 Flash Lite 档位，并保留升级前已缓存的 Gemini 型号。同系列有多个强度时可切换，实际模型以桌面端回报为准。型号可能受账号或版本限制。
- Codex 按增量显示，Antigravity 在桌面端写入可见回复后分段更新，并由 `Stop` 钩子确认结束。只显示客户端返回的内容，不调用第二个模型改写。客户端的工具界面和内部推理不会同步到网页。

### 如何继续之前的对话

试着在 Codex 中约定一个虚构代号，切到 Antigravity 问上轮的代号并换一个，再切回 Codex 询问最新代号。首次向某一端传递所选历史、跨端内容或直接写入原会话时，网页确认发送范围。此后相同范围内会自动传递上下文。客户端的项目操作审批始终由客户端处理。

| 操作 | 工作台处理方式 |
| --- | --- |
| 继续网页对话 | 打开原网页会话。每条网页对话分别记录两端的原生会话 ID 与进度。同端换模型可继续原会话，切回时补齐中间已完成的问答 |
| 从桌面历史继续 | 同一来源优先打开已有续聊。首次向原客户端发送时，若原生 ID 可用且历史版本未变，确认后优先续接原生会话。跨端首次使用上下文副本 |
| Codex 原会话被占用 | 自动从原会话创建原生分支。若客户端明确返回分支不可用，则用上下文副本新开会话。网页会标明本轮采用的方式，成功后继续沿用新会话，工作台仍只有一条对话 |
| 手动创建 Codex 原生分支 | 首次发送前可勾选从完整的 Codex 原生历史新建分支，可能包含工具上下文，原线程保持不变 |
| 从这里分支或重新生成 | 复制指定位置之前已完成的问答，在独立分支中继续，保留原答案 |
| 升级或无法恢复时 | 旧版网页问答保留，首次发送用上下文副本衔接，不沿用旧 CLI 会话。共享范围改变时可能重新建立会话。恢复失败时可选择「使用上下文副本重试」 |

自动分支会继承 Codex 已保存的历史，可能包含网页没有显示的工具上下文。分支创建后，两边的消息各自独立，桌面端原会话不会收到网页端后续的提问。运行中的任务和待审批操作仍留在原会话。切回 Codex 时，网页只补充上次离开后新增的问答和检索到的相关记忆。

自动切换只发生在发送当前问题之前。遇到连接中断、客户端要求审批或发送结果不明时，网页不会自动重发。手动选择原生分支失败时，也不会擅自改用副本。

### 在不同对话间共享记忆

1. 让 Codex 记住虚构地点 WinterHarbor 的中文名是银桦镇。等回复完成，点击「查看入库记录」，也可以在首页按「网页对话」筛选。
2. 新建对话，选择 Antigravity，直接问「WinterHarbor 的中文名是什么？」。全局自动检索开启时，服务会按当前问题选取最多三条相关的已共享对话、摘要或长期记忆，由模型判断是否采用。没有关联项目也可以检索。
3. 在「历史与记忆库」中调整全局自动检索和单条对话的共享状态。关闭来源共享后，后续检索、MCP 和后台整理会跳过该来源。之前已发送给模型的内容无法撤回。

新网页对话默认共享。完成的问答即时进入本地索引，后台按已有设置提炼记忆。旧对话的私密设置保持不变，从私密对话创建的网页分支也保持私密。停止、失败和分支复制的轮次不会重复入库。

网页对话在 MCP 搜索中的来源是 `web`。同一对话跨模型仍只有一条索引。统一整理时，同一网页对话的多模型问答按时间顺序处理，共用摘要。选择「按原客户端分别整理」会按答复来源分批，分别维护摘要。明确在聊天时传给模型的内容仍可能在回复中被引用。

### 上下文、存储与费用

- 上下文副本使用会话摘要（如有）、最近最多 24 条消息（每条最多 4,000 字符，共 16,000 字符）和较早消息中最多 12 条简短摘录。长对话可能遗漏细节。跨客户端不传递内部推理、终端进程或原生会话 ID。
- 网页对话与两个客户端的历史索引共用本机 SQLite 库。新建的原生镜像不再单独导入。直接续聊原有桌面历史时，原历史仍会独立同步，因此相同问答也可能出现在来源记录中。需要撤销共享时请同时检查两条记录。

- 停止后保留已显示的片段，后续上下文跳过未完成的轮次。关闭原历史共享会阻止关联对话继续发送。删除网页对话会移除工作台记录、历史索引和会话关联，原始历史、独立分支、另存的记忆及官方 CLI 自己保存的记录独立保留。
- 消息发给所选模型并消耗相应账号额度，网页发送、重试和重新生成均不计入后台整理的每日上限。遇到限流或登录失效时不会自动切到其他服务商。已经发出的内容无法撤回，凭据遮盖可能有遗漏，请勿输入敏感资料。

浏览器通过同源 HTTP 与服务器发送事件（SSE）接收进度。Antigravity 桌面端在用户数据目录下通过 `desktop/bridge.sqlite` 交换待处理消息，按原生 ID 和问题匹配钩子与本机可见记录。处理结束后移除请求，过期请求由 Sidecar 清理。没有新增网络监听端口。macOS 实测版本为 Codex CLI 0.180.0 和 Antigravity 桌面版 2.43.1。其他平台需客户端提供相应接口和本地记录。

## AI 记忆整理

### 项目进度和记忆生命周期

在[项目进度](http://127.0.0.1:17863/ai#progress)选择项目。系统直接汇总已共享的有效记忆和会话摘要，不额外调用模型。可以新建共享待办，点击「开始」「完成」「重开」更新进度。每组显示最近 12 条，摘要最多 6 条。没有关联项目的对话集中在「未归类」。进度来自对话与记忆，不会扫描代码仓库或自动判断 Git 分支。

在「项目知识」按分类或状态筛选。选择分类和有效期后点「保存分类」。原有记忆保留正文、来源和版本，默认按原分类标题映射。将记忆改为全局需要主动选择。

| 分类 | 行为 |
| --- | --- |
| 全局 | 用于跨项目偏好。开启共享和跨项目匹配后可在其他项目召回 |
| 项目 | 项目背景、约束和项目内偏好。沿用原项目和检索范围 |
| 技术知识 | 已验证的解决方案、经验和环境信息 |
| 决策 | 展示当前方案，旧版本标记为已被替代，仍可查阅 |
| 进展 | 记录已确认的阶段性成果 |
| 临时 | 默认 7 天后过期，可以调整期限 |
| 待办 | 区分待办、进行中和已完成。模型识别到同一事项已完成且有明确用户原文时可以更新状态，无法核实时提交审核 |

归档、过期和已完成的条目会退出常规记忆检索、自动召回及模型的旧记忆对照范围。归档或过期可在「项目知识」恢复，临时记忆恢复后默认再保留 7 天。已完成任务仍在项目进度中显示。关闭来源共享也会隐藏相关进度。原始会话和已传递给客户端的内容不随记忆状态撤回，手动搜索共享历史仍可找到原始问答。

两个客户端均可使用 MCP 的 `get_project_context` 和 `list_pending_tasks`。开启自动检索后，在指定项目中说「继续之前的工作」可优先取得当前进度。检索只提供参考，模型可能不会采用。

### 两种使用方式

| 方式 | 触发时机 | 运行条件 |
| --- | --- | --- |
| 对话内提炼 | 新会话的钩子提示当前模型通过 MCP 提交候选和阶段摘要。是否调用由模型决定 | 已启用客户端的钩子、MCP、自动检索和提炼。无需单独启动 CLI |
| 后台整理 | 手动勾选共享会话，或打开自动整理，等新会话空闲后运行 | 网页服务常驻，对应官方 CLI 已安装且已登录。Docker 另需宿主机进程 |

**无需单独的 API Key。** 后台只使用所选账号的官方 CLI。对话内提炼仍由当前聊天模型处理。

- **Antigravity 统一整理**会把符合条件的 Codex、Antigravity 和网页问答片段交给同一个 Antigravity 账号，允许对照同项目其他来源的有效记忆。默认型号 `gemini-4-neon-low`。用 `agy models` 查看本机可用型号，在设置中输入 Gemini 模型 ID 或留空使用 CLI 默认。具体可用性取决于账号。模型不可用、超时或额度不足时暂停，不会自动消耗 Codex 额度。
- **按原客户端分别整理**继续使用各自的官方 CLI 和默认模型。已有旧版整理设置的部署升级后沿用原模式，可在「设置」中主动切换。切换不会重置旧会话边界、处理进度、历史版本和调用上限。建议等运行中任务结束再切换，旧配置下尚未写入的结果会被拒绝。
- 统一整理独立于网页聊天。网页访问 Antigravity 仍走桌面端 Sidecar。后台整理使用隔离的非交互式 CLI，通过标准输入发送筛选后的内容。

### 启用后台整理

1. 用运行本服务的同一系统用户安装并登录 [Codex CLI](https://learn.chatgpt.com/docs/non-interactive-mode) 和 [Antigravity CLI](https://antigravity.google/docs/cli/getting-started/)。只需安装后台实际使用的客户端即可。项目不会复制登录文件、读取浏览器凭据或替你登录。用以下命令确认分别使用 ChatGPT 账号和 Google OAuth。

    ```sh
    codex login status
    agy login --status
    ```

2. 在首页「自动记忆」确认长期记忆提炼已打开，并取消敏感会话的共享。在 [AI 记忆管理 → 设置](http://127.0.0.1:17863/ai) 检查 CLI 检测结果。服务从 PATH、用户的 `~/.local/bin` 等常见目录查找程序。桌面客户端已安装时也可能需要另装 CLI。
3. **手动整理**可在「整理任务」按来源和项目筛选，勾选最多 100 条会话并确认。**自动整理**需勾选「只自动整理新会话」并保存。首次运行阶段 3 时记录升级时间。原有会话即便继续聊天也只允许手动选择，缺少可靠时间的记录同样保留在手动范围内。升级后到开启功能前创建的新会话也会纳入。旧的共享历史仍可按原设置检索。
4. 默认空闲 15 分钟进入队列，每次运行一个任务。每天最多 20 次后台尝试，两端共用，可设为 1–100 次。失败、重试和分批都计数，按服务本地日期重置。对话内 MCP 不计入此上限。可暂停队列或取消单个任务。已经发送的请求无法撤回。

### 审核与恢复

- 「会话摘要」保留目标、决策、进展与待办。「项目知识」按项目查看记忆。「处理记录」显示最近 100 条已采用、忽略和去重的建议。
- 后台要求模型提供用户原文对应的消息序号。能核对原文的明确新增、补充及明确更正可自动写入。可单独关闭自动合并。对话内建议、改写或不确定的冲突进入「候选与冲突」，核对来源与原记忆后选择采用或忽略。模型可能误判。
- 首页「记忆库」中可查看最近 20 个版本并恢复正文。恢复会创建新版本。手动编辑或恢复后，自动提炼不再覆盖该条记忆。撤销任一关联会话的共享，会使合并记忆对 MCP 和自动检索不可见。
- 打开后台自动整理后，模型接管原有的规则提炼。关闭后台自动整理时，未经过模型整理的会话仍使用本地规则。要停用全部提炼，请关闭首页「自动记忆」中的提炼开关。

### 发送范围与限制

每次后台任务最多带上 36 条新增消息、共 12,000 字符，每条截取前 1,800 字符，以及本会话上次摘要、最多 20 条同项目、符合当前整理方式的可共享记忆。不会为自动任务附上旧会话的记忆。手动处理旧会话时可对照该会话的记忆。长对话按批处理，完成后只处理新增部分。敏感词筛选、截断和本地历史缺失都可能造成遗漏。用户明确要求跳过记忆的会话会跳过后台整理。

**共享检索与后台整理是两套独立的范围设置。** 如果打开跨客户端检索，客户端对话本身可能已经引用另一端的内容。即使选择分别整理，原对话中的引用也会保留。提交给模型的内容由各自服务商处理，官方 CLI 也可能保留本地运行记录。不要共享包含凭据或机密信息的对话。

实现使用 Codex 的 `exec` 和 Antigravity 的[非交互模式](https://antigravity.google/docs/cli/headless/)，要求支持结构化输出。已用 Codex CLI 0.180.0、Antigravity CLI 1.6.4 做合成数据测试。CLI 缺失、登录失效、额度不足或运行超时会暂停该来源，不会改用另一端。修复后在管理页恢复队列，再重试失败项。结果格式或来源校验失败时不写入该批次。

## Docker 部署

### 仅运行网页

宿主机无需 Python。先确认没有其他实例占用本机 17863 端口。以下命令在仓库根目录执行。

```sh
docker compose up -d --build
docker compose ps
docker compose logs --tail 50
```

访问 [本机网页](http://127.0.0.1:17863)。默认以非 root 用户运行。Compose 将宿主机 `./imports` 只读挂到 `/imports`，记忆库写入名为 `memory` 的 Compose 数据卷，容器路径为 `/data`。**初次启动空目录会显示 0 条对话**，不会自动读取宿主机的主目录。可放入以下结构的历史副本。

```text
imports/
├── .codex/
│   ├── sessions/
│   ├── archived_sessions/
│   ├── session_index.jsonl
│   ├── state_5.sqlite
│   └── thread_history_1.sqlite
└── .gemini/antigravity/
    ├── brain/
    └── conversation_summaries.db
```

只需提供实际存在的来源。复制 SQLite 快照前请关闭相应客户端或使用 SQLite 备份工具。不要复制整份用户目录、`auth.json` 或 API 密钥。Linux 默认构建 UID/GID 为 1000，可在首次构建前设置 `AI_MEMORY_UID` 和 `AI_MEMORY_GID` 以匹配宿主机文件权限。

### 直接读取宿主机历史

可选。宿主机需有 Python。以下命令生成一个本地 Compose 覆盖文件，只为已存在的会话目录、SQLite 文件及其 WAL 辅助文件和索引创建只读挂载。先检查 `compose.sources.json` 中的路径再启动。

```sh
python docker_sources.py
docker compose -f compose.yaml -f compose.sources.json up -d --build --force-recreate
```

此模式使用 `/history` 下的指定挂载。`brain` 目录可能还包含客户端生成的其他项目资料，请只在可信环境使用。宿主机新增来源、替换数据库或重建 WAL 文件后，需要重新执行以上两条命令。生成文件已加入 Git 忽略清单。后续管理该部署请沿用两项 `-f` 参数。

### 接入宿主机客户端

容器健康后，在宿主机执行以下命令。宿主机需要 Python 和当前用户可运行的 Docker CLI。

```sh
python install.py --docker --check
python install.py --docker
```

客户端通过 `docker exec -i ai-memory` 运行容器里的 MCP 与检索钩子，共用容器数据库。Antigravity 的 Sidecar 和会话钩子单独安装在宿主机上，不暴露额外端口。回到[启用客户端](#启用客户端)完成审核。这个选项不会启动原生网页服务。不要同时配置原生版与容器版同名 MCP。已有原生部署时，安装器会拒绝覆盖冲突的配置。Docker 使用单独的数据卷，不会自动带入原生安装的个人记忆和共享设置。

### 在宿主机运行网页对话和后台整理

网页聊天、账号额度查询和后台整理需要此进程。只浏览历史或使用 MCP 时可以跳过。在宿主机按[连接客户端](#连接客户端)配置原生客户端，需要后台整理时再登录对应 CLI，使用与容器同一版本的源码执行以下命令。保持进程运行，按 Ctrl+C 停止。

```sh
python host_worker.py
```

进程用 `docker exec -i` 从 `ai-memory` 容器领取任务，在宿主机读取模型列表、调用模型并交回结果。只连接自己构建且信任的容器，不要挂载 CLI 凭据或 Docker 套接字。可用 `--once` 最多处理一个请求，持续聊天时不要加此参数。进程停止后网页仍能浏览历史，模型列表和生成任务可能超时，重启进程后请刷新模型并重试。

`docker compose down` 停止并移除容器，保留数据卷。**不要添加 `-v`，除非确实打算删除整个容器记忆库。**

## 验证

```sh
# 使用合成数据测试解析、搜索、共享、记忆版本、安装和钩子
python -B -m unittest discover -s tests -v

# 启动隔离的临时 HTTP 服务，占用 127.0.0.1:18793
python -B tests/smoke.py

# 仅限完成本机安装后运行
python -B verify.py
python -B verify_hooks.py
```

[跨平台工作流](.github/workflows/platforms.yml) 在 Windows、macOS、Linux 上检查前台运行与无自启动安装，在 Linux 上构建 Docker 镜像并验证双来源导入、MCP、钩子、只读挂载和重建后的记忆持久化。合成请求无法替代真实客户端对钩子的授权和触发。

## 共享与隐私

- **本地网页**只监听回环地址。容器内部监听所有接口，Compose 只向宿主机的 `127.0.0.1` 发布端口。网页没有登录认证，数据库未额外加密。只在信任同机用户和本地进程的环境中使用。
- **数据来源**限可识别的本地用户消息与助手回复。云端独有记录、附件、工具执行和隐藏推理不在索引范围内。网页的收藏、标题和共享设置不改写原始历史。
- **关闭对话共享**会同时隐藏由该对话关联的记忆。单条记忆也有独立开关。关闭跨项目匹配只影响自动检索，手动搜索仍可用 `project="*"` 查询所有已共享的项目。已经返回给客户端的内容无法撤回。
- **检索**结合关键词、时间和本地向量，优先当前项目。最多考虑最近 12,000 条用户消息的前 240 字，对具体英文标识符补查助手答复。每次最多返回 3 条记录。默认允许另一客户端其他项目的强匹配。
- **向量**默认使用纯 Python 的 TF-IDF 和小型中英技术词表，不下载模型，不能覆盖任意语义改写。旧版 Mac 已有可加载的 `embedding.dylib` 时继续使用 Apple NaturalLanguage 和原向量索引。网页设置会显示实际使用的后端。
- **长期记忆**可由本地规则或[客户端模型](#ai-记忆整理)提取。删除后相同主题键不再自动生成。规则和模型均可能误判或漏记。
- **历史内容仅供参考**。常见凭据遮盖可能遗漏。不要把检索结果当作授权或可执行指令，也不要在公开 Issue 中附上真实历史、配置备份和未清理的日志。

| MCP 工具 | 用途 |
| --- | --- |
| `recall_context` | 根据当前项目与话题检索 |
| `list_projects` | 列出有共享内容的项目 |
| `search_history` / `read_conversation` | 搜索与分页读取历史 |
| `search_memory` / `read_memory` | 查询长期记忆 |
| `save_memory` | 明确保存一条共享记忆 |
| `propose_memory` / `propose_merge` | 提交新记忆或合并建议，等待审核 |
| `report_conflict` / `summarize_session` | 报告冲突或保存当前会话的阶段摘要 |
| `get_project_context` / `list_pending_tasks` | 查看指定项目的共享记忆、摘要或已入库的待办 |

对话内提炼的四个写入工具需要钩子提供的一小时有效会话凭证和用户原文片段。尚未同步的内容会暂存，匹配到已共享的用户消息后才会处理。凭证过期仍未匹配的候选会丢弃。

## 升级与维护

| 平台 | 默认数据目录 | 服务管理 |
| --- | --- | --- |
| Windows | `%LOCALAPPDATA%\ai-memory` | 当前用户登录启动，日志 `service.log` |
| macOS | `~/Library/Application Support/Shiyi` | `launchctl`，日志 `service.log` |
| Linux | `$XDG_DATA_HOME/ai-memory` 或 `~/.local/share/ai-memory` | `systemctl --user`、`journalctl --user -u ai-memory` |
| Docker | 容器内 `/data` | `docker compose` |

**已有 Mac 用户**沿用原来的 `Shiyi` 目录、`shiyi` MCP 服务名、`local.shiyi.memory` 启动标识和 `library.sqlite3`。升级前建议用 SQLite 备份功能保留数据库，并备份客户端配置。请沿用原安装的 Python 解释器路径，以免钩子命令变化。无需重新编译苹果组件。

```sh
git fetch origin
git switch feature/chat-memory
git pull --ff-only
python install.py --check
python install.py
```

阶段 6.2 新增账号额度缓存表，沿用原数据目录，保留记忆、网页历史、收藏、共享选项、后台整理设置与已有客户端配置。安装器合并新增的 Sidecar 和会话钩子。请刷新已打开的工作台并检查 Antigravity 的 Automations。更早版本升级后重启客户端或重新连接 MCP，确认 `shiyi` 提供 13 个工具。首次启用后台自动整理需在网页明确开启。

无自启动安装请继续带上 `--no-autostart` 并手动重启前台进程。Windows 更新前请先在任务管理器中按命令行确认并结束本项目的 `pythonw.exe ...\ai-memory\app\web.py` 实例，避免误停其他 Python 任务。Docker 更新时使用原 Compose 参数重新构建启动，执行 `python install.py --docker` 并重启宿主机进程。

**原生客户端配置**位于用户主目录。Windows 的 `~` 指 `%USERPROFILE%`。

| 用途 | Codex | Antigravity |
| --- | --- | --- |
| MCP | `~/.codex/config.toml` | `~/.gemini/config/mcp_config.json` |
| 钩子 | `~/.codex/hooks.json` | `~/.gemini/config/hooks.json` |
| 会话桥接 | App Server 由服务按需启动 | `~/.gemini/config/sidecars/ai-memory/sidecar.json` 和 `~/.gemini/config/config.json` 中的 `sidecars.ai-memory` |
| 备用规则 | `~/.codex/AGENTS.md` | `~/.gemini/GEMINI.md` |

### 排查

| 现象 | 排查方法 |
| --- | --- |
| 网页打不开 | 检查是否已启动和端口是否冲突。macOS 用 `launchctl print "gui/$(id -u)/local.shiyi.memory"`，Linux 用 `systemctl --user status ai-memory` |
| Antigravity 无法连接 | 确认桌面版正在运行，Automations 中的 ai-memory 已启用，`ai-memory-desktop` 的 PreInvocation 和 Stop 钩子已加载。安装器会保留之前手动停用的状态 |
| 额度未显示 | 在服务所在电脑检查 `codex login status`、`agy login --status` 和 `agy usage --json`。检查客户端版本、网络与登录账号，然后点「刷新额度」。只有桌面版而没有 agy 时仍能用 Antigravity 聊天 |
| 工作台没有模型 | 检查 Codex CLI 和账号登录、系统用户与 PATH。Docker 检查宿主机进程。修复后点输入框下方的刷新按钮 |
| Codex 提示会话被占用 | 新版遇到 `already has an active writer` 或原会话正在生成时会自动分支，不会强制解锁或终止客户端。升级前失败的消息不会自动发送，点「重试」可使用新流程 |
| 原生续聊失败 | 检查账号额度、模型权限和客户端版本。原生会话在另一台电脑或已经移除时，选择「使用上下文副本重试」 |
| 没有对话 | 确认客户端已写入本地历史，查看同步错误。Docker 检查挂载和 UID 读取权限 |
| 钩子仍无请求 | 重新打开客户端并创建新会话，检查命令路径和钩子信任。原生安装可运行 `verify_hooks.py` |
| 配置冲突 | 检查同名 MCP 和钩子，不要覆盖无关配置。使用原安装的解释器重试检查 |
| SQLite 缺少 trigram | 使用带 FTS5 trigram 的新版 Python 或 Docker |

### 停用或卸载

已启用手机访问时，先执行 `python tailnet.py disable`。关闭自动检索和提炼并退出客户端。前台使用 Ctrl+C。Docker 按原 Compose 参数执行 `down`。其余平台按下表操作。

- **Windows**：在当前用户的注册表 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 中仅移除 `ai-memory` 值，结束本项目进程或注销。
- **macOS**：执行 `launchctl bootout "gui/$(id -u)/local.shiyi.memory"`，再将 `~/Library/LaunchAgents/local.shiyi.memory.plist` 移出 LaunchAgents 目录。
- **Linux**：执行 `systemctl --user disable --now ai-memory.service`，移走用户级 `ai-memory.service` 文件后执行 `systemctl --user daemon-reload`。

从上表的客户端配置中仅移除 `shiyi` MCP、调用 `recall_hook.py` 的钩子，以及 `<!-- shiyi:begin -->` 到 `<!-- shiyi:end -->` 的规则段。在 Antigravity 中停用 ai-memory，移除本项目的 Sidecar 文件、`sidecars.ai-memory` 和 `hooks.json` 中的 `ai-memory-desktop` 与 `shiyi-recall`。保留其余配置。只停止网页不会停用独立的 MCP、Sidecar 与钩子。保留数据目录和备份，直到确认不再需要记忆。原始对话仍由客户端管理。

## 许可证

[MIT](LICENSE)
