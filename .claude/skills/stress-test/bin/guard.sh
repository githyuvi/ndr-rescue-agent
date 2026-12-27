#!/usr/bin/env bash
# guard.sh — PreToolUse hook that keeps the stress-test subagents black-box (SD-52).
# Reads the hook JSON on stdin; exits 0 to allow, 2 to block (stderr shown to the model).
# Each stress agent declares it in its own frontmatter, so it never runs in the main session.
#
# Rules:
#   Bash    : only api.sh, board.sh, sleep, date, echo, and cat/ls-type commands on files
#             under the run dir. STRESS_RUN_DIR=<run dir> may stand in front of a command.
#   Read    : only paths under the run dir (.stress-test/runs/<run>/).
#   Write   : only paths under the run dir.
# Anything else is blocked, so the team cannot read the codebase, run git/grep, or
# reach the repo. A payload the guard cannot parse is blocked too.
#
# Optional arguments: --also <bin-dir>/<script>, repeatable, allows one more script from
# that bin dir (a path ending in .claude/skills/<skill>/bin/<script>). Used by
# stress-test-with-fake-tms-simulation for tms.sh; without arguments nothing changes.
exec python3 -I -c '
import json, re, sys

RUN = ".stress-test/runs/"
BIN = "/.claude/skills/stress-test/bin"
SCRIPTS = {"api.sh", "board.sh"}
PLAIN = {"sleep", "date", "echo", "true", ":"}
FILES = {"cat", "head", "tail", "ls", "mkdir", "wc"}
ALSO = set()  # (bin-dir suffix, script name)
_args = sys.argv[1:]
while _args:
    if _args[0] != "--also" or len(_args) < 2 or not re.fullmatch(r"/\.claude/skills/[A-Za-z0-9_-]+/bin/[A-Za-z0-9_.-]+", _args[1]):
        print("stress-test guard: bad guard arguments", file=sys.stderr)
        sys.exit(2)
    _folder, _, _name = _args[1].rpartition("/")
    ALSO.add((_folder, _name))
    _args = _args[2:]


def block(why):
    print("stress-test guard: " + why, file=sys.stderr)
    sys.exit(2)


def in_run_dir(path):
    return RUN in path and ".." not in path.split("/")


def parse(cmd):
    """Split into commands of (words, redirect targets), honouring quotes."""
    commands, words, targets = [], [], []
    word, redirect, i = None, False, 0

    def end_word():
        nonlocal word, redirect
        if word is not None:
            (targets if redirect else words).append(word)
            redirect = False
        word = None

    def end_command():
        nonlocal words, targets
        end_word()
        if redirect:
            block("redirect without a file")
        if words or targets:
            commands.append((words, targets))
        words, targets = [], []

    while i < len(cmd):
        c = cmd[i]
        if c == chr(39):
            j = cmd.find(c, i + 1)
            if j < 0:
                block("unclosed quote")
            word, i = (word or "") + cmd[i + 1 : j], j + 1
            continue
        if c == chr(34):
            word, i = word or "", i + 1
            while i < len(cmd) and cmd[i] != chr(34):
                if cmd[i] == "`" or cmd.startswith("$(", i):
                    block("command substitution is not allowed; put the text in single quotes")
                if cmd[i] == "\\" and i + 1 < len(cmd):
                    i += 1
                word, i = word + cmd[i], i + 1
            if i >= len(cmd):
                block("unclosed quote")
        elif c == "`" or cmd.startswith(("$(", "<(", ">("), i):
            block("command substitution is not allowed; put the text in single quotes")
        elif cmd.startswith("<<", i):
            block("here-documents are not allowed; write a file under the run dir and use < file")
        elif c == "\\" and i + 1 < len(cmd):
            i += 1
            if cmd[i] != "\n":
                word = (word or "") + cmd[i]
        elif cmd.startswith((">&", "<&"), i):
            m = re.match(r"[<>]&[0-9]", cmd[i:])
            if not m:
                block("unsupported redirect")
            if word and word.isdigit():
                word = None
            i += 2
        elif c in "<>":
            if word and word.isdigit():
                word = None
            end_word()
            if redirect:
                block("redirect without a file")
            redirect = True
            if cmd.startswith(">>", i):
                i += 1
        elif c in ";|&\n":
            end_command()
        elif c.isspace():
            end_word()
        else:
            word = (word or "") + c
        i += 1
    end_command()
    return commands


try:
    payload = json.load(sys.stdin)
    tool, args = payload["tool_name"], payload.get("tool_input") or {}
except Exception:
    block("cannot read the hook payload")

if tool == "Bash":
    for words, targets in parse(args.get("command") or ""):
        for target in targets:
            if target != "/dev/null" and not in_run_dir(target):
                block("redirect to or from \"%s\" is outside the run dir" % target)
        if words and words[0].startswith("STRESS_RUN_DIR="):
            if not in_run_dir(words[0] + "/"):
                block("STRESS_RUN_DIR must be a folder under .stress-test/runs/")
            words = words[1:]
        if not words:
            continue
        prog, rest = words[0], words[1:]
        folder, _, name = prog.rpartition("/")
        if name in SCRIPTS and (not folder or ("/" + folder).endswith(BIN)) and ".." not in folder:
            continue
        if any(name == n and ("/" + folder).endswith(f) for f, n in ALSO) and ".." not in folder:
            continue
        if prog in PLAIN:
            continue
        if prog in FILES:
            paths = [w for w in rest if not w.startswith("-")]
            if prog in {"head", "tail"}:
                paths = [w for w in paths if not w.isdigit()]
            if not paths or not all(in_run_dir(p) for p in paths):
                block("file command \"%s\" must stay under the run dir" % prog)
            continue
        block("command \"%s\" is not on the allowlist (only api.sh, board.sh, sleep, date, echo, and file tools on the run dir)" % prog)
elif tool in {"Read", "Write", "Edit", "NotebookEdit"}:
    path = args.get("file_path") or args.get("notebook_path") or args.get("path") or ""
    if not in_run_dir(path):
        block("path \"%s\" is outside the run dir; the team may only read and write under .stress-test/runs/<run>/" % path)
elif tool in {"Grep", "Glob", "Agent", "Task"}:
    block(tool + " is not available to the stress-test team (black-box, SD-52)")
' "$@"
