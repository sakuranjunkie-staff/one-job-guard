# PreToolUse hook (PowerShell): deny commands that break "one job per tool call".
# The decision is made by Test-OneJob in one_job_ps_lib.ps1. On deny it prints the
# PreToolUse JSON. Any internal error prints nothing (fail-open), so a broken hook
# never blocks work.
try {
  [Console]::InputEncoding = [System.Text.Encoding]::UTF8
  $j = [Console]::In.ReadToEnd() | ConvertFrom-Json
  if ($j.tool_name -ne 'PowerShell') { exit 0 }
  $cmd = [string]$j.tool_input.command
  if (-not $cmd) { exit 0 }
  . (Join-Path $PSScriptRoot 'one_job_ps_lib.ps1')
  $reason = Test-OneJob $cmd
  if (-not $reason) { exit 0 }
  $hint = 'Split it into single-purpose calls, one job each. If you need a script, write it to a .ps1 file first, then run the file (the working directory persists between calls: point at paths instead of cd). Pipe-only filters (|) are allowed. If the split calls do not depend on each other, issue them together in one response (the conversation is re-read once per response, so batching them costs a single re-read). / 一呼び出し一仕事に割って撃ち直せ。スクリプトが要るならファイル（.ps1）に書いてから撃て（作業場所は呼び出しをまたいで引き継がれる。cd でなくパスで指せ）。パイプ（|）だけの絞り込みは通る。割った物が互いに関係しないなら、一つの応答に並べて撃て（会話の読み直しは応答一回ごとなので、並べれば一回で済む）。'
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  @{ hookSpecificOutput = @{
      hookEventName = 'PreToolUse'
      permissionDecision = 'deny'
      permissionDecisionReason = "one-job-guard: $reason. $hint"
  } } | ConvertTo-Json -Depth 3 -Compress
} catch { exit 0 }
