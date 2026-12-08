#!/usr/bin/env bash
# fetch_terrain_tiles.sh — PER-CASE idempotent DEM tile fetch for a terrain run.
#
# Which tiles a case needs depends on its domain, which only exists once this case's
# grid.inp is written. So this runs at TERRAIN-CASE time: it asks grid_generation
# which tiles THIS domain needs, then fetches only the ones missing from the
# shared store, skipping the ones already there. One-time store provisioning (creating the
# store + per-type subfolders, optional bulk GLOBE, Earthdata credentials) and the actual
# downloaders live in the sibling terrain_data.sh in this directory (the grid stage's
# terrain path, skill/stages/grid/reference/terrain.md §4) -- this per-case step calls it.
#
# The store is organized by data set: <root>/{globe,nasadem,srtm,custom}/. Each case's
# grid.inp `data_path` must point at the subfolder for its i_dat_type (this script warns
# if it does not). Run it from the staged case dir (grid.inp of an elevation data set,
# i_grid 2 with i_topo 1, and a runnable grid_generation).
#
# Store ROOT resolution: --store DIR > $WARMX_TERRAIN_DATA > <skill_root>/terrain_data
# (terrain_data.sh states it; the key is read from the environment, else the site file;
# the site profile names this site's store). A deck whose data_path still names the site
# key, `data_path ${WARMX_TERRAIN_GLOBE}`, is refused: fill it first with
# `terrain_data.sh fill`.
#
# Idempotent: terrain_data.sh nasadem skips present tiles; GLOBE/custom only report. After
# fetching, BUILD with `grid_generation -o` so a server-absent (ocean) tile becomes elevation 0.
#
# Usage:
#   bash fetch_terrain_tiles.sh               # from the case dir
#   bash fetch_terrain_tiles.sh --store DIR   # override the shared store root
#   bash fetch_terrain_tiles.sh --case DIR    # point at a case dir other than cwd
set -u

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_ROOT="$(cd "$SELF_DIR/../../.." && pwd)"
TD="$SKILL_ROOT/stages/grid/scripts/terrain_data.sh"
if [ -f "$SKILL_ROOT/warmx/scripts/site_env.sh" ]; then
  # shellcheck source=../../../warmx/scripts/site_env.sh
  . "$SKILL_ROOT/warmx/scripts/site_env.sh" && warmx_site_load WARMX_TERRAIN_DATA
fi

CASE_DIR="$PWD"; ROOT_OVERRIDE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --store) ROOT_OVERRIDE="$2"; shift 2 ;;
    --case)  CASE_DIR="$2"; shift 2 ;;
    -h|--help) sed -n '2,29p' "$0"; exit 0 ;;
    *) echo "unknown arg: $1"; exit 2 ;;
  esac
done
cd "$CASE_DIR" || { echo "ERROR: cannot cd to case dir $CASE_DIR"; exit 1; }

[ -f grid.inp ] || { echo "ERROR: grid.inp not found in $CASE_DIR (stage the case first)"; exit 1; }
# The grid.inp readers mesh_key_int and mesh_data_path, as grid_generation
# reads a key and the data_path line; the batteries' battery_lib.sh carries
# the same two (its header states their rules): edit them together.
mesh_key_int(){ # mesh_key_int <deck> <key> <default>
  # the integer value of <key> in the deck's keyword block, read as
  # param_reader.f read_params() reads it: a '#' in byte 1 a comment, the
  # first empty or separator-only line ends the block, separators space,
  # tab, CR and comma, the key matched without regard to case, the last
  # record holding, a c/k/m suffix multiplying by 100/1000/10^6 and the
  # value read as a number and truncated (gkey_i: i_grid 2.0 is 2); else
  # <default>
  LC_ALL=C awk -v k="$2" -v dflt="$3" '
    substr($0, 1, 1) == "#" { next }
    { t = $0; gsub(/[ \t\r,]/, "", t); if (t == "") exit
      n = split($0, a, /[ \t\r,]+/)
      if (a[1] == "") { fk = a[2]; v = a[3] } else { fk = a[1]; v = a[2] }
      if (tolower(fk) == tolower(k)) { got = 1; val = v } }
    END { if (!got) { printf "%d", dflt; exit }
          m = 1; c = substr(val, length(val), 1)
          if (c == "c") m = 100; else if (c == "k") m = 1000
          else if (c == "m") m = 1000000
          if (m != 1) val = substr(val, 1, length(val) - 1)
          gsub(/[dD]/, "e", val)
          printf "%d", (val + 0) * m }' "$1"
}

