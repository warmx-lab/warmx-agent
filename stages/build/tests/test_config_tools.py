"""Tests for the two python build-configuration tools of config/ that the
Makefile runs: configure (writes the compiler flag files) and syncHeader
(regenerates the common blocks of the header module from the label table).

Both replaced perl programs of the same names, and both are pinned here to
what those programs wrote: the flag files of configure are compared byte
for byte against the recorded gnu, intel and cray outputs (the gnu set is
the production posture every milestone .spec sidecar carries), and
syncHeader is run on a synthetic header/label-table pair whose rebuilt
headers were RECORDED FROM THE PERL ORIGINAL (session record of
2026-09-20; the same harness ran the two programs on eighteen perturbations
of the live src/ pair with byte-identical results).  A third arm runs
syncHeader on a copy of the live globals.f and set_labels.f and
asserts the pair is consistent, which is the state every commit must be in.
The two shell helpers of the build follow: check_linelen.sh on a tree whose
sources lie in directories and on an empty one, and the dirty-tree test of
snapshot_milestone.sh on a planted repository.
"""
import os
import shutil
import stat
import subprocess
import sys

import pytest

import fortran_deps as fd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
CONFIG = os.path.join(REPO, "config")
SRC = os.path.join(REPO, "src")


def run(tool, cwd, path=None, args=(), python=None):
    env = dict(os.environ)
    if path is not None:
        env["PATH"] = path
    r = subprocess.run([python or sys.executable, os.path.join(CONFIG, tool)]
                       + list(args), cwd=cwd, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stdout.decode(), r.stderr.decode()


def other_python():
    """The python3 of the PATH when it is not the one running pytest (the
    site's operating-system 3.6.8 against the venv's 3.11), else None."""
    other = shutil.which("python3")
    if other is None or os.path.realpath(other) == os.path.realpath(sys.executable):
        return None
    return other


# --------------------------------------------------------------------------
# configure

def stub(bindir, name, text):
    """An executable NAME on BINDIR that prints TEXT for --version (nothing
    at all for None, as the Cray ftn wrapper does)."""
    p = os.path.join(bindir, name)
    with open(p, "w") as fh:
        fh.write("#!/bin/sh\n" + ("" if text is None else "echo '%s'\n" % text))
    os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)


def spec(fpp, fc, cc, mpifc, fflags, cflags):
    """The nine-line flag file exactly as the perl configure wrote it (the
    empty fields carry one blank after the equals sign)."""
    return ("FPP     = %s\n" "FC      = %s\n" "CC      = %s\n" "MPIFC   = %s\n"
            "PP      = \n" "FFLAGS  = %s\n" "CFLAGS  = %s\n" "LDFLAGS = \n"
            "LIBMPI  = \n" % (fpp, fc, cc, mpifc, fflags, cflags))


GNU_OPT = spec("gpp", "gfortran", "gcc", "mpif90",
               "-fdefault-real-8 -O1 -finline-small-functions -ffp-contract=off"
               " -fcray-pointer -cpp -fallow-argument-mismatch",
               "-O3")
GNU_DEBUG = spec("gpp", "gfortran", "gcc", "mpif90",
                 "-fdefault-real-8 -g -fcheck=all -fbacktrace"
                 " -ffpe-trap=invalid,zero,overflow -ffp-contract=off"
                 " -fcray-pointer -cpp -D DEBUG -fallow-argument-mismatch", "-g")
INTEL_OPT = spec("fpp", "ifort", "icc", "mpif90",
                 "-r8 -O3 -finline-functions -ip -assume byterecl -cpp", "-O3")
CRAY_OPT = spec("fpp", "ftn", "cc", "ftn", "-sreal64 -O3 -O ipa5 -O vector3 -e Z",
                "-O3")


