"""Example tests for the Bash judge.

Run:  uv run --with tree-sitter --with tree-sitter-bash python tests/test_bash_judge.py
Exit code 1 if any case is judged wrong.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "plugins", "one-job-guard", "scripts"))
from one_job_bash import judge  # noqa: E402

# (command, should be denied)
CASES = [
    # --- deny: chains and multi-statement commands ---
    ("cd tools && uv run python x.py", True),
    ("curl a -o x; curl b -o y", True),
    ("mkdir x || echo fail", True),
    ("ls\npwd", True),
    ("sleep 5 & echo hi", True),
    ("grep a f | wc -l && echo done", True),
    ("for f in *.png; do echo $f; rm $f; done", True),
    ("(cd x; make)", True),
    ("if true; then echo a; rm x; fi", True),
    ("if make; then echo ok; else echo a; echo b; fi", True),
    ("case x in a) echo 1; echo 2;; esac", True),
    ("while a; b; do c; done", True),
    ("echo $(cd x; make)", True),
    ("echo `cd x; make`", True),
    ("X=$(cd x; make)", True),
    ("diff <(cd x; ls) y", True),
    # --- deny: multi-line code inside the command ---
    ("python -c \"import os\nprint(os.getcwd())\"", True),
    ("uv run --project tools python -I -c \"\nimport os\nprint(1)\"", True),
    ("node -e \"a=1\nconsole.log(a)\"", True),
    ("python -Ic \"a\nb\"", True),
    ("node --eval \"a\nb\"", True),
    ("perl -ne 'a\nb'", True),
    ("php -r 'a\nb'", True),
    ("python -c $'a\\nb'", True),
    # --- deny: scripts fed to an interpreter by heredoc, here-string or pipe ---
    ("python - <<'EOF'\nprint(1)\nEOF", True),
    ("uv run python - <<'EOF'\nprint(1)\nEOF", True),
    ("uv run --project tools --with scipy python -I -X utf8 - <<'EOF'\nprint(1)\nEOF", True),
    ("cat <<'EOF' | python\nprint(1)\nEOF", True),
    ("cat <<'EOF' | tee x.py | python\nprint(1)\nEOF", True),
    ("{ python -; } <<'EOF'\nprint(1)\nEOF", True),
    ("(python -) <<'EOF'\nprint(1)\nEOF", True),
    ("python - <<< \"a\nb\"", True),
    ("echo 'cd x && make' | bash", True),
    ("printf 'a\\nb\\n' | python", True),
    # --- deny: chains hidden inside another shell's string ---
    ("bash -c \"cd x && make\"", True),
    ("bash -lc \"cd x && make\"", True),
    ("env bash -c \"cd x && make\"", True),
    ("uv run bash -c \"cd x && make\"", True),
    ("wsl bash -c 'cd x && make'", True),
    ("find . -exec sh -c 'a && b' \\;", True),
    ("xargs -I{} sh -c 'a; b'", True),
    ("eval \"cd x && make\"", True),
    ("cmd /c \"cd x && dir\"", True),
    ("cmd.exe //c \"cd x && dir\"", True),
    ("pwsh -Command \"cd x; ls\"", True),
    ("pwsh -ExecutionPolicy Bypass -Command \"a; b\"", True),
    ("pwsh -EncodedCommand AAAA", True),
    # --- deny: nesting too deep to inspect ---
    ("eval eval eval eval ls", True),
    ("eval eval eval bash -c ls", True),
    # --- allow ---
    ("eval eval eval ls", False),
    ("git status", False),
    ("git commit -m \"a && b; c\"", False),
    ("git commit -m \"$(cat <<'EOF'\nmsg line\n\nmore && stuff\nEOF\n)\"", False),
    ("git -C repo commit -q -F - <<'EOF'\nfix: a; b && c\nEOF", False),
    ("git -C repos/node commit -F - <<'EOF'\nmsg; a && b\nEOF", False),
    ("git -C tools/sh commit -q -F - <<'EOF'\nmsg\nEOF", False),
    ("grep foo file | wc -l", False),
    ("ls -t logs/*.jsonl | head -1", False),
    ("grep -n python <<'EOF'\npython\nEOF", False),
    ("python -c \"print(1)\"", False),
    ("git log | python -c \"import sys; print(len(sys.stdin.read()))\"", False),
    ("cat > notes.md <<'EOF'\n# title\na && b\nEOF", False),
    ("cat data.txt | python scripts/x.py", False),
    ("uv run python scripts/tool.py --stdin <<'EOF'\nline1\nline2\nEOF", False),
    ("uv run python tool.py -e \"line1\nline2\"", False),
    ("node x.js -e \"multi\nline\"", False),
    ("uv run --project tools python tools/convert.py \"x.png\"", False),
    ("uv run --no-project python scripts/dump.py \"log.jsonl\" --times", False),
    ("bash -c \"echo \\\"a && b\\\"\"", False),
    ("bash scripts/post.sh", False),
    ("pwsh -NoProfile -File scripts/x.ps1", False),
    ("for f in *.png; do echo $f; done", False),
    ("echo 'x; y' > out.txt", False),
    ("# comment only\nls", False),
    ("find . -name '*.py' -exec grep -l foo {} \\;", False),
]

bad = 0
for cmd, want in CASES:
    r = judge(cmd)
    got = r is not None
    if got != want:
        bad += 1
        print("WRONG", "deny" if got else "allow", repr(cmd)[:80], "|", r or "")
print("wrong: %d / %d" % (bad, len(CASES)))
sys.exit(1 if bad else 0)
