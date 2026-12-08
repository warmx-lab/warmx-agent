"""The structural lints refuse what they guard and accept a clean tree.

Recurring task: guards check_skillset.py and check_examples.py whenever a rule,
a scope or a pattern of either changes.  Each test plants a small repository
under tmp_path (no git, so the lints walk the tree) and reads the problems one
check reports.  Strings a lint scans for are assembled from pieces so that this
file itself reads clean.
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "scripts")


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_t", os.path.join(SCRIPTS, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cs = _load("check_skillset")
SITE = "/scra" + "tch/someuser/runs/x"
STALE = "closed"


def _skill(desc="Run the solver. Use for a launch; not for a restart.", name=None, body="Body.\n"):
    return "---\nname: %s\ndescription: %s\n---\n\n%s" % (name, desc, body)


RUN = _skill(name="run") + "\n## Launch\n\n"


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A clean planted repository with its pointers written."""
    monkeypatch.setattr(cs, "TASKS", ())
    monkeypatch.setattr(cs, "LIST_CEILINGS", dict(cs.LIST_CEILINGS))   # _lists() sets the planted counts
    root = tmp_path / "repo"
    _write(root, "AGENTS.md", "# Agents\n\nSee [the case skill](skill/warmx/SKILL.md).\n")
    _write(root, "CLAUDE.md", "@AGENTS.md\n")
    _write(root, "skill/warmx/SKILL.md", _skill(name="warmx") + "\n## Steps\n\n[run](../stages/run/SKILL.md#launch)\n")
    _write(root, "skill/stages/run/SKILL.md", RUN + "[top](#launch)\n")
    _write(root, "skill/examples/Box/README.md", "# Box\n\n[deck](warmx.inp)\n\n## Purpose\n\n"
           "## Files\n\n## How it was generated\n\n## Why it succeeded\n\n"
           "## Why it is a useful example\n")
    _write(root, "skill/examples/Box/warmx.inp", "Nx 4\n")
    _write(root, cs.BASELINE, "{}\n")
    assert cs.write_pointers(cs.Tree(str(root))) == 0
    return root


def problems(root):
    return {name: probs for name, probs in cs.run_checks(str(root))[0]}


def test_a_clean_tree_reads_clean(repo, capsys):
    assert all(p == [] for p in problems(repo).values()), problems(repo)
    assert cs.main([str(repo)]) == 0
    assert capsys.readouterr().out.rstrip().endswith(">>> RESULT: CLEAN")
    pointer = (repo / ".claude/skills/warmx-case/SKILL.md").read_text()
    assert pointer.startswith("---\nname: warmx-case\ndescription: Run the solver.")
    assert "Read `skill/warmx/SKILL.md` from the repository root" in pointer


@pytest.mark.parametrize("rel,text,want", [
    ("skill/stages/run/SKILL.md", RUN + "[x](missing.md)\n", "missing link target 'missing.md'"),
    ("skill/stages/run/SKILL.md", RUN + "[x](#nowhere)\n", "unresolved anchor '#nowhere'"),
    ("skill/warmx/SKILL.md", _skill(name="warmx") + "[x](../stages/run/SKILL.md#gone)\n", "unresolved anchor '#gone'"),
    ("skill/examples/Box/README.md", "# Box\n\n[x](../../Other/README.md)\n", "missing link target"),
    ("AGENTS.md", "# A\n\n[x](skill/none.md)\n", "AGENTS.md:3: missing link target"),
])
def test_a_broken_link_is_refused(repo, rel, text, want):
    _write(repo, rel, text)
    cs.write_pointers(cs.Tree(str(repo)))
    links = problems(repo)["links"]
    assert len(links) == 1 and want in links[0], links


def test_a_link_inside_code_or_a_fence_is_not_read(repo):
    _write(repo, "skill/stages/run/SKILL.md",
           RUN + "`[x](missing.md)`\n\n```\n[y](gone.md)\n```\n")
    assert problems(repo)["links"] == []


def test_a_skill_md_over_the_ceiling_is_refused(repo):
    _write(repo, "skill/stages/run/SKILL.md", _skill(name="run", body="x" * cs.SKILL_MD_BYTES))
    cs.write_pointers(cs.Tree(str(repo)))
    assert any("body of 20481 B" in p for p in problems(repo)["front matter"])
    _write(repo, "skill/stages/run/SKILL.md", _skill(name="run", body="x\n" * cs.SKILL_MD_LINES))
    assert any("and 501 lines" in p for p in problems(repo)["front matter"])


@pytest.mark.parametrize("text,want", [
    (_skill(name="runner"), "name 'runner' is not the directory name"),
    (_skill(name="run", desc="d" * 1025), "description of 1025 characters"),
    ("---\nname: run\n---\nBody\n", "description of 0 characters"),
    (_skill(name="run").replace("---\n\n", "model: opus\n---\n\n", 1), "field 'model' is not allowed"),
    ("# no front matter\n", "no front matter"),
])
def test_front_matter_is_refused(repo, text, want):
    _write(repo, "skill/stages/run/SKILL.md", text)
    front = problems(repo)["front matter"]
    assert len(front) == 1 and want in front[0], front


def test_a_folded_description_is_read():
    fields, _, body = cs.front_matter('---\nname: x\ndescription: >\n  Two\n  lines.\n---\nB\n')
    assert fields["description"] == "Two lines." and body == "B\n"
    assert cs.front_matter('---\ndescription: "A \\"q\\" b"\n---\n')[0]["description"] == 'A "q" b'


def test_the_ceilings_of_the_agent_files(repo):
    cap = cs.CEILINGS["AGENTS.md"]
    _write(repo, "AGENTS.md", "x" * (cap + 1))
    (repo / "CLAUDE.md").unlink()
    assert problems(repo)["ceilings"] == [
        "AGENTS.md: %d B exceeds its ceiling of %d B" % (cap + 1, cap),
        "CLAUDE.md: a ceiling (2048 B) names no file"]


def _baseline(root, **counts):
    _write(root, cs.BASELINE, json.dumps(counts))


def test_a_new_long_line_is_refused_and_a_listed_one_may_only_shrink(repo):
    ref = "skill/warmx/reference/big.md"
    _write(repo, ref, "# R\n\n" + "w " * 1001 + "\n")
    assert problems(repo)["baseline"] == [
        "%s: 1 long lines, the baseline lists no such file" % ref]
    _baseline(repo, long_lines={ref: 1})
    assert problems(repo)["baseline"] == []
    _write(repo, ref, "# R\n\n" + ("w " * 1001 + "\n") * 2)
    assert problems(repo)["baseline"] == ["%s: 2 long lines, the baseline allows 1" % ref]


def test_the_baseline_update_refuses_a_raise_and_lowers(repo, capsys):
    ref = "skill/warmx/reference/big.md"
    _write(repo, ref, "# R\n\n" + ("w " * 1001 + "\n") * 2)
    _baseline(repo, long_lines={ref: 1})
    assert cs.update_baseline(cs.Tree(str(repo))) == 1
    assert "refused" in capsys.readouterr().out
    assert json.loads((repo / cs.BASELINE).read_text()) == {"long_lines": {ref: 1}}
    _write(repo, ref, "# R\n")
    assert cs.update_baseline(cs.Tree(str(repo))) == 0
    assert json.loads((repo / cs.BASELINE).read_text())["long_lines"] == {}
    _write(repo, "skill/stages/run/new.md", "# N\n\n" + "w " * 1001 + "\n")
    assert cs.update_baseline(cs.Tree(str(repo))) == 1


def test_a_heading_gap_in_a_reference_is_counted(repo):
    ref = "skill/stages/run/reference/long.md"
    _write(repo, ref, "# R\n\n" + ("word " * 15 + "\n") * 200)
    assert problems(repo)["baseline"] == []
    _write(repo, ref, "# R\n\n" + ("word " * 15 + "\n") * 200 * 4)
    assert problems(repo)["baseline"] == [
        "%s: 1 heading gaps, the baseline lists no such file" % ref]


@pytest.mark.parametrize("rel,text", [
    ("skill/stages/run/scripts/go.sh", "cd %s\n" % SITE),
    ("skill/stages/run/SKILL.md", RUN + "Run python" + "_assim/bin/python3.\n"),
    ("skill/stages/run/reference/x.md", "bash /path/to/" + "warmx-skills/run.sh\n"),
    ("skill/stages/run/scripts/x.py", "# from " + "Geo" + "Modler\n"),
])
def test_a_site_string_in_a_new_file_is_refused(repo, rel, text):
    _write(repo, rel, text)
    cs.write_pointers(cs.Tree(str(repo)))
    base = problems(repo)["baseline"]
    assert len(base) == 1 and base[0].startswith(rel + ": 1 site strings"), base


