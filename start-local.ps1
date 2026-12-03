param([switch]$CreateAdmin, [ValidateRange(1, 65535)][int]$ApiPort = 8000)

$ErrorActionPreference = 'Stop'
$backend = Join-Path $PSScriptRoot 'backend'
$runtime = Join-Path $backend '.runtime'
$python = Join-Path $runtime 'python\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $python = Join-Path $backend '.venv\Scripts\python.exe'
}
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Set up the backend Python environment using README.md first.'
}

$data = Join-Path $runtime 'pgdata'
$pgBin = Join-Path $runtime 'postgresql\pgsql\bin'
$pgCtl = Join-Path $pgBin 'pg_ctl.exe'
if ((Test-Path -LiteralPath (Join-Path $data 'PG_VERSION')) -and (Test-Path -LiteralPath $pgCtl)) {
    & $pgCtl status -D $data | Out-Null
    if ($LASTEXITCODE -eq 3) {
        $pg = Start-Process -FilePath (Join-Path $pgBin 'postgres.exe') `
            -ArgumentList '-D', ('"{0}"' -f $data) -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $runtime 'postgres.stdout.log') `
            -RedirectStandardError (Join-Path $runtime 'postgres.stderr.log')
        $ready = $false
        for ($attempt = 0; $attempt -lt 25; $attempt++) {
            if ($pg.HasExited) { break }
            & (Join-Path $pgBin 'pg_isready.exe') -h 127.0.0.1 -p 55432 -t 1 | Out-Null
            if ($LASTEXITCODE -eq 0) { $ready = $true; break }
            Start-Sleep -Milliseconds 400
        }
        if (-not $ready) { throw 'PostgreSQL failed to start. Check backend/.runtime/postgres.stderr.log.' }
    } elseif ($LASTEXITCODE -ne 0) {
        throw 'Could not read the local PostgreSQL status.'
    }
}

Push-Location $backend
try {
    & $python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'Database migration failed.' }
    if ($CreateAdmin) {
        $id = Read-Host 'Administrator ID'
        $name = Read-Host 'Full name'
        $email = Read-Host 'Email address'
        & $python -m app.manage create-admin --id $id --name $name --email $email
        if ($LASTEXITCODE -ne 0) { throw 'Administrator setup did not complete.' }
    } else {
        & $python -m uvicorn app.main:app --host 127.0.0.1 --port $ApiPort --no-proxy-headers
        if ($LASTEXITCODE -ne 0) { throw 'FastAPI failed to start.' }
    }
} finally {
    Pop-Location
}
