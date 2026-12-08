#!/usr/bin/env python3
"""agent_guard.py - the pre-tool-call hook of the agent rules a harness can check.

Recurring task: every shell command and every file edit or write a coding agent's
harness runs in this repository passes through this guard before it runs
(.claude/settings.json; stdlib only, Python 3.6+).  It refuses, naming the rule and
what is admitted instead:

  git_discard  `git checkout [<tree>] [--] <path>`, `git checkout -f`, `git restore`
               on the work tree, and `git stash` (push, save or bare) where a path it
               would overwrite or take away holds an uncommitted change (git status);
               a path with no change is admitted (AGENTS.md, Compute and workspace
               safety)
  login_node   on a login node: a solver or verify program (directly or under an MPI
               launcher, or an MPI launch whose program is a variable), a test run that
               collects a directory or more than one test file (pytest, node --test,
               several runs, a loop or xargs in one call), a test file that is a whole
               suite (SUITE_FILES), `checks.sh suites`, `checks.sh quick` of no stage or
               of several (or with another test run), `quick_tests.py run` called
               directly, `checks.sh affected --run`, `checks.sh measure` and
               `quick_tests.py measure` (test files side by side), a Sphinx build, a
               battery or gate runner without --dry-run, a solver launcher (preflight.sh,
               an example's run_example.sh without --no-launch), a report build or sweep
               and the browser check (its --thresholds and --discover admitted).  A
               login node is a host outside a batch job (no PBS_JOBID, SLURM_JOB_ID or
               LSB_JOBID) whose short or full name matches no pattern of
               WARMX_COMPUTE_HOSTS (the environment, else the site file that
               skill/warmx/scripts/site_env.sh would select); an empty key, as the site template leaves it, makes every
               such host a login node; where no site file is selected and the
               environment does not set the key the rule does not apply
  attribution  `git commit` or `git merge` whose message (-m, -F <file>, -F - from a
               here-document) carries a Co-Authored-By trailer, a generated-with or
               generated-by footer naming an assistant, an assistant's e-mail or a
               session link (AGENTS.md, Commits)
  generated    an Edit or Write of a generated file: the GENERATED list below, the
               skill pointers under .claude/skills/, and any file whose head carries a
               "GENERATED from|by" marker line (AGENTS.md, Parameters, generated files
               and citations)

Admitted always: reading, the lints, compiling, git that keeps uncommitted work, one
test file or one stage's quick tests per call, --dry-run of a runner, run_battery.sh
--census-only, --help.  Not inspected: the text of a script a command runs, commands
built at run time, writes by shell commands.  Figure exports and the postprocess
kernels are rules of the text of AGENTS.md alone.

Input: the hook's JSON on stdin (tool_name, tool_input, cwd).  A harness without
hooks relies on the text of AGENTS.md.
Exit: 0 admitted; 2 refused (the reason on stderr, which the harness hands to the
agent); 1 the input or the guard itself is faulty: the call is admitted and the
fault is stated on stderr, so a defect of the guard never stops a session.  The hook
command runs this file through a wrapper that exits 1 where the file is absent.
"""
import fnmatch
import glob
import json
import os
import re
import socket
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
GIT_TIMEOUT = 20      # s; a git status that takes longer admits the call, stated
STATUS_SHOWN = 5      # paths named in a refusal

ADMITTED_COMPUTE = (
    "Admitted on this host: one test file per call "
    "(skill/stages/develop/scripts/checks.sh file <test file>) or one stage's quick tests "
    "(checks.sh quick <stage>), the lints "
    "(checks.sh lint), --dry-run of a battery runner, compiling and reading.  "
    "Run the rest on a compute node: the worker queue "
    "(skill/stages/run/reference/worker-queue.md), a batch job, or the idle socket "
    "of a node your own job holds (the site profile).")


class ParseError(Exception):
    pass


# ----------------------------------------------------------------------------- shell
class Cmd(object):
    """One simple command: its words (quotes removed, $-expansions verbatim), the
    here-document and here-string texts it reads, and whether a loop encloses it."""

    def __init__(self):
        self.argv, self.stdin, self.in_loop = [], [], False

    def __repr__(self):
        return "Cmd(%r)" % (self.argv,)


_OPS3 = ("<<-", "<<<", "&>>")
_OPS2 = ("&&", "||", ";;", "|&", "<<", ">>", "<&", ">&", "<>", ">|", "&>")
_REDIR = set(("<", ">", "<<", "<<-", "<<<", ">>", "<&", ">&", "<>", ">|", "&>", "&>>"))
_SEP = set((";", ";;", "&", "&&", "||", "|", "|&", "(", ")", "\n"))
_WORD_END = set(" \t\n;&|()<>")


