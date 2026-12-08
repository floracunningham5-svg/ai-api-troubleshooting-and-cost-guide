#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生产级 OpenAI / Anthropic 兼容客户端重试与超时兜底模板（零第三方依赖）
仓库：https://github.com/floracunningham5-svg/ai-api-troubleshooting-and-cost-guide
配套排障指南：https://tool.wanderai.shop/guides/python-openai-sdk-retry-template.html

核心特性：
1. 严格区分可重试状态码（408 / 429 / 500 / 502 / 503 / 504）与不可重试状态码（400 / 401 / 403 / 404）
2. 指数退避（Exponential Backoff）+ 随机抖动（Full/Equal Jitter）+ 尊重 Retry-After 响应头
3. 差异化超时策略：普通对话默认 60s，4K 图像生成/编辑强制默认 180s
4. 图像接口前置 4K 最长边 <= 3840 校验，避免发出去才吃 HTTP 400
5. 同时支持 OpenAI (/v1/chat/completions, /v1/images/*) 与 Anthropic (/v1/messages) 协议
"""

import argparse
import functools
import json
import mimetypes
import os
import random
import re
import socket
import sys
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

RETRYABLE_HTTP_STATUSES = (408, 429, 500, 502, 503, 504)
FATAL_HTTP_STATUSES = (400, 401, 403, 404, 422)
DEFAULT_CHAT_TIMEOUT = 60
IMAGE_4K_TIMEOUT = 180
MAX_4K_EDGE = 3840


@dataclass
class RetryConfig:
    """重试退避参数配置。"""

    max_retries: int = 3
    base_delay: float = 2.0
    backoff_factor: float = 2.5
    max_delay: float = 30.0
    jitter_ratio: float = 0.25
    retryable_statuses: Tuple[int, ...] = RETRYABLE_HTTP_STATUSES

    def compute_delay(self, attempt: int, retry_after: Optional[str] = None) -> float:
        """计算下一次重试等待秒数（attempt 从 1 开始）。"""
        if retry_after:
            try:
                parsed = float(retry_after.strip())
                if parsed > 0:
                    return min(parsed, self.max_delay)
            except ValueError:
                pass

        raw_delay = self.base_delay * (self.backoff_factor ** (attempt - 1))
        capped = min(raw_delay, self.max_delay)
        jitter = capped * self.jitter_ratio * random.uniform(-1.0, 1.0)
        return round(max(0.5, capped + jitter), 2)


class APIRequestError(RuntimeError):
    """封装带状态码、响应体与中文排障建议的请求异常。"""

    def __init__(self, status_code: int, message: str, response_body: str = "", hint: str = ""):
        self.status_code = status_code
        self.response_body = response_body
        self.hint = hint
        detail = f"[HTTP {status_code}] {message}"
        if hint:
            detail += f"\n排障建议：{hint}"
        super().__init__(detail)


def build_error_hint(status_code: int, body: str) -> str:
    """针对高频报错生成精准排障建议。"""
    low = (body or "").lower()
    if "x-substation-group" in low or "传入分组" in body:
        return (
            "当前 Key 为多分组密钥且未携带 X-Substation-Group。建议在控制台新建单分组 ssk_ 密钥，"
            "详见 https://tool.wanderai.shop/guides/x-substation-group-header.html"
        )
    if status_code == 400 and ("3840" in low or "size" in low):
        return (
            "4K 出图最长边不能超过 3840（推荐 3840x2160 或 2160x3840），"
            "详见 https://tool.wanderai.shop/guides/size-3840-error.html"
        )
    if status_code == 400 and "anthropic-version" in low:
        return (
            "Anthropic 协议请求缺少 anthropic-version 请求头（例如 2023-06-01），"
            "详见 https://tool.wanderai.shop/guides/anthropic-version-header-error.html"
        )
    if status_code == 403 or "model_unavailable" in low:
        return (
            "模型不可用：请检查 USD/CNY 双钱包余额、标准模型字符串及分组权限，"
            "详见 https://tool.wanderai.shop/guides/claude-code-403-model-unavailable.html"
        )
    if status_code == 429:
        return (
            "触发频率/并发限制，已耗尽重试次数。请降低并发或错峰调用，"
            "详见 https://tool.wanderai.shop/guides/openai-429-rate-limit-fix.html"
        )
    if status_code in (502, 503, 504):
        return (
            "上游网关短暂波动或 4K 渲染超时。请确认图像超时 >= 180s，"
            "详见 https://tool.wanderai.shop/guides/upstream-502-timeout.html"
        )
    return "更多排障手册见 https://tool.wanderai.shop/guides/"


def validate_4k_size_or_raise(size: str) -> str:
    """前置校验 4K 图像尺寸，避免无效请求浪费配额。"""
    m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", size or "")
    if not m:
        raise ValueError(f"非法尺寸参数 '{size}'，请使用 宽x高 格式（如 2160x3840 或 3840x2160）。")
    w, h = int(m.group(1)), int(m.group(2))
    if max(w, h) > MAX_4K_EDGE:
        suggested = "3840x2160" if w >= h else "2160x3840"
        raise ValueError(
            f"尺寸 {w}x{h} 最长边超出 {MAX_4K_EDGE}px 硬限制！请改为 {suggested}。"
        )
    return f"{w}x{h}"


def encode_multipart_formdata(fields: Dict[str, str], files: Dict[str, str]) -> Tuple[bytes, str]:
    """零依赖构造 multipart/form-data 请求体（用于 /v1/images/edits 参考图锁定）。"""
    boundary = f"----WanderAIBoundary{uuid.uuid4().hex}"
    chunks = []

    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        chunks.append(str(value).encode("utf-8"))
        chunks.append(b"\r\n")

    for field_name, file_path in files.items():
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"找不到参考图文件：{file_path}")
        filename = os.path.basename(file_path)
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        with open(file_path, "rb") as f:
            file_bytes = f.read()
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode("utf-8")
        )
        chunks.append(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
        chunks.append(file_bytes)
        chunks.append(b"\r\n")

    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def with_retry(config: Optional[RetryConfig] = None):
    """
    通用重试装饰器：可直接包裹官方 openai / anthropic Python SDK 调用函数。
    仅在捕获状态码属于 408/429/500/502/503/504 或网络超时时执行指数退避重试。
    """
    cfg = config or RetryConfig()

    def decorator(func: Callable):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(1, cfg.max_retries + 2):
                try:
                    return func(*args, **kwargs)
                except Exception as exc:
                    status = getattr(exc, "status_code", None)
                    is_timeout = isinstance(exc, (TimeoutError, socket.timeout))
                    can_retry = is_timeout or (status in cfg.retryable_statuses)
                    if (not can_retry) or attempt > cfg.max_retries:
                        raise
                    delay = cfg.compute_delay(attempt)
                    print(
                        f"[Retry {attempt}/{cfg.max_retries}] 捕获临时异常 ({type(exc).__name__}, status={status})，"
                        f"{delay}s 后重试...",
                        file=sys.stderr,
                    )
                    time.sleep(delay)

        return wrapper

    return decorator


class SmartAIClient:
    """
    OpenAI / Anthropic 双协议容错客户端：
    - 默认支持单分组 ssk_ 密钥（无需额外 Header）
    - 支持可选 X-Substation-Group
    - 内置 429/502/503/504 指数退避重试与 180s 4K 图像超时兜底
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        substation_group: Optional[str] = None,
        retry_config: Optional[RetryConfig] = None,
        chat_timeout: int = DEFAULT_CHAT_TIMEOUT,
        image_timeout: int = IMAGE_4K_TIMEOUT,
        anthropic_version: str = "2023-06-01",
    ):
        self.api_key = (api_key or os.getenv("AI_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
        raw_base = (base_url or os.getenv("AI_BASE_URL") or "https://wanderai.ccodes.dev/v1").strip().rstrip("/")
        self.base_url = raw_base if raw_base.endswith("/v1") else f"{raw_base}/v1"
        self.substation_group = (substation_group or os.getenv("AI_SUBSTATION_GROUP") or "").strip()
        self.retry_config = retry_config or RetryConfig()
        self.chat_timeout = chat_timeout
        self.image_timeout = image_timeout
        self.anthropic_version = anthropic_version

    def _base_headers(self, protocol: str = "openai") -> Dict[str, str]:
        if not self.api_key:
            raise ValueError("未设置 API Key，请传入 api_key 或配置环境变量 AI_API_KEY。")
        headers = {"User-Agent": "wanderai-smart-retry-client/1.0"}
        if protocol == "anthropic":
            headers["x-api-key"] = self.api_key
            headers["anthropic-version"] = self.anthropic_version
        else:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.substation_group:
            headers["X-Substation-Group"] = self.substation_group
        return headers

    def _request_with_retry(
        self,
        url: str,
        method: str,
        headers: Dict[str, str],
        body_bytes: Optional[bytes],
        timeout: int,
    ) -> Dict[str, Any]:
        cfg = self.retry_config
        for attempt in range(1, cfg.max_retries + 2):
            req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="replace")
                status = e.code
                if status in FATAL_HTTP_STATUSES or status not in cfg.retryable_statuses:
                    raise APIRequestError(
                        status_code=status,
                        message=f"不可重试错误: {e.reason}",
                        response_body=err_body,
                        hint=build_error_hint(status, err_body),
                    ) from e

                if attempt > cfg.max_retries:
                    raise APIRequestError(
                        status_code=status,
                        message=f"重试 {cfg.max_retries} 次后仍失败: {e.reason}",
                        response_body=err_body,
                        hint=build_error_hint(status, err_body),
                    ) from e

                retry_after = e.headers.get("Retry-After") if e.headers else None
                delay = cfg.compute_delay(attempt, retry_after=retry_after)
                print(
                    f"[Retry {attempt}/{cfg.max_retries}] HTTP {status}，等待 {delay}s 后自动重试...",
                    file=sys.stderr,
                )
                time.sleep(delay)
            except (urllib.error.URLError, TimeoutError, socket.timeout) as e:
                if attempt > cfg.max_retries:
                    raise APIRequestError(
                        status_code=0,
                        message=f"网络连接或超时异常（已重试 {cfg.max_retries} 次）: {e}",
                        hint=f"当前超时配置为 {timeout}s；若是 4K 图像接口请确保 timeout >= 180s。",
                    ) from e
                delay = cfg.compute_delay(attempt)
                print(
                    f"[Retry {attempt}/{cfg.max_retries}] 网络抖动/超时 ({e})，等待 {delay}s 后重试...",
                    file=sys.stderr,
                )
                time.sleep(delay)

        raise RuntimeError("重试状态机异常退出")

    def chat_completions(
        self,
        model: str,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """调用 OpenAI 兼容 /v1/chat/completions 接口。"""
        headers = self._base_headers("openai")
        headers["Content-Type"] = "application/json"
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        return self._request_with_retry(
            url=f"{self.base_url}/chat/completions",
            method="POST",
            headers=headers,
            body_bytes=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            timeout=timeout or self.chat_timeout,
        )

    def anthropic_messages(
        self,
        model: str,
        messages: list,
        max_tokens: int = 2048,
        system: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """调用 Anthropic 原生协议 /v1/messages 接口（自动附带 anthropic-version）。"""
        headers = self._base_headers("anthropic")
        headers["Content-Type"] = "application/json"
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if system:
            payload["system"] = system
        return self._request_with_retry(
            url=f"{self.base_url}/messages",
            method="POST",
            headers=headers,
            body_bytes=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            timeout=timeout or self.chat_timeout,
        )

    def generate_image_4k(
        self,
        prompt: str,
        model: str = "gpt-image-1",
        size: str = "3840x2160",
        n: int = 1,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """调用 /v1/images/generations（强制前置校验 <= 3840 且默认 180s 超时）。"""
        safe_size = validate_4k_size_or_raise(size)
        headers = self._base_headers("openai")
        headers["Content-Type"] = "application/json"
        payload = {
            "model": model,
            "prompt": prompt,
            "size": safe_size,
            "n": n,
        }
        return self._request_with_retry(
            url=f"{self.base_url}/images/generations",
            method="POST",
            headers=headers,
            body_bytes=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            timeout=timeout or self.image_timeout,
        )

    def edit_image_4k(
        self,
        image_path: str,
        prompt: str,
        model: str = "gpt-image-1",
        size: str = "2160x3840",
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """调用 /v1/images/edits（带角色三视图参考图锁定，默认 2160x3840 + 180s 超时）。"""
        safe_size = validate_4k_size_or_raise(size)
        body_bytes, content_type = encode_multipart_formdata(
            fields={"model": model, "prompt": prompt, "size": safe_size},
            files={"image": image_path},
        )
        headers = self._base_headers("openai")
        headers["Content-Type"] = content_type
        return self._request_with_retry(
            url=f"{self.base_url}/images/edits",
            method="POST",
            headers=headers,
            body_bytes=body_bytes,
            timeout=timeout or self.image_timeout,
        )


def run_offline_selftest():
    """离线自检：验证退避算法、Retry-After 解析与 4K 尺寸拦截逻辑。"""
    cfg = RetryConfig(max_retries=3, base_delay=2.0, backoff_factor=2.5, jitter_ratio=0.0)
    assert cfg.compute_delay(1) == 2.0
    assert cfg.compute_delay(2) == 5.0
    assert cfg.compute_delay(3) == 12.5
    assert cfg.compute_delay(1, retry_after="7") == 7.0

    assert validate_4k_size_or_raise("2160x3840") == "2160x3840"
    assert validate_4k_size_or_raise("3840x2160") == "3840x2160"

    blocked = False
    try:
        validate_4k_size_or_raise("4096x2304")
    except ValueError:
        blocked = True
    assert blocked, "预期拦截 4096x2304 失败"

    print("[SELFTEST PASS] 指数退避、Retry-After 尊重与 4K 最长边 <= 3840 前置校验全部通过。")


def main():
    parser = argparse.ArgumentParser(description="生产级 OpenAI/Anthropic 重试与 4K 超时兜底模板")
    parser.add_argument("--selftest", action="store_true", help="执行离线逻辑自检（无需 API Key）")
    parser.add_argument("--prompt", default="", help="快速发送一条测试对话（需设置 AI_API_KEY）")
    parser.add_argument("--model", default="claude-sonnet-4-5", help="测试对话模型名")
    parser.add_argument("--protocol", choices=["openai", "anthropic"], default="openai", help="调用协议")
    args = parser.parse_args()

    if args.selftest or not args.prompt:
        run_offline_selftest()
        if not args.prompt:
            print("提示：可传 --prompt \"你好\" 发起真实对话测试，或在业务代码中 import SmartAIClient。")
        return

    client = SmartAIClient()
    if args.protocol == "anthropic":
        res = client.anthropic_messages(
            model=args.model,
            messages=[{"role": "user", "content": args.prompt}],
        )
    else:
        res = client.chat_completions(
            model=args.model,
            messages=[{"role": "user", "content": args.prompt}],
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
