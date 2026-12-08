#!/usr/bin/env python3
"""doc_impact.py - the documents a range of commits invalidates, read through the doc map.

Recurring task: landing step 2 of skill/stages/develop/SKILL.md.  Where a change
alters documented behaviour, this report lists, for the commits of RANGE, the
manual pages, skill documents and READMEs that develop's doc map
(skill/stages/develop/doc-map.yaml) ties to the changed files, and the changed
files no row maps.  It reads git and the map and writes nothing.  Stdlib only,
Python 3.6+.

Usage: doc_impact.py [RANGE] [--map FILE] [--code DIR]
  RANGE   A..B or A...B as `git diff` reads it (default HEAD~1..HEAD, the commit
          just landed)
  --map   the doc map (default: DIR/skill/stages/develop/doc-map.yaml)
  --code  the code repository (default: the checkout holding this script, found
          upward as the directory with AGENTS.md and skill/)

The report, in order: CHANGED FILES (a rename as its two paths); FIRED ROWS (each
row whose match holds a changed file, with those files); DOCUMENTS TO RE-READ (the
union of the fired rows' docs, each marked [changed in the range], [generated] by
the rule of skill/warmx/scripts/agent_guard.py, or [missing]); UNMAPPED FILES
(changed files no row matches); CHECKLIST (re-read each document against the diff;
regenerate a generated page from its source; build Sphinx on a compute node when
doc/ is touched; a recurring unmapped file earns a row; manuscripts are the papers
skill's).  A glob is fnmatch's, its `*` crossing `/`.

Exit: 0 after the report, whatever it lists (it never gates); 2 a RANGE that is no
range or that git cannot read, a map that is missing, outside the YAML subset of
skill/warmx/scripts/yaml_subset.py or of the wrong shape
(skill/warmx/scripts/check_skillset.py doc_map_shape()), or a DIR that is no
WARM-X checkout.

Not established: that a listed document is wrong (its reader judges it against the
diff), that an unlisted one is right (the map holds the known ties only), or anything
about a manuscript.
"""
import argparse
import fnmatch
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "..", "warmx", "scripts")))
import agent_guard  # noqa: E402  check_generated(): the generated-file rule of AGENTS.md
import check_skillset  # noqa: E402  DOC_MAP and doc_map_shape(), the map's one shape rule
import yaml_subset  # noqa: E402

DEFAULT_RANGE = "HEAD~1..HEAD"


class Refusal(Exception):
    """A range, map or repository this report cannot read (exit 2)."""


def is_checkout(d):
    return os.path.isfile(os.path.join(d, "AGENTS.md")) and os.path.isdir(os.path.join(d, "skill"))


def code_root(override=None):
    """The code repository: OVERRIDE when it is a checkout, else the nearest
    directory above this script that holds AGENTS.md and skill/."""
    if override:
        d = os.path.abspath(override)
        if not is_checkout(d):
            raise Refusal("%s is no WARM-X checkout (no AGENTS.md and skill/)" % d)
        return d
    d = HERE
    while not is_checkout(d):
        if os.path.dirname(d) == d:
            raise Refusal("no WARM-X checkout above %s; give --code" % HERE)
        d = os.path.dirname(d)
    return d


def load_map(path):
    """The rows of the doc map at PATH, refused unless it loads and has its shape."""
    try:
        data = yaml_subset.load_file(path)
    except yaml_subset.YamlSubsetError as e:
        raise Refusal("the doc map is outside the YAML subset: %s" % e)
    except OSError as e:
        raise Refusal("the doc map %s cannot be read (%s)" % (path, e.strerror or e))
    probs = check_skillset.doc_map_shape(data)
    if probs:
        raise Refusal("the doc map %s has the wrong shape:\n  %s" % (path, "\n  ".join(probs)))
    return data["map"]