class _Parser(object):
    """A shell reader for the commands an agent writes: simple commands split at
    ; & && || | newlines and parentheses; quotes, backslashes, $(...), `...`, ${...}
    and $((...)) kept inside their word; here-document bodies taken as data, never as
    commands; the commands inside $(...) and `...` read as commands too."""

    def __init__(self, text, start=0, closing=None):
        self.s, self.i, self.closing = text, start, closing
        self.cmds, self.pending = [], []   # pending: [cmd, delimiter, strip_tabs]

    def run(self):
        cur, depth, loop = Cmd(), 0, False
        s = self.s
        while True:
            self._blank()
            if self.i >= len(s):
                if self.closing:
                    raise ParseError("unterminated %s" % self.closing)
                break
            c = s[self.i]
            if c == "#":
                j = s.find("\n", self.i)
                self.i = len(s) if j < 0 else j
                continue
            op = self._op()
            if op in _REDIR:
                self._redirect(op, cur)
                continue
            if op is not None:
                if op == ")" and self.closing == ")" and depth == 0:
                    self.i += 1
                    break
                depth += {"(": 1, ")": -1}.get(op, 0)
                self.i += len(op)
                loop = self._end(cur, loop)
                cur = Cmd()
                if op == "\n" and self.pending:
                    self._bodies()
                continue
            word, fd = self._word()
            if fd and self.i < len(s) and s[self.i] in "<>":
                continue                       # 2>file: the digits name a descriptor
            cur.argv.append(word)
        self._end(cur, loop)
        return self.cmds

    # the command list ---------------------------------------------------------
    def _end(self, cmd, loop):
        argv = cmd.argv
        while argv and argv[0] in ("!", "{", "}", "then", "do", "else", "elif", "if",
                                   "while", "until", "fi", "done", "esac", "time"):
            if argv[0] in ("while", "until"):
                loop = True
            argv.pop(0)
        if argv and argv[0] in ("for", "select", "case"):
            return loop or argv[0] != "case"   # a loop header is not a command
        if argv:
            cmd.in_loop = loop
            self.cmds.append(cmd)
        return loop

    def _blank(self):
        s = self.s
        while self.i < len(s):
            if s[self.i] in " \t\r":
                self.i += 1
            elif s.startswith("\\\n", self.i):
                self.i += 2
            else:
                break

    def _op(self):
        s, i = self.s, self.i
        for op in _OPS3 + _OPS2:
            if s.startswith(op, i):
                return op
        return s[i] if s[i] in ";&|()<>\n" else None

    def _redirect(self, op, cmd):
        self.i += len(op)
        self._blank()
        if self.i >= len(self.s):
            raise ParseError("a redirection without a target")
        target, _fd = self._word()
        if op in ("<<", "<<-"):
            self.pending.append((cmd, target, op == "<<-"))
        elif op == "<<<":
            cmd.stdin.append(target)

    def _bodies(self):
        s = self.s
        for cmd, delim, strip in self.pending:
            body = []
            while self.i < len(s):
                j = s.find("\n", self.i)
                line = s[self.i:] if j < 0 else s[self.i:j]
                self.i = len(s) if j < 0 else j + 1
                if (line.lstrip("\t") if strip else line) == delim:
                    break
                body.append(line)
            cmd.stdin.append("\n".join(body))
        self.pending = []

    # words --------------------------------------------------------------------
    def _word(self):
        """One word from self.i: (its text with quotes removed, whether it is a run
        of digits that no quote touched)."""
        s, out, plain = self.s, [], True
        while self.i < len(s) and s[self.i] not in _WORD_END:
            c = s[self.i]
            if c == "\\":
                if s.startswith("\\\n", self.i):
                    self.i += 2
                    continue
                out.append(s[self.i + 1:self.i + 2])
                self.i += 2
                plain = False
            elif c == "'":
                j = s.find("'", self.i + 1)
                if j < 0:
                    raise ParseError("unterminated single quote")
                out.append(s[self.i + 1:j])
                self.i = j + 1
                plain = False
            elif c == '"':
                out.append(self._double())
                plain = False
            elif c in "$`":
                out.append(self._expansion())
                plain = False
            else:
                out.append(c)
                self.i += 1
        text = "".join(out)
        return text, plain and text.isdigit()

    def _double(self):
        s, out = self.s, []
        self.i += 1
        while True:
            if self.i >= len(s):
                raise ParseError("unterminated double quote")
            c = s[self.i]
            if c == '"':
                self.i += 1
                return "".join(out)
            if c == "\\" and s[self.i + 1:self.i + 2] in ('"', "\\", "$", "`", "\n"):
                if s[self.i + 1] != "\n":
                    out.append(s[self.i + 1])
                self.i += 2
            elif c in "$`":
                out.append(self._expansion())
            else:
                out.append(c)
                self.i += 1

    def _expansion(self):
        """$(...), `...`, ${...}, $((...)) or a plain $: the verbatim text; the
        commands of $(...) and `...` join this parser's list."""
        s, i0 = self.s, self.i
        if s.startswith("$((", i0):
            j, depth = i0 + 3, 2
            while j < len(s) and depth:
                depth += {"(": 1, ")": -1}.get(s[j], 0)
                j += 1
            if depth:
                raise ParseError("unterminated $((")
            self.i = j
        elif s.startswith("$(", i0):
            sub = _Parser(s, i0 + 2, ")")
            self.cmds.extend(sub.run())
            self.i = sub.i
        elif s.startswith("${", i0):
            j = s.find("}", i0 + 2)
            if j < 0:
                raise ParseError("unterminated ${")
            self.i = j + 1
        elif s[i0] == "`":
            j = i0 + 1
            while j < len(s) and s[j] != "`":
                j += 2 if s[j] == "\\" else 1
            if j >= len(s):
                raise ParseError("unterminated backquote")
            self.cmds.extend(_Parser(s[i0 + 1:j].replace("\\`", "`")).run())
            self.i = j + 1
        else:
            self.i = i0 + 1
        return s[i0:self.i]


def parse(text):
    """The simple commands of a shell command line (ParseError when it does not
    parse), with the strings of `bash -c` and `sh -c` read as commands too."""
    out = []
    for cmd in _Parser(text).run():
        out.append(cmd)
        for sub in shell_script(cmd.argv):
            sub.in_loop = sub.in_loop or cmd.in_loop
            out.append(sub)
    return out


def shell_script(argv):
    """The commands of the script a `bash -c` or `sh -c` argv carries (none for any
    other argv; ParseError when the script does not parse)."""
    argv = strip_wrappers(argv)
    if not argv or base(argv[0]) not in SHELLS:
        return []
    for k in range(1, len(argv) - 1):
        a = argv[k]
        if not a.startswith("-") or a.startswith("--"):
            break
        if "c" in a[1:]:                   # -c, -lc, -ec: the next word is the script
            return parse(argv[k + 1])
    return []


