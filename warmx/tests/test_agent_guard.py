"""agent_guard.py refuses what each rule guards and admits what the rules allow.

Recurring task: guards skill/warmx/scripts/agent_guard.py, the pre-tool-call hook of
.claude/settings.json, whenever a rule, a pattern or the hook settings change.  Every
rule is read on planted inputs in both forms, the refused and the admitted one: git
work trees and checkouts are planted under tmp_path, the host is named by the test
(Ctx(hostnames=...)) and the environment is a dict, so no result depends on the host
that runs the suite.  Strings the lints scan for are assembled from pieces.
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
SCRIPT = os.path.join(ROOT, "skill", "warmx", "scripts", "agent_guard.py")
spec = importlib.util.spec_from_file_location("agent_guard_t", SCRIPT)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

HAVE_GIT = shutil.which("git") is not None
needs_git = pytest.mark.skipif(not HAVE_GIT, reason="git is not available")
LOGIN = {"WARMX_COMPUTE_HOSTS": "cn*"}           # the host below is not a cn*
HOSTS = ["login1", "login1.example.org"]
CAB = "Co-Authored" + "-By"


def ctx(cwd, env=None, **kw):
    return g.Ctx(env=dict(LOGIN if env is None else env), cwd=str(cwd),
                 hostnames=kw.pop("hostnames", HOSTS), **kw)


def bash(cmd, cwd, env=None, **kw):
    """The refusal of a Bash event (None: admitted) and the context's notes."""
    c = ctx(cwd, env, **kw)
    return g.decide({"tool_name": "Bash", "tool_input": {"command": cmd}}, c), c.notes


# ------------------------------------------------------------------------ parser
def test_parser_splits_commands_and_keeps_heredocs_as_data():
    cmds = g.parse("cd doc && make html; a | b\ncat <<'EOF' > f\npytest tests\nEOF\necho x")
    assert [c.argv for c in cmds] == [["cd", "doc"], ["make", "html"], ["a"], ["b"],
                                      ["cat"], ["echo", "x"]]
    assert cmds[4].stdin == ["pytest tests"]


def test_parser_reads_substitutions_shells_and_loops():
    cmds = g.parse('echo "$(git status)"; bash -lc "cd x; make"; '
                   "for f in a b; do pytest $f; done")
    argvs = [c.argv for c in cmds]
    assert ["git", "status"] in argvs and ["cd", "x"] in argvs and ["make"] in argvs
    assert [c.in_loop for c in cmds if c.argv[0] == "pytest"] == [True]
    msg = g.parse("git commit -m \"$(cat <<'EOF'\nSubject (it's fine)\nEOF\n)\"")[-1]
    assert msg.argv[:3] == ["git", "commit", "-m"] and "it's fine" in msg.argv[3]


def test_parser_refuses_unbalanced_quotes():
    with pytest.raises(g.ParseError):
        g.parse("echo 'unterminated")


def test_wrappers_and_interpreters():
    assert g.strip_wrappers(["FOO=1", "timeout", "-s", "KILL", "60", "nice", "-n", "5",
                             "numactl", "--cpunodebind=4-7", "mpirun", "x"]) == ["mpirun", "x"]
    assert g.program(["$PY", "-I", "-m", "pytest", "t.py"]) == ("module:pytest", ["t.py"])
    assert g.program(["bash", "-x", "a/run_battery.sh", "r"]) == ("run_battery.sh", ["r"])
    assert g.program(["python3", "-I", "s/warmx_report.py", "build"]) == (
        "warmx_report.py", ["build"])
    assert g.program(["node", "--max-old-space-size=4096", "s/browser_check.js", "b"]) == (
        "browser_check.js", ["b"])
    assert g.program(["node", "-r", "m", "s/x.js"]) == ("x.js", [])
    assert g.program(["node", "--test", "t.test.js"]) == ("node", ["--test", "t.test.js"])
    assert g.program(["node", "-e", "1"]) == ("node", ["-e", "1"])


