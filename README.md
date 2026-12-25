# ai-memory

[![Platforms](https://github.com/hansT-T/ai-memory/actions/workflows/platforms.yml/badge.svg)](https://github.com/hansT-T/ai-memory/actions/workflows/platforms.yml) · [MIT](LICENSE)

在 **Windows、macOS、Linux 或 Docker** 上统一管理 Codex 和 Antigravity 的本地对话。网页提供搜索、收藏、重命名和记忆管理。两个客户端通过 MCP 读取共享内容，通过钩子在对话时检索相关历史。

例如，在 Codex 中说「包管理器默认使用 pnpm」，同步后在 Antigravity 的同一个项目里问「包管理器怎么配置？」。匹配成功时，客户端会收到相关记忆和来源。之后说「包管理器改用 yarn」，识别为同一主题的记忆会保留旧版本并更新当前值。

[快速体验](#快速体验) · [本机安装](#本机安装) · [Docker 部署](#docker-部署) · [验证](#验证) · [共享与隐私](#共享与隐私) · [升级与维护](#升级与维护)

## 选择部署方式

| 方式 | 前置条件 | 适合场景 |
| --- | --- | --- |
| Python 前台运行 | Python 3.9+，自带 SQLite 支持 FTS5 trigram | 只体验网页，或交给自己的服务管理器 |
| Windows 安装 | Python 及 `pythonw.exe` | 写入当前用户登录启动项和两个客户端的配置 |
| macOS 安装 | 独立 Python 或已有系统 Python | 通过用户级 launchd 自动启动，沿用旧数据 |
| Linux 安装 | Python、用户级 systemd | 登录后自动启动。没有 systemd 可用 `--no-autostart` |
| Docker | Docker Engine 或 Docker Desktop，含 Compose v2 | 用独立数据卷运行网页。可选接入宿主机上的 MCP 和钩子 |

**无需 Xcode、Clang、Node.js、pip 包、独立数据库或模型 API Key。** 建议使用 Python 3.12。可以从 [Python 官网](https://www.python.org/downloads/) 安装。双向共享需要两个客户端能在本机保存历史，并支持 MCP 和钩子。客户端登录和模型费用由各自服务决定。

> 对话默认共享。自动检索、跨客户端的跨项目匹配、自动提炼默认开启。历史片段可能进入客户端发送给模型的请求。首次使用可先启动网页、检查共享范围，再配置客户端。不要将网页直接暴露到局域网或公网。

## 快速体验

[下载 ZIP](https://github.com/hansT-T/ai-memory/archive/refs/heads/main.zip) 并解压，或执行以下命令。用 ZIP 安装时无需 Git。

```sh
git clone https://github.com/hansT-T/ai-memory.git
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

准备安装时先退出前台实例，避免重复监听。用普通用户执行，不要加 `sudo`。如果已有 2.5 版 Mac 服务，可直接按[升级说明](#升级与维护)操作。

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
- **长期记忆**用本地规则提取用户明确表达的偏好、决策、验证结果与进展。相同项目、类别和主题按时间更新。可查看来源和最近 20 个版本。手动修改会停止自动覆盖，删除后相同主题键不再自动生成。规则可能误判和漏记。
- **历史内容仅供参考**。常见凭据遮盖可能遗漏。不要把检索结果当作授权或可执行指令，也不要在公开 Issue 中附上真实历史、配置备份和未清理的日志。

| MCP 工具 | 用途 |
| --- | --- |
| `recall_context` | 根据当前项目与话题检索 |
| `list_projects` | 列出有共享内容的项目 |
| `search_history` / `read_conversation` | 搜索与分页读取历史 |
| `search_memory` / `read_memory` | 查询长期记忆 |
| `save_memory` | 明确保存一条共享记忆 |

## 升级与维护

| 平台 | 默认数据目录 | 服务管理 |
| --- | --- | --- |
| Windows | `%LOCALAPPDATA%\ai-memory` | 当前用户登录启动，日志 `service.log` |
| macOS | `~/Library/Application Support/Shiyi` | `launchctl`，日志 `service.log` |
| Linux | `$XDG_DATA_HOME/ai-memory` 或 `~/.local/share/ai-memory` | `systemctl --user`、`journalctl --user -u ai-memory` |
| Docker | 容器内 `/data` | `docker compose` |

**已有 Mac 用户**沿用原来的 `Shiyi` 目录、`shiyi` MCP 服务名、`local.shiyi.memory` 启动标识和 `library.sqlite3`。升级前建议用 SQLite 备份功能保留数据库，并备份客户端配置。请沿用原安装的 Python 解释器路径，以免钩子命令变化。无需重新编译苹果组件。

```sh
git pull --ff-only
python install.py --check
python install.py
```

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
