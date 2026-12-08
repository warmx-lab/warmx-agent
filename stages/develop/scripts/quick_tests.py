#!/usr/bin/env python3
"""quick_tests.py - the quick tests of a stage: its test files minus its slow list.

Recurring task: every change to a script, test, generator or data format under skill/
takes what checks.sh affected names from here (the tool tier of the develop skill);
after a stage's test cost moves, the slow lists are regenerated from a measurement on
a compute node (checks.sh measure, then the write mode).  The run and measure modes are
reached through checks.sh quick and checks.sh measure, which pass the interpreter and
the pytest words of each suite (the agent guard refuses both called directly on a login
node).

The unit is the test file (a module tests/**/test_*.py of a stage).  Its seconds are
its wall run alone in its own pytest process (collection, every fixture and cache it
needs) less the stage's start-up, the wall of the same command with every test module
ignored (interpreter start, pytest, the stage's conftest).  The quick files of a stage
are those whose seconds, taken smallest first (ties by name), sum with the start-up to
at most BUDGET; tests/slow.list names the others, so the quick files run together take
at most that sum.

  measure <out dir> [--jobs N] [--root R] [--args NAME WORDS ...] [stage ...]
          runs each test module of each named stage (default: every stage with a
          tests/ directory outside NO_QUICK) alone, N side by side (default JOBS),
          with this interpreter, from the stage directory, with its own TMPDIR
          <out dir>/t/<number>; WORDS are the pytest words of the stage's suite
          (checks.sh passes them; the word "tests" is replaced by the file, default:
          the file alone),
          and the stage's start-up STARTS times (the smallest is kept; its row names the
          file "-").  A run that lasts TIMEOUT seconds is ended with status 124; one
          that cannot be started has 127.  Writes <out dir>/files.tsv (a header line,
          then stage, file, wall seconds, pytest exit status), one log per run under
          <out dir>/logs and <out dir>/measure.env (commit, date, host, jobs, the
          posture variables set).  Exit 0 where every run ended with status 0 or 5 (no
          test collected), else 1 naming the files
  write <out dir> [--root R]
          from <out dir>/files.tsv and measure.env, writes or removes the
          tests/slow.list of each stage of the table (stages absent from it are left as
          they are); refuses, before anything is written or removed, a table with a
          status other than 0 or 5, a row given twice, a wall that is no finite number
          of seconds, and a stage of the table without its start-up row or with a test
          module of the tree that has no row, naming them
  run <stage dir> [pytest words]
          pytest (in-process, the words default: tests) of the stage with
          --ignore=<file> for each file of its tests/slow.list; a listed path that is
          no file prints a stale line; above BOUND seconds of wall a WARNING line with
          the regeneration command; where every test module is listed (pytest exits 5)
          the line "<stage> has no quick test" and exit 0
  affected <base> [--root R] [--removal NAME ... --why TEXT]
          from the files under skill/, src/, config/ and doc/ changed since the commit
          <base> (committed, staged, unstaged or untracked, both sides of a move; pages,
          .md and .rst, are the lint tier and left out), one line "<stage> <form>
          <reason>" per stage with a tests/ directory: suite where a file of the stage
          changed other than its test modules (tests/**/test_*.py), its tests/slow.list
          and the report stage's Node tests (a conftest.py, a helper or fixture data
          under tests/ included), tests where only those did (the reason ends with the
          changed test modules its slow list names, which run as files: the others run
          in its quick tests), quick for every other stage; report-js suite where the
          report suite is named or its Node tests changed.  A change of pages only
          names nothing.
          targeted, in place of suite, where every such file is Python whose syntax
          tree is unchanged but for comments (the stage's TEXT_READERS read it) or
          docstrings (also the modules that name it), or where --removal declares that
          the change of stage NAME only removes a retired key, file or option (--why
          states it): its changed test modules, the test modules that import or name a
          changed file (a .py file by its stem in an import, any file by its base name
          in a string constant), its TEXT_READERS where comments or docstrings changed
          and, declared,
          its FIXTURE_HOLDERS; the reason names them as the tests form does.  A
          declared stage stays suite, its reason saying why, where its tests/conftest.py
          changed or names a changed file directly, or a changed file is under its
          SUITE_PATHS.  The declaration is refused (exit 2, before any output) for a
          stage without a change, an added file outside its tests/, or more than
          REMOVAL_CAP added lines there; each added line outside tests/ is printed
          "+ <path>:<line>: <text>".  With report targeted, report-js is named where a
          file under assets/js/ changed, a Node test names a changed file in a string,
          or a changed script registers a JS twin (CaptionTwin)

Stdlib only (write and affected run under Python 3.6), pytest for run.  Exit: run,
pytest's status; measure, 0 or 1 as above; the others 0; every mode 2 on a usage error,
unreadable input, a refused table or a base that is not a commit.
"""
import ast
import math
import os
import shlex
import socket
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
BOUND = 60.0      # s of wall: the bound of one stage's quick tests (AGENTS.md, login node)
# Seconds of the files' walls alone the quick set may sum to: a quarter below BOUND, for
# a shared login node slower than the compute node that measured them.
BUDGET = 45.0
JOBS = 32         # test files measured side by side
TIMEOUT = 3600.0  # s: a measured run that lasts this long is ended (status 124)
START = "-"       # the file word of a stage's start-up row in the table
STARTS = 3        # runs of a stage's start-up; the smallest wall is kept
IGNORE_ALL = ("--ignore-glob=*/test_*.py", "--ignore-glob=*/*_test.py")
POSTURES = ("WARMX_REPORT_FIXTURES", "WARMX_REPORT_BUNDLES", "WARMX_DIAG_RECORDS")
SLOW_LIST = os.path.join("tests", "slow.list")
NO_QUICK = ("report-js",)   # one Node test: the whole suite or nothing
GENERATOR = "skill/stages/develop/scripts/quick_tests.py"
TABLE = "files.tsv"
TABLE_HEAD = ("stage", "file", "wall_s", "status")
PROVENANCE = "measure.env"
PASSED = (0, 5)   # pytest's exit status of a file that passed or collected no test


