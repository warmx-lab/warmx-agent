"""checks.sh admits what the login-node rule admits and refuses the rest.

Recurring task: guards skill/stages/develop/scripts/checks.sh, the tracked entry point
of the tools gate, whenever its argument rules, its compute-node test or its suite
discovery change.  The script runs as a person runs it; the interpreter it would hand
the tests to is a stub that prints its arguments (WARMX_PYTHON), so no case runs a
test, and the host is made a login or a compute node through the environment, so no
result depends on the host that runs the suite.
"""
import glob
import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
CHECKS = os.path.join(ROOT, "skill", "stages", "develop", "scripts", "checks.sh")
LINTS = "skill/warmx/tests/test_lints.py"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not available")


@pytest.fixture
def run(tmp_path):
    """run(*args, compute=False, hosts=..., env=None) -> (exit status, stdout + stderr)
    of checks.sh; compute sets a batch job id, hosts the compute-host patterns, env
    further variables (None removes one).  The stub prints its arguments and the
    WARMX_TEXBIN it was handed; it fails in a directory FAKE_FAIL names, prints the
    file FAKE_AFFECTED for the helper's affected mode, and a stale entry and a bound
    warning in its run mode, as quick_tests.py prints them."""
    fake = tmp_path / "fakepy"
    fake.write_text('#!/bin/bash\necho "FAKEPY $*"\necho "TEXBIN=${WARMX_TEXBIN-unset}"\n'
                    'case " $* " in *" affected "*) exec cat "$FAKE_AFFECTED" ;; esac\n'
                    'case " $* " in *" run . "*) echo "quick_tests: stale: tests/t.py::x"\n'
                    '  echo "quick_tests: WARNING ${PWD##*/} took 61 s" ;; esac\n'
                    'case " ${FAKE_FAIL-} " in *" ${PWD##*/} "*) exit 1 ;; esac\n'
                    'exit 0\n')
    fake.chmod(0o755)

    def _run(*args, compute=False, hosts="no-such-host-*.invalid", env=None):
        extra = env or {}
        env = {k: v for k, v in os.environ.items()
               if k not in ("PBS_JOBID", "SLURM_JOB_ID", "LSB_JOBID", "CHECKS_OUT")}
        env.update(WARMX_PYTHON=str(fake), TMPDIR=str(tmp_path),
                   WARMX_COMPUTE_HOSTS=hosts,
                   CHECKS_OUT=str(tmp_path / "out"))
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        if compute:
            env["PBS_JOBID"] = "1.stub"
        p = subprocess.run(["bash", CHECKS] + list(args), cwd=str(tmp_path), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, timeout=120)
        return p.returncode, p.stdout
    return _run


@pytest.mark.parametrize("args,want", [
    (["file", LINTS, "skill/warmx/tests/test_agent_guard.py"], "runs ONE test file"),
    (["file", LINTS, "extra"], "'extra' would be collected beside it"),
    (["file", LINTS, "-x", "tests"], "'tests' would be collected beside it"),
    (["file", "skill/warmx/scripts/check_skillset.py"], "is not under a skill's tests/"),
    (["file", "skill/stages/run/tests/conftest.py"], "is not a test file (test_*.py)"),
    (["file", "skill/stages/report/tests/js/amr.test.js"], "is not a test file"),
    (["file", "skill/nowhere/tests/test_x.py"], "no test file"),
    (["file", "skill/stages/report/tests/test_report_js.py"], "is the whole suite report-js"),
    (["file", "skill/stages/report/tests/test_report_js.py::test_node_suite"],
     "checks.sh suites report-js"),
    (["file"], "file needs a test file"),
    (["suites", "no_such_suite"], "no suite 'no_such_suite'"),
    (["suites", "-x"], "unknown option '-x'"),
    (["suites", "--durations", "warmx"], "unknown option '--durations'"),
    (["measure"], "refusing measure on"),
    (["measure", "warmx"], "it runs test files side by side"),
    (["measure", "report-js"], "report-js has no quick selection"),
    (["measure", "--jobs", "0"], "--jobs needs a positive integer"),
    (["measure", "no_such_suite"], "no suite 'no_such_suite'"),
    (["quick"], "quick needs a stage"),
    (["quick", "run", "grid"], "quick runs ONE stage per call"),
    (["quick", "report-js"], "report-js has no quick selection"),
    (["quick", "no_such_suite"], "no suite 'no_such_suite'"),
    (["affected"], "affected needs a base commit"),
    (["affected", "HEAD", "--run"], "refusing affected --run on"),
    (["affected", "HEAD", "--run"],
     "'checks.sh affected <base> --run' in a job or as a worker task"),
    (["affected", "HEAD", "--removal", "report"], "--removal needs --why"),
    (["affected", "HEAD", "--removal", "report", "--why", " "], "--removal needs --why"),
    (["affected", "HEAD", "--why", "row removal"], "it needs --removal <stage>"),
    (["affected", "HEAD", "--removal"], "--removal needs a stage name"),
    (["lint", "extra"], "lint takes no argument"),
    ([], "the one tracked entry point"),
])
def test_refusals(run, args, want):
    rc, out = run(*args)
    assert rc == 2, out
    assert want in out, out
    assert "FAKEPY -I -m pytest" not in out


