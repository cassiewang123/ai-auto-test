[CmdletBinding()]
param(
    [switch]$Unregister,

    [ValidateRange(1024, 65535)]
    [int]$BackendPort = 8001,

    # 是否开机自动启动。默认关闭：开机就要占用两个进程，多数人只在需要时启动。
    [switch]$AtLogon,

    [switch]$SkipFrontend
)

# 把 AIRETEST 前后端注册为 Windows 计划任务，彻底解决「服务自己消失」。
#
# 为什么需要：
#   scripts\start-detached.ps1 用 DETACHED_PROCESS 让子进程脱离控制台，能扛住
#   终端关闭；但整个宿主进程树被回收时（会话重建、代理重启等），服务仍会
#   一起消失，表现为「昨天还能用，今天打开就 502」。计划任务由 Windows
#   任务计划程序托管，与任何终端、代理会话都无关。
#
# 用法（需要管理员权限）：
#   # 注册并立即启动
#   powershell -File scripts\register-autostart.ps1
#
#   # 注册并设为登录时自动启动
#   powershell -File scripts\register-autostart.ps1 -AtLogon
#
#   # 只启动前端/只启动后端
#   powershell -File scripts\register-autostart.ps1 -SkipFrontend
#
#   # 取消注册（不会停止正在运行的进程）
#   powershell -File scripts\register-autostart.ps1 -Unregister

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "local-runtime.ps1")

$projectRoot = Get-AiretestProjectRoot
$runtimeDir = Join-Path $projectRoot ".runtime"
$logDir = Join-Path $runtimeDir "logs"
New-Item -ItemType Directory -Path $logDir -Force | Out-Null

$BackendTask = "AIRETEST-Backend"
$FrontendTask = "AIRETEST-Frontend"

function Test-Admin {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator
    )
}

function Remove-TaskIfExists {
    param([Parameter(Mandatory = $true)][string]$Name)
    $existing = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if ($null -ne $existing) {
        Unregister-ScheduledTask -TaskName $Name -Confirm:$false
        Write-Host "已取消计划任务：$Name"
    }
}

if ($Unregister) {
    Remove-TaskIfExists -Name $BackendTask
    Remove-TaskIfExists -Name $FrontendTask
    Write-Host ""
    Write-Host "计划任务已移除。正在运行的服务进程不受影响，" `
        "需要停止请执行 scripts\stop-detached.ps1"
    return
}

if (-not (Test-Admin)) {
    Write-Host "[错误] 注册计划任务需要管理员权限。" -ForegroundColor Red
    Write-Host "请右键 PowerShell 选择「以管理员身份运行」，再执行：" `
        -ForegroundColor Yellow
    Write-Host "  powershell -File scripts\register-autostart.ps1" -ForegroundColor Yellow
    exit 1
}

# ---------------- 解析运行环境 ----------------
$pythonPath = Resolve-AiretestPython
$pythonwPath = Join-Path (Split-Path -Parent $pythonPath) "pythonw.exe"
if (-not (Test-Path -LiteralPath $pythonwPath -PathType Leaf)) {
    # pythonw 不存在时退回 python，只是会带一个控制台窗口
    $pythonwPath = $pythonPath
}

$spawnScript = Join-Path $PSScriptRoot "_spawn_detached.py"
if (-not (Test-Path -LiteralPath $spawnScript -PathType Leaf)) {
    throw "缺少启动器：$spawnScript"
}

$nodePath = $null
if (-not $SkipFrontend) {
    $nodePath = Resolve-AiretestNode -PythonPath $pythonPath
    $viteEntry = Join-Path $projectRoot "frontend\node_modules\vite\bin\vite.js"
    if (-not (Test-Path -LiteralPath $viteEntry -PathType Leaf)) {
        throw "未找到前端依赖：$viteEntry，请先在 frontend 目录执行 npm ci"
    }
}

