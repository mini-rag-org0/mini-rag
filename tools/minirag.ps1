<#
.SYNOPSIS
  Manage the Mini-RAG server from your laptop: upload, list, delete, re-index, ask.

.EXAMPLES
  .\tools\minirag.ps1 setup-key                      # one time: copy the API key from the server into your Windows user settings
  .\tools\minirag.ps1 list                           # files in project 2 (the WhatsApp bot's project)
  .\tools\minirag.ps1 upload C:\docs\a.pdf C:\docs\b.pdf
  .\tools\minirag.ps1 upload C:\docs\law.pdf -Title "Kuwait Labor Law No. 6 of 2010"   # one file, with a readable title
  Add -NoRebuild to upload several files and index once at the end with "rebuild".
  .\tools\minirag.ps1 delete 12                      # 12 = asset_id from "list"
  .\tools\minirag.ps1 rebuild                        # re-chunk and re-index every file in the project
  .\tools\minirag.ps1 ask "What is Nipah virus?"
  .\tools\minirag.ps1 info                           # how many vectors are indexed
  .\tools\minirag.ps1 ui                             # open the Streamlit chat page (http://localhost:8501), connected to the server
  Add  -Project 3  to work on another project.

  Only PDF and TXT files, up to 10 MB each.
#>
param(
    [Parameter(Position = 0, Mandatory = $true)]
    [ValidateSet("setup-key", "list", "upload", "delete", "rebuild", "ask", "info", "ui")]
    [string]$Command,

    [Parameter(Position = 1, ValueFromRemainingArguments = $true)]
    [string[]]$Args2,

    [int]$Project = 2,
    [string]$Title = "",
    [switch]$NoRebuild,
    [int]$ChunkSize = 1000,
    [int]$Overlap = 150,
    [string]$BaseUrl = "https://ibrahem-basem.duckdns.org",
    [string]$SshHost = "Mini-RAG-Server"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8   # show Arabic answers correctly

function Get-ApiKey {
    $k = $env:MINIRAG_API_KEY
    if (-not $k) { $k = [Environment]::GetEnvironmentVariable("MINIRAG_API_KEY", "User") }
    if (-not $k) { throw "No API key yet. Run:  .\tools\minirag.ps1 setup-key" }
    return $k
}

# Calls the API with curl.exe (built into Windows) and returns @{ Code = 200; Body = <object> }
function Invoke-Api([string]$Method, [string]$Path, $Body = $null, [string]$UploadFile = $null, [string]$UploadTitle = "") {
    $key = Get-ApiKey
    $curlArgs = @("-s", "-S", "--max-time", "900", "-X", $Method, "-H", "X-API-Key: $key", "-w", "`n%{http_code}")
    $tmp = $null
    if ($Body) {
        $tmp = [IO.Path]::GetTempFileName()
        [IO.File]::WriteAllText($tmp, ($Body | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
        $curlArgs += @("-H", "Content-Type: application/json", "--data-binary", "@$tmp")
    }
    if ($UploadFile) {
        $type = if ($UploadFile -match "\.pdf$") { "application/pdf" } else { "text/plain" }
        $curlArgs += @("-F", "file=@$UploadFile;type=$type")
        if ($UploadTitle) {
            # Sent from a UTF-8 file so Arabic titles arrive intact
            $tmp = [IO.Path]::GetTempFileName()
            [IO.File]::WriteAllText($tmp, $UploadTitle, (New-Object Text.UTF8Encoding $false))
            $curlArgs += @("-F", "title=<$tmp")
        }
    }
    try { $lines = & curl.exe @curlArgs "$BaseUrl$Path" }
    finally { if ($tmp) { Remove-Item $tmp -ErrorAction SilentlyContinue } }

    $lines = @($lines)
    $code = [int]$lines[-1]
    $text = ($lines[0..($lines.Count - 2)] -join "`n")
    $obj = $null
    try { $obj = $text | ConvertFrom-Json } catch { $obj = $text }
    if ($code -eq 401) { throw "401: wrong or missing API key. Run setup-key again." }
    return @{ Code = $code; Body = $obj }
}

function Show-Files {
    $r = Invoke-Api GET "/api/v1/data/files/$Project"
    $b = $r.Body
    Write-Host "Project $Project : $($b.files_count) file(s), $($b.total_chunks) chunk(s)" -ForegroundColor Cyan
    $b.files | Select-Object asset_id, file_name, title, size_kb, chunks | Format-Table -AutoSize | Out-Host
    if (@($b.files | Where-Object { $_.chunks -eq 0 }).Count -gt 0) {
        Write-Host "Files with 0 chunks are not searchable yet. Run:  .\tools\minirag.ps1 rebuild" -ForegroundColor Yellow
    }
}

function Invoke-Rebuild {
    Write-Host "1/2 Splitting every file into chunks (chunk=$ChunkSize chars, overlap=$Overlap)..." -ForegroundColor Cyan
    $r = Invoke-Api POST "/api/v1/data/process/$Project" @{ chunk_size = $ChunkSize; overlap_size = $Overlap; do_reset = 1 }
    if ($r.Code -ne 200) { throw "Processing failed ($($r.Code)): $($r.Body | ConvertTo-Json -Compress)" }
    Write-Host "    files: $($r.Body.processed_files), chunks: $($r.Body.inserted_chunks)"
    if ($r.Body.failed_files.Count) { Write-Host "    could not read: $($r.Body.failed_files -join ', ')" -ForegroundColor Yellow }

    Write-Host "2/2 Creating embeddings and saving them to the vector index..." -ForegroundColor Cyan
    $r = Invoke-Api POST "/api/v1/nlp/index/push/$Project" @{ do_reset = 1 }
    if ($r.Code -ne 200) { throw "Indexing failed ($($r.Code)): $($r.Body | ConvertTo-Json -Compress)" }
    Write-Host "    indexed: $($r.Body.insertd_iteam_count) chunks" -ForegroundColor Green
}

switch ($Command) {
    "setup-key" {
        # Reads API_KEY from the server's .env.app over SSH and stores it for your Windows user.
        # The key is never printed.
        $line = ssh $SshHost "grep -E '^API_KEY[[:space:]]*=' ~/workspace/mini-rag/docker/env/.env.app | tail -1"
        $key = ($line -replace '^API_KEY\s*=\s*', '').Trim().Trim('"').Trim("'")
        if ($key.Length -lt 20) { throw "Could not read API_KEY from the server." }
        [Environment]::SetEnvironmentVariable("MINIRAG_API_KEY", $key, "User")
        $env:MINIRAG_API_KEY = $key
        $r = Invoke-Api GET "/api/v1/nlp/index/info/$Project"
        Write-Host "API key saved for your Windows user (length $($key.Length)). Test call -> HTTP $($r.Code)" -ForegroundColor Green
    }
    "list" { Show-Files }
    "info" {
        $r = Invoke-Api GET "/api/v1/nlp/index/info/$Project"
        $r.Body | ConvertTo-Json -Depth 5
    }
    "upload" {
        if (-not $Args2) { throw "Give one or more file paths." }
        if ($Title -and $Args2.Count -gt 1) { throw "-Title works with one file at a time." }
        foreach ($f in $Args2) {
            $p = (Resolve-Path $f).Path
            $r = Invoke-Api POST "/api/v1/data/upload/$Project" -UploadFile $p -UploadTitle $Title
            if ($r.Code -eq 200) { Write-Host "uploaded  $(Split-Path $p -Leaf)  (asset_id $($r.Body.file_id))" -ForegroundColor Green }
            else { Write-Host "FAILED    $(Split-Path $p -Leaf): $($r.Body.signal)" -ForegroundColor Red }
        }
        Write-Host ""
        if ($NoRebuild) { Write-Host "Skipped indexing (-NoRebuild). Run 'rebuild' when all files are uploaded." -ForegroundColor Yellow }
        else { Invoke-Rebuild }
        Show-Files
    }
    "delete" {
        if (-not $Args2) { throw "Give the asset_id (see: list)." }
        $id = [int]$Args2[0]
        $file = (Invoke-Api GET "/api/v1/data/files/$Project").Body.files | Where-Object { $_.asset_id -eq $id }
        if (-not $file) { throw "No file with asset_id $id in project $Project." }
        $answer = Read-Host "Delete '$($file.file_name)' and its $($file.chunks) chunks from project ${Project}? This cannot be undone. Type yes"
        if ($answer -ne "yes") { Write-Host "Cancelled."; return }
        $r = Invoke-Api DELETE "/api/v1/data/delete/$($Project)?asset_id=$id"
        Write-Host "deleted: $($r.Body.deleted_assets) file, $($r.Body.deleted_chunks) chunks (their vectors too)" -ForegroundColor Green
        Show-Files
    }
    "rebuild" { Invoke-Rebuild; Show-Files }
    "ui" {
        # Streamlit runs on this laptop and sends every question to the server.
        $py = Join-Path $env:USERPROFILE "miniconda3\envs\mini-rag-app\python.exe"
        if (-not (Test-Path $py)) { throw "Python environment not found: $py" }
        $env:MINIRAG_API_KEY = Get-ApiKey
        $env:MINIRAG_API_URL = $BaseUrl
        $env:MINIRAG_PROJECT_ID = "$Project"
        Write-Host "Opening http://localhost:8501 (project $Project, server $BaseUrl). Press Ctrl+C here to stop it." -ForegroundColor Cyan
        # headless: skip Streamlit's first-run e-mail question; open the page ourselves once it is up
        Start-Job { Start-Sleep -Seconds 4; Start-Process "http://localhost:8501" } | Out-Null
        & $py -m streamlit run (Join-Path $PSScriptRoot "..\src\app.py") --server.port 8501 --server.headless true --browser.gatherUsageStats false
    }
    "ask" {
        if (-not $Args2) { throw "Write a question in quotes." }
        $r = Invoke-Api POST "/api/v1/nlp/index/answer/$Project" @{ text = ($Args2 -join " "); limit = 5 }
        if ($r.Code -ne 200) { throw "Failed ($($r.Code)): $($r.Body | ConvertTo-Json -Compress)" }
        Write-Host ""
        Write-Host $r.Body.answer
        Write-Host ""
        Write-Host "Sources:" -ForegroundColor DarkGray
        foreach ($s in $r.Body.sources) {
            $page = if ($s.page_start) { if ($s.page_end -and $s.page_end -ne $s.page_start) { " p.$($s.page_start)-$($s.page_end)" } else { " p.$($s.page_start)" } } else { "" }
            Write-Host ("  {0}. {1}{2}  (score {3})" -f $s.rank, $s.file_name, $page, $s.score) -ForegroundColor DarkGray
        }
    }
}