def test_an_interpreter_below_the_tooling_floor_is_refused(run, tmp_path):
    """lint, suites and file refuse an interpreter older than Python 3.9 (the floor of the
    skill tooling, site-template.env) or one that does not run, naming it with its
    version, before any check runs on it; --list runs none.  The stub of the run fixture
    passes the floor, so the other cases of this file are the admitted ones."""
    old = tmp_path / "oldpy"
    old.write_text('#!/bin/bash\ncase "$2" in *version_info*) exit 1 ;; esac\n'
                   'if [ "$1" = -c ]; then echo 3.6.8; exit 0; fi\necho "OLDPY $*"\n')
    old.chmod(0o755)
    for args, compute in ((("lint",), False), (("file", LINTS), False),
                          (("suites", "warmx"), True)):
        rc, out = run(*args, compute=compute, env={"WARMX_PYTHON": str(old)})
        assert rc == 2 and "is not Python 3.9 or later" in out, out
        assert "%s 3.6.8" % old in out and "WARMX_PYTHON" in out, out
        assert "OLDPY" not in out and "PASS" not in out, out
    rc, out = run("lint", env={"WARMX_PYTHON": str(tmp_path / "no-such-python")})
    assert rc == 2 and "no-such-python" in out and "is not Python 3.9 or later" in out, out
    rc, out = run("--list", env={"WARMX_PYTHON": str(old)})
    assert rc == 0 and "Verification tiers" in out, out


def test_file_outside_the_checkout_is_refused(run, tmp_path):
    outside = tmp_path / "tests" / "test_outside.py"
    outside.parent.mkdir()
    outside.write_text("def test_x():\n    pass\n")
    rc, out = run("file", str(outside))
    assert rc == 2 and "is not inside" in out, out


def test_suites_refused_off_a_compute_node(run):
    rc, out = run("suites")
    assert rc == 2 and "refusing suites on" in out and "checks.sh file" in out, out
    rc, out = run("suites", "warmx")
    assert rc == 2 and "refusing suites on" in out, out
    assert "FAKEPY" not in out


def test_suites_refused_on_a_tree_without_a_commit(run, tmp_path):
    """The suites read the commit of the tree under test (the papers, postprocess and
    report tests): an archive under a bare index is refused before any suite starts.
    GIT_DIR names an empty repository, so the tree resolves no HEAD."""
    empty = tmp_path / "empty"
    subprocess.run(["git", "init", "-q", str(empty)], check=True)
    rc, out = run("suites", "warmx", compute=True,
                  env={"GIT_DIR": str(empty / ".git")})
    assert rc == 2 and "refusing suites on a tree without a commit" in out, out
    assert "git worktree" in out and "FAKEPY" not in out, out


def test_file_admits_one_test_file_with_option_values(run):
    rc, out = run("file", LINTS, "-k", "a or b", "-p", "no:cacheprovider", "-x")
    assert rc == 0, out
    assert ("FAKEPY -I -m pytest -q -rs -p no:cacheprovider tests/test_lints.py "
            "-k a or b -p no:cacheprovider -x") in out, out


def test_suites_admitted_inside_a_batch_job(run, tmp_path):
    rc, out = run("suites", "warmx", "run", compute=True)
    assert rc == 0, out
    assert "PASS  warmx" in out and "PASS  run" in out, out
    log = (tmp_path / "out" / "suite_warmx.txt").read_text()
    assert "FAKEPY -I -m pytest -q -rs -p no:cacheprovider tests" in log


