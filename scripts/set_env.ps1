# 安全设置 BiliKB 所需环境变量（用户级），不在终端回显、不写入仓库。
# 用法：powershell -ExecutionPolicy Bypass -File .\scripts\set_env.ps1
#      可选：-AlsoWeChat 同时设置 DSH-IM 主动投递的 bot/target 标识。

param(
    [switch]$AlsoWeChat
)

$ErrorActionPreference = "Stop"

function Read-SecretPlain([string]$Prompt) {
    $secure = Read-Host -Prompt $Prompt -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

Write-Host "BiliKB 环境变量设置（输入内容不会回显）" -ForegroundColor Cyan
Write-Host "请先在阿里云百炼控制台删除已暴露的旧 Key，并创建新 Key。" -ForegroundColor Yellow

$dashscopeKeyValue = Read-SecretPlain "新的 DASHSCOPE_API_KEY"
if ([string]::IsNullOrWhiteSpace($dashscopeKeyValue)) {
    Write-Error "API Key 为空，已取消。"
    exit 2
}
$workspaceValue = Read-SecretPlain "WORKSPACE_ID（业务空间 ID）"
if ([string]::IsNullOrWhiteSpace($workspaceValue)) {
    Write-Error "WORKSPACE_ID 为空，已取消。"
    exit 2
}

[Environment]::SetEnvironmentVariable("DASHSCOPE_API_KEY", $dashscopeKeyValue, "User")
[Environment]::SetEnvironmentVariable("WORKSPACE_ID", $workspaceValue, "User")
$dashscopeKeyValue = $null
$workspaceValue = $null
[GC]::Collect()

if ($AlsoWeChat) {
    $botId = Read-Host "DSH_IM_BOT_ID（例如 wx_...，可留空跳过）"
    $targetId = Read-Host "DSH_IM_TARGET_ID（DSH-IM 投递目标 ID，可留空跳过）"
    if (-not [string]::IsNullOrWhiteSpace($botId)) {
        [Environment]::SetEnvironmentVariable("DSH_IM_BOT_ID", $botId.Trim(), "User")
    }
    if (-not [string]::IsNullOrWhiteSpace($targetId)) {
        [Environment]::SetEnvironmentVariable("DSH_IM_TARGET_ID", $targetId.Trim(), "User")
    }
}

Write-Host "已写入当前用户的系统环境变量。" -ForegroundColor Green
Write-Host "请关闭并重新打开终端（以及重启 DSH / 编辑器）后再运行：python -m bilikb env-check" -ForegroundColor Green
Write-Host "注意：环境变量对本机用户进程可读，请勿共享屏幕或终端历史。" -ForegroundColor DarkYellow
