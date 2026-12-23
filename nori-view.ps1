# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
# 在用户本机显示隔离屏幕，所有像素只在内存中经 SSH 传送。不接收键盘或剪贴板输入。
param([switch]$Check,[ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._-]*$')][string]$SshHost='qq-server')
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()

function Get-NoriScreen {
    # 无参数。通过主机指纹已验证的 SSH 连接读取一帧，返回内存位图，由调用者释放。
    $process=[Diagnostics.Process]::new()
    $buffer=[IO.MemoryStream]::new()
    $client=$process.StartInfo
    $client.FileName=(Get-Command ssh.exe -CommandType Application | Select-Object -First 1).Source
    $client.UseShellExecute=$false
    $client.CreateNoWindow=$true
    $client.RedirectStandardOutput=$true
    $client.RedirectStandardError=$true
    $client.Arguments='-T -o BatchMode=yes -o ConnectTimeout=6 -o StrictHostKeyChecking=yes -o ServerAliveInterval=5 -o ServerAliveCountMax=1 {0} "runuser -u noriqq -- timeout 6s /usr/bin/python3 -B /opt/nori-qq/nori-probe.py screen"' -f $SshHost
    try {
        [void]$process.Start()
        $copy=$process.StandardOutput.BaseStream.CopyToAsync($buffer)
        if (-not $process.WaitForExit(15000)) {
            $process.Kill()
            throw 'SSH 超时'
        }
        $copy.GetAwaiter().GetResult() | Out-Null
        if ($process.ExitCode -ne 0 -or $buffer.Length -eq 0) {throw '屏幕不可用'}
        $buffer.Position=0
        $source=[Drawing.Image]::FromStream($buffer)
        try {return [Drawing.Bitmap]::new($source)} finally {$source.Dispose()}
    } finally {
        $process.Dispose()
        $buffer.Dispose()
    }
}

# 验收只报告解码后尺寸，不显示或输出图片。
if ($Check) {
    $sample=Get-NoriScreen
    try {Write-Host "SSH image $($sample.Width) x $($sample.Height)"} finally {$sample.Dispose()}
    exit
}
$window=[Windows.Forms.Form]::new()
$window.Text='Nori  |  ECS 上的腾讯 QQ  ·  仅本人扫码'
$window.StartPosition='CenterScreen'
$bounds=[Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$window.ClientSize=[Drawing.Size]::new([Math]::Min(1024,$bounds.Width-60),[Math]::Min(820,$bounds.Height-85))
$display=[Windows.Forms.PictureBox]::new()
$display.Dock='Fill'
$display.BackColor=[Drawing.Color]::FromArgb(28,31,35)
$display.SizeMode='Zoom'
$top=[Windows.Forms.Panel]::new()
$top.Dock='Top'
$top.Height=48
$label=[Windows.Forms.Label]::new()
$label.Dock='Fill'
$label.TextAlign='MiddleLeft'
$label.Text='  连接中…  请确认登录的是测试小号，在手机上确认设备。'
$manual=[Windows.Forms.Button]::new()
$manual.Dock='Right'
$manual.Width=115
$manual.Text='刷新画面'
$top.Controls.Add($label)
$top.Controls.Add($manual)
$window.Controls.Add($display)
$window.Controls.Add($top)
$timer=[Windows.Forms.Timer]::new()
$timer.Interval=4500
$timer.Tag=0

function Update-NoriScreen {
    # 无参数、无返回值。更新本机私有窗口并销毁上一帧，三分钟后停止自动刷新。
    $timer.Stop()
    $manual.Enabled=$false
    try {
        $picture=Get-NoriScreen
        $old=$display.Image
        $display.Image=$picture
        if ($old) {$old.Dispose()}
        $label.Text='  请用测试小号扫码并在手机上确认。登录成功后请关闭此窗口。'
    } catch {
        if ($display.Image) {$display.Image.Dispose(); $display.Image=$null}
        $label.Text='  暂时无法读取画面，请检查 ECS 连接或试运行状态。'
    } finally {
        $manual.Enabled=$true
        if ([DateTime]::UtcNow -lt $timer.Tag) {$timer.Start()}
    }
}
$timer.Add_Tick({Update-NoriScreen})
$manual.Add_Click({Update-NoriScreen})
$window.Add_Shown({
    $timer.Tag=[DateTime]::UtcNow.AddMinutes(3)
    $window.Activate()
    Update-NoriScreen
})
try {[void]$window.ShowDialog()} finally {
    $timer.Dispose()
    if ($display.Image) {$display.Image.Dispose()}
    $window.Dispose()
}
