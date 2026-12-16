# OSGB -> 3D Tiles 图形界面（osgb2tiles.exe 的简易前端）
# 用法：双击「启动GUI.cmd」，或直接右键本文件「使用 PowerShell 运行」
param(
    [switch]$AutoTest,
    [string]$TestInput,
    [string]$TestOutput,
    [int]$TestThreads = 2,
    [string]$Snapshot
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$here = $env:OSGB_GUI_BASE
if (-not $here) {
try { $here = Split-Path -Parent $MyInvocation.MyCommand.Path } catch { }
}
if (-not $here) { $here = $global:OsgbGuiBaseDir }
if (-not $here) { $here = (Get-Location).Path }
$here = $here.TrimEnd([char]92)
$exePath = Join-Path $here 'osgb2tiles.exe'
$viewerPath = Join-Path $here 'osgb_viewer.exe'

if (-not (Test-Path $exePath)) {
    [void][System.Windows.Forms.MessageBox]::Show(
        "未找到 osgb2tiles.exe。`n请把本程序放在解压后的目录中（与 exe 同级）。", "缺少文件")
    exit 1
}

$script:proc = $null
$script:queue = New-Object 'System.Collections.Concurrent.ConcurrentQueue[string]'
$script:running = $false
$script:startTime = $null

# ---------------- 主窗口 ----------------
$form = New-Object System.Windows.Forms.Form
$form.Text = 'OSGB → 3D Tiles 转换工具'
$form.ClientSize = New-Object System.Drawing.Size(850, 600)
$form.StartPosition = 'CenterScreen'
$form.MinimumSize = New-Object System.Drawing.Size(780, 560)
$form.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 9)

$lblIn = New-Object System.Windows.Forms.Label
$lblIn.Text = '输入目录'; $lblIn.Location = New-Object System.Drawing.Point(12, 15)
$lblIn.Size = New-Object System.Drawing.Size(62, 20)

$txtIn = New-Object System.Windows.Forms.TextBox
$txtIn.Location = New-Object System.Drawing.Point(78, 12)
$txtIn.Size = New-Object System.Drawing.Size(620, 24)
$txtIn.Anchor = 'Top,Left,Right'

$btnIn = New-Object System.Windows.Forms.Button
$btnIn.Text = '浏览...'
$btnIn.Location = New-Object System.Drawing.Point(706, 10)
$btnIn.Size = New-Object System.Drawing.Size(132, 28)
$btnIn.Anchor = 'Top,Right'

$lblOut = New-Object System.Windows.Forms.Label
$lblOut.Text = '输出目录'; $lblOut.Location = New-Object System.Drawing.Point(12, 47)
$lblOut.Size = New-Object System.Drawing.Size(62, 20)

$txtOut = New-Object System.Windows.Forms.TextBox
$txtOut.Location = New-Object System.Drawing.Point(78, 44)
$txtOut.Size = New-Object System.Drawing.Size(620, 24)
$txtOut.Anchor = 'Top,Left,Right'

$btnOut = New-Object System.Windows.Forms.Button
$btnOut.Text = '浏览...'
$btnOut.Location = New-Object System.Drawing.Point(706, 42)
$btnOut.Size = New-Object System.Drawing.Size(132, 28)
$btnOut.Anchor = 'Top,Right'

$grp = New-Object System.Windows.Forms.GroupBox
$grp.Text = '转换参数'
$grp.Location = New-Object System.Drawing.Point(12, 78)
$grp.Size = New-Object System.Drawing.Size(826, 190)
$grp.Anchor = 'Top,Left,Right'

function New-Label([string]$text, [int]$x, [int]$y, [int]$w) {
    $l = New-Object System.Windows.Forms.Label
    $l.Text = $text
    $l.Location = New-Object System.Drawing.Point($x, $y)
    $l.Size = New-Object System.Drawing.Size($w, 20)
    return $l
}
function New-Num([decimal]$val, [decimal]$min, [decimal]$max, [int]$x, [int]$y, [int]$w, [int]$dec = 0, [decimal]$inc = 1) {
    $n = New-Object System.Windows.Forms.NumericUpDown
    $n.Location = New-Object System.Drawing.Point($x, $y)
    $n.Size = New-Object System.Drawing.Size($w, 22)
    $n.Minimum = $min; $n.Maximum = $max; $n.Value = $val; $n.DecimalPlaces = $dec; $n.Increment = $inc
    return $n
}