mesh_data_path(){ # mesh_data_path <deck>
  # the data_path line of a grid.inp, read with the text checks of
  # grid_keys.f gkey_prescan(): a line of at most 1024 characters, a '#' in
  # byte 1 a comment in either region, the keyword block (separators space,
  # tab, comma, CR) ended by its first empty or separator-only line, no
  # "key = value" form and no data_path record inside it; after it only
  # comments, separator-only lines and one data_path line (separators
  # space, tab, CR; the key matched without regard to case) holding one
  # path of at most 512 characters with its trailing '/'.  Prints
  # "<line number> <path>" (nothing when there is no such line), status 0;
  # status 1 with the program's reason on stdout for a form it refuses.  An
  # unexpanded site key in the path, which the program refuses, is read: it
  # is what site_terrain_deck and terrain_data.sh fill replace.
  if [ -s "$1" ] && [ -n "$(tail -c 1 "$1")" ]; then
    echo "does not end with a newline; its last line would not be read"
    return 1
  fi
  LC_ALL=C awk '
    BEGIN { blk = 1 }
    length($0) > 1024 { e = "line " NR " is longer than 1024 characters"
                        exit }
    substr($0, 1, 1) == "#" { next }
    { t = $0; gsub(/[ \t\r,]/, "", t) }
    blk { if (t == "") { blk = 0; next }
          n = split($0, a, /[ \t\r,]+/)
          if (a[1] == "") { fk = a[2]; v = a[3] } else { fk = a[1]; v = a[2] }
          if (index(fk, "=") || substr(v, 1, 1) == "=") {
            e = "line " NR ": write \"key value\"; the form \"key = value\"" \
                " is not read"; exit }
          if (tolower(fk) == "data_path") {
            e = "line " NR ": data_path must follow the blank line that" \
                " ends the keyword block"; exit }
          next }
    t == "" { next }
    { nt = 0; n = split($0, a, /[ \t\r]+/)
      for (i = 1; i <= n; i++) if (a[i] != "") b[++nt] = a[i]
      if (tolower(b[1]) != "data_path") {
        e = "line " NR ": " b[1] " follows the blank line that ends the" \
            " keyword block and is never read"; exit }
      if (ln) { e = "line " NR ": a second data_path line"; exit }
      if (nt != 2) { e = "line " NR ": data_path takes exactly one path"
                     exit }
      l = length(b[2]); if (substr(b[2], l, 1) != "/") l++
      if (l > 512) { e = "line " NR ": data_path is longer than 512" \
                         " characters with its trailing /"; exit }
      ln = NR; p = b[2] }
    END { if (e != "") { print e; exit 1 }
          if (ln) print ln, p }' "$1"
}

ig="$(mesh_key_int grid.inp i_grid 1)"; it="$(mesh_key_int grid.inp i_topo 1)"
if [ "$ig" != 2 ] || [ "$it" != 1 ]; then
  echo "ERROR: grid.inp selects i_grid $ig, i_topo $it: it reads no elevation tiles (only i_grid 2, i_topo 1 does)"
  exit 1
fi
dpl="$(mesh_data_path grid.inp)" || {
  echo "ERROR: grid.inp $dpl (grid_generation refuses it)"; exit 1; }
dp="${dpl#* }"
case "$dp" in
  '${WARMX_TERRAIN_GLOBE}'*)
    echo "ERROR: grid.inp names the site key \${WARMX_TERRAIN_GLOBE} as its data_path;"
    echo "       fill it first:  bash $TD fill grid.inp"
    exit 1 ;;
esac
if [ -x ./grid_generation ]; then TM=./grid_generation
elif command -v grid_generation >/dev/null 2>&1; then TM=grid_generation
else echo "ERROR: grid_generation not found (link/copy it into $CASE_DIR or add warmx/src to PATH)"; exit 1; fi

