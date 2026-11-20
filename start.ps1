#Requires -Version 5.1
<#
.SYNOPSIS
    智服台一键启动：清掉占用端口 → 拉起 MCP / 后端 / 前端 → 健康检查。

.DESCRIPTION
    默认行为是「重启」：先结束占用 8000 / 8765 / 5173 的进程，再按顺序启动三件套。

    只杀 python / pythonw / node 这三类进程。端口要是被别的程序占着（MySQL、别的项目、
    别的 IDE），脚本会报出名字并退出——"这端口我能杀吗"这种判断不该由脚本替你做。
    改动 tools.py 后只重启后端没用：8765 上的 MCP 服务是独立进程，必须一起重启，
    所以这里把三者绑成一个动作。

.PARAMETER Stop
    只停止三个服务，不启动。

.PARAMETER Status
    只看端口与健康状态，不动任何进程。

.EXAMPLE
    .\start.cmd
    重启全部服务（默认，推荐走 cmd 包装，免得被执行策略拦）。

.EXAMPLE
    .\start.cmd -Status
    看现在谁在跑。

.EXAMPLE
    .\start.cmd -Stop
    全部停掉。

.NOTES
    日志写在 logs\ 下（已被 .gitignore 的 *.log 覆盖），起不来先看 logs\*.err.log。
    本文件必须保存为「UTF-8 带 BOM」：PowerShell 5.1 对无 BOM 的 .ps1 按 ANSI 读，
    中文会把引号一起吞掉，报一堆"缺少终止符"的假错误。
#>
[CmdletBinding()]
param(
    [switch]$Stop,
    [switch]$Status
)

$ErrorActionPreference = 'Stop'
# Invoke-WebRequest 的进度条会把「正在读取 Web 响应…」刷进输出，和真正的结果混在一起
$ProgressPreference = 'SilentlyContinue'

$Root = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$BackendDir = Join-Path $Root 'backend'
$FrontendDir = Join-Path $Root 'frontend'
$LogDir = Join-Path $Root 'logs'
$PyExe = Join-Path $BackendDir '.venv\Scripts\python.exe'

$API_PORT = 8000
$MCP_PORT = 8765
$WEB_PORT = 5173

# 只有这三类进程可能是本项目的服务；其余一律不动
$OwnedNames = @('python', 'pythonw', 'node')

# ---------------------------------------------------------------- 端口
function Get-PortOwner {
    param([int]$Port)
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($null -ne $conn) { return [int]$conn.OwningProcess }
    # 兜底：Get-NetTCPConnection 有时看不到别的终端拉起的监听（IPv6 / 不同会话），
    # 于是脚本以为端口空闲、vite 却因为端口被占静默换到 5175，健康检查查的还是旧进程。
    $hit = (& netstat -ano) | Select-String -Pattern (':{0}\s' -f $Port) |
        Where-Object { $_ -match 'LISTENING' } | Select-Object -First 1
    if ($null -ne $hit) {
        $parts = @(($hit.Line -split '\s+') | Where-Object { $_ -ne '' })
        $last = $parts[$parts.Count - 1]
        if ($last -match '^\d+$') { return [int]$last }
    }
    return 0
}

function Test-PortFree {
    param([int]$Port)
    return ((Get-PortOwner -Port $Port) -eq 0)
}

function Wait-PortFree {
    param([int]$Port, [int]$TimeoutMs = 8000)
    $waited = 0
    while ($waited -lt $TimeoutMs) {
        if (Test-PortFree -Port $Port) { return $true }
        Start-Sleep -Milliseconds 300
        $waited += 300
    }
    return (Test-PortFree -Port $Port)
}

function Wait-TcpListen {
    param([int]$Port, [int]$Seconds = 40)
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (-not (Test-PortFree -Port $Port)) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Wait-Http {
    param([int]$Port, [string]$Path = '/', [int]$Seconds = 90)
    $url = 'http://127.0.0.1:{0}{1}' -f $Port, $Path
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400) { return $true }
        }
        catch {
            # 有 HTTP 响应就说明服务在听（401/404 也算活着），只有连不上才算没起
            $r = $_.Exception.Response
            if ($null -ne $r) { return $true }
        }
        Start-Sleep -Milliseconds 800
    }
    return $false
}