# ------------------------------------------------------------- rule: git_discard
def _git(cwd, *args):
    subprocess.check_call(["git", "-c", "user.name=t", "-c", "user.email=t@example.org"]
                          + list(args), cwd=str(cwd), stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)


@pytest.fixture
def work(tmp_path):
    """A work tree: changed.txt modified, clean.txt and sub/clean2.txt unchanged,
    untracked.txt untracked, a second branch named other."""
    if not HAVE_GIT:
        pytest.skip("git is not available")
    w = tmp_path / "w"
    (w / "sub").mkdir(parents=True)
    for name in ("changed.txt", "clean.txt", "sub/clean2.txt"):
        (w / name).write_text("one\n")
    _git(w, "init", "-q")
    _git(w, "add", "-A")
    _git(w, "commit", "-q", "-m", "init")
    _git(w, "branch", "other")
    (w / "changed.txt").write_text("two\n")
    return w


@needs_git
@pytest.mark.parametrize("cmd", [
    "git checkout -- changed.txt",
    "git checkout HEAD -- changed.txt",
    "git checkout changed.txt",
    "git checkout .",
    "git checkout -f other",
    "git restore changed.txt",
    "git restore --worktree --source=HEAD changed.txt",
    "git restore -SW .",
    "git stash",
    "git stash push -m keep -- changed.txt",
    "git stash save wip",
    "cd sub && git checkout -- ../changed.txt",
    "echo start; git -C sub checkout -- ../changed.txt",
])
def test_git_discard_refused(work, cmd):
    why, _notes = bash(cmd, work)
    assert why and "uncommitted changes in" in why and "changed.txt" in why
    assert "inverse edit" in why


@needs_git
@pytest.mark.parametrize("cmd", [
    "git checkout -- clean.txt sub/clean2.txt",
    "git checkout other",
    "git checkout -b topic",
    "git restore --staged changed.txt",
    "git stash list",
    "git stash pop",
    "git stash push -- clean.txt",
    "git status; git diff changed.txt",
])
def test_git_discard_admitted(work, cmd):
    assert bash(cmd, work) == (None, [])


@needs_git
def test_git_stash_reads_untracked_only_when_it_takes_them(work):
    _git(work, "checkout", "-q", "--", "changed.txt")          # a clean tree
    (work / "untracked.txt").write_text("u\n")
    assert bash("git stash", work)[0] is None
    why, _ = bash("git stash -u", work)
    assert why and "untracked.txt" in why


def test_git_discard_admits_when_git_does_not_answer(tmp_path):
    def slow(args, cwd):
        raise subprocess.TimeoutExpired(args, 1)
    why, notes = bash("git checkout -- x", tmp_path, git=slow)
    assert why is None and "not checked" in notes[0]


# -------------------------------------------------------------- rule: login_node
@pytest.fixture
def tree(tmp_path):
    """A checkout-shaped tree with test files, a Sphinx doc directory and src/."""
    t = tmp_path / "repo"
    for rel in ("tests/test_a.py", "tests/test_b.py", "src/Makefile", "doc/conf.py"):
        p = t / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    (t / "doc" / "Makefile").write_text("SPHINXBUILD = sphinx-build\nhelp:\n")
    return t