@pytest.fixture
def toolchain(tmp_path):
    """A PATH holding only the stubs a test installs.  The tool is started by
    its interpreter's path (run()), looks the wrappers up on the PATH and runs
    nothing else, so the interpreter's directory stays off the PATH: a site
    interpreter's directory can hold an MPI wrapper of its own."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    work = tmp_path / "src"
    work.mkdir()
    return bindir, work, str(bindir)


def test_configure_gnu_writes_the_production_posture(toolchain):
    bindir, work, path = toolchain
    stub(bindir, "mpif90", "GNU Fortran (Spack GCC) 13.2.0")
    stub(bindir, "gfortran", "GNU Fortran (Spack GCC) 13.2.0")
    rc, out, err = run("configure", str(work), path)
    assert rc == 0 and out == "" and err == ""
    assert open(work / "compiler.opt").read() == GNU_OPT
    assert open(work / "compiler.debug").read() == GNU_DEBUG
    assert open(work / "compiler.spec").read() == GNU_OPT


def test_configure_gnu_before_10_has_no_argument_mismatch_flag(toolchain):
    bindir, work, path = toolchain
    stub(bindir, "mpif90", "GNU Fortran (GCC) 8.5.0 20210514 (Red Hat 8.5.0-22)")
    stub(bindir, "gfortran", "GNU Fortran (GCC) 8.5.0 20210514 (Red Hat 8.5.0-22)")
    assert run("configure", str(work), path)[0] == 0
    assert "-fallow-argument-mismatch" not in open(work / "compiler.opt").read()
    assert ("FFLAGS  = -fdefault-real-8 -O1 -finline-small-functions"
            " -ffp-contract=off -fcray-pointer -cpp\n") in \
        open(work / "compiler.opt").read()


def test_configure_intel_and_cray(toolchain):
    bindir, work, path = toolchain
    stub(bindir, "mpif90", "ifort (IFORT) 2021.4.0")
    assert run("configure", str(work), path)[0] == 0
    assert open(work / "compiler.opt").read() == INTEL_OPT
    # a Cray environment: ftn is present and prints nothing for --version
    stub(bindir, "ftn", None)
    assert run("configure", str(work), path)[0] == 0
    assert open(work / "compiler.opt").read() == CRAY_OPT


def test_configure_unknown_compiler_says_so_and_assumes_intel(toolchain):
    bindir, work, path = toolchain
    stub(bindir, "mpif90", "Something Else 1.0")
    rc, out, _err = run("configure", str(work), path)
    assert rc == 0
    assert out.startswith("I could not determine which compiler")
    assert open(work / "compiler.opt").read() == INTEL_OPT


def test_configure_without_a_wrapper_fails(toolchain):
    bindir, work, path = toolchain
    rc, _out, err = run("configure", str(work), path)
    assert rc == 1
    assert "working mpi/fortran environment" in err
    assert not os.path.exists(work / "compiler.spec")


def test_configure_refuses_two_gnu_toolchains_or_a_missing_gfortran(toolchain):
    """The gnu flag set is written for the gfortran the Makefile's FC
    compiles with; a wrapper around another major, or no gfortran at all,
    is refused rather than written into an inconsistent spec."""
    bindir, work, path = toolchain
    stub(bindir, "mpif90", "GNU Fortran (Spack GCC) 13.2.0")
    rc, _out, err = run("configure", str(work), path)
    assert rc == 1 and "no gfortran is on the PATH" in err
    stub(bindir, "gfortran", "GNU Fortran (GCC) 8.5.0 20210514 (Red Hat 8.5.0-22)")
    rc, _out, err = run("configure", str(work), path)
    assert rc == 1 and "wraps gfortran 13 but the gfortran on the PATH is version 8" in err
    assert not os.path.exists(work / "compiler.spec")


def test_configure_under_the_path_python3(toolchain):
    other = other_python()
    if other is None:
        pytest.skip("no second python3 on the PATH")
    bindir, work, path = toolchain
    stub(bindir, "mpif90", "GNU Fortran (Spack GCC) 13.2.0")
    stub(bindir, "gfortran", "GNU Fortran (Spack GCC) 13.2.0")
    rc, out, err = run("configure", str(work), path, python=other)
    assert rc == 0 and out == "" and err == ""
    assert open(work / "compiler.opt").read() == GNU_OPT


# --------------------------------------------------------------------------
# syncHeader: the synthetic pair, with the perl-recorded rebuilds.

HEADER = """\
      module globals

