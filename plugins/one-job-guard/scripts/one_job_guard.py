# /// script
# requires-python = ">=3.10"
# dependencies = ["tree-sitter>=0.25", "tree-sitter-bash>=0.25"]
# ///
"""PreToolUse hook (Bash): deny commands that break "one job per tool call".

The decision is made by one_job_bash.judge. On deny it prints the
PreToolUse JSON. Any internal error prints nothing (fail-open), so a broken
hook never blocks work.
"""
import sys, json, os

HINT = ("Split it into single-purpose calls, one job each. If you need a script, "
        "write it to a file first, then run the file (the working directory persists "
        "between calls: point at paths instead of cd). Pipe-only filters (|) are allowed. "
        "/ 一呼び出し一仕事に割って撃ち直せ。スクリプトが要るならファイルに書いてから撃て"
        "（作業場所は呼び出しをまたいで引き継がれる。cd でなくパスで指せ）。"
        "パイプ（|）だけの絞り込みは通る。")


def main():
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "ignore"))
    if data.get("tool_name") != "Bash":
        return
    cmd = (data.get("tool_input") or {}).get("command")
    if not isinstance(cmd, str) or not cmd:
        return
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from one_job_bash import judge
    reason = judge(cmd)
    if not reason:
        return
    out = {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": "one-job-guard: %s. %s" % (reason, HINT),
    }}
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))


try:
    main()
except Exception:
    pass  # fail-open