APPS = "/ap" "ps/spack"
MODULE = "gcc/9.9" ".9-planted"


def _site_file(repo):
    _write(repo, "skill/warmx/reference/site-x.env",
           "WARMX_SITE_HOSTS='*.cluster.example.org'\n"
           "WARMX_PYTHON=%s/opt/x/bin/python3\nWARMX_MODULES='%s mpi/1.2.3-x'\n"
           "WARMX_SCHED_LIST='qstat -u someuser'\nWARMX_COMPUTE_UNMOUNTED='/home9/*'\n"
           "WARMX_TERRAIN_GLOBE=%s\n" % (APPS, MODULE, SITE))


@pytest.mark.parametrize("text", [
    "PY=%s/opt/x/bin/python3\n" % APPS,
    "module load %s\n" % MODULE,
    "ssh login1.cluster.example.org\n",
    "qstat -u someuser\n",
    "cd %s\n" % SITE,                  # a path that holds the user: counted once
])
def test_a_site_files_value_in_a_script_is_refused(repo, text):
    _site_file(repo)
    rel = "skill/stages/run/scripts/go.sh"
    _write(repo, rel, "#!/bin/bash\n" + text)
    base = problems(repo)["baseline"]
    assert base == [rel + ": 1 site strings, the baseline lists no such file"], base


def test_a_site_files_value_is_admitted_in_markdown_and_beside_no_site_file(repo):
    _write(repo, "skill/stages/run/reference/x.md", "# X\n\nBuilt with %s.\n" % MODULE)
    _write(repo, "skill/stages/run/scripts/go.sh", "module load %s\n" % MODULE)
    assert problems(repo)["baseline"] == []
    _site_file(repo)
    assert problems(repo)["baseline"] == [
        "skill/stages/run/scripts/go.sh: 1 site strings, the baseline lists no such file"]


def test_the_site_profile_and_gm_earth_are_admitted(repo):
    _write(repo, "skill/warmx/reference/site-vega.md", "# Site\n\nRigs: %s\n" % SITE)
    _write(repo, "skill/warmx/reference/params.md", "# P\n\n`gm" + "_earth` 3.986e14\n")
    assert problems(repo)["baseline"] == []


def test_doc_and_src_count_machine_strings_and_site_values_alone(repo):
    """doc/ and src/ count a machine path and a site file's value; the manual's
    placeholder, the solver's gm_ prefix and a long Markdown line are no finding there."""
    _site_file(repo)
    _write(repo, "doc/source/user/x.rst", "Run from ``%s``.\n" % SITE)
    _write(repo, "src/x.f", "c     record: %s/opt\n      gm" "_lo = 1\n" % APPS)
    _write(repo, "src/y.f", "c     cd /path_to" "_warmx/src\n      gm" "_lo = gm" "_hi\n")
    _write(repo, "src/FILES.md", "# F\n\n" + "w" * (cs.LONG_LINE + 1) + "\n")
    assert sorted(problems(repo)["baseline"]) == [
        "doc/source/user/x.rst: 1 site strings, the baseline lists no such file",
        "src/x.f: 1 site strings, the baseline lists no such file"]


RIG = "/scra" + "tch/someuser/runs"
WORKERS = "/scra" + "tch/someuser/workers"


@pytest.mark.parametrize("line,hit", [
    ("WARMX_REPORT_BUNDLES=%s/gate/bundles" % RIG, "WARMX_RIG_ROOT"),
    ("WARMX_DIAG_RECORDS='/data/rec:%s/gate/rec'" % RIG, "WARMX_RIG_ROOT"),
    ("WARMX_REPORT_BUNDLES=%s/w/../gate/b" % RIG, "WARMX_RIG_ROOT"),
    ("WARMX_REPORT_FIXTURES=%s" % RIG, "WARMX_RIG_ROOT"),
    ("WARMX_REPORT_BUNDLES=%s_x/../runs/gate" % RIG, "WARMX_RIG_ROOT"),
    ("WARMX_DIAG_RECORDS='/data/a %s/gate/rec'" % RIG, "WARMX_RIG_ROOT"),
    ("WARMX_SCHED_SUBMIT='/usr/bin/env %s/tools/sub.sh'" % RIG, "WARMX_RIG_ROOT"),
    ("WARMX_REPORT_BUNDLES=/%s/gate/bundles" % RIG, "WARMX_RIG_ROOT"),
    ("WARMX_TERRAIN_GLOBE=%s/b1/globe" % WORKERS, "WARMX_WORKER_ROOT"),
    ("WARMX_REPORT_BUNDLES=", None),
    ("WARMX_TERRAIN_GLOBE=%s_data/globe" % RIG, None),     # a sibling, not under the root
    ("WARMX_TERRAIN_GLOBE=%s/../runs2/x" % RIG, None),     # under as a string alone
    ("WARMX_TERRAIN_GLOBE=/data/globe", None),
    ("WARMX_MODULES='gcc/1 runs/x'", None),
])
def test_a_site_file_value_under_its_own_write_roots_is_refused(repo, line, hit):
    """Each ':'- or whitespace-separated absolute path of a value is read against the
    file's own WARMX_RIG_ROOT and WARMX_WORKER_ROOT by path component after
    normalisation (a leading '//' collapsed); the root keys, an empty value and a path
    outside both pass."""
    rel = "skill/warmx/reference/site-x.env"
    _write(repo, rel, "WARMX_RIG_ROOT=%s\nWARMX_WORKER_ROOT='%s/'\n%s\n" % (RIG, WORKERS, line))
    probs = problems(repo)["site files"]
    if hit is None:
        assert probs == [], probs
    else:
        assert len(probs) == 1 and probs[0].startswith(rel + ":3: ") and \
            " under %s " % hit in probs[0], probs
    _write(repo, rel, "WARMX_RIG_ROOT=\nWARMX_WORKER_ROOT=\n%s\n" % line)
    assert problems(repo)["site files"] == []         # no root, nothing under it


def test_a_site_value_through_a_link_into_a_write_root_is_refused(repo, tmp_path):
    """A value that names the root through a symbolic link of the host (a home link
    into the scratch file system) lies under it; the link's own siblings do not."""
    real = tmp_path / "fs" / "user"
    (real / "runs" / "gate").mkdir(parents=True)
    (real / "data").mkdir()
    link = tmp_path / "home_user"
    os.symlink(str(real), str(link))
    rel = "skill/warmx/reference/site-x.env"
    _write(repo, rel, "WARMX_RIG_ROOT=%s/runs\nWARMX_REPORT_BUNDLES=%s/runs/gate\n"
           "WARMX_TERRAIN_GLOBE=%s/data\n" % (real, link, link))
    probs = problems(repo)["site files"]
    assert len(probs) == 1 and probs[0].startswith(rel + ":2: WARMX_REPORT_BUNDLES ") \
        and " under WARMX_RIG_ROOT " in probs[0], probs


@pytest.mark.parametrize("line,hit", [
    ("The rule (issue #12 %s)." % STALE, True), ("Umbrella #99 ACTIVE.", True),
    ("| #5 | campaign | %s |" % STALE, True), ("open issue #881 holds it", True),
    ("The rule follows (issue #12).", False), ("the open-x forest (issue #907)", False),
    ("Closes #12.", False), ("keep the region open (issue #44)", False),
])
def test_a_tracker_status_beside_an_issue_is_refused(repo, line, hit):
    _write(repo, "skill/stages/run/SKILL.md", RUN + line + "\n")
    base = problems(repo)["baseline"]
    assert base == (["skill/stages/run/SKILL.md: 1 tracker status, "
                     "the baseline lists no such file"] if hit else []), base


