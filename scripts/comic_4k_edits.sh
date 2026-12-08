#!/usr/bin/env bash
# ==============================================================================
# 4K AI 漫剧参考图锁定一键调用脚本（macOS / Linux / WSL / Git Bash）
# 接口：POST /v1/images/edits (multipart/form-data)
# 默认尺寸：2160x3840（竖屏 9:16 4K，严格 <= 3840 最长边限制）
# 默认超时：180 秒（避免 4K 渲染第 60 秒被默认超时截断）
# 配套排障指南：https://tool.wanderai.shop/guides/ai-comic-4k-character-drift.html
# ==============================================================================
set -euo pipefail

BASE_URL="${AI_BASE_URL:-https://wanderai.ccodes.dev/v1}"
API_KEY="${AI_API_KEY:-${OPENAI_API_KEY:-}}"
MODEL="${AI_IMAGE_MODEL:-gpt-image-1}"
SIZE="2160x3840"
TIMEOUT="180"
GROUP="${AI_SUBSTATION_GROUP:-}"
IMAGE_PATH=""
PROMPT=""
OUTPUT_PATH="comic_4k_output_$(date +%Y%m%d_%H%M%S).png"
DRY_RUN="0"

usage() {
  cat <<'EOF'
用法:
  ./comic_4k_edits.sh -i <参考图路径> -p "<漫剧分镜提示词>" [选项]

必填参数:
  -i, --image <path>       角色三视图/参考图文件路径（PNG/JPG/WEBP）
  -p, --prompt <text>      4K 分镜提示词（建议明确强调“严格保持参考图主角面部、发型与服装一致”）

常用选项:
  -s, --size <WxH>         输出分辨率，默认 2160x3840（竖屏 4K）；横屏可用 3840x2160（最长边必须 <= 3840）
  -m, --model <name>       出图模型名，默认 gpt-image-1
  -o, --output <path>      输出 PNG 保存路径，默认自动按时间戳命名
  -t, --timeout <sec>      请求超时时间（秒），默认 180
  -g, --group <name>       可选 X-Substation-Group 请求头（单分组 ssk_ 密钥无需填写）
  --base-url <url>         API Base URL（默认读取 AI_BASE_URL）
  --api-key <key>          API Key（默认读取 AI_API_KEY 或 OPENAI_API_KEY）
  --dry-run                仅校验参数并打印即将执行的请求信息，不实际发请求
  -h, --help               显示帮助信息

示例:
  export AI_API_KEY="ssk_你的图像单分组密钥"
  ./comic_4k_edits.sh \
    -i ./character_sheet_4k.png \
    -p "严格保持参考图主角发型、五官与外套一致，生成竖屏四格日系漫剧分镜，电影级光影与清晰线条" \
    -s 2160x3840 \
    -o ./scene_01_4k.png
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -i|--image) IMAGE_PATH="$2"; shift 2 ;;
    -p|--prompt) PROMPT="$2"; shift 2 ;;
    -s|--size) SIZE="$2"; shift 2 ;;
    -m|--model) MODEL="$2"; shift 2 ;;
    -o|--output) OUTPUT_PATH="$2"; shift 2 ;;
    -t|--timeout) TIMEOUT="$2"; shift 2 ;;
    -g|--group) GROUP="$2"; shift 2 ;;
    --base-url) BASE_URL="$2"; shift 2 ;;
    --api-key) API_KEY="$2"; shift 2 ;;
    --dry-run) DRY_RUN="1"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[错误] 未知参数: $1" >&2; usage; exit 1 ;;
  esac
done

# 1. 基础参数校验
if [[ -z "$IMAGE_PATH" || -z "$PROMPT" ]]; then
  echo "[错误] 必须提供 -i <参考图路径> 与 -p <提示词>。" >&2
  usage
  exit 1
fi

if [[ ! -f "$IMAGE_PATH" ]]; then
  echo "[错误] 找不到参考图文件: $IMAGE_PATH" >&2
  exit 1
fi

# 2. 前置校验 4K 尺寸（最长边 <= 3840）
if [[ ! "$SIZE" =~ ^([0-9]+)[xX]([0-9]+)$ ]]; then
  echo "[错误] 尺寸格式不合法: $SIZE（应为 2160x3840 或 3840x2160）" >&2
  exit 1
fi
WIDTH="${BASH_REMATCH[1]}"
HEIGHT="${BASH_REMATCH[2]}"
LONGEST="$WIDTH"
if (( HEIGHT > LONGEST )); then
  LONGEST="$HEIGHT"
