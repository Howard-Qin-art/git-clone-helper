$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$LlmPython = Join-Path $env:USERPROFILE "miniconda3\envs\llm\python.exe"
if (Test-Path -LiteralPath $LlmPython) {
    $Python = $LlmPython
} else {
    $Python = (Get-Command python).Source
}

& $Python -c "import fastapi, uvicorn, httpx"
if ($LASTEXITCODE -ne 0) {
    throw "缺少 Python 依赖，请先执行: pip install -r requirements.txt"
}

Write-Host "RepoFit 正在启动: http://127.0.0.1:3000"
& $Python -m uvicorn app.main:app --host 127.0.0.1 --port 3000