def test_suites_admitted_on_a_compute_host_by_name(run, tmp_path):
    """A host whose name matches WARMX_COMPUTE_HOSTS is a compute node without a job id
    (an ssh task on a held node's idle socket)."""
    rc, out = run("suites", "warmx", hosts="*")
    assert rc == 0, out
    assert "PASS  warmx" in out, out
    rc, out = run("file", "skill/stages/report/tests/test_report_js.py", hosts="*")
    assert rc == 0 and "tests/test_report_js.py" in out, out


def test_the_site_tex_reaches_the_tests(run, tmp_path):
    """WARMX_TEXBIN reaches a test file and a suite from the site file where the
    environment sets none; the environment's value wins, an empty one too."""
    site = tmp_path / "site-stub.env"
    site.write_text("WARMX_TEXBIN=/stub/texbin\n")
    rc, out = run("file", LINTS, env={"WARMX_SITE_ENV": str(site), "WARMX_TEXBIN": None})
    assert rc == 0 and "TEXBIN=/stub/texbin" in out, out
    rc, out = run("file", LINTS, env={"WARMX_SITE_ENV": str(site), "WARMX_TEXBIN": ""})
    assert rc == 0 and "TEXBIN=\n" in out, out
    rc, out = run("suites", "warmx", compute=True,
                  env={"WARMX_SITE_ENV": str(site), "WARMX_TEXBIN": None})
    assert rc == 0, out
    assert "TEXBIN=/stub/texbin" in (tmp_path / "out" / "suite_warmx.txt").read_text()
    rc, out = run("file", LINTS, env={"WARMX_SITE_ENV": "", "WARMX_TEXBIN": None})
    assert rc == 0 and "TEXBIN=unset" in out, out


def test_list_names_every_tests_directory(run):
    rc, out = run("--list")
    assert rc == 0, out
    listed = set()
    for line in out.split("suites (found", 1)[1].split("\nfile (", 1)[0].splitlines()[1:]:
        if line.strip():
            listed.add(line.split()[0])
    want = {os.path.basename(os.path.dirname(d))
            for pat in (("stages", "*", "tests"), ("*", "tests"))
            for d in glob.glob(os.path.join(ROOT, "skill", *pat))}
    if os.path.isdir(os.path.join(ROOT, "skill", "stages", "report", "tests", "js")):
        want.add("report-js")
    assert {"develop", "warmx"} <= want and listed == want, (sorted(listed), sorted(want))


def test_quick_runs_a_stage_through_the_helper_and_several_on_compute(run, tmp_path):
    """One stage on a login node, in the suites' form; several side by side only on a
    compute node; the report stage keeps its deselection of the Node test."""
    rc, out = run("quick", "run")
    assert rc == 0 and "PASS  run" in out and "quick: 1 run, 0 failed" in out, out
    lines = out.splitlines()
    k = [i for i, ln in enumerate(lines) if ln.startswith("PASS  run")][0]
    assert lines[k + 1:k + 3] == ["        quick_tests: stale: tests/t.py::x",
                                  "        quick_tests: WARNING run took 61 s"], out
    log = (tmp_path / "out" / "quick_run.txt").read_text()
    assert "FAKEPY -I " in log and \
        "quick_tests.py run . -q -rs -p no:cacheprovider tests" in log, log
    rc, out = run("quick", "grid", "report", compute=True)
    assert rc == 0 and "PASS  grid" in out and "PASS  report" in out, out
    log = (tmp_path / "out" / "quick_report.txt").read_text()
    assert ("run . -q -rs -p no:cacheprovider tests --deselect "
            "tests/test_report_js.py::test_node_suite") in log, log


def test_measure_hands_each_stage_its_suite_words_on_a_compute_node(run, tmp_path):
    """measure runs the helper once with the pytest words of each named stage's suite,
    the same words suites and quick take, and ends with the write command."""
    rc, out = run("measure", "--jobs", "4", "warmx", "report", compute=True)
    assert rc == 0, out
    words = "-q -rs -p no:cacheprovider tests"
    assert "quick_tests.py measure %s --root " % (tmp_path / "out") in out, out
    assert ("--jobs 4 --args warmx %s --args report %s --deselect "
            "tests/test_report_js.py::test_node_suite warmx report\n" % (words, words)) in out, out
    assert out.rstrip().splitlines()[-1] == (
        "measure: the slow lists from this table: python3 -I "
        "skill/stages/develop/scripts/quick_tests.py write %s" % (tmp_path / "out")), out
    rc, out = run("measure", compute=True)
    assert rc == 0 and "--args report " in out and "--args report-js" not in out, out