def changed_files(code, rng):
    """The sorted paths `git diff --name-only --no-renames RANGE` names in CODE."""
    if ".." not in rng or rng.startswith("-"):
        raise Refusal("%r is no range (A..B or A...B)" % rng)
    try:
        p = subprocess.run(["git", "-C", code, "diff", "--name-only", "--no-renames", "-z",
                            rng, "--"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        raise Refusal("git cannot be run (%s)" % e)
    if p.returncode:
        raise Refusal("git diff %s failed: %s" % (rng, p.stderr.decode("utf-8", "replace").strip()))
    return sorted({n for n in p.stdout.decode("utf-8", "surrogateescape").split("\0") if n})


def marks(code, doc, changed):
    out = ["changed in the range"] if doc in changed else []
    path = os.path.join(code, doc)
    if not os.path.isfile(path):
        out.append("missing")
    elif agent_guard.check_generated(path, None):
        out.append("generated")
    return out


def report(code, rng, map_path, rows, changed):
    """The text of the report (module docstring)."""
    fired, covered = [], set()
    for row in rows:
        hits = [f for f in changed if any(fnmatch.fnmatchcase(f, g) for g in row["match"])]
        if hits:
            fired.append((row, hits))
            covered.update(hits)
    docs = sorted({d for row, _ in fired for d in row["docs"]})
    unmapped = [f for f in changed if f not in covered]
    shown = os.path.relpath(map_path, code)
    shown = map_path if shown.startswith("..") else shown
    out = ["DOC-IMPACT: %s  (code %s, map %s)" % (rng, code, shown),
           "== CHANGED FILES (%d) ==" % len(changed)]
    out += ["  " + f for f in changed]
    out.append("== FIRED ROWS (%d) ==" % len(fired))
    out += ["  %s: %s" % (row["name"], ", ".join(hits)) for row, hits in fired]
    out.append("== DOCUMENTS TO RE-READ (%d) ==" % len(docs))
    generated = 0
    for d in docs:
        m = marks(code, d, changed)
        generated += "generated" in m
        out.append("  " + d + "".join("  [%s]" % x for x in m))
    out.append("== UNMAPPED FILES (%d) ==" % len(unmapped))
    out += ["  " + f for f in unmapped]
    sphinx = any(p.startswith("doc/") for p in changed + docs)
    out += [
        "== CHECKLIST ==",
        "  1. Re-read each document above against `git diff %s` and correct what the "
        "change moved." % rng,
        "  2. Regenerate each [generated] document (%d listed) from its source, with the "
        "generator its head or AGENTS.md names; never edit one by hand." % generated,
        "  3. " + ("Build Sphinx on a compute node: the range or a listed document is "
                   "under doc/." if sphinx else
                   "No Sphinx build: nothing under doc/ is changed or listed."),
        "  4. Each unmapped file: a recurring one earns a row in %s; otherwise state "
        "why no document depends on it." % shown,
        "  5. Manuscripts are not mapped here: their triage against code changes is the "
        "papers skill's (skill/papers/SKILL.md), never a step of a landing."]
    return "\n".join(out) + "\n"


def main(argv=None):
    doc = __doc__.split("\n\n")          # title, task, usage, report, exit, limits
    ap = argparse.ArgumentParser(prog="doc_impact.py", description="\n\n".join(doc[:2]),
                                 epilog="\n\n".join(doc[3:]),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("range", nargs="?", default=DEFAULT_RANGE,
                    help="A..B or A...B (default %s)" % DEFAULT_RANGE)
    ap.add_argument("--map", help="the doc map (default: DIR/%s)" % check_skillset.DOC_MAP)
    ap.add_argument("--code", metavar="DIR", help="the code repository (default: the "
                    "checkout holding this script)")
    args = ap.parse_args(argv)
    try:
        code = code_root(args.code)
        map_path = os.path.abspath(args.map) if args.map else \
            os.path.join(code, check_skillset.DOC_MAP)
        rows = load_map(map_path)
        changed = changed_files(code, args.range)
    except Refusal as e:
        sys.stderr.write("doc_impact.py: %s\n" % e)
        return 2
    sys.stdout.write(report(code, args.range, map_path, rows, changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