@pytest.mark.parametrize("cmd,what", [
    ("python3 -m pytest tests", "a pytest run of a directory"),
    ("pytest -q", "collects its directory"),
    ("pytest tests/test_a.py tests/test_b.py", "2 test files"),
    ("pytest tests/test_a.py && $PY -I -m pytest tests/test_b.py", "2 test runs"),
    ("pytest tests/test_*.py", "2 test files"),
    ("for f in tests/test_*.py; do pytest $f; done", "inside a loop"),
    ("ls tests/*.py | xargs -n1 pytest -q", "xargs"),
    ("printf 'run\\ngrid\\n' | xargs -P4 -I{} skill/stages/develop/scripts/checks.sh quick {}",
     "a batch of runs through xargs"),
    ("ls tests/test_*.py | xargs -n1 checks.sh file", "a batch of runs through xargs"),
    ("ls tests/test_*.py | xargs -I{} checks.sh file {}", "a batch of runs through xargs"),
    ("printf 'run\\ngrid\\n' | xargs --max-procs 4 -n1 checks.sh quick", "through xargs"),
    ("printf 'run\\ngrid\\n' | xargs --max-args 1 checks.sh quick", "through xargs"),
    ("ls tests/test_*.py | xargs --delimiter '\\n' -n1 checks.sh file", "through xargs"),
    ("printf 'run\\ngrid\\n' | xargs -I {} bash -c 'checks.sh quick {}'", "through xargs"),
    ("ls tests/test_*.py | xargs --replace=F sh -c 'echo F; pytest -q F'", "through xargs"),
    ("node --test tests", "node --test"),
    ("skill/stages/develop/scripts/checks.sh suites run", "checks.sh suites"),
    ("bash checks.sh suites", "checks.sh suites"),
    ("skill/stages/develop/scripts/checks.sh quick", "checks.sh quick of no stage"),
    ("checks.sh quick run grid", "checks.sh quick of 2 stages"),
    ("for s in run grid; do checks.sh quick $s; done", "checks.sh quick inside a loop"),
    ("checks.sh quick run; checks.sh quick grid", "2 test runs in one call"),
    ("checks.sh quick run; pytest tests/test_a.py", "2 test runs in one call"),
    ("checks.sh affected origin/master --run", "checks.sh affected --run"),
    ("skill/stages/develop/scripts/checks.sh measure --jobs 8 report",
     "test runs side by side (checks.sh measure)"),
    ("python3 -I skill/stages/develop/scripts/quick_tests.py measure /tmp/m grid",
     "test runs side by side (quick_tests.py measure)"),
    ("python3 -I skill/stages/develop/scripts/quick_tests.py run skill/stages/report",
     "quick_tests.py run called directly"),
    ("checks.sh quick run; checks.sh file skill/warmx/tests/test_lints.py",
     "2 test runs in one call"),
    ("cd doc && make html", "a Sphinx build"),
    ("make -C doc html SPHINXBUILD=x", "a Sphinx build"),
    ("sphinx-build -b html doc doc/_build", "a Sphinx build"),
    ('bash -c "cd doc; make html"', "a Sphinx build"),
    ("bash skill/stages/validate/amr_battery/run_battery.sh rig OLD NEW", "battery run"),
    ("run_verify.sh --bin-dir x", "battery run"),
    ("run_verify.sh --census-only", "battery run"),
    ("bash twin_reflect.sh ./warmx.5e6f7a8b work", "gate run"),
    ('"$WARMX_REPORT_PYTHON" -I skill/stages/report/scripts/warmx_report.py build r',
     "a report build"),
    ("python3 warmx_report.py sweep root --jobs 1", "a report sweep"),
    ("python3 browser_check.py bundle", "browser check"),
    ("node skill/stages/report/scripts/browser_check.js b", "browser check"),
    ('"$WARMX_NODE" browser_check.js --modes all b', "browser check"),
    ("bash skill/stages/run/scripts/preflight.sh -np 4 > run.log 2>&1", "a solver launch"),
    ("bash skill/examples/Packet2/run_example.sh --run-dir r --src s", "a solver launch"),
    ("python3 -m pytest skill/stages/report/tests/test_report_js.py", "whole suite report-js"),
    ("skill/stages/develop/scripts/checks.sh file "
     "skill/stages/report/tests/test_report_js.py", "whole suite report-js"),
    ("checks.sh file tests/test_report_js.py::test_node_suite", "whole suite report-js"),
    ("mpirun -np 4 ./warmx case.inp", "solver or verify run under mpirun"),
    ("FOO=1 timeout 60 mpirun -np 8 --bind-to core ../src/warmx.5e6f7a8b d",
     "solver or verify run"),
    ("nohup mpiexec -n 2 krylov_verify -i deck > log 2>&1 &", "solver or verify"),
    ("mpirun -np 4 $BIN case.inp", "program is a variable"),
    ("./warmx case.inp", "a solver or verify run (warmx)"),
    ("./tst_amr_forest", "a solver or verify run"),
])
def test_login_node_refused(tree, cmd, what):
    why, _ = bash(cmd, tree)
    assert why and what in why, why
    assert "login node login1" in why and "checks.sh file" in why
    assert "checks.sh quick <stage>" in why


