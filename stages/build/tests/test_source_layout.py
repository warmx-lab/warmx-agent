"""The directory structure of src/ and its index src/FILES.md.

Recurring task: guards the arrangement of the solver sources whenever a source of src/ is
added, removed or moved, an entry of src/FILES.md is written, or `make depend` rewrites the link
lists of src/dependencies.make.  Five rules, each read from the checkout (git ls-files, the
committed index, the Makefile and dependencies.make), never from a list kept here:

  (i)   every tracked source (*.f, *.h) lies one or two directory levels below src/, none at its
        top, and its base name is unique across src/ without regard to case: the dependency
        engine, dependencies.make and every citation name a file by its base name alone;
  (ii)  every tracked source has exactly one entry among the Entries of src/FILES.md, under the
        heading '### `<dir>/`' of the directory it lies in, no entry names an absent file, and
        the map of src/FILES.md names every directory that holds a source;
  (iii) by the link lists of dependencies.make, no file under verify/ or tools/ is linked by
        warmx, and every source outside them is, but a layer of the carried plasma engine in
        ionosphere/fa_<layer>/ that a *_verify or tst_* program links and warmx does not
        (placement test 1 of src/FILES.md);
  (iv)  no file under lib/ has a `use` statement or includes mpif.h or a project header, read
        with the statement lexer of config/fortran_deps.py (placement test 2);
  (v)   the Programs table of the map has one row per program of src/Makefile, each with the
        directory of the program's main file.

Read-only; one file at a time from the repository root:
    bash skill/stages/develop/scripts/checks.sh file skill/stages/build/tests/test_source_layout.py
"""
import os
import re
import subprocess

import fortran_deps as fd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
SRC = os.path.join(REPO, "src")
SUFFIXES = (".f", ".h")
OUTSIDE_WARMX = ("verify", "tools")
#: the directory of a layer of the carried plasma engine (placement test 1 of src/FILES.md):
#: production code that its certificate alone links until the engine is wired into warmx
CARRIED_LAYER = re.compile(r"^ionosphere/fa_[a-z0-9_]+$")


def tracked_sources():
    """{repo path under src/: path below src/} of every tracked *.f and *.h."""
    out = subprocess.check_output(["git", "-C", REPO, "ls-files", "-z", "--", "src"])
    paths = [p for p in out.decode().split("\0") if p.endswith(SUFFIXES)]
    assert paths, "git ls-files lists no source under src/ in %s" % REPO
    return {p: p[len("src/"):] for p in paths}


def directory(rel):
    return os.path.dirname(rel)


# ----------------------------------------------------------------- rule (i)

def test_sources_lie_one_or_two_levels_down_with_unique_base_names():
    seen = {}
    problems = []
    for path, rel in sorted(tracked_sources().items()):
        depth = rel.count("/")
        if depth == 0:
            problems.append("%s: a source at the top of src/ (rule: every source lies in the "
                            "directory the placement policy of src/FILES.md gives it)" % path)
        elif depth > 2:
            problems.append("%s: a source %d levels below src/ (rule: one or two levels; the "
                            "build and the dependency engine read no deeper)" % (path, depth))
        seen.setdefault(os.path.basename(rel).lower(), []).append(path)
    for base, paths in sorted(seen.items()):
        if len(paths) > 1:
            problems.append("%s: base name %s occurs %d times (rule: a base name is unique "
                            "across src/ without regard to case)" % (" ".join(paths), base,
                                                                      len(paths)))
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- rule (ii)

def files_md():
    """(map text, [(heading dir or None, entry base name, line number)])."""
    lines = open(os.path.join(SRC, "FILES.md"), encoding="utf-8").read().split("\n")
    assert "## Map" in lines and "## Entries" in lines, \
        "src/FILES.md: the sections '## Map' and '## Entries' are both required"
    m0, e0 = lines.index("## Map"), lines.index("## Entries")
    end_map = next(i for i in range(m0 + 1, len(lines)) if lines[i].startswith("## "))
    entries = []
    heading = None
    for n, line in enumerate(lines[e0 + 1:], e0 + 2):
        if line.startswith("## "):
            break
        h = re.fullmatch(r"### `(.+)/`", line)
        if h:
            heading = h.group(1)
            continue
        if line.startswith("### "):
            heading = None
            continue
        e = re.match(r"- `([^`]+)`", line)
        if e:
            name = e.group(1)
            if not name.endswith(SUFFIXES):
                name += ".f"            # a program's entry names the program; its main file
            entries.append((heading, name, n))
    return "\n".join(lines[m0:end_map]), entries


def test_every_source_has_one_entry_under_its_directory_heading():
    sources = tracked_sources()
    by_base = {os.path.basename(rel): rel for rel in sources.values()}
    map_text, entries = files_md()
    problems = []
    count = {}
    for heading, name, n in entries:
        count[name] = count.get(name, 0) + 1
        rel = by_base.get(name)
        if rel is None:
            problems.append("src/FILES.md:%d: entry %s names no tracked source (rule: an entry "
                            "per source, removed with its file)" % (n, name))
        elif heading != directory(rel):
            problems.append("src/FILES.md:%d: entry %s stands under %s, the file lies in src/%s "
                            "(rule: an entry stands under the heading '### `<dir>/`' of its "
                            "directory)" % (n, name, "'### `%s/`'" % heading if heading
                                            else "no directory heading", rel))
    for name, rel in sorted(by_base.items()):
        if count.get(name, 0) != 1:
            problems.append("src/%s: %d entries in src/FILES.md (rule: exactly one entry per "
                            "source)" % (rel, count.get(name, 0)))
    for d in sorted({directory(rel) for rel in sources.values()}):
        if "`%s/`" % d not in map_text:
            problems.append("src/%s/: a directory that holds sources is not named in the map of "
                            "src/FILES.md (rule: the map names every source directory with "
                            "its purpose and placement rule)" % d)
    assert not problems, "\n".join(problems)


