# 模型一键下载（走 hf-mirror，断点续传，可重复执行，已存在且大小正确则跳过）
# 用法：powershell -ExecutionPolicy Bypass -File download-models.ps1
#       powershell -ExecutionPolicy Bypass -File download-models.ps1 -Only inswapper
param(
  [ValidateSet("", "checkpoint", "inswapper", "all")]
  [string]$Only = "all"
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

$sd = $env:SD_WEBUI_DIR
$cfgPath = Join-Path $here "config.json"
if (Test-Path $cfgPath) {
  $cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
  if ($cfg.sd_dir) { $sd = $cfg.sd_dir }
}
if (-not $sd) {
  Write-Host "没有 SD 目录：请先运行 install.ps1，或设置环境变量 SD_WEBUI_DIR" -ForegroundColor Red
  exit 1
}
Write-Host ("SD 目录: {0}" -f $sd) -ForegroundColor Cyan

function Get-File([string]$url, [string]$dst, [long]$sizeHint) {
  if ((Test-Path $dst) -and ((Get-Item $dst).Length -eq $sizeHint -or $sizeHint -le 0)) {
    Write-Host ("跳过（已存在 {0:N0} B）: {1}" -f (Get-Item $dst).Length, (Split-Path $dst -Leaf)) -ForegroundColor DarkGray
    return
  }
  New-Item -ItemType Directory -Force -Path (Split-Path $dst -Parent) | Out-Null
  Write-Host ("下载 -> {0}" -f $dst) -ForegroundColor Cyan
  $tmp = "$dst.part"
  if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
    & curl.exe -L --fail --retry 5 --retry-delay 3 -C - -o $tmp $url
    if ($LASTEXITCODE -ne 0) { Write-Host ("curl 失败（{0}），请重跑本脚本续传" -f $LASTEXITCODE) -ForegroundColor Red; return }
  } else {
    Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing
  }
  Move-Item -Force $tmp $dst
  Write-Host ("完成 {0:N0} B" -f (Get-Item $dst).Length) -ForegroundColor Green
}

$HF = "https://hf-mirror.com"

if ($Only -eq "all" -or $Only -eq "checkpoint") {
  Get-File "$HF/digiplay/majicMIX_realistic_v7/resolve/main/majicmixRealistic_v7.safetensors" `
    (Join-Path $sd "models\Stable-diffusion\majicmixRealistic_v7.safetensors") 2132625894
}

if ($Only -eq "all" -or $Only -eq "inswapper") {
  $inr = Join-Path $sd "models\insightface"
  Get-File "$HF/ezioruan/inswapper_128.onnx/resolve/main/inswapper_128.onnx" `
    (Join-Path $inr "inswapper_128.onnx") 554253681
  Get-File "$HF/DavidHoa/buffalo_l/resolve/main/det_10g.onnx" `
    (Join-Path $inr "models\buffalo_l\det_10g.onnx") 16923827
  Get-File "$HF/DavidHoa/buffalo_l/resolve/main/w600k_r50.onnx" `
    (Join-Path $inr "models\buffalo_l\w600k_r50.onnx") 174383860
}

Write-Host ""
Write-Host "完成。若 SD 正在运行，请在 WebUI 里点 Refresh 或重启它。" -ForegroundColor Yellow