@pytest.mark.parametrize("cmd", [
    "python3 -m pytest tests/test_a.py -x -q -p no:cacheprovider",
    'pytest tests/test_a.py::test_x -k "a or b" -rs',
    "pytest tests/test_a.py; pytest tests/test_a.py::test_y",
    "pytest tests/test_a.py::test_x tests/test_a.py::test_y",
    "pytest --version",
    "skill/stages/develop/scripts/checks.sh file skill/warmx/tests/test_lints.py",
    "skill/stages/develop/scripts/checks.sh lint",
    "skill/stages/develop/scripts/checks.sh quick run",
    "checks.sh file skill/warmx/tests/test_lints.py; checks.sh file tests/test_a.py",
    "checks.sh affected origin/master",
    "python3 -I skill/stages/develop/scripts/quick_tests.py affected origin/master",
    "python3 -I skill/stages/develop/scripts/quick_tests.py write /tmp/measure",
    "checks.sh --list",
    "git ls-files | xargs grep -l pytest",
    "git ls-files 'skill/*.sh' | xargs -n1 --max-procs 2 bash -n",
    "ls tests | xargs -I{} sh -c 'echo checks.sh quick {}'",
    "bash run_battery.sh --dry-run rig OLD NEW",
    "run_verify.sh --dry-run",
    "bash skill/stages/validate/amr_battery/run_battery.sh --census-only rig OLD NEW",
    "cd src && make -j 8",
    "make -C doc clean",
    "cd doc && make",
    "python3 skill/warmx/scripts/check_skillset.py",
    "python3 warmx_report.py check bundle",
    '"$WARMX_REPORT_PYTHON" -I skill/stages/report/scripts/browser_check.py --thresholds',
    "node skill/stages/report/scripts/browser_check.js --thresholds",
    "node skill/stages/report/scripts/browser_check.js --discover b",
    "bash skill/examples/Packet2/run_example.sh --run-dir r --src s --no-launch",
    "bash skill/stages/run/scripts/preflight.sh --help",
    "checks.sh file skill/stages/report/tests/test_report_cases.py",
    "mpirun --version",
    "mpirun -np 2 ./grid_generation",
    "echo mpirun -np 4 ./warmx",
    "cat warmx.inp; md5sum src/warmx.5e6f7a8b; ls tests",
    'git commit -m "run pytest tests/ on a compute node"',
    "cat <<EOF > task.sh\npython3 -m pytest tests\nmpirun -np 4 ./warmx\nEOF",
    "ssh cn04 'cd doc && make html'",
    "qsub job.sh",
])
def test_login_node_admitted(tree, cmd):
    assert bash(cmd, tree)[0] is None


@pytest.mark.parametrize("env", [
    {"WARMX_COMPUTE_HOSTS": "cn*", "PBS_JOBID": "12.server"},     # inside a batch job
    {"WARMX_COMPUTE_HOSTS": "", "LSB_JOBID": "4242"},
    {"WARMX_COMPUTE_HOSTS": "login*"},                            # a compute host name
    {"WARMX_SITE_ENV": ""},                     # no site file, no key: no rule
])
def test_login_node_rule_off_a_login_node(tree, env):
    assert bash("python3 -m pytest tests", tree, env=env)[0] is None


