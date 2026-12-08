# AI API 高频报错码与一行修复速查表（2026 生产版）

> 本文档面向 **Claude Code / Cursor / Cline / Roo Code / Cherry Studio / ComfyUI / Python 自动化脚本** 开发者，以及 **4K AI 漫剧与 Seedance 视频批量生产团队**。
> 配套开源诊断脚本位于本仓库 [`scripts/`](../scripts/) 目录；完整交互式排障与 AI 月度成本计算器见在线工具站：**[Wander AI 排障与成本工具站（tool.wanderai.shop）](https://tool.wanderai.shop)**。

---

## 一、10 秒总览：高频报错一键定位矩阵

| HTTP 状态码 / 报错关键词 | 高发客户端与场景 | 第一排查动作（10 秒定位） | 配套脚本 / 完整深度排障指南 |
| :--- | :--- | :--- | :--- |
| **400** `size longest edge must be <= 3840` | 4K AI 漫剧、三视图、ComfyUI 生图 | 把 `4096x2304` 改为 `3840x2160`（横屏）或 `2160x3840`（竖屏） | [4K 尺寸超限 3840 完整修复指南](https://tool.wanderai.shop/guides/size-3840-error.html) |
| **400** `请通过 X-Substation-Group 传入分组` | Claude Code、Cursor、Cherry Studio、Dify | 在控制台新建**单分组 `ssk_` 密钥**（只勾 1 个分组），免 Header 通用 | [X-Substation-Group 报错免改代码解法](https://tool.wanderai.shop/guides/x-substation-group-header.html) |
| **400** `anthropic-version header is required` | 自研脚本 / 网关调用 `/v1/messages` | 请求头显式补齐 `anthropic-version: 2023-06-01` 与 `x-api-key` | [Anthropic Version Header 报错修复](https://tool.wanderai.shop/guides/anthropic-version-header-error.html) |
| **403** `model_unavailable` 或模型列表为空 | Claude Code、Cline、Roo Code、Open WebUI | 先测 `GET /v1/models`，核对 USD/CNY 双钱包余额与标准模型名 | [403 model_unavailable 三步排查法](https://tool.wanderai.shop/guides/claude-code-403-model-unavailable.html) |
| **404** 路径错误或 `/v1/v1/chat/completions` | Cursor 自定义 Base URL、OpenAI SDK | 检查客户端是否自动追加 `/v1`，避免手动多写一层 `/v1` | [Cursor 自定义 Base URL 避坑指南](https://tool.wanderai.shop/guides/cursor-custom-api-base-url.html) |
| **429** `rate_limit_exceeded` / 并发超限 | 批量脚本、多 Agent 并发任务 | 接入指数退避 + Jitter 重试，尊重 `Retry-After` 响应头 | [429 限流根治与 Python 重试方案](https://tool.wanderai.shop/guides/openai-429-rate-limit-fix.html) |
| **502 / 503 / 504** `upstream_error` / 断流 | 长上下文编程、晚高峰批量出图 | 仅对 429/502/503/504 重试最多 3 次，长对话及时 `/compact` | [502/504 上游超时与断流兜底方案](https://tool.wanderai.shop/guides/upstream-502-timeout.html) |
| **超时中断**（30s/60s 被强杀） | ComfyUI 节点、4K 参考图渲染 | 将客户端与工作流节点超时调至 **≥ 180 秒** | [ComfyUI 与 4K 接口超时专项修复](https://tool.wanderai.shop/guides/comfyui-api-timeout-fix.html) |
| **参考图失效 / 漫剧多镜头变脸** | AI 漫剧连续分镜、角色一致性锁定 | 强制走 `POST /v1/images/edits`（`multipart/form-data`），禁止静默回退文生图 | [4K AI 漫剧角色漂移与参考图锁定指南](https://tool.wanderai.shop/guides/ai-comic-4k-character-drift.html) |
| **Cline / Roo Code 鉴权或协议报错** | VS Code AI 编程插件 | 正确选择 OpenAI Compatible / Anthropic 协议并填单分组 Key | [Cline 与 Roo Code 完整配置排障](https://tool.wanderai.shop/guides/cline-roo-code-api-setup.html) |

> 完整 26 篇分类排障与成本测算文章总目录：[https://tool.wanderai.shop/guides/](https://tool.wanderai.shop/guides/)

---

## 二、五大最高频报错详细排查与一键验证命令

### 1. HTTP 400 `size longest edge must be <= 3840`

- **触发原因**：请求体中 `size` 传入了 `4096x2304`、`4096x4096` 或 `2304x4096`，超过 4K 图像渠道单边 `3840` 像素硬限制。
- **标准合规尺寸速查**：
  - 横屏 16:9（角色三视图 / 宽屏分镜）：`3840x2160`
  - 竖屏 9:16（手机 4K 漫剧 / 封面）：`2160x3840`
  - 方形高清设定图：`2048x2048` 或 `3840x3840`
- **本地离线预检命令**（调用本仓库诊断脚本）：
  ```bash
  python3 scripts/check_api_health.py --size-only --size 2160x3840
  ```
- **深度文档**：[HTTP 400 size longest edge must be <= 3840 完整解析](https://tool.wanderai.shop/guides/size-3840-error.html)

---

### 2. HTTP 400 `请通过 X-Substation-Group 传入分组`

- **触发原因**：一个 API Key 同时绑定了多个分组，但客户端（如 Claude Code、Cursor、Cherry Studio、Dify）不支持配置自定义请求头 `X-Substation-Group`。
- **零改代码最佳实践**：
  1. 按用途拆分成独立的**单分组 `ssk_` 密钥**（编程用 Key A、4K 出图用 Key B、视频用 Key C）；
  2. 每个 Key 仅勾选 **1 个目标分组**，调用 `/v1/models`、`/v1/chat/completions`、`/v1/images/edits` 全部免 Header 直接放行。
- **一键验证单分组状态**：
  ```bash
  export AI_API_KEY="ssk_你的单分组密钥"
  python3 scripts/check_api_health.py --runs 3
  ```
- **深度文档**：[X-Substation-Group 分组报错与单分组 Key 配置法](https://tool.wanderai.shop/guides/x-substation-group-header.html)

---

### 3. HTTP 403 `model_unavailable` 或 `/v1/models` 返回空列表

- **三大常见根因**：
  1. **双币种钱包不匹配**：Claude / OpenAI / Codex / 4K 图像渠道通常走 **USD 钱包**，国产视频/文本渠道可能走 **CNY 钱包**，余额在另一侧会直接拒单；
  2. **填错了模型标识符**：必须传标准字符串模型名（如 `claude-sonnet-4-5`、`gpt-5-codex`），不可填后台数字 ID 或 UUID；
  3. **Key 权限未勾选目标分组**。
- **一键端到端诊断（含最小对话探针）**：
  ```bash
  python3 scripts/check_api_health.py --check-chat --model claude-sonnet-4-5
  ```
- **深度文档**：[Claude Code / Cursor HTTP 403 model_unavailable 根治指南](https://tool.wanderai.shop/guides/claude-code-403-model-unavailable.html)

---

### 4. 4K AI 漫剧多镜头变脸、丢参考图与超时中断

- **三大必须同时满足的条件**：
  1. 强制调用 **`POST /v1/images/edits`**（`multipart/form-data` 上传角色三视图），严禁错误退化到 `/v1/images/generations`；
  2. 输出分辨率严格遵循最长边 `<= 3840`（竖屏四格漫剧推荐 `2160x3840`）；
  3. 请求超时必须设为 **≥ 180 秒**（4K 带参考图实测耗时约 50~75 秒，默认 30s 超时会直接中断并浪费重试）。
- **直接调用本仓库跨平台脚本**：
  - macOS / Linux / WSL：
    ```bash
    ./scripts/comic_4k_edits.sh -i ./character_sheet.png -p "严格保持参考图主角发型、五官与服装一致，生成竖屏四格漫剧分镜" -s 2160x3840
    ```
  - Windows PowerShell 5.1：
    ```powershell
    .\scripts\comic_4k_edits.ps1 -ImagePath ".\character_sheet.png" -Prompt "严格保持参考图主角发型、五官与服装一致，生成竖屏四格漫剧分镜" -Size "2160x3840"
    ```
- **深度文档**：[4K AI 漫剧角色漂移与参考图锁定实战](https://tool.wanderai.shop/guides/ai-comic-4k-character-drift.html)

---

### 5. HTTP 429 / 502 / 503 / 504 波动与生产重试原则

- **核心铁律**：
  - **只重试临时故障**：`408`、`429`、`500`、`502`、`503`、`504` 与网络超时；
  - **绝不重试确定性错误**：`400`、`401`、`403`、`404`、`422` 应立即中断并输出中文排障提示；
  - **指数退避 + 抖动**：例如 `2s -> 5s -> 12.5s`（最多 3 次），优先尊重服务端 `Retry-After` 响应头。
- **开箱即用模板**：直接引入本仓库 [`scripts/smart_retry_client.py`](../scripts/smart_retry_client.py)，支持 OpenAI / Anthropic 双协议及 180 秒 4K 出图超时兜底。
- **深度文档**：
  - [Python OpenAI SDK 生产级重试模板指南](https://tool.wanderai.shop/guides/python-openai-sdk-retry-template.html)
  - [HTTP 429 速率限制完整解决方案](https://tool.wanderai.shop/guides/openai-429-rate-limit-fix.html)
  - [HTTP 502/504 上游超时排查手册](https://tool.wanderai.shop/guides/upstream-502-timeout.html)

---

## 三、客户端接入与 2026 降本选型延伸阅读

### 热门客户端保姆级接入文档
- [Claude Code CLI 接入与防掉线配置指南](https://tool.wanderai.shop/guides/claude-code-setup-guide.html)
- [Cursor 自定义 API 完整接入指南](https://tool.wanderai.shop/guides/cursor-api-setup-guide.html)
- [Cherry Studio 多模型聚合 API 接入教程](https://tool.wanderai.shop/guides/cherry-studio-api-setup.html)
- [Dify 自定义模型供应商接入教程](https://tool.wanderai.shop/guides/dify-custom-model-setup.html)
- [Open WebUI 聚合 API 接入教程](https://tool.wanderai.shop/guides/open-webui-api-setup.html)

### 成本对比与选型计算工具
- 在线免费成本计算器：[https://tool.wanderai.shop](https://tool.wanderai.shop)
- [Claude Pro 包月 vs API 按量真实成本对比](https://tool.wanderai.shop/guides/claude-pro-vs-api-cost.html)
- [Claude Ultra（200 美元档）到底值不值？](https://tool.wanderai.shop/guides/claude-ultra-200-worth-it.html)
- [Claude Code 真实账单测算方法](https://tool.wanderai.shop/guides/claude-code-pricing-calculator.html)
- [4K AI 漫剧批量出图成本控制指南](https://tool.wanderai.shop/guides/ai-comic-4k-cost-guide.html)
- [按张计费 vs 按 Token 计费出图对比](https://tool.wanderai.shop/guides/token-vs-per-image-pricing.html)
- [Seedance AI 视频 API 成本拆解](https://tool.wanderai.shop/guides/seedance-video-api-pricing.html)

---

## 四、工具与服务入口

- **免费交互式排障 & 成本计算站**：[tool.wanderai.shop](https://tool.wanderai.shop)
- **稳定包月纯订阅方案（Claude Pro / Claude Ultra 200 美元档 / ChatGPT Plus & Pro）**：[www.wanderai.shop](https://www.wanderai.shop)
- **多模型聚合 API 控制台（支持单分组免 Header 密钥 / 4K 出图 / Seedance 视频）**：[wanderai.ccodes.dev](https://wanderai.ccodes.dev/register)

---

## 附录：将本工具包推送到现有 GitHub 仓库的 4 行命令

> 目标仓库：`https://github.com/floracunningham5-svg/ai-api-troubleshooting-and-cost-guide`

```powershell
# 1. 克隆现有仓库到临时目录
git clone https://github.com/floracunningham5-svg/ai-api-troubleshooting-and-cost-guide.git
cd ai-api-troubleshooting-and-cost-guide

# 2. 将本目录（github-toolkit）下的 scripts/ 与 docs/ 复制到仓库根目录
Copy-Item -Recurse -Force "c:\Users\Administrator\Downloads\wanderiai中转站\被动流量引擎\01-开源与外链矩阵\github-toolkit\*" .

# 3. 检查变更并提交推送
git status
git add scripts docs
git commit -m "feat: add zero-dependency API health checker, retry client, 4K edits scripts, and error cheatsheet"
git push origin main
```