$lblThread = New-Label '线程数(0=自动)' 14 30 76
$numThreads = New-Num 8 0 64 94 28 56
$lblFormat = New-Label '输出格式' 14 60 56
$cmbFormat = New-Object System.Windows.Forms.ComboBox
$cmbFormat.Location = New-Object System.Drawing.Point(74, 58)
$cmbFormat.Size = New-Object System.Drawing.Size(96, 22)
$cmbFormat.DropDownStyle = 'DropDownList'
[void]$cmbFormat.Items.AddRange(@('b3dm', 'glb'))
$cmbFormat.SelectedIndex = 0

$chkSimplify = New-Object System.Windows.Forms.CheckBox
$chkSimplify.Text = '网格简化'
$chkSimplify.Location = New-Object System.Drawing.Point(14, 90)
$chkSimplify.Size = New-Object System.Drawing.Size(96, 22)
$numRatio = New-Num 0.5 0.1 1.0 114 90 60 1 0.1
$lblRatio = New-Label '简化比例' 178 92 62

$chkMergeRoot = New-Object System.Windows.Forms.CheckBox
$chkMergeRoot.Text = '根节点合并（远景加载更快）'
$chkMergeRoot.Location = New-Object System.Drawing.Point(14, 120)
$chkMergeRoot.Size = New-Object System.Drawing.Size(240, 22)

$chkVerbose = New-Object System.Windows.Forms.CheckBox
$chkVerbose.Text = '显示详细日志'
$chkVerbose.Location = New-Object System.Drawing.Point(14, 150)
$chkVerbose.Size = New-Object System.Drawing.Size(160, 22)
# 默认关闭：每个瓦片一行 DEBUG 日志会明显拖慢转换（需要排查时再勾选）
$chkVerbose.Checked = $false

$chkTex = New-Object System.Windows.Forms.CheckBox
$chkTex.Text = '纹理压缩'
$chkTex.Location = New-Object System.Drawing.Point(300, 30)
$chkTex.Size = New-Object System.Drawing.Size(90, 22)
$cmbTexFormat = New-Object System.Windows.Forms.ComboBox
$cmbTexFormat.Location = New-Object System.Drawing.Point(392, 28)
$cmbTexFormat.Size = New-Object System.Drawing.Size(84, 22)
$cmbTexFormat.DropDownStyle = 'DropDownList'
[void]$cmbTexFormat.Items.AddRange(@('jpg', 'webp', 'ktx2', 'png'))
$cmbTexFormat.SelectedIndex = 0

$lblKtxMode = New-Label 'KTX2模式' 300 150 96
$cmbKtxMode = New-Object System.Windows.Forms.ComboBox
$cmbKtxMode.Location = New-Object System.Drawing.Point(392, 148)
$cmbKtxMode.Size = New-Object System.Drawing.Size(84, 22)
$cmbKtxMode.DropDownStyle = 'DropDownList'
[void]$cmbKtxMode.Items.AddRange(@('uastc', 'etc1s'))
$cmbKtxMode.SelectedIndex = 0

$lblTexSize = New-Label '最大纹理尺寸' 300 60 96
$numTexSize = New-Num 2048 256 8192 392 58 76 0 256
$lblQuality = New-Label 'JPEG/WebP 质量' 282 90 108
$numQuality = New-Num 85 1 100 392 88 76
$lblKtxQ = New-Label 'KTX2 质量 1-5' 300 120 96
$numKtxQuality = New-Num 2 1 5 392 118 76

$chkDraco = New-Object System.Windows.Forms.CheckBox
$chkDraco.Text = 'Draco 压缩'
$chkDraco.Location = New-Object System.Drawing.Point(540, 30)
$chkDraco.Size = New-Object System.Drawing.Size(96, 22)
$lblDracoBits = New-Label '量化位数 8-16' 540 60 96
$numDracoBits = New-Num 14 8 16 636 58 70
$lblGeoErr = New-Label 'geometricError' 540 90 96
$numGeoError = New-Num 0.5 0.1 2.0 636 88 70 2 0.1
$lblMergeLvl = New-Label '合并层级(-1自动)' 540 120 96
$numMergeLevel = New-Num -1 -1 10 636 118 70

