#!/usr/bin/env python3
"""manifest.py - read/update the WARM-X HPC run manifest (run.manifest.json).

Shipped helper for the run and check-run skills. Centralizes JSON manifest
I/O so a cold-start session can reconstruct run state from the manifest alone.

Usage:
  manifest.py init <path> [dotted.key=value ...]   # create skeleton + overrides
  manifest.py set  <path> <dotted.key> <value>      # update one field
  manifest.py get  <path> <dotted.key>              # print one field (blank if unset)
  manifest.py show <path>                            # pretty-print the whole manifest
  manifest.py inventory <run_dir> [--json]           # what the run wrote, by family

`inventory` is a read-only survey of a run directory against the output model of
issues #287-#289 (it touches no manifest):

  checkpoint frames   Two files per frame on EVERY deck class - single zone,
                      zoned (k_interface) and patch AMR alike: the binary
                      payload vel.<ext> and the ASCII header.<ext>.  The header
                      is written LAST, after the payload is closed and every
                      rank's MPI-IO verdict is clean, so it is the frame's
                      COMMIT RECORD; a vel.<ext> with no header is an
                      interrupted write.  Its '#'-prefixed structured rows are
                      parsed for the engine (#ckpt: 1 = zones/single block,
                      2 = the patch forest), the block count (#tbl), the section
                      list with each section's field count and k window (#sec /
                      #rec), and the declared payload size (#end), which is
                      compared with the size of vel.<ext>.
  VTK products        One .vtu mosaic per product per frame - slice mosaics
                      slc_<tag>_n<step>.vtu, the subvolume boxes
                      sub<NN>_n<step>.vtu (one product family per box request,
                      NN = 01..08) and the whole-domain product
                      slc_vol_n<step>.vtu - each with a JSON <tag>.vtu.series
                      ledger and the <tag>.pvd rebuilt from it.
  histories           history.out, the one step-indexed table of every
                      per-record scalar diagnostic, and the streams that are
                      not one scalar row per record: the event logs, the
                      per-level profiles, the station streams and the
                      time-keyed statistics.  A file from an earlier
                      generation is reported as stale debris if a directory
                      still holds one; prof.out now also appears under
                      i_amr=1.

Per-stage approval ledger (a run-dir-local file, e.g. <run_dir>/.stage_ledger.json;
SEPARATE from run.manifest.json, which only exists at HPC submit time — the ledger
must record build (new-machine included) and grid approvals that happen BEFORE any submit):
  manifest.py stage_record <ledger> <stage> <status> <self_assessment> <user_approved> [ts]
                                                     # append a STAGE-GATE entry
  manifest.py stage_approved <ledger> <stage>        # exit 0 iff <stage>'s newest entry is user_approved
  manifest.py require_prior_approved <ledger> <stage> # exit 0 iff <stage>'s required predecessor is approved (else 3)

Dotted keys index nested dicts/lists: chain.segment_index, jobs.current,
latest_checkpoint.dump_step. Values are coerced (int/float/true/false/null),
otherwise kept as strings. Standard library only (json) - no third-party deps.
"""
import glob as _glob
import json, os, re, sys

# Per-stage gate ledger: the canonical hard ordering (warmx/SKILL.md) and each
# gated stage's immediate REQUIRED predecessor on the spine. The spine builds and
# VALIDATES the grid BEFORE case-setup, because the mesh dimensions (Nx/Ny/Nz),
# i_grid, and the domain extents are grid-derived: case-setup authors warmx.inp by
# READING them from the validated grid outputs, never re-entering them. So
# `grid`'s predecessor is `build` and `case-setup`'s predecessor is `grid`.
# `assimilation` is optional and `build` has no gated predecessor (its new-machine
# check is part of the build skill), so neither is anyone's hard predecessor here
# (the guard returns "ok" when a stage has no required predecessor). The high-value grid review is still
# enforced in code by the run gate (spec_gate.sh requires an approved `grid`
# entry), independent of where grid sits on the spine.
PREV_STAGE = {"grid": "build", "case-setup": "grid", "run": "case-setup",
              "check-run": "run"}

