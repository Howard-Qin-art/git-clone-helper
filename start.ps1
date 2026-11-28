$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Python = (Get-Command python -ErrorAction Stop).Source

& $Python -c "import fastapi, uvicorn, httpx, openai"
if ($LASTEXITCODE -ne 0) {
    throw "缺少 Python 依赖，请先执行: python -m pip install -r requirements.txt"
}

Write-Host "Git 克隆小助手正在启动。默认地址: http://127.0.0.1:3000"
& $Python run.py