def test_pointers_missing_stale_orphaned_and_colliding(repo):
    (repo / ".claude/skills/warmx-run/SKILL.md").unlink()
    _write(repo, "skill/warmx/SKILL.md", _skill(name="warmx", desc="Changed."))
    _write(repo, ".claude/skills/warmx-gone/SKILL.md", "---\nname: warmx-gone\n---\n")
    _write(repo, "skill/stages/case/SKILL.md", _skill(name="case"))
    ptr = problems(repo)["pointers"]
    assert ".claude/skills/warmx-run/SKILL.md: missing pointer (run --write-pointers)" in ptr
    assert ".claude/skills/warmx-case/SKILL.md: stale pointer (run --write-pointers)" in ptr
    assert any(p.startswith(".claude/skills/warmx-gone/SKILL.md: orphaned") for p in ptr)
    assert "pointer name warmx-case collides: skill/stages/case and skill/warmx" in ptr
    assert cs.write_pointers(cs.Tree(str(repo))) == 1
    assert not (repo / ".claude/skills/warmx-gone").exists()
    assert (repo / ".claude/skills/warmx-run/SKILL.md").exists()


def test_a_stage_without_skill_md_and_a_stray_skill_md(repo):
    _write(repo, "skill/stages/old/scripts/x.py", "pass\n")
    _write(repo, "skill/examples/Box/SKILL.md", _skill(name="Box"))
    _write(repo, "skill/stages/SKILL.md", _skill(name="stages"))
    _write(repo, "skill/tracker/reference/x.md", "# X\n")
    assert sorted(problems(repo)["front matter"]) == [
        "skill/examples/Box/SKILL.md: a SKILL.md outside skill/<name>/ and skill/stages/<name>/",
        "skill/stages/SKILL.md: a SKILL.md outside skill/<name>/ and skill/stages/<name>/",
        "skill/stages/old/: a stage directory without SKILL.md",
        "skill/tracker/: a skill directory without SKILL.md"]


def test_a_skill_beside_the_stages_takes_a_pointer_and_its_links_are_read(repo):
    """A skill that is no stage stands at skill/<name>/: it is linted and pointed
    to like a stage, and its pointer name may not repeat a stage's."""
    _write(repo, "skill/tracker/SKILL.md", _skill(name="tracker", body="[run](../stages/run/SKILL.md)\n"))
    assert cs.write_pointers(cs.Tree(str(repo))) == 0
    assert all(p == [] for p in problems(repo).values()), problems(repo)
    pointer = (repo / ".claude/skills/warmx-tracker/SKILL.md").read_text()
    assert "Read `skill/tracker/SKILL.md` from the repository root" in pointer
    _write(repo, "skill/tracker/SKILL.md", _skill(name="other", body="[x](../stages/gone/SKILL.md)\n"))
    got = problems(repo)
    assert got["front matter"] == ["skill/tracker/SKILL.md: name 'other' is not the directory name"]
    assert got["links"] == ["skill/tracker/SKILL.md:6: missing link target '../stages/gone/SKILL.md'"]
    _write(repo, "skill/run/SKILL.md", _skill(name="run"))
    assert "pointer name warmx-run collides: skill/run and skill/stages/run" in problems(repo)["pointers"]


BATTERY_HEAD = "arm\tvehicle\textra\tpurpose\n"


@pytest.fixture
def validate(repo):
    v = "skill/stages/validate/"
    _write(repo, v + "SKILL.md", _skill(name="validate", body="Run `amr_battery/run_battery.sh`.\n"))
    _write(repo, v + "amr_battery/battery.tsv", "# the AMR rows\n" + BATTERY_HEAD
           + "row1\tex:Box\tmesh=box.inp check=pair_check.py\tthe pair\n")
    _write(repo, v + "amr_battery/run_battery.sh", "# the runner\nread battery.tsv\n"
           "python3 pair_check.py\n")
    _write(repo, v + "amr_battery/pair_check.py", "pass\n")
    _write(repo, v + "assets/box.inp", "Nx 4\n")
    _write(repo, v + "tests/test_pair.py", "pass\n")
    cs.write_pointers(cs.Tree(str(repo)))
    rows = ["path\tkind\tconsumer\ttask",
            v + "SKILL.md\tdoc\tAGENTS.md\tthe certification procedure",
            v + "entries.tsv\tdata\t" + v + "SKILL.md\tthis list",
            v + "amr_battery/battery.tsv\tmanifest\t" + v + "amr_battery/run_battery.sh\tthe rows",
            v + "amr_battery/run_battery.sh\trunner\t" + v + "SKILL.md\tthe battery",
            v + "amr_battery/pair_check.py\treader\t" + v + "amr_battery/battery.tsv\ta pair"]
    _write(repo, v + "entries.tsv", "\n".join(rows) + "\n")
    return repo, v, rows


def test_a_listed_validate_stage_reads_clean(validate):
    repo, v, rows = validate
    assert problems(repo)["validate"] == []
    (repo / v / "entries.tsv").unlink()
    assert problems(repo)["validate"] == [
        v + "entries.tsv is missing: list each file of the stage outside tests/ and assets/"]


def test_an_unlisted_or_twice_listed_validate_entry_is_refused(validate):
    repo, v, rows = validate
    _write(repo, v + "scripts/one_off.py", "pass\n")
    _write(repo, v + "entries.tsv", "\n".join(rows + [
        v + "amr_battery/run_battery.sh\trunner\tAGENTS.md\tagain",
        v + "scripts/gone.py\ttool\tAGENTS.md\tnothing",
        v + "amr_battery/pair_check.py\treader\t" + v + "SKILL.md\tunnamed",
        v + "SKILL.md\tnotes\tmissing.md\tbad kind"]) + "\n")
    got = problems(repo)["validate"]
    assert v + "scripts/one_off.py: not listed in " + v + "entries.tsv" in got
    assert v + "amr_battery/run_battery.sh: listed by the rows at lines 5, 7" in got
    assert v + "entries.tsv:8: " + v + "scripts/gone.py is no file of the stage " \
        "outside tests/ and assets/" in got
    assert v + "entries.tsv:9: consumer " + v + "SKILL.md does not name pair_check.py" in got
    assert any("entries.tsv:10: kind 'notes' is not one of" in p for p in got)
    assert v + "entries.tsv:10: consumer missing.md is not a file" in got


@pytest.mark.parametrize("rel,kind", [
    ("amr_battery/battery_lib.sh", "library"), ("scripts/fit_tool.py", "tool"),
    ("amr_battery/twin_compare.py", "reader"), ("scripts/x_gate/x_gate.sh", "gate"),
    ("scripts/golden/k.f90", "oracle"), ("verify_battery/verify.tsv", "manifest"),
    ("verify_battery/run_verify.sh", "runner")])
def test_a_consumer_that_does_not_name_its_file_is_refused(validate, rel, kind):
    """Every kind but doc and data: the consumer names the base name as a
    token; a longer name holding it (ion_twin_compare.py) does not."""
    repo, v, rows = validate
    base, runner = os.path.basename(rel), v + "amr_battery/run_battery.sh"
    _write(repo, v + rel, "row\tvehicle\tstage\twhy\n" if rel.endswith(".tsv") else "pass\n")
    longer = ("battery_lib.shx fit_tool.pyc ion_twin_compare.py x_gate.sh.orig my-k.f90 "
              "verify.tsv.bak old_run_verify.sh")
    assert base in longer
    _write(repo, runner, "read battery.tsv\npython3 pair_check.py %s\n" % longer)

    def entry(k):
        return "\t".join((v + rel, k, runner, "the task"))
    _write(repo, v + "entries.tsv", "\n".join(rows + [entry(kind)]) + "\n")
    assert problems(repo)["validate"] == [
        v + "entries.tsv:7: consumer " + runner + " does not name " + base]
    _write(repo, runner, "read battery.tsv\npython3 pair_check.py\n\"$H/%s\" go\n" % base)
    assert problems(repo)["validate"] == []
    _write(repo, runner, "read battery.tsv\npython3 pair_check.py %s\n" % longer)
    for unnamed in ("doc", "data"):
        _write(repo, v + "entries.tsv", "\n".join(rows + [entry(unnamed)]) + "\n")
        assert problems(repo)["validate"] == []


