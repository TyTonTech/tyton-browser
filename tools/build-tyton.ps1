# Builds TyTon's own engine on Windows, on all processors, but after the user's own programs.
#   build-tyton.ps1                      starts the build (or continues it) and returns at once
#   build-tyton.ps1 -Command "configure" the same with any other mach command
#   build-tyton.ps1 -Release             the slow, optimised build for users
#   build-tyton.ps1 -Variant trial       another kind: with mozconfig-windows-trial, in C:\tyton-obj\trial
#   build-tyton.ps1 -Variant trial -Recording recorded-other
#                                        tuned with another recording than the one in the folder "recorded", into a folder
#                                        of its own: C:\tyton-obj\trial-recorded-other
#   build-tyton.ps1 -Variant trial -LinkOptions "-opt:lldlto=3"
#                                        with more options for the linker, which optimises the whole program. It only runs
#                                        again if something else changed or xul.dll is gone.
#   build-tyton.ps1 -Variant again -Recording recorded-2 -Lto full
#                                        trial and again join the code in the quick way ("thin"); this takes the thorough one
#                                        of release, into C:\tyton-obj\again-recorded-2-full. Needs most of 32 GB of memory.
#   build-tyton.ps1 -Run -Priority High  before the user's own programs instead
#   build-tyton.ps1 -Watch 9             waits up to 9 minutes; returns early when the build ends
# Output: build.log and, at the end, build.done, both in the folder of this script.
param([string]$Command = "build", [int]$Jobs = [Environment]::ProcessorCount, [switch]$Release, [string]$Variant = "", [string]$Recording = "recorded", [string]$LinkOptions = "", [string]$Lto = "", [int]$Watch = 0, [switch]$Run, [ValidateSet("BelowNormal", "Normal", "High")][string]$Priority = "BelowNormal")

if ($Release) { $Variant = "release" }
$folder = $PSScriptRoot
$log = "$folder\build.log"; $done = "$folder\build.done"
$slashed = $folder.Replace("\", "/")

function Get-FreeMemory { [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB, 1) }

if ($Watch) {
    # Little free memory for two minutes means that the user's own programs could suffer.
    $end = (Get-Date).AddMinutes($Watch); $low = 0; $least = 999
    while ((Get-Date) -lt $end -and -not (Test-Path $done)) {
        Start-Sleep 10
        $free = Get-FreeMemory
        $least = [math]::Min($least, $free)
        $low = if ($free -lt 3) { $low + 1 } else { 0 }
        if ($low -ge 12) { "LOW MEMORY: less than 3 GB free for two minutes"; break }
    }
    if (Test-Path $done) { Get-Content $done } else { "still running" }
    "least free memory: $least GB, now $(Get-FreeMemory) GB"
    Get-Content $log -Tail 4 | ForEach-Object { $_.Substring(0, [math]::Min(300, $_.Length)) }
    return
}

if ($Run) {
    # The hidden part. Everything it starts inherits this priority: the user's own programs go first.
    (Get-Process -Id $PID).PriorityClass = $Priority
    $began = Get-Date
    $rust = "$env:USERPROFILE\.rustup\toolchains\1.95.0-x86_64-pc-windows-msvc\bin".Replace("\", "/")
    $env:RUSTC = "$rust/rustc.exe"; $env:CARGO = "$rust/cargo.exe"
    $env:MOZCONFIG = "$slashed/firefox/tyton/config/mozconfig-windows" + $(if ($Variant) { "-$Variant" })
    $env:TYTON_OBJDIR = "C:/tyton-obj/tyton"
    $env:TYTON_RELEASE_OBJDIR = "C:/tyton-obj/" + $(if ($Variant) { $Variant } else { "release" }) + $(if ($Recording -ne "recorded") { "-$Recording" }) + $(if ($Lto) { "-$Lto" })
    $env:TYTON_LTO = $Lto
    $env:TYTON_PROFILE = "$slashed/$Recording"
    $env:MOZ_PARALLEL_BUILD = "$Jobs"
    if ($Variant -in "record", "again") {
        # The programs that Rust builds and runs on the way count too. Without this they write into the source tree.
        $env:LLVM_PROFILE_FILE = "$env:TYTON_RELEASE_OBJDIR/build-raw/%p_%m.profraw"
    }
    $env:_LINK_ = "-opt:lldltojobs=$Jobs $LinkOptions".Trim() # read by the linker: the release build is optimised there, on all cores otherwise
    $env:MOZILLABUILD = "C:\mozilla-build\"; $env:MSYSTEM = "MSYS"; $env:CHERE_INVOKING = "1"
    $env:INCLUDE = ""; $env:LIB = ""
    # No pop-up at the end, nothing sent to Mozilla.
    $env:MOZ_NOSPAM = "1"; $env:DISABLE_TELEMETRY = "1"
    Set-Location "$folder\firefox"
    # A build sets a priority of its own, the lowest one unless told otherwise.
    if ($Command -match "^build( |$)" -and $Priority -ne "BelowNormal") { $Command += " --priority " + $Priority.ToLower() }
    & C:\mozilla-build\msys2\usr\bin\bash.exe -l -c "./mach --no-interactive $Command > '$slashed/build.log' 2>&1"
    "exit code $LASTEXITCODE", "mach $Command, $Jobs jobs, started $($began.ToString('s')), ended $((Get-Date).ToString('s'))" |
        Set-Content $done -Encoding ASCII
    return
}

Remove-Item $done -ErrorAction SilentlyContinue
$arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Run -Command `"$Command`" -Jobs $Jobs"
if ($Variant) { $arguments += " -Variant $Variant" }
$arguments += " -Recording $Recording"
if ($Lto) { $arguments += " -Lto $Lto" }
if ($LinkOptions) { $arguments += " -LinkOptions `"$LinkOptions`"" }
$process = Start-Process powershell $arguments -WindowStyle Hidden -PassThru
"started: process $($process.Id), $Jobs jobs, $(Get-FreeMemory) GB of memory free"
