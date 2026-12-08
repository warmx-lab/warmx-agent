"""The header rule of the separate root history streams (issue #887).

Recurring task served: any edit of history_io.f hist_open() or
hist_header(), the opener and header writer of amr_track.out and
ipot_resid.out.  The rule: a fresh leg writes the header; a restart leg
writes a new header exactly when the file's last header (its last run of
consecutive '#' rows) differs from the leg's, so a restart chain whose
column set changes (a two-way leg after a one-way one arms the dw_rgx
column of amr_track.out) holds one header per segment, while a chain of one
column set is byte-identical to the straight run.

The module is compiled from the live source with gfortran against a stub
`globals` module (the three words it reads) and a stub grab_input, and a
small driver plays each leg as one process: it opens the stream through
hist_open, writes the header through hist_header and appends rows of as many
integer tokens as the header names.  Compiling and running take about two
seconds, so it runs on the login node after the site module load (the
compute nodes carry no gfortran); it skips where neither $FC nor gfortran is
found.
"""
import os
import shutil
import subprocess

import pytest

import fortran_deps as fd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
SRC = os.path.join(REPO, "src")

GLOBALS_STUB = """\
module globals
  implicit none
  logical :: l_root = .true.
  integer :: i_restart = 0
  character(6) :: restart_ext = '000000'
end module globals
"""

GRAB_STUB = """\
subroutine grab_input( iu, key, rv, iv, ios )
  implicit none
  integer :: iu, iv, ios
  character(*) :: key
  real :: rv
  character(64) :: k
  real :: v
  do
    read(iu,*,iostat=ios) k, v
    if( ios .ne. 0 ) return
    if( trim(k) .eq. key ) then
      rv = v
      iv = nint(v)
      return
    end if
  end do
end subroutine grab_input
"""

# One leg: drv <fresh|restart> <variant> <nt_first> <nt_last>.  Stream 93
# is a fixed unit (amr_track.out's form); the second stream opens through
# newunit (ipot_resid.out's form), whose unit hist_header reopens.
DRIVER = """\
program drv
  use globals
  use history_io
  implicit none
  character(16) :: mode, var
  character(16) :: a3, a4
  character(256) :: hdr
  integer :: nt0, nt1, n, ncol, j, un2
  call get_command_argument( 1, mode )
  call get_command_argument( 2, var )
  call get_command_argument( 3, a3 )
  call get_command_argument( 4, a4 )
  read(a3,*) nt0
  read(a4,*) nt1
  i_restart = 0
  if( trim(mode) .eq. 'restart' ) i_restart = 1
  restart_ext = '000000'
  select case( trim(var) )
  case( 'A' )
    hdr = '#      nt       a       b'
    ncol = 2
  case( 'B' )
    hdr = '#      nt       a       b       c'
    ncol = 3
  case default
    hdr = '#      nt       a       b       c'//achar(10)// &
          '#   a note row of the y blocks'
    ncol = 3
  end select
  call hist_open( 93, 'trk.out' )
  call hist_header( 93, trim(hdr) )
  un2 = 0
  call hist_open( un2, 'rsd.out' )
  call hist_header( un2, trim(hdr) )
  do n=nt0, nt1
    write(93,'(i8,3i8)') n, ( 10*n + j, j=1, ncol )
    write(un2,'(i8,3i8)') n, ( 10*n + j, j=1, ncol )
  end do
  close( 93 )
  close( un2 )
end program drv
"""


