#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI API 全链路健康诊断脚本（零第三方依赖，仅使用 Python 标准库）
仓库：https://github.com/floracunningham5-svg/ai-api-troubleshooting-and-cost-guide
在线工具与排障指南：https://tool.wanderai.shop/guides/

核心诊断能力：
1. Base URL 格式与重复 /v1/v1 路径检查
2. /v1/models 连通性测试与多次请求延迟测速（Min / Avg / Max）
3. 单分组 Key 与 X-Substation-Group 报错智能识别
4. HTTP 403 model_unavailable（USD/CNY 双钱包余额、权限、模型名）定位
5. 4K 漫剧/视觉出图尺寸合规校验（最长边 <= 3840）
6. 可选极简 /v1/chat/completions 真实对话探针
"""

import argparse
import json
import os
import re
import ssl
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE_URL = "https://wanderai.ccodes.dev/v1"
MAX_4K_EDGE = 3840
RECOMMENDED_4K_SIZES = {
    "横屏 16:9（角色三视图 / 宽屏分镜）": "3840x2160",
    "竖屏 9:16（手机 AI 漫剧 / 短视频封面）": "2160x3840",
    "方形高清（角色头像 / 设定卡）": "2048x2048 或 3840x3840",
}


def normalize_base_url(raw_url: str):
    """标准化 Base URL，并检查常见配置误区。"""
    warnings = []
    url = raw_url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        warnings.append("Base URL 缺少协议头，已自动补全 https://")
        url = "https://" + url

    if re.search(r"/v1/v1($|/)", url):
        warnings.append(
            "检测到重复路径 /v1/v1！很多客户端会自动拼接 /v1，请核对配置。"
            "详见：https://tool.wanderai.shop/guides/cursor-custom-api-base-url.html"
        )

    parsed = urllib.parse.urlparse(url)
    path = parsed.path.rstrip("/")
    if not path.endswith("/v1"):
        warnings.append("Base URL 末尾未包含 /v1，本次诊断将自动按 /v1 路径发起请求。")
        url = url + "/v1"

    return url, warnings


def validate_4k_size(size_str: str):
    """校验 4K 图像尺寸是否符合最长边 <= 3840 的硬限制。"""
    match = re.fullmatch(r"\s*(\d+)\s*[xX×]\s*(\d+)\s*", size_str or "")
    if not match:
        return {
            "ok": False,
            "size": size_str,
            "reason": "尺寸格式错误，应为 宽x高（例如 2160x3840 或 3840x2160）。",
            "guide": "https://tool.wanderai.shop/guides/size-3840-error.html",
        }

    width = int(match.group(1))
    height = int(match.group(2))
    longest = max(width, height)

    if width <= 0 or height <= 0:
        return {
            "ok": False,
            "size": f"{width}x{height}",
            "reason": "宽和高必须大于 0。",
            "guide": "https://tool.wanderai.shop/guides/size-3840-error.html",
        }

    if longest > MAX_4K_EDGE:
        if width > height:
            suggested = "3840x2160"
        elif height > width:
            suggested = "2160x3840"
        else:
            suggested = "3840x3840"
        return {
            "ok": False,
            "size": f"{width}x{height}",
            "width": width,
            "height": height,
            "longest_edge": longest,
            "reason": (
                f"最长边 {longest}px 超出 4K 渠道硬上限 {MAX_4K_EDGE}px，"
                f"直接请求会触发 HTTP 400 (size longest edge must be <= 3840)。"
            ),
            "suggested": suggested,
            "guide": "https://tool.wanderai.shop/guides/size-3840-error.html",
        }

    return {
        "ok": True,
        "size": f"{width}x{height}",
        "width": width,
        "height": height,
        "longest_edge": longest,
        "reason": f"合规（最长边 {longest}px <= {MAX_4K_EDGE}px）。",
    }


def diagnose_http_error(status_code: int, body_text: str):
    """根据 HTTP 状态码与响应体给出精准中文排障建议。"""
    lower_body = (body_text or "").lower()
    tips = []

    if "x-substation-group" in lower_body or "传入分组" in body_text:
        tips.append(
            "命中多分组 Key 限制：当前 Key 绑定了多个分组，客户端未携带 X-Substation-Group 请求头。"
        )
        tips.append(
            "推荐根治方案：在控制台新建「单分组 ssk_ 密钥」（只勾选 1 个目标分组），即可免 Header 原生兼容所有客户端。"
        )
        tips.append(
            "排障文档：https://tool.wanderai.shop/guides/x-substation-group-header.html"
        )
    elif status_code == 400 and ("3840" in lower_body or "size" in lower_body):
        tips.append("命中图像尺寸上限：请将尺寸调整为 3840x2160（横屏）或 2160x3840（竖屏）。")
        tips.append("排障文档：https://tool.wanderai.shop/guides/size-3840-error.html")
    elif status_code == 401:
        tips.append("鉴权失败（HTTP 401）：请检查 API Key 是否复制完整、是否含多余空格或已吊销。")
    elif status_code == 403 or "model_unavailable" in lower_body:
        tips.append("命中 HTTP 403 / model_unavailable，请按以下 3 步逐项排查：")
        tips.append("  1) 核对双币种钱包余额：Claude/OpenAI/4K 出图通常扣 USD 钱包，国产视频/文本渠道可能扣 CNY 钱包；")
        tips.append("  2) 核对 model 字段：请填标准模型名（如 claude-sonnet-4-5），不要填后台数字 ID 或 UUID；")
        tips.append("  3) 核对 API Key 是否已勾选目标分组权限。")
        tips.append(
            "排障文档：https://tool.wanderai.shop/guides/claude-code-403-model-unavailable.html"
        )
    elif status_code == 429:
        tips.append("命中并发或速率限制（HTTP 429）：请降低并发数，并引入指数退避重试（参考 smart_retry_client.py）。")
        tips.append("排障文档：https://tool.wanderai.shop/guides/openai-429-rate-limit-fix.html")
    elif status_code in (502, 503, 504):
        tips.append(
            f"上游网关波动或响应超时（HTTP {status_code}）：建议增加客户端 timeout（4K 出图建议 >= 180s）并启用指数退避重试。"
        )
        tips.append("排障文档：https://tool.wanderai.shop/guides/upstream-502-timeout.html")
    else:
        tips.append("请检查 Base URL、网络代理设置及响应体中的具体 error.message 字段。")
        tips.append("综合排障库：https://tool.wanderai.shop/guides/")

    return tips


def http_request_json(url: str, headers: dict, method: str = "GET", payload=None, timeout: int = 20, insecure: bool = False):
    """发起标准库 HTTP JSON 请求并返回状态码、耗时与响应文本。"""
    data_bytes = None
    req_headers = dict(headers)
    req_headers.setdefault("User-Agent", "wanderai-api-health-checker/1.0")
    if payload is not None:
        data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data_bytes, headers=req_headers, method=method)
    context = ssl._create_unverified_context() if insecure else ssl.create_default_context()

    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            return resp.status, elapsed_ms, raw, None
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        return e.code, elapsed_ms, raw, f"HTTPError {e.code}: {e.reason}"
    except urllib.error.URLError as e:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        return 0, elapsed_ms, "", f"网络错误（URLError）: {e.reason}"
    except Exception as e:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        return 0, elapsed_ms, "", f"未知异常: {e}"


def categorize_models(model_ids):
    """按常见生态将 /v1/models 返回的模型分组统计。"""
    buckets = {
        "Claude 系列": [],
        "OpenAI / Codex 系列": [],
        "Gemini 系列": [],
        "图像生成系列": [],
        "视频生成系列": [],
        "其他模型": [],
    }
    for mid in model_ids:
        low = mid.lower()
        if "claude" in low:
            buckets["Claude 系列"].append(mid)
        elif any(k in low for k in ("image", "flux", "mj", "midjourney", "dall", "ideogram", "recraft", "banana")):
            buckets["图像生成系列"].append(mid)
        elif any(k in low for k in ("seedance", "sora", "kling", "veo", "runway", "video", "vidu")):
            buckets["视频生成系列"].append(mid)
        elif any(k in low for k in ("gpt", "codex", "o1", "o3", "o4")):
            buckets["OpenAI / Codex 系列"].append(mid)
        elif "gemini" in low:
            buckets["Gemini 系列"].append(mid)
        else:
            buckets["其他模型"].append(mid)
    return {k: v for k, v in buckets.items() if v}


def run_diagnostics(args):
    report = {
        "base_url_input": args.base_url,
        "checks": {},
        "overall_ok": True,
    }

    base_url, url_warnings = normalize_base_url(args.base_url)
    report["base_url_normalized"] = base_url
    report["url_warnings"] = url_warnings

    # 1. 4K 尺寸合规校验（可离线执行）
    size_result = validate_4k_size(args.size)
    report["checks"]["image_4k_size"] = size_result
    if not size_result["ok"]:
        report["overall_ok"] = False

    if args.size_only:
        return report

    # 2. Key 基础检测
    api_key = (args.api_key or "").strip()
    if not api_key or "替换为" in api_key or api_key == "sk-xxx":
        report["checks"]["api_key"] = {
            "ok": False,
            "reason": "未提供有效 API Key。请通过 --api-key 或环境变量 AI_API_KEY / OPENAI_API_KEY 传入。",
        }
        report["overall_ok"] = False
        return report

    key_info = {
        "ok": True,
        "prefix": api_key[:6] + "***",
        "is_substation_key": api_key.startswith("ssk_"),
        "group_header_set": bool(args.group),
    }
    report["checks"]["api_key"] = key_info

    headers = {"Authorization": f"Bearer {api_key}"}
    if args.group:
        headers["X-Substation-Group"] = args.group

    # 3. /v1/models 连通性与多次测速
    models_url = f"{base_url}/models"
    latencies = []
    last_status = 0
    last_body = ""
    last_err = None
    model_ids = []

    runs = max(1, min(args.runs, 10))
    for _ in range(runs):
        status, elapsed_ms, body, err = http_request_json(
            models_url, headers=headers, method="GET", timeout=args.timeout, insecure=args.insecure
        )
        last_status = status
        last_body = body
        last_err = err
        if status == 200:
            latencies.append(elapsed_ms)
            try:
                parsed = json.loads(body)
                data_list = parsed.get("data", []) if isinstance(parsed, dict) else []
                model_ids = [m.get("id") for m in data_list if isinstance(m, dict) and m.get("id")]
            except json.JSONDecodeError:
                pass
        else:
            break

    if last_status == 200:
        single_group_status = (
            "已确认免 X-Substation-Group 请求头可用（单分组 Key 状态正常）"
            if not args.group
            else f"已通过 X-Substation-Group={args.group} 请求成功（建议改用单分组 Key 以兼容无自定义 Header 客户端）"
        )
        models_check = {
            "ok": len(model_ids) > 0,
            "http_status": 200,
            "runs": len(latencies),
            "latency_ms": {
                "min": round(min(latencies), 1),
                "avg": round(statistics.mean(latencies), 1),
                "max": round(max(latencies), 1),
            },
            "model_count": len(model_ids),
            "sample_models": model_ids[:12],
            "categories": {k: len(v) for k, v in categorize_models(model_ids).items()},
            "single_group_note": single_group_status,
        }
        if len(model_ids) == 0:
            models_check["tips"] = [
                "/v1/models 返回 200 但模型列表为空：请检查该 API Key 是否绑定了可用分组，或对应 USD/CNY 钱包是否有余额。",
                "排障文档：https://tool.wanderai.shop/guides/claude-code-403-model-unavailable.html",
            ]
            report["overall_ok"] = False
    else:
        models_check = {
            "ok": False,
            "http_status": last_status,
            "error": last_err,
            "response_excerpt": last_body[:300],
            "tips": diagnose_http_error(last_status, last_body),
        }
        report["overall_ok"] = False

    report["checks"]["models_endpoint"] = models_check

    # 4. 可选最小对话探针
    if args.check_chat and last_status == 200:
        chat_model = args.model or (model_ids[0] if model_ids else "claude-sonnet-4-5")
        chat_payload = {
            "model": chat_model,
            "messages": [{"role": "user", "content": "请只回复 OK"}],
            "max_tokens": 16,
            "temperature": 0,
        }
        c_status, c_ms, c_body, c_err = http_request_json(
            f"{base_url}/chat/completions",
            headers=headers,
            method="POST",
            payload=chat_payload,
            timeout=max(args.timeout, 45),
            insecure=args.insecure,
        )
        if c_status == 200:
            reply_preview = ""
            try:
                c_json = json.loads(c_body)
                reply_preview = c_json["choices"][0]["message"]["content"].strip()
            except Exception:
                reply_preview = c_body[:120]
            report["checks"]["chat_probe"] = {
                "ok": True,
                "model": chat_model,
                "http_status": 200,
                "latency_ms": c_ms,
                "reply_preview": reply_preview,
            }
        else:
            report["checks"]["chat_probe"] = {
                "ok": False,
                "model": chat_model,
                "http_status": c_status,
                "latency_ms": c_ms,
                "error": c_err,
                "response_excerpt": c_body[:300],
                "tips": diagnose_http_error(c_status, c_body),
            }
            report["overall_ok"] = False

    return report


def print_human_report(report: dict):
    print("=" * 68)
    print("Wander AI - AI API 全链路健康诊断报告")
    print("=" * 68)
    print(f"目标 Base URL : {report['base_url_normalized']}")
    for w in report.get("url_warnings", []):
        print(f"[提示] {w}")

    # 1. 4K 尺寸校验
    size_chk = report["checks"].get("image_4k_size", {})
    print("\n[1] 4K 出图尺寸合规校验")
    if size_chk.get("ok"):
        print(f"  [PASS] 尺寸 {size_chk['size']} -> {size_chk['reason']}")
    else:
        print(f"  [FAIL] 尺寸 {size_chk.get('size')} -> {size_chk.get('reason')}")
        if size_chk.get("suggested"):
            print(f"  [建议] 改为 {size_chk['suggested']}（常见合规尺寸：{RECOMMENDED_4K_SIZES}）")
        print(f"  [文档] {size_chk.get('guide')}")

    # 2. Key 状态
    key_chk = report["checks"].get("api_key")
    if key_chk is not None:
        print("\n[2] API Key 基础检查")
        if not key_chk.get("ok"):
            print(f"  [FAIL] {key_chk.get('reason')}")
        else:
            key_type = "单/分站 ssk_ 密钥" if key_chk.get("is_substation_key") else "通用密钥"
            print(f"  [PASS] Key 前缀: {key_chk['prefix']}（类型：{key_type}）")

    # 3. /v1/models 连通性与测速
    m_chk = report["checks"].get("models_endpoint")
    if m_chk is not None:
        print("\n[3] /v1/models 连通性、单分组状态与延迟测速")
        if m_chk.get("ok"):
            lat = m_chk["latency_ms"]
            print(f"  [PASS] HTTP 200 | 可用模型总数: {m_chk['model_count']}")
            print(f"  [测速] {m_chk['runs']} 次请求延迟 -> Min: {lat['min']}ms | Avg: {lat['avg']}ms | Max: {lat['max']}ms")
            print(f"  [分组] {m_chk['single_group_note']}")
            if m_chk.get("categories"):
                cat_str = "，".join(f"{k}: {v}" for k, v in m_chk["categories"].items())
                print(f"  [分布] {cat_str}")
            print(f"  [示例] {', '.join(m_chk.get('sample_models', []))}")
        else:
            print(f"  [FAIL] HTTP {m_chk.get('http_status')} | {m_chk.get('error') or '模型列表为空'}")
            if m_chk.get("response_excerpt"):
                print(f"  [返回] {m_chk['response_excerpt']}")
            for tip in m_chk.get("tips", []):
                print(f"  -> {tip}")

    # 4. Chat 探针
    c_chk = report["checks"].get("chat_probe")
    if c_chk is not None:
        print("\n[4] /v1/chat/completions 极简对话探针")
        if c_chk.get("ok"):
            print(f"  [PASS] 模型 {c_chk['model']} 响应正常 | 耗时 {c_chk['latency_ms']}ms | 回复: {c_chk['reply_preview']}")
        else:
            print(f"  [FAIL] 模型 {c_chk['model']} 失败 | HTTP {c_chk.get('http_status')} | 耗时 {c_chk['latency_ms']}ms")
            if c_chk.get("response_excerpt"):
                print(f"  [返回] {c_chk['response_excerpt']}")
            for tip in c_chk.get("tips", []):
                print(f"  -> {tip}")

    print("\n" + "-" * 68)
    print("在线交互式成本计算器与完整报错指南：https://tool.wanderai.shop")
    print("=" * 68)


def build_arg_parser():
    parser = argparse.ArgumentParser(
        description="零依赖 AI API 健康诊断脚本：检测 /v1/models、单分组 Key、延迟测速与 4K 尺寸合规性"
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("AI_BASE_URL") or os.getenv("OPENAI_BASE_URL") or DEFAULT_BASE_URL,
        help=f"API Base URL（默认读取 AI_BASE_URL / OPENAI_BASE_URL，回退 {DEFAULT_BASE_URL}）",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("AI_API_KEY") or os.getenv("OPENAI_API_KEY") or "",
        help="API Key（默认读取环境变量 AI_API_KEY 或 OPENAI_API_KEY）",
    )
    parser.add_argument(
        "--group",
        default=os.getenv("AI_SUBSTATION_GROUP", ""),
        help="可选：手动指定 X-Substation-Group 请求头（单分组 Key 无需填写）",
    )
    parser.add_argument(
        "--size",
        default="2160x3840",
        help="待校验的 4K 出图尺寸（默认 2160x3840，可测试 4096x2304 观察拦截提示）",
    )
    parser.add_argument(
        "--size-only",
        action="store_true",
        help="仅做离线 4K 尺寸合规校验，不发起网络请求",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=3,
        help="/v1/models 延迟测速次数（默认 3 次，最多 10 次）",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=20,
        help="单次网络请求超时时间（秒，默认 20）",
    )
    parser.add_argument(
        "--check-chat",
        action="store_true",
        help="额外执行一次极简 /v1/chat/completions 真实对话探针（消耗极少量 Token）",
    )
    parser.add_argument(
        "--model",
        default="",
        help="配合 --check-chat 使用的模型名（留空则自动取 /v1/models 返回的第一个模型）",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="跳过 TLS 证书校验（仅限本地代理调试排障）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以标准 JSON 格式输出诊断结果，方便接入自动化监控",
    )
    return parser


def main():
    parser = build_arg_parser()
    args = parser.parse_args()
    report = run_diagnostics(args)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human_report(report)

    sys.exit(0 if report.get("overall_ok") else 1)


if __name__ == "__main__":
    main()