# ------------------------------------------------------------------- argv reading
SHELLS = ("bash", "sh", "dash", "zsh", "ksh")
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# wrapper -> options that take a value (a separate word), and whether one more
# positional word (a duration, a priority, a CPU list) precedes the command
_WRAPPERS = {
    "env": (("-u", "--unset", "-C", "--chdir", "-S", "--split-string"), 0),
    "nice": (("-n", "--adjustment"), 0),
    "nohup": ((), 0), "command": ((), 0), "exec": (("-a",), 0), "builtin": ((), 0),
    "time": (("-f", "--format", "-o", "--output"), 0),
    "stdbuf": (("-i", "-o", "-e"), 0),
    "timeout": (("-s", "--signal", "-k", "--kill-after"), 1),
    "numactl": (("-C", "-N", "-m", "-p", "-i", "--physcpubind", "--cpunodebind",
                 "--membind", "--preferred", "--interleave"), 0),
    "taskset": ((), 1),
    "ionice": (("-c", "-n", "-p", "-t"), 0),
    "chrt": ((), 1),
}


def base(word):
    return os.path.basename(word.rstrip("/"))


def is_var(word):
    """A word whose value the guard cannot know (an expansion)."""
    return "$" in word or "`" in word


def strip_wrappers(argv):
    """argv without leading assignments and the wrappers that run the command that
    follows them (env, nice, nohup, timeout, numactl, taskset, ...)."""
    argv = list(argv)
    while argv:
        if ASSIGN_RE.match(argv[0]):
            argv.pop(0)
            continue
        w = _WRAPPERS.get(base(argv[0]))
        if w is None:
            break
        name, (valued, npos) = base(argv[0]), w
        argv.pop(0)
        if name == "taskset" and argv and argv[0] in ("-c", "--cpu-list"):
            argv.pop(0)
        while argv and argv[0].startswith("-") and argv[0] != "-":
            opt = argv.pop(0)
            if opt in valued and argv:
                argv.pop(0)
        if name == "env":
            while argv and ASSIGN_RE.match(argv[0]):
                argv.pop(0)
        for _ in range(npos):
            if argv:
                argv.pop(0)
    return argv


PY_RE = re.compile(r"^python[0-9.]*$|^py$|^pypy[0-9.]*$")
_PY_VALUED = ("-W", "-X", "-Q")
NODE_RE = re.compile(r"^node(?:js)?[0-9.]*$")
_NODE_VALUED = ("-r", "--require", "--import", "--loader", "--experimental-loader",
                "--env-file", "--input-type", "--title", "--conditions", "-C")
_NODE_NO_SCRIPT = ("-e", "--eval", "-p", "--print", "-c", "--check", "--test", "-")


def program(argv):
    """(name, args) of what a simple command runs: the script a shell, a Python
    interpreter or node is given, 'module:<m>' for python -m, the basename otherwise.
    A variable interpreter ("$PY", "$WARMX_PYTHON") is read as Python when it is
    followed by an option or a .py or .js script."""
    argv = strip_wrappers(argv)
    if not argv:
        return "", []
    head = base(argv[0])
    if head in SHELLS:
        k = 1
        while k < len(argv) and argv[k].startswith("-") and argv[k] not in ("-c", "--"):
            k += 1
        if k < len(argv) and argv[k] == "--":
            k += 1
        if k >= len(argv) or argv[k] == "-c":
            return head, argv[1:]
        return base(argv[k]), argv[k + 1:]
    if NODE_RE.match(head):
        k = 1
        while k < len(argv) and argv[k].startswith("-"):
            if argv[k] in _NODE_NO_SCRIPT:
                return head, argv[1:]
            k += 2 if argv[k] in _NODE_VALUED else 1
        if k < len(argv):
            return base(argv[k]), argv[k + 1:]
        return head, argv[1:]
    pyish = bool(PY_RE.match(head)) or (is_var(argv[0]) and len(argv) > 1 and (
        argv[1].startswith("-") or argv[1].endswith((".py", ".js"))))
    if pyish:
        k = 1
        while k < len(argv) and argv[k].startswith("-"):
            opt = argv[k]
            if opt == "-m" and k + 1 < len(argv):
                return "module:" + argv[k + 1], argv[k + 2:]
            if opt.startswith("-m") and len(opt) > 2:
                return "module:" + opt[2:], argv[k + 1:]
            if opt == "-c":
                return head, argv[k:]
            k += 2 if opt in _PY_VALUED else 1
        if k < len(argv):
            return base(argv[k]), argv[k + 1:]
        return head, []
    return head, argv[1:]


# ------------------------------------------------------------------ context
class Ctx(object):
    """What the rules read: the environment, the command's directory and how git is
    run (replaceable in tests)."""

    def __init__(self, env=None, cwd=None, repo=REPO, git=None, hostnames=None):
        self.env = dict(os.environ) if env is None else env
        self.cwd = cwd if cwd and os.path.isdir(cwd) else os.getcwd()
        self.repo = repo
        self.git = git or run_git
        self._hosts = hostnames
        self.notes = []

    def hostnames(self):
        if self._hosts is None:
            short = socket.gethostname().split(".")[0]
            names = [short, socket.gethostname()]
            try:
                names.append(socket.getfqdn())
            except Exception:  # noqa: BLE001 - a name lookup never stops the guard
                pass
            self._hosts = sorted(set(n for n in names if n))
        return self._hosts


