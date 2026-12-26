# Makes the files of a release out of a finished release build (build-tyton.ps1 -Release, then
# -Command package). They go to the folder release beside this script:
#   tyton-browser.exe         the starter, which updates replace
#   tyton-engine.tar.zst      the browser, as updates fetch it
#   TyTon-Browser-Setup.exe   the installer
# launcher\ and installer\ of TyTon's source have to be beside this script too.
#
# If only the window is new, no build is needed: tools/make-small-update.py makes a folder, and
#   make-release.ps1 -Small <that folder> -Key <the secret key>
# makes the same three files out of it, for those who install TyTon or come from another engine, and
#   tyton-small-update.bin    the small update, signed, for everyone else
# -Starter takes the program of the last release if launcher\ hasn't changed, so that nobody has
# to download it again.
param(
    [string]$Small,
    [string]$Key,
    [string]$Starter,
    [string]$Engine = 'C:\tyton-obj\release\dist\tyton',
    # Inno Setup installs itself for everyone or for one user.
    [string]$InnoSetup = ("${env:ProgramFiles(x86)}", "$env:LOCALAPPDATA\Programs" | ForEach-Object { "$_\Inno Setup 6\ISCC.exe" } | Where-Object { Test-Path $_ } | Select-Object -First 1)
)

$ErrorActionPreference = 'Stop'
$output = Join-Path $PSScriptRoot 'release'
if ($Small) {
    if (-not (Test-Path $Key)) { throw 'A small update needs -Key, the file with the secret key.' }
    $Engine = Join-Path $Small 'engine'
}
$version = [regex]::Match((Get-Content (Join-Path $Engine 'application.ini') -Raw), '(?m)^Version=(\d+\.\d+\.\d+)\s*$').Groups[1].Value
if (-not $version) { throw "No version in $Engine\application.ini" }
[void](New-Item -ItemType Directory -Force $output)

if ($Starter) {
    Copy-Item $Starter "$output\tyton-browser.exe" -Force
} else {
    # Its tests start and replace programs, so they belong on Windows.
    cargo test --quiet --manifest-path "$PSScriptRoot\launcher\Cargo.toml"
    if ($LASTEXITCODE) { throw "The starter's tests failed." }
    cargo build --release --quiet --manifest-path "$PSScriptRoot\launcher\Cargo.toml"
    if ($LASTEXITCODE) { throw 'The starter was not built.' }
    Copy-Item "$PSScriptRoot\launcher\target\release\tyton-browser.exe" $output -Force
}

# One from an earlier release must not get into this one.
Remove-Item "$output\tyton-small-update.bin" -ErrorAction Ignore
if ($Small) {
    $pack = Start-Process "$output\tyton-browser.exe" "--pack-small `"$Small\small`" `"$Key`" `"$output\tyton-small-update.bin`"" -PassThru -Wait
    if ($pack.ExitCode) { throw 'The small update was not made.' }
}
$pack = Start-Process "$output\tyton-browser.exe" "--pack `"$Engine`" `"$output\tyton-engine.tar.zst`"" -PassThru -Wait
if ($pack.ExitCode) { throw 'The browser was not packed.' }

# On the PC that makes the releases, tyton\ is inside the engine's source.
$branding = 'tyton', 'firefox\tyton' | ForEach-Object { "$PSScriptRoot\$_\branding" } | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $branding) { throw 'The folder tyton\branding is missing.' }
& $InnoSetup /Q "/DStarter=$output\tyton-browser.exe" "/DEngine=$Engine" "/DVersion=$version" "/DOutput=$output" "/DBranding=$branding" "$PSScriptRoot\installer\tyton-browser.iss"
if ($LASTEXITCODE) { throw 'The installer was not made.' }

"TyTon Browser $version"
Get-ChildItem $output | ForEach-Object { '{0,8:n1} MB  {1}' -f ($_.Length / 1MB), $_.Name }