def test_a_pattern_row_is_refused_and_a_new_file_needs_its_own_row(validate):
    """No glob row: a file added to a directory that one row covered by a
    pattern is refused until a row of its own admits it."""
    repo, v, rows = validate
    g = v + "scripts/golden/"
    _write(repo, g + "build.sh", "SRCS=\"phys.f90 driver.f90\"\n")
    _write(repo, g + "phys.f90", "end\n")
    _write(repo, g + "driver.f90", "end\n")
    _write(repo, v + "SKILL.md", _skill(name="validate", body="Run `amr_battery/run_battery.sh` "
                                       "and `scripts/golden/build.sh`.\n"))
    own = [g + "build.sh\ttool\t" + v + "SKILL.md\tregenerate the goldens"] + [
        g + f + "\toracle\t" + g + "build.sh\ta kernel" for f in ("phys.f90", "driver.f90")]
    _write(repo, v + "entries.tsv", "\n".join(rows + own) + "\n")
    assert problems(repo)["validate"] == []
    _write(repo, g + "one_issue.py", "pass\n")
    assert problems(repo)["validate"] == [g + "one_issue.py: not listed in " + v + "entries.tsv"]
    _write(repo, v + "entries.tsv", "\n".join(rows + [g + "*\toracle\t" + g + "build.sh\tall"])
           + "\n")
    got = problems(repo)["validate"]
    assert v + "entries.tsv:7: " + g + "* is a pattern; list each file in a row of its own" in got
    assert g + "one_issue.py: not listed in " + v + "entries.tsv" in got
    assert len(got) == 5, got


def test_an_asset_is_named_by_a_staging_record_or_a_runner_path_alone(validate):
    """The base name inside a longer word, in a comment, in another column
    or under another key names nothing; a staging record of either manifest
    or a runner's $ASSETS/<name> in code does."""
    repo, v, rows = validate
    for name in ("orphan.wind", "zone.bound", "v.inp", "fixed.bound"):
        _write(repo, v + "assets/" + name, "0\n")
    _write(repo, v + "amr_battery/battery.tsv", "# asset=orphan.wind:background.neutral\n"
           + BATTERY_HEAD + "row1\tex:Box\tmesh=box.inp check=pair_check.py mesh=bigorphan.wind"
           " deck=orphan.wind ztb=zone.bound\tthe asset=orphan.wind row\n")
    _write(repo, v + "verify_battery/verify.tsv", "row\tvehicle\tstage\twhy\n"
           "iv1\tex:Box\tasset=v.inp:background.iono\tthe asset=orphan.wind row\n")
    _write(repo, v + "amr_battery/run_battery.sh", "read battery.tsv\npython3 pair_check.py\n"
           "# cp $ASSETS/orphan.wind x\ncp \"$ASSETS/fixed.bound\" x  # assets/orphan.wind\n"
           "echo orphan.windy\n")
    rows = rows + [v + "verify_battery/verify.tsv\tdata\tAGENTS.md\tthe verify rows"]
    _write(repo, v + "entries.tsv", "\n".join(rows) + "\n")
    assert problems(repo)["validate"] == [
        v + "assets/orphan.wind: an asset no manifest staging record or runner path names"]
    _write(repo, v + "verify_battery/verify.tsv", "row\tvehicle\tset\twhy\n")
    assert v + "verify_battery/verify.tsv: the header names no column 'stage'" in \
        problems(repo)["validate"]


def test_the_validate_stage_of_this_repository_reads_clean():
    """The live entries.tsv, consumers and assets: the list cannot drift."""
    root = cs.repo_root(None)
    assert os.path.isfile(os.path.join(root, cs.VALIDATE, "entries.tsv"))
    assert cs.validate_problems(cs.Tree(root)) == []


REC = "#" + " " * 18      # the record column of the battery.tsv header
BATTERY_FILES = {
    "runner": ("amr_battery/run_battery.sh",
               "#!/bin/bash\n# run_battery.sh -- the planted runner.\n\nTAG=x\n"
               'RUN_RECORDS="\ndeck gdbset rep \\\nform_pair\n"\nDIR_RECORDS="hcols rep"\n'
               'REP_REASONS="posture layout"\n'),
    "battery": ("amr_battery/battery.tsv",
                "# battery.tsv -- the planted manifest: the classes identity and report\n"
                "# (rep=<reason>: posture, layout) and the records\n"
                + REC + "deck=<file>       the vehicle's deck\n"
                + REC + "gdbset=<w>=<v>    a verify-only word\n"
                + REC + "rep=<reason>      the reason of a report row\n"
                + REC + "form_pair=1       a cross-program leg\n"
                + REC + "hcols=<N>         the common history columns\n"
                + REC + "del=<key>         a key removed\n"
                "arm\tvehicle\tnp\tn_steps\tn_skip_v\ttimeout_s\tclass\textra\tpurpose\n"
                "# >>> the planted block (issue #12), since #12 a subject\n"
                "# The block's rows reach the planted vehicle.\n"
                "r1\tBox\t4\t10\t5\t60\tidentity\t-\tThe planted row.\n"
                "# <<< the planted block (issue #12), since #12 a subject\n"),
    "verify": ("verify_battery/verify.tsv",
               "# verify.tsv -- the planted verify manifest\n"
               "row\tvehicle\tprogram\tnp\ttimeout\texpect\tset\tstage\twhy\n"
               "v1\tex:Box\tkrylov_verify\t4\t60\tPASS\t-\t-\tThe planted verify row.\n"),
    "amr_readme": ("amr_battery/README.md",
                   "# AMR battery\n\n## What it certifies\n\n### Block index\n\n"
                   "| Family | What only these rows reach |\n|---|---|\n"
                   "| Planted (`r1`) | The planted vehicle (`hdr_excl=a\\|b`). |\n\n"
                   "## Identity classes\n\nText since #12 outside the table.\n"),
    "ver_readme": ("verify_battery/README.md",
                   "# verify\n\n## What each row family reaches\n\n"
                   "| Family (rows) | Program, selector | What it certifies |\n|---|---|---|\n"
                   "| Planted (`v1`) | `krylov_verify` | The planted row. |\n\n## Scoring\n\nText.\n"),
}


def _batteries(root, key=None, old=None, new=None):
    """Plant the battery files, one of them with `old` replaced by `new`, and
    return the problems of the batteries check."""
    for k, (rel, text) in BATTERY_FILES.items():
        if k == key:
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        _write(root, cs.VALIDATE + rel, text)
    return problems(root)["batteries"]


def test_the_planted_batteries_read_clean(repo):
    """A delimiter line is a machine-matched subject and a README line outside
    the table is no cell: neither is read as prose."""
    assert _batteries(repo) == []


# Planted sizes formed from the checker's own ceilings, so a ceiling raised in
# its own commit moves the cases that plant against it: a README table of
# whole planted rows one row past README_TABLE_BYTES, a manifest header of
# whole comment lines one line past MANIFEST_HEADER_BYTES, and a runner
# header of whole comment lines one line past RUNNER_HEADER_BYTES.
_README_ROW = "| Planted (`r1`) | " + "z" * 200 + " |\n"
_README_ROWS = cs.README_TABLE_BYTES // len(_README_ROW) + 1
_HEADER_LINE = "# " + "g" * 998 + "\n"
_HEADER_LINES = cs.MANIFEST_HEADER_BYTES // len(_HEADER_LINE) + 1
_RUNNER_LINE = "# " + "h" * 98 + "\n"
_RUNNER_LINES = cs.RUNNER_HEADER_BYTES // len(_RUNNER_LINE) + 1