c   WARM-X synthetic header for the syncHeader tests
      integer Ls
      parameter( Ls=54 )
      real    pi
      real    z0, dt0, small_r,
     &        tau_s
      integer ijk, pcg_it,
     &        klast
      common/static/ z0, dt0, small_r, tau_s,
     & ijk, pcg_it, klast

      real    time, drag_w(8), kdyn_r
      integer i_step, a_count
      common/dynamic/ time, drag_w(8), kdyn_r,
     & i_step, a_count

      contains
      real function f_damp( z )
      f_damp = z
      end function f_damp
      end module globals
"""

LABELS = """\
      subroutine set_labels( lab, val, i )
      character*(*) lab(*)
      real val(*)
      lab(i)='z0'         ; val(i)=0.0  ; i=i+1
      lab(i)='dt0'        ; val(i)=0.01 ; i=i+1
      lab(i)='small_r'    ; val(i)=1.0  ; i=i+1
      lab(i)='tau_s'      ; val(i)=0.0  ; i=i+1
c-------------------------------Integers below this line----------------
      lab(i)='ijk'        ; val(i)=0    ; i=i+1
      lab(i)='pcg_it'     ; val(i)=1    ; i=i+1
      lab(i)='klast'      ; val(i)=2    ; i=i+1
c   *** Dynamic parameters for the header file
      lab(i)='time'       ; val(i)=0.0  ; i=i+1
      lab(i)='drag_w1'    ; val(i)=0.0  ; i=i+1
      lab(i)='drag_w2'    ; val(i)=0.0  ; i=i+1
      lab(i)='drag_w3'    ; val(i)=0.0  ; i=i+1
      lab(i)='drag_w4'    ; val(i)=0.0  ; i=i+1
      lab(i)='drag_w5'    ; val(i)=0.0  ; i=i+1
      lab(i)='drag_w6'    ; val(i)=0.0  ; i=i+1
      lab(i)='drag_w7'    ; val(i)=0.0  ; i=i+1
      lab(i)='drag_w8'    ; val(i)=0.0  ; i=i+1
      lab(i)='kdyn_r'     ; val(i)=0.0  ; i=i+1
c-------------------------------Integers below this line----------------
      lab(i)='i_step'     ; val(i)=0    ; i=i+1
      lab(i)='a_count'    ; val(i)=0    ; i=i+1
      end
"""

# The static block of the header as the perl original rewrote it (lines
# 7-12 of HEADER) for three label-table edits; every other line is copied.
REBUILT_ADD_IZ = """\
      real    iz_new, z0, dt0, small_r, tau_s
      integer ijk, pcg_it, klast
      common/static/ z0, dt0, small_r, tau_s, iz_new,
     & ijk, pcg_it, klast
"""
REBUILT_REMOVE_TAU_S = """\
      real    z0, dt0, small_r
      integer ijk, pcg_it, klast
      common/static/ z0, dt0, small_r,
     & ijk, pcg_it, klast
"""
REBUILT_ADD_RUN = """\
      real    z0, dt0, small_r, tau_s
      integer ijk, pcg_it, klast
      common/static/ z0, dt0, small_r, tau_s,
     & ijk, pcg_it, klast, nz_arr(3)