[void]$grp.Controls.AddRange(@(
    $lblThread, $numThreads, $lblFormat, $cmbFormat,
    $chkSimplify, $numRatio, $lblRatio, $chkMergeRoot, $chkVerbose,
    $chkTex, $cmbTexFormat, $lblTexSize, $numTexSize,
    $lblQuality, $numQuality, $lblKtxQ, $numKtxQuality,
    $lblKtxMode, $cmbKtxMode,
    $chkDraco, $lblDracoBits, $numDracoBits, $lblGeoErr, $numGeoError,
    $lblMergeLvl, $numMergeLevel))

$lblMeta = New-Object System.Windows.Forms.Label
$lblMeta.Location = New-Object System.Drawing.Point(12, 276)
$lblMeta.Size = New-Object System.Drawing.Size(826, 40)
$lblMeta.Anchor = 'Top,Left,Right'
$lblMeta.ForeColor = [System.Drawing.Color]::DimGray
$lblMeta.Text = '请选择 OSGB 输入目录（需含 metadata.xml）'

$btnStart = New-Object System.Windows.Forms.Button
$btnStart.Text = '开始转换'
$btnStart.Location = New-Object System.Drawing.Point(12, 324)
$btnStart.Size = New-Object System.Drawing.Size(130, 36)
$btnStart.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 9, [System.Drawing.FontStyle]::Bold)

$btnStop = New-Object System.Windows.Forms.Button
$btnStop.Text = '停止'
$btnStop.Location = New-Object System.Drawing.Point(150, 324)
$btnStop.Size = New-Object System.Drawing.Size(100, 36)
$btnStop.Enabled = $false

$btnOpenOut = New-Object System.Windows.Forms.Button
$btnOpenOut.Text = '打开输出目录'
$btnOpenOut.Location = New-Object System.Drawing.Point(258, 324)
$btnOpenOut.Size = New-Object System.Drawing.Size(130, 36)

$btnPreview = New-Object System.Windows.Forms.Button
$btnPreview.Text = '预览结果'
$btnPreview.Location = New-Object System.Drawing.Point(396, 324)
$btnPreview.Size = New-Object System.Drawing.Size(110, 36)

$lblElapsed = New-Object System.Windows.Forms.Label
$lblElapsed.Location = New-Object System.Drawing.Point(520, 332)
$lblElapsed.Size = New-Object System.Drawing.Size(318, 24)
$lblElapsed.Anchor = 'Top,Right'
$lblElapsed.TextAlign = 'MiddleRight'
$lblElapsed.Text = '就绪'

$logBox = New-Object System.Windows.Forms.TextBox
$logBox.Location = New-Object System.Drawing.Point(12, 368)
$logBox.Size = New-Object System.Drawing.Size(826, 200)
$logBox.Anchor = 'Top,Bottom,Left,Right'
$logBox.Multiline = $true
$logBox.ReadOnly = $true
$logBox.ScrollBars = 'Vertical'
$logBox.WordWrap = $false
$logBox.BackColor = [System.Drawing.Color]::FromArgb(30, 30, 30)
$logBox.ForeColor = [System.Drawing.Color]::Gainsboro
$logBox.Font = New-Object System.Drawing.Font('Consolas', 9)

$status = New-Object System.Windows.Forms.StatusStrip
$statusLabel = New-Object System.Windows.Forms.ToolStripStatusLabel
$statusLabel.Text = '就绪'
[void]$status.Items.Add($statusLabel)

[void]$form.Controls.AddRange(@(
    $lblIn, $txtIn, $btnIn, $lblOut, $txtOut, $btnOut, $grp, $lblMeta,
    $btnStart, $btnStop, $btnOpenOut, $btnPreview, $lblElapsed, $logBox, $status))

# ---------------- 辅助函数 ----------------
$script:proc = $null
$script:outTask = $null
$script:errTask = $null
$script:outLeft = ''
# ---------------- 运行环境（PROJ/GDAL/OSG）自检 ----------------
$script:projDir = $null
$script:gdalDir = $null
$script:osgPluginDir = $null
$script:metaPath = $null