BATTERY_CASES = [
    ("battery", "The planted row.", "x" * 301, "the purpose cell of r1 is 301 B (cap 300 B)", 1),
    ("battery", "The planted row.", "The row (read: 1e-3).",
     "the purpose cell of r1 holds a reading or history ('(read')", 1),
    ("battery", "The planted row.", "The row as on master.", "holds a reading or history", 1),
    ("battery", "The planted row.", "The row of 5e6f7a8b.", "holds a reading or history", 1),
    ("verify", "The planted verify row.", "y" * 401, "the why cell of v1 is 401 B (cap 400 B)", 1),
    ("verify", "The planted verify row.", "The row, since issue #12, reaches it.",
     "the why cell of v1 holds a reading or history ('since')", 1),
    ("verify", "\twhy\n", "\treason\n", "no column header naming the column 'why'", 1),
    ("battery", "# The block's rows reach the planted vehicle.\n", ("# " + "w" * 70 + "\n") * 15,
     "the comment of block 'the planted block (issue #12), since #12 a subject' is 1095 B "
     "(cap 1000 B)", 1),
    ("battery", "# The block's rows reach the planted vehicle.",
     "# The rows reach what the program before did not.", "a comment line holds a reading", 1),
    ("amr_readme", "| Planted (`r1`) | The planted vehicle (`hdr_excl=a\\|b`). |",
     "| Planted (`r1`) | " + "z" * 301 + " |", "a table cell of 301 B (cap 300 B)", 1),
    ("amr_readme", "| Planted (`r1`) | The planted vehicle (`hdr_excl=a\\|b`). |",
     _README_ROW * _README_ROWS, "(ceiling %d B)" % cs.README_TABLE_BYTES, 1),
    ("amr_readme", "The planted vehicle", "The face since #780", "a table cell holds a reading", 1),
    ("amr_readme", "### Block index", "### Index of blocks",
     "no table under the heading '### Block index'", 1),
    ("ver_readme", "| The planted row. |", "| " + "q" * 401 + " |",
     "a table cell of 401 B (cap 400 B)", 1),
    ("runner", "form_pair\n", "form_pair twinw\n",
     "header: the record twinw= of RUN_RECORDS is not stated", 1),
    ("battery", "a key removed\n", "a key removed\n" + REC + "zwide=<k>   no list holds it\n",
     "header: a record line names zwide=, which no list of amr_battery/run_battery.sh holds", 1),
    ("runner", 'REP_REASONS="posture layout"', 'REP_REASONS="posture layout engine"',
     "header: the reason engine of REP_REASONS is not named", 1),
    ("runner", "# run_battery.sh -- the planted runner.\n",
     "# run_battery.sh -- the planted runner.\n" + _RUNNER_LINE * _RUNNER_LINES,
     "(ceiling %d B)" % cs.RUNNER_HEADER_BYTES, 1),
    ("runner", 'DIR_RECORDS="hcols rep"\n', "", 'the list DIR_RECORDS="..." is absent', 1),
    ("runner", 'DIR_RECORDS="hcols rep"\n', 'DIR_RECORDS="hcols rep"\nDIR_RECORDS="rep"\n',
     'the list DIR_RECORDS="..." is assigned 2 times', 1),
    ("runner", 'DIR_RECORDS="hcols rep"', 'DIR_RECORDS="hcols Rep"',
     "the list DIR_RECORDS holds what is no record name: Rep", 1),
    ("runner", 'REP_REASONS="posture layout"', 'REP_REASONS=""', "the list REP_REASONS is empty", 1),
    # the readings and the history a purpose cell does not hold, each counted
    ("battery", "The planted row.", "The control.  (Read: every word of rho_w differs.)",
     "holds a reading or history ('(Read')", 1),
    ("battery", "The planted row.", "The drift read 6.73e-14 before the one statement.",
     "holds a reading or history ('read 6')", 1),
    ("battery", "The planted row.", "Its mean read 0.46 below B at 100-300 s.",
     "holds a reading or history ('read 0')", 1),
    ("battery", "The planted row.", "Within 1e-7 relative (fwt=; read 2.137e-8).",
     "holds a reading or history ('read 2')", 1),
    ("battery", "The planted row.", "The ring words (--expect zero; read 0 of 1280).",
     "holds a reading or history ('read 0')", 1),
    ("battery", "The planted row.", "Its mean departs on the milestone.",
     "holds a reading or history ('on the milestone')", 1),
    ("battery", "The planted row.", "The frames of ebb2a98c8768.",
     "holds a reading or history ('ebb2a98c8768')", 1),
    ("verify", "The planted verify row.", "The residual.  Reads: 1e-3.",
     "holds a reading or history ('Reads: 1')", 1),
    ("verify", "The planted verify row.", "The row as on Master.",
     "holds a reading or history ('on Master')", 1),
    ("battery", "The planted row.", "The slab twin; gated against the milestone.",
     "holds a reading or history ('milestone')", 1),
    ("battery", "The planted row.", "The NEW arm in the landing that repairs them.",
     "holds a reading or history ('landing')", 1),
    ("battery", "The planted row.", "No booked gap (master booked -2.77e8 J here).",
     "holds a reading or history ('master booked')", 1),
    ("battery", "The planted row.", "The twin: master's program and the candidate's identical.",
     "holds a reading or history (\"master's program\")", 1),
    ("verify", "The planted verify row.", "The landed schedule's control: refused.",
     "holds a reading or history ('landed')", 1),
    ("battery", "The planted row.", "Byte-identical but the measured rates.",
     "holds a reading or history ('measured')", 1),
    ("battery", "The planted row.", "The control, since the weights reach it.",
     "holds a reading or history ('since')", 1),
    # a cell cut short by a removed clause
    ("verify", "The planted verify row.", "The planted verify row: refused (issue #12); a",
     "the why cell of v1 ends in a dangling tail", 1),
    ("battery", "The planted row.", "The planted row,", "the purpose cell of r1 ends in a dangling tail", 1),
    # the battery.tsv header, the one home of the record grammar, within its ceiling
    ("battery", "# (rep=<reason>: posture, layout) and the records\n",
     "# (rep=<reason>: posture, layout) and the records\n" + _HEADER_LINE * _HEADER_LINES,
     "(ceiling %d B)" % cs.MANIFEST_HEADER_BYTES, 1),
]


@pytest.mark.parametrize("key,old,new,want,n", BATTERY_CASES,
                         ids=["%02d-%s" % (i, c[0]) for i, c in enumerate(BATTERY_CASES)])
def test_a_battery_prose_or_grammar_defect_is_refused(repo, key, old, new, want, n):
    got = _batteries(repo, key, old, new)
    assert len(got) == n and any(want in p for p in got), got


def test_the_history_pattern_admits_the_present_tense(repo):
    """The grid-tied masters, a reading the row states as its own rule and a
    number of six digits are no reading or history; a header over the
    ceiling, a whole number of 4 KiB, is refused."""
    got = _batteries(repo, "battery", "The planted row.",
                     "The terrain masters and the master column re-sampled; the vote reads "
                     "the leaf counts over 100000 steps.")
    assert got == [], got
    big = _batteries(repo, "battery", "# (rep=<reason>: posture, layout) and the records\n",
                     "# (rep=<reason>: posture, layout) and the records\n"
                     + _HEADER_LINE * _HEADER_LINES)
    assert big and "(ceiling %d B)" % cs.MANIFEST_HEADER_BYTES in big[0], big
    assert cs.MANIFEST_HEADER_BYTES % 4096 == 0


def test_the_lint_reads_the_runner_lists_as_the_reader_does():
    """The lint's twin of manifest_reader.py runner_list() reads the committed
    runner to the same names, so the drift rule and RESERVED cannot part."""
    root = cs.repo_root(None)
    path = os.path.join(root, cs.VALIDATE, "amr_battery", "manifest_reader.py")
    spec = importlib.util.spec_from_file_location("manifest_reader_t", path)
    dm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dm)
    runner = os.path.join(root, cs.VALIDATE, cs.RUNNER)
    with open(runner) as f:
        lists, probs = cs.runner_lists(f.read(), runner)
    assert probs == []
    assert lists == {name: dm.runner_list(name, runner) for name in cs.RUNNER_LISTS}


def test_the_batteries_of_this_repository_read_clean():
    """The live manifests, READMEs and runner: the bounds and the grammar's
    one home cannot drift."""
    tree = cs.Tree(cs.repo_root(None))
    assert cs.VALIDATE + cs.RUNNER in tree.fileset
    assert cs.battery_problems(tree) == []


