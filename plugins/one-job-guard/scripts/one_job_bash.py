"""Decide whether a Bash command breaks the "one job per tool call" rule.

judge(cmd) -> None (allow) or a reason string (deny).
The command is parsed with tree-sitter-bash, so `&&` and `;` inside quotes
are told apart from real operators.

What is checked:
- the number of statements in each container (top level, { }, ( ), $( ),
  backticks, <( ), loop bodies, if/elif/else, case items, while conditions)
- && / || chains
- multi-line code handed to an interpreter that sits in command position
  (inline flag, heredoc, multi-line here-string, or a pipe into an
  interpreter that has no script file)
- the inner string of bash -c, eval, pwsh -Command and cmd /c
"""
import re
import tree_sitter_bash as tsb
from tree_sitter import Language, Parser

_PARSER = Parser(Language(tsb.language()))
_MAX_DEPTH = 3  # how deep to follow bash -c inside bash -c ...

# Node types counted as one statement.
STATEMENT_TYPES = {
    "command", "pipeline", "list", "redirected_statement", "subshell",
    "compound_statement", "if_statement", "while_statement", "for_statement",
    "c_style_for_statement", "case_statement", "function_definition",
    "negated_command", "variable_assignment", "variable_assignments",
    "declaration_command", "unset_command", "test_command",
}
# Containers whose statements are counted (2+ in one group -> deny).
CONTAINER_TYPES = {
    "do_group", "compound_statement", "subshell", "command_substitution",
    "process_substitution", "if_statement", "elif_clause", "else_clause",
    "case_item", "while_statement",
}
# Node types read as command words.
WORD_TYPES = {
    "command_name", "word", "string", "raw_string", "ansi_c_string",
    "translated_string", "concatenation", "number", "simple_expansion", "expansion",
}

SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
INTERP = {"python", "python3", "py", "node", "deno", "ruby", "perl", "php",
          "pwsh", "powershell", "cmd"} | SHELLS
# Launchers: the next non-option word is another command name.
LAUNCHERS = {"env", "time", "nohup", "winpty", "sudo", "exec", "command",
             "builtin", "nice", "stdbuf", "wsl", "timeout", "xargs"}
# Launcher options that take one value.
LAUNCHER_VALUE_OPTS = {
    "xargs": {"-I", "-n", "-P", "-d", "-L", "-s", "-a", "-E"},
    "uv": {"--project", "--with", "--python", "-p", "--directory", "--with-requirements",
           "--index", "--extra", "--group", "--env-file", "-w", "--from"},
    "timeout": set(),
}
# Interpreter options that take one value (neither code nor a script).
INTERP_VALUE_OPTS = {
    "python": {"-X", "-W"}, "python3": {"-X", "-W"}, "py": {"-X", "-W"},
    "node": {"-r", "--require", "--import"},
}
# pwsh options that take one value (case-insensitive, kept lower-case).
PWSH_VALUE_OPTS = {"-executionpolicy", "-ex", "-ep", "-windowstyle", "-w", "-outputformat",
                   "-of", "-inputformat", "-if", "-workingdirectory", "-wd", "-settingsfile",
                   "-configurationname", "-custompipename"}

MSG_TOP = "two or more commands in one call (; / newline / &) / コマンドを二つ以上並べている"
MSG_INNER = "two or more statements inside a loop, if, braces or $( ) / ループ、if、括弧、$( ) の中に文を二つ以上並べている"
MSG_LIST = "chained with && or || / && または || でつないでいる"
MSG_MULTI = "multi-line script written inside the command / コマンドの中に複数行のスクリプトを書いている"
MSG_STDIN = "script fed to an interpreter by heredoc or pipe / ヒアドキュメントやパイプで解釈器へスクリプトを流している"
MSG_ENC = "-EncodedCommand cannot be inspected / 中身の読めない -EncodedCommand を撃っている"
MSG_DEEP = "bash -c / eval nested too deep to inspect / bash -c や eval の入れ子が深すぎて、中身を確かめられない"