function Initialize-RuntimeEnv {
    $script:projDir = $null
    $script:gdalDir = $null
    $script:osgPluginDir = $null

    $dirs = New-Object System.Collections.ArrayList
    $null = $dirs.Add($here)
    $p = $here
    for ($i = 0; $i -lt 3; $i++) {
        $p = Split-Path $p -Parent
        if ([string]::IsNullOrWhiteSpace($p)) { break }
        $null = $dirs.Add($p)
    }

    foreach ($d in $dirs) {
        foreach ($sub in @('proj', 'share\proj')) {
            $c = Join-Path $d $sub
            if (-not $script:projDir) {
                if (Test-Path -LiteralPath (Join-Path $c 'proj.db')) { $script:projDir = $c }
            }
        }
    }
    foreach ($d in $dirs) {
        foreach ($sub in @('gdal', 'share\gdal')) {
            $c = Join-Path $d $sub
            if (-not $script:gdalDir) {
                if (Test-Path -LiteralPath (Join-Path $c 'esri_StatePlane_extra.wkt')) { $script:gdalDir = $c }
                elseif (Test-Path -LiteralPath (Join-Path $c 'pcs.csv')) { $script:gdalDir = $c }
            }
        }
    }
    foreach ($d in $dirs) {
        if ($script:osgPluginDir) { break }
        try {
            $hit = Get-ChildItem -LiteralPath $d -Directory -Filter 'osgPlugins-*' -ErrorAction SilentlyContinue |
                   Select-Object -First 1
            if ($hit) { $script:osgPluginDir = $hit.FullName }
        } catch { }
    }

    if ($script:projDir) {
        $env:PROJ_DATA = $script:projDir
        $env:PROJ_LIB = $script:projDir
    }
    if ($script:gdalDir) { $env:GDAL_DATA = $script:gdalDir }
    if ($script:osgPluginDir) { $env:OSG_LIBRARY_PATH = $script:osgPluginDir }
}

function Get-EnvReport {
    $out = New-Object System.Collections.ArrayList
    $exeInfo = '未知'
    try {
        $fi = Get-Item -LiteralPath $exePath
        $exeInfo = [string]$fi.Length + ' 字节  ' + $fi.LastWriteTime.ToString('yyyy-MM-dd HH:mm')
    } catch { }
    $null = $out.Add('程序目录 : ' + $here)
    $null = $out.Add('转换器   : osgb2tiles.exe  ' + $exeInfo)
    if ($script:projDir) { $null = $out.Add('PROJ 数据: ' + $script:projDir) }
    else { $null = $out.Add('PROJ 数据: 缺失！未找到 proj\proj.db，读取坐标系/换算经纬度都会失败') }
    if ($script:gdalDir) { $null = $out.Add('GDAL 数据: ' + $script:gdalDir) }
    else { $null = $out.Add('GDAL 数据: 未找到（一般不影响转换）') }
    if ($script:osgPluginDir) { $null = $out.Add('OSG 插件 : ' + $script:osgPluginDir) }
    else { $null = $out.Add('OSG 插件 : 未找到（osgb_viewer 预览可能失败）') }
    if (-not $script:projDir) {
        $null = $out.Add('>> 请把整个 osgb2tiles-win64 文件夹一起拷到本机，不要只拷 osgb2tiles.exe。')
    }
    return ($out -join "`r`n")
}

function Report-Env {
    foreach ($ln in ((Get-EnvReport) -split "`r?`n")) { Add-Log $ln }
}

Initialize-RuntimeEnv

$script:errLeft = ''
$script:pendingLog = New-Object System.Text.StringBuilder

function Flush-Log {
    if ($script:pendingLog.Length -le 0) { return }
    $text = $script:pendingLog.ToString()
    $script:pendingLog.Length = 0
    $logBox.AppendText($text)
    # 日志过长时截断前半，避免 TextBox 控件越来越卡
    if ($logBox.TextLength -gt 800000) {
        $logBox.Text = $logBox.Text.Substring($logBox.TextLength - 400000)
    }
    if (-not $AutoTest) {
        $logBox.SelectionStart = $logBox.TextLength
        $logBox.ScrollToCaret()
    }
}