# The planted row lists, every row listed once: an AMR manifest whose rows read
# one another through a directive (p1, o1), a restart source (a2) and a
# row-valued record (a3), with posture controls naming a gated row (pc by
# ztw_diff=, pk by ctl_of=) and named by one (pg by ztb_ctl= of ag), and a
# verify manifest whose rows read v1 through each member record, with a
# carried_fail row (vc) in the extended list.
_AMR_ROW = "%s\t%s\t4\t10\t5\t60\t%s\t%s\tThe planted row.\n"
LIST_FILES = {
    "amr_battery/battery.tsv": "# the planted manifest\n"
    "arm\tvehicle\tnp\tn_steps\tn_skip_v\ttimeout_s\tclass\textra\tpurpose\n"
    + _AMR_ROW % ("a1", "Box", "identity", "-")
    + _AMR_ROW % ("a2", "Box", "identity", "i_restart=1 restart_from=a1")
    + _AMR_ROW % ("a3", "Box", "identity", "ztw=a1 hcons=x:1e-9:exceed:a2")
    + _AMR_ROW % ("p1", "pair:a1_old+a2_new", "identity", "hist=exact")
    + _AMR_ROW % ("o1", "order:a1_new+a2_new+a3_new", "identity", "ord_pbar=1.5")
    + _AMR_ROW % ("pc", "Box", "report", "ztw_diff=a1 rep=posture")
    + _AMR_ROW % ("pg", "Box", "report", "rep=posture")
    + _AMR_ROW % ("ag", "Box", "identity", "ztb=b.json ztb_ctl=pg")
    + _AMR_ROW % ("pk", "Box", "report", "rep=posture ctl_of=a2"),
    "verify_battery/verify.tsv": "row\tvehicle\tprogram\tnp\ttimeout\texpect\tset\tstage\twhy\n"
    "v1\tex:Box\tkrylov_verify\t4\t60\tPASS\t-\t-\tThe base row.\n"
    "v2\tex:Box\tkrylov_verify\t8\t60\tPASS\t-\tpair=v1~PASS~1\tThe layout pair.\n"
    "v3\tex:Box\twarmx\t4\t60\tPASS\t-\trestart_from=v1\tThe restart leg.\n"
    "v4\tex:Box\tkrylov_verify\t4\t60\tPASS\t-\txid=tree:v1\tThe identity.\n"
    "v5\tex:Box\tkrylov_verify\t4\t60\tPASS\t-\tladder=v1,v2~1.5~1.0\tThe fine member.\n"
    "vc\tex:Box\tiono_verify\t4\t60\tFAIL\t-\tgolden carried_fail\tThe carried row.\n",
    "amr_battery/core.list": "# driver: the base row and its restart chain\na1\td\na2\n\np1\npc\npk\n",
    "amr_battery/extended.list": "# grid: the order ladder\na3\no1\nag\npg\n",
    "verify_battery/core.list": "# neutral: the base row and its pair\nv1\td\nv2\td\n",
    "verify_battery/extended.list": "v3\nv4\nv5\nvc\n",
}


def _lists(root, **over):
    """Plant the manifests and lists, `over` replacing a list or a manifest by
    its key (core_amr, ext_amr, core_v, ext_v, amr, verify) or removing it
    (None), and return the problems of the lists check."""
    keys = {"core_amr": "amr_battery/core.list", "ext_amr": "amr_battery/extended.list",
            "core_v": "verify_battery/core.list", "ext_v": "verify_battery/extended.list",
            "amr": "amr_battery/battery.tsv", "verify": "verify_battery/verify.tsv"}
    files = dict(LIST_FILES)
    for k, text in over.items():
        files[keys[k]] = text
    for rel, text in files.items():
        if text is not None:
            _write(root, cs.VALIDATE + rel, text)
            if rel in cs.LIST_CEILINGS:        # a planted list is at its ceiling
                cs.LIST_CEILINGS[rel] = len(cs.read_list(text)[0])
    return problems(root)["lists"]


A, V = cs.VALIDATE + "amr_battery/", cs.VALIDATE + "verify_battery/"
NO_LIST = " is in no list (core.list or extended.list)"


def test_the_planted_lists_read_clean_and_a_missing_list_is_refused(repo):
    assert problems(repo)["lists"] == []          # no manifest: no list is due
    assert _lists(repo) == []
    (repo / A / "extended.list").unlink()
    assert problems(repo)["lists"] == [
        A + "extended.list is missing (each battery directory holds core.list and extended.list)"]


def test_a_name_that_is_no_row_or_is_listed_twice_is_refused(repo):
    assert _lists(repo, core_amr="a1\na2\np1\npc\npk\nzz\na1\n",
                  ext_amr="a3\no1\nag\npg\na2\n") == [
        A + "core.list:6: zz is no row of " + A + "battery.tsv",
        A + "core.list:7: a1 is listed again (first at line 1)",
        A + "extended.list:5: a2 is also listed in " + A + "core.list"]


def test_a_manifest_row_that_no_list_names_is_refused(repo):
    assert _lists(repo, ext_v="v3\nv4\nv5\n") == [V + "verify.tsv:7: vc" + NO_LIST]


def test_a_flag_other_than_d_or_a_third_field_is_refused(repo):
    assert _lists(repo, core_v="v1\tD\nv2\td\tx\n") == [
        V + "core.list:1: the flag 'D' is not one of d",
        V + "core.list:2: 3 tab-separated fields (a row name, then at most the flag d)",
        V + "verify.tsv:3: v2" + NO_LIST,
        V + "extended.list:3: v5 reads v2 (a member of its ladder=), not in core.list or "
        "this list"]


@pytest.mark.parametrize("core,want", [
    ("a1\np1\n", "core.list:2: p1 reads a2 (an input of its pair: directive), not in this core list"),
    ("a2\n", "core.list:1: a2 reads a1 (its restart source), not in this core list"),
    ("a3\n", "core.list:1: a3 reads a1 (its record ztw=), not in this core list"),
])
def test_an_amr_core_list_that_is_not_closed_is_refused(repo, core, want):
    got = _lists(repo, core_amr=core)
    assert any(p.endswith(want) for p in got), got


def test_the_union_of_the_lists_must_be_closed(repo):
    got = _lists(repo, ext_amr="o1\nag\npg\n")
    assert got == [A + "battery.tsv:5: a3" + NO_LIST,
                   A + "extended.list:1: o1 reads a3 (an input of its order: directive), "
                   "not in core.list or this list"]
    got = _lists(repo, core_amr="a1\na2\np1\na3\npc\npk\n", ext_amr="o1\nag\npg\n")
    assert got == []
    got = _lists(repo, core_amr="a1\np1\na3\npc\n", ext_amr="a2\no1\nag\npg\npk\n")
    assert A + "core.list:2: p1 reads a2 (an input of its pair: directive), " \
        "not in this core list" in got
    assert A + "core.list:3: a3 reads a2 (its record hcons=), not in this core list" in got


@pytest.mark.parametrize("row,how", [
    ("v2", "its pair= partner"), ("v3", "its restart source"),
    ("v4", "its xid= forest row"), ("v5", "a member of its ladder=")])
def test_each_member_record_of_a_verify_row_is_read(repo, row, how):
    got = _lists(repo, core_v=row + "\n", ext_v="")
    assert V + "core.list:1: %s reads v1 (%s), not in this core list" % (row, how) in got, got


def test_a_row_flagged_d_reads_only_rows_flagged_d(repo):
    """The debug subset runs alone, so its selection is closed too."""
    got = _lists(repo, core_v="v1\nv2\td\n")
    assert got == [V + "core.list:2: v2 reads v1 (its pair= partner), not flagged d"], got
    got = _lists(repo, ext_amr="# grid: the order ladder\na3\td\no1\nag\npg\n")
    assert A + "extended.list:2: a3 reads a2 (its record hcons=), not flagged d" in got, got
    assert not any(" a1 (" in p for p in got), got     # a1 is flagged d in core.list


def test_a_row_flagged_d_reads_no_registered_bound(repo):
    """A bound file holds the frame digest of a production-build run: each
    record of BOUND_RECORDS is refused on a flagged row."""
    amr = LIST_FILES["amr_battery/battery.tsv"] + _AMR_ROW % ("az", "Box", "identity",
                                                              "zs3=s.json zs3_z=a1")
    got = _lists(repo, amr=amr, ext_amr="a3\no1\nag\td\npg\td\naz\td\n")
    assert got == [A + "extended.list:%d: %s is flagged d and reads a registered bound (%s): %s"
                   % (n, nm, r, cs.BOUND_HOW)
                   for n, nm, r in ((3, "ag", "ztb=b.json"), (5, "az", "zs3=s.json"))], got


def test_an_untied_posture_row_is_refused(repo):
    """A posture row tied only to an unlisted row (pg of ag) is refused too,
    and a record outside POSTURE_TIES (ztw=) ties none."""
    amr = LIST_FILES["amr_battery/battery.tsv"] + _AMR_ROW % ("ps", "Box", "report",
                                                              "ztw=a1 rep=posture")
    got = _lists(repo, amr=amr, ext_amr="a3\no1\nps\npg\n")
    assert got == [
        A + "extended.list:3: ps is a rep=posture row, which no record ties to a listed gated row",
        A + "extended.list:4: pg is a rep=posture row, which no record ties to a listed gated row",
        A + "battery.tsv:10: ag" + NO_LIST], got


def test_a_carried_failure_row_is_admitted_in_the_extended_verify_list_only(repo):
    assert _lists(repo) == []                     # vc in verify_battery/extended.list
    assert _lists(repo, core_v="v1\td\nv2\td\nvc\n", ext_v="v3\nv4\nv5\n") == [
        V + "core.list:3: vc is a carried_fail row, which only extended.list holds"]


