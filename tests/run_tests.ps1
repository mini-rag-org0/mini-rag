# Runs all stage-2 tests and prints PASS/FAIL for each check.
# Usage (from anywhere):  & ".\tests\run_tests.ps1"
# The pgvector test starts a temporary Postgres container and needs Docker Desktop running.

$python = "$env:USERPROFILE\miniconda3\envs\mini-rag-app\python.exe"
$testsDir = $PSScriptRoot
$srcDir = Join-Path (Split-Path $testsDir -Parent) "src"
$failed = 0

function Invoke-TestFile($title, $file) {
    Write-Host ""
    Write-Host "==================== $title ====================" -ForegroundColor Cyan
    & $python -W ignore (Join-Path $testsDir $file)
    if ($LASTEXITCODE -ne 0) { $script:failed++ }
}

Push-Location $srcDir
try {
    Invoke-TestFile "1) Security (API key, docs, WhatsApp signature)" "test_security.py"
    Invoke-TestFile "2) Bug fixes (config, splitter, Cohere roles, templates)" "test_bugfixes.py"
    Invoke-TestFile "3) Sources (file + page on every chunk and answer)" "test_sources.py"
    Invoke-TestFile "3b) Quality (article chunks, titles, reply language, model params)" "test_quality.py"

    docker info *> $null
    if ($LASTEXITCODE -eq 0) {
        Write-Host ""
        Write-Host "Starting temporary pgvector container..." -ForegroundColor DarkGray
        docker run -d --rm --name minirag-test-pg -e POSTGRES_PASSWORD=testpw -p 127.0.0.1:55432:5432 pgvector/pgvector:0.8.0-pg17 | Out-Null
        for ($i = 0; $i -lt 30; $i++) {
            docker exec minirag-test-pg pg_isready -U postgres *> $null
            if ($LASTEXITCODE -eq 0) { break }
            Start-Sleep -Seconds 2
        }
        Invoke-TestFile "4) pgvector search on a real Postgres" "test_pgvector.py"
        Invoke-TestFile "5) File management (list files, delete one file)" "test_file_management.py"
        docker stop minirag-test-pg | Out-Null
        Write-Host "Temporary container removed." -ForegroundColor DarkGray
    }
    else {
        Write-Host ""
        Write-Host "SKIPPED 4) and 5) database tests: Docker Desktop is not running." -ForegroundColor Yellow
    }
}
finally {
    Pop-Location
}

Write-Host ""
if ($failed -eq 0) { Write-Host "ALL TEST FILES PASSED" -ForegroundColor Green }
else { Write-Host "$failed TEST FILE(S) FAILED" -ForegroundColor Red }