function Add-Log([string]$text) {
    if ([string]::IsNullOrEmpty($text)) { return }
    if ($AutoTest) {
        $logBox.AppendText($text + "`r`n")
        return
    }
    [void]$script:pendingLog.AppendLine($text)
}

function Get-MetaInfo([string]$dir) {
    $script:metaPath = $null
    if ([string]::IsNullOrWhiteSpace($dir)) { return $null }
    $probe = $dir
    for ($i = 0; $i -lt 3 -and -not [string]::IsNullOrWhiteSpace($probe); $i++) {
        $m = Join-Path $probe 'metadata.xml'
        if (Test-Path -LiteralPath $m) {
            try {
                $script:metaPath = $m
                $raw = [IO.File]::ReadAllText($m, [Text.Encoding]::UTF8)
                $srs = ''
                $org = ''
                $mm = [regex]::Match($raw, '<SRS>(.*?)</SRS>')
                if ($mm.Success) { $srs = $mm.Groups[1].Value.Trim() }
                $mm = [regex]::Match($raw, '<SRSOrigin>(.*?)</SRSOrigin>')
                if ($mm.Success) { $org = $mm.Groups[1].Value.Trim() }
                $text = "坐标系 $srs"
                if ($org) { $text += "    原点 $org" }
                return $text
            } catch {
                return "metadata.xml 解析失败：$m"
            }
        }
        $probe = Split-Path $probe -Parent
    }
    return $null
}

function Update-MetaInfo {
    if ([string]::IsNullOrWhiteSpace($txtIn.Text)) {
        $lblMeta.Text = '请选择 OSGB 输入目录（需含 metadata.xml）'
        $lblMeta.ForeColor = [System.Drawing.Color]::DimGray
        return
    }
    $info = Get-MetaInfo $txtIn.Text.Trim()
    $dirFull = $txtIn.Text.Trim().TrimEnd([char]92)
    if ($info) {
        $metaDir = ''
        if ($script:metaPath) { $metaDir = (Split-Path $script:metaPath -Parent).TrimEnd([char]92) }
        if ($metaDir -and $metaDir -ne $dirFull) {
            $lblMeta.Text = $info + '    注意：metadata.xml 在输入目录之外，转换器可能识别不到原点（建议输入目录用 ' + $metaDir + '）'
            $lblMeta.ForeColor = [System.Drawing.Color]::DarkOrange
        } else {
            $lblMeta.Text = $info
            $lblMeta.ForeColor = [System.Drawing.Color]::DarkGreen
        }
    } else {
        $lblMeta.Text = '未找到 metadata.xml：将无法自动识别坐标系（程序会尝试默认原点）'
        $lblMeta.ForeColor = [System.Drawing.Color]::DarkOrange
    }
}

function Build-ArgLine {
    $a = New-Object System.Collections.ArrayList
    $inv = [Globalization.CultureInfo]::InvariantCulture
    $null = $a.Add('-i'); $null = $a.Add('"' + $txtIn.Text.Trim() + '"')
    $null = $a.Add('-o'); $null = $a.Add('"' + $txtOut.Text.Trim() + '"')
    $null = $a.Add('--threads'); $null = $a.Add([string][int]$numThreads.Value)
    $null = $a.Add('--format'); $null = $a.Add([string]$cmbFormat.SelectedItem)
    if ($chkSimplify.Checked) {
        $null = $a.Add('--simplify')
        $null = $a.Add('--simplify-ratio'); $null = $a.Add(([double]$numRatio.Value).ToString($inv))
    }
    if ($chkTex.Checked) {
        $null = $a.Add('--compress-tex')
        $null = $a.Add('--tex-format'); $null = $a.Add([string]$cmbTexFormat.SelectedItem)
        $null = $a.Add('--tex-size'); $null = $a.Add([string][int]$numTexSize.Value)
        switch ([string]$cmbTexFormat.SelectedItem) {
            'ktx2' { $null = $a.Add('--ktx2-mode'); $null = $a.Add([string]$cmbKtxMode.SelectedItem)
                    $null = $a.Add('--ktx2-quality'); $null = $a.Add([string][int]$numKtxQuality.Value) }
            'jpg' { $null = $a.Add('--jpeg-quality'); $null = $a.Add([string][int]$numQuality.Value) }
            'webp' { $null = $a.Add('--webp-quality'); $null = $a.Add([string][int]$numQuality.Value) }
        }
    }
    if ($chkDraco.Checked) {
        $null = $a.Add('--draco')
        $null = $a.Add('--draco-bits'); $null = $a.Add([string][int]$numDracoBits.Value)
    }
    $null = $a.Add('--geo-error'); $null = $a.Add(([double]$numGeoError.Value).ToString($inv))
    $null = $a.Add('--merge-level'); $null = $a.Add([string][int]$numMergeLevel.Value)
    if ($chkMergeRoot.Checked) { $null = $a.Add('--merge-root') }
    if ($chkVerbose.Checked) { $null = $a.Add('--verbose') }
    return ($a -join ' ')
}