def run_git(args, cwd):
    """(returncode, stdout) of git with a bounded wait."""
    p = subprocess.Popen(["git"] + args, cwd=cwd, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, universal_newlines=True)
    try:
        out, _err = p.communicate(timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise
    return p.returncode, out


def walk_dirs(cmds, cwd):
    """[(cmd, its directory)]: a `cd DIR` or `pushd DIR` moves the directory of the
    commands after it (a subshell's scope is not modelled)."""
    out, d = [], cwd
    for cmd in cmds:
        argv = strip_wrappers(cmd.argv)
        if argv and argv[0] in ("cd", "pushd"):
            args = [a for a in argv[1:] if a != "--" and not (a.startswith("-") and a != "-")]
            if args and not is_var(args[0]) and args[0] != "-":
                d = os.path.normpath(os.path.join(d, os.path.expanduser(args[0])))
            continue
        out.append((cmd, d))
    return out


# ------------------------------------------------------------- rule: git_discard
_GIT_VALUED = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path",
               "--config-env", "--super-prefix")


def git_sub(argv, cwd):
    """(subcommand, its args, the directory git runs in) of a git command, or None."""
    argv = strip_wrappers(argv)
    if not argv or base(argv[0]) != "git":
        return None
    k, d = 1, cwd
    while k < len(argv) and argv[k].startswith("-"):
        opt = argv[k]
        if opt in _GIT_VALUED and k + 1 < len(argv):
            if opt == "-C" and not is_var(argv[k + 1]):
                d = os.path.normpath(os.path.join(d, os.path.expanduser(argv[k + 1])))
            k += 2
        else:
            k += 1
    if k >= len(argv):
        return None
    return argv[k], argv[k + 1:], d


def _split_dashdash(args):
    if "--" in args:
        j = args.index("--")
        return args[:j], args[j + 1:], True
    return args, [], False


def _positional(args, valued):
    pos, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in valued:
            skip = True
        elif a.startswith("-") and a != "-":
            pass
        else:
            pos.append(a)
    return pos


def _is_commit(ctx, d, name):
    try:
        rc, _out = ctx.git(["rev-parse", "--verify", "--quiet", name + "^{commit}"], d)
    except Exception:  # noqa: BLE001
        return False
    return rc == 0


def discard_scope(sub, args, d, ctx):
    """(pathspecs, include untracked, the operation's words) that a git command
    would overwrite or take away, or None when it keeps every uncommitted change.
    [] stands for the whole work tree."""
    if sub == "checkout":
        if any(a in ("-b", "-B", "--orphan") or a.startswith(("--orphan=",))
               for a in args):
            return None
        head, tail, dashed = _split_dashdash(args)
        pos = _positional(head, ("--conflict",))
        force = any(a in ("-f", "--force") for a in head)
        fromfile = any(a.startswith("--pathspec-from-file") for a in head)
        if dashed:
            return (tail, False, "git checkout -- <path>") if tail else None
        if fromfile:
            return [], False, "git checkout --pathspec-from-file"
        if pos and _is_commit(ctx, d, pos[0]) and not os.path.exists(
                os.path.join(d, pos[0])):
            if len(pos) > 1:
                return pos[1:], False, "git checkout <tree> <path>"
            return ([], False, "git checkout -f") if force else None
        if pos:
            return pos, False, "git checkout <path>"
        return ([], False, "git checkout -f") if force else None
    if sub == "restore":
        short = "".join(a[1:] for a in args if re.match(r"^-[SWpqm]+$", a))
        staged = "S" in short or "--staged" in args
        worktree = "W" in short or "--worktree" in args
        if staged and not worktree:
            return None
        head, tail, _dashed = _split_dashdash(args)
        pos = _positional(head, ("-s", "--source")) + tail
        if any(a.startswith("--pathspec-from-file") for a in args):
            return [], False, "git restore --pathspec-from-file"
        return (pos, False, "git restore <path>") if pos else None
    if sub == "stash":
        verbs = ("push", "save", "list", "show", "drop", "pop", "apply", "branch",
                 "clear", "create", "store")
        verb, rest = "push", args
        if args and args[0] in verbs:
            verb, rest = args[0], args[1:]
        if verb not in ("push", "save"):
            return None
        untracked = any(a in ("-u", "--include-untracked", "-a", "--all") for a in rest)
        if verb == "save":
            return [], untracked, "git stash save"
        head, tail, _dashed = _split_dashdash(rest)
        pos = _positional(head, ("-m", "--message")) + tail
        return pos, untracked, "git stash" if not args else "git stash " + verb
    return None


def check_git_discard(cmds, ctx):
    """Refuse a git command that would overwrite or take away an uncommitted change."""
    for cmd, d in walk_dirs(cmds, ctx.cwd):
        g = git_sub(cmd.argv, d)
        if not g:
            continue
        sub, args, gd = g
        scope = discard_scope(sub, args, gd, ctx)
        if scope is None:
            continue
        paths, untracked, words = scope
        if any(is_var(p) for p in paths):
            ctx.notes.append("%s names a path the guard cannot read; not checked" % words)
            continue
        try:
            rc, out = ctx.git(["status", "--porcelain", "-z", "--untracked-files="
                               + ("all" if untracked else "no"), "--"] + paths, gd)
        except Exception as e:  # noqa: BLE001
            ctx.notes.append("git status did not answer for %s (%s); not checked"
                             % (words, e.__class__.__name__))
            continue
        if rc != 0:
            continue                       # not a work tree, or git refuses by itself
        changed = [e[3:] for e in out.split("\0") if len(e) > 3 and e[2] == " "]
        if not changed:
            continue
        shown = ", ".join(changed[:STATUS_SHOWN]) + (
            " and %d more" % (len(changed) - STATUS_SHOWN) if len(changed) > STATUS_SHOWN else "")
        return ("`%s` would overwrite or take away uncommitted changes in %s (in %s).  "
                "Rule (AGENTS.md, Compute and workspace safety): never run git checkout "
                "-- or git restore on a file with uncommitted work; a stash takes that "
                "work out of the work tree the same way.  Admitted instead: undo a "
                "throwaway edit by an inverse edit or from an out-of-repo copy; commit "
                "or copy the work first; work in a branch or worktree.  The same "
                "command on paths with no uncommitted change is admitted."
                % (words, shown, gd))
    return None


