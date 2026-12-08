#!/usr/bin/env python3
"""src_tree.py - the one locator of a solver source file by its base name.

Recurring task: every tool and test outside the build that opens, lists or cites a
source of src/ (the schema and citation checkers, the stage test suites, the manuscript
tools) finds it here, by base name, so that none joins a directory with a name of its
own.  The sources lie in the directories of src/ that src/FILES.md maps, one or two
levels below it; a base name is unique across them and is the name the build, the
citations (`<file>.f <routine>()`) and this module use.

The walk has the depth, skip and uniqueness rules of the build's own engine
(config/fortran_deps.py), to which skill/stages/build/tests pins it on the checkout (the
engine alone also refuses a source at the top beside the directories and a build product
inside one): files ending in .f or .h at depth 0 to MAX_DEPTH below
the root (depth 0 is a flat tree: a test fixture, or a revision before the directories),
directories whose name starts with '.' and __pycache__ skipped, links to directories not
followed, base names compared without regard to case.  Every failure is an error with
the paths in its message, never an empty result: a base name found twice, a root that
holds no source, a name that is not there.

    import src_tree
    src_tree.path("check_inputs.f")        # absolute path, or SourceError
    src_tree.find("check_inputs.f")        # absolute path, or None
    src_tree.sources()                     # every *.f, sorted by base name
    src_tree.include_dirs()                # the root, then each directory holding a .h
    src_tree.repo_path("check_inputs.f")   # "src/input/check_inputs.f"
    src_tree.index_from_paths(lines)       # the same map from `git ls-tree -r --name-only`

The root is the src/ of the checkout this file lies in.  A caller that honours the
WARMX_SRC override passes root=src_tree.env_root().

    src_tree.py root | path NAME... | list [--suffix .h] | check      (exit 1 on an error)

Standard library only; runs under Python 3.6.
"""
import os
import sys

SUFFIXES = (".f", ".h")
MAX_DEPTH = 2
SKIP_DIRS = ("__pycache__",)
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

_cache = {}


class SourceError(LookupError):
    """A source cannot be located: the message names the root and the paths."""


def default_root():
    """The src/ directory of the checkout this file lies in."""
    return os.path.join(REPO, "src")


def env_root():
    """$WARMX_SRC when it is set and not empty, else default_root()."""
    return os.environ.get("WARMX_SRC") or default_root()


def _root(root):
    return os.path.abspath(root if root else default_root())


def _walk(root):
    """(base name, absolute path) of every source at depth 0..MAX_DEPTH, in path order."""
    out = []
    for cur, dirs, files in os.walk(root, followlinks=False):
        rel = os.path.relpath(cur, root)
        depth = 0 if rel == os.curdir else rel.count(os.sep) + 1
        dirs[:] = sorted(d for d in dirs
                         if depth < MAX_DEPTH and not d.startswith(".")
                         and d not in SKIP_DIRS
                         and not os.path.islink(os.path.join(cur, d)))
        for name in sorted(files):
            if name.endswith(SUFFIXES) and not name.startswith("."):
                full = os.path.join(cur, name)
                if os.path.isfile(full):
                    out.append((name, full))
    return out


def _unique(pairs, where):
    """{base name: path} of PAIRS, or SourceError naming every path of a repeated name."""
    seen, index = {}, {}
    for name, full in pairs:
        seen.setdefault(name.lower(), []).append(full)
        index[name] = full
    twice = sorted(p for paths in seen.values() if len(paths) > 1 for p in paths)
    if twice:
        raise SourceError("a base name occurs more than once under %s (the build, the "
                          "citations and this locator key a source by its base name): %s"
                          % (where, ", ".join(twice)))
    return index


def present(root=None):
    """True when the root holds sources.  False only for the default root when its
    directory is absent (a copy of skill/ without the sources beside it); an explicit
    root that is absent or holds no source is a SourceError."""
    top = _root(root)
    if not os.path.isdir(top):
        if root:
            raise SourceError("the source root %s is not a directory" % top)
        return False
    index(root)
    return True


