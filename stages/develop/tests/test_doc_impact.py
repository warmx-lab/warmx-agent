"""doc_impact.py reports the documents a range invalidates and refuses what it cannot read.

Recurring task: guards skill/stages/develop/scripts/doc_impact.py, the report of
landing step 2, whenever its sections, its marks, its range and map handling or
its exit contract change.  Each case plants a small git repository under tmp_path
(AGENTS.md, skill/, a doc map, sources and documents) with its own git
configuration, and runs the script on it as a person runs it.
"""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.normpath(os.path.join(HERE, "..", "scripts", "doc_impact.py"))
MAP = "skill/stages/develop/doc-map.yaml"
SECTIONS = ["== CHANGED FILES", "== FIRED ROWS", "== DOCUMENTS TO RE-READ", "== UNMAPPED FILES",
            "== CHECKLIST =="]
DOC_MAP = """\
# the planted doc map
schema_version: 1
map:
  # solver file a
  - name: solver-a
    match:
      - src/a.f
    docs:
      - doc/source/user/a.rst
      - doc/source/user/gen.rst
  # the tools
  - name: tools
    match:
      - tools/*
    docs:
      - skill/x/README.md
      - skill/x/gone.md
  # every solver source
  - name: src-inventory
    match:
      - src/*.f
    docs:
      - src/FILES.md
"""


def _env():
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return env


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false"] + list(args), check=True, env=_env(),
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _write(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def repo(tmp_path):
    """Three commits: the tree; src/a.f, tools/t.py and notes/n.txt changed; src/b.f
    renamed to src/c.f and doc/source/user/a.rst changed."""
    root = tmp_path / "code"
    for rel, text in {"AGENTS.md": "# Agents\n", "skill/stages/develop/SKILL.md": "# develop\n",
                      MAP: DOC_MAP, "src/a.f": "      program a\n", "src/b.f": "c b\n",
                      "src/FILES.md": "# Files\n", "doc/source/user/a.rst": "A\n",
                      "doc/source/user/gen.rst": "..\n.. GENERATED from x.yaml by gen.py\n",
                      "skill/x/README.md": "# x\n", "tools/t.py": "pass\n"}.items():
        _write(root, rel, text)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "tree")
    _write(root, "src/a.f", "      program a2\n")
    _write(root, "tools/t.py", "pass  # 2\n")
    _write(root, "notes/n.txt", "n\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "second")
    _git(root, "mv", "src/b.f", "src/c.f")
    _write(root, "doc/source/user/a.rst", "A2\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "third")
    return root


def run(repo, *args):
    p = subprocess.run([sys.executable, "-I", SCRIPT, "--code", str(repo)] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                       env=_env())
    return p.returncode, p.stdout, p.stderr


def section(out, head):
    """The lines under the section whose header begins with HEAD."""
    lines = out.split("\n")
    at = next(i for i, l in enumerate(lines) if l.startswith(head))
    end = next((i for i in range(at + 1, len(lines)) if lines[i].startswith("==")), len(lines))
    return [l.strip() for l in lines[at + 1:end] if l.strip()]


def test_the_default_range_reports_the_last_commit_in_five_sections(repo):
    rc, out, err = run(repo)
    assert rc == 0 and err == ""
    assert out.startswith("DOC-IMPACT: HEAD~1..HEAD  (code %s, map %s)" % (repo, MAP))
    heads = [l for l in out.split("\n") if l.startswith("==")]
    assert [h.split(" (")[0].rstrip(" =") for h in heads] == [s.rstrip(" =") for s in SECTIONS]
    assert section(out, "== CHANGED FILES (3)") == ["doc/source/user/a.rst", "src/b.f", "src/c.f"]
    assert section(out, "== FIRED ROWS (1)") == ["src-inventory: src/b.f, src/c.f"]
    assert section(out, "== DOCUMENTS TO RE-READ (1)") == ["src/FILES.md"]
    assert section(out, "== UNMAPPED FILES (1)") == ["doc/source/user/a.rst"]
    assert "Build Sphinx on a compute node" in out


def test_a_range_fires_rows_and_marks_each_document_without_writing(repo):
    before = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--ignored"],
                            stdout=subprocess.PIPE, universal_newlines=True, env=_env()).stdout
    rc, out, _ = run(repo, "HEAD~2..HEAD")
    assert rc == 0
    assert section(out, "== CHANGED FILES (6)") == [
        "doc/source/user/a.rst", "notes/n.txt", "src/a.f", "src/b.f", "src/c.f", "tools/t.py"]
    assert section(out, "== FIRED ROWS (3)") == [
        "solver-a: src/a.f", "tools: tools/t.py", "src-inventory: src/a.f, src/b.f, src/c.f"]
    assert section(out, "== DOCUMENTS TO RE-READ (5)") == [
        "doc/source/user/a.rst  [changed in the range]", "doc/source/user/gen.rst  [generated]",
        "skill/x/README.md", "skill/x/gone.md  [missing]", "src/FILES.md"]
    assert section(out, "== UNMAPPED FILES (2)") == ["doc/source/user/a.rst", "notes/n.txt"]
    checklist = section(out, "== CHECKLIST")
    assert len(checklist) == 5 and "(1 listed)" in checklist[1]
    assert checklist[3].endswith("why no document depends on it.") and MAP in checklist[3]
    assert "papers skill's" in checklist[4] and "never a step of a landing" in checklist[4]
    after = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--ignored"],
                           stdout=subprocess.PIPE, universal_newlines=True, env=_env()).stdout
    assert before == after == ""


