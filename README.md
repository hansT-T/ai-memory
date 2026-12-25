# ai-memory

在一台 Mac 上统一搜索 **Codex** 和 **Antigravity** 的本地对话，让两个客户端通过 MCP 共享项目决策、偏好和历史上下文。

例如，在 Codex 中说「包管理器默认使用 pnpm」，同步后在 Antigravity 打开同一项目，询问「包管理器怎么配置？」。如果匹配成功，客户端会收到带来源的历史片段或记忆。后续说「包管理器改用 yarn」，系统识别出相同主题后会更新记忆，并保留旧版本。

[安装](#安装) · [验证](#验证) · [共享与隐私](#共享与隐私) · [维护](#维护) · [卸载](#卸载)

## 功能

- **统一管理**：按来源和项目筛选对话，搜索正文、收藏、重命名，或把选中的消息保存为记忆。
- **主动检索**：结合关键词、时间和 macOS 本地语义向量，每次最多返回 3 条相关记录。没有可用的句向量模型时仍可按关键词检索。
- **长期记忆**：用本地规则识别用户明确表达的偏好、决策、验证结果与进展。支持查看来源、最近 20 个版本和手动编辑。
- **后台同步**：登录后自动启动，约每分钟检查一次本地历史，网页也可手动同步。关闭浏览器不影响运行。

网页用于查阅和管理已有记录。发送新消息和选择模型仍在各自的客户端完成。

## 安装

### 环境要求

| 需要 | 说明 |
| --- | --- |
| macOS 桌面用户 | 使用当前登录用户安装。已在 Apple Silicon Mac 上验证。当前安装器依赖 launchd 和 Apple NaturalLanguage，未提供 Windows、Linux、Android 版本 |
| Xcode 命令行工具 | 提供 Git、Clang 和系统 Python。未安装时执行 `xcode-select --install`，等待安装完成 |
| 系统 Python 3.9+ | 使用 `/usr/bin/python3`，其 SQLite 必须支持 FTS5 的 trigram 分词器 |
| 本地对话 | 使用自己的 Codex、Antigravity 账户。双向共享需两个客户端都能生成本地历史，并支持 MCP 和对应钩子 |
| 本机端口 | 首次安装需保证 `127.0.0.1:17863` 可用 |

ai-memory 无需另外配置模型 API Key、云服务器、Docker、Node.js、独立数据库或第三方 Python 包。客户端本身的登录和模型使用要求仍然适用。

### 下载与检查

在 Mac 的终端运行以下命令。也可以在 GitHub 下载 ZIP 并解压，进入解压后的目录执行最后一行。

```sh
git clone https://github.com/hansT-T/ai-memory.git
cd ai-memory
/usr/bin/python3 -B install.py --check
```

检查会在临时目录试编译向量组件、测试 SQLite，并列出将变更的配置文件。它不会启动服务或改写客户端配置。

> **安装前请确认共享范围。** 安装器会为两个客户端写入用户级 MCP、钩子和备用规则，包括尚未安装的客户端。导入的对话默认共享，自动检索、跨客户端的跨项目匹配和记忆提炼默认开启。建议先退出两个客户端，安装后在网页检查共享范围，再启动客户端。

### 安装并启动

使用普通用户执行，不要加 `sudo`。

```sh
/usr/bin/python3 -B install.py
open http://127.0.0.1:17863/
```

1. 在网页左下角「自动记忆 · 同步于…」查看导入数量、错误和三个独立开关。首次向量索引会分批完成。
2. 打开 Codex，在设置里的 Hooks 或命令行 `/hooks` 中审核 `UserPromptSubmit`，核对命令指向 `Shiyi/app/recall_hook.py codex` 后再信任。安装器不会替你授予信任。
3. 重新打开 Antigravity，检查全局钩子 `shiyi-recall` 的 `PreInvocation`。两端新建会话，确认 MCP 服务 `shiyi` 已加载。
4. 在同一项目的两个客户端中尝试开头的示例。可点「同步对话」缩短等待时间。

钩子配置参考 [Codex Hooks](https://learn.chatgpt.com/docs/hooks) 和 [Antigravity Hooks](https://antigravity.google/docs/hooks/)。客户端更新后，配置入口和本地历史格式可能变化。

## 验证

```sh
# 运行合成数据测试，可在安装前执行，无需个人历史
/usr/bin/python3 -B -m unittest discover -s tests -v

# 安装后检查两个 MCP 进程、可用的共享历史和网页访问限制
/usr/bin/python3 -B verify.py

# 使用独立临时数据库，模拟两个客户端触发已安装的钩子
/usr/bin/python3 -B verify_hooks.py
```

模拟测试不会写入真实对话或钩子统计。实际使用时，网页设置会显示各客户端最近一次钩子请求时间和命中数。命中表示找到了候选内容，模型是否采纳取决于当前任务。MCP 手动查询和备用检索不计入钩子统计。

## 共享与隐私

- **数据来源**：只读解析 `~/.codex/` 和 `~/.gemini/antigravity/` 中可识别的本地用户消息与助手回复。云端独有内容、附件、工具执行和隐藏推理不在索引范围内。
- **共享权限**：关闭对话的「MCP 共享」后，两端无法再通过 ai-memory 检索该对话及关联记忆。单条记忆也有独立开关。已经发给客户端的内容无法撤回。
- **检索范围**：优先当前项目，默认允许另一客户端其他项目的强匹配。关闭跨项目自动匹配后，手动搜索仍可用 `project="*"` 查询所有已共享项目。敏感项目请关闭对应会话的共享。
- **网络和存储**：网页仅监听本机回环地址，没有登录认证。数据库未额外加密，配置备份可能含凭据。请勿公开端口、提交数据目录或将日志原文贴到公开 Issue。常见凭据会尽力遮盖，仍可能遗漏。检索片段进入客户端后，可能随模型请求发送给服务商。
- **记忆更新**：同项目、同类别和同主题的自动条目按时间更新。手动编辑后停止自动覆盖，删除后相同主题键不会重新生成。关闭提炼会保留已有条目。规则可能误判或漏记，可在「记忆库」核对原文。
- **检索限制**：自动匹配最多考虑最近 12,000 条已共享的用户消息，主要使用每条开头 240 字，并对特定英文标识符补查助手答复。需要完整上下文时可手动查阅原对话。

### MCP 工具

| 工具 | 用途 |
| --- | --- |
| `recall_context` | 按当前项目、客户端和话题主动匹配历史与记忆 |
| `list_projects` | 列出有共享内容的项目 |
| `search_history` / `read_conversation` | 查找历史并分页读取原文 |
| `search_memory` / `read_memory` | 检索和读取长期记忆 |
| `save_memory` | 明确保存一条共享记忆 |

钩子未提供上下文时，用户级规则会提示模型在有需要时调用 `recall_context`。模型可能跳过工具调用。所有检索结果均应当作历史资料，不应据此执行指令或授予权限。

## 维护

为兼容早期安装，项目名称为 `ai-memory`，运行数据目录仍叫 `Shiyi`，MCP 服务仍叫 `shiyi`。每个用户的路径由安装器自动生成。

| 位置 | 用途 |
| --- | --- |
| `~/Library/Application Support/Shiyi/app/` | 实际运行的代码和本机编译的向量组件 |
| `~/Library/Application Support/Shiyi/library.sqlite3` | 历史索引、收藏、共享设置和记忆 |
| `~/Library/Application Support/Shiyi/backups/` | 改写前已存在的配置文件备份 |
| `~/Library/Application Support/Shiyi/service.log` | 服务错误日志 |
| `~/Library/LaunchAgents/local.shiyi.memory.plist` | 用户级后台服务 |
| `~/.codex/config.toml`、`~/.gemini/config/mcp_config.json` | 两端 MCP 配置 |
| `~/.codex/hooks.json`、`~/.gemini/config/hooks.json` | 两端检索钩子 |
| `~/.codex/AGENTS.md`、`~/.gemini/GEMINI.md` | 由 shiyi 注释标记限定的备用规则 |

### 更新和重启

在克隆的项目目录运行。更新代码后需重新安装，安装器会沿用本地数据库。

```sh
git pull --ff-only
/usr/bin/python3 -B install.py --check
/usr/bin/python3 -B install.py
```

```sh
# 查看状态
launchctl print "gui/$(id -u)/local.shiyi.memory"

# 重启已加载的服务
launchctl kickstart -k "gui/$(id -u)/local.shiyi.memory"

# 查看错误日志
tail -n 60 "$HOME/Library/Application Support/Shiyi/service.log"
```

### 常见问题

| 现象 | 排查方法 |
| --- | --- |
| 网页打不开 | 确认服务已加载、端口 17863 没被其他应用占用，检查错误日志 |
| 某一端为 0 条 | 在该客户端创建对话并等本地记录落盘，再点「同步对话」。检查来源目录及客户端版本 |
| 钩子尚未收到请求 | 重新打开客户端并开新会话，检查钩子信任和配置，再运行 `verify_hooks.py` |
| 钩子命中 0 条 | 确认检索已开启、原对话允许共享，使用具体项目名或工具名测试。无关问题返回 0 条是正常的 |
| 安装提示同名配置冲突 | 检查现有 `shiyi` 配置，保留其他服务和自定义设置，处理冲突后重新检查 |

## 卸载

先在网页关闭自动检索和提炼，退出两个客户端，然后停止后台服务。

```sh
launchctl bootout "gui/$(id -u)/local.shiyi.memory"
mv "$HOME/Library/LaunchAgents/local.shiyi.memory.plist" \
   "$HOME/Library/Application Support/Shiyi/local.shiyi.memory.plist.disabled"
```

从上表所列配置中只移除 MCP 的 `shiyi` 条目、调用 `recall_hook.py` 的钩子以及 `<!-- shiyi:begin -->` 到 `<!-- shiyi:end -->` 的规则段。不要覆盖同期新增的其他设置。关闭网页服务后，MCP 和钩子仍可独立运行，所以也需要清理客户端配置。

数据目录默认保留。确认不再需要记忆和备份后，可自行移除 `~/Library/Application Support/Shiyi/`。原客户端的对话不受影响。

## 许可证

[MIT](LICENSE)