# --------------------------------------------------------------- rule (iii)

def makefile_programs():
    text = open(os.path.join(SRC, "Makefile")).read()
    progs = []
    for var in ("MPI_PROGRAMS", "SERIAL_PROGRAMS"):
        m = re.search(r"^%s\s*=\s*((?:[^\n]*\\\n)*[^\n]*)" % var, text, re.M)
        assert m, "src/Makefile: no %s list" % var
        progs.extend(m.group(1).replace("\\\n", " ").split())
    return progs


def test_the_programs_table_of_the_index_names_the_programs_of_the_makefile():
    """The table '### Programs' of the map: one row per program of the Makefile's two lists,
    and the directory it states is the directory of the program's main file."""
    lines = open(os.path.join(SRC, "FILES.md"), encoding="utf-8").read().split("\n")
    assert "### Programs" in lines, "src/FILES.md: the map has no '### Programs' table"
    start = lines.index("### Programs")
    rows = {}
    for line in lines[start + 1:]:
        if line.startswith("#"):
            break
        m = re.match(r"\| `([A-Za-z0-9_]+)` \|[^|]*\| `([^`]+)/` \|", line)
        if m:
            rows[m.group(1)] = m.group(2)
    by_base = {os.path.basename(rel): rel for rel in tracked_sources().values()}
    progs = makefile_programs()
    problems = []
    for name in sorted(set(progs) - set(rows)):
        problems.append("src/FILES.md: the Programs table has no row for %s, a program of "
                        "src/Makefile" % name)
    for name in sorted(set(rows) - set(progs)):
        problems.append("src/FILES.md: the Programs table names %s, which is in neither program "
                        "list of src/Makefile" % name)
    for name in sorted(set(rows) & set(progs)):
        rel = by_base.get(name + ".f")
        if rel is None:
            problems.append("src/Makefile: program %s has no main file %s.f in the tree"
                            % (name, name))
        elif directory(rel) != rows[name]:
            problems.append("src/FILES.md: the Programs table places %s in %s/, its main file "
                            "lies in src/%s" % (name, rows[name], rel))
    assert not problems, "\n".join(problems)


def link_lists():
    progs = set(makefile_programs())
    lists = {}
    for line in open(os.path.join(SRC, "dependencies.make")):
        m = re.match(r"^([A-Za-z0-9_]+):(.*)$", line.rstrip("\n"))
        if m and m.group(1) in progs:
            lists[m.group(1)] = set(m.group(2).split())
    missing = sorted(progs - set(lists))
    assert not missing, "src/dependencies.make: no link list for %s (run make depend)" % missing
    return lists


def test_warmx_links_every_production_source_and_nothing_of_verify_or_tools():
    lists = link_lists()
    warmx = lists["warmx"]
    certificates = [lists[p] for p in lists if p.endswith("_verify") or p.startswith("tst_")]
    problems = []
    for path, rel in sorted(tracked_sources().items()):
        if not rel.endswith(".f"):
            continue
        obj = os.path.basename(rel)[:-2] + ".o"
        top = rel.split("/")[0]
        if top in OUTSIDE_WARMX and obj in warmx:
            problems.append("%s: warmx links it, yet it lies in %s/ (rule, placement test 1: "
                            "everything warmx links is production)" % (path, top))
        elif top not in OUTSIDE_WARMX and obj not in warmx:
            if CARRIED_LAYER.match(directory(rel)) and any(obj in c for c in certificates):
                continue
            problems.append("%s: warmx does not link it, yet it lies outside verify/ and tools/ "
                            "(rule, placement test 1: verify/ when a *_verify or tst_* program "
                            "links it, else tools/)" % path)
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- rule (iv)

def test_lib_files_use_no_module_and_include_no_mpi_or_project_header():
    sources = tracked_sources()
    headers = {os.path.basename(rel).lower() for rel in sources.values() if rel.endswith(".h")}
    lib = sorted(p for p, rel in sources.items() if rel.split("/")[0] == "lib")
    assert lib, "src/lib/ holds no tracked source"
    problems = []
    for path in lib:
        with open(os.path.join(REPO, path), "rb") as fh:
            text = fh.read().decode("latin-1")
        for st in fd.lex(text):
            if fd._USE_RE.match(st.code):
                problems.append("%s:%d: a use statement (rule, placement test 2: a lib/ file "
                                "uses no module)" % (path, st.line))
            elif fd._INCLUDE_STMT_RE.match(st.code) and st.literals:
                inc = st.literals[0].strip().lower()
                if inc == fd.MPI_INCLUDE or inc in headers:
                    problems.append("%s:%d: include '%s' (rule, placement test 2: a lib/ file "
                                    "includes neither mpif.h nor a project header)"
                                    % (path, st.line, inc))
    assert not problems, "\n".join(problems)