SKELETON = {
    "schema_version": 1, "scheduler": "slurm", "account": None, "partition": None,
    "run_dir": None,
    # The job name gen_batch.sh puts on the directives (single uses it as is,
    # seg appends _seg, collect appends _collect); null = the warmx* defaults.
    "job_name": None,
    # Shell lines emitted verbatim after the module block and before ulimit --
    # the site MPI environment block a launcher path may reference. null = none.
    "prologue": None,
    "inputs": {"warmx_inp": "warmx.inp", "grid_inp": "grid.inp", "grid_dat": "grid.dat"},
    # outputs.*_glob are DESCRIPTIVE metadata for a cold-start reader, not the live
    # discovery (which is in chain_step.sh / hpc_reattach.sh and never reads
    # them). Since the checkpoint container (issue #287) they are correct on
    # EVERY deck class without editing: one header.<ext> + vel.<ext> pair per
    # frame whether the deck is single-zone, zoned (k_interface) or patch AMR.
    # planes_glob names the VTU product stream (issue #288); `manifest.py
    # inventory <run_dir>` is the live survey of all three families.
    "outputs": {"history": "history.out", "stdout": "run.log", "cpu_time": "cpu_time.out",
                "dumps_glob": "vel.*", "headers_glob": "header.*", "planes_glob": "slc_*_n*.vtu"},
    # nodes x ntasks_per_node size the ALLOCATION; `ranks` is the count handed
    # to the launcher, which may be smaller (issue #350) -- null = the whole
    # allocation. launcher/launch_flags are emitted verbatim by gen_batch.sh.
    "resources": {"nodes": None, "ntasks_per_node": None, "ranks": None,
                  "launcher": None, "launch_flags": None,
                  "per_segment_walltime": None},
    "chain": {"segment_index": 1, "max_segments": 1, "cumulative_walltime_cap": None,
              "cumulative_walltime_used": "00:00:00", "stop_file": None,
              "n_steps_total": None, "n_steps_per_segment": None},
    "latest_checkpoint": {"dump_step": 0, "vel": None, "header": None},
    "next_restart": {"i_restart": 0, "nt_restart": 0},
    "jobs": {}, "dependency_edges": [],
    "current_stage": "submitted", "status": "pending",
    "submit_time": None, "segment_history": [],
}


def coerce(v):
    if v == "null":  return None
    if v == "true":  return True
    if v == "false": return False
    for t in (int, float):
        try: return t(v)
        except ValueError: pass
    return v


def dget(d, key):
    cur = d
    for p in key.split("."):
        if isinstance(cur, list):
            try: cur = cur[int(p)]
            except (ValueError, IndexError): return None
        elif isinstance(cur, dict):
            cur = cur.get(p)
        else:
            return None
        if cur is None: return None
    return cur


def dset(d, key, val):
    parts = key.split("."); cur = d
    for p in parts[:-1]:
        cur = cur[int(p)] if isinstance(cur, list) else cur.setdefault(p, {})
    if isinstance(cur, list): cur[int(parts[-1])] = val
    else: cur[parts[-1]] = val


def load_ledger(path):
    """Load the stage-ledger file. Returns {"stage_ledger": [...]} or None if the
    file is absent / unreadable / invalid JSON. Tolerates a bare-list ledger."""
    try:
        with open(path) as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return None
    if isinstance(d, list):
        return {"stage_ledger": d}
    if isinstance(d, dict):
        d.setdefault("stage_ledger", [])
        return d
    return None


def newest_entry(ledger, stage):
    hits = [e for e in ledger.get("stage_ledger", [])
            if isinstance(e, dict) and e.get("stage") == stage]
    return hits[-1] if hits else None


# ==========================================================================
# Output inventory (issues #287/#288/#289) -- a read-only survey of a run dir.
# ==========================================================================

# The ASCII history streams a current build can write (history_io.f).
# history.out is the ONE step-indexed table of per-record scalars (issue #291);
# the rest are the streams that are not one scalar row per record -- the event
# logs, the per-level profiles and the statistics keyed by time.  A directory
# still holding any of RETIRED_HISTORY carries debris from an older generation.
HISTORY_FILES = [
    "history.out", "ipot_cap.out", "ipot_resid.out", "iono_wprof.out",
    "amr_track.out", "te_stats.out", "te_flux.out", "r4_stats.out",
    "prof.out",
]
RETIRED_HISTORY = [
    "times.out", "resolution.out", "res_stretch.out", "c.out",
    "tstep.out", "umax.out", "Tmax.out", "Ri.out", "Tmean.out",
    "gresho_err.out", "iono.out", "iono_cfl.out", "iono_zmass.out",
    "iono_ref.out", "nbudget.out", "seam_budget.out",
]

# One box product family per box request: tags sub01 .. sub08 (issue #292).
_BOX_TAG_RE = re.compile(r"^sub[0-9][0-9]$")