def _base(word):
    w = _unquote(word).replace("\\", "/").rsplit("/", 1)[-1].lower()
    return w[:-4] if w.endswith(".exe") else w


def _text(node, src):
    return src[node.start_byte:node.end_byte].decode("utf-8", "ignore")


def _unquote(s):
    """Strip quotes. Undo escapes inside double quotes; turn \\n in $'..' into a newline."""
    if len(s) >= 3 and s.startswith("$'") and s.endswith("'"):
        return s[2:-1].replace("\\n", "\n").replace("\\'", "'")
    if len(s) >= 2 and s[0] == s[-1] == "'":
        return s[1:-1]
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return re.sub(r'\\([\\"$`])', r"\1", s[1:-1])
    return s


def _words(cmd_node, src):
    """The command name and arguments of a command node, as written."""
    return [_text(c, src) for c in cmd_node.named_children if c.type in WORD_TYPES]


def _program_positions(words):
    """Indexes of words in command position (the first word, and words after launchers)."""
    pos, i = [], 0
    while i < len(words):
        pos.append(i)
        b = _base(words[i])
        j = i + 1
        if b == "uv":
            if j < len(words) and words[j] == "run":
                j += 1
            else:
                break
        elif b == "find":
            nxt = [k + 1 for k in range(j, len(words)) if words[k] in ("-exec", "-execdir", "-ok", "-okdir")]
            if not nxt:
                break
            i = nxt[0]
            continue
        elif b not in LAUNCHERS:
            break
        value_opts = LAUNCHER_VALUE_OPTS.get(b, set())
        while j < len(words):
            w = words[j]
            if w in value_opts:
                j += 2
            elif w.startswith("-") or (b == "env" and "=" in w):
                j += 1
            elif b == "timeout" and re.fullmatch(r"[0-9.]+[smhd]?", w):
                j += 1
            else:
                break
        if j >= len(words):
            break
        i = j
    return pos


def _is_code_flag(interp, flag):
    """True if, for this interpreter, the next word is code."""
    f = flag.lower()
    if interp in ("python", "python3", "py"):
        return re.fullmatch(r"-[a-z]*c", f) is not None
    if interp in SHELLS:
        return re.fullmatch(r"-[a-z]*c[a-z]*", f) is not None
    if interp in ("node", "deno"):
        return f in ("-e", "--eval", "-p", "--print")
    if interp == "perl":
        return re.fullmatch(r"-[a-z]*e", f) is not None
    if interp == "ruby":
        return f == "-e"
    if interp == "php":
        return f == "-r"
    if interp in ("pwsh", "powershell"):
        return len(f) >= 2 and "-command".startswith(f)
    if interp == "cmd":
        return f in ("/c", "/k", "//c", "//k")  # Git Bash spells /c as //c
    return False


def _is_encoded_flag(interp, flag):
    f = flag.lower()
    return interp in ("pwsh", "powershell") and (f in ("-e", "-ec") or (len(f) >= 4 and "-encodedcommand".startswith(f)))


def _analyze(interp, args):
    """Read the words after an interpreter.

    Returns (code string or None, has a script file, uses an uninspectable flag).
    """
    value_opts = INTERP_VALUE_OPTS.get(interp, set())
    j = 0
    while j < len(args):
        a = args[j]
        if _is_encoded_flag(interp, a):
            return None, False, True
        if _is_code_flag(interp, a):
            code = " ".join(_unquote(x) for x in args[j + 1:]) if interp == "cmd" else (
                _unquote(args[j + 1]) if j + 1 < len(args) else "")
            return code, False, False
        if a in value_opts or (interp in ("pwsh", "powershell") and a.lower() in PWSH_VALUE_OPTS):
            j += 2
            continue
        if a == "-":
            return None, False, False  # code comes from stdin
        if interp in ("pwsh", "powershell") and a.lower() in ("-file", "-f"):
            return None, True, False
        if interp == "deno" and a == "eval":
            return " ".join(_unquote(x) for x in args[j + 1:]), False, False
        if not a.startswith("-") and not (interp == "cmd" and a.startswith("/")):
            return None, True, False  # a script file (or module) came first
        if interp in ("python", "python3", "py") and a == "-m":
            return None, True, False
        j += 1
    return None, False, False


