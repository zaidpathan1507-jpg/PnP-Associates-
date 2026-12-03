# One-click start for the P & P Associates demo (database + demo server + browser).
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot 'backend\.runtime'
$pgBin = Join-Path $runtime 'postgresql\pgsql\bin'
$data = Join-Path $runtime 'pgdata'
$demo = Join-Path $runtime 'website-demo'
$python = Join-Path $runtime 'python\Scripts\python.exe'

& (Join-Path $pgBin 'pg_isready.exe') -h 127.0.0.1 -p 55432 -t 1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Starting PostgreSQL...'
    Start-Process -FilePath (Join-Path $pgBin 'postgres.exe') -ArgumentList '-D', ('"{0}"' -f $data) -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $runtime 'pg.out.log') -RedirectStandardError (Join-Path $runtime 'pg.err.log')
    for ($i = 0; $i -lt 30; $i++) {
        & (Join-Path $pgBin 'pg_isready.exe') -h 127.0.0.1 -p 55432 -t 1 | Out-Null
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep -Milliseconds 700
    }
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL did not start. Check backend\.runtime\pg.err.log.' }
}

$ready = $false
try { $ready = (Invoke-RestMethod -TimeoutSec 3 http://127.0.0.1:5174/api/v1/health/ready).status -eq 'ready' } catch { }
if (-not $ready) {
    Write-Host 'Starting demo server on http://127.0.0.1:5174 ...'
    Start-Process -FilePath $python -ArgumentList 'server.py' -WorkingDirectory $demo -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $demo 'server.stdout.log') -RedirectStandardError (Join-Path $demo 'server.stderr.log')
    for ($i = 0; $i -lt 30 -and -not $ready; $i++) {
        Start-Sleep -Milliseconds 800
        try { $ready = (Invoke-RestMethod -TimeoutSec 3 http://127.0.0.1:5174/api/v1/health/ready).status -eq 'ready' } catch { }
    }
    if (-not $ready) { throw 'Demo server did not start. Check backend\.runtime\website-demo\server.stderr.log.' }
}

$accounts = Get-Content (Join-Path $demo 'accounts.json') -Raw | ConvertFrom-Json
Write-Host ''
Write-Host 'Demo is ready: http://127.0.0.1:5174/login' -ForegroundColor Green
Write-Host ("  Administrator: {0}" -f $accounts.admin)
Write-Host ("  Assessor:      {0}" -f $accounts.assessor)
Write-Host ("  Password:      {0}" -f $accounts.password)
Start-Process 'http://127.0.0.1:5174/login'
