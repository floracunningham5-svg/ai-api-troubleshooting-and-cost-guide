<#
.SYNOPSIS
    4K AI 漫剧参考图锁定一键调用脚本（Windows PowerShell 5.1 原生兼容版）

.DESCRIPTION
    通过标准 POST /v1/images/edits（multipart/form-data）上传角色三视图参考图，
    严格锁定角色一致性并生成 4K 分镜图（默认 2160x3840 竖屏 9:16，强制前置校验最长边 <= 3840，
    并将超时设为 180 秒，避免 4K 渲染到第 60 秒时被默认超时掐断）。
    兼容 Windows PowerShell 5.1（使用 .NET System.Net.Http.HttpClient，无任何外部依赖）。

.EXAMPLE
    $env:AI_API_KEY = "ssk_你的图像单分组密钥"
    .\comic_4k_edits.ps1 -ImagePath ".\character_sheet_4k.png" -Prompt "严格保持参考图主角发型、面部与服装一致，生成竖屏四格日系漫剧分镜，高清线条与统一光影"

.NOTES
    配套排障指南：https://tool.wanderai.shop/guides/ai-comic-4k-character-drift.html
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, HelpMessage = "角色三视图/参考图路径（PNG/JPG/WEBP）")]
    [string]$ImagePath,

    [Parameter(Mandatory = $true, HelpMessage = "4K 漫剧分镜提示词")]
    [string]$Prompt,

    [Parameter(Mandatory = $false)]
    [string]$Size = "2160x3840",

    [Parameter(Mandatory = $false)]
    [string]$Model = "gpt-image-1",

    [Parameter(Mandatory = $false)]
    [string]$OutputPath = "",

    [Parameter(Mandatory = $false)]
    [string]$BaseUrl = "",

    [Parameter(Mandatory = $false)]
    [string]$ApiKey = "",

    [Parameter(Mandatory = $false)]
    [string]$SubstationGroup = "",

    [Parameter(Mandatory = $false)]
    [int]$TimeoutSec = 180,

    [Parameter(Mandatory = $false)]
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Windows PowerShell 5.1 强制启用 TLS 1.2，避免 HTTPS 握手失败
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# 1. 读取默认环境变量
if ([string]::IsNullOrWhiteSpace($BaseUrl)) {
    if (-not [string]::IsNullOrWhiteSpace($env:AI_BASE_URL)) {
        $BaseUrl = $env:AI_BASE_URL
    } else {
        $BaseUrl = "https://wanderai.ccodes.dev/v1"
    }
}

if ([string]::IsNullOrWhiteSpace($ApiKey)) {
    if (-not [string]::IsNullOrWhiteSpace($env:AI_API_KEY)) {
        $ApiKey = $env:AI_API_KEY
    } elseif (-not [string]::IsNullOrWhiteSpace($env:OPENAI_API_KEY)) {
        $ApiKey = $env:OPENAI_API_KEY
    }
}

if ([string]::IsNullOrWhiteSpace($SubstationGroup) -and -not [string]::IsNullOrWhiteSpace($env:AI_SUBSTATION_GROUP)) {
    $SubstationGroup = $env:AI_SUBSTATION_GROUP
}

if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $ts = Get-Date -Format "yyyyMMdd_HHmmss"
    $OutputPath = Join-Path (Get-Location).Path ("comic_4k_output_{0}.png" -f $ts)
}

# 2. 校验参考图文件是否存在
if (-not (Test-Path -LiteralPath $ImagePath -PathType Leaf)) {
    Write-Error ("找不到参考图文件：{0}" -f $ImagePath)
    exit 1
}
$resolvedImage = (Resolve-Path -LiteralPath $ImagePath).Path

# 3. 前置校验 4K 尺寸（最长边 <= 3840）
if ($Size -notmatch '^\s*(\d+)\s*[xX]\s*(\d+)\s*$') {
    Write-Error ("尺寸格式不合法：{0}（应为 2160x3840 或 3840x2160）" -f $Size)
    exit 1
}
$width = [int]$Matches[1]
$height = [int]$Matches[2]
$longest = [Math]::Max($width, $height)
if ($longest -gt 3840) {
    $suggested = if ($width -ge $height) { "3840x2160" } else { "2160x3840" }
    Write-Host ("[拦截] 尺寸 {0} 最长边 {1}px 超出 3840px 硬上限！" -f $Size, $longest) -ForegroundColor Red
    Write-Host ("建议改为：{0}。详见：https://tool.wanderai.shop/guides/size-3840-error.html" -f $suggested) -ForegroundColor Yellow
    exit 1
}
$normalizedSize = "{0}x{1}" -f $width, $height

# 4. 标准化 BaseUrl
$cleanBase = $BaseUrl.Trim().TrimEnd("/")
if (-not $cleanBase.EndsWith("/v1")) {
    $cleanBase = $cleanBase + "/v1"
}
$endpoint = $cleanBase + "/images/edits"

if ($DryRun) {
    Write-Host "[DRY-RUN] 参数校验通过，未发起真实网络请求：" -ForegroundColor Cyan
    Write-Host ("  Endpoint : {0}" -f $endpoint)
    Write-Host ("  Model    : {0}" -f $Model)
    Write-Host ("  Size     : {0}（最长边 {1}px <= 3840px）" -f $normalizedSize, $longest)
    Write-Host ("  Timeout  : {0}s" -f $TimeoutSec)
    Write-Host ("  Image    : {0}" -f $resolvedImage)
    Write-Host ("  Output   : {0}" -f $OutputPath)
    exit 0
}

if ([string]::IsNullOrWhiteSpace($ApiKey)) {
    Write-Error '未设置 API Key。请先执行 $env:AI_API_KEY="ssk_你的单分组密钥" 或通过 -ApiKey 传入。'
    exit 1
}

