"""preflight.sh, and the batch scripts gen_batch.sh writes, refuse a launcher of
another MPI than the one ./warmx links (one check, scripts/mpi_check.sh).

The check compares the libmpi that `ldd ./warmx` resolves with the `mpirun` that
PATH resolves (its install tree, a libmpi entry with the linked library's bytes
under any name, its --version banner).  Each test builds fake MPI install trees under tmp_path and puts stub
`ldd` and `mpirun` programs first on PATH; the stub launcher writes its words to a
file when it is asked to launch, so a refused launch leaves no such file.  The
spec gate is satisfied by a stub `spec_gate.sh` under a SKILL_DIR of the test's
own; no solver and no MPI runs.  The batch route runs the check line a generated
moab script carries, as the job runs it, from the run directory.

Run from the repository root:
    python3 -m pytest skill/stages/run/tests/test_preflight_mpi.py -x -q
"""
import json
import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PREFLIGHT = os.path.normpath(os.path.join(HERE, "..", "scripts", "preflight.sh"))
GEN_BATCH = os.path.normpath(os.path.join(HERE, "..", "scripts", "gen_batch.sh"))

pytestmark = pytest.mark.skipif(shutil.which("bash") is None,
                                reason="bash is not available")

OMPI_BANNER = "mpirun (Open MPI) 5.0.2"
HYDRA_BANNER = "HYDRA build details:\n    Version: 4.1.1"


def _exe(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)


def _launcher(path, banner, log):
    """A stub mpirun: prints its banner for --version, else records the launch."""
    _exe(path, "#!/bin/bash\n"
               'if [ "$1" = --version ]; then printf "%%s\\n" "%s"; exit 0; fi\n'
               'echo "$@" > "%s"\n' % (banner.replace("\n", "\\n"), log))


def _mpi_tree(root, libname, banner, log, libdir="lib", libbytes=b"lib"):
    """An install tree with bin/mpirun and <libdir>/<libname>."""
    os.makedirs(os.path.join(root, libdir), exist_ok=True)
    with open(os.path.join(root, libdir, libname), "wb") as f:
        f.write(libbytes)
    _launcher(os.path.join(root, "bin", "mpirun"), banner, log)
    return os.path.join(root, libdir, libname)


@pytest.fixture()
def site(tmp_path):
    """A run directory, a SKILL_DIR whose spec gate passes, and two MPI trees."""
    run = tmp_path / "run"
    run.mkdir()
    (run / "warmx").write_text("")
    _exe(str(tmp_path / "skill" / "stages" / "run" / "scripts" / "spec_gate.sh"),
         "#!/bin/bash\nexit 0\n")
    log = str(tmp_path / "launched")
    ompi = str(tmp_path / "ompi")
    # The linked tree holds the versioned library and its soname symlink, as an
    # installation does; ldd names the soname, which resolves to the versioned file.
    real = _mpi_tree(ompi, "libmpi.so.40.40.2", OMPI_BANNER, log, libdir="lib64")
    ompi_lib = os.path.join(ompi, "lib64", "libmpi.so.40")
    os.symlink(os.path.basename(real), ompi_lib)
    mpich = str(tmp_path / "mpich")
    _mpi_tree(mpich, "libmpi.so.12", HYDRA_BANNER, log, libbytes=b"mpich lib")
    return {"tmp": tmp_path, "run": run, "log": log, "ompi": ompi,
            "ompi_lib": ompi_lib, "mpich": mpich}


def _ldd(site, lines):
    _exe(str(site["tmp"] / "stubs" / "ldd"),
         "#!/bin/bash\ncat <<'EOF'\n%s\nEOF\n" % "\n".join(lines))


def _ompi_ldd(site):
    _ldd(site, ["\tlibmpi.so.40 => %s (0x00007f0000000000)" % site["ompi_lib"],
                "\tlibopen-pal.so.80 => %s/lib64/libopen-pal.so.80 (0x0)" % site["ompi"],
                "\tlibc.so.6 => /lib64/libc.so.6 (0x0)"])


def _preflight(site, launcher_bin):
    path = os.pathsep.join([str(site["tmp"] / "stubs"), launcher_bin,
                            os.environ.get("PATH", "")])
    env = dict(os.environ, PATH=path, SKILL_DIR=str(site["tmp"] / "skill"))
    return subprocess.run(["bash", PREFLIGHT, "-np", "4"], cwd=str(site["run"]),
                          env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, universal_newlines=True,
                          timeout=120)


def _launched(site):
    if not os.path.exists(site["log"]):
        return None
    with open(site["log"]) as f:
        return f.read().strip()


def test_launcher_of_the_linked_tree_launches_through_a_symlink(site):
    _ompi_ldd(site)
    link_bin = site["tmp"] / "view" / "bin"
    link_bin.mkdir(parents=True)
    os.symlink(os.path.join(site["ompi"], "bin", "mpirun"), str(link_bin / "mpirun"))
    p = _preflight(site, str(link_bin))
    assert p.returncode == 0, p.stdout
    assert _launched(site) == "-np 4 ./warmx"


def test_launcher_of_another_installation_is_refused_before_it_runs(site):
    _ompi_ldd(site)
    p = _preflight(site, os.path.join(site["mpich"], "bin"))
    assert p.returncode != 0
    assert "does not belong to the MPI ./warmx is linked against" in p.stdout
    assert "another MPI installation" in p.stdout
    assert site["mpich"] in p.stdout and site["ompi"] in p.stdout
    assert _launched(site) is None


