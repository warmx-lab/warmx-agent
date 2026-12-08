"""The members kept by the digest of their content: one writer, one reader, one form.

Recurring task: guards skill/warmx/scripts/record_store.py, the one writer and reader of a
manuscript's record store (records/, figures/, files/) and of the run files warmx_diag.py
keeps, whenever the member form, the writer or the reader changes.  Each case plants
bytes: two writer processes under other temporary directories and umasks, members altered,
cut, renamed, linked or of another gzip form, a store with files of other names.  The
expected bytes are formed here from RFC 1952 alone, never by the module; the oldest
interpreter the module serves (/usr/bin/python3, where it exists) runs it too.
"""
import gzip
import hashlib
import io
import os
import struct
import subprocess
import sys
import zlib

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import record_store as RS  # noqa: E402

SYSTEM_PYTHON = "/usr/bin/python3"
STORED_KEPT = os.path.join(SCRIPTS, "..", "..", "stages", "postprocess", "tests", "fixtures",
                           "store", "kept-file.gz")
CONTENT = b'{"schema": "warmx-diag/2", "scalars": [1.25, -0.0342, 5e-324]}\n' * 40


def sha(data):
    return hashlib.sha256(data).hexdigest()


def rfc1952(data):
    """One gzip member of DATA as RFC 1952 states it: ID1 ID2 CM=8 FLG=0 MTIME=0 XFL=2
    OS=255, the raw deflate stream of zlib at level 9, CRC32 and ISIZE little-endian."""
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return bytes([0x1f, 0x8b, 8, 0, 0, 0, 0, 0, 2, 255]) + c.compress(data) + c.flush() + \
        struct.pack("<II", zlib.crc32(data) & 0xffffffff, len(data) & 0xffffffff)


WRITER = ("import os, sys; sys.path.insert(0, sys.argv[1]); os.umask(int(sys.argv[3], 8)); "
          "import record_store; "
          "print(record_store.write(sys.argv[2], open(sys.argv[4], 'rb').read())[1])")