def test_an_empty_compute_key_makes_a_login_node(tree, tmp_path):
    """The site template's empty WARMX_COMPUTE_HOSTS: only a batch job is a compute
    context, in a selected site file and in the environment alike."""
    ref = tmp_path / "site" / "skill" / "warmx" / "reference"
    ref.mkdir(parents=True)
    (ref / "site-a.env").write_text("WARMX_SITE_HOSTS='login1'\nWARMX_COMPUTE_HOSTS=\n")
    repo = str(tmp_path / "site")
    why, _ = bash("mpirun -np 4 ./warmx case.inp", tree, env={}, repo=repo)
    assert why and "solver or verify run under mpirun" in why
    assert bash("mpirun -np 4 ./warmx case.inp", tree, env={"PBS_JOBID": "1.s"},
                repo=repo)[0] is None
    why, _ = bash("python3 -m pytest tests", tree,
                  env={"WARMX_COMPUTE_HOSTS": "", "WARMX_SITE_ENV": ""})
    assert why and "a pytest run of a directory" in why


def test_login_node_reads_the_site_file(tree, tmp_path):
    ref = tmp_path / "site" / "skill" / "warmx" / "reference"
    ref.mkdir(parents=True)
    (ref / "site-a.env").write_text("WARMX_SITE_HOSTS='other.*'\nWARMX_COMPUTE_HOSTS='*'\n")
    (ref / "site-b.env").write_text("# b\nWARMX_SITE_HOSTS='*.example.org'\n"
                                    "WARMX_COMPUTE_HOSTS='cn* gpu*'\n")
    repo = str(tmp_path / "site")
    why, _ = bash("pytest tests", tree, env={}, repo=repo)
    assert why and "a pytest run of a directory" in why     # site-b: login1 is no cn*
    assert bash("pytest tests", tree, env={}, repo=repo,
                hostnames=["cn04", "cn04.example.org"])[0] is None
    assert bash("pytest tests", tree, env={}, repo=repo,
                hostnames=["laptop"])[0] is None             # no site file: no rule
    named = tmp_path / "named.env"
    named.write_text('WARMX_COMPUTE_HOSTS="login1"\n')
    assert bash("pytest tests", tree, env={"WARMX_SITE_ENV": str(named)},
                repo=repo)[0] is None


# ------------------------------------------------------------- rule: attribution
@pytest.mark.parametrize("cmd", [
    'git commit -m "Fix x" -m "' + CAB + ': A Person <a@example.org>"',
    "git commit -m \"$(cat <<'EOF'\nFix x\n\n" + CAB.lower() + ": Claude\nEOF\n)\"",
    'git commit -am "Fix x\n\nGenerated with [Claude Code](https://claude.com/claude-code)"',
    'git commit -m "Fix x" -m "Session: https://claude.ai/code/session_01ABC"',
    'git commit -m "Fix x" -m "Assisted-by: an assistant"',
    'git -C . commit --message="x <noreply@anthropic.com>"',
    "git commit -F - <<'EOF'\nFix x\n\n" + CAB + ": Codex <c@example.org>\nEOF",
    'git merge --squash topic && git commit -m "Fold" -m "Generated by Codex"',
    "git commit -F msg.txt",
])
def test_attribution_refused(tmp_path, cmd):
    (tmp_path / "msg.txt").write_text("Fix y\n\n" + CAB + ": Claude <x@example.org>\n")
    why, _ = bash(cmd, tmp_path)
    assert why and "AI attribution" in why and "Commits" in why, why


@pytest.mark.parametrize("cmd", [
    'git commit -m "agent_guard refuses a ' + CAB + ' trailer and a generated-with footer"',
    'git commit -m "Regenerate the decks generated by gen_deck.py"',
    "git commit -F msg.txt",
    'git log --grep "' + CAB + ':"',
    "grep -n '" + CAB + ":' notes.txt",
    "git commit -F missing.txt",
])
def test_attribution_admitted(tmp_path, cmd):
    (tmp_path / "msg.txt").write_text("Fix y\n\nA plain body.\n")
    assert bash(cmd, tmp_path)[0] is None