def test_a_control_whose_ctl_of_names_an_unlisted_row_is_refused(repo):
    """ctl_of= ties its control only to a listed gated row; the row it names
    is read as a selection reads it."""
    amr = LIST_FILES["amr_battery/battery.tsv"] + _AMR_ROW % ("ax", "Box", "identity", "-") \
        + _AMR_ROW % ("pu", "Box", "report", "rep=posture ctl_of=ax")
    got = _lists(repo, amr=amr, ext_amr="a3\no1\nag\npg\npu\n")
    assert got == [
        A + "extended.list:5: pu is a rep=posture row, which no record ties to a listed gated row",
        A + "battery.tsv:12: ax" + NO_LIST,
        A + "extended.list:5: pu reads ax (its record ctl_of=), not in core.list or this list"], got


@pytest.mark.parametrize("named,extra,cls,refused", [
    ("lp", "pair:a1_new+a2_new", "report", True),    # a report pair (rep=layout)
    ("xf", "Box", "-", True),                        # a refusal row (expect_fail=)
    ("ai", "Box", "identity", False),                # an identity row
])
def test_a_control_is_tied_only_to_a_gated_row(repo, named, extra, cls, refused):
    """A gated row is of class identity or identity-meas with no rep= and no
    expect_fail= record: a control whose ctl_of= names a report pair or a
    refusal row is refused, one that names an identity row is admitted."""
    rec = {"lp": "rep=layout", "xf": "expect_fail=refused", "ai": "-"}[named]
    amr = LIST_FILES["amr_battery/battery.tsv"] + _AMR_ROW % (named, extra, cls, rec) \
        + _AMR_ROW % ("pq", "Box", "report", "rep=posture ctl_of=" + named)
    got = _lists(repo, amr=amr, ext_amr="a3\no1\nag\npg\n%s\npq\n" % named)
    want = [A + "extended.list:6: pq is a rep=posture row, which no record ties to a listed "
            "gated row"] if refused else []
    assert got == want, got


def test_a_name_the_shell_would_not_match_and_an_empty_list_are_refused(repo):
    """The runners take $(names <list>) unstripped, and no name at all selects
    the whole manifest."""
    got = _lists(repo, core_v="v1 \td\nv2\td\n", ext_v="# no row\n\n")
    assert V + "core.list:1: 'v1 ' is not a bare row name" in got
    assert V + ("extended.list names no row (a runner given no name runs its whole "
                "manifest)") in got
    assert V + "core.list:2: 'v2\\r' is not a bare row name" in _lists(repo, core_v="v1\td\nv2\r\n")


def test_a_control_tied_to_a_listed_gated_row_is_admitted(repo):
    """Either direction: pc names the core row a1 (ztw_diff=) and pk the core
    row a2 (ctl_of=), from the extended list too; the extended row ag names pg."""
    assert _lists(repo, core_amr="a1\td\na2\np1\npc\npk\n") == []
    assert _lists(repo, core_amr="a1\td\na2\np1\n", ext_amr="a3\no1\nag\npg\npc\npk\n") == []


def test_the_posture_ties_are_the_control_records():
    """ztb_ctl=, ztw_diff=, ctl_of= and the arm of the exceed form of hcons=
    (':exceed:<arm>' or a twin form ending in ':exceed'); no other record."""
    assert cs.posture_ties("ztb_ctl=g1 ztw_diff=w1 ctl_of=c1 hcons=t:e:exceed:e1 "
                           "hcons=t:e:twin:z1:x:exceed hcons=t:e:twin:z2:x ztw=n1 "
                           "zwords_ref=n2 restart_from=n3") == {"g1", "w1", "c1", "e1", "z1"}


def test_a_list_above_or_below_its_ceiling_is_refused(repo):
    """A list holds exactly its ceiling's count of names: one name more is
    refused with the rule for a needed row, one name fewer with the rule for
    a row that leaves."""
    assert _lists(repo) == []
    cs.LIST_CEILINGS["verify_battery/extended.list"] = 3
    assert problems(repo)["lists"] == [
        V + "extended.list: 4 names exceed its ceiling of 3 (%s)" % cs.LIST_CEILING_HOW]
    cs.LIST_CEILINGS["verify_battery/extended.list"] = 5
    assert problems(repo)["lists"] == [
        V + "extended.list: 4 names, below its ceiling of 5 (%s)" % cs.LIST_CEILING_LOW]


def test_the_row_valued_records_are_read_as_the_runner_reads_them():
    """battery_lib.sh sel_refs(): a value up to ':' (dose=), a map arm
    without its build (smap=), the whole value of the plain records (ztw=,
    ctl_of=), the arm after exceed or twin (hcons=, abg_cons=) only where it
    begins with a letter; a record sel_refs() does not read names no row."""
    got = cs.amr_reads("Box", "dose=d1:2 smap=m1_new:4 ztw=w1 hcons=x:1e-9:twin:t1 "
                              "abg_cons=x:exceed:1e-3 n_steps=4 restart_from=r1 ctl_of=k1 "
                              "ztb_exc=e1 pcg_le=p1:x zs3_ctl=a:z1 abg_scl=1.0:ctl:c1")
    assert sorted(r for r, _ in got) == ["d1", "k1", "m1", "r1", "t1", "w1"]
    assert cs.amr_reads("twin:f1_new+s1_old", "") == [
        ("f1", "an input of its twin: directive"), ("s1", "an input of its twin: directive")]
    assert cs.amr_reads("ZoneMS/ZoneMS2D_1", "") == []


DOC_MAP = ("# the planted doc map\nschema_version: 1\nmap:\n  # run documents\n  - name: r1\n"
           "    match:\n      - skill/stages/run/*.md\n    docs:\n      - skill/warmx/SKILL.md\n")


def _doc_map(root, text=DOC_MAP):
    _write(root, cs.DOC_MAP, text)
    return problems(root)["doc-map"]


def test_a_doc_map_path_that_resolves_to_nothing_is_refused_unless_baselined(repo, capsys):
    assert _doc_map(repo) == []
    gone = DOC_MAP.replace("      - skill/stages/run/*.md\n",
                           "      - skill/stages/run/*.md\n      - gone/x.f\n") + "      - doc/none.rst\n"
    assert _doc_map(repo, gone) == [cs.DOC_MAP + ": r1: docs doc/none.rst resolves to no file",
                                    cs.DOC_MAP + ": r1: match gone/x.f resolves to no file"]
    assert cs.update_baseline(cs.Tree(str(repo))) == 1
    assert "refused" in capsys.readouterr().out
    _baseline(repo, doc_map=["r1: docs doc/none.rst", "r1: match gone/x.f"])
    assert problems(repo)["doc-map"] == []
    _write(repo, cs.DOC_MAP, DOC_MAP)
    assert cs.run_checks(str(repo))[1] == 2          # two baseline entries may be lowered
    assert cs.update_baseline(cs.Tree(str(repo))) == 0
    assert json.loads((repo / cs.BASELINE).read_text())["doc_map"] == []


@pytest.mark.parametrize("old,new,want", [
    ("    docs:\n", "    owner: someone\n    docs:\n",
     "r1: unknown key 'owner' (a row's keys are name, match, docs)"),
    ("schema_version: 1\n", "schema_version: 1\nclaims: []\n",
     "unknown key 'claims' (the keys are schema_version, map)"),
    ("schema_version: 1\n", "schema_version: 2\n", "schema_version is 2, not 1"),
    ("name: r1", "name: R_1", "R_1: name 'R_1' is not of the form ^[a-z0-9][a-z0-9-]*$"),
    ("      - skill/warmx/SKILL.md\n", "      - skill/warmx/*.md\n",
     "r1: docs skill/warmx/*.md is a glob (a document is named by its path)"),
    ("    docs:\n      - skill/warmx/SKILL.md\n", "    docs: []\n",
     "r1: docs is not a non-empty list of paths"),
    ("map:\n", "map: []\n", "map is not a non-empty list of rows"),
])
def test_a_doc_map_of_the_wrong_shape_is_refused(repo, old, new, want):
    assert old in DOC_MAP
    text = DOC_MAP.replace(old, new, 1)
    if new == "map: []\n":
        text = text.split("map: []\n")[0] + "map: []\n"
    assert _doc_map(repo, text) == [cs.DOC_MAP + ": " + want]


def test_a_doc_map_row_name_is_used_once(repo):
    twice = DOC_MAP + "  # again\n  - name: r1\n    match:\n      - AGENTS.md\n    docs:\n" \
                      "      - CLAUDE.md\n"
    assert _doc_map(repo, twice) == [cs.DOC_MAP + ": r1: a second row of this name"]


