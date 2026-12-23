# Sunnify installer (Windows) - safe to pipe: iwr -useb <raw-url> | iex
#
# Design rules (AI agents drive this):
#   - zero prompts, zero UAC: user-scope install dir + HKCU PATH only
#   - the exe comes from GitHub release assets, SHA256-verified against the
#     release's checksums.txt before anything is installed
#   - idempotent: re-running replaces the previous install
# iex runs this in the user's own window, so the settings below stay inside this block
& {
$ErrorActionPreference = "Stop"
# Windows PowerShell 5.1 downloads many times slower while it draws a progress bar
$ProgressPreference = "SilentlyContinue"

$repo = "sunnypatell/sunnify-spotify-downloader"
$base = "https://github.com/$repo/releases/latest/download"
$asset = "Sunnify-Windows-CLI.exe"
$destDir = Join-Path $env:LOCALAPPDATA "Sunnify"

Write-Host "downloading $asset (latest release, about 180 MB, this can take a few minutes)..."
New-Item -ItemType Directory -Force -Path $destDir | Out-Null
$tmp = Join-Path $env:TEMP "sunnify-install-$PID"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
try {
    Invoke-WebRequest -UseBasicParsing -Uri "$base/$asset" -OutFile (Join-Path $tmp $asset)
    Invoke-WebRequest -UseBasicParsing -Uri "$base/checksums.txt" -OutFile (Join-Path $tmp "checksums.txt")

    $expectedLine = Select-String -Path (Join-Path $tmp "checksums.txt") -Pattern ([regex]::Escape($asset) + "$") | Select-Object -First 1
    if (-not $expectedLine) { throw "checksums.txt has no entry for $asset" }
    $expected = ($expectedLine.Line -split "\s+")[0].ToLower()
    $actual = (Get-FileHash -Algorithm SHA256 (Join-Path $tmp $asset)).Hash.ToLower()
    if ($actual -ne $expected) { throw "SHA256 mismatch for $asset (got $actual, want $expected)" }
    Write-Host "checksum verified"

    # `sunnify.exe` on PATH is the console build (same code as the GUI, console
    # subsystem): `sunnify <cmd>` prints in a terminal, no args opens the app.
    Move-Item -Force (Join-Path $tmp $asset) (Join-Path $destDir "sunnify.exe")
}
finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}

# user-scope PATH (HKCU), no elevation; new shells pick it up automatically
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (($userPath -split ";") -notcontains $destDir) {
    [Environment]::SetEnvironmentVariable("Path", "$userPath;$destDir", "User")
    Write-Host "added $destDir to your user PATH (new shells only)"
}
if (($env:Path -split ";") -notcontains $destDir) {
    $env:Path = "$env:Path;$destDir"
}

Write-Host ""
Write-Host "installed: $destDir\sunnify.exe"
Write-Host "try: sunnify --help   (or: sunnify download <url>)"
}