_EXT_RE = re.compile(r"^(\d+)([ckm]?)$")
_MULT = {"": 1, "c": 100, "k": 1000, "m": 1000000}


def ext_step(ext):
    """Decode a checkpoint extension to the step it encodes, or None.

    The one grammar in the tree (fileop_subs.f ckpt_ext): i6.6 of nt at
    nt_scale 1, else i5.5 of nt/nt_scale plus the magnitude letter c/k/m.  At
    nt_scale > 1 the extension is a FLOOR of nt, so a frame's exact step comes
    from its header's own `nt` row; this decode only orders the frames.
    """
    m = _EXT_RE.match(ext)
    if not m:
        return None
    return int(m.group(1)) * _MULT[m.group(2)]


def read_header(path):
    """Parse one container header.<ext>.

    Returns {"labels": {name: value}, "ckpt": [...], "tbl": {tid: row},
             "sections": [...], "end": (nsec, payload_bytes)} with every
    structured row decoded; a header that carries no '#'-prefixed rows (an
    empty or pre-container file) simply yields empty members, which is how the
    caller reports "not evaluated" rather than guessing.
    """
    out = {"labels": {}, "ckpt": None, "tbl": {}, "sections": [], "end": None}
    secs = {}
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return out
    with fh:
        for line in fh:
            f = line.split()
            if not f:
                continue
            if f[0] == "#ckpt" and len(f) >= 7:
                out["ckpt"] = {"version": f[1], "engine": f[2], "Nx": f[3],
                               "Ny": f[4], "Nz": f[5], "nt": f[6]}
            elif f[0] == "#tbl" and len(f) >= 5:
                out["tbl"][f[1]] = {"engine": f[2], "nblk": f[3], "lmax": f[4]}
            elif f[0] == "#sec" and len(f) >= 11:
                secs[f[1]] = {"isec": f[1], "name": f[2], "tid": f[3],
                              "nfld": int(f[4]), "ghost": [f[5], f[6], f[7]],
                              "xcol": f[8], "off0": int(f[-2]), "bytes": int(f[-1]),
                              "nrec": 0, "nrec_out": 0,
                              "kfirst": None, "klast": None}
                out["sections"].append(secs[f[1]])
            elif f[0] == "#rec" and len(f) >= 8:
                d = secs.get(f[1])
                if d is None:
                    continue
                if f[3] == "1":
                    d["nrec"] += 1
                    kf, kl = int(f[4]), int(f[5])
                    d["kfirst"] = kf if d["kfirst"] is None else min(d["kfirst"], kf)
                    d["klast"] = kl if d["klast"] is None else max(d["klast"], kl)
                else:
                    d["nrec_out"] += 1
            elif f[0] == "#end" and len(f) >= 3:
                out["end"] = (int(f[1]), int(f[2]))
            elif not line.startswith("#") and len(f) >= 2:
                out["labels"].setdefault(f[0], f[1])
    return out


def _as_int(tok):
    """A header label value ('100.00000000000000') as a plain int, else the
    token verbatim -- the label rows are written in es24.16 even for counters."""
    try:
        return int(round(float(tok)))
    except (TypeError, ValueError):
        return tok


