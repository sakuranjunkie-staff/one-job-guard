# Example tests for the PowerShell judge.
# Run:  pwsh -NoProfile -File tests/test_ps_judge.ps1
# Exit code 1 if any case is judged wrong.
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
. (Join-Path $PSScriptRoot '..\plugins\one-job-guard\scripts\one_job_ps_lib.ps1')

$nl = "`n"
# (command, should be denied)
$cases = @(
    # --- deny: chains and multi-statement commands ---
    @('Get-ChildItem; Get-Date', $true),
    @("Get-ChildItem${nl}Get-Date", $true),
    @('git status && git log -1', $true),
    @('Test-Path x || Write-Output no', $true),
    @('foreach ($f in 1..3) { Write-Output $f; Write-Output done }', $true),
    @('Get-ChildItem | ForEach-Object { $a = $_.Name; Write-Output $a }', $true),
    @('Write-Output $(Get-Date; Get-Location)', $true),
    # --- deny: multi-line code inside the command ---
    @("python -c `"import os${nl}print(1)`"", $true),
    @("uv run --project tools python -I -c `"${nl}import os${nl}print(1)`"", $true),
    @('python -Ic "a`nb"', $true),
    @('node --eval "a`nb"', $true),
    # --- deny: scripts piped into an interpreter ---
    @("@'${nl}print(1)${nl}'@ | python -", $true),
    @('"print(1)`nprint(2)" | python -', $true),
    # --- deny: chains hidden inside another shell's string ---
    @('pwsh -NoProfile -c "Get-Date; Get-Location"', $true),
    @('Invoke-Expression "Get-Date; Get-Location"', $true),
    @('iex "Get-Date; Get-Location"', $true),
    @('bash -c "cd x && make"', $true),
    @('cmd /c "cd x && dir"', $true),
    @('pwsh -EncodedCommand AAAA', $true),
    @('powershell -enc AAAA', $true),
    @('Start-Process pwsh -ArgumentList "-c","Get-Date; Get-Location"', $true),
    @('Start-Process cmd -ArgumentList "/c cd x && dir"', $true),
    @("Start-Process -FilePath pwsh -ArgumentList '-Command','Get-Date; Get-Location'", $true),
    # --- deny: nesting too deep to inspect ---
    @("iex 'iex ''iex ''''iex x'''''''", $true),
    # --- allow ---
    @("iex 'iex ''iex x'''", $false),
    @("Start-Process -FilePath python -ArgumentList 'scripts/x.py'", $false),
    @('git status', $false),
    @('git commit -m "a && b; c"', $false),
    @("git commit -m @'${nl}fix: a; b && c${nl}'@", $false),
    @("@'${nl}a${nl}b${nl}'@ | git -C repos/node commit -F -", $false),
    @("@'${nl}python${nl}'@ | Select-String python", $false),
    @("@{${nl} a = 1${nl} b = 2${nl}} | ConvertTo-Json | python scripts/x.py", $false),
    @("git -C repos/node commit -m x -c `"a${nl}b`"", $false),
    @("Get-ChildItem ``${nl}  logs", $false),
    @('Get-ChildItem logs | Select-Object -First 5', $false),
    @('python -c "print(1)"', $false),
    @('try { Remove-Item x -ErrorAction Stop } catch {}', $false),
    @('if (-not (Test-Path p)) { New-Item -ItemType File p }', $false),
    @('Measure-Command { uv run python scripts/x.py } | Select-Object TotalMilliseconds', $false),
    @('& "scripts\start_daemon.ps1"', $false),
    @('Start-Process python -ArgumentList "scripts/x.py"', $false),
    @('pwsh -NoProfile -File scripts\x.ps1', $false),
    @('Get-ChildItem | Where-Object { $_.Length -gt 0 } | ForEach-Object { $_.Name }', $false),
    @('# comment', $false)
)

$bad = 0
foreach ($c in $cases) {
    $r = Test-OneJob $c[0]
    $got = $null -ne $r
    if ($got -ne $c[1]) {
        $bad++
        $show = ($c[0] -replace "`n", '\n')
        Write-Output ("WRONG {0} {1} | {2}" -f $(if ($got) { 'deny' } else { 'allow' }), $show, $r)
    }
}
Write-Output ("wrong: {0} / {1}" -f $bad, $cases.Count)
if ($bad) { exit 1 }