function Set-UiRunning([bool]$on) {
    $script:running = $on
    $btnStart.Enabled = -not $on
    $btnStop.Enabled = $on
    $btnIn.Enabled = -not $on
    $btnOut.Enabled = -not $on
    $txtIn.Enabled = -not $on
    $txtOut.Enabled = -not $on
    $grp.Enabled = -not $on
}

function Pump-Stream([string]$kind) {
    if ($null -eq $script:proc) { return }
    $guard = 0
    # 单次最多连续取 16 块（后改为零拷贝子串，速度不再受逐字符索引拖累）；
    # 日志洪峰时也不会一次 Timer Tick 里卡死界面。
    while ($guard -lt 16) {
        $guard++
        if ($kind -eq 'out') {
            $task = $script:outTask
            $buf = $script:outBuf
            $left = $script:outLeft
            $prefix = ''
        } else {
            $task = $script:errTask
            $buf = $script:errBuf
            $left = $script:errLeft
            $prefix = '[错误] '
        }
        if ($null -eq $task -or -not $task.IsCompleted) { return }
        try { $n = $task.Result } catch { $n = 0 }
        if ($n -le 0) {
            if ($left -ne '') { Add-Log ($prefix + $left) }
            if ($kind -eq 'out') { $script:outLeft = ''; $script:outTask = $null }
            else { $script:errLeft = ''; $script:errTask = $null }
            return
        }
        $chunk = [string]::new($buf, 0, $n)
        $parts = ($left + $chunk) -split "`r?`n"
        $tail = $parts[$parts.Count - 1]
        for ($i = 0; $i -lt $parts.Count - 1; $i++) {
            if ($parts[$i] -ne '') { Add-Log ($prefix + $parts[$i]) }
        }
        if ($kind -eq 'out') {
            $script:outLeft = $tail
            try { $script:outTask = $script:proc.StandardOutput.ReadAsync($buf, 0, $buf.Length) } catch { $script:outTask = $null }
        } else {
            $script:errLeft = $tail
            try { $script:errTask = $script:proc.StandardError.ReadAsync($buf, 0, $buf.Length) } catch { $script:errTask = $null }
        }
    }
}

function Pump-All([int]$timeoutMs) {
    $deadline = (Get-Date).AddMilliseconds($timeoutMs)
    while (((Get-Date) -lt $deadline) -and (($null -ne $script:outTask) -or ($null -ne $script:errTask))) {
        Pump-Stream 'out'
        Pump-Stream 'err'
        if (($null -ne $script:outTask) -or ($null -ne $script:errTask)) { Start-Sleep -Milliseconds 80 }
    }
}

function Get-ProcExitCode {
    if ($null -eq $script:proc) { return -1 }
    try { [void]$script:proc.WaitForExit(3000) } catch { }
    try { return [int]$script:proc.ExitCode } catch { return -1 }
}

function Start-Conversion([string]$argLine) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $exePath
    $psi.Arguments = $argLine
    $psi.WorkingDirectory = $here
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $enc = New-Object System.Text.UTF8Encoding($false)
    $psi.StandardOutputEncoding = $enc
    $psi.StandardErrorEncoding = $enc
    $script:proc = New-Object System.Diagnostics.Process
    $script:proc.StartInfo = $psi
    [void]$script:proc.Start()
    $script:startTime = Get-Date
    $script:outBuf = New-Object 'char[]' 8192
    $script:errBuf = New-Object 'char[]' 8192
    $script:outLeft = ''
    $script:errLeft = ''
    $script:outTask = $script:proc.StandardOutput.ReadAsync($script:outBuf, 0, 8192)
    $script:errTask = $script:proc.StandardError.ReadAsync($script:errBuf, 0, 8192)
    Add-Log ('> ' + (Split-Path $exePath -Leaf) + ' ' + $argLine)
}

