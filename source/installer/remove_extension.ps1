# Best-effort cleanup of the YTDL-Kuzalo extension across every Firefox profile.
# Called from Inno's [UninstallRun]. Silent failures are intentional — Firefox
# may be open and holding file locks; the user gets a hint to close it via
# the README. Always exits 0 so it never blocks uninstall.

$ErrorActionPreference = "SilentlyContinue"

$ExtId = "ytdl-kuzalo@local"
$Profiles = Join-Path $env:APPDATA "Mozilla\Firefox\Profiles"

if (-not (Test-Path $Profiles)) {
    exit 0
}

Get-ChildItem $Profiles -Directory | ForEach-Object {
    $extDir = Join-Path $_.FullName "extensions"
    if (-not (Test-Path $extDir)) { return }

    # Both shapes ship in the wild: <id>.xpi (zipped) or <id>/ (unpacked).
    $xpi = Join-Path $extDir "$ExtId.xpi"
    if (Test-Path $xpi) {
        Remove-Item $xpi -Force
    }
    $unpacked = Join-Path $extDir $ExtId
    if (Test-Path $unpacked) {
        Remove-Item $unpacked -Recurse -Force
    }
}

exit 0