# -------------------------------------------------------------- rule: login_node
SOLVER_RE = re.compile(r"^warmx(?:\.[0-9a-f]{7,40}|_[A-Za-z0-9]+)?$")
VERIFY_RE = re.compile(r"^(?:[A-Za-z0-9_]+_verify|tst_amr_[A-Za-z0-9_]+)(?:\.[0-9a-f]{7,40})?$")
MPI_LAUNCHERS = ("mpirun", "mpiexec", "orterun", "mpiexec.hydra")
_MPI_VALUED1 = ("-np", "-n", "--np", "-c", "-N", "--npernode", "-npernode", "-ppn",
                "--map-by", "-map-by", "--bind-to", "-bind-to", "--rank-by", "-x",
                "--hostfile", "-hostfile", "--machinefile", "-machinefile", "-f",
                "-H", "--host", "-host", "-hosts", "--wdir", "-wdir", "--prefix",
                "--rankfile", "--cpus-per-proc", "--cpu-set", "--output-filename",
                "--path", "--personality", "--timeout", "--tune", "--app",
                "--runtime-options", "--report-bindings-file")
_MPI_VALUED2 = ("--mca", "-mca", "--gmca", "-gmca", "--pmixmca", "-genv", "-env")
PYTEST_VALUED = ("-k", "-m", "-o", "-p", "-r", "-W", "-c", "-n", "--deselect",
                 "--ignore", "--ignore-glob", "--tb", "--maxfail", "--durations",
                 "--durations-min", "--basetemp", "--rootdir", "--confcutdir",
                 "--log-level", "--log-file", "--log-file-level", "--log-cli-level",
                 "--log-format", "--log-date-format", "--junitxml", "--junit-xml",
                 "--timeout", "--dist", "--count", "--cov", "--cov-report",
                 "--import-mode", "--capture", "--color", "--override-ini",
                 "--report-log", "--sw-skip")
PYTEST_INFO = ("--version", "-V", "-h", "--help", "--fixtures", "--markers",
               "--co", "--collect-only", "--setup-plan")
RUNNERS = ("run_battery.sh", "run_verify.sh")          # admitted with --dry-run
RUNNER_READONLY = {"run_battery.sh": ("--census-only",)}  # stage nothing, launch nothing
GATES = ("twin_reflect.sh", "seam_gate.sh")            # run the solver; no dry run
REPORT_HEAVY = ("build", "sweep")
BROWSER_CHECK = ("browser_check.py", "browser_check.js")
BROWSER_READONLY = ("-h", "--help", "--thresholds", "--discover")  # print JSON, launch nothing
# solver launchers -> the option that makes one launch nothing
LAUNCHERS = {"preflight.sh": None, "run_example.sh": "--no-launch"}
# a test file that is a whole suite (checks.sh suite_cmd names it): run on a compute node
SUITE_FILES = {"test_report_js.py": "report-js"}


def is_solver(word):
    b = base(word)
    return bool(SOLVER_RE.match(b) or VERIFY_RE.match(b))


def sphinx_makefile(d):
    """Whether directory D holds a Sphinx Makefile (one that names SPHINXBUILD); its
    default target is help, so a bare make there is admitted."""
    try:
        with open(os.path.join(d, "Makefile"), errors="replace") as f:
            return "SPHINXBUILD" in f.read(8192)
    except OSError:
        return False


def _paths(words, cwd):
    """(files, directories, unreadable) among the path words of a test run."""
    files, dirs, unknown = [], [], []
    for w in words:
        if is_var(w):
            unknown.append(w)
            continue
        p = os.path.join(cwd, os.path.expanduser(w.split("::", 1)[0]))
        hits = glob.glob(p) if any(c in p for c in "*?[") else [p]
        for h in hits:
            if os.path.isdir(h):
                dirs.append(w)
            elif os.path.isfile(h):
                files.append(os.path.normpath(h))
    return files, dirs, unknown


FILE_RUN = "checks.sh file "


# xargs options whose value is the next word; a long name is matched by any prefix
_XARGS_SHORT = ("-n", "-I", "-P", "-L", "-d", "-a", "-E", "-s")
_XARGS_LONG = ("--max-args", "--max-procs", "--delimiter", "--arg-file", "--max-chars",
               "--process-slot-var")


def _xargs_command(words):
    """(index of the command word among the words after xargs, whether a replace
    string is given: -I, -i or --replace)."""
    k, replace = 0, False
    while k < len(words) and words[k].startswith("-") and words[k] != "-":
        opt = words[k]
        if opt == "--":
            k += 1
            break
        name = opt.split("=", 1)[0]
        if name.startswith("--"):
            if len(name) > 3 and "--replace".startswith(name):
                replace = True
            valued = "=" not in opt and len(name) > 3 and any(
                v.startswith(name) for v in _XARGS_LONG)
        else:
            if opt[:2] in ("-I", "-i"):
                replace = True
            valued = opt in _XARGS_SHORT
        k += 2 if valued else 1
    return k, replace