fi
if (( LONGEST > 3840 )); then
  echo "[拦截] 尺寸 ${SIZE} 最长边 ${LONGEST}px 超过 3840px 硬限制！" >&2
  echo "建议修改为：竖屏 2160x3840 或 横屏 3840x2160。" >&2
  echo "排障指南：https://tool.wanderai.shop/guides/size-3840-error.html" >&2
  exit 1
fi

# 3. 标准化接口 URL
BASE_URL="${BASE_URL%/}"
if [[ "$BASE_URL" != */v1 ]]; then
  BASE_URL="${BASE_URL}/v1"
fi
ENDPOINT="${BASE_URL}/images/edits"

if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] 参数校验通过，未发起真实网络请求："
  echo "  Endpoint : $ENDPOINT"
  echo "  Model    : $MODEL"
  echo "  Size     : $SIZE（最长边 ${LONGEST}px <= 3840px）"
  echo "  Timeout  : ${TIMEOUT}s"
  echo "  Image    : $IMAGE_PATH"
  echo "  Output   : $OUTPUT_PATH"
  exit 0
fi

if [[ -z "$API_KEY" ]]; then
  echo "[错误] 未设置 API Key。请执行 export AI_API_KEY=\"ssk_你的单分组密钥\" 或传入 --api-key。" >&2
  exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
  echo "[错误] 当前环境未安装 curl。" >&2
  exit 1
fi

# 4. 发起 multipart/form-data 请求
TMP_RESP="$(mktemp)"
trap 'rm -f "$TMP_RESP"' EXIT

CURL_ARGS=(
  -sS
  -X POST "$ENDPOINT"
  -H "Authorization: Bearer ${API_KEY}"
  --connect-timeout 20
  --max-time "$TIMEOUT"
  -F "model=${MODEL}"
  -F "image=@${IMAGE_PATH}"
  -F "size=${SIZE}"
  -F "prompt=${PROMPT}"
  -o "$TMP_RESP"
  -w "%{http_code}"
)

if [[ -n "$GROUP" ]]; then
  CURL_ARGS+=(-H "X-Substation-Group: ${GROUP}")
fi

echo "[开始] 正在调用 ${ENDPOINT}（尺寸 ${SIZE}，超时上限 ${TIMEOUT}s，预计耗时 45~75 秒）..."
START_TS="$(date +%s)"
HTTP_CODE="$(curl "${CURL_ARGS[@]}")"
END_TS="$(date +%s)"
ELAPSED="$((END_TS - START_TS))"

if [[ "$HTTP_CODE" -lt 200 || "$HTTP_CODE" -ge 300 ]]; then
  echo "[失败] HTTP ${HTTP_CODE}（耗时 ${ELAPSED}s）" >&2
  head -c 600 "$TMP_RESP" >&2
  echo "" >&2
  echo "排查参考：" >&2
  echo "  - 400 X-Substation-Group：请使用单分组 ssk_ 密钥（https://tool.wanderai.shop/guides/x-substation-group-header.html）" >&2
  echo "  - 400 size 报错：确保最长边 <= 3840（https://tool.wanderai.shop/guides/size-3840-error.html）" >&2
  echo "  - 403 model_unavailable：检查 USD 钱包余额与分组权限（https://tool.wanderai.shop/guides/claude-code-403-model-unavailable.html）" >&2
  echo "  - 502/504 超时：确认 --timeout >= 180 并重试（https://tool.wanderai.shop/guides/upstream-502-timeout.html）" >&2
  exit 1
fi

# 5. 自动解析 b64_json 或 url 保存成 PNG
if command -v python3 >/dev/null 2>&1; then
  python3 - "$TMP_RESP" "$OUTPUT_PATH" <<'PYEOF'
import base64
import json
import sys
import urllib.request

resp_file, out_file = sys.argv[1], sys.argv[2]
with open(resp_file, "r", encoding="utf-8") as f:
    data = json.load(f)

items = data.get("data") or []
if not items:
    raise SystemExit("[错误] 响应中缺少 data 数组，原始返回已保存。")

item = items[0]
if item.get("b64_json"):
    with open(out_file, "wb") as out:
        out.write(base64.b64decode(item["b64_json"]))
    print(f"[成功] 已从 b64_json 解码并保存到: {out_file}")
elif item.get("url"):
    urllib.request.urlretrieve(item["url"], out_file)
    print(f"[成功] 已从返回链接下载并保存到: {out_file}")
else:
    raise SystemExit("[错误] 返回项既无 b64_json 也无 url 字段。")
PYEOF
  echo "[完成] 总耗时 ${ELAPSED}s，输出文件：${OUTPUT_PATH}"
else
  cp "$TMP_RESP" "${OUTPUT_PATH}.json"
  echo "[提示] 未检测到 python3，已将原始 JSON 响应保存至 ${OUTPUT_PATH}.json（耗时 ${ELAPSED}s）。"
fi