# 严格就绪探测：和 Wait-Http 不同，4xx/5xx 不算存活——业务就绪端点用 503 表达
# "进程在但依赖没好"，这种必须判未就绪，否则 /health/ready 的 SELECT 1 就白探了。
function Wait-HttpOk {
    param([int]$Port, [string]$Path = '/', [int]$Seconds = 90)
    $url = 'http://127.0.0.1:{0}{1}' -f $Port, $Path
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 300) { return $true }
        }
        catch { Start-Sleep -Milliseconds 800; continue }
        Start-Sleep -Milliseconds 800
    }
    return $false
}

function Stop-PortOwner {
    param([int]$Port, [string]$Label)

    $ownerPid = Get-PortOwner -Port $Port
    if ($ownerPid -eq 0) {
        Write-Host ('  [{0}] {1} 已空闲' -f $Port, $Label) -ForegroundColor DarkGray
        return
    }

    $proc = Get-Process -Id $ownerPid -ErrorAction SilentlyContinue
    $name = ''
    if ($null -ne $proc) { $name = $proc.ProcessName.ToLower() }

    if ($OwnedNames -notcontains $name) {
        Write-Host ('  [{0}] 被 {1}(pid {2}) 占用，不是本项目进程，不杀' -f $Port, $name, $ownerPid) `
            -ForegroundColor Red
        throw "端口 $Port 被 $name 占用，请先确认后手动处理"
    }

    Write-Host ('  [{0}] 结束 {1}(pid {2})' -f $Port, $name, $ownerPid) -ForegroundColor Yellow
    & taskkill /PID $ownerPid /T /F 2>&1 | Out-Null
    if (-not (Wait-PortFree -Port $Port)) {
        throw "端口 $Port 在 8 秒内没有释放（可能有子进程脱离 pid 树，用 netstat -ano 找一下）"
    }
}

# 不在端口上的残留：崩掉但有子进程留在后台、或启动到一半失败的进程。
# 判定是「命令行里既有本项目路径、又带本项目的服务特征」两条同时满足：
# 只按路径会把用户自己开着的 pytest / uv run 一起杀掉，那属于误杀。
$ServiceCmdPattern = 'uvicorn\s+app\.main:app|app\.mcp\.server|vite'

function Stop-ProjectOrphans {
    $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $OwnedNames -contains ($_.Name -replace '\.exe$', '').ToLower() }
    $found = 0
    foreach ($p in $procs) {
        if ($null -eq $p.CommandLine) { continue }
        if ($p.CommandLine -notlike "*$Root*") { continue }
        if ($p.CommandLine -notmatch $ServiceCmdPattern) { continue }
        if ($p.ProcessId -eq $PID) { continue }
        Write-Host ('  [--] 结束残留 {0}(pid {1})' -f $p.Name, $p.ProcessId) -ForegroundColor Yellow
        & taskkill /PID $p.ProcessId /T /F 2>&1 | Out-Null
        $found++
    }
    if ($found -eq 0) { Write-Host '  [--] 没有不占端口的残留进程' -ForegroundColor DarkGray }
}

# 日志单调增长会吃满磁盘：超过上限就截断、只留尾部（报错通常都在最后几行）。
# 在 Start-Logged 里、拉起新进程之前调用——那时旧进程已被 Stop-* 清掉，文件没有占用句柄。
function Limit-LogSize {
    param([string]$Path, [int]$MaxBytes = 5MB)
    if (-not (Test-Path -LiteralPath $Path)) { return }
    $len = (Get-Item -LiteralPath $Path).Length
    if ($len -le $MaxBytes) { return }
    $stream = [System.IO.File]::Open(
        $Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite,
        [System.IO.FileShare]::ReadWrite
    )
    try {
        [void]$stream.Seek($len - $MaxBytes, [System.IO.SeekOrigin]::Begin)
        $buffer = New-Object byte[] $MaxBytes
        $read = $stream.Read($buffer, 0, $MaxBytes)
        $stream.SetLength(0)
        [void]$stream.Seek(0, [System.IO.SeekOrigin]::Begin)
        $stream.Write($buffer, 0, $read)
    }
    finally { $stream.Dispose() }
    Write-Host ('  [--] 日志 {0} 超过 5MB，已截断保留尾部' -f (Split-Path $Path -Leaf)) `
        -ForegroundColor DarkGray
}

# 按启动时写入的 PID 清理残留：bat 用 cd /d 启动，python 命令行不含项目路径，
# Stop-ProjectOrphans 的路径匹配抓不到它们。PID + 进程启动时间双校验，避免
# PID 被系统回收后误杀无关进程——时间对不上就只删过期 pid 文件、绝不动进程。
function Stop-RecordedPids {
    $files = Get-ChildItem -Path $LogDir -Filter 'run-*.pid' -ErrorAction SilentlyContinue
    foreach ($f in $files) {
        $raw = (Get-Content -LiteralPath $f.FullName -ErrorAction SilentlyContinue | Select-Object -First 1)
        $parts = @(($raw -split '\|') | Where-Object { $_ -ne '' })
        if ($parts.Count -lt 2 -or $parts[0] -notmatch '^\d+$' -or $parts[1] -notmatch '^\d+$') {
            Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue
            continue
        }
        $targetPid = [int]$parts[0]
        $savedTicks = [long]$parts[1]
        $proc = Get-Process -Id $targetPid -ErrorAction SilentlyContinue
        if ($null -eq $proc) {
            Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue
            continue
        }
        if ($proc.StartTime.Ticks -ne $savedTicks) {
            # PID 已被复用给别的进程：只清掉过期记录，不动这个进程
            Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue
            continue
        }
        Write-Host ('  [--] 按 PID 结束残留 {0}(pid {1})' -f $proc.ProcessName, $targetPid) `
            -ForegroundColor Yellow
        & taskkill /PID $targetPid /T /F 2>&1 | Out-Null
        Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue
    }
}

# ---------------------------------------------------------------- 启动
function Start-Logged {
    param(
        [string]$Name,
        [string]$Exe,
        [string[]]$ArgList,
        [string]$WorkDir,
        [hashtable]$EnvVars
    )

    if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }
    $outLog = Join-Path $LogDir ('{0}.out.log' -f $Name)
    $errLog = Join-Path $LogDir ('{0}.err.log' -f $Name)
    # 拉起新进程前先给旧日志瘦身：此刻旧进程已被 Stop-* 清掉，文件无占用句柄
    Limit-LogSize -Path $outLog
    Limit-LogSize -Path $errLog

    # 为什么绕一圈走 .bat：
    # 直起（Start-Process + -RedirectStandardOutput）时子进程跟启动它的控制台绑在一起，
    # 脚本一退出就收到控制台关闭信号，服务当场没了——日志里连一句优雅退出都没有，
    # 现场表现是"启动成功、健康检查全过、转头全挂"，最难查的一类。
    # 写成一个 .bat 再用隐藏窗口跑，服务就挂在那个独立控制台下，脚本退出与它无关；
    # 环境变量也写进 bat，不依赖进程环境继承（还顺手绕开 Start-Process 的大小写字典坑）。
    $argText = (@($ArgList) | ForEach-Object {
            if ($_ -match '[\s"]') { '"{0}"' -f $_ } else { $_ }
        }) -join ' '

    $lines = @('@echo off', ('cd /d "{0}"' -f $WorkDir))
    if ($null -ne $EnvVars) {
        foreach ($k in $EnvVars.Keys) { $lines += ('set {0}={1}' -f $k, $EnvVars[$k]) }
    }
    $lines += ('"{0}" {1} 1>>"{2}" 2>>"{3}"' -f $Exe, $argText, $outLog, $errLog)

    $batPath = Join-Path $LogDir ('run-{0}.bat' -f $Name)
    Set-Content -Path $batPath -Value $lines -Encoding Ascii

    $proc = Start-Process -FilePath $batPath -WorkingDirectory $WorkDir -WindowStyle Hidden -PassThru
    # 记录 PID + 启动时间 ticks：停止时按此精确清理，不占端口的残留也能抓到。
    # bat 用 cd /d 启动后 python 命令行不含项目路径，纯命令行匹配会漏掉这些进程。
    $pidFile = Join-Path $LogDir ('run-{0}.pid' -f $Name)
    '{0}|{1}' -f $proc.Id, $proc.StartTime.Ticks | Set-Content -Path $pidFile -Encoding Ascii
    Write-Host ('  {0,-4} 已拉起（日志 logs\{0}.out.log）' -f $Name) -ForegroundColor Green
}

function Show-Status {
    Write-Host ''
    Write-Host '服务状态：' -ForegroundColor Cyan
    $rows = @(
        @{ Port = $API_PORT; Label = '后端 API'; Path = '/docs' },
        @{ Port = $MCP_PORT; Label = 'MCP 工具'; Path = '/' },
        @{ Port = $WEB_PORT; Label = '前端界面'; Path = '/' }
    )
    foreach ($row in $rows) {
        $ownerPid = Get-PortOwner -Port $row.Port
        if ($ownerPid -eq 0) {
            Write-Host ('  [{0}] {1}  未运行' -f $row.Port, $row.Label) -ForegroundColor DarkGray
            continue
        }
        $proc = Get-Process -Id $ownerPid -ErrorAction SilentlyContinue
        $pname = ''
        if ($null -ne $proc) { $pname = $proc.ProcessName }
        Write-Host ('  [{0}] {1}  运行中 pid {2} ({3})' -f $row.Port, $row.Label, $ownerPid, $pname) `
            -ForegroundColor Green
    }
    Write-Host ''
}

function Assert-Prereq {
    if (-not (Test-Path $PyExe)) {
        throw "缺少虚拟环境：$PyExe`n  先在 backend 目录执行：uv sync"
    }
    if (-not (Test-Path (Join-Path $FrontendDir 'node_modules'))) {
        throw "缺少前端依赖：frontend\node_modules`n  先在 frontend 目录执行：npm install"
    }
    if (-not (Test-Path (Join-Path $Root '.env'))) {
        Write-Host '  提示：没有 .env，复制 .env.example 填好数据库/模型 key，否则后端起不来' `
            -ForegroundColor Yellow
    }
}

# ------------------------------------------------------------------ 主流程
if ($Status) {
    Show-Status
    exit 0
}

# 先查依赖再动手：缺 venv / node_modules 时若先把服务停了，就变成"停得掉、起不来"
if (-not $Stop) { Assert-Prereq }

Write-Host ''
Write-Host '== 停止占用端口的进程 ==' -ForegroundColor Cyan
Stop-PortOwner -Port $API_PORT -Label '后端 API'
Stop-PortOwner -Port $MCP_PORT -Label 'MCP 工具'
Stop-PortOwner -Port $WEB_PORT -Label '前端界面'
Stop-ProjectOrphans
# 最后按记录 PID 兜底清理（含不占端口的残留），PID+启动时间双校验防误杀
Stop-RecordedPids

if ($Stop) {
    Write-Host ''
    Write-Host '已全部停止。' -ForegroundColor Green
    exit 0
}

Write-Host ''
Write-Host '== 启动服务 ==' -ForegroundColor Cyan

# MCP 先起：后端工具调用要走它（AGENT_TOOL_TRANSPORT=mcp）
Start-Logged -Name 'mcp' -Exe $PyExe `
    -ArgList @('-m', 'app.mcp.server', '--port', "$MCP_PORT") `
    -WorkDir $BackendDir -EnvVars $null | Out-Null

$backendEnv = @{
    'AGENT_MCP_ENABLED'    = 'true'
    'AGENT_TOOL_TRANSPORT' = 'mcp'
}
Start-Logged -Name 'api' -Exe $PyExe `
    -ArgList @('-m', 'uvicorn', 'app.main:app', '--port', "$API_PORT", '--log-level', 'info') `
    -WorkDir $BackendDir -EnvVars $backendEnv | Out-Null

# --strictPort：端口被占时让 vite 直接失败，而不是自作主张换到 5174/5175。
# 换端口会让后面的健康检查查到"别的进程"，报"就绪"却打不开新代码，比直接报错更难查。
$npmCmd = Get-Command 'npm.cmd' -ErrorAction SilentlyContinue
$webArgs = @('run', 'dev', '--', '--port', "$WEB_PORT", '--strictPort')
if ($null -ne $npmCmd) {
    Start-Logged -Name 'web' -Exe $npmCmd.Source -ArgList $webArgs `
        -WorkDir $FrontendDir -EnvVars $null | Out-Null
}
else {
    Start-Logged -Name 'web' -Exe 'cmd.exe' -ArgList (@('/c', 'npm') + $webArgs) `
        -WorkDir $FrontendDir -EnvVars $null | Out-Null
}

Write-Host ''
Write-Host '== 健康检查 ==' -ForegroundColor Cyan

$ok = $true
# MCP 根路径 / 是浏览器友好的说明页（返回 200），用它探活最直观：点开看到的和这里
# 展示的一致。/mcp 仍是给客户端的 streamable-http 协议端点，浏览器直接 GET 会返回
# 400（Missing session ID，无 initialize 握手），那是正常的，不再是这里展示的链接。
if (Wait-HttpOk -Port $MCP_PORT -Path '/' -Seconds 40) {
    Write-Host ('  MCP    127.0.0.1:{0}/ 就绪' -f $MCP_PORT) -ForegroundColor Green
}
else {
    Write-Host '  MCP 未就绪，看 logs\mcp.err.log' -ForegroundColor Red; $ok = $false
}

# 探业务就绪端点（含数据库 SELECT 1），而不是只探 /docs：后者只要 ASGI 起来就返回 200，
# 会出现"文档能打开但连不上库"却报全部就绪的假阳性。
if (Wait-HttpOk -Port $API_PORT -Path '/health/ready' -Seconds 90) {
    Write-Host ('  后端    http://127.0.0.1:{0}/health/ready 就绪' -f $API_PORT) -ForegroundColor Green
}
else {
    Write-Host '  后端未就绪，看 logs\api.err.log' -ForegroundColor Red; $ok = $false
}

if (Wait-Http -Port $WEB_PORT -Path '/' -Seconds 90) {
    Write-Host ('  前端    http://127.0.0.1:{0}/ 就绪' -f $WEB_PORT) -ForegroundColor Green
}
else {
    Write-Host '  前端未就绪，看 logs\web.out.log' -ForegroundColor Red; $ok = $false
}

Write-Host ''
if ($ok) {
    Write-Host '全部就绪：' -ForegroundColor Cyan
    Write-Host ('  前端界面  http://127.0.0.1:{0}/' -f $WEB_PORT)
    Write-Host ('  接口文档  http://127.0.0.1:{0}/docs' -f $API_PORT)
    Write-Host ('  MCP 工具  http://127.0.0.1:{0}/  （说明页；协议端点为 /mcp）' -f $MCP_PORT)
    Write-Host '  演示账号  admin / Admin@123'
    Write-Host ''
    Write-Host '停服务：.\start.cmd -Stop    看状态：.\start.cmd -Status' -ForegroundColor DarkGray
    exit 0
}
else {
    Write-Host '有服务没起来，日志在 logs\ 下（先看 *.err.log）。' -ForegroundColor Red
    exit 1
}
