param(
    [ValidateSet("Install", "Uninstall")]
    [string]$Action = "Install"
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$TargetVbs = Join-Path $PSScriptRoot "launch_silent.vbs"
$StartupDir = [Environment]::GetFolderPath("Startup")
if ([string]::IsNullOrWhiteSpace($StartupDir)) {
    $StartupDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
}
$ShortcutPath = Join-Path $StartupDir "AffiAutoFlow.lnk"

if ($Action -eq "Install") {
    if (-not (Test-Path $TargetVbs)) {
        throw "Khong tim thay file: $TargetVbs"
    }
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = "wscript.exe"
    $Shortcut.Arguments = "`"$TargetVbs`""
    $Shortcut.WorkingDirectory = $ProjectRoot
    $Shortcut.WindowStyle = 7
    $Shortcut.Description = "Tu dong chay ngam Affiliate (Google Sheet + Drive + Google Flow)"
    $Shortcut.Save()
    Write-Host "[OK] Da bat che do TU DONG CHAY NGAM khi mo may Windows!" -ForegroundColor Green
    Write-Host "Shortcut: $ShortcutPath"
}
else {
    if (Test-Path $ShortcutPath) {
        Remove-Item -Force $ShortcutPath
        Write-Host "[OK] Da tat tu dong chay khi mo may Windows." -ForegroundColor Yellow
    }
    else {
        Write-Host "[INFO] Che do tu dong chay hien chua duoc bat." -ForegroundColor Cyan
    }
}
