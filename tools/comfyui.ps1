# comfyui.ps1 - start (or stop) the local ComfyUI used to generate atmosphere art.
#
# The flags that matter on a 16 GB card sharing the desktop:
#   --preview-method none   no latent previews, which only cost time on a 4-step model
#   --reserve-vram 0.8      leave VRAM for the displays instead of letting CUDA spill to RAM
#   --disable-auto-launch   no browser tab
#   CUDA_VISIBLE_DEVICES=0  the NVIDIA card is the only CUDA device; the AMD iGPU is display-only
#
#   .\tools\comfyui.ps1            start and stay in the foreground
#   .\tools\comfyui.ps1 -Stop      stop the process listening on the port
param(
    [switch]$Stop,
    [int]$Port = 8188,
    [double]$ReserveVram = 0.8
)
$ErrorActionPreference = "Stop"
$py  = "C:\Users\paras\ComfyUI-Installs\ComfyUI (4)\ComfyUI\.venv\Scripts\python.exe"
$dir = "C:\Users\paras\ComfyUI-Installs\ComfyUI (4)\ComfyUI"

if ($Stop) {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $conn) { Write-Output "nothing is listening on $Port"; exit 0 }
    Stop-Process -Id $conn.OwningProcess -Force
    Write-Output "stopped ComfyUI pid $($conn.OwningProcess)"
    exit 0
}

if (-not (Test-Path -LiteralPath $py)) {
    Write-Error "ComfyUI venv python not found: $py"
    exit 1
}
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    Write-Output "ComfyUI is already listening on $Port (pid $($busy[0].OwningProcess))"
    exit 0
}

$env:CUDA_VISIBLE_DEVICES = "0"
Set-Location -LiteralPath $dir
& $py main.py --listen 127.0.0.1 --port $Port --disable-auto-launch `
    --preview-method none --reserve-vram $ReserveVram
