# Runs the equivalence tests of znhd0x7/nasc-thesis (app/tests) against THIS repo's nasc_ci/ copy.
# The tests check that nasc_ci decides exactly as the thesis simulator src/nasc_sim.py.
# Usage (PowerShell, from anywhere):
#   .\scripts\run_thesis_tests.ps1 -Thesis C:\Users\znhd0\thesis\nasc-thesis
# test_case_study_same_as_nasc_sim.py is left out: it checks the case-study repository's OWN nasc_ci copy and
# first requires app/nasc_ci to be byte-identical to it, which this copy is not (equation-number comments).
# scripts/check_core_identical.py shows the code is unchanged.
# Expected last line: "29 passed" (32 in nasc-thesis minus the 3 case-study tests).
param(
    [Parameter(Mandatory = $true)][string]$Thesis,
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = Join-Path $Thesis ".venv\Scripts\python.exe" }
$work = Join-Path ([System.IO.Path]::GetTempPath()) ("nasc-ci-thesis-tests-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Force (Join-Path $work "app") | Out-Null
# app/nasc_ci = this repo's copy; app/tests, app/demo and src/ come from the thesis repo
Copy-Item (Join-Path $repo "nasc_ci") (Join-Path $work "app\nasc_ci") -Recurse
Copy-Item (Join-Path $Thesis "app\tests") (Join-Path $work "app\tests") -Recurse
Copy-Item (Join-Path $Thesis "app\demo") (Join-Path $work "app\demo") -Recurse
Copy-Item (Join-Path $Thesis "src") (Join-Path $work "src") -Recurse
Get-ChildItem $work -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Push-Location $work
try { & $Python -m pytest -q -rs -p no:cacheprovider app/tests --ignore=app/tests/test_case_study_same_as_nasc_sim.py; $code = $LASTEXITCODE }
finally { Pop-Location; Remove-Item $work -Recurse -Force }
exit $code