def heavy(cmd, cwd):
    """(what the command runs that a login node refuses, test files it names): a
    description or None, and the list of test files of a single-file run."""
    argv = strip_wrappers(cmd.argv)
    if not argv:
        return None, []
    name, args = program(argv)
    head = base(argv[0])
    if head == "xargs":
        rest = strip_wrappers(argv[1:])
        k, replace = _xargs_command(rest)
        sub = Cmd()
        sub.argv = rest[k:]
        # without a replace string xargs appends the input words: one stands for them
        if sub.argv and not replace:
            sub.argv = sub.argv + ["{}"]
        # any run under xargs is a batch: a single-run form (one test file, one
        # stage's quick tests) runs once per input line, several side by side under -P;
        # the script of a shell -c is read as its commands
        try:
            subs = [sub] + shell_script(sub.argv)
        except ParseError:
            subs = [sub]
        for one in subs:
            what, files = heavy(one, cwd)
            if what or files or program(one.argv)[0] in ("pytest", "py.test",
                                                         "module:pytest"):
                return "a batch of runs through xargs (%s)" % " ".join(rest[k:k + 3]), []
        return None, []
    if head in ("ssh", "srun", "qsub", "msub", "sbatch", "bsub"):
        return None, []                    # runs elsewhere or submits a job
    if head in MPI_LAUNCHERS:
        k, prog = 1, None
        while k < len(argv):
            a = argv[k]
            if a in _MPI_VALUED2:
                k += 3
            elif a in _MPI_VALUED1:
                k += 2
            elif a.startswith("-"):
                k += 1
            else:
                prog = a
                break
        if prog is None:
            return None, []
        if is_var(prog):
            return ("an MPI launch whose program is a variable (%s; name a program "
                    "that is not a solver or verify binary literally)" % prog), []
        if is_solver(prog) or any(is_solver(a) for a in argv[k:]):
            return "a solver or verify run under %s (%s)" % (head, base(prog)), []
        return None, []
    if is_solver(argv[0]):
        return "a solver or verify run (%s)" % base(argv[0]), []
    if name in ("pytest", "py.test", "pytest-3", "module:pytest"):
        if any(a in PYTEST_INFO for a in args):
            return None, []
        pos = _positional(args, PYTEST_VALUED)
        if not pos:
            return "a pytest run that collects its directory (no test file named)", []
        files, dirs, _unknown = _paths(pos, cwd)
        if dirs:
            return "a pytest run of a directory (%s)" % ", ".join(dirs), []
        if len(set(files)) > 1:
            return "a pytest run of %d test files" % len(set(files)), []
        if cmd.in_loop:
            return "a pytest run inside a loop (several test files)", []
        suite = _suite_file([w.split("::", 1)[0] for w in pos])
        if suite:
            return suite, []
        return None, files
    if head == "node" and "--test" in args:
        pos = [a for a in args if not a.startswith("-")]
        files, dirs, _unknown = _paths(pos, cwd)
        if not pos or dirs or len(set(files)) > 1:
            return "a node --test run of %s" % (", ".join(pos) or "its directory"), []
        return None, files
    if name == "checks.sh" and args[:1] == ["suites"]:
        return "the stage suites (checks.sh suites)", []
    if name == "checks.sh" and args[:1] == ["quick"]:
        stages = [a for a in args[1:] if not a.startswith("-")]
        if len(stages) != 1:
            return ("checks.sh quick of %s (one stage per call on a login node: checks.sh "
                    "quick <stage>)" % ("%d stages" % len(stages) if stages else "no stage")), []
        if cmd.in_loop:
            return "checks.sh quick inside a loop (several stages)", []
        return None, ["checks.sh quick " + stages[0]]
    if name in ("checks.sh", "quick_tests.py") and args[:1] == ["measure"]:
        return "a batch of test runs side by side (%s measure)" % name, []
    if name == "checks.sh" and args[:1] == ["affected"] and "--run" in args:
        return "the suites and quick tests of several stages (checks.sh affected --run)", []
    if name == "quick_tests.py" and args[:1] == ["run"]:
        return "quick_tests.py run called directly (on this host: checks.sh quick <stage>)", []
    if name == "checks.sh" and args[:1] == ["file"] and len(args) > 1:
        suite = _suite_file([args[1].split("::", 1)[0]])
        if suite:
            return suite, []
        return None, [FILE_RUN + args[1]]
    if name.startswith("sphinx-build") or name == "module:sphinx" or \
            re.match(r"^\$\{?WARMX_SPHINXBUILD\}?$", argv[0]):
        return "a Sphinx build (%s)" % base(argv[0]), []
    if head in ("make", "gmake"):
        d, targets, k = cwd, [], 1
        while k < len(argv):
            a = argv[k]
            if a in ("-C", "--directory") and k + 1 < len(argv):
                d = os.path.join(d, argv[k + 1])
                k += 2
                continue
            if a.startswith("--directory="):
                d = os.path.join(d, a.split("=", 1)[1])
            elif a.startswith("-C") and len(a) > 2:
                d = os.path.join(d, a[2:])
            elif a in ("-f", "-j", "-l", "-o", "-W", "-I") and k + 1 < len(argv):
                k += 2
                continue
            elif not a.startswith("-") and "=" not in a:
                targets.append(a)
            k += 1
        if sphinx_makefile(d) and any(t not in ("clean", "help") for t in targets):
            return "a Sphinx build (make %s in %s)" % (
                " ".join(targets), os.path.basename(os.path.normpath(d))), []
        return None, []
    if name in RUNNERS:
        if any(a in ("--dry-run", "-h", "--help") + RUNNER_READONLY.get(name, ())
               for a in args):
            return None, []
        return "a battery run (%s without --dry-run)" % name, []
    if name in GATES:
        if any(a in ("-h", "--help") for a in args):
            return None, []
        return "a gate run that launches the solver (%s)" % name, []
    if name == "warmx_report.py":
        sub = [a for a in args if not a.startswith("-")][:1]
        if sub and sub[0] in REPORT_HEAVY and not any(a in ("-h", "--help") for a in args):
            return "a report %s (warmx_report.py %s)" % (sub[0], sub[0]), []
        return None, []
    if name in BROWSER_CHECK:
        if any(a in BROWSER_READONLY for a in args):
            return None, []
        return "the report's browser check (%s)" % name, []
    if name in LAUNCHERS:
        if any(a in ("-h", "--help", LAUNCHERS[name]) for a in args):
            return None, []
        return "a solver launch (%s)" % name, []
    return None, []