def test_another_build_of_the_same_implementation_is_refused_by_its_tree(site):
    # The banner names Open MPI, as the library's does: only the tree check refuses.
    _ompi_ldd(site)
    other = str(site["tmp"] / "ompi_other")
    _mpi_tree(other, "libmpi.so.40", OMPI_BANNER, site["log"], libbytes=b"other build")
    p = _preflight(site, os.path.join(other, "bin"))
    assert p.returncode != 0
    assert "another MPI installation" in p.stdout
    assert other in p.stdout and site["ompi"] in p.stdout
    assert _launched(site) is None


def test_wrapper_whose_banner_names_another_implementation_is_refused(site):
    _ompi_ldd(site)
    _launcher(str(site["tmp"] / "wrap" / "bin" / "mpirun"), HYDRA_BANNER, site["log"])
    p = _preflight(site, str(site["tmp"] / "wrap" / "bin"))
    assert p.returncode != 0
    assert "MPICH (Hydra)" in p.stdout and "Open MPI" in p.stdout
    assert _launched(site) is None


def test_wrapper_of_the_same_implementation_launches(site):
    _ompi_ldd(site)
    _launcher(str(site["tmp"] / "wrap" / "bin" / "mpirun"), OMPI_BANNER, site["log"])
    p = _preflight(site, str(site["tmp"] / "wrap" / "bin"))
    assert p.returncode == 0, p.stdout
    assert _launched(site) == "-np 4 ./warmx"


def test_copy_of_the_same_build_under_its_soname_launches(site):
    _ompi_ldd(site)
    copy = str(site["tmp"] / "copyview")
    _mpi_tree(copy, "libmpi.so.40", OMPI_BANNER, site["log"], libdir="lib")
    p = _preflight(site, os.path.join(copy, "bin"))
    assert p.returncode == 0, p.stdout
    assert _launched(site) == "-np 4 ./warmx"


def test_wrapper_tree_whose_lib_links_the_linked_library_launches(site):
    _ompi_ldd(site)
    wrap = site["tmp"] / "wrapview"
    _launcher(str(wrap / "bin" / "mpirun"), OMPI_BANNER, site["log"])
    (wrap / "lib").mkdir()
    os.symlink(site["ompi_lib"], str(wrap / "lib" / "libmpi.so.40"))
    p = _preflight(site, str(wrap / "bin"))
    assert p.returncode == 0, p.stdout
    assert _launched(site) == "-np 4 ./warmx"


def test_program_without_dynamic_libmpi_skips_the_check(site):
    _ldd(site, ["\tlibc.so.6 => /lib64/libc.so.6 (0x0)"])
    p = _preflight(site, os.path.join(site["mpich"], "bin"))
    assert p.returncode == 0, p.stdout
    assert _launched(site) == "-np 4 ./warmx"


# --------------------------------------------------------------------------
# the batch route: the check line of a generated script, run as the job runs it
# --------------------------------------------------------------------------
def _batch_check_line(site, launcher=None):
    """The MPI check line gen_batch.sh writes into a moab single script."""
    m = {"schema_version": 1, "scheduler": "moab", "account": None,
         "partition": "q", "run_dir": str(site["run"]),
         "inputs": {"warmx_inp": "warmx.inp"}, "outputs": {"stdout": "run.log"},
         "resources": {"nodes": 1, "ntasks_per_node": 4, "ranks": None,
                       "per_segment_walltime": "01:00:00"},
         "chain": {"segment_index": 1, "max_segments": 1}}
    if launcher:
        m["resources"]["launcher"] = launcher
    mani = site["run"] / "run.manifest.json"
    mani.write_text(json.dumps(m))
    p = subprocess.run(["bash", GEN_BATCH, str(mani), "single", "-o", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=120)
    assert p.returncode == 0, p.stdout
    lines = [l for l in p.stdout.splitlines()
             if l.startswith("bash ") and "/mpi_check.sh" in l]
    assert len(lines) == 1, p.stdout
    return lines[0]


def _job(site, line, launcher_bin, **env):
    path = os.pathsep.join([str(site["tmp"] / "stubs"), launcher_bin,
                            os.environ.get("PATH", "")])
    e = dict(os.environ, PATH=path, **env)
    return subprocess.run(["bash", "-c", line], cwd=str(site["run"]), env=e,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True, timeout=120)


def test_batch_check_refuses_another_mpi_and_passes_the_linked_one(site):
    _ompi_ldd(site)
    line = _batch_check_line(site)
    p = _job(site, line, os.path.join(site["mpich"], "bin"))
    assert p.returncode == 1, p.stdout
    assert ("mpi_check: ERROR - the mpirun on PATH does not belong to the MPI "
            "./warmx is linked against") in p.stdout
    assert site["mpich"] in p.stdout and site["ompi"] in p.stdout
    p = _job(site, line, os.path.join(site["ompi"], "bin"))
    assert p.returncode == 0, p.stdout
    assert _launched(site) is None   # the check never launches


def test_batch_check_reads_the_launcher_the_launch_line_names(site):
    """A launcher given by path is the one checked, whatever mpirun PATH names."""
    _ompi_ldd(site)
    line = _batch_check_line(site, "$OMPI/bin/mpirun")
    p = _job(site, line, os.path.join(site["ompi"], "bin"), OMPI=site["mpich"])
    assert p.returncode == 1, p.stdout
    assert "the launcher %s/bin/mpirun does not belong" % site["mpich"] in p.stdout
    p = _job(site, line, os.path.join(site["mpich"], "bin"), OMPI=site["ompi"])
    assert p.returncode == 0, p.stdout
