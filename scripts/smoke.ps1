param(
    [string]$BaseUrl = "http://127.0.0.1:8011",
    [string]$Username = $env:SMOKE_USERNAME,
    [string]$Password = $env:SMOKE_PASSWORD
)

$ErrorActionPreference = "Stop"

if (-not $Username -or -not $Password) {
    throw "Set SMOKE_USERNAME and SMOKE_PASSWORD before running the smoke test."
}

$health = Invoke-RestMethod -Uri "$BaseUrl/health" -TimeoutSec 15
if ($health.status -ne "ok") {
    throw "Health check failed: $($health.status)"
}

$loginBody = @{ username = $Username; password = $Password } | ConvertTo-Json
$login = Invoke-RestMethod `
    -Method Post `
    -Uri "$BaseUrl/api/v1/auth/login" `
    -ContentType "application/json" `
    -Body $loginBody `
    -TimeoutSec 15

$headers = @{ Authorization = "Bearer $($login.access_token)" }
$summary = Invoke-RestMethod `
    -Uri "$BaseUrl/api/v1/dashboard/summary" `
    -Headers $headers `
    -TimeoutSec 15

$documents = Invoke-RestMethod `
    -Uri "$BaseUrl/api/v1/knowledge/documents?page=1&page_size=10" `
    -Headers $headers `
    -TimeoutSec 15

$lots = Invoke-RestMethod `
    -Uri "$BaseUrl/api/v1/lots?page=1&page_size=10" `
    -Headers $headers `
    -TimeoutSec 15

$evaluations = Invoke-RestMethod `
    -Uri "$BaseUrl/api/v1/evaluations/runs?page=1&page_size=5" `
    -Headers $headers `
    -TimeoutSec 15

[pscustomobject]@{
    Health = $health.status
    User = $login.user.username
    Role = $login.user.role
    Lots = $summary.lots_total
    Documents = $documents.total
    LotPageItems = $lots.items.Count
    EvaluationRuns = $evaluations.total
} | Format-List

Write-Host "Smoke test passed."
