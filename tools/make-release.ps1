# Makes the files of a release out of a finished release build (build-tyton.ps1 -Release, then
# -Command package). They go to the folder release beside this script:
#   tyton-browser.exe         the starter, which updates replace
#   tyton-engine.tar.zst      the browser, as updates fetch it
#   TyTon-Browser-Setup.exe   the installer
# launcher\ and installer\ of TyTon's source have to be beside this script too.
param(
    [string]$Engine = 'C:\tyton-obj\release\dist\tyton',
    # Inno Setup installs itself for everyone or for one user.
    [string]$InnoSetup = ("${env:ProgramFiles(x86)}", "$env:LOCALAPPDATA\Programs" | ForEach-Object { "$_\Inno Setup 6\ISCC.exe" } | Where-Object { Test-Path $_ } | Select-Object -First 1)
)

$ErrorActionPreference = 'Stop'
$output = Join-Path $PSScriptRoot 'release'
$version = [regex]::Match((Get-Content (Join-Path $Engine 'application.ini') -Raw), '(?m)^Version=(\d+\.\d+\.\d+)\s*$').Groups[1].Value
if (-not $version) { throw "No version in $Engine\application.ini" }
[void](New-Item -ItemType Directory -Force $output)

# Its tests start and replace programs, so they belong on Windows.
cargo test --quiet --manifest-path "$PSScriptRoot\launcher\Cargo.toml"
if ($LASTEXITCODE) { throw "The starter's tests failed." }
cargo build --release --quiet --manifest-path "$PSScriptRoot\launcher\Cargo.toml"
if ($LASTEXITCODE) { throw 'The starter was not built.' }
Copy-Item "$PSScriptRoot\launcher\target\release\tyton-browser.exe" $output -Force

$pack = Start-Process "$output\tyton-browser.exe" "--pack `"$Engine`" `"$output\tyton-engine.tar.zst`"" -PassThru -Wait
if ($pack.ExitCode) { throw 'The browser was not packed.' }

# On the PC that makes the releases, tyton\ is inside the engine's source.
$branding = 'tyton', 'firefox\tyton' | ForEach-Object { "$PSScriptRoot\$_\branding" } | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $branding) { throw 'The folder tyton\branding is missing.' }
& $InnoSetup /Q "/DEngine=$Engine" "/DVersion=$version" "/DOutput=$output" "/DBranding=$branding" "$PSScriptRoot\installer\tyton-browser.iss"
if ($LASTEXITCODE) { throw 'The installer was not made.' }

"TyTon Browser $version"
Get-ChildItem $output | ForEach-Object { '{0,8:n1} MB  {1}' -f ($_.Length / 1MB), $_.Name }
