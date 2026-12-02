# Launch Jarvis locally on your mic/speakers via the LiveKit CLI.
#   .\jarvis.ps1                 # audio, default mic
#   .\jarvis.ps1 -Text           # text mode (no audio)
#   .\jarvis.ps1 -Mic C920       # pick another mic by name substring
#   .\jarvis.ps1 -ListDevices
param(
    [string]$Mic = "",
    [string]$Speaker = "",
    [switch]$Text,
    [switch]$ListDevices,
    [switch]$Record
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
& .\.venv\Scripts\Activate.ps1   # lk picks up VIRTUAL_ENV / python3 from here
$env:PYTHONUTF8 = "1"                 # Arabic in logs on a cp1252 console
$env:TRANSFORMERS_VERBOSITY = "error" # silence the "PyTorch was not found" notice

if ($ListDevices) { lk agent console --list-devices; exit }

# "Dreaming": fold recent notes into the profile before we start (only when there's enough to fold).
python scripts\consolidate_memory.py

$args = @("agent", "console")
if ($Text) { $args += "--text" } else {
    if ($Mic) { $args += @("--input-device", $Mic) }
    if ($Speaker) { $args += @("--output-device", $Speaker) }
}
if ($Record) { $args += "--record" }
$args += "main.py"
lk @args
