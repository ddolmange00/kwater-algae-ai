param(
    [Parameter(Mandatory = $true)]
    [string]$Launcher
)

$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$icon = Join-Path $repo 'web\app\img\nokjonuri.ico'
$desktop = [Environment]::GetFolderPath('Desktop')
$shortcutName = [IO.Path]::GetFileNameWithoutExtension($Launcher) + '.lnk'
$shortcutPath = Join-Path $desktop $shortcutName
$repoShortcutPath = Join-Path $repo '녹조누리 실행.lnk'

if (-not (Test-Path -LiteralPath $Launcher)) {
    throw "Launcher not found: $Launcher"
}
if (-not (Test-Path -LiteralPath $icon)) {
    throw "Icon not found: $icon"
}

$shell = New-Object -ComObject WScript.Shell
foreach ($path in @($repoShortcutPath, $shortcutPath)) {
    $shortcut = $shell.CreateShortcut($path)
    $shortcut.TargetPath = $Launcher
    $shortcut.WorkingDirectory = $repo
    $shortcut.IconLocation = "$icon,0"
    $shortcut.Description = 'Nokjonuri drone multispectral algae response system'
    $shortcut.WindowStyle = 1
    $shortcut.Save()
}

Write-Output $repoShortcutPath
Write-Output $shortcutPath
