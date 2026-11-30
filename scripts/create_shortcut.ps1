# 在桌面创建 BiliKB 快捷方式（不弹控制台）。
# 用法：powershell -ExecutionPolicy Bypass -File .\scripts\create_shortcut.ps1
# 可选：-Name "哔知库" -Desktop "C:\Users\...\Desktop"

param(
    [string]$Name = "哔知库",
    [string]$Desktop = ""
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Pythonw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$RunUi = Join-Path $Root "run_ui.py"
$Icon = Join-Path $env:SystemRoot "System32\SHELL32.dll"
$IconIndex = 80

if (-not (Test-Path $Pythonw)) {
    throw "未找到 $Pythonw，请先在项目目录创建 .venv 并安装依赖。"
}
if (-not (Test-Path $RunUi)) {
    throw "未找到 $RunUi。"
}
if (-not (Test-Path $Icon)) {
    throw "未找到系统图标文件 $Icon。"
}
if ([string]::IsNullOrWhiteSpace($Desktop)) {
    $Desktop = [Environment]::GetFolderPath("Desktop")
}
if (-not (Test-Path $Desktop)) {
    throw "桌面目录不存在：$Desktop"
}

$ShortcutPath = Join-Path $Desktop "$Name.lnk"
$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $Pythonw
$Shortcut.Arguments = '"' + $RunUi + '"'
$Shortcut.WorkingDirectory = $Root
$Shortcut.IconLocation = "$Icon,$IconIndex"
$Shortcut.Description = "BiliKB 哔知库 - 个人课程知识库"
$Shortcut.WindowStyle = 1
$Shortcut.Save()

# 刷新图标缓存（失败不影响快捷方式）
try {
    & "$env:SystemRoot\System32\ie4uinit.exe" -show | Out-Null
} catch {
}

Write-Host "已创建桌面快捷方式：$ShortcutPath"
Write-Host "目标：$Pythonw"
Write-Host "参数：$RunUi"
Write-Host "图标：$Icon,$IconIndex"
