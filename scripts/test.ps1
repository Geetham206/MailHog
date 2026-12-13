<#
.SYNOPSIS
  Run Resolve's test layers and evals inside the test-runner container on the compose network.

.EXAMPLE
  scripts\test.ps1 test-unit          # Layer 1 sandbox ground truth + Layer 2 unit + eval scorer tests
  scripts\test.ps1 test-integration   # Layer 3 API + Layer 4 failure injection (restarts postgres/gitea briefly)
  scripts\test.ps1 test-e2e           # Layer 6 scenarios on the live stack (demo reset!; stops the worker meanwhile)
  scripts\test.ps1 evals              # Layer 5, scripted mode (no cost)
  scripts\test.ps1 evals -Llm real -Repeat 3          # Layer 5 with the Claude API (costs money)
  scripts\test.ps1 test-web           # web unit tests (node:test)
  scripts\test.ps1 all                # test-unit, test-integration, evals, test-web (not e2e)

  Needs the stack up (docker compose -f infra/docker-compose.yml up -d) and Docker Desktop on PATH.
#>
param(
  [Parameter(Position = 0)]
  [ValidateSet("test-unit", "test-integration", "test-e2e", "evals", "test-web", "all")]
  [string]$Target = "all",
  [ValidateSet("scripted", "real")] [string]$Llm = "scripted",
  [string]$Suite = "all",
  [int]$Repeat = 3
)
# Native tools log to stderr; Windows PowerShell 5.1 would turn that into errors under "Stop", so failures
# are detected from $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"
$Repo = (Resolve-Path "$PSScriptRoot\..").Path -replace '\\', '/'
$Compose = "$Repo/infra/docker-compose.yml"
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
  $env:PATH += ";C:\Program Files\Docker\Docker\resources\bin"
}

# docker --env-file does not strip inline comments: write a cleaned copy (never printed).
$EnvFile = Join-Path $env:TEMP "resolve-test.env"
Get-Content "$Repo/infra/.env" | Where-Object { $_ -match '^\s*[A-Za-z_][A-Za-z0-9_]*=' } |
  ForEach-Object { ($_ -replace '\s+#.*$', '').Trim() } | Set-Content -Encoding ascii $EnvFile

function Invoke-Runner([string[]]$Extra, [string[]]$Cmd) {
  $base = @("run", "--rm", "--network", "resolve_default", "--env-file", $EnvFile,
    "-e", "TEST_DATABASE_URL=postgresql+psycopg://resolve:resolve@postgres:5432/resolve_test",
    "-e", "HOST_REPO=$Repo",
    "-v", "${Repo}:/src", "-v", "/var/run/docker.sock:/var/run/docker.sock",
    "-v", "resolve_secrets:/data/secrets:ro", "-v", "resolve_collectpro_logs:/data/collectpro/logs:ro",
    "-v", "resolve_workspaces:/workspaces")
  & docker @($base + $Extra + @("resolve-tests:latest") + $Cmd)
  if ($LASTEXITCODE -ne 0) { throw "failed: $($Cmd -join ' ')" }
}

function Initialize-Runner {
  docker build -q -t resolve-tests:latest -f "$Repo/tests/Dockerfile" $Repo | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "building the test-runner image failed" }
  Invoke-Runner @("--entrypoint", "python") @("-m", "tests.setup_test_db")
}

function Test-Unit { Invoke-Runner @() @("tests/sandbox", "tests/unit", "tests/evals", "-q") }
function Test-Integration { Invoke-Runner @() @("tests/integration", "tests/resilience", "-q") }
function Test-Web {
  docker run --rm -v "$Repo/web:/w" -w /w node:22-alpine node --experimental-strip-types --test src/lib/approvalPayload.test.ts
  if ($LASTEXITCODE -ne 0) { throw "web tests failed" }
}
function Test-E2E {
  Write-Host "Layer 6 runs demo reset on the live stack and stops the worker while it runs."
  docker compose -f $Compose stop worker | Out-Null
  try { Invoke-Runner @("-e", "USE_LIVE_DB=1") @("tests/e2e", "-q") }
  finally { docker compose -f $Compose start worker | Out-Null }
}
function Invoke-Evals {
  Invoke-Runner @("--entrypoint", "python") @("-m", "evals.run", "--suite", $Suite, "--llm", $Llm, "--repeat", "$Repeat")
  Invoke-Runner @("--entrypoint", "python") @("-m", "evals.judges.calibrate", "--llm", $Llm)
}

Initialize-Runner
switch ($Target) {
  "test-unit" { Test-Unit }
  "test-integration" { Test-Integration }
  "test-e2e" { Test-E2E }
  "evals" { Invoke-Evals }
  "test-web" { Test-Web }
  "all" { Test-Unit; Test-Integration; Invoke-Evals; Test-Web }
}