def test_a_doc_map_outside_the_yaml_subset_is_refused_at_its_line(repo):
    assert _doc_map(repo, DOC_MAP + "    note: >-\n      x\n") == [
        cs.DOC_MAP + ":10: the block scalar header '>-' (admitted: |, |- and >, alone on the line)"]


def test_the_develop_stage_holds_its_doc_map(repo):
    _write(repo, "skill/stages/develop/SKILL.md", _skill(name="develop"))
    cs.write_pointers(cs.Tree(str(repo)))
    assert problems(repo)["doc-map"] == [cs.DOC_MAP + " is missing (the develop stage's doc map)"]
    assert _doc_map(repo) == []


def test_the_doc_map_of_this_repository_reads_clean():
    tree = cs.Tree(cs.repo_root(None))
    assert cs.DOC_MAP in tree.fileset
    assert cs.doc_map_problems(tree) == []


IDX = "skill/warmx/reference/arch-core.md"
TOP = "skill/warmx/reference/arch-core/state.md"
TOP2 = "skill/warmx/reference/arch-core/time.md"
INDEX = ("# Core\n\nThe index.\n\n## Topics\n\n| Topic | File |\n|---|---|\n"
         "| State | [state.md](arch-core/state.md) |\n")
TOPIC = ("# Core: state\n\nA topic of the [core record](../arch-core.md).\n\n## State\n\n"
         "### Rules\n\n- Keep u ordered.\n\n### Record\n\nText.\n")


def _record(root, index=INDEX, topic=TOPIC):
    _write(root, IDX, index)
    _write(root, TOP, topic)
    return problems(root)["records"]


def test_a_design_record_topic_opens_with_a_bounded_rules_block(repo):
    """The clean pair reads clean only with the depth test: fnmatch's '*'
    crosses '/', and a topic file read as an index would hold Rules."""
    assert _record(repo) == []
    assert "does not open with" in _record(repo, topic=TOPIC.replace(
        "### Rules\n\n- Keep u ordered.\n\n", ""))[0]
    assert "Rules block of 'State'" in _record(repo, topic=TOPIC.replace(
        "- Keep u ordered.", "- " + "x" * cs.RULES_BYTES))[0]
    assert _record(repo, topic="# Core: state\n\nNo section.\n") == [
        TOP + ": a topic file holds 0 \"## \" sections, not exactly one"]


def test_a_topic_file_is_one_section_within_its_ceiling(repo):
    assert _record(repo, topic=TOPIC + "\n## Time\n\n### Rules\n\n- r\n\n### Record\n\nx\n") == [
        TOP + ": a topic file holds 2 \"## \" sections, not exactly one"]
    got = _record(repo, topic=TOPIC + ("word " * 15 + "\n") * (cs.TOPIC_BYTES // 75 + 1))
    assert len(got) == 1 and got[0].startswith(TOP + ": ") and \
        got[0].endswith("exceeds the topic ceiling of %d B" % cs.TOPIC_BYTES)


def test_an_index_links_each_topic_once_and_states_no_rules(repo):
    _write(repo, TOP2, TOPIC.replace("State", "Time"))
    assert _record(repo) == [IDX + ": does not link its topic file " + TOP2]
    both = INDEX + "| Time | [time.md](arch-core/time.md) |\n"
    assert _record(repo, index=both + "\nSee [time.md](arch-core/time.md#time).\n") == [
        IDX + ": links the topic file %s 2 times (exactly once)" % TOP2]
    assert _record(repo, index=both + "\n### Rules\n\n- r\n") == [
        IDX + ": an index holds a \"### Rules\" heading (a topic file's)"]
    got = _record(repo, index=both + ("word " * 15 + "\n") * (cs.INDEX_BYTES // 75 + 1))
    assert len(got) == 1 and got[0].endswith("exceeds the index ceiling of %d B" % cs.INDEX_BYTES)
    assert _record(repo, index=both) == []


def test_an_index_links_no_other_record_and_a_topic_directory_has_its_index(repo):
    other = "skill/warmx/reference/arch-forest/amr.md"
    _write(repo, other, TOPIC.replace("arch-core", "arch-forest"))
    assert _record(repo) == ["skill/warmx/reference/arch-forest/: a topic directory without its "
                             "index skill/warmx/reference/arch-forest.md"]
    _write(repo, "skill/warmx/reference/arch-forest.md",
           INDEX.replace("arch-core/state.md", "arch-forest/amr.md"))
    assert _record(repo) == []
    assert _record(repo, index=INDEX + "\n[amr.md](arch-forest/amr.md)\n") == [
        IDX + ": links %s, a topic file of another record" % other]


def test_a_task_path_over_its_ceiling_or_missing_a_file(repo, monkeypatch):
    monkeypatch.setattr(cs, "TASKS", (("t", ("AGENTS.md", "skill/stages/run/SKILL.md"), 10),
                                      ("u", ("skill/stages/none/SKILL.md",), 10 ** 6)))
    got = problems(repo)["tasks"]
    assert len(got) == 2 and got[0].startswith("task t: ") and "exceeds its ceiling of 10 B" in got[0]
    assert got[1] == "task u: skill/stages/none/SKILL.md is missing"


def test_a_task_loads_the_largest_of_several_files_it_may_read(repo, monkeypatch):
    """A tuple among a task's paths is one file of several (a session's procedure
    reference): its largest is counted, and each of its paths must exist."""
    _write(repo, "skill/p/a.md", "a" * 100)
    _write(repo, "skill/p/b.md", "b" * 300)
    agents = (repo / "AGENTS.md").stat().st_size
    group = ("skill/p/a.md", "skill/p/b.md")
    monkeypatch.setattr(cs, "TASKS", (("fits", ("AGENTS.md", group), agents + 300),
                                      ("over", ("AGENTS.md", group), agents + 299),
                                      ("gone", (("skill/p/a.md", "skill/p/none.md"),), 10 ** 6)))
    assert problems(repo)["tasks"] == [
        "task over: %d B to load exceeds its ceiling of %d B" % (agents + 300, agents + 299),
        "task gone: skill/p/none.md is missing"]


def test_a_task_that_loads_the_manuscript_skill_loads_its_session_start():
    """Every session of the manuscript skill (its SKILL.md under cs._P) starts by recalling
    the manuscript's issue (the tracker skill's procedure 1) and reads project.md, and a
    study's gates are comments on its issue: each task holding that SKILL.md holds both.
    An editing round is a task of its own: the reference of the manuscript's kind, one of
    three, with the revision and the synchronization references."""
    skill = cs._P + "SKILL.md"
    tasks = {name: files for name, files, _cap in cs.TASKS}
    held = sorted(name for name, files in tasks.items() if skill in files)
    assert len(held) >= 3, held
    for name in held:
        for need in (cs._P + "reference/project.md", "skill/github/SKILL.md"):
            assert need in tasks[name], (name, need)
    kinds = tuple(cs._P + "reference/%s.md" % k for k in ("model-paper", "system-paper",
                                                          "study"))
    rounds = [name for name in held if kinds in tasks[name]
              and cs._P + "reference/revision.md" in tasks[name]
              and cs._P + "reference/sync.md" in tasks[name]]
    assert rounds == ["paper-revision"], held


# ------------------------------------------------------------ check_examples
def _examples_lint(skill_root):
    p = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "check_examples.py"),
                        str(skill_root)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout


@pytest.mark.parametrize("rel", ["stages/run/scripts/fetch.sh", "stages/run/SKILL.md",
                                 "warmx/reference/site-vega.md"])
def test_a_credential_in_any_scanned_file_is_refused_by_line(repo, rel):
    secret = "Xq7" + "Lm2Vb9Rt"
    _write(repo / "skill", rel, "# notes\nNo passwords or tokens here.\npass" + "word = '%s'\n" % secret)
    rc, out = _examples_lint(repo / "skill")
    assert rc == 1, out
    assert "%s: possible credential at line 3" % ("skill/" + rel) in out
    assert secret not in out


def test_code_that_reads_a_secret_at_run_time_is_not_refused(repo):
    _write(repo / "skill", "stages/run/scripts/fetch.py",
           "user, pass" + "word = get_creds(a.user, a.pass" + "word)\n"
           "token = secrets.token_urlsafe(18)\n")
    rc, out = _examples_lint(repo / "skill")
    assert rc == 0 and "possible credential" not in out, out
