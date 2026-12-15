[CmdletBinding()]
param(
    [ValidatePattern('^([01]\d|2[0-3]):[0-5]\d$')]
    [string]$Time = '09:00',

    [switch]$Unregister,
    [switch]$RunNow
)

# 注册 Windows 计划任务 AIRETEST-epTokenRefresh：每天 $Time 调用
# scripts\refresh_ep_token.py，通过 getRefreshToken 接口刷新
# global_variables 里的 epToken 工作空间变量。
#
# 用法（当前用户即可，无需管理员）：
#   powershell -File scripts\register-ep-token-refresh.ps1              # 每天 09:00
#   powershell -File scripts\register-ep-token-refresh.ps1 -RunNow       # 立即执行一次
#   powershell -File scripts\register-ep-token-refresh.ps1 -Unregister   # 取消注册

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "local-runtime.ps1")

$projectRoot = Get-AiretestProjectRoot
$taskName = "AIRETEST-epTokenRefresh"

if ($Unregister) {
    & schtasks.exe /Delete /TN $taskName /F 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "已取消计划任务：$taskName"
    }
    else {
        Write-Host "计划任务不存在：$taskName"
    }
    return
}

$pythonPath = Resolve-AiretestPython
$scriptPath = Join-Path $projectRoot "scripts\refresh_ep_token.py"
if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) {
    throw "缺少脚本：$scriptPath"
}

if ($RunNow) {
    & $pythonPath $scriptPath
    exit $LASTEXITCODE
}

$taskCommand = '"' + $pythonPath + '" "' + $scriptPath + '"'
& schtasks.exe /Create /F /TN $taskName /SC DAILY /ST $Time /TR $taskCommand | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "schtasks.exe 注册计划任务失败，退出码 $LASTEXITCODE"
}

$info = Get-ScheduledTaskInfo -TaskName $taskName
Write-Host "已注册计划任务：$taskName，每天 $Time 执行"
Write-Host "下次执行：$($info.NextRunTime)"
Write-Host "立即执行：powershell -File scripts\register-ep-token-refresh.ps1 -RunNow"
Write-Host "取消注册：powershell -File scripts\register-ep-token-refresh.ps1 -Unregister"