def _fsize(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return None


def inventory(run):
    """Survey a run directory: checkpoint frames, VTK products, histories."""
    inv = {"run_dir": os.path.abspath(run), "frames": [],
           "uncommitted_payloads": [], "products": [], "histories": [],
           "retired_present": []}
    # --- checkpoint frames: header.<ext> is the commit record, vel.<ext> the
    # payload.  Enumerate headers, require the payload, and check the payload
    # size against the header's own `#end` row.
    hdrs = {}
    for path in _glob.glob(os.path.join(run, "header.*")):
        ext = os.path.basename(path)[len("header."):]
        st = ext_step(ext)
        if st is None:
            continue
        hdrs[ext] = st
    for ext in sorted(hdrs, key=lambda e: hdrs[e]):
        vel = os.path.join(run, "vel." + ext)
        if not os.path.isfile(vel):
            inv["frames"].append({"ext": ext, "step": hdrs[ext],
                                  "state": "header without payload"})
            continue
        h = read_header(os.path.join(run, "header." + ext))
        got = _fsize(vel)
        want = h["end"][1] if h["end"] else None
        rec = {"ext": ext, "step": hdrs[ext], "state": "committed",
               "nt": _as_int(h["labels"].get("nt")),
               "time": h["labels"].get("time"),
               "engine": (h["ckpt"] or {}).get("engine"),
               "nblk": (h["tbl"].get("1") or {}).get("nblk"),
               "payload_bytes_declared": want, "payload_bytes_actual": got,
               "payload_matches": (None if want is None else want == got),
               "sections": [{"name": d["name"], "nfld": d["nfld"],
                             "blocks_in_scope": d["nrec"],
                             "blocks_out_of_scope": d["nrec_out"],
                             "k_window": (None if d["kfirst"] is None
                                          else [d["kfirst"], d["klast"]]),
                             "bytes": d["bytes"]}
                            for d in h["sections"]]}
        inv["frames"].append(rec)
    for path in _glob.glob(os.path.join(run, "vel.*")):
        ext = os.path.basename(path)[len("vel."):]
        st = ext_step(ext)
        if st is None or ext in hdrs:
            continue
        inv["uncommitted_payloads"].append({"ext": ext, "step": st,
                                            "bytes": _fsize(path)})
    inv["uncommitted_payloads"].sort(key=lambda r: r["step"])
    # --- VTK products: one .vtu per product per frame, plus the JSON .series
    # ledger and the .pvd rebuilt from it.
    tags = {}
    for path in sorted(_glob.glob(os.path.join(run, "*_n[0-9]*.vtu"))):
        base = os.path.basename(path)
        tag = base.rsplit("_n", 1)[0]
        tags.setdefault(tag, 0)
        tags[tag] += 1
    for tag in ["slc_vol"] + ["sub%02d" % b for b in range(1, 9)]:
        if os.path.isfile(os.path.join(run, tag + ".vtu.series")):
            tags.setdefault(tag, 0)
    for tag in sorted(tags):
        ser = os.path.join(run, tag + ".vtu.series")
        rows = None
        if os.path.isfile(ser):
            try:
                with open(ser, encoding="utf-8", errors="replace") as fh:
                    rows = len(json.load(fh).get("files", []))
            except (OSError, ValueError):
                rows = "unparseable"
        inv["products"].append({
            "tag": tag,
            "kind": ("volume" if tag == "slc_vol"
                     else "box" if _BOX_TAG_RE.match(tag) else "slice"),
            "frames": tags[tag], "series_rows": rows,
            "series": os.path.isfile(ser),
            "pvd": os.path.isfile(os.path.join(run, tag + ".pvd"))})
    # --- histories
    names = list(HISTORY_FILES) + sorted(
        os.path.basename(p) for p in _glob.glob(os.path.join(run, "time_ser[1-9].out")))
    for name in names:
        path = os.path.join(run, name)
        if not os.path.isfile(path):
            continue
        rows = 0
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    t = line.strip()
                    if t and not t.startswith("#"):
                        rows += 1
        except OSError:
            rows = None
        inv["histories"].append({"name": name, "rows": rows,
                                 "bytes": _fsize(path)})
    for name in RETIRED_HISTORY:
        if os.path.isfile(os.path.join(run, name)):
            inv["retired_present"].append(name)
    return inv


def print_inventory(inv):
    print("WARM-X output inventory: %s" % inv["run_dir"])
    print("--- checkpoint frames (header.<ext> commits the frame; vel.<ext> is the payload)")
    if not inv["frames"]:
        print("    (none)")
    for f in inv["frames"]:
        if f["state"] != "committed":
            print("    %-8s step %-10s %s" % (f["ext"], f["step"], f["state"]))
            continue
        if f["payload_matches"] is None:
            size = "%s bytes (no #end row: not evaluated)" % f["payload_bytes_actual"]
        elif f["payload_matches"]:
            size = "%s bytes (matches #end)" % f["payload_bytes_actual"]
        else:
            size = "%s bytes but #end declares %s -- TRUNCATED OR STALE PAYLOAD" % (
                f["payload_bytes_actual"], f["payload_bytes_declared"])
        print("    %-8s nt %-10s engine %s, %s block(s), %s"
              % (f["ext"], f["nt"] or f["step"], f["engine"] or "?",
                 f["nblk"] or "?", size))
        for d in f["sections"]:
            win = ("k %d..%d" % tuple(d["k_window"])) if d["k_window"] else "no records"
            out = (", %d block(s) out of scope" % d["blocks_out_of_scope"]
                   if d["blocks_out_of_scope"] else "")
            print("        section %-8s %3d field(s), %d block(s) in scope%s, %s, %s bytes"
                  % (d["name"], d["nfld"], d["blocks_in_scope"], out, win, d["bytes"]))
    if inv["uncommitted_payloads"]:
        print("--- uncommitted payloads (vel.<ext> with no header: the write was interrupted)")
        for r in inv["uncommitted_payloads"]:
            print("    vel.%-8s step %-10s %s bytes" % (r["ext"], r["step"], r["bytes"]))
    print("--- VTK products (one .vtu mosaic per product per frame)")
    if not inv["products"]:
        print("    (none)")
    for p in inv["products"]:
        led = []
        if p["series"]:
            led.append(".series %s row(s)" % p["series_rows"])
        else:
            led.append("no .series")
        led.append(".pvd" if p["pvd"] else "no .pvd")
        print("    %-10s %-6s %4d frame(s)   %s"
              % (p["tag"], p["kind"], p["frames"], ", ".join(led)))
    print("--- histories")
    if not inv["histories"]:
        print("    (none)")
    for h in inv["histories"]:
        print("    %-16s %6s data row(s)  %s bytes" % (h["name"], h["rows"], h["bytes"]))
    if inv["retired_present"]:
        print("    NOTE: retired history file(s) present (debris from an older "
              "generation, no longer written): %s" % ", ".join(inv["retired_present"]))


def main():
    if len(sys.argv) < 3:
        sys.stderr.write(__doc__); return 2
    cmd, path = sys.argv[1], sys.argv[2]
    if cmd == "inventory":
        if not os.path.isdir(path):
            sys.stderr.write("manifest.py: not a directory: %s\n" % path); return 2
        inv = inventory(path)
        if "--json" in sys.argv[3:]:
            print(json.dumps(inv, indent=2))
        else:
            print_inventory(inv)
        return 0
    if cmd == "init":
        d = json.loads(json.dumps(SKELETON))
        for kv in sys.argv[3:]:
            k, _, v = kv.partition("="); dset(d, k, coerce(v))
        json.dump(d, open(path, "w"), indent=2); print(path); return 0
    # --- per-stage approval ledger (operate on a path that need NOT pre-exist) ---
    if cmd == "stage_record":
        # stage_record <ledger> <stage> <status> <self_assessment> <user_approved> [ts]
        if len(sys.argv) < 7:
            sys.stderr.write("stage_record needs: <ledger> <stage> <status> <self_assessment> <user_approved> [ts]\n"); return 2
        stage, status, sa, ua = sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6]
        ts = sys.argv[7] if len(sys.argv) > 7 else ""
        led = load_ledger(path) or {"stage_ledger": []}
        led.setdefault("stage_ledger", []).append({
            "stage": stage, "status": status, "self_assessment": sa,
            "user_approved": coerce(ua) is True, "ts": ts})
        json.dump(led, open(path, "w"), indent=2); return 0
    if cmd == "stage_approved":          # exit 0 iff <stage>'s newest entry is user_approved
        led = load_ledger(path)
        if led is None: return 1
        e = newest_entry(led, sys.argv[3])
        return 0 if (e and e.get("user_approved") is True) else 1
    if cmd == "require_prior_approved":  # exit 0 iff <stage>'s required predecessor is approved; else 3
        stage = sys.argv[3]; prev = PREV_STAGE.get(stage)
        if prev is None: return 0        # no hard predecessor (e.g. build / unknown)
        led = load_ledger(path)
        e = newest_entry(led, prev) if led is not None else None
        if e and e.get("user_approved") is True: return 0
        sys.stderr.write(f"manifest.py: stage '{stage}' blocked — prior stage '{prev}' "
                         f"is not user-approved in {path} (run its STAGE-GATE first)\n"); return 3
    with open(path) as fh:
        d = json.load(fh)
    if cmd == "get":
        v = dget(d, sys.argv[3])
        # A container prints as JSON (an empty one still as {} / [], which the
        # generated segment script tests for), a scalar as itself.
        if isinstance(v, (dict, list)):
            print(json.dumps(v))
        else:
            print("" if v is None else v)
        return 0
    if cmd == "set":
        dset(d, sys.argv[3], coerce(sys.argv[4]))
        json.dump(d, open(path, "w"), indent=2); return 0
    if cmd == "show":
        print(json.dumps(d, indent=2)); return 0
    if cmd == "append":                      # append a JSON value to a list field
        key, val = sys.argv[3], json.loads(sys.argv[4])
        lst = dget(d, key)
        if lst is None: dset(d, key, [val])
        else: lst.append(val)
        json.dump(d, open(path, "w"), indent=2); return 0
    sys.stderr.write("manifest.py: unknown command %r\n" % cmd); return 2


if __name__ == "__main__":
    sys.exit(main())