# ---------------- 任务动作 ----------------
# 计划任务的动作不能直接带复杂的引号与参数，因此统一通过
# _spawn_detached.py 转发：它负责设置工作目录、重定向日志、脱离控制台。
function New-DetachedAction {
    param(
        [Parameter(Mandatory = $true)][string]$WorkDir,
        [Parameter(Mandatory = $true)][string[]]$Command,
        [Parameter(Mandatory = $true)][string]$LogPrefix
    )
    $stdoutLog = Join-Path $logDir "$LogPrefix.out.log"
    $stderrLog = Join-Path $logDir "$LogPrefix.err.log"
    $arguments = @(
        "`"$spawnScript`"",
        "`"$WorkDir`"",
        "`"$stdoutLog`"",
        "`"$stderrLog`"",
        "--"
    ) + ($Command | ForEach-Object { "`"$_`"" })
    $argumentLine = $arguments -join " "
    return New-ScheduledTaskAction `
        -Execute "`"$pythonwPath`"" `
        -Argument $argumentLine `
        -WorkingDirectory $projectRoot
}

$backendAction = New-DetachedAction -WorkDir $projectRoot -LogPrefix "backend" -Command @(
    $pythonwPath, "-c",
    "import os, runpy; os.environ['AIRETEST_BACKEND_PORT']='$BackendPort'; runpy.run_path(r'backend\run_server.py', run_name='__main__')"
)

Write-Host "正在注册计划任务…"
Remove-TaskIfExists -Name $BackendTask
$trigger = if ($AtLogon) {
    New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
}
else {
    # 不使用触发器时用「仅手动」：任务存在但只在被 Run 时执行
    New-ScheduledTaskTrigger -Once -At (Get-Date).AddYears(10)
}
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $BackendTask `
    -Action $backendAction `
    -Trigger $trigger `
    -Settings $settings `
    -Description "AIRETEST 后端服务（独立于终端运行）" `
    -Force | Out-Null
Write-Host "  已注册：$BackendTask"

if (-not $SkipFrontend) {
    $frontendDir = Join-Path $projectRoot "frontend"
    $frontendAction = New-DetachedAction -WorkDir $frontendDir -LogPrefix "frontend" -Command @(
        $nodePath,
        (Join-Path $frontendDir "node_modules\vite\bin\vite.js"),
        "--host", "127.0.0.1",
        "--port", "5173",
        "--strictPort"
    )
    Remove-TaskIfExists -Name $FrontendTask
    Register-ScheduledTask `
        -TaskName $FrontendTask `
        -Action $frontendAction `
        -Trigger $trigger `
        -Settings $settings `
        -Description "AIRETEST 前端开发服务（独立于终端运行）" `
        -Force | Out-Null
    Write-Host "  已注册：$FrontendTask"
}

# ---------------- 立即启动并验证 ----------------
# 注册后先停掉可能存在的旧进程，避免端口冲突导致新任务启动失败
Write-Host ""
Write-Host "正在停止旧进程…"
& (Join-Path $PSScriptRoot "stop-detached.ps1") | Out-Null

Write-Host "正在启动服务…"
Start-ScheduledTask -TaskName $BackendTask
if (-not $SkipFrontend) {
    Start-ScheduledTask -TaskName $FrontendTask
}

$ready = Wait-AiretestHttp `
    -Uri "http://127.0.0.1:$BackendPort/health/ready" `
    -TimeoutSeconds 120
if (-not $ready) {
    $tail = if (Test-Path -LiteralPath (Join-Path $logDir "backend.err.log")) {
        (Get-Content -LiteralPath (Join-Path $logDir "backend.err.log") `
            -Tail 15 -ErrorAction SilentlyContinue) -join [Environment]::NewLine
    }
    else { "" }
    Write-Host ""
    Write-Host "[错误] 后端未在 120 秒内就绪。" -ForegroundColor Red
    Write-Host $tail
    exit 1
}

Write-Host ""
Write-Host "AIRETEST 已由计划任务托管，关闭终端不影响运行：" -ForegroundColor Green
Write-Host "  前端：http://localhost:5173"
Write-Host "  后端：http://localhost:$BackendPort"
if ($AtLogon) {
    Write-Host "  已设置为登录时自动启动"
}
else {
    Write-Host "  未设置自动启动；需要时执行："
    Write-Host "    Start-ScheduledTask -TaskName $BackendTask"
    if (-not $SkipFrontend) {
        Write-Host "    Start-ScheduledTask -TaskName $FrontendTask"
    }
}
Write-Host ""
Write-Host "停止服务：powershell -File scripts\stop-detached.ps1"
Write-Host "取消托管：powershell -File scripts\register-autostart.ps1 -Unregister"