def _suite_file(files):
    """The description of a test file among FILES that is a whole suite, or None."""
    for f in files:
        suite = SUITE_FILES.get(base(f))
        if suite:
            return ("a test file that is the whole suite %s (%s; checks.sh suites %s on "
                    "a compute node)" % (suite, base(f), suite))
    return None


def site_value(path, key):
    """The value of KEY in a site file read as data (the last line that sets it, one
    level of quotes removed), or None."""
    val = None
    try:
        with open(path) as f:
            for line in f:
                if line.startswith(key + "="):
                    val = line[len(key) + 1:].rstrip()
    except OSError:
        return None
    if val is not None and len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
        val = val[1:-1]
    return val


def _matches(patterns, names):
    return any(fnmatch.fnmatchcase(n, p) for p in patterns.split() for n in names)


def site_file(ctx):
    """The site file site_env.sh would select (None for none), as it selects it."""
    if "WARMX_SITE_ENV" in ctx.env:
        f = ctx.env["WARMX_SITE_ENV"]
        return f if f and os.path.isfile(f) else None
    for f in sorted(glob.glob(os.path.join(ctx.repo, "skill", "warmx", "reference",
                                           "site-*.env"))):
        hosts = site_value(f, "WARMX_SITE_HOSTS")
        if hosts and _matches(hosts, ctx.hostnames()):
            return f
    return None


def login_node(ctx):
    """True on a login node, False on a compute node, None where no site file is
    selected and the environment does not set WARMX_COMPUTE_HOSTS (the rule does not
    apply).  An empty key makes every host outside a batch job a login node, as it
    does for checks.sh and the batteries (site-template.env)."""
    if any(ctx.env.get(k) for k in ("PBS_JOBID", "SLURM_JOB_ID", "LSB_JOBID")):
        return False
    if "WARMX_COMPUTE_HOSTS" in ctx.env:
        pats = ctx.env["WARMX_COMPUTE_HOSTS"]
    else:
        f = site_file(ctx)
        if f is None:
            return None
        pats = site_value(f, "WARMX_COMPUTE_HOSTS") or ""
    return not (pats.strip() and _matches(pats, ctx.hostnames()))


def check_login_node(cmds, ctx):
    """Refuse on a login node what the agent rules send to a compute node."""
    found, files = [], []
    for cmd, d in walk_dirs(cmds, ctx.cwd):
        what, fs = heavy(cmd, d)
        if what:
            found.append(what)
        files.extend(fs)
    # checks.sh file runs count beside a quick run only: two checks.sh file runs in one
    # call run one after the other and are admitted
    runs = set(files)
    if not any(f.startswith("checks.sh quick ") for f in runs):
        runs = {f for f in runs if not f.startswith(FILE_RUN)}
    if len(runs) > 1:
        found.append("%d test runs in one call" % len(runs))
    if not found:
        return None
    login = login_node(ctx)
    if not login:
        return None
    return ("%s on the login node %s.  Rule (AGENTS.md, Compute and workspace "
            "safety): solver and verify runs, test suites and batches, Sphinx, battery "
            "runs and report builds run on a compute node.  %s"
            % ("; ".join(found), ctx.hostnames()[0], ADMITTED_COMPUTE))


# ------------------------------------------------------------- rule: attribution
_IM = re.I | re.M
ATTRIBUTION_RES = (
    ("a Co-Authored-By trailer", re.compile(r"^[ \t]*co-authored-by[ \t]*:", _IM)),
    ("an assistant's attribution trailer",
     re.compile(r"^[ \t]*(?:generated|assisted|ai-assisted)-by[ \t]*:", _IM)),
    ("a generated-with footer", re.compile(
        r"\bgenerated\s+(?:with|by|using)\s+\[?\s*(?:claude|codex|chatgpt|openai|"
        r"copilot|gemini|cursor|an?\s+(?:ai|llm|assistant)\b|ai\b|llm\b)", re.I)),
    ("an assistant's e-mail", re.compile(r"noreply@anthropic\.com|@openai\.com\b", re.I)),
    ("a session link", re.compile(
        r"\bclaude\.ai/(?:code/)?(?:session|chat|share)|\bchatgpt\.com/(?:codex|share|c)/"
        r"|\bchat\.openai\.com/(?:share|c)/|^[ \t]*[\w-]*session[ \t]*:[ \t]*https?://", _IM)),
)
# options of git commit and git merge whose value is the next word (or the rest of a
# short-option cluster): m and F carry the message, the others are skipped
_MSG_SHORT = {"commit": "mFcCt", "merge": "mFsX"}
_MSG_LONG = ("--message", "--file", "--reuse-message", "--reedit-message", "--template",
             "--author", "--date", "--fixup", "--squash", "--strategy",
             "--strategy-option", "--cleanup", "--trailer")