# --------------------------------------------------------------- rule: generated
@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "co"
    for rel, text in (("AGENTS.md", "# A\n"),
                      ("skill/stages/case-setup/SKILL.md", "x\n"),
                      ("skill/stages/case-setup/warmx_inp_schema.yaml", "# GENERATED by b\n"),
                      ("skill/warmx/scripts/fatal_tokens.sh",
                       "#!/bin/bash\n# GENERATED from tokens.tsv by gen.py\n"),
                      ("skill/warmx/reference/fatal-tokens.tsv",
                       "# the recipes) is GENERATED from it by gen.py\n"),
                      ("doc/x.rst", ".. GENERATED from a by b\n"),
                      ("skill/warmx/reference/catalog.md", "# C\n\n<!-- GENERATED from s -->\n")):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


@pytest.mark.parametrize("tool,rel", [
    ("Edit", "skill/stages/case-setup/warmx_inp_schema.yaml"),
    ("Write", "skill/stages/case-setup/warmx_inp_schema.json"),
    ("Write", "src/dependencies.make"),
    ("Edit", "skill/stages/case-setup/case_model.json"),
    ("Edit", ".claude/skills/warmx-run/SKILL.md"),
    ("Edit", "skill/warmx/scripts/fatal_tokens.sh"),
    ("Edit", "doc/x.rst"),
    ("Edit", "skill/warmx/reference/catalog.md"),
])
def test_generated_refused(checkout, tool, rel):
    c = ctx(checkout)
    why = g.decide({"tool_name": tool, "tool_input": {"file_path": str(checkout / rel)}}, c)
    assert why and "is a generated file" in why and "regenerate" in why


@pytest.mark.parametrize("rel", [
    "skill/stages/case-setup/SKILL.md",
    "skill/warmx/reference/fatal-tokens.tsv",
    "skill/stages/new/notes.md",
    ".claude/settings.json",
])
def test_generated_admitted(checkout, rel):
    c = ctx(checkout)
    assert g.decide({"tool_name": "Edit",
                     "tool_input": {"file_path": str(checkout / rel)}}, c) is None


def test_generated_outside_a_checkout_is_admitted(tmp_path):
    p = tmp_path / "src" / "dependencies.make"
    assert g.decide({"tool_name": "Write", "tool_input": {"file_path": str(p)}},
                    ctx(tmp_path)) is None


# ---------------------------------------------------------------------- driver
def run_main(event, env=None):
    err = io.StringIO()
    rc = g.main(stdin=io.StringIO(event if isinstance(event, str) else json.dumps(event)),
                env=dict(LOGIN if env is None else env), stderr=err)
    return rc, err.getvalue()


@pytest.mark.parametrize("event", [
    "not json",
    "[1, 2]",
    {"tool_name": "Bash", "tool_input": "ls"},
    {"tool_name": "Bash", "tool_input": {"command": 3}},
    {"tool_name": "Edit", "tool_input": {"file_path": ["x"]}},
])
def test_malformed_input_admits_and_says_so(event):
    rc, err = run_main(event)
    assert rc == 1 and "admitted" in err


def test_unparsed_command_admits_with_a_note(tmp_path):
    rc, err = run_main({"tool_name": "Bash", "cwd": str(tmp_path),
                        "tool_input": {"command": "echo 'open"}})
    assert rc == 1 and "does not parse" in err and "admitted" in err


def test_other_tools_and_plain_commands_pass_silently(tmp_path):
    for ev in ({"tool_name": "Read", "tool_input": {"file_path": "/x"}},
               {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {"command": "ls"}}):
        assert run_main(ev) == (0, "")