# 5. 使用 .NET HttpClient 构造原生 multipart/form-data 请求（100% 兼容 PowerShell 5.1）
Add-Type -AssemblyName System.Net.Http

$httpClient = New-Object System.Net.Http.HttpClient
$httpClient.Timeout = [TimeSpan]::FromSeconds($TimeoutSec)
$httpClient.DefaultRequestHeaders.Authorization = New-Object System.Net.Http.Headers.AuthenticationHeaderValue("Bearer", $ApiKey.Trim())
$httpClient.DefaultRequestHeaders.TryAddWithoutValidation("User-Agent", "wanderai-comic-4k-ps51/1.0") | Out-Null

if (-not [string]::IsNullOrWhiteSpace($SubstationGroup)) {
    $httpClient.DefaultRequestHeaders.TryAddWithoutValidation("X-Substation-Group", $SubstationGroup.Trim()) | Out-Null
}

$multipart = New-Object System.Net.Http.MultipartFormDataContent
try {
    $modelContent = New-Object System.Net.Http.StringContent($Model, [System.Text.Encoding]::UTF8)
    $sizeContent = New-Object System.Net.Http.StringContent($normalizedSize, [System.Text.Encoding]::UTF8)
    $promptContent = New-Object System.Net.Http.StringContent($Prompt, [System.Text.Encoding]::UTF8)

    $multipart.Add($modelContent, "model")
    $multipart.Add($sizeContent, "size")
    $multipart.Add($promptContent, "prompt")

    $fileBytes = [System.IO.File]::ReadAllBytes($resolvedImage)
    $fileContent = New-Object System.Net.Http.ByteArrayContent(, $fileBytes)

    $ext = [System.IO.Path]::GetExtension($resolvedImage).ToLowerInvariant()
    $mimeType = "application/octet-stream"
    if ($ext -eq ".png") { $mimeType = "image/png" }
    elseif ($ext -eq ".jpg" -or $ext -eq ".jpeg") { $mimeType = "image/jpeg" }
    elseif ($ext -eq ".webp") { $mimeType = "image/webp" }
    $fileContent.Headers.ContentType = [System.Net.Http.Headers.MediaTypeHeaderValue]::Parse($mimeType)

    $fileName = [System.IO.Path]::GetFileName($resolvedImage)
    $multipart.Add($fileContent, "image", $fileName)

    Write-Host ("[开始] 正在请求 {0}（尺寸 {1}，超时上限 {2}s，预计耗时 45~75 秒）..." -f $endpoint, $normalizedSize, $TimeoutSec) -ForegroundColor Cyan
    $sw = [System.Diagnostics.Stopwatch]::StartNew()

    $response = $httpClient.PostAsync($endpoint, $multipart).GetAwaiter().GetResult()
    $respBody = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
    $sw.Stop()
    $elapsedSec = [Math]::Round($sw.Elapsed.TotalSeconds, 1)

    if (-not $response.IsSuccessStatusCode) {
        $code = [int]$response.StatusCode
        Write-Host ("[失败] HTTP {0}（耗时 {1}s）" -f $code, $elapsedSec) -ForegroundColor Red
        $excerpt = if ($respBody.Length -gt 600) { $respBody.Substring(0, 600) } else { $respBody }
        Write-Host $excerpt -ForegroundColor DarkYellow
        Write-Host "排查建议：" -ForegroundColor Yellow
        Write-Host "  1) 400 X-Substation-Group：请使用单分组 ssk_ 密钥（https://tool.wanderai.shop/guides/x-substation-group-header.html）"
        Write-Host "  2) 400 size 报错：确保最长边 <= 3840（https://tool.wanderai.shop/guides/size-3840-error.html）"
        Write-Host "  3) 403 model_unavailable：检查 USD 钱包余额与分组权限（https://tool.wanderai.shop/guides/claude-code-403-model-unavailable.html）"
        Write-Host "  4) 502/504 超时：确认 -TimeoutSec >= 180 并重试（https://tool.wanderai.shop/guides/upstream-502-timeout.html）"
        exit 1
    }

    $jsonObj = $respBody | ConvertFrom-Json
    if ($null -eq $jsonObj.data -or $jsonObj.data.Count -eq 0) {
        Write-Error "接口返回成功，但 data 数组为空。"
        exit 1
    }

    $firstItem = $jsonObj.data[0]
    $parentDir = Split-Path -Path $OutputPath -Parent
    if (-not [string]::IsNullOrWhiteSpace($parentDir) -and -not (Test-Path -LiteralPath $parentDir)) {
        New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
    }

    if ($null -ne $firstItem.PSObject.Properties["b64_json"] -and -not [string]::IsNullOrWhiteSpace($firstItem.b64_json)) {
        $imgBytes = [Convert]::FromBase64String($firstItem.b64_json)
        [System.IO.File]::WriteAllBytes($OutputPath, $imgBytes)
        Write-Host ("[成功] 已从 b64_json 解码保存 4K 漫剧分镜：{0}（耗时 {1}s）" -f $OutputPath, $elapsedSec) -ForegroundColor Green
    } elseif ($null -ne $firstItem.PSObject.Properties["url"] -and -not [string]::IsNullOrWhiteSpace($firstItem.url)) {
        Invoke-WebRequest -Uri $firstItem.url -OutFile $OutputPath -UseBasicParsing
        Write-Host ("[成功] 已从返回链接下载保存 4K 漫剧分镜：{0}（耗时 {1}s）" -f $OutputPath, $elapsedSec) -ForegroundColor Green
    } else {
        Write-Error "响应 data[0] 既不包含 b64_json 也不包含 url 字段。"
        exit 1
    }
} finally {
    $multipart.Dispose()
    $httpClient.Dispose()
}