function Complete-Conversion {
    Pump-All 5000
    Flush-Log
    $code = Get-ProcExitCode
    Add-Log ''
    Add-Log ('===== 转换结束（退出码 ' + $code + '）=====')
    $secs = [int]((Get-Date) - $script:startTime).TotalSeconds
    if ($code -eq 0) {
        $statusLabel.Text = '完成'
        $lblElapsed.Text = "完成，用时 $secs 秒"
        Add-Log '输出目录中应已生成 tileset.json，可点「预览结果」查看。'
    } else {
        $statusLabel.Text = "失败（退出码 $code）"
        $lblElapsed.Text = '失败'
        Add-Log '转换失败，请查看上面的日志。'
    }
    Flush-Log
    Set-UiRunning $false
    try { $script:proc.Dispose() } catch { }
}

# ---------------- 事件 ----------------
$btnIn.add_Click({
    $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
    $dlg.Description = '请选择 OSGB 数据目录'
    if ($txtIn.Text -and (Test-Path -LiteralPath $txtIn.Text)) { $dlg.SelectedPath = $txtIn.Text }
    if ($dlg.ShowDialog() -eq 'OK') {
        $txtIn.Text = $dlg.SelectedPath
        if (-not $txtOut.Text) {
            $txtOut.Text = Join-Path (Split-Path $dlg.SelectedPath -Parent) 'output_3dtiles'
        }
        Update-MetaInfo
    }
})

$btnOut.add_Click({
    $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
    $dlg.Description = '请选择 3D Tiles 输出目录'
    if ($txtOut.Text -and (Test-Path -LiteralPath $txtOut.Text)) { $dlg.SelectedPath = $txtOut.Text }
    if ($dlg.ShowDialog() -eq 'OK') { $txtOut.Text = $dlg.SelectedPath }
})

$txtIn.add_TextChanged({ Update-MetaInfo })

$btnStart.add_Click({
    $inDir = $txtIn.Text.Trim()
    $outDir = $txtOut.Text.Trim()

    if (-not $inDir) {
        [void][System.Windows.Forms.MessageBox]::Show('请先选择 OSGB 输入目录。', '提示')
        return
    }
    if (-not (Test-Path -LiteralPath $inDir)) {
        [void][System.Windows.Forms.MessageBox]::Show("输入目录不存在：`n$inDir", '提示')
        return
    }
    if (-not $outDir) {
        $outDir = Join-Path (Split-Path $inDir -Parent) 'output_3dtiles'
        $txtOut.Text = $outDir
    }
    if ((Test-Path -LiteralPath $outDir) -and (Test-Path -LiteralPath (Join-Path $outDir 'tileset.json'))) {
        $r = [System.Windows.Forms.MessageBox]::Show(
            "输出目录中已有转换结果，继续会覆盖同名文件，是否继续？", '确认',
            [System.Windows.Forms.MessageBoxButtons]::YesNo,
            [System.Windows.Forms.MessageBoxIcon]::Question)
        if ($r -ne 'Yes') { return }
    }

    Set-UiRunning $true
    if (-not $script:projDir) {
        Add-Log '[环境] 未找到 proj\proj.db，已中止转换。'
        [void][System.Windows.Forms.MessageBox]::Show(
            "程序目录里缺少 proj\proj.db，转换一定会失败。`n`n请把整个 osgb2tiles-win64 文件夹一起拷贝到本机`n（不要只拷 osgb2tiles.exe 和图形界面文件），`n或把 proj 文件夹放回程序目录后重新打开本程序。", '缺少 PROJ 数据')
        $statusLabel.Text = '缺少 PROJ 数据'
        Set-UiRunning $false
        return
    }

    $statusLabel.Text = '转换中...'
    Add-Log ''
    Add-Log ('===== ' + (Get-Date).ToString('yyyy-MM-dd HH:mm:ss') + ' 开始转换 =====')
    try {
        Start-Conversion (Build-ArgLine)
    } catch {
        Add-Log ('启动失败：' + $_.Exception.Message)
        Set-UiRunning $false
        $statusLabel.Text = '启动失败'
    }
})