"""
# eight labels whose names are implicitly integer: the real statement and
# the common block both continue with `     &` before column 72, the
# additions at the front of the statement in reverse table order (each is
# inserted at the front) and in table order in the common block
WRAP_NAMES = ["iz_alpha_long", "iz_beta_long", "iz_gamma_long", "iz_delta_long",
              "iz_epsilon_long", "iz_zeta_long", "iz_eta_long", "iz_theta_long"]
REBUILT_WRAP = """\
      real    iz_theta_long, iz_eta_long, iz_zeta_long, iz_epsilon_long,
     &        iz_delta_long, iz_gamma_long, iz_beta_long, iz_alpha_long,
     &        z0, dt0, small_r, tau_s
      integer ijk, pcg_it, klast
      common/static/ z0, dt0, small_r, tau_s, iz_alpha_long,
     & iz_beta_long, iz_gamma_long, iz_delta_long, iz_epsilon_long,
     & iz_zeta_long, iz_eta_long, iz_theta_long,
     & ijk, pcg_it, klast
"""


def rebuilt(block):
    lines = HEADER.split("\n")
    return "\n".join(lines[:6] + block.rstrip("\n").split("\n") + lines[12:])


def label(name, value="0.0"):
    return "      lab(i)='%s'%s; val(i)=%-5s; i=i+1\n" % (name, " " * (11 - len(name)), value)


def write_pair(work, header=HEADER, labels=LABELS):
    with open(os.path.join(str(work), "globals.f"), "w") as fh:
        fh.write(header)
    with open(os.path.join(str(work), "set_labels.f"), "w") as fh:
        fh.write(labels)


def test_syncheader_leaves_a_consistent_pair_alone(tmp_path):
    write_pair(tmp_path)
    before = os.stat(tmp_path / "globals.f").st_mtime_ns
    rc, out, err = run("syncHeader", str(tmp_path))
    assert rc == 0 and err == ""
    assert out == ("Checking to see if the header file globals.f is consistent"
                   " with set_labels.f\n\nNo inconsistencies found; globals.f"
                   " has not been changed\n\n")
    assert open(tmp_path / "globals.f").read() == HEADER
    assert os.stat(tmp_path / "globals.f").st_mtime_ns == before
    assert sorted(os.listdir(str(tmp_path))) == ["globals.f", "set_labels.f"]
    # --check is silent on a consistent pair
    rc, out, err = run("syncHeader", str(tmp_path), args=["--check"])
    assert (rc, out, err) == (0, "", "")


@pytest.mark.parametrize("edit, expected", [
    # a real label whose name is implicitly integer joins the real
    # statement (at its front) and the common block (in table order)
    (lambda t: t.replace(label("tau_s"), label("tau_s") + label("iz_new")),
     REBUILT_ADD_IZ),
    # a label that leaves the table leaves the common block and the type
    # statement that declared it
    (lambda t: t.replace(label("tau_s"), ""), REBUILT_REMOVE_TAU_S),
    # a run of numbered labels is one array entry
    (lambda t: t.replace(label("klast", "2"),
                         label("klast", "2") + label("nz_arr1", "0")
                         + label("nz_arr2", "0") + label("nz_arr3", "0")),
     REBUILT_ADD_RUN),
    (lambda t: t.replace(label("tau_s"),
                         label("tau_s") + "".join(label(n) for n in WRAP_NAMES)),
     REBUILT_WRAP),
])
def test_syncheader_rebuilds_as_the_perl_original_did(tmp_path, edit, expected):
    write_pair(tmp_path, labels=edit(LABELS))
    # --check refuses without writing, naming the repair
    rc, out, err = run("syncHeader", str(tmp_path), args=["--check"])
    assert rc == 1 and err == ""
    assert out.startswith("globals.f is out of step with set_labels.f: run ./syncHeader")
    assert open(tmp_path / "globals.f").read() == HEADER
    rc, out, err = run("syncHeader", str(tmp_path))
    assert rc == 0 and err == ""
    assert out.endswith("Inconsistencies found; rebuilding globals.f\n\n")
    assert open(tmp_path / "globals.f").read() == rebuilt(expected)
    assert sorted(os.listdir(str(tmp_path))) == ["globals.f", "set_labels.f"]
    # a second run finds the rebuilt pair consistent, and so does --check
    rc, out, _err = run("syncHeader", str(tmp_path))
    assert rc == 0 and "No inconsistencies found" in out
    assert run("syncHeader", str(tmp_path), args=["--check"])[0] == 0
    # the operating-system python of the compute nodes writes the same file
    other = other_python()
    if other is not None:
        write_pair(tmp_path, labels=edit(LABELS))
        rc, _out, err = run("syncHeader", str(tmp_path), python=other)
        assert rc == 0 and err == ""
        assert open(tmp_path / "globals.f").read() == rebuilt(expected)


# The static block after a label table whose integer array of an implicitly
# real name (fcount1..fcount3 after klast) has left it, and after a type
# statement that names a name no label carries: the perl original kept the
# bare name in the integer statement in both cases (it matched the leaving
# entry fcount(3) as a pattern), so these are this transcription's rule.
REBUILT_CONSISTENT = """\
      real    z0, dt0, small_r, tau_s
      integer ijk, pcg_it, klast
      common/static/ z0, dt0, small_r, tau_s,
     & ijk, pcg_it, klast