def index(root=None, refresh=False):
    """{base name: absolute path} of every source under the root, walked once per
    spelling of the root and kept; a caller that adds, removes or moves a source in a
    running process passes refresh=True."""
    top = _root(root)
    key = top
    if refresh or key not in _cache:
        if not os.path.isdir(top):
            raise SourceError("the source root %s is not a directory" % top)
        found = _unique(_walk(top), top)
        if not any(n.endswith(".f") for n in found):
            raise SourceError("no solver source (*.f) at depth 0 to %d under %s"
                              % (MAX_DEPTH, top))
        _cache[key] = found
    return _cache[key]


def find(name, root=None):
    """The absolute path of the source NAME, or None when the tree holds none."""
    if "/" in name or os.sep in name:
        raise SourceError("%r: a source is named by its base name, without a directory"
                          % name)
    return index(root).get(name)


def path(name, root=None):
    """The absolute path of the source NAME, or SourceError."""
    full = find(name, root)
    if full is None:
        raise SourceError("no solver source %s under %s (renamed, merged or deleted?)"
                          % (name, _root(root)))
    return full


def sources(suffix=".f", root=None):
    """The absolute paths of the sources ending in SUFFIX, sorted by base name."""
    idx = index(root)
    return [idx[n] for n in sorted(idx) if n.endswith(suffix)]


def include_dirs(root=None):
    """The root, then every other directory that holds an include file, sorted."""
    top = _root(root)
    idx = index(root)
    dirs = sorted(set(os.path.dirname(p) for n, p in idx.items() if n.endswith(".h")))
    return [top] + [d for d in dirs if d != top]


def repo_path(name, root=None):
    """The path of NAME relative to the directory above the root, with '/' separators:
    "src/<dir>/<name>" for the checkout's own src/."""
    top = _root(root)
    rel = os.path.relpath(path(name, root), os.path.dirname(top))
    return rel.replace(os.sep, "/")


def index_from_paths(paths, prefix="src/", suffixes=SUFFIXES):
    """{base name: path} from repository paths (the lines of `git ls-tree -r
    --name-only <rev> -- src/`), by the rules of the walk: under PREFIX, at depth 0 to
    MAX_DEPTH, ending in one of SUFFIXES.  A repeated base name is a SourceError."""
    pairs = []
    for p in paths:
        p = p.strip()
        if not p.startswith(prefix) or not p.endswith(tuple(suffixes)):
            continue
        parts = p[len(prefix):].split("/")
        if len(parts) - 1 > MAX_DEPTH or any(d.startswith(".") or d in SKIP_DIRS
                                             for d in parts[:-1]):
            continue
        pairs.append((parts[-1], p))
    return _unique(pairs, prefix)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    usage = "usage: src_tree.py root | path NAME... | list [--suffix .h] | check"
    if not args or args[0] in ("-h", "--help"):
        print(__doc__.strip() if args else usage)
        return 0 if args else 2
    cmd, rest = args[0], args[1:]
    try:
        if cmd == "root" and not rest:
            print(_root(None))
        elif cmd == "path" and rest:
            for name in rest:
                print(path(name))
        elif cmd == "list" and rest in ([], ["--suffix", ".f"], ["--suffix", ".h"]):
            for full in sources(rest[1] if rest else ".f"):
                print(full)
        elif cmd == "check" and not rest:
            idx = index()
            print("%d sources (%d *.f, %d *.h) under %s, base names unique"
                  % (len(idx), sum(n.endswith(".f") for n in idx),
                     sum(n.endswith(".h") for n in idx), _root(None)))
        else:
            sys.stderr.write(usage + "\n")
            return 2
    except SourceError as exc:
        sys.stderr.write("src_tree: %s\n" % exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