def test_a_fault_inside_a_rule_admits(monkeypatch, tmp_path):
    def broken(cmds, ctx):
        raise RuntimeError("planted")
    monkeypatch.setattr(g, "check_git_discard", broken)
    rc, err = run_main({"tool_name": "Bash", "cwd": str(tmp_path),
                        "tool_input": {"command": "git status"}})
    assert rc == 1 and "planted" in err and "admitted" in err


def test_hook_process_end_to_end(tmp_path):
    """The script as the harness runs it: JSON on stdin, exit 2 and the reason on
    stderr for a refusal, exit 0 and silence for an admitted call."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("PBS_JOBID", "SLURM_JOB_ID", "LSB_JOBID")}
    env["WARMX_COMPUTE_HOSTS"] = "no-such-host-*.invalid"
    def hook(command):
        ev = {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {"command": command}}
        p = subprocess.run([sys.executable, "-I", SCRIPT], input=json.dumps(ev),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, env=env, timeout=60)
        return p.returncode, p.stderr
    rc, err = hook("python3 -m pytest .")
    assert rc == 2 and err.startswith("agent_guard refused:") and "AGENTS.md" in err
    assert hook("ls -la") == (0, "")


# -------------------------------------------------------------------- settings
def test_project_settings_run_this_guard():
    path = os.path.join(ROOT, ".claude", "settings.json")
    with open(path) as f:
        settings = json.load(f)
    groups = settings["hooks"]["PreToolUse"]
    seen = set()
    for grp in groups:
        names = set(grp["matcher"].replace(",", "|").split("|"))
        for h in grp["hooks"]:
            if h.get("type") == "command" and any(
                    a.endswith("skill/warmx/scripts/agent_guard.py") for a in h.get("args", [])):
                assert "onFailure" not in h      # a guard fault must admit, not block
                seen |= names
    assert {"Bash", "Edit", "Write"} <= seen


def _hook_argv(project_dir):
    """The guard's hook command of .claude/settings.json with the project directory
    substituted, under this interpreter."""
    with open(os.path.join(ROOT, ".claude", "settings.json")) as f:
        settings = json.load(f)
    for grp in settings["hooks"]["PreToolUse"]:
        for h in grp["hooks"]:
            if any(a.endswith("skill/warmx/scripts/agent_guard.py") for a in h.get("args", [])):
                return [sys.executable] + [a.replace("${CLAUDE_PROJECT_DIR}", project_dir)
                                           for a in h["args"]]
    raise AssertionError("no hook runs agent_guard.py")


def test_the_hook_command_admits_when_the_guard_is_missing(tmp_path):
    """Exit 2 blocks the call: a guard script that is absent must not refuse every call
    (exit 1, stated), while the hook command still refuses through the guard."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("PBS_JOBID", "SLURM_JOB_ID", "LSB_JOBID")}
    env["WARMX_COMPUTE_HOSTS"] = "no-such-host-*.invalid"
    ev = json.dumps({"tool_name": "Bash", "cwd": str(tmp_path),
                     "tool_input": {"command": "mpirun -np 4 ./warmx case.inp"}})
    def hook(project_dir):
        p = subprocess.run(_hook_argv(project_dir), input=ev, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, env=env,
                           timeout=60)
        return p.returncode, p.stderr
    rc, err = hook(str(tmp_path / "no-checkout"))
    assert rc == 1 and "admitted" in err, (rc, err)
    rc, err = hook(ROOT)
    assert rc == 2 and err.startswith("agent_guard refused:"), (rc, err)


@pytest.mark.skipif(not HAVE_GIT or not os.path.isdir(os.path.join(ROOT, ".git"))
                    and not os.path.isfile(os.path.join(ROOT, ".git")),
                    reason="not a git checkout")
def test_project_settings_are_not_ignored():
    def ignored(rel):
        return subprocess.run(["git", "check-ignore", "-q", "--no-index", rel],
                              cwd=ROOT).returncode == 0
    assert not ignored(".claude/settings.json"), ".gitignore must admit the project hooks"
    assert ignored(".claude/settings.local.json"), "personal settings must stay ignored"