def die(msg):
    sys.stderr.write("quick_tests.py: %s\n" % msg)
    sys.exit(2)


def read_list(path):
    """The entries of a slow list (comments and blank lines left out)."""
    try:
        with open(path) as f:
            return [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    except FileNotFoundError:
        return []


def stages(root):
    """{name: repository-relative directory} of each stage and each skill beside
    skill/stages that holds a tests/ directory (the suites of checks.sh)."""
    out = {}
    for base in ("skill/stages", "skill"):
        d = os.path.join(root, base)
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else ():
            if n != "stages" and n not in out and os.path.isdir(os.path.join(d, n, "tests")):
                out[n] = base + "/" + n
    return out


def modules_of(stage):
    """The test modules of a stage directory, tests/**/test_*.py, as sorted paths
    relative to it."""
    out = []
    for d, subs, files in os.walk(os.path.join(stage, "tests")):
        subs[:] = [s for s in subs if s != "__pycache__"]
        for f in files:
            if f.startswith("test_") and f.endswith(".py"):
                out.append(os.path.relpath(os.path.join(d, f), stage).replace(os.sep, "/"))
    return sorted(out)


def parse_opts(argv, valued, usage):
    """(positional words, {option: value}) of ARGV; VALUED names the options taking a
    value; --args takes two (NAME WORDS) and may repeat."""
    args, opts, it = [], {"args": {}}, iter(argv)
    for a in it:
        if a == "--args":
            n, w = next(it, None), next(it, None)
            if n is None or w is None:
                die("--args needs a stage and its pytest words: %s" % usage)
            opts["args"][n] = w
        elif a == "--removal" and a in valued:          # repeatable
            opts.setdefault("removal", []).append(
                next(it, None) or die("%s needs a value: %s" % (a, usage)))
        elif a in valued:
            opts[a[2:]] = next(it, None) or die("%s needs a value: %s" % (a, usage))
        elif a.startswith("-"):
            die("unknown option %r: %s" % (a, usage))
        else:
            args.append(a)
    return args, opts


# ----------------------------------------------------------------------- measure
def file_words(words, rel):
    """The pytest words that run the one file REL: the suite's collection word "tests"
    replaced by it, or it appended."""
    out = [rel if w == "tests" else w for w in words]
    return out if rel in out else out + [rel]


def start_words(words):
    """The pytest words of a stage's start-up: its suite with every test module
    ignored (the interpreter, pytest and the stage's conftest are loaded, no test is
    collected)."""
    return (list(words) if "tests" in words else list(words) + ["tests"]) + list(IGNORE_ALL)


def do_measure(argv):
    usage = ("measure <out dir> [--jobs N] [--root R] [--args NAME WORDS ...] "
             "[stage ...]")
    args, opts = parse_opts(argv, ("--jobs", "--root"), usage)
    if not args:
        die("measure needs an output directory: %s" % usage)
    out, names = os.path.abspath(args[0]), args[1:]
    root = os.path.abspath(opts.get("root", ROOT))
    try:
        jobs = int(opts.get("jobs", JOBS))
    except ValueError:
        jobs = 0
    if jobs < 1:
        die("--jobs needs a positive integer")
    known = stages(root)
    for n in names:
        if n not in known or n in NO_QUICK:
            die("no stage '%s' with test modules (stages: %s)"
                % (n, " ".join(sorted(k for k in known if k not in NO_QUICK))))
    names = sorted(set(names)) or sorted(k for k in known if k not in NO_QUICK)
    todo = []
    for n in names:
        words = shlex.split(opts["args"].get(n, ""))
        mods = modules_of(os.path.join(root, known[n]))
        todo += [(n, START, start_words(words))] * (STARTS if mods else 0)
        todo += [(n, rel, file_words(words, rel)) for rel in mods]
    if not todo:
        die("no test module in the stages named")
    os.makedirs(out, exist_ok=True)
    commit = subprocess.run(["git", "-C", root, "rev-parse", "--short=9", "HEAD"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            universal_newlines=True).stdout.strip() or "unknown"
    with open(os.path.join(out, PROVENANCE), "w") as f:
        f.write("commit=%s\ndate=%s\nhost=%s\njobs=%d\nposture=%s\n"
                % (commit, time.strftime("%Y-%m-%d"), socket.gethostname().split(".")[0],
                   jobs, ",".join(v for v in POSTURES if os.environ.get(v)) or "plain"))
    rows, lock, queue = {}, threading.Lock(), list(range(len(todo)))

    def one(i):
        # every index gets a row: 124 a run ended at TIMEOUT, 127 one that did not start
        name, rel, words = todo[i]
        fid = "start%d" % i if rel == START else rel.replace("/", "_")
        tmp = os.path.join(out, "t", "%04d" % i)       # short: programs launch under it
        log = os.path.join(out, "logs", name, fid + ".txt")
        t0, rc = time.monotonic(), 127
        try:
            for d in (tmp, os.path.dirname(log)):
                os.makedirs(d, exist_ok=True)
            with open(log, "w") as f:
                try:
                    rc = subprocess.run([sys.executable, "-I", "-m", "pytest"] + words,
                                        cwd=os.path.join(root, known[name]),
                                        env=dict(os.environ, TMPDIR=tmp),
                                        stdin=subprocess.DEVNULL, stdout=f,
                                        stderr=subprocess.STDOUT, timeout=TIMEOUT).returncode
                except subprocess.TimeoutExpired:
                    rc = 124
                    f.write("quick_tests.py: ended after %.0f s\n" % TIMEOUT)
        except Exception as e:           # the row states the failure; the log may not exist
            sys.stderr.write("quick_tests.py: %s %s: %s\n" % (name, rel, e))
        finally:
            with lock:
                rows[i] = (name, rel, time.monotonic() - t0, rc)

    def worker():
        while True:
            with lock:
                if not queue:
                    return
                i = queue.pop(0)
            one(i)

    threads = [threading.Thread(target=worker) for _ in range(min(jobs, len(todo)))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    # one start-up row per stage: the smallest wall, and a status that did not pass
    # where any of its runs has one
    table = []
    for n in names:
        runs = [rows[i] for i in range(len(todo)) if todo[i][0] == n and todo[i][1] == START]
        if runs:
            failed = [r[3] for r in runs if r[3] not in PASSED]
            table.append((n, START, min(r[2] for r in runs), failed[0] if failed else 5))
        table += [rows[i] for i in range(len(todo)) if todo[i][0] == n and todo[i][1] != START]
    with open(os.path.join(out, TABLE), "w") as f:
        f.write("\t".join(TABLE_HEAD) + "\n")
        for row in table:
            f.write("%s\t%s\t%.2f\t%d\n" % row)
    for n in names:
        mine = [r for r in table if r[0] == n and r[1] != START]
        start = [r[2] for r in table if r[0] == n and r[1] == START]
        print("%-13s %4d files %7.1f s alone; start-up %.2f s"
              % (n, len(mine), sum(r[2] for r in mine), start[0] if start else 0.0))
    print("measure: %d files, %d jobs; table %s"
          % (sum(1 for r in table if r[1] != START), jobs, os.path.join(out, TABLE)))
    bad = [r for r in table if r[3] not in PASSED]
    for name, rel, _wall, rc in bad:
        print("measure: FAILED %s %s (exit %d), logs under %s"
              % (name, "its start-up" if rel == START else rel, rc,
                 os.path.join(out, "logs", name)))
    return 1 if bad else 0


# ------------------------------------------------------------------------- write
def select_quick(walls, start=0.0, budget=BUDGET):
    """(quick files, slow files, quick seconds) of {file: wall seconds alone} and the
    stage's start-up seconds: a file's seconds are its wall less the start-up (at least
    0); the files are taken smallest first (ties by name) while the start-up plus their
    seconds stays at most BUDGET; sums in hundredths, so the choice is exact."""
    base = int(round(start * 100))
    cents = {f: max(0, int(round(s * 100)) - base) for f, s in walls.items()}
    cap, total, quick = int(round(budget * 100)), base, []
    for f in sorted(cents, key=lambda k: (cents[k], k)):
        if total + cents[f] > cap:
            break
        quick.append(f)
        total += cents[f]
    return sorted(quick), sorted(set(cents) - set(quick)), total / 100.0


def read_table(path):
    """{stage: {file: (wall seconds, status)}} of a files.tsv."""
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except (IOError, OSError) as e:
        die("cannot read %s: %s" % (path, e))
    if not lines or tuple(lines[0].split("\t")) != TABLE_HEAD:
        die("%s: the first line is not the header %s" % (path, "\t".join(TABLE_HEAD)))
    table = {}
    for k, ln in enumerate(lines[1:], 2):
        cols = ln.split("\t")
        try:
            name, rel, wall, rc = cols[0], cols[1], float(cols[2]), int(cols[3])
            if len(cols) != 4 or not (math.isfinite(wall) and wall >= 0):
                raise ValueError
        except (IndexError, ValueError):
            die("%s line %d: not a row of stage, file, wall seconds, status" % (path, k))
        if rel in table.setdefault(name, {}):
            die("%s line %d: a second row of %s %s" % (path, k, name, rel))
        table[name][rel] = (wall, rc)
    return table


def read_provenance(out):
    prov = {}
    try:
        with open(os.path.join(out, PROVENANCE)) as f:
            for ln in f:
                k, sep, v = ln.strip().partition("=")
                if sep:
                    prov[k] = v
    except FileNotFoundError:
        pass
    missing = [k for k in ("commit", "date", "host", "jobs", "posture") if not prov.get(k)]
    if missing:
        die("%s/%s does not state %s" % (out, PROVENANCE, ", ".join(missing)))
    return prov


def write_list(path, name, slow, walls, start, quick_sum, prov):
    head = [
        "# GENERATED by %s write; regenerate, never hand-edit." % GENERATOR,
        "# The test files that checks.sh quick %s leaves out.  A file's seconds are" % name,
        "# its wall run alone in its own pytest process less the stage's start-up (the",
        "# same command with every test module ignored); the quick files are those whose",
        "# seconds, taken smallest first (ties by name), sum with the start-up to at most",
        "# %.0f s; the rest are listed." % BUDGET,
        "# Measured: commit %s, %s, host %s, %s jobs side by side, posture %s."
        % (prov["commit"], prov["date"], prov["host"], prov["jobs"], prov["posture"]),
        "# Start-up: %.2f s.  Files: %d, %.1f s alone; quick: %d, %.1f s with the start-up;"
        % (start, len(walls), sum(walls.values()), len(walls) - len(slow), quick_sum),
        "# listed: %d, %.1f s alone." % (len(slow), sum(walls[f] for f in slow)),
        "# Regenerate: checks.sh measure on a compute node, then",
        "#   python3 -I %s write <its output directory>" % GENERATOR,
    ]
    with open(path, "w") as f:
        f.write("\n".join(head + slow) + "\n")


def do_write(argv):
    usage = "write <out dir> [--root R]"
    args, opts = parse_opts(argv, ("--root",), usage)
    if len(args) != 1 or not os.path.isdir(args[0]) or opts["args"]:
        die("write needs one measurement directory: %s" % usage)
    out, root = args[0], os.path.abspath(opts.get("root", ROOT))
    table = read_table(os.path.join(out, TABLE))
    prov = read_provenance(out)
    known = stages(root)
    bad = ["%s %s (exit %d)" % (n, "its start-up" if rel == START else rel, rc)
           for n in sorted(table)
           for rel, (_w, rc) in sorted(table[n].items()) if rc not in PASSED]
    if bad:
        die("the table holds files that did not pass, whose wall is not their cost: %s; "
            "measure again once they pass" % "; ".join(bad))
    plan, unmeasured = [], []
    for n in sorted(table):
        if n not in known:
            print("%-13s no tests/ directory in this tree: skipped" % n)
            continue
        mods = modules_of(os.path.join(root, known[n]))
        unmeasured += ["%s %s" % (n, "its start-up" if m == START else m)
                       for m in [START] + mods if m not in table[n]]
        plan.append((n, {m: table[n][m][0] for m in mods if m in table[n]},
                     table[n].get(START, (0.0, 5))[0]))
    if unmeasured:
        die("test modules of the tree without a row in the table: %s; measure their "
            "stages again" % "; ".join(unmeasured))
    for n, walls, start in plan:
        quick, slow, quick_sum = select_quick(walls, start)
        path = os.path.join(root, known[n], SLOW_LIST)
        if slow:
            write_list(path, n, slow, walls, start, quick_sum, prov)
            what = "wrote %s: %d files" % (os.path.relpath(path, root), len(slow))
        else:
            what = "fits"
            if os.path.exists(path):
                os.remove(path)
                what += "; removed %s" % os.path.relpath(path, root)
        print("%-13s %4d files %7.1f s; quick %4d files %5.1f s; %s"
              % (n, len(walls), sum(walls.values()), len(quick), quick_sum, what))
    return 0


# --------------------------------------------------------------------------- run
def do_run(argv):
    if not argv:
        die("run needs a stage directory: run <stage dir> [pytest words]")
    stage = os.path.abspath(argv[0])
    if not os.path.isdir(os.path.join(stage, "tests")):
        die("no tests/ directory in %s" % stage)
    import pytest
    listed = read_list(os.path.join(stage, SLOW_LIST))
    ignored = [e for e in listed if os.path.isfile(os.path.join(stage, e))]
    name = os.path.basename(stage)
    for e in listed:
        if e not in ignored:
            print("quick_tests: stale: %s is no file: regenerate the slow list" % e)
    os.chdir(stage)
    t0 = time.monotonic()
    rc = int(pytest.main((argv[1:] or ["tests"]) + ["--ignore=" + e for e in ignored]))
    wall = time.monotonic() - t0
    print("quick_tests: %s %.1f s wall; %d test files left out by %s"
          % (name, wall, len(ignored), SLOW_LIST))
    if wall > BOUND:
        print("quick_tests: WARNING %s took %.0f s, above the %.0f s bound of the quick "
              "tests: regenerate the slow lists (checks.sh measure on a compute node, "
              "then python3 -I %s write <its output directory>)"
              % (name, wall, BOUND, GENERATOR))
    mods = modules_of(stage)
    if rc == 5 and mods and set(mods) <= set(ignored):
        print("quick_tests: %s has no quick test" % name)
        return 0
    return rc


# ---------------------------------------------------------------------- affected
TOPS = ("skill", "src", "config", "doc")   # a change here takes the quick tests
PAGE_EXT = (".md", ".rst")                 # a page is the lint tier
JS_TESTS = ("skill/stages/report/tests/js/", "skill/stages/report/tests/test_report_js.py")


JS_ASSETS = "skill/stages/report/assets/js/"   # the page scripts the Node tests read
JS_TWIN = "CaptionTwin("                       # a report script that registers a JS twin
# The test modules that hold a stage's committed generated fixtures to their generators
# (report developing.md, Generated fixtures and assets): a declared removal in the stage
# runs them.
FIXTURE_HOLDERS = {"report": ("tests/test_report_article.py", "tests/test_report_compare.py")}
# The test modules that read the text of every file of a stage (site paths, vocabulary,
# citations): a change of comments or docstrings runs them.
TEXT_READERS = {"report": ("tests/test_report_contracts.py",)}
# Paths of a stage whose change keeps its suite under a declared removal: the bundle
# schema, whose lost member is a major version every viewer reads.
SUITE_PATHS = {"report": ("assets/schema/",)}
REMOVAL_CAP = 40   # added lines outside tests/ a declared removal admits


def git_lines(root, *a):
    p = subprocess.run(["git", "-C", root] + list(a), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    if p.returncode:
        die("git %s: %s" % (" ".join(a), p.stderr.strip()))
    return [f for f in p.stdout.splitlines() if f]


def changed_files(root, base):
    """The non-page files under TOPS changed since BASE (committed, staged, unstaged or
    untracked; a moved file by both its paths)."""
    if subprocess.run(["git", "-C", root, "rev-parse", "--verify", "-q", base + "^{commit}"],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        die("not a commit: %s" % base)
    fs = set(git_lines(root, "diff", "--name-only", "--no-renames", base, "--", *TOPS) +
             git_lines(root, "ls-files", "-o", "--exclude-standard", "--", *TOPS))
    return sorted(f for f in fs if not f.lower().endswith(PAGE_EXT))


def is_test_module(f):
    """A test module of a stage's pytest suite (the Node tests are report-js)."""
    b = os.path.basename(f)
    return b.startswith("test_") and b.endswith(".py") and not f.startswith(JS_TESTS)


def str_value(n):
    """The value of a string constant node (ast.Str under Python 3.6), else None."""
    if type(n).__name__ == "Str":
        return n.s
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return n.value
    return None


def strip_docstrings(tree):
    """TREE with the docstring of the module, each class and each function removed."""
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) \
                and n.body and isinstance(n.body[0], ast.Expr) \
                and str_value(n.body[0].value) is not None:
            n.body = n.body[1:]
    return tree


def text_change(root, base, f):
    """'comments' where the Python file F (present at BASE and in the tree) has the
    syntax tree it had at BASE, 'docstrings' where it has once docstrings are removed
    from both, else None (a logic change, or not such a file).  A changed file mode or
    interpreter line (#!) is a change of how the file runs: None."""
    if not f.endswith(".py") or not os.path.isfile(os.path.join(root, f)):
        return None
    p = subprocess.run(["git", "-C", root, "show", "%s:%s" % (base, f)],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if p.returncode:
        return None
    if any(" mode change " in ln for ln in git_lines(root, "diff", "--summary", "--no-renames",
                                                       base, "--", f)):
        return None
    with open(os.path.join(root, f), "rb") as fh:
        text = fh.read()
    first = (p.stdout.split(b"\n", 1)[0], text.split(b"\n", 1)[0])
    if first[0] != first[1] and any(x.startswith(b"#!") for x in first):
        return None
    try:
        new = ast.parse(text)
        old = ast.parse(p.stdout)
    except (SyntaxError, ValueError):
        return None
    if ast.dump(old) == ast.dump(new):
        return "comments"
    if ast.dump(strip_docstrings(old)) == ast.dump(strip_docstrings(new)):
        return "docstrings"
    return None


_NAMES = {}


def names_in(path):
    """The names a Python file states: the first component of each module it imports
    (level 0), each name it imports, and the base name of each string constant.  A
    file that does not parse names everything (None)."""
    if path not in _NAMES:
        try:
            with open(path, "rb") as fh:
                tree = ast.parse(fh.read())
        except (OSError, SyntaxError, ValueError):
            _NAMES[path] = None
            return None
        out = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                out.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom):
                if n.module and not n.level:
                    out.add(n.module.split(".")[0])
                out.update(a.name for a in n.names)
            else:
                v = str_value(n)
                if v is not None and "\n" not in v:
                    out.add(os.path.basename(v.strip()))
        _NAMES[path] = out
    return _NAMES[path]


def names_file(path, f):
    """Whether the Python file PATH names the changed file F: a .py file by its stem
    in an import or a string, any file by its base name in a string."""
    got = names_in(path)
    b = os.path.basename(f)
    stem = b[:-3] if b.endswith(".py") else None
    return got is None or b in got or (stem is not None and stem in got)


def added_lines(root, base, paths):
    """[(path, line, text)] of the lines PATHS add since BASE (the tree against it); the
    prefixes are fixed, so no diff configuration of the site moves the file headers,
    which are read only between a "diff --git" line and the first hunk."""
    if not paths:
        return []
    out, path, k, head = [], None, 0, False
    for ln in git_lines(root, "diff", "-U0", "--no-renames", "--no-color", "--no-ext-diff",
                        "--src-prefix=a/", "--dst-prefix=b/", base, "--", *paths):
        if ln.startswith("diff --git "):
            path, head = None, True
        elif head and ln.startswith("+++ "):
            path = ln[6:] if ln.startswith("+++ b/") else None
        elif ln.startswith("@@"):
            head = False
            k = int(ln.split("+", 1)[1].split()[0].split(",")[0])
        elif ln.startswith("+") and path and not head:
            out.append((path, k, ln[1:]))
            k += 1
    return out


def numstat(root, base, paths):
    """(added, deleted) lines of PATHS since BASE."""
    a = d = 0
    for ln in git_lines(root, "diff", "--numstat", "--no-renames", base, "--", *paths) \
            if paths else ():
        x, y = ln.split("\t")[:2]
        a += int(x) if x.isdigit() else 0
        d += int(y) if y.isdigit() else 0
    return a, d


def selection(root, d, rels, files):
    """The reason's tail of the test modules RELS (stage-relative): those of the slow
    list run as files (repository-relative), the others in the quick tests."""
    slow = set(read_list(os.path.join(root, d, SLOW_LIST)))
    rels = sorted(r for r in set(rels) if os.path.isfile(os.path.join(root, d, r)))
    quick = [r for r in rels if r not in slow]
    run = [d + "/" + r for r in rels if r in slow]
    files += run
    return "".join(["; in the quick tests: " + " ".join(quick) if quick else "",
                    "; as files: " + " ".join(run) if run else ""])


def targeted(root, base, name, d, fs, kinds, declared):
    """(form, reason) of stage NAME whose changed files FS other than its test modules
    are classed by KINDS {file: 'comments' | 'docstrings' | None}, DECLARED a removal."""
    conftests = [f for f in fs if os.path.basename(f) == "conftest.py"]
    cf = os.path.join(root, d, "tests", "conftest.py")
    if declared and any(kinds[f] is None for f in kinds):
        why = None
        if any(kinds[f] is None for f in conftests):
            why = "its tests/conftest.py changed (it reaches every module)"
        elif os.path.isfile(cf):
            named = [f for f in kinds if kinds[f] is None and names_file(cf, f)]
            if named:
                why = "tests/conftest.py names %s (it reaches every module)" \
                    % " ".join(f[len(d) + 1:] for f in named)
        under = [f for f in fs if f[len(d) + 1:].startswith(SUITE_PATHS.get(name, ()))]
        if why is None and under:
            why = "%s changed (every bundle reads it)" % " ".join(f[len(d) + 1:]
                                                                    for f in under)
        if why:
            return "suite", "removal declared, but %s" % why
    mods = modules_of(os.path.join(root, d))
    pick = [f[len(d) + 1:] for f in fs if is_test_module(f)]
    unnamed = []
    for f in sorted(kinds):
        if kinds[f] == "comments":
            continue
        hit = [m for m in mods if names_file(os.path.join(root, d, m), f)]
        pick += hit
        if not hit:
            unnamed.append(f[len(d) + 1:])
    if any(kinds.values()):
        pick += TEXT_READERS.get(name, ())
    if declared:
        pick += FIXTURE_HOLDERS.get(name, ())
    files = []
    tail = selection(root, d, pick, files)
    nf = "%d file%s" % (len(fs), "" if len(fs) == 1 else "s")
    if declared and any(k is None for k in kinds.values()):
        out = [f for f in fs if not f.startswith(d + "/tests/")]
        head = "removal: changed %s (+%d -%d lines outside tests/)" \
            % ((nf,) + numstat(root, base, out))
    else:
        what = sorted(set(k for k in kinds.values()))
        head = "%s only in %s" % (" or ".join(what), nf)
    if unnamed:
        tail += "; no test module names %s" % " ".join(unnamed)
    return "targeted", head + tail


def js_reached(root, base, fs, kinds):
    """Why the report stage's Node tests read a change of FS, or None: a page script
    under assets/js/ changed, a Node test names a changed file in a string, or a changed
    script registers a JS twin."""
    for f in fs:
        if f.startswith(JS_ASSETS):
            return "%s changed" % f
    js = os.path.join(root, JS_TESTS[0])
    text = ""
    for n in sorted(os.listdir(js)) if os.path.isdir(js) else ():
        if n.endswith(".js"):
            with open(os.path.join(js, n), encoding="utf-8", errors="replace") as fh:
                text += fh.read()
    for f in fs:
        b = os.path.basename(f)
        if any(q + b + q in text for q in "'\"`"):
            return "a Node test reads %s" % b
    for f in fs:
        if kinds.get(f, "") is not None or not f.endswith(".py"):
            continue
        old = subprocess.run(["git", "-C", root, "show", "%s:%s" % (base, f)],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
        new = b""
        if os.path.isfile(os.path.join(root, f)):
            with open(os.path.join(root, f), "rb") as fh:
                new = fh.read()
        if JS_TWIN.encode() in old + new:
            return "%s registers a JS twin" % os.path.basename(f)
    return None


def do_affected(argv):
    usage = "affected <base> [--root R] [--removal NAME ... --why TEXT]"
    args, opts = parse_opts(argv, ("--root", "--removal", "--why"), usage)
    if len(args) != 1 or opts["args"]:
        die("affected needs one base commit: %s" % usage)
    root = os.path.abspath(opts.get("root", ROOT))
    removal, why = opts.get("removal", []), opts.get("why")
    if removal and not (why or "").strip():
        die("--removal needs --why <what the change removes>: %s" % usage)
    if why is not None and not removal:
        die("--why states a declared removal: it needs --removal <stage>: %s" % usage)
    base = args[0]
    changed = changed_files(root, base)
    known = stages(root)
    added = []
    for n in removal:
        if n not in known:
            die("--removal %s: no stage with a tests/ directory (stages: %s)"
                % (n, " ".join(sorted(known))))
        d = known[n]
        fs = [f for f in changed if f.startswith(d + "/")]
        if not fs:
            die("--removal %s: the stage has no change since %s" % (n, base))
        out = [f for f in fs if not f.startswith(d + "/tests/")]
        new = set(git_lines(root, "diff", "--name-only", "--no-renames", "--diff-filter=A",
                            base, "--", d) +
                  git_lines(root, "ls-files", "-o", "--exclude-standard", "--", d))
        for f in out:
            if f in new:
                die("--removal %s: a removal adds no file: %s" % (n, f))
        lines = added_lines(root, base, out)
        na = max(len(lines), numstat(root, base, out)[0])
        if na > REMOVAL_CAP:
            die("--removal %s: a removal adds at most %d lines outside tests/: %d"
                % (n, REMOVAL_CAP, na))
        added += lines
    if not changed:
        return 0
    first, rest, forms = [], [], {}
    for name, d in known.items():
        fs = [f for f in changed if f.startswith(d + "/")]
        tests = [f for f in fs if f.startswith(d + "/tests/")]
        nf = "%d file%s" % (len(fs), "" if len(fs) == 1 else "s")
        mods = [f for f in tests if is_test_module(f)]
        own = [f for f in tests if f == d + "/" + SLOW_LIST or f.startswith(JS_TESTS)]
        others = [f for f in fs if not is_test_module(f) and f not in own]
        kinds = {f: text_change(root, base, f) for f in others}
        if others and (name in removal or all(kinds.values())):
            forms[name] = (fs, kinds)
            first.append((name,) + targeted(root, base, name, d, fs, kinds,
                                            name in removal))
        elif len(tests) < len(fs):
            first.append((name, "suite", "changed %s, not all under tests/" % nf))
        elif len(mods) + len(own) < len(fs):
            first.append((name, "suite", "changed %s under tests/, not all test modules"
                          % nf))
        elif fs:
            # a module outside the slow list runs in the quick tests: only a listed one
            # runs as a file, so no test runs twice
            slow = set(read_list(os.path.join(root, d, SLOW_LIST)))
            run = [f for f in mods if f[len(d) + 1:] in slow
                   and os.path.isfile(os.path.join(root, f))]
            first.append((name, "tests", "changed %s under tests/%s%s"
                          % (nf, (": " + " ".join(run)) if run else "",
                             "; removal declared, nothing outside tests/ changed"
                             if name in removal else "")))
        else:
            rest.append((name, "quick", "changed %d file%s elsewhere"
                         % (len(changed), "" if len(changed) == 1 else "s")))
    # the Node tests run only in the suite report-js (the report quick tests leave it out)
    if any(f.startswith(JS_TESTS) for f in changed) or ("report", "suite") in \
            [r[:2] for r in first]:
        first.append(("report-js", "suite", "the report stage's Node tests"))
    elif "report" in forms:
        js = js_reached(root, base, *forms["report"])
        if js:
            first.append(("report-js", "suite", "the report stage's Node tests: " + js))
    for row in first + rest:
        print("%-13s %-5s %s" % row)
    for path, k, text in added:
        print("+ %s:%d: %s" % (path, k, text))
    return 0


def main(argv):
    modes = {"measure": do_measure, "write": do_write, "run": do_run,
             "affected": do_affected}
    if not argv or argv[0] not in modes:
        sys.stderr.write(__doc__)
        return 2
    return modes[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
