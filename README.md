# codex-imagegen-mcp

让 Antigravity 等支持 MCP 的客户端调用你电脑上已登录的 **Codex CLI**。提交图片描述，拿到任务编号，稍后查询本机 PNG 文件路径。只用 stdio，无需开端口、填 API Key 或一直开着终端。

**使用前**请确认你的 ChatGPT 账号在 Codex 中能使用内置 `image_gen`。生成会联网并消耗你自己的额度。这个社区项目只负责本机调用和保存，不提供账号、额度或中转服务。

## Windows 速用

**1. 安装并检查。** 已有 [uv](https://docs.astral.sh/uv/getting-started/installation/) 和已登录的 [Codex CLI](https://developers.openai.com/codex/cli/)？在 PowerShell 运行下面四行。uv 会准备独立的 Python 3.11+ 环境，首次安装需要联网。

```powershell
uv tool install --python ">=3.11" https://github.com/fengdu2077/codex-imagegen-mcp/archive/refs/tags/v1.0.0.zip
$mcp = Join-Path (uv tool dir --bin) 'codex-imagegen-mcp.exe'
& $mcp --check
& $mcp --config
```

看到 `"ok": true` 表示找到了 CLI、ChatGPT 登录状态和可写目录。检查不生成图片，也无法判断剩余额度或生图权限。最后一条命令会打印适合这台电脑的 JSON，不会写入你的客户端设置。

<details>
<summary>还没有 uv 或 Codex CLI？先展开这里</summary>

只安装缺少的工具。以下 Codex 安装方式需要 [Node.js LTS](https://nodejs.org/) 自带的 npm。

```powershell
winget install --id=astral-sh.uv -e
npm.cmd install -g @openai/codex
```

重新打开 PowerShell，执行以下命令。登录时选择 ChatGPT，已经登录可跳过第一行。

```powershell
codex login
codex login status
codex --version
```

预期登录状态包含 `Logged in using ChatGPT`。如果 PowerShell 限制了 npm 的脚本，可用 `codex.cmd` 代替 `codex`，不用放宽系统执行策略。然后回到第 1 步。

</details>

**2. 接入 Antigravity IDE。** 在 Agent 侧栏点 **… → MCP Servers → Manage MCP Servers → View raw config**，把 `--config` 打印的 JSON 放进 `mcp_config.json`。已有其他服务时，只合并 `mcpServers` 里的 `codex-imagegen` 项，保留原配置。保存后刷新 MCP 列表或重启 IDE。

若 IDE 能从 PATH 找到安装的命令，也可以直接复制这份配置。

```json
{
  "mcpServers": {
    "codex-imagegen": {
      "command": "codex-imagegen-mcp",
      "args": []
    }
  }
}
```

**3. 发给 Agent 试一张。** 确认工具列表中能看到 `check_codex_status`、`start_image_job`、`get_image_job` 和 `list_image_jobs`。下面这句话会触发真实生成。

> 请用 codex-imagegen 的 start_image_job 生成一张横版文章配图，画一只橘猫在雨夜窗边用笔记本电脑，暖黄灯光，左侧留白，不要文字。只提交一次，用返回的 job_id 调 get_image_job，每次最多等 10 秒，成功后告诉我 output_path，失败就停下并告诉我错误码。

当 `status` 为 `succeeded`，打开 `output_path` 对应的图片确认结果。默认路径是 `~/Pictures/codex-imagegen-mcp/<job_id>/image.png`，Windows 下 `~` 指用户主目录。

## 其他终端和客户端

macOS / Linux 可安装 uv 和 Codex CLI，登录后执行以下命令。其他支持 MCP stdio 的客户端可复用打印出的 `command` 和 `args`。

```sh
uv tool install --python '>=3.11' https://github.com/fengdu2077/codex-imagegen-mcp/archive/refs/tags/v1.0.0.zip
"$(uv tool dir --bin)/codex-imagegen-mcp" --check
"$(uv tool dir --bin)/codex-imagegen-mcp" --config
```

[Google 官方 MCP 配置说明](https://antigravity.google/docs/ide/mcp)列出各产品的入口。Antigravity 的全局配置是 `~/.gemini/config/mcp_config.json`，工作区配置是 `.agents/mcp_config.json`。只在你信任的工作区使用，避免在多处重复注册。

## 任务与文件

| 工具 | 参数与行为 |
| --- | --- |
| `check_codex_status` | 无参数。做本地预检，不提交提示词。 |
| `start_image_job` | `prompt` 必填，最多 8000 个字符。可选 `timeout` 为 30–900 秒，默认 360 秒，不含排队和预检。返回 `job_id`。 |
| `get_image_job` | 传入 `job_id`，可选 `wait_seconds` 为 0–10，默认 0。`queued`、`running` 时继续查询同一编号，`succeeded` 或 `failed` 时停止。 |
| `list_image_jobs` | 无参数。列出此服务进程最近 32 个任务的状态和结果，不含提示词。 |

- 每个服务进程一次执行一个生图任务，最多接受 3 个未完成任务。不同客户端进程各自排队。没有自动重试或跨进程协调。
- 任务状态只存在内存。请保持客户端连接，刷新或退出可能中断生成。重启后旧编号失效，已保存的图片仍在磁盘上。
- 只支持文字生成单张静态 PNG。调用者不能指定文件名、输出路径、模型或 CLI 参数。每次在固定目录内新建随机编号子目录，独占写入文件。
- 想改保存位置，可在本机 MCP 配置的 `codex-imagegen` 对象里增加 `"env": {"CODEX_IMAGEGEN_OUT_DIR": "D:/Pictures/Codex"}`，换成你自己的可写绝对路径。不要使用链接、共享目录或不受信任的路径。

## 隐私与边界

本服务通过标准输入把描述交给 [`codex exec`](https://developers.openai.com/codex/noninteractive/)，使用临时工作目录、`--sandbox read-only`、`--ephemeral` 和 `--ignore-user-config`。这次生成不载入用户的 `config.toml`，请求禁用命令工具和网页搜索，不通过 shell 拼接参数。只接受 CLI 报告的 ChatGPT 登录方式，不读取认证文件，不代办登录，不更改客户端配置。

本机运行仍会把提示词发送到模型服务。MCP 客户端会看到本机路径，客户端、Codex 或系统可能保留历史、缓存和原图。本项目不另外保存提示词日志或转发给第三方。请避免敏感信息，按需确认每次生成，不要把个人账号接到公网服务。

服务只认这次进程的唯一 `thread.started` 事件和 `CODEX_HOME/generated_images/<thread_id>/` 下的新 PNG，默认 `CODEX_HOME` 是 `~/.codex`。不会打开对话记录、采信模型回复里的路径或扫描其他会话。超时会尝试结束本次进程树，Windows 使用 Job Object，其他系统使用独立进程组。若本次已留下唯一完整图片，返回 `recovered_after_timeout: true`。没有可靠文件时就报错。

## 常见问题

| 现象 | 处理方法 |
| --- | --- |
| IDE 找不到命令或启动超时 | 先在终端安装完成，用 `--config` 输出的绝对路径配置。单独运行不带参数的服务会等待 stdio 消息，这是正常行为。 |
| `cli_missing`、`cli_outdated` | 更新官方 CLI，确认 `codex exec --help` 支持上述选项。Windows 的 npm 安装需要能找到 Node。必要时在服务的 `env` 里将 `CODEX_IMAGEGEN_BIN` 设为可信的 `codex.exe`、`codex.js` 或 Unix 可执行文件的绝对路径，不要填 `.cmd` 或整行命令。 |
| `login_required`、`chatgpt_required`、`check_timeout` | 在同一用户下运行 `codex login status`。检查登录方式、`CODEX_HOME` 及本机权限。自定义凭据存储或 CLI 输出格式变化可能影响检查。 |
| `queue_full`、`unknown_job` | 先查 `list_image_jobs`。等待已有任务完成，确认客户端没有重启。不要反复提交。 |
| `timeout`、`codex_failed` | 检查网络、账号权限、额度和服务状态。确有需要时可在下一次提交时增加 `timeout`。超时或失败也可能消耗额度。 |
| `no_thread`、`no_image`、`ambiguous_image` | 没有唯一会话或没有唯一可取的 PNG。确认该版本和账号支持内置生图并能落盘。仅有内联数据、模型拒绝或目录结构变化时不会猜测图片来源。 |
| `invalid_image`、`stale_image`、`unsafe_path`、`local_error` | 检查可写目录、磁盘空间、系统时间、目录链接和进程权限。仅接受本次新生成、可解码且不超过 32 MiB 和 2400 万像素的单张静态 PNG。 |

## 验证范围与开发

在 Windows 上用真实 MCP stdio 客户端和受控 CLI 替身测试任务提交、查询、保存、超时、进程清理及失败场景。对照了 [Codex CLI 0.177.3 的图片目录实现](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/ext/image-generation/src/artifact.rs)和[命令参数](https://developers.openai.com/codex/cli/reference/)。未使用真实额度生图，未实测 Antigravity 界面或其他操作系统。CLI 的内部文件布局可能变化。

如需复测，克隆仓库后在根目录运行以下命令。需要 uv 和 Node.js，测试使用临时目录，不需要 Codex 账号。

```sh
uv run --no-project --with . python -m unittest discover -s tests -v
```

卸载可执行 `uv tool uninstall codex-imagegen-mcp`，再从客户端删除对应配置。请自行保管或清理输出图片。

[MIT 许可](LICENSE)覆盖本仓库的代码。Codex CLI 需单独安装，各依赖和服务适用各自的许可与条款。
