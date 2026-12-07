# 一次性安装：检查 Python / SD WebUI / 依赖，写 config.json
# 用法（在 studio 目录里）：powershell -ExecutionPolicy Bypass -File install.ps1
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

Write-Host "== R18 Studio 安装检查 ==" -ForegroundColor Cyan

# 1) Python
$py = $null
foreach ($c in @("python", "py", "python3")) {
  $cmd = Get-Command $c -ErrorAction SilentlyContinue
  if ($cmd) { try { $v = & $c -c "import sys;print(sys.version_info[0])" 2>$null; if ("$v".Trim() -eq "3") { $py = $c; break } } catch {} }
}
if (-not $py) { Write-Host "找不到 Python 3，请先安装 https://www.python.org/downloads/ 并勾选 Add to PATH" -ForegroundColor Red; exit 1 }
Write-Host ("Python: {0}  {1}" -f $py, (& $py -V 2>&1))

# 2) SD WebUI 目录
$sd = $env:SD_WEBUI_DIR
if (-not $sd -or -not (Test-Path (Join-Path $sd "launch.py"))) {
  $guess = @(
    "D:\sd-webui-aki-v4.4", "D:\AI\sd-webui-aki-v4.4", "C:\sd-webui-aki-v4.4",
    "$env:USERPROFILE\sd-webui-aki-v4.4", "$env:USERPROFILE\stable-diffusion-webui",
    "D:\stable-diffusion-webui", "C:\stable-diffusion-webui"
  ) | Where-Object { Test-Path (Join-Path $_ "launch.py") }
  if ($guess) { $sd = $guess[0]; Write-Host ("找到 SD WebUI: {0}" -f $sd) -ForegroundColor Green }
  else {
    Write-Host "没找到 SD WebUI（含 launch.py 的目录）。" -ForegroundColor Yellow
    $sd = Read-Host "请输入 SD WebUI 安装路径（可直接回车跳过，稍后手改 config.json）"
  }
}

# 3) 换脸依赖（可选）
$venvPy = ""
if ($sd -and (Test-Path (Join-Path $sd "venv\Scripts\python.exe"))) {
  $venvPy = Join-Path $sd "venv\Scripts\python.exe"
  Write-Host ("SD 自带 Python: {0}" -f $venvPy)
  $has = & $venvPy -c "import insightface, onnxruntime; print('ok')" 2>$null
  if ("$has".Trim() -ne "ok") {
    Write-Host "正在给 SD 的 Python 装换脸依赖（insightface / onnxruntime / opencv）..." -ForegroundColor Yellow
    & $venvPy -m pip install --upgrade pip 2>$null | Out-Null
    & $venvPy -m pip install insightface onnxruntime opencv-python-headless numpy
  }
}

# 4) 写 config.json
$cfgPath = Join-Path $here "config.json"
$cfg = @{ sd_dir = "$sd"; api = "http://127.0.0.1:7860"; port = 7871; out_dir = ""; archive_dir = ""; venv_python = "$venvPy" }
if (Test-Path $cfgPath) {
  Write-Host "config.json 已存在，保留原配置（如需重写请先删除它）" -ForegroundColor Yellow
} else {
  $cfg | ConvertTo-Json | Set-Content -Path $cfgPath -Encoding UTF8
  Write-Host "已写入 config.json" -ForegroundColor Green
}

Write-Host ""
Write-Host "下一步：" -ForegroundColor Cyan
Write-Host "  1. 若还没有底模/LoRA：powershell -ExecutionPolicy Bypass -File download-models.ps1"
Write-Host "  2. 启动界面：双击 run.bat  或  python server.py"
Write-Host "  3. 浏览器打开 http://127.0.0.1:7871"