# --- resolve i_dat_type, the store ROOT, and the expected per-type subfolder ---
idt="$(mesh_key_int grid.inp i_dat_type 0)"
if [ -n "$ROOT_OVERRIDE" ]; then ROOT="$ROOT_OVERRIDE"
elif [ -n "${WARMX_TERRAIN_DATA:-}" ]; then ROOT="$WARMX_TERRAIN_DATA"
else ROOT="$SKILL_ROOT/terrain_data"; fi
expected="$(bash "$TD" path "$idt" --store "$ROOT" 2>/dev/null)"

echo "case dir       : $CASE_DIR"
echo "i_dat_type     : $idt"
echo "store root     : $ROOT"
echo "expected subdir: $expected"
echo "data_path (inp): ${dp:-<none>}"
[ -n "${dp:-}" ] || echo "WARN: grid.inp has no data_path -> add, after the blank line that ends the keyword block:  data_path $expected"
if [ -n "${dp:-}" ] && [ -n "$expected" ] && [ "$(readlink -f "$dp" 2>/dev/null)" != "$(readlink -f "$expected" 2>/dev/null)" ]; then
  echo "WARN: data_path ($dp) is not the expected subfolder for i_dat_type=$idt ($expected)."
fi
[ -d "$ROOT" ] || echo "WARN: store $ROOT does not exist yet -> run: bash $TD init"

# --- discovery: run grid_generation once to list required/missing tiles + corners ---
echo
echo "Discovering required tiles for this domain (grid_generation report)..."
TM_OUT="$("$TM" 2>&1)"; tm_rc=$?
echo "$TM_OUT" | grep -iE 'corner|missing|not found|tile|does not exist' | sed 's/^/  /' | head -40
[ "$tm_rc" -eq 0 ] || echo "  (grid_generation exited $tm_rc -- expected when tiles are missing; the list above is what we fetch)"

case "$idt" in
  1)  # NASADEM: hand the grid_generation report to the merged downloader (idempotent)
    echo
    echo "Fetching missing NASADEM tiles via terrain_data.sh (present tiles skipped; ~/.netrc"
    echo "or EARTHDATA_* env auth, non-interactive; the agent never types your password)..."
    printf '%s\n' "$TM_OUT" | bash "$TD" nasadem --store "$ROOT"
    ;;
  -1) echo; echo "SRTM (i_dat_type=-1) is deprecated and has no auto-downloader — fetch .BIL tiles"
      echo "manually from https://earthexplorer.usgs.gov/ into $expected. Prefer NASADEM (1)." ;;
  0)  # GLOBE: whole earth in 16 tiles; report store coverage for this domain
    n="$(ls "$ROOT/globe" 2>/dev/null | grep -cxE "$(echo 'a10g b10g c10g d10g e10g f10g g10g h10g i10g j10g k10g l10g m10g n10g o10g p10g' | tr ' ' '|')")"
    echo
    echo "GLOBE coverage: ${n:-0}/16 tiles in $ROOT/globe"
    miss="$(echo "$TM_OUT" | grep -ioE '[a-p]10g' | sort -u | while read -r t; do [ -e "$ROOT/globe/$t" ] || echo "$t"; done)"
    if [ -n "$miss" ]; then
      echo "Tiles this domain needs that are missing:"; echo "$miss" | sed 's/^/  /'
      echo "Provision them once into the store:  bash $TD globe --from DIR | --download"
    else
      echo "  no missing GLOBE tiles for this domain -- nothing to fetch."
    fi
    ;;
  2)  # custom: user supplies terrain.dat in the custom subfolder
    echo
    if [ -e "$ROOT/custom/terrain.dat" ]; then echo "custom data: terrain.dat present in $ROOT/custom."
    else echo "custom data: drop your terrain.dat (single-precision float, Nx_dat x Ny_dat) into $ROOT/custom"; fi
    ;;
  *) echo "i_dat_type=$idt unrecognized (expected 0 GLOBE, 1 NASADEM, 2 custom, -1 SRTM)";;
esac

echo
echo "Next: build the grid with ocean tolerance ->  $TM -o"
echo "      (a server-absent tile is treated as ocean / elevation 0, not a hard error)."