$btnStop.add_Click({
    if ($script:proc -and -not $script:proc.HasExited) {
        try {
            $script:proc.Kill()
            Add-Log '--- 已请求停止 ---'
        } catch {
            Add-Log ('停止失败：' + $_.Exception.Message)
        }
    }
})

$btnOpenOut.add_Click({
    $outDir = $txtOut.Text.Trim()
    if ($outDir -and (Test-Path -LiteralPath $outDir)) {
        Start-Process explorer.exe -ArgumentList "`"$outDir`""
    } else {
        [void][System.Windows.Forms.MessageBox]::Show('输出目录还不存在，请先转换。', '提示')
    }
})

$btnPreview.add_Click({
    $outDir = $txtOut.Text.Trim()
    if (-not $outDir -or -not (Test-Path -LiteralPath (Join-Path $outDir 'tileset.json'))) {
        [void][System.Windows.Forms.MessageBox]::Show('还没有 tileset.json，请先完成转换。', '提示')
        return
    }
    if (-not (Test-Path -LiteralPath $viewerPath)) {
        [void][System.Windows.Forms.MessageBox]::Show('未找到 osgb_viewer.exe。', '提示')
        return
    }
    Start-Process -FilePath $viewerPath -ArgumentList "`"$outDir`"" -WorkingDirectory $here
})

$form.add_FormClosing({
    param($s, $e)
    if ($script:proc -and -not $script:proc.HasExited) {
        $r = [System.Windows.Forms.MessageBox]::Show('转换还在进行，是否停止并退出？', '确认',
            [System.Windows.Forms.MessageBoxButtons]::YesNo,
            [System.Windows.Forms.MessageBoxIcon]::Warning)
        if ($r -ne 'Yes') { $e.Cancel = $true; return }
        try { $script:proc.Kill() } catch { }
    }
})

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 300
$timer.add_Tick({
    if (-not $script:running) { return }
    Pump-Stream 'out'
    Pump-Stream 'err'
    Flush-Log
    if ($script:proc -and $script:proc.HasExited) {
        Complete-Conversion
    } else {
        $lblElapsed.Text = '转换中，已用 ' + [int]((Get-Date) - $script:startTime).TotalSeconds + ' 秒'
    }
})

Report-Env
Update-MetaInfo
Update-MetaInfo

# ---------------- 界面截图（调试用） ----------------
if ($Snapshot) {
    if ($TestInput) { $txtIn.Text = $TestInput }
    if ($TestOutput) { $txtOut.Text = $TestOutput }
    Update-MetaInfo
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    Start-Sleep -Milliseconds 400
    [System.Windows.Forms.Application]::DoEvents()
    $bmp = New-Object System.Drawing.Bitmap($form.Width, $form.Height)
    $form.DrawToBitmap($bmp, (New-Object System.Drawing.Rectangle(0, 0, $form.Width, $form.Height)))
    $bmp.Save($Snapshot, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
    $form.Close()
    exit 0
}
# ---------------- 自动测试（不显示界面） ----------------
if ($AutoTest) {
    $txtIn.Text = $TestInput
    $txtOut.Text = $TestOutput
    $numThreads.Value = $TestThreads
    $chkSimplify.Checked = $true
    $chkTex.Checked = $true
    $chkDraco.Checked = $true
    Set-UiRunning $true
    $argLine = Build-ArgLine
    [Console]::Out.WriteLine('ARGS: ' + $argLine)
    Start-Conversion $argLine
    while (-not $script:proc.HasExited) {
        [System.Windows.Forms.Application]::DoEvents()
        Pump-Stream 'out'
        Pump-Stream 'err'
        Start-Sleep -Milliseconds 200
    }
    Pump-All 5000
    Flush-Log
    [Console]::Out.WriteLine($logBox.Text)
    $code = Get-ProcExitCode
    [Console]::Out.WriteLine('EXITCODE: ' + $code)
    [Console]::Out.Flush()
    exit $code
}

$timer.Start()
[void]$form.ShowDialog()