def test_a_listed_document_under_doc_asks_for_sphinx_with_nothing_under_doc_changed(repo):
    """A change outside doc/ that fires a row naming a doc/ document asks for the build."""
    _write(repo, "src/a.f", "      program a3\n")
    _git(repo, "commit", "-q", "-am", "solver only")
    rc, out, _ = run(repo)
    assert rc == 0 and section(out, "== CHANGED FILES (1)") == ["src/a.f"]
    assert "doc/source/user/a.rst" in section(out, "== DOCUMENTS TO RE-READ (")
    assert "Build Sphinx on a compute node: the range or a listed document is under doc/." \
        in out


def test_no_sphinx_build_is_asked_when_nothing_under_doc_is_touched(repo):
    _write(repo, "tools/t.py", "pass  # 3\n")
    _git(repo, "commit", "-q", "-am", "tools only")
    rc, out, _ = run(repo)
    assert rc == 0 and section(out, "== FIRED ROWS (1)") == ["tools: tools/t.py"]
    assert "No Sphinx build: nothing under doc/ is changed or listed." in out


def test_an_empty_range_reports_nothing_and_exits_0(repo):
    rc, out, _ = run(repo, "HEAD..HEAD")
    assert rc == 0
    assert all("(0) ==" in h for h in out.split("\n") if h.startswith("==") and "CHECKLIST" not in h)


@pytest.mark.parametrize("args,fragment", [
    (["HEAD"], "'HEAD' is no range"),
    (["nosuch..HEAD"], "git diff nosuch..HEAD failed"),
    (["HEAD~9..HEAD"], "git diff HEAD~9..HEAD failed"),
    (["a..b", "c..d"], "unrecognized arguments"),
    (["--output=x..y"], "unrecognized arguments"),
])
def test_a_range_that_git_cannot_read_or_that_is_no_range_exits_2(repo, args, fragment):
    rc, out, err = run(repo, *args)
    assert (rc, out) == (2, "") and fragment in err, err


@pytest.mark.parametrize("old,new,fragment", [
    ("    docs:\n      - src/FILES.md\n", "    docs:\n      - src/FILES.md\n    owner: someone\n",
     "src-inventory: unknown key 'owner'"),
    ("schema_version: 1\n", "schema_version: 1\nnotes: x\n", "unknown key 'notes'"),
    ("schema_version: 1\n", "schema_version: 2\n", "schema_version is 2, not 1"),
    ("  - name: tools\n", "  - name: Tools\n", "name 'Tools' is not of the form"),
    ("  - name: tools\n", "  - name: solver-a\n", "solver-a: a second row of this name"),
    ("      - skill/x/gone.md\n", "      - skill/x/*.md\n", "docs skill/x/*.md is a glob"),
    ("    match:\n      - tools/*\n", "    match: []\n", "tools: match is not a non-empty list"),
])
def test_a_map_of_the_wrong_shape_exits_2_naming_the_problem(repo, old, new, fragment):
    text = (repo / MAP).read_text()
    assert old in text
    _write(repo, MAP, text.replace(old, new, 1))
    rc, out, err = run(repo)
    assert (rc, out) == (2, "") and "has the wrong shape" in err and fragment in err, err


def test_a_map_outside_the_yaml_subset_exits_2_naming_its_line(repo):
    _write(repo, MAP, DOC_MAP.replace("    docs:\n      - src/FILES.md\n",
                                      "    docs:\n      - src/FILES.md\n    note: >-\n      x\n"))
    rc, out, err = run(repo)
    assert rc == 2 and "outside the YAML subset" in err and "doc-map.yaml:24:" in err, err


def test_a_missing_map_exits_2(repo):
    (repo / MAP).unlink()
    rc, out, err = run(repo)
    assert rc == 2 and "cannot be read" in err


def test_an_explicit_map_is_read_in_place_of_the_tree_s(repo, tmp_path):
    other = tmp_path / "other.yaml"
    other.write_text("schema_version: 1\nmap:\n  # notes\n  - name: notes\n    match:\n"
                     "      - notes/*\n    docs:\n      - skill/x/README.md\n")
    rc, out, _ = run(repo, "HEAD~2..HEAD~1", "--map", str(other))
    assert rc == 0 and "map %s)" % other in out.split("\n")[0]
    assert section(out, "== FIRED ROWS (1)") == ["notes: notes/n.txt"]
    assert section(out, "== UNMAPPED FILES (2)") == ["src/a.f", "tools/t.py"]


def test_a_directory_that_is_no_checkout_exits_2(tmp_path):
    rc, out, err = run(tmp_path)
    assert rc == 2 and "is no WARM-X checkout" in err


def test_the_code_repository_is_found_above_the_script():
    p = subprocess.run([sys.executable, "-I", "-c",
                        "import importlib.util as u, sys; s = u.spec_from_file_location('d', "
                        "sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m); "
                        "print(m.code_root())", SCRIPT], stdout=subprocess.PIPE,
                       universal_newlines=True)
    root = p.stdout.strip()
    assert os.path.isfile(os.path.join(root, "AGENTS.md"))
    assert SCRIPT == os.path.join(root, "skill", "stages", "develop", "scripts", "doc_impact.py")
