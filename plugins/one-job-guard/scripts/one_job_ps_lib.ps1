# Decide whether a PowerShell command breaks the "one job per tool call" rule.
# Test-OneJob $cmd -> $null (allow) or a reason string (deny).
# Parsed with PowerShell's own parser, so ; and && inside quotes are told apart.
# Kept in line with the Bash judge (one_job_bash.py):
#   statement count (top level, { }, $( )) / && and || / multi-line code handed to an
#   interpreter in command position / inner strings of pwsh -c, iex, bash -c, cmd /c,
#   Start-Process / -EncodedCommand / a pipe into an interpreter that has no script file

using namespace System.Management.Automation.Language

$script:Shells = @('bash', 'sh', 'zsh', 'dash', 'ksh')
$script:Interp = @('python', 'python3', 'py', 'node', 'deno', 'ruby', 'perl', 'php', 'pwsh', 'powershell', 'cmd') + $script:Shells
$script:UvValueOpts = @('--project', '--with', '--python', '-p', '--directory', '--with-requirements', '--index', '--extra', '--group', '--env-file', '-w', '--from')
$script:PwshValueOpts = @('-executionpolicy', '-ex', '-ep', '-windowstyle', '-w', '-outputformat', '-of', '-inputformat', '-if', '-workingdirectory', '-wd', '-settingsfile', '-configurationname', '-custompipename')
$script:PyValueOpts = @('-X', '-W')
$script:MaxDepth = 3

function Get-BaseName([string]$w) {
    $b = ($w.Trim("'", '"') -replace '\\', '/').Split('/')[-1].ToLower()
    if ($b.EndsWith('.exe')) { $b = $b.Substring(0, $b.Length - 4) }
    return $b
}

function Get-ElementText($e) {
    # Strings give their unquoted value; everything else its text as written.
    if ($e -is [StringConstantExpressionAst] -or $e -is [ExpandableStringExpressionAst]) { return [string]$e.Value }
    return $e.Extent.Text
}

function Test-Multiline($e, [string]$text) {
    # A real newline, or a `n escape inside a double-quoted string.
    return ($text -match "`n") -or ($e -is [ExpandableStringExpressionAst] -and $e.Extent.Text -match '`n')
}

function Get-ProgramPositions($words) {
    # Indexes of words in command position (the first word, and after `uv run` / `wsl`).
    $pos = New-Object System.Collections.Generic.List[int]
    $i = 0
    while ($i -lt $words.Count) {
        $pos.Add($i)
        $b = Get-BaseName $words[$i]
        $j = $i + 1
        if ($b -eq 'uv') {
            if ($j -lt $words.Count -and $words[$j] -eq 'run') { $j++ } else { break }
        } elseif ($b -ne 'wsl') { break }
        while ($j -lt $words.Count) {
            $w = $words[$j]
            if ($b -eq 'uv' -and $script:UvValueOpts -contains $w) { $j += 2 }
            elseif ($w.StartsWith('-')) { $j++ }
            else { break }
        }
        if ($j -ge $words.Count) { break }
        $i = $j
    }
    return $pos
}

function Test-CodeFlag([string]$interp, [string]$flag) {
    $f = $flag.ToLower()
    if (@('python', 'python3', 'py') -contains $interp) { return $f -match '^-[a-z]*c$' }
    if ($script:Shells -contains $interp) { return $f -match '^-[a-z]*c[a-z]*$' }
    if (@('node', 'deno') -contains $interp) { return @('-e', '--eval', '-p', '--print') -contains $f }
    if ($interp -eq 'perl') { return $f -match '^-[a-z]*e$' }
    if ($interp -eq 'ruby') { return $f -eq '-e' }
    if ($interp -eq 'php') { return $f -eq '-r' }
    if (@('pwsh', 'powershell') -contains $interp) { return $f.Length -ge 2 -and '-command'.StartsWith($f) }
    if ($interp -eq 'cmd') { return @('/c', '/k') -contains $f }
    return $false
}

function Test-EncodedFlag([string]$interp, [string]$flag) {
    $f = $flag.ToLower()
    return (@('pwsh', 'powershell') -contains $interp) -and (@('-e', '-ec') -contains $f -or ($f.Length -ge 4 -and '-encodedcommand'.StartsWith($f)))
}

# Read the words after an interpreter.
# Returns @{ Code = string or $null; CodeEl = AST node; Script = has a script file; Encoded = uninspectable flag }
function Get-InterpArgs([string]$interp, $words, $els, [int]$start) {
    $j = $start
    while ($j -lt $words.Count) {
        $a = $words[$j]
        if (Test-EncodedFlag $interp $a) { return @{ Encoded = $true } }
        if (Test-CodeFlag $interp $a) {
            if ($interp -eq 'cmd') { return @{ Code = ($words[($j + 1)..($words.Count - 1)] -join ' '); CodeEl = $null } }
            if ($j + 1 -lt $words.Count) { return @{ Code = $words[$j + 1]; CodeEl = $els[$j + 1] } }
            return @{ Code = ''; CodeEl = $null }
        }
        if ((@('python', 'python3', 'py') -contains $interp) -and $script:PyValueOpts -contains $a) { $j += 2; continue }
        if ((@('pwsh', 'powershell') -contains $interp) -and $script:PwshValueOpts -contains $a.ToLower()) { $j += 2; continue }
        if ($a -eq '-') { return @{ Script = $false } }
        if ((@('pwsh', 'powershell') -contains $interp) -and (@('-file', '-f') -contains $a.ToLower())) { return @{ Script = $true } }
        if ((@('python', 'python3', 'py') -contains $interp) -and $a -eq '-m') { return @{ Script = $true } }
        if (-not $a.StartsWith('-') -and -not ($interp -eq 'cmd' -and $a.StartsWith('/'))) { return @{ Script = $true } }
        $j++
    }
    return @{ Script = $false }
}