def test_two_processes_under_other_tmpdirs_and_umasks_write_identical_bytes(tmp_path):
    """A member written in two processes, one with TMPDIR a and umask 022, the other with
    TMPDIR b and umask 077, holds identical bytes: the header of RFC 1952 with no name,
    no time and the operating system 255, then the deflate stream; its name is the
    SHA-256 of its content, which reads back."""
    src = tmp_path / "content"
    src.write_bytes(CONTENT)
    out = []
    for k, mask in enumerate(("022", "077")):
        tmp = tmp_path / ("tmp%d" % k)
        tmp.mkdir()
        env = dict(os.environ, TMPDIR=str(tmp))
        d = tmp_path / ("store%d" % k) / "records"
        p = subprocess.run([sys.executable, "-I", "-c", WRITER, SCRIPTS, str(d), mask,
                            str(src)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, env=env, timeout=60)
        assert p.returncode == 0 and p.stdout.strip() == "new", p.stderr
        assert os.listdir(str(tmp)) == [], "a member is never staged in TMPDIR"
        assert os.listdir(str(d)) == [sha(CONTENT) + ".gz"]
        out.append((d / (sha(CONTENT) + ".gz")).read_bytes())
    assert out[0] == out[1] == rfc1952(CONTENT) == RS.encode(CONTENT)
    assert out[0][:10] == RS.HEADER and gzip.decompress(out[0]) == CONTENT
    assert RS.read(str(tmp_path / "store0" / "records" / (sha(CONTENT) + ".gz"))) == CONTENT
    assert RS.form_problem(out[0]) is None


def test_write_keeps_a_member_once_and_never_overwrites(tmp_path):
    """A second write of one content finds it present and leaves its bytes; a member of
    the name that holds other content, or a link at the member or at its directory,
    refuses the write and changes nothing."""
    d = str(tmp_path / "files")
    digest = sha(CONTENT)
    assert RS.write(d, CONTENT) == (digest, "new")
    path = os.path.join(d, RS.name(digest))
    held = open(path, "rb").read()
    assert RS.write(d, CONTENT) == (digest, "present")
    assert open(path, "rb").read() == held and os.listdir(d) == [RS.name(digest)]
    with open(path, "wb") as f:
        f.write(rfc1952(b"other content\n"))
    with pytest.raises(RS.MemberError, match="does not hold the content its name states"):
        RS.write(d, CONTENT)
    assert open(path, "rb").read() == rfc1952(b"other content\n")
    os.unlink(path)
    (tmp_path / "elsewhere.gz").write_bytes(held)
    os.symlink(str(tmp_path / "elsewhere.gz"), path)
    with pytest.raises(RS.MemberError, match="symbolic link"):
        RS.write(d, CONTENT)
    (tmp_path / "outside").mkdir()
    os.symlink(str(tmp_path / "outside"), str(tmp_path / "linked"))
    with pytest.raises(RS.MemberError, match="symbolic link"):
        RS.write(str(tmp_path / "linked"), CONTENT)
    assert os.listdir(str(tmp_path / "outside")) == []


def test_a_writer_that_finds_the_member_placed_meanwhile_names_it_present(tmp_path,
                                                                         monkeypatch):
    """Two writers of one content into one store: the writer whose link finds the member
    another writer placed after its own look names it present, leaves the other's bytes
    and no file of its own."""
    d = str(tmp_path / "records")
    link = os.link

    def placed_meanwhile(src, dst):
        with open(dst, "wb") as f:      # the other writer's member
            f.write(rfc1952(CONTENT))
        link(src, dst)

    monkeypatch.setattr(RS.os, "link", placed_meanwhile)
    assert RS.write(d, CONTENT) == (sha(CONTENT), "present")
    assert os.listdir(d) == [RS.name(sha(CONTENT))]


def _altered(data):
    b = bytearray(data)
    b[len(b) // 2] ^= 0x01
    return bytes(b)


@pytest.mark.parametrize("case,fragment", [
    ("no gzip", "no gzip stream"),
    ("cut", "no whole gzip stream"),
    ("altered", "no whole gzip stream"),
    ("other crc", "no whole gzip stream"),
    ("renamed", "content of sha256 %s, not the digest its name states" % sha(CONTENT)[:12]),
    ("link", "a symbolic link"),
    ("no digest", "a name stating no digest")])
def test_the_reader_refuses_what_is_no_member_of_its_name(tmp_path, case, fragment):
    """read() refuses bytes that are no gzip stream, a member cut or altered (the deflate
    stream or the trailer's CRC-32), a member under another digest's name, a link, and a
    name that states no digest; look() names it damaged with the same reason."""
    good = rfc1952(CONTENT)
    data = {"no gzip": CONTENT, "cut": good[:-9], "altered": _altered(good),
            "other crc": good[:-8] + struct.pack("<I", 1) + good[-4:]}.get(case, good)
    digest = "0" * 64 if case == "renamed" else sha(CONTENT)
    path = tmp_path / (RS.name(digest) if case != "no digest" else "notes.gz")
    if case == "link":
        (tmp_path / "elsewhere.gz").write_bytes(good)
        os.symlink(str(tmp_path / "elsewhere.gz"), str(path))
    else:
        path.write_bytes(data)
    with pytest.raises(RS.MemberError) as e:
        RS.read(str(path))
    assert fragment in str(e.value), e.value
    if case != "no digest":
        state, why = RS.look(str(tmp_path), digest)
        assert state == "damaged" and fragment in why, why
    assert RS.look(str(tmp_path), "f" * 64) == ("absent", None)


def _gzip_named(data):
    buf = io.BytesIO()
    with gzip.GzipFile(filename="record.json", mode="wb", fileobj=buf, mtime=0) as g:
        g.write(data)
    return buf.getvalue()


def _header_crc(data):
    """DATA's member with the flag FHCRC and the CRC-16 of its header after it."""
    head = data[:3] + b"\x02" + data[4:10]
    return head + struct.pack("<H", zlib.crc32(head) & 0xffff) + data[10:]


@pytest.mark.parametrize("form,fragment", [
    ("a name", "holds the flags 0x08 (FNAME)"),
    ("a header crc", "holds the flags 0x02 (FHCRC)"),
    ("a time", "states a time"),
    ("os 3", "the extra flag 2 and the operating system 3, not 2 and 255"),
    ("two members", "bytes after its first gzip member")])
def test_a_member_of_intact_content_in_another_form_is_read_and_named(tmp_path, form,
                                                                     fragment):
    """A gzip stream of the right content in another form than the writer's (a file name
    or a header CRC in the header, a time, another operating system byte, the content in
    two members) is the same member: read() gives the content, form_problem() says why it
    is another form and names the flags the header sets."""
    good = rfc1952(CONTENT)
    data = {"a name": _gzip_named(CONTENT), "a header crc": _header_crc(good),
            "a time": good[:4] + b"\x01\x00\x00\x00" + good[8:],
            "os 3": good[:9] + b"\x03" + good[10:],
            "two members": rfc1952(CONTENT[:100]) + rfc1952(CONTENT[100:])}[form]
    path = tmp_path / RS.name(sha(CONTENT))
    path.write_bytes(data)
    assert RS.read(str(path)) == CONTENT
    assert fragment in (RS.form_problem(data) or ""), RS.form_problem(data)


def test_the_stored_kept_file_is_a_member_in_the_writers_form():
    """The kept file of the stored formats (postprocess tests/test_store_formats.py), as
    committed, is a member in the writer's form: its header, its content of the digest a
    store names it by."""
    with open(STORED_KEPT, "rb") as f:
        data = f.read()
    assert data[:10] == RS.HEADER and RS.form_problem(data) is None
    content = RS.content(data)
    assert RS.content(data, sha(content)) == content


def test_members_lists_every_file_of_the_parts(tmp_path):
    """members() lists each part's files sorted, a member by the digest its name states,
    a file of another name or below a part's directory with none; a store with no part
    lists nothing."""
    assert RS.members(str(tmp_path)) == []
    for part, name in (("records", RS.name("a" * 64)), ("records", "notes.txt"),
                       ("figures", RS.name("b" * 64)), ("files", "sub/" + RS.name("c" * 64)),
                       ("files", "%s.json" % ("d" * 64))):
        p = tmp_path / part / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    got = [(part, d, os.path.relpath(p, str(tmp_path))) for part, d, p in
           RS.members(str(tmp_path))]
    assert got == [("records", "a" * 64, "records/%s.gz" % ("a" * 64)),
                   ("records", None, "records/notes.txt"),
                   ("figures", "b" * 64, "figures/%s.gz" % ("b" * 64)),
                   ("files", None, "files/%s.json" % ("d" * 64)),
                   ("files", None, "files/sub/%s.gz" % ("c" * 64))]


@pytest.mark.skipif(not os.access(SYSTEM_PYTHON, os.X_OK), reason="no %s" % SYSTEM_PYTHON)
def test_the_oldest_interpreter_writes_a_member_the_reader_reads(tmp_path):
    """Under /usr/bin/python3 (its own zlib) the writer gives a member of the same header
    and content; the deflate stream may differ, and the member is the same, since its
    identity is the digest of its content."""
    src = tmp_path / "content"
    src.write_bytes(CONTENT)
    d = tmp_path / "files"
    p = subprocess.run([SYSTEM_PYTHON, "-I", "-c", WRITER, SCRIPTS, str(d), "022", str(src)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, timeout=60)
    assert p.returncode == 0 and p.stdout.strip() == "new", p.stderr
    data = (d / RS.name(sha(CONTENT))).read_bytes()
    assert data[:10] == RS.HEADER and RS.content(data, sha(CONTENT)) == CONTENT
    assert RS.form_problem(data) is None


def test_the_keeper_keeps_each_run_file_once_checked_against_its_digest(tmp_path):
    """Rows 97, 98: keep_files() keeps each entry {name, sha256} read from the source
    directory as the member of its content in the directory given, an entry of a digest
    already listed once; a member present is read and never rewritten; a file of another
    digest than the stated one, or absent, or a directory reached through a link, is a
    problem and nothing of it is kept; a damaged member present is a problem and is left
    as it is; each problem ends in the remedy that clears it.  The kept digests are
    returned in digest order."""
    run = tmp_path / "run"
    run.mkdir()
    deck, params = b"Nx 8\n", b" Nx  8\n"
    (run / "warmx.inp").write_bytes(deck)
    (run / "params.out").write_bytes(params)
    entries = [{"name": "warmx.inp", "sha256": sha(deck)},
               {"name": "params.out", "sha256": sha(params)},
               {"name": "copy.inp", "sha256": sha(deck)}]
    inputs = tmp_path / "out" / "inputs"
    want = sorted([sha(deck), sha(params)])
    assert RS.keep_files(entries, str(run), str(inputs)) == (want, [])
    assert sorted(os.listdir(str(inputs))) == [RS.name(d) for d in want]
    assert RS.read(str(inputs / RS.name(sha(deck)))) == deck
    times = {n: os.stat(str(inputs / n)).st_mtime_ns for n in os.listdir(str(inputs))}
    assert RS.keep_files(entries, str(run), str(inputs)) == (want, [])
    assert {n: os.stat(str(inputs / n)).st_mtime_ns for n in os.listdir(str(inputs))} == times
    (run / "warmx.inp").write_bytes(b"Nx 9\n")
    other = tmp_path / "other" / "inputs"
    kept, problems = RS.keep_files(entries[:2] + [{"name": "absent.json",
                                                   "sha256": "e" * 64}],
                                   str(run), str(other))
    assert kept == [sha(params)]
    assert problems == [
        "the run file warmx.inp is not kept: the run directory holds sha256 %s, the record "
        "states %s: form the record or draw the figure again from the run directory as it "
        "stands" % (sha(b"Nx 9\n")[:12], sha(deck)[:12]),
        "the run file absent.json is not kept: No such file or directory: form the record or "
        "draw the figure again from the run directory as it stands"]
    assert sorted(os.listdir(str(other))) == [RS.name(sha(params))]
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "linked").mkdir()
    os.symlink(str(tmp_path / "elsewhere"), str(tmp_path / "linked" / "inputs"))
    linked = str(tmp_path / "linked" / "inputs")
    assert RS.keep_files(entries[1:2], str(run), linked) == ([], [
        "the run file params.out is not kept: %s is a symbolic link: a member is a file of "
        "its repository, never reached through a link: make inputs a writable directory, "
        "not a link, and run the tool again" % linked])
    assert os.listdir(str(tmp_path / "elsewhere")) == []
    bad = inputs / RS.name(sha(params))
    bad.write_bytes(b"not a gzip stream")
    kept, problems = RS.keep_files(entries[1:2], str(run), str(inputs))
    assert kept == [] and problems == [
        "the kept run file inputs/%s does not hold the content its name states (no gzip "
        "stream); it is left as it is, never overwritten: remove it, and the next run of the tool "
        "keeps the file again" % RS.name(sha(params))]
    assert bad.read_bytes() == b"not a gzip stream"