def _multiline_herestring(r):
    """True for a multi-line here-string (\\n inside $'..' counts as a newline)."""
    t = r.text.decode("utf-8", "ignore")
    return "\n" in t or ("$'" in t and "\\n" in t)


def _fed_from_stdin(node):
    """True if the node reads stdin from a pipe, a heredoc or a multi-line here-string."""
    for r in node.named_children:  # `python - <<< "..."` attaches to the command node itself
        if r.type == "heredoc_redirect":
            return True
        if r.type == "herestring_redirect" and _multiline_herestring(r):
            return True
    n = node
    while n.parent is not None:
        p = n.parent
        if p.type == "pipeline":
            first = p.named_children[0] if p.named_children else None
            if first is not None and first.id != n.id:
                return True
        elif p.type == "heredoc_redirect":
            return True
        elif p.type == "redirected_statement":
            for r in p.named_children:
                if r.id == n.id:
                    continue
                if r.type == "heredoc_redirect":
                    return True
                if r.type == "herestring_redirect" and _multiline_herestring(r):
                    return True
        elif p.type not in ("compound_statement", "subshell", "negated_command"):
            return False
        n = p
    return False


def _inner_chained(interp, code, depth):
    """Is the string given to bash -c / pwsh -Command / cmd /c itself chained?"""
    if interp in SHELLS:
        if depth >= _MAX_DEPTH:
            return MSG_DEEP  # what cannot be inspected is not allowed
        r = judge(code, depth + 1)
        return ("inside %s -c / %s -c の中身: %s" % (interp, interp, r)) if r else None
    if interp in ("pwsh", "powershell"):
        if re.search(r";|&&|\|\||\n", code):
            return "%s -Command string chained with ; && || or newline / %s -Command の中身をつないでいる" % (interp, interp)
    if interp == "cmd":
        if re.search(r"&|\|\||\n", code):
            return "cmd /c string chained with & && || / cmd /c の中身をつないでいる"
    return None


def _check_command(node, src, depth):
    words = _words(node, src)
    if not words:
        return None
    if _base(words[0]) == "eval":
        if depth >= _MAX_DEPTH:
            return MSG_DEEP
        r = judge(" ".join(_unquote(w) for w in words[1:]), depth + 1)
        if r:
            return "inside eval / eval の中身: " + r
    for p in _program_positions(words):
        interp = _base(words[p])
        if interp not in INTERP:
            continue
        code, has_script, encoded = _analyze(interp, words[p + 1:])
        if encoded:
            return MSG_ENC
        if code is not None:
            r = _inner_chained(interp, code, depth)
            if r:
                return r
            if "\n" in code:
                return MSG_MULTI
        elif not has_script and _fed_from_stdin(node):
            return MSG_STDIN
    return None


def _count_inner(node):
    """Count statements in a container, conditions and bodies separately; return the larger."""
    groups = {}
    for i in range(node.child_count):
        c = node.children[i]
        if c.type not in STATEMENT_TYPES:
            continue
        key = "condition" if node.field_name_for_child(i) == "condition" else "body"
        groups[key] = groups.get(key, 0) + 1
    return max(groups.values()) if groups else 0


def _walk(node, src, depth):
    t = node.type
    if t == "list":
        return MSG_LIST
    if t in CONTAINER_TYPES and _count_inner(node) > 1:
        return MSG_INNER
    if t == "command":
        r = _check_command(node, src, depth)
        if r:
            return r
    for c in node.children:
        if c.type == "heredoc_body":
            continue
        r = _walk(c, src, depth)
        if r:
            return r
    return None


def judge(cmd, depth=0):
    if not cmd or not cmd.strip():
        return None
    src = cmd.encode("utf-8")
    root = _PARSER.parse(src).root_node
    if _count_inner(root) > 1:
        return MSG_TOP
    return _walk(root, src, depth)
