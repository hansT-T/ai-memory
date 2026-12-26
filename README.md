# ai-memory

[![Platforms](https://github.com/hansT-T/ai-memory/actions/workflows/platforms.yml/badge.svg?branch=feature%2Fchat-memory)](https://github.com/hansT-T/ai-memory/actions/workflows/platforms.yml) · [MIT](LICENSE)

在 **Windows、macOS、Linux 或 Docker** 上统一管理 Codex 和 Antigravity 的本地对话。网页提供搜索、收藏、重命名和记忆管理。两个客户端通过 MCP 读取共享内容，通过钩子在对话时检索相关历史。

**聊天与记忆分支 `feature/chat-memory`** · 网页支持对话、公开网页检索、历史与记忆管理。读写代码、运行命令和审批项目操作请使用 Codex 或 Antigravity 客户端。原版 4.3 保留在 [main](https://github.com/hansT-T/ai-memory/tree/main)。

打开[对话工作台](http://127.0.0.1:17863/chat)。选择客户端和模型后直接提问，模型按需联网。可以续聊历史或在同一条网页对话中来回切换。支持流式回复、停止、重试、重新生成、分支、Markdown 和代码高亮。复用官方 CLI 登录，不需要额外 API Key。

**阶段 3** 支持用现有账号的模型生成会话摘要、提炼长期记忆、合并补充信息、判别重复与冲突。直接在对话中提交候选，或在[本机 AI 记忆管理](http://127.0.0.1:17863/ai)选择会话、审核变更。后台自动调用默认关闭，启用后只处理升级后的新会话。

例如，在 Codex 中说「包管理器默认使用 pnpm」，同步后在 Antigravity 的同一个项目里问「包管理器怎么配置？」。匹配成功时，客户端会收到相关记忆和来源。之后说「包管理器改用 yarn」，识别为同一主题的记忆会保留旧版本并更新当前值。

[快速体验](#快速体验) · [本机安装](#本机安装) · [网页对话工作台](#网页对话工作台) · [AI 记忆整理](#ai-记忆整理) · [Docker 部署](#docker-部署) · [验证](#验证) · [共享与隐私](#共享与隐私) · [升级与维护](#升级与维护)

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

## 网页对话工作台

### 开始聊天

1. 以运行服务的系统用户安装并登录想使用的官方 CLI。Codex 使用 ChatGPT 登录，Antigravity 使用 Google OAuth。只装一端也能聊天，跨端切换需要两端。Docker 用户还要运行[宿主机进程](#在宿主机运行网页对话和后台整理)。
2. 启动网页服务后打开 [http://127.0.0.1:17863/chat](http://127.0.0.1:17863/chat)。左侧新建对话，右上角可关联项目。输入框下方选择客户端、模型和思考强度。按 Enter 发送，Shift + Enter 换行。可用刷新按钮重新读取账号模型列表。
3. 试着让 Codex 给一个虚构项目取名字，再切换到 Antigravity 为该项目设计功能，最后切回 Codex 总结双方方案。**首次向某一端交接所选历史或另一端的对话内容时，网页会要求确认**。确认后，同一网页对话内相同接收端和范围自动衔接。

以下命令可在服务所在的电脑上检查账号和模型目录。工作台按账号动态加载可见模型，缓存约 30 分钟。模型能否调用仍取决于服务商的权限和当时可用额度。

```sh
codex login status
codex debug models
agy login --status
agy models
```

### 联网搜索与公开网页

正常提问即可，例如「Python 最新稳定版是多少？」。模型根据问题决定是否搜索。网页不匹配触发词，不预先把整条问题提交给搜索引擎，也不要求填写搜索词。模型可能判断失误，搜索摘要可能过时。需要核实时请查看来源原文。

- **Codex** 的常规聊天使用 App Server 隔离会话，仅提供一个公开搜索工具。模型发起调用后，宿主机校验关键词并查询 DuckDuckGo Lite。每轮最多三次尝试，关键词限于本轮问题中的字词和少量通用限定词。每条搜索需包含本轮内容，单凭历史里的名称可能无法查找。需要支持 `isolatedDynamicTools` 的 Codex CLI，本机验证版本为 `0.180.0`。显式选择 Codex 原生分支时使用客户端内置搜索，实际可用性取决于模型与账号。
- **Antigravity** 使用客户端内置的 `search_web`，由客户端生成和提交搜索词。模型收到的规则要求只使用公开关键词。宿主机无法逐词检查客户端内置搜索。
- **直接读网页**时，在问题里粘贴完整的 `https://` 或 `http://` 地址。为防止误访问私人链接，网页仍会列出网址供确认。每次最多读取两个公开链接。例如「https://github.com/hansT-T/ai-memory 的默认分支是什么？」会读取 GitHub 公开仓库 API。
- **查看结果**时，「已读取」表示已获得网页文字或搜索摘要。「模型已发起搜索」表示客户端报告了内置搜索事件。限流、验证码、动态渲染或无关结果可能导致读取失败。搜索服务和目标网站可能记录请求，请勿提供凭据、私人地址或带签名的链接。
- **读取限制**。宿主机使用匿名 GET，仅访问标准端口，按跳转逐次校验公网地址并固定连接目标。禁止本机、内网、特殊地址、登录凭据、HTTPS 降级及文件协议。遇到代理只返回保留的基准测试网段地址时，会向 Google Public DNS 的 HTTPS 接口重新查询域名，只使用验证过的公网 IPv4。最多跟随 3 次跳转，读取 HTML、纯文本或 JSON 的前 768 KiB，每页最多提供 6,000 字符。不会执行脚本、使用浏览器登录状态或写入项目。
- **只读聊天**。联网只用于获取公开信息。网页没有项目工具、终端、审批或浏览器控制入口。CLI 在独立临时目录中运行。整个功能复用原账号，无需额外 API Key，Docker 部署需同时更新宿主机进程。

### 思考强度与问题原文

Codex 按当前账号的模型目录显示可选档位，支持 `ultra` 的模型初始选中该档，也可以改成其他强度或「模型默认」。Antigravity 将同系列的不同强度合并为一个模型选项，切换强度会使用对应的真实模型 ID。只有一个档位或没有公布档位时，控件不可切换。强度随每轮请求保存，不修改客户端全局配置。

用户消息只包含本次输入，保留缩进与换行。网页流式显示客户端回复，不调用另一个模型改写。问题和回复都沿用凭据遮盖。历史、记忆、网页摘录和提示规则通过独立通道传递。Codex 使用 App Server 的 `developerInstructions`，Antigravity 使用独立临时目录内的 [AGENTS.md 规则](https://antigravity.google/docs/rules/)，结束后清理临时目录。标题、索引和后台整理只使用真实问答。客户端可能自行保留运行记录，升级不会重写过去的原生记录。

### 如何继续之前的对话

| 操作 | 工作台处理方式 |
| --- | --- |
| 继续网页对话 | 在左栏打开已保存的对话。工作台保留网页会话 ID，可切换同一客户端的具体模型 |
| 继续桌面历史 | 在首页历史详情点「继续对话」，或在工作台点「从历史继续」。同一条已共享历史优先打开已有的网页续聊，首次默认使用上下文副本。网页记录直接打开原网页会话。旧版重复的空续聊在列表中折叠，保留所有有消息的记录 |
| 创建 Codex 原生分支 | 对于本机有有效原生 ID 的 Codex 历史，第一次发送时可勾选。通过官方接口从完整原生记录创建新分支，可能包含工具上下文，不修改原线程。无法恢复时可改用副本重试 |
| 接续 Antigravity | 桌面历史使用本地可见消息和摘要创建独立会话。工作台创建的 Antigravity 会话可通过 CLI 的会话 ID 继续。网页消息不会自动回写原桌面窗口 |
| 切回上一个客户端 | 网页会话保持不变。常规 Codex 对话每轮用已完成的问答重建隔离上下文。Antigravity 和显式创建的 Codex 原生分支可在同一端连续续聊。切换客户端、读取新链接或记忆变化时，改用上下文副本 |
| 从这里分支 / 重新生成 | 复制指定位置之前的已完成对话到独立分支。重新生成保留原答案，用当前选择的模型再回答一次 |

### 在不同对话间共享记忆

1. 让 Codex 记住虚构地点 WinterHarbor 的中文名是银桦镇。等回复完成，点击「查看入库记录」，也可以在首页按「网页对话」筛选。
2. 新建对话，选择 Antigravity，直接问「WinterHarbor 的中文名是什么？」。全局自动检索开启时，服务会按当前问题选取最多三条相关的已共享对话、摘要或长期记忆，由模型判断是否采用。没有关联项目也可以检索。
3. 在「历史与记忆库」中调整全局自动检索和单条对话的共享状态。关闭来源共享后，后续检索、MCP 和后台整理会跳过该来源。之前已发送给模型的内容无法撤回。

新网页对话默认共享。完成的问答即时进入本地索引，后台按已有设置提炼记忆。旧对话的私密设置保持不变，从私密对话创建的网页分支也保持私密。停止、失败和分支复制的轮次不会重复入库。

网页对话在 MCP 搜索中的来源是 `web`。同一对话跨模型仍只有一条索引。后台模型整理按实际答复的客户端分批，分别维护摘要，不给网页批次附加其他会话的旧记忆。明确在聊天时传给模型的内容仍可能在回复中被引用。

### 上下文、存储与费用

- 上下文副本使用会话摘要（如有）、最近最多 24 条消息（每条最多 4,000 字符，共 16,000 字符）和较早消息中最多 12 条简短摘录。长对话可能遗漏细节。跨客户端不传递内部推理、终端进程或原生会话 ID。
- 为保持网页隔离，服务复用客户端钩子的检索逻辑和共享范围，不在聊天进程中开启本机全部钩子、MCP 或插件。项目关联仅用于记忆匹配。网页会话与桌面窗口的工具、上下文和模型设置可能不同，回答也可能不同。
- 网页与两个客户端共用本机 SQLite 库。项目执行只在原生客户端进行。
- 停止后保留已显示的片段，后续上下文跳过未完成的轮次。关闭原历史共享会阻止关联对话继续发送。删除网页对话会移除工作台记录、历史索引和会话关联，原始历史、独立分支、另存的记忆及官方 CLI 自己保存的记录独立保留。
- 消息发给所选模型并消耗相应账号额度，网页发送、重试和重新生成均不计入后台整理的每日上限。遇到限流或登录失效时不会自动切到其他服务商。已经发出的内容无法撤回，凭据遮盖可能有遗漏，请勿输入敏感资料。

技术接口见 [Codex App Server](https://learn.chatgpt.com/docs/app-server)、[Antigravity 非交互模式](https://antigravity.google/docs/cli/headless/)和[桌面会话导入说明](https://antigravity.google/docs/cli/commands/resume/)。工作台使用本机标准输入输出调用 CLI，浏览器通过同源 HTTP 与服务器发送事件（SSE）接收回复。已用 Codex CLI 0.180.0 和 Antigravity CLI 1.6.4 在 macOS 上验证。

## AI 记忆整理

### 两种使用方式

| 方式 | 触发时机 | 运行条件 |
| --- | --- | --- |
| 对话内提炼 | 新会话的钩子提示当前模型通过 MCP 提交候选和阶段摘要。是否调用由模型决定 | 已启用客户端的钩子、MCP、自动检索和提炼。无需单独启动 CLI |
| 后台整理 | 手动勾选共享会话，或打开自动整理，等新会话空闲后运行 | 网页服务常驻，对应官方 CLI 已安装且已登录。Docker 另需宿主机进程 |

**无需单独的 API Key。** 后台在本机通过标准输入把筛选后的对话发给官方 CLI。Codex 会话只交给 Codex，Antigravity 会话只交给 Antigravity。使用各自 CLI 的默认模型和账号额度，可能与桌面当前选中的具体模型不同。已有订阅的限制仍然适用。只有本地规则和检索时不需要安装 CLI。

### 启用后台整理

1. 用运行本服务的同一系统用户安装并登录 [Codex CLI](https://learn.chatgpt.com/docs/non-interactive-mode) 和 [Antigravity CLI](https://antigravity.google/docs/cli/getting-started/)。只需安装实际使用的来源。项目不会复制登录文件、读取浏览器凭据或替你登录。用以下命令确认分别使用 ChatGPT 账号和 Google OAuth。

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

每次后台任务最多带上 36 条新增消息、共 12,000 字符，每条截取前 1,800 字符，以及本会话上次摘要、最多 20 条同来源同项目的可共享记忆。不会为自动任务附上旧会话的记忆。手动处理旧会话时可对照该会话的记忆。长对话按批处理，完成后只处理新增部分。敏感词筛选、截断和本地历史缺失都可能造成遗漏。用户明确要求跳过记忆的会话会跳过后台整理。

**共享检索与后台整理是两套独立的范围设置。** 如果打开跨客户端检索，客户端对话本身可能已经引用另一端的内容。后台按来源隔离不能消除原对话中的引用。提交给模型的内容由各自服务商处理，官方 CLI 也可能保留本地运行记录。不要共享包含凭据或机密信息的对话。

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

客户端通过 `docker exec -i ai-memory` 运行容器里的 MCP 与钩子，共用容器数据库，不暴露额外端口。回到[启用客户端](#启用客户端)完成审核。这个选项不会启动原生网页服务。不要同时配置原生版与容器版同名 MCP。已有原生部署时，安装器会拒绝覆盖冲突的配置。Docker 使用单独的数据卷，不会自动带入原生安装的个人记忆和共享设置。

### 在宿主机运行网页对话和后台整理

网页聊天和后台整理需要此进程。只浏览历史或使用 MCP 时可以跳过。在宿主机按上文登录 CLI，使用与容器同一版本的源码执行以下命令。保持进程运行，按 Ctrl+C 停止。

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

阶段 3 和 4 在原数据库增建表和视图，保留原记忆、收藏、共享选项、后台整理设置与客户端配置。阶段 3 用户升级后可直接进入工作台。更早版本升级后重启客户端或重新连接 MCP，确认 `shiyi` 提供 13 个工具。首次启用后台自动整理需在网页明确开启。

无自启动安装请继续带上 `--no-autostart` 并手动重启前台进程。Windows 更新前请先在任务管理器中按命令行确认并结束本项目的 `pythonw.exe ...\ai-memory\app\web.py` 实例，避免误停其他 Python 任务。Docker 更新时使用原 Compose 参数重新构建启动。

**原生客户端配置**位于用户主目录。Windows 的 `~` 指 `%USERPROFILE%`。

| 用途 | Codex | Antigravity |
| --- | --- | --- |
| MCP | `~/.codex/config.toml` | `~/.gemini/config/mcp_config.json` |
| 钩子 | `~/.codex/hooks.json` | `~/.gemini/config/hooks.json` |
| 备用规则 | `~/.codex/AGENTS.md` | `~/.gemini/GEMINI.md` |

### 排查

| 现象 | 排查方法 |
| --- | --- |
| 网页打不开 | 检查是否已启动和端口是否冲突。macOS 用 `launchctl print "gui/$(id -u)/local.shiyi.memory"`，Linux 用 `systemctl --user status ai-memory` |
| 工作台没有模型 | 检查 CLI 和账号登录、系统用户与 PATH。Docker 检查宿主机进程。修复后点输入框下方的刷新按钮 |
| 原生续聊失败 | 检查账号额度、模型权限和 CLI 版本。原生会话在另一台电脑或已经移除时，选择「使用上下文副本重试」 |
| 没有对话 | 确认客户端已写入本地历史，查看同步错误。Docker 检查挂载和 UID 读取权限 |
| 钩子仍无请求 | 重新打开客户端并创建新会话，检查命令路径和钩子信任。原生安装可运行 `verify_hooks.py` |
| 配置冲突 | 检查同名 MCP 和钩子，不要覆盖无关配置。使用原安装的解释器重试检查 |
| SQLite 缺少 trigram | 使用带 FTS5 trigram 的新版 Python 或 Docker |

### 停用或卸载

先关闭自动检索和提炼并退出客户端。前台使用 Ctrl+C。Docker 按原 Compose 参数执行 `down`。其余平台按下表操作。

- **Windows**：在当前用户的注册表 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 中仅移除 `ai-memory` 值，结束本项目进程或注销。
- **macOS**：执行 `launchctl bootout "gui/$(id -u)/local.shiyi.memory"`，再将 `~/Library/LaunchAgents/local.shiyi.memory.plist` 移出 LaunchAgents 目录。
- **Linux**：执行 `systemctl --user disable --now ai-memory.service`，移走用户级 `ai-memory.service` 文件后执行 `systemctl --user daemon-reload`。

从上表的客户端配置中仅移除 `shiyi` MCP、调用 `recall_hook.py` 的钩子，以及 `<!-- shiyi:begin -->` 到 `<!-- shiyi:end -->` 的规则段。只停止网页不会停用独立的 MCP 与钩子。保留数据目录和备份，直到确认不再需要记忆。原始对话仍由客户端管理。

## 许可证

[MIT](LICENSE)