def _build(tmp_path, source):
    fc = os.environ.get("FC") or shutil.which("gfortran")
    if not fc:
        pytest.skip("no gfortran on the PATH (and FC unset)")
    d = tmp_path / "bld"
    d.mkdir()
    (d / "globals_stub.f90").write_text(GLOBALS_STUB)
    (d / "grab_stub.f90").write_text(GRAB_STUB)
    (d / "drv.f90").write_text(DRIVER)
    shutil.copy(source, d / "history_io.f")
    files = ["globals_stub.f90", "history_io.f", "grab_stub.f90", "drv.f90"]
    r = subprocess.run([fc, "-fdefault-real-8", "-o", "drv"] + files,
                       cwd=str(d), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return str(d / "drv")


@pytest.fixture(scope="module")
def drv(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("hist"),
                  os.path.join(SRC, fd.source_paths(SRC)["history_io.f"]))


def _leg(drv, run, mode, var, nt0, nt1, frame_nt=None):
    if mode == "restart":
        (run / "header.000000").write_text(
            "nt %d\ntime %d.0\n" % (frame_nt, frame_nt))
    r = subprocess.run([drv, mode, var, str(nt0), str(nt1)], cwd=str(run),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def _segments(path):
    """[(header rows, [data rows])] in file order."""
    segs = []
    prev_hash = False
    for row in path.read_text().splitlines():
        if row.lstrip().startswith("#"):
            if prev_hash:
                segs[-1][0].append(row)
            else:
                segs.append(([row], []))
            prev_hash = True
        else:
            assert segs, "a data row precedes every header"
            segs[-1][1].append(row)
            prev_hash = False
    return segs


def _chain(drv, tmp_path, name, legs):
    run = tmp_path / name
    run.mkdir()
    for leg in legs:
        _leg(drv, run, *leg)
    return run


STREAMS = ("trk.out", "rsd.out")


def test_same_column_set_chain_is_the_straight_run(drv, tmp_path):
    straight = _chain(drv, tmp_path, "straight", [("fresh", "A", 1, 6)])
    chain = _chain(drv, tmp_path, "chain",
                   [("fresh", "A", 1, 3), ("restart", "A", 4, 6, 3)])
    for s in STREAMS:
        assert (chain / s).read_bytes() == (straight / s).read_bytes()


def test_two_row_header_chain_is_the_straight_run(drv, tmp_path):
    straight = _chain(drv, tmp_path, "straight", [("fresh", "Y", 1, 6)])
    chain = _chain(drv, tmp_path, "chain",
                   [("fresh", "Y", 1, 2), ("restart", "Y", 3, 4, 2),
                    ("restart", "Y", 5, 6, 4)])
    for s in STREAMS:
        assert (chain / s).read_bytes() == (straight / s).read_bytes()
        assert len(_segments(chain / s)) == 1


@pytest.mark.parametrize("legs, nseg", [
    # a column added on a later leg (the two-way leg's dw_rgx)
    ([("fresh", "A", 1, 3), ("restart", "B", 4, 6, 3)], 2),
    # and withdrawn again on a third leg
    ([("fresh", "A", 1, 3), ("restart", "B", 4, 6, 3),
      ("restart", "A", 7, 9, 6)], 3),
    # a second header row added (the y-block note)
    ([("fresh", "B", 1, 3), ("restart", "Y", 4, 6, 3)], 2),
    # a leg continued from an earlier frame: the prune retires rows 3..4
    # of the abandoned future and the new segment starts after row 2
    ([("fresh", "A", 1, 4), ("restart", "B", 3, 5, 2)], 2),
])
def test_changed_column_set_starts_a_segment(drv, tmp_path, legs, nseg):
    run = _chain(drv, tmp_path, "c", legs)
    for s in STREAMS:
        segs = _segments(run / s)
        assert len(segs) == nseg, (run / s).read_text()
        nts = []
        for hdr, rows in segs:
            assert rows, "every segment carries its rows"
            ntok = len(hdr[0].lstrip("#").split())
            for row in rows:
                assert len(row.split()) == ntok
                nts.append(int(row.split()[0]))
        assert nts == sorted(nts) and len(set(nts)) == len(nts)


def test_restart_of_an_empty_file_writes_the_header(drv, tmp_path):
    run = tmp_path / "e"
    run.mkdir()
    _leg(drv, run, "restart", "A", 4, 5, 3)
    for s in STREAMS:
        segs = _segments(run / s)
        assert len(segs) == 1 and len(segs[0][1]) == 2