"""
REBUILT_FCOUNT = """\
      real    z0, dt0, small_r, tau_s
      integer fcount, ijk, pcg_it, klast
      common/static/ z0, dt0, small_r, tau_s,
     & ijk, pcg_it, klast, fcount(%d)
"""


def fcount_labels(n):
    return LABELS.replace(label("klast", "2"), label("klast", "2") + "".join(
        label("fcount%d" % k, "0") for k in range(1, n + 1)))


def test_syncheader_drops_the_declaration_of_an_array_that_left(tmp_path):
    """An integer array whose name is implicitly real enters the integer
    statement by its bare name; when its labels leave the table the name
    leaves the statement too, and a label of another dimension keeps it."""
    write_pair(tmp_path, labels=fcount_labels(3))
    assert run("syncHeader", str(tmp_path))[0] == 0
    assert open(tmp_path / "globals.f").read() == rebuilt(REBUILT_FCOUNT % 3)
    write_pair(tmp_path, header=rebuilt(REBUILT_FCOUNT % 3), labels=fcount_labels(2))
    assert run("syncHeader", str(tmp_path))[0] == 0
    assert open(tmp_path / "globals.f").read() == rebuilt(REBUILT_FCOUNT % 2)
    write_pair(tmp_path, header=rebuilt(REBUILT_FCOUNT % 2))
    rc, out, err = run("syncHeader", str(tmp_path), args=["--check"])
    assert rc == 1 and err == "" and out.startswith("globals.f is out of step")
    rc, out, err = run("syncHeader", str(tmp_path))
    assert rc == 0 and err == "" and "rebuilding globals.f" in out
    assert open(tmp_path / "globals.f").read() == rebuilt(REBUILT_CONSISTENT)
    assert run("syncHeader", str(tmp_path), args=["--check"])[0] == 0


def test_syncheader_refuses_a_type_name_no_label_carries(tmp_path):
    """Common blocks equal to the table do not make a header consistent
    while a type statement before them names a name no label carries."""
    stale = HEADER.replace("      integer ijk, pcg_it,\n",
                           "      integer fstale, ijk, pcg_it,\n")
    assert stale != HEADER
    write_pair(tmp_path, header=stale)
    rc, out, err = run("syncHeader", str(tmp_path), args=["--check"])
    assert rc == 1 and err == "" and out.startswith("globals.f is out of step")
    assert open(tmp_path / "globals.f").read() == stale
    rc, out, err = run("syncHeader", str(tmp_path))
    assert rc == 0 and err == "" and "rebuilding globals.f" in out
    assert open(tmp_path / "globals.f").read() == rebuilt(REBUILT_CONSISTENT)


def test_syncheader_one_line_rule_survives_a_control_byte(tmp_path):
    """A form feed in a comment (a byte str.splitlines would treat as a
    line break) leaves the numbering, and therefore the rebuilt header,
    exactly as without it."""
    header = HEADER.replace("c   WARM-X synthetic header",
                            "c   WARM-X synthetic \x0c header")
    write_pair(tmp_path, header=header,
               labels=LABELS.replace(label("tau_s"), ""))
    rc, _out, err = run("syncHeader", str(tmp_path))
    assert rc == 0 and err == ""
    assert open(tmp_path / "globals.f", encoding="latin-1").read() == \
        rebuilt(REBUILT_REMOVE_TAU_S).replace("c   WARM-X synthetic header",
                                              "c   WARM-X synthetic \x0c header")


def test_syncheader_refuses_a_label_line_without_a_quoted_name(tmp_path):
    write_pair(tmp_path, labels=LABELS.replace(
        label("tau_s"), "c     lab(i) = see the manual\n" + label("tau_s")))
    rc, _out, err = run("syncHeader", str(tmp_path))
    assert rc == 1
    assert err.startswith("syncHeader: set_labels.f line 7: lab(i)= with no quoted name")
    assert open(tmp_path / "globals.f").read() == HEADER


def test_syncheader_refuses_two_headers(tmp_path):
    write_pair(tmp_path)
    shutil.copy(str(tmp_path / "globals.f"), str(tmp_path / "copy_of_globals.f"))
    rc, _out, err = run("syncHeader", str(tmp_path))
    assert rc != 0
    assert "expected exactly one source file" in err
    assert "copy_of_globals.f" in err and "globals.f" in err


def test_syncheader_on_the_live_pair(tmp_path):
    """The committed globals.f and set_labels.f are consistent, and the
    tool reads the real header's shape (many type statements before each
    common block, arrays such as slc_field(32), the two markers)."""
    live = dict((n, os.path.join(SRC, p))
                for n, p in fd.source_paths(SRC).items())
    shutil.copy(live["globals.f"], str(tmp_path / "globals.f"))
    shutil.copy(live["set_labels.f"], str(tmp_path / "set_labels.f"))
    rc, out, err = run("syncHeader", str(tmp_path))
    assert rc == 0 and err == "", err
    assert "No inconsistencies found; globals.f has not been changed" in out
    assert open(tmp_path / "globals.f").read() == open(live["globals.f"]).read()


def test_syncheader_finds_the_pair_below_the_top(tmp_path):
    """In a tree whose sources lie in directories, the header and the table
    are found where they lie, the header is rewritten in place, and the
    messages name the path found; a source beside them is not mistaken."""
    core = tmp_path / "core"
    core.mkdir()
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "other.f").write_text("      subroutine other\n      end\n")
    write_pair(core, labels=LABELS.replace(label("tau_s"), label("tau_s") + label("iz_new")))
    rc, out, err = run("syncHeader", str(tmp_path), args=["--check"])
    assert rc == 1 and err == ""
    assert out.startswith("core/globals.f is out of step with set_labels.f")
    rc, out, err = run("syncHeader", str(tmp_path))
    assert rc == 0 and err == ""
    assert out.startswith("Checking to see if the header file core/globals.f")
    assert out.endswith("Inconsistencies found; rebuilding core/globals.f\n\n")
    assert open(core / "globals.f").read() == rebuilt(REBUILT_ADD_IZ)
    assert sorted(os.listdir(str(tmp_path))) == ["a", "core"]
    assert sorted(os.listdir(str(core))) == ["globals.f", "set_labels.f"]


def test_syncheader_refuses_two_label_tables(tmp_path):
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
    write_pair(tmp_path / "a")
    shutil.copy(str(tmp_path / "a" / "set_labels.f"), str(tmp_path / "b" / "set_labels.f"))
    rc, _out, err = run("syncHeader", str(tmp_path))
    assert rc != 0
    assert "expected exactly one set_labels.f" in err
    assert "a/set_labels.f" in err and "b/set_labels.f" in err


# --------------------------------------------------------------------------
# check_linelen.sh and snapshot_milestone.sh

def sh(tool, cwd, args=(), env=None):
    r = subprocess.run(["bash", os.path.join(CONFIG, tool)] + list(args), cwd=str(cwd),
                       env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stdout.decode(), r.stderr.decode()


LONG = "      x = 1.0 + 2.0 + 3.0 + 4.0 + 5.0 + 6.0 + 7.0 + 8.0 + 9.0 + 10.0 + 11.0\n"


def test_linelen_scans_the_source_directories(tmp_path):
    for d, name in (("", "top.f"), ("a", "x.h"), ("a/b", "y.f")):
        os.makedirs(str(tmp_path / d), exist_ok=True)
        (tmp_path / d / name).write_text("      subroutine s\n      end\n")
    (tmp_path / "a" / "b" / "c").mkdir()
    (tmp_path / "a" / "b" / "c" / "deep.f").write_text(LONG)      # out of reach
    rc, out, _err = sh("check_linelen.sh", tmp_path)
    assert rc == 0, out
    assert "3 files scanned" in out
    (tmp_path / "a" / "b" / "y.f").write_text("      subroutine s\n" + LONG + "      end\n")
    rc, out, _err = sh("check_linelen.sh", tmp_path)
    assert rc == 1
    # The location is split so that the citation sweep does not read it as a range.
    assert "a/b/y.f" ":2: code content truncated at column 72: [1.0]" in out


def test_linelen_refuses_an_empty_set(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "notes.txt").write_text("x\n")
    rc, out, _err = sh("check_linelen.sh", tmp_path)
    assert rc == 1
    assert "found no *.f or *.h" in out


def test_snapshot_counts_an_untracked_source_in_a_directory_as_dirty(tmp_path):
    """A planted repository with the real .gitignore: a clean tree takes its
    snapshot, and an untracked source in a new source directory makes the
    tree dirty (git's default status form would show only the directory)."""
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    repo = tmp_path / "repo"
    src = repo / "src"
    (src / "a").mkdir(parents=True)
    shutil.copy(os.path.join(REPO, ".gitignore"), str(repo / ".gitignore"))
    shutil.copy(os.path.join(CONFIG, "snapshot_milestone.sh"),
                str(src / "snapshot_milestone.sh"))
    (src / "a" / "x.f").write_text("      end\n")
    (src / "compiler.spec").write_text("FFLAGS  = -O1\n")
    (src / "prog").write_text("#!/bin/sh\n")
    os.chmod(str(src / "prog"), 0o755)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org",
           "-c", "commit.gpgsign=false"]
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", HOME=str(tmp_path))
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
        r = subprocess.run(git + args, cwd=str(repo), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert r.returncode == 0, r.stderr.decode()
    rc, out, err = sh("snapshot_milestone.sh", src, ["prog"], env=env)
    assert rc == 0, out + err
    sha = subprocess.run(git + ["rev-parse", "--short", "HEAD"], cwd=str(repo), env=env,
                         stdout=subprocess.PIPE).stdout.decode().strip()
    assert (src / ("prog." + sha)).exists()
    for p in ("prog.%s" % sha, "prog.%s.spec" % sha, "prog.%s.prov" % sha):
        os.remove(str(src / p))
    (src / "new").mkdir()
    (src / "new" / "n.f").write_text("      end\n")
    rc, out, err = sh("snapshot_milestone.sh", src, ["prog"], env=env)
    assert rc == 1
    assert "the tree is dirty" in err
    assert not (src / ("prog." + sha)).exists()
