# one-job-guard

日本語版: [README.ja.md](README.ja.md)

A Claude Code plugin that denies Bash and PowerShell tool calls that do more than one job.
A call that chains commands (`&&`, `||`, `;`, newlines), hides several statements in a loop or `$( )`, or writes a multi-line script inside the command is denied with instructions to split it.
The model then runs one job per call and gets each result back before it decides the next step.

## Why deny chained calls

When several jobs run in one call, the model sees only the combined output after all of them have run.
The step that went wrong is easy to miss, because the call as a whole still reports success when the last command succeeds.
In the case that led to this plugin, two downloads were joined with `&&`; one of them saved an HTML error page instead of the file, and the chain was reported as a success.

Splitting the call does not by itself make the model read the result (`curl` exits 0 on an error page either way).
What it changes is the order of events: every job ends the model's turn, so the result is in front of the model before the next command is written.
Writing "one job per call" as an instruction was not enough in practice; the rule was broken several times in one session, which is why this is a hook that denies rather than a reminder.

## What it denies and what it allows

| Denied | Allowed |
|---|---|
| `cd x && make`, `a \|\| b`, `a; b`, two commands on two lines, `a & b` | Pipe-only filters: `grep x f \| wc -l` |
| Two or more statements inside a loop, `if`/`else`, `case`, `{ }`, `( )`, `$( )`, backticks, `<( )` | `&&` or `;` inside quotes: `git commit -m "a && b"`, sed scripts, SQL |
| Multi-line code inside the command: `python -c "..."` with newlines, `node -e`, `perl -e`, `php -r`, `$'a\nb'` | One-line `python -c "..."` |
| A script fed to an interpreter by heredoc, multi-line here-string or pipe: `python - <<'EOF'`, `cat <<EOF \| python`, `@'..'@ \| python -` | Writing a file with a heredoc: `cat > notes.md <<'EOF'` |
| A chain hidden in another shell's string: `bash -c`, `bash -lc`, `eval`, `pwsh -Command`, `cmd /c`, `iex`, `Start-Process pwsh -ArgumentList`, also after `env`, `uv run`, `wsl`, `xargs`, `find -exec` | Commit messages via heredoc: `git commit -F - <<'EOF'`, `git commit -m "$(cat <<'EOF' ...)"` |
| `pwsh -EncodedCommand` (the content cannot be inspected) | Data piped into a script file: `cat data \| python tool.py`, `python tool.py <<'EOF'` |
| | `try { one statement } catch {}`, a loop whose body is one statement |

Interpreters are recognized only in command position (the first word, or the word after a launcher such as `uv run` or `env`).
A folder named `node` or `sh` in an argument does not count.

Bash commands are parsed with [tree-sitter-bash](https://github.com/tree-sitter/tree-sitter-bash) and PowerShell commands with PowerShell's own parser, so an operator is told apart from the same characters inside a quoted argument.
If the hook itself fails for any reason, it prints nothing and the call goes through (fail-open), so a broken hook never stops work.

## Benefits

- **Each result is seen before the next step.** A failure surfaces at the step that failed, instead of being buried under the output of later commands.
- **Throwaway scripts move into files.** A multi-line script cannot be written inside the command, so it goes into a file first; the file can be read, fixed and run again instead of being regenerated from scratch.
- **Quoted text is not a false alarm.** A real parser is used, so `&&` in a commit message or `;` in a sed script passes.
- **The common wrappers are closed.** Chains inside `bash -c`, `eval`, `pwsh -Command`, `cmd /c`, `Invoke-Expression` and `Start-Process` are inspected too, so the easy ways to slip a chain past the rule are denied.

## Costs and limits

- **More tool calls, and more re-reads of the conversation.** The whole context is re-read (from the prompt cache) once per model response, not once per tool call. Split calls that do not depend on each other can go out together in one response and share a single re-read; in one measured session, 249 tool calls went out in 152 responses, which saved 97 re-reads. Calls where each step needs the previous result still cost one response per step. Measured partway through the same session (at 89 responses), the context read per response grew from about 30,000 to about 240,000 tokens; by then the session had read about 16 million cached tokens in total, against about 63,000 output tokens. A long chained command costs a few hundred output tokens, so in raw token count one extra response is far more expensive than writing the chain. Whether fewer failures and re-runs pay this back has not been measured yet. Keeping sessions short makes each extra response cheaper.
- **Many calls get denied at first.** Replaying the author's own last 7 days of commands, the hook would have denied 1,147 of 3,896 Bash calls (29%) and 349 of 1,094 PowerShell calls (32%). Each denial costs one retry until the model adapts.
- **Latency on every call.** About 0.4 s per Bash call when run through `uv run --script` (warm cache; the first run also installs the parser), and about 0.45 s per PowerShell call, mostly `pwsh` start-up.
- **Some inner strings are judged by pattern, not parsed.** `pwsh -Command`, `cmd /c` and (from PowerShell) `bash -c` strings are denied if they contain `;`, `&&`, `||`, `&` or a newline, even inside quotes within that string.
- **It is a guardrail, not a sandbox.** Commands sent to another machine (`ssh host '...'`) are not inspected, and a newline built by an expression (`"a" + [char]10 + "b"`) is not detected. A model set on getting around the rule can still find a way; the hook closes the common ones.
- **Tested on Windows only** (Git Bash and PowerShell 7 under Claude Code). The Bash judge has no Windows-specific logic, but it has not been run on Linux or macOS.

## Install

```
/plugin marketplace add sakuranjunkie-staff/one-job-guard
/plugin install one-job-guard@one-job-guard
```

## Requirements

- [uv](https://docs.astral.sh/uv/) on PATH. The Bash hook runs with `uv run --script`, which installs `tree-sitter` and `tree-sitter-bash` into a cached environment on first use.
- PowerShell 7 (`pwsh`) on PATH for the PowerShell hook (the `PowerShell` tool exists on Windows).

## Tests

```
uv run --with tree-sitter --with tree-sitter-bash python tests/test_bash_judge.py
pwsh -NoProfile -File tests/test_ps_judge.ps1
```

75 Bash and 44 PowerShell examples. Each script exits with 1 if any example is judged wrong.

## License

MIT
