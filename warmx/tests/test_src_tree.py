"""The source locator: one map from a base name to its file, loud on every failure.

Recurring task: guards skill/warmx/scripts/src_tree.py, through which the tools and tests
outside the build find a solver source, whenever the walk, the depth, the error cases or
the layout of src/ changes.  Each case plants its own tree; the last cases read the
checkout's src/ against git, where a checkout is present.
"""
import os
import subprocess
import sys

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import src_tree as ST  # noqa: E402

SYSTEM_PYTHON = "/usr/bin/python3"


def plant(root, *rels):
    for rel in rels:
        full = os.path.join(str(root), rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write("c     %s\n" % rel)
    return str(root)


def test_a_flat_tree_and_a_nested_tree_give_the_same_names(tmp_path):
    flat = plant(tmp_path / "flat", "a.f", "b.f", "h.h")
    nest = plant(tmp_path / "nest", "one/a.f", "two/deep/b.f", "one/h.h")
    assert sorted(ST.index(flat)) == sorted(ST.index(nest)) == ["a.f", "b.f", "h.h"]
    assert ST.path("b.f", nest) == os.path.join(nest, "two", "deep", "b.f")
    assert ST.path("a.f", flat) == os.path.join(flat, "a.f")


def test_the_walk_stops_at_depth_two_and_skips_hidden_cache_and_linked_directories(tmp_path):
    root = plant(tmp_path / "s", "d/a.f", "d/e/b.f", "d/e/f/too_deep.f", ".hid/h.f",
                 "d/__pycache__/c.f", "d/.x.f", "d/notes.txt", "elsewhere/keep.txt")
    plant(tmp_path / "outside", "linked.f")
    os.symlink(str(tmp_path / "outside"), os.path.join(root, "lnk"))
    assert sorted(ST.index(root)) == ["a.f", "b.f"]
    assert ST.find("too_deep.f", root) is None
    assert ST.find("linked.f", root) is None


def test_a_base_name_found_twice_is_an_error_that_names_both_paths(tmp_path):
    root = plant(tmp_path / "s", "one/a.f", "two/a.f", "one/b.f")
    with pytest.raises(ST.SourceError) as err:
        ST.index(root)
    assert os.path.join("one", "a.f") in str(err.value)
    assert os.path.join("two", "a.f") in str(err.value)
    assert "b.f" not in str(err.value)


def test_base_names_that_differ_only_in_case_count_as_one(tmp_path):
    root = plant(tmp_path / "s", "one/hydrostat_T.f", "two/hydrostat_t.f")
    with pytest.raises(ST.SourceError):
        ST.index(root)


def test_a_source_at_the_top_beside_the_directories_repeats_its_name(tmp_path):
    root = plant(tmp_path / "s", "one/a.f", "a.f")
    with pytest.raises(ST.SourceError):
        ST.index(root)


def test_a_root_without_sources_and_an_absent_root_are_errors(tmp_path):
    empty = plant(tmp_path / "e", "d/readme.txt", "d/only.h")
    with pytest.raises(ST.SourceError):
        ST.index(empty)
    with pytest.raises(ST.SourceError):
        ST.index(str(tmp_path / "absent"))
    with pytest.raises(ST.SourceError):
        ST.present(str(tmp_path / "absent"))


def test_find_reports_absence_and_path_refuses_it(tmp_path):
    root = plant(tmp_path / "s", "d/a.f")
    assert ST.find("zz.f", root) is None
    with pytest.raises(ST.SourceError) as err:
        ST.path("zz.f", root)
    assert "zz.f" in str(err.value) and root in str(err.value)
    with pytest.raises(ST.SourceError):
        ST.find("d/a.f", root)


def test_sources_are_sorted_by_base_name_across_directories(tmp_path):
    root = plant(tmp_path / "s", "z/a.f", "a/c.f", "m/b.f", "m/h.h")
    assert [os.path.basename(p) for p in ST.sources(root=root)] == ["a.f", "b.f", "c.f"]
    assert [os.path.basename(p) for p in ST.sources(".h", root)] == ["h.h"]


def test_include_dirs_lead_with_the_root_then_the_header_directories(tmp_path):
    root = plant(tmp_path / "s", "g/x.f", "g/g.h", "d/y.f", "d/i.h", "n/z.f")
    assert ST.include_dirs(root) == [root, os.path.join(root, "d"), os.path.join(root, "g")]


def test_repo_path_is_relative_to_the_directory_above_the_root(tmp_path):
    root = plant(tmp_path / "src", "neutral/dynamics/a.f")
    assert ST.repo_path("a.f", root) == "src/neutral/dynamics/a.f"


def test_the_index_is_cached_until_a_refresh(tmp_path):
    root = plant(tmp_path / "s", "d/a.f")
    assert sorted(ST.index(root)) == ["a.f"]
    plant(root, "d/b.f")
    assert sorted(ST.index(root)) == ["a.f"]
    assert sorted(ST.index(root, refresh=True)) == ["a.f", "b.f"]


def test_a_root_reached_through_a_link_gives_paths_in_the_spelling_asked(tmp_path):
    real = plant(tmp_path / "real" / "src", "neutral/a.f", "grid/g.h")
    os.symlink(str(tmp_path / "real"), str(tmp_path / "alias"))
    alias = os.path.join(str(tmp_path / "alias"), "src")
    assert ST.repo_path("a.f", real) == "src/neutral/a.f"
    assert ST.repo_path("a.f", alias) == "src/neutral/a.f"
    assert ST.path("a.f", alias) == os.path.join(alias, "neutral", "a.f")
    assert ST.include_dirs(alias) == [alias, os.path.join(alias, "grid")]


def test_index_from_paths_reads_flat_and_nested_revisions_alike():
    flat = ["src/a.f", "src/h.h", "src/Makefile", "src/FILES.md", "config/x.f"]
    nest = ["src/one/a.f", "src/two/deep/h.h", "src/two/deep/er/no.f", "src/Makefile",
            "src/.hid/x.f"]
    assert ST.index_from_paths(flat) == {"a.f": "src/a.f", "h.h": "src/h.h"}
    assert ST.index_from_paths(nest) == {"a.f": "src/one/a.f", "h.h": "src/two/deep/h.h"}
    with pytest.raises(ST.SourceError):
        ST.index_from_paths(["src/one/a.f", "src/two/a.f"])


def test_the_command_line_form_exits_1_with_the_message(tmp_path):
    for python in [sys.executable] + ([SYSTEM_PYTHON] if os.path.exists(SYSTEM_PYTHON) else []):
        run = subprocess.run([python, os.path.join(SCRIPTS, "src_tree.py"), "path",
                              "no_such_source.f"], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, universal_newlines=True)
        if ST.present():
            assert run.returncode == 1 and "no_such_source.f" in run.stderr
        bad = subprocess.run([python, os.path.join(SCRIPTS, "src_tree.py"), "frob"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             universal_newlines=True)
        assert bad.returncode == 2


def test_env_root_reads_the_override(monkeypatch, tmp_path):
    monkeypatch.delenv("WARMX_SRC", raising=False)
    assert ST.env_root() == ST.default_root()
    monkeypatch.setenv("WARMX_SRC", str(tmp_path))
    assert ST.env_root() == str(tmp_path)
    monkeypatch.setenv("WARMX_SRC", "")
    assert ST.env_root() == ST.default_root()


def tracked_sources():
    if not os.path.isdir(os.path.join(ST.REPO, ".git")) and not os.path.isfile(
            os.path.join(ST.REPO, ".git")):
        return None
    run = subprocess.run(["git", "-C", ST.REPO, "ls-files", "src"], stdout=subprocess.PIPE,
                         universal_newlines=True)
    if run.returncode != 0:
        return None
    return [p for p in run.stdout.split("\n") if p.endswith(ST.SUFFIXES)]


def test_the_checkout_every_tracked_source_is_found_at_its_tracked_path():
    tracked = tracked_sources()
    if not ST.present() or not tracked:
        pytest.skip("a copy of skill/ without the sources of a checkout beside it")
    idx = ST.index(refresh=True)
    for rel in tracked:
        name = os.path.basename(rel)
        assert idx.get(name) == os.path.join(ST.REPO, *rel.split("/")), rel
        assert ST.repo_path(name) == rel
    assert ST.index_from_paths(tracked) == {os.path.basename(p): p for p in tracked}
    assert len(tracked) == len(set(os.path.basename(p).lower() for p in tracked))