def commit_messages(sub, args, cmd, d):
    """The message texts a git commit or merge is given (-m, --message, -F, --file;
    -F - reads the command's here-document)."""
    found, k = [], 0                       # found: (option letter, value)
    while k < len(args):
        a = args[k]
        k += 1
        if a == "--":
            break
        if a.startswith("--"):
            name, eq, val = a.partition("=")
            if name in _MSG_LONG:
                if not eq and k < len(args):
                    val, k = args[k], k + 1
                if name in ("--message", "--file"):
                    found.append(("m" if name == "--message" else "F", val))
            continue
        if a.startswith("-") and len(a) > 1:
            for j, ch in enumerate(a[1:], 1):
                if ch in _MSG_SHORT[sub]:
                    val = a[j + 1:]
                    if not val and k < len(args):
                        val, k = args[k], k + 1
                    if ch in "mF":
                        found.append((ch, val))
                    break
    texts = []
    for ch, val in found:
        if ch == "m":
            texts.append(val)
        elif val == "-":
            texts.extend(cmd.stdin)
        elif not is_var(val):
            try:
                with open(os.path.join(d, os.path.expanduser(val)), errors="replace") as f:
                    texts.append(f.read())
            except OSError:
                pass
    return texts


def check_attribution(cmds, ctx):
    """Refuse a commit whose message carries an AI attribution."""
    for cmd, d in walk_dirs(cmds, ctx.cwd):
        g = git_sub(cmd.argv, d)
        if not g or g[0] not in ("commit", "merge"):
            continue
        for text in commit_messages(g[0], g[1], cmd, g[2]):
            for what, rx in ATTRIBUTION_RES:
                if rx.search(text):
                    return ("the message of `git %s` carries %s.  Rule (AGENTS.md, "
                            "Commits): author and committer the repository's identity, "
                            "no AI attribution of any kind (no Co-Authored-By trailer, "
                            "no generated-with footer, no session link), whatever a "
                            "harness default says.  Admitted: the same message without "
                            "those lines." % (g[0], what))
    return None


# --------------------------------------------------------------- rule: generated
GENERATED = {
    "skill/stages/case-setup/warmx_inp_schema.yaml": "skill/stages/case-setup/scripts/build_schema.py",
    "skill/stages/case-setup/warmx_inp_schema.json": "skill/stages/case-setup/scripts/build_schema.py",
    "skill/stages/case-setup/field_registry.json": "skill/stages/case-setup/scripts/build_schema.py",
    "skill/stages/case-setup/case_model.json":
        "skill/stages/case-setup/scripts/build_schema.py (from case_model.yaml)",
    "skill/warmx/reference/warmx-inp-parameters.md": "skill/stages/case-setup/scripts/gen_catalog.py",
    "doc/source/user/parameter_reference.rst": "skill/stages/case-setup/scripts/gen_catalog.py",
    "skill/stages/case-setup/warmx_inp.template.annotated":
        "skill/stages/case-setup/scripts/gen_template.py",
    "src/dependencies.make": "make depend (in src/)",
}
POINTER_RE = re.compile(r"^\.claude/skills/[^/]+/SKILL\.md$")
MARKER_RE = re.compile(r"^\W{0,6}GENERATED\s+(?:from|by)\b")
MARKER_LINES = 12


def checkout_of(path):
    """The WARM-X checkout holding PATH (a directory with AGENTS.md and skill/stages),
    or None."""
    d = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.isfile(os.path.join(d, "AGENTS.md")) and \
                os.path.isdir(os.path.join(d, "skill", "stages")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def check_generated(path, ctx):
    """Refuse a hand edit or write of a generated file."""
    if not path:
        return None
    root = checkout_of(path)
    if root is None:
        return None
    rel = os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")
    how = GENERATED.get(rel)
    if how is None and POINTER_RE.match(rel):
        how = "skill/warmx/scripts/check_skillset.py --write-pointers (from the canonical SKILL.md)"
    if how is None and os.path.isfile(path):
        try:
            with open(path, errors="replace") as f:
                head = [f.readline() for _ in range(MARKER_LINES)]
        except OSError:
            head = []
        for line in head:
            if MARKER_RE.match(line):
                how = "the generator its head names: " + line.strip()[:160]
                break
    if how is None:
        return None
    return ("%s is a generated file.  Rule (AGENTS.md, Parameters, generated files and "
            "citations): a generated file is regenerated, never hand-edited.  Admitted "
            "instead: change its source and regenerate it with %s." % (rel, how))


# ----------------------------------------------------------------------- driver
def decide(event, ctx):
    """The refusal text of one hook event, or None to admit it."""
    tool = event.get("tool_name")
    inp = event.get("tool_input")
    if not isinstance(inp, dict):
        raise ValueError("tool_input is not an object")
    if tool in ("Edit", "Write", "MultiEdit"):
        path = inp.get("file_path")
        if path is not None and not isinstance(path, str):
            raise ValueError("tool_input.file_path is not a string")
        return check_generated(path, ctx)
    if tool == "Bash":
        command = inp.get("command")
        if not isinstance(command, str):
            raise ValueError("tool_input.command is not a string")
        try:
            cmds = parse(command)
        except ParseError as e:
            ctx.notes.append("the command does not parse (%s); not checked" % e)
            return None
        for rule in (check_git_discard, check_attribution, check_login_node):
            why = rule(cmds, ctx)
            if why:
                return why
    return None


def main(stdin=None, env=None, stderr=None):
    stdin = sys.stdin if stdin is None else stdin
    stderr = sys.stderr if stderr is None else stderr
    try:
        event = json.load(stdin)
        if not isinstance(event, dict):
            raise ValueError("the hook input is not a JSON object")
        ctx = Ctx(env=env, cwd=event.get("cwd"))
        why = decide(event, ctx)
    except Exception as e:  # noqa: BLE001 - a guard fault admits the call
        stderr.write("agent_guard: %s: %s; the call is admitted unchecked\n"
                     % (e.__class__.__name__, e))
        return 1
    if why:
        stderr.write("agent_guard refused: %s\n" % why)
        return 2
    if ctx.notes:
        stderr.write("agent_guard: %s; the call is admitted\n" % "; ".join(ctx.notes))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