function Test-InnerChained([string]$interp, [string]$code, [int]$depth) {
    if (@('pwsh', 'powershell') -contains $interp) {
        if ($depth -ge $script:MaxDepth) { return 'pwsh -c / iex nested too deep to inspect / pwsh -c や iex の入れ子が深すぎて、中身を確かめられない' }  # what cannot be inspected is not allowed
        $r = Test-OneJob $code ($depth + 1)
        if ($r) { return "inside $interp -Command / $interp -Command の中身: $r" }
    } elseif ($script:Shells -contains $interp) {
        if ($code -match ';|&&|\|\||\n') { return "$interp -c string chained with ; && || or newline / $interp -c の中身をつないでいる" }
    } elseif ($interp -eq 'cmd') {
        if ($code -match '&|\|\||\n') { return 'cmd /c string chained with & && || / cmd /c の中身をつないでいる' }
    }
    return $null
}

function Test-FedFromPipe($cmdAst) {
    $p = $cmdAst.Parent
    return ($p -is [PipelineAst]) -and ($p.PipelineElements.Count -gt 1) -and ($p.PipelineElements[0] -ne $cmdAst)
}

function Test-Command($c, [int]$depth) {
    $els = @($c.CommandElements)
    $words = @($els | ForEach-Object { Get-ElementText $_ })
    if ($words.Count -eq 0) { return $null }
    $name = Get-BaseName $words[0]
    if (@('invoke-expression', 'iex') -contains $name) {
        if ($depth -ge $script:MaxDepth) { return 'pwsh -c / iex nested too deep to inspect / pwsh -c や iex の入れ子が深すぎて、中身を確かめられない' }
        $arg =@($els | Select-Object -Skip 1 | Where-Object { $_ -is [StringConstantExpressionAst] -or $_ -is [ExpandableStringExpressionAst] })
        foreach ($s in $arg) {
            $r = Test-OneJob ([string]$s.Value) ($depth + 1)
            if ($r) { return "inside Invoke-Expression / Invoke-Expression の中身: $r" }
        }
    }
    if (@('start-process', 'saps', 'start') -contains $name -and $words.Count -ge 2) {
        # Look at every argument instead of relying on position, so the named form
        # (-FilePath pwsh) is caught too. Deny if any argument is an interpreter and
        # any argument contains a chain operator or a newline.
        $rest = @($els | Select-Object -Skip 1)
        $target = @($rest | Where-Object { $script:Interp -contains (Get-BaseName (Get-ElementText $_)) } | Select-Object -First 1)
        $argText = ($rest | ForEach-Object { $_.Extent.Text }) -join ' '
        if ($target.Count -gt 0 -and $argText -match ';|&&|\|\||&|`n|\n') {
            $t = Get-BaseName (Get-ElementText $target[0])
            return "Start-Process hands a chained string to $t / Start-Process で $t に、つないだ中身を渡している"
        }
    }
    foreach ($p in (Get-ProgramPositions $words)) {
        $interp = Get-BaseName $words[$p]
        if ($script:Interp -notcontains $interp) { continue }
        $info = Get-InterpArgs $interp $words $els ($p + 1)
        if ($info.Encoded) { return '-EncodedCommand cannot be inspected / 中身の読めない -EncodedCommand を撃っている' }
        if ($null -ne $info.Code) {
            $r = Test-InnerChained $interp $info.Code $depth
            if ($r) { return $r }
            if (Test-Multiline $info.CodeEl $info.Code) { return 'multi-line script written inside the command / コマンドの中に複数行のスクリプトを書いている' }
        } elseif (-not $info.Script -and (Test-FedFromPipe $c)) {
            return 'script piped into an interpreter / パイプで解釈器へスクリプトを流している'
        }
    }
    return $null
}

function Test-OneJob([string]$cmd, [int]$depth = 0) {
    if ([string]::IsNullOrWhiteSpace($cmd)) { return $null }
    $tokens = $null; $errors = $null
    $ast = [Parser]::ParseInput($cmd, [ref]$tokens, [ref]$errors)
    if ($errors -and $errors.Count -gt 0) { return $null }  # unparsable input cannot run anyway: allow

    $top = 0
    foreach ($blk in @($ast.BeginBlock, $ast.ProcessBlock, $ast.EndBlock)) {
        if ($blk) { $top += $blk.Statements.Count }
    }
    if ($top -gt 1) { return 'two or more commands in one call (; / newline) / コマンドを二つ以上並べている' }

    if ($ast.Find({ param($n) $n -is [PipelineChainAst] }, $true)) { return 'chained with && or || / && または || でつないでいる' }

    $blocks = $ast.FindAll({ param($n)
        ($n -is [StatementBlockAst] -or ($n -is [NamedBlockAst] -and $n.Parent -ne $ast)) -and $n.Statements.Count -gt 1 }, $true)
    if (@($blocks).Count -gt 0) { return 'two or more statements inside { } or $( ) / { } や $( ) の中に文を二つ以上並べている' }

    foreach ($c in $ast.FindAll({ param($n) $n -is [CommandAst] }, $true)) {
        $r = Test-Command $c $depth
        if ($r) { return $r }
    }
    return $null
}