def test_quick_exits_1_however_many_stages_fail(run):
    rc, out = run("quick", "run", "grid", "debug", compute=True,
                  env={"FAKE_FAIL": "run grid"})
    assert rc == 1 and "FAIL  run" in out and "quick: 3 run, 2 failed" in out, out


def test_affected_prints_and_runs_the_three_forms(run, tmp_path):
    """A changed script takes its stage's suite, a changed test file its stage's quick
    tests and, as a file, each changed module the helper names (those of the slow list),
    every other stage the quick tests: one call on a compute node, one stage per call on
    a login node."""
    slow_file = "skill/stages/report/tests/test_zz_listed.py"
    files = [slow_file]
    lines = tmp_path / "affected.txt"
    lines.write_text(
        "grid          suite changed 2 files, not all under tests/\n"
        "report-js     suite the report stage's Node tests\n"
        "develop       tests changed 1 file under tests/\n"
        "report        tests changed 2 files under tests/: %s\n"
        "run           quick changed 3 files elsewhere\n" % slow_file)
    env = {"FAKE_AFFECTED": str(lines)}
    rc, out = run("affected", "HEAD", env=env)
    cs = "skill/stages/develop/scripts/checks.sh "
    assert rc == 0, out
    for want in ["on a compute node: %ssuites grid report-js" % cs] + \
            [cs + "file " + f for f in files] + \
            [cs + "quick <stage>, one stage per call on this login node, for: "
             "develop report run"]:
        assert want + "\n" in out, (want, out)
    commands = out.split("on a compute node:")[1]
    assert commands.count(" file ") == len(files), out
    lines.write_text(lines.read_text().replace("report-js", "debug"))   # no node needed
    rc, out = run("affected", "HEAD", "--run", compute=True, env=dict(env, FAKE_FAIL="run"))
    assert cs + "quick develop report run\n" in out, out
    assert rc == 1 and "affected: %d run, 1 failed" % (5 + len(files)) in out, out
    assert "PASS  grid" in out and "FAIL  run" in out, out
    log = (tmp_path / "out" / ("file_" + slow_file.replace("/", "_") + ".txt")).read_text()
    assert "pytest -q -rs -p no:cacheprovider " + slow_file[len("skill/stages/report/"):] \
        in log, log


def test_affected_passes_a_declaration_and_runs_the_targeted_form(run, tmp_path):
    """A declared removal reaches the helper verbatim; the declaration is printed before
    the plan and, with --run, after the summary with the lines the change adds; a
    targeted stage runs its quick tests and each repository-relative module as a
    file."""
    slow_file = "skill/stages/report/tests/test_report_article.py"
    lines = tmp_path / "affected.txt"
    lines.write_text(
        "report        targeted removal: changed 1 file (+0 -2 lines outside tests/); "
        "in the quick tests: tests/test_report_config.py; as files: %s\n"
        "run           quick changed 1 file elsewhere\n"
        "+ skill/stages/report/scripts/report_config.py:7: ROWS = ()\n" % slow_file)
    env = {"FAKE_AFFECTED": str(lines)}
    cs = "skill/stages/develop/scripts/checks.sh "
    rc, out = run("affected", "HEAD", "--removal", "report", "--why", "row removal", env=env)
    assert rc == 0, out
    assert " affected --root " in out and \
        " HEAD --removal report --why row removal\n" in out, out
    decl = "removal declared for report: row removal\n"
    assert out.index(decl) < out.index("affected since HEAD:"), out
    assert cs + "file " + slow_file + "\n" in out, out
    assert cs + "quick <stage>, one stage per call on this login node, for: report run\n" \
        in out, out
    rc, out = run("affected", "HEAD", "--run", "--removal", "report", "--why", "row removal",
                  compute=True, env=env)
    assert rc == 0 and "affected: 3 run, 0 failed" in out, out
    tail = out.split("affected: 3 run, 0 failed")[1]
    assert "affected: " + decl in tail and \
        "affected: + skill/stages/report/scripts/report_config.py:7: ROWS = ()\n" in tail, out
    log = (tmp_path / "out" / ("file_" + slow_file.replace("/", "_") + ".txt")).read_text()
    assert "pytest -q -rs -p no:cacheprovider tests/test_report_article.py" in log, log
