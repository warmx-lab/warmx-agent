#!/usr/bin/env bash
# terrain_data.sh — terrain elevation-data provisioning + download for WARM-X (single tool).
#
# Recurring task: provision the shared DEM store of the grid stage's terrain path
# (skill/stages/grid/reference/terrain.md §4). WARM-X keeps DEM elevation data in one
# shared location reused across cases; this manages that store so tiles are provisioned
# ONCE, not per case. The NASADEM downloader (upstream download_nasahgt.sh by Thomas S.
# Lund / NWRA) is the `nasadem` subcommand. Per-case fetching (which depends on the case
# domain) is the sibling fetch_terrain_tiles.sh in this directory, which calls this tool.
#
# The store ROOT is organized into one SUBFOLDER per data set, so different sources never
# mix; each case's grid.inp `data_path` points at the subfolder for its i_dat_type:
#   <root>/globe/    i_dat_type 0  (GLOBE, 16 tiles a10g..p10g)
#   <root>/nasadem/  i_dat_type 1  (NASADEM *.hgt)
#   <root>/srtm/     i_dat_type -1 (SRTM, deprecated; manual download)
#   <root>/custom/   i_dat_type 2  (drop your terrain.dat here)
#
# Subcommands:
#   status                      READ-ONLY readiness, per subfolder. Always exits 0 (advisory):
#                               missing bulk data is never a failure.
#   init                        Create the root + all four subfolders. Idempotent.
#   path <i_dat_type>           Print the data_path subfolder for a data type (for grid.inp).
#   globe --from DIR            Populate globe/ by SYMLINKING an existing 16-tile set (no copy).
#   globe --download            Download the 16 GLOBE tiles from NOAA into globe/ (idempotent).
#   nasadem [TILE...]           Download NASADEM tiles into nasadem/ (idempotent: skips present;
#                               a server-absent tile is treated as ocean, not an error). Tiles
#                               come from args, or stdin (e.g. grid_generation output piped in), or
#                               --list FILE. Auth: ~/.netrc > EARTHDATA_* env > interactive
#                               prompt. The agent NEVER types or stores a password.
#   creds                       Report Earthdata-credential readiness (no secret read/printed).
#   fill [DECK]                 Write the site's GLOBE tile directory, WARMX_TERRAIN_GLOBE, into
#                               a staged terrain deck (default ./grid.inp) whose data_path
#                               names the key: `data_path ${WARMX_TERRAIN_GLOBE}`, the form of every
#                               shipped terrain deck. The line becomes `data_path <dir>/` (one
#                               trailing '/') and no other byte changes; a deck whose data_path
#                               names a directory is left untouched. Refused (exit 1, the deck
#                               unchanged): the key unset or not a directory; a value
#                               grid_generation cannot read (an absolute path of at most 512
#                               plain characters with its trailing '/'); no data_path line, or
#                               a form grid_generation refuses (one inside the keyword block,
#                               a second one, a line after the block that is not one); the key
#                               at an i_dat_type other
#                               than 0; a deck that is a symbolic link or a tracked file of the
#                               repository (fill writes a staged copy, never a committed deck).
#
# Store resolution (no hardcoded paths): --store DIR > $WARMX_TERRAIN_DATA > <skill_root>/terrain_data
# (<skill_root> is the skill/ directory three levels above this script; skill/terrain_data/ is
# ignored by git). WARMX_TERRAIN_DATA and WARMX_TERRAIN_GLOBE are site keys: the environment
# first, else the site file through skill/warmx/scripts/site_env.sh (a copy of this script
# alone reads the environment). The site profile skill/warmx/reference/site-vega.md names
# this site's values. The AMR and verify batteries and the seam gate fill the same key into
# the decks they stage with their own copy of the rule (battery_lib.sh site_terrain_deck()).
#
# State-changing steps: init, globe, nasadem, fill. status/path/creds only read. Run
# provisioning only after you approve it.
#
# Usage:
#   bash terrain_data.sh status
#   bash terrain_data.sh init
#   bash terrain_data.sh path 1                          # -> <root>/nasadem
#   bash terrain_data.sh globe --from /path/to/GLOBE/tiles
#   bash terrain_data.sh nasadem n40w105 n40w106         # or: ./grid_generation | terrain_data.sh nasadem
#   bash terrain_data.sh fill grid.inp                   # in a staged run directory
set -u

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_ROOT="$(cd "$SELF_DIR/../../.." && pwd)"
if [ -f "$SKILL_ROOT/warmx/scripts/site_env.sh" ]; then
  # shellcheck source=../../../warmx/scripts/site_env.sh
  . "$SKILL_ROOT/warmx/scripts/site_env.sh" \
    && warmx_site_load WARMX_TERRAIN_DATA WARMX_TERRAIN_GLOBE
fi
GLOBE_TILES="a10g b10g c10g d10g e10g f10g g10g h10g i10g j10g k10g l10g m10g n10g o10g p10g"
GLOBE_BASE_URL="${GLOBE_BASE_URL:-https://www.ngdc.noaa.gov/mgg/topo/DATATILES/elev}"
NASADEM_BASE_URL="${NASADEM_BASE_URL:-https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/NASADEM_HGT.001}"

ROOT=""
parse_store() {
  local a=("$@"); local i
  for ((i=0; i<${#a[@]}; i++)); do
    [ "${a[$i]}" = "--store" ] && ROOT="${a[$((i+1))]}"
  done
  [ -n "$ROOT" ] || ROOT="${WARMX_TERRAIN_DATA:-$SKILL_ROOT/terrain_data}"
}

subdir_for() {  # i_dat_type -> subfolder name
  case "$1" in 0) echo globe;; 1) echo nasadem;; -1) echo srtm;; 2) echo custom;; *) echo "";; esac
}

globe_count() { ls "$ROOT/globe" 2>/dev/null | grep -cxE "$(echo "$GLOBE_TILES" | tr ' ' '|')"; }

creds_state() {  # never prints the secret itself
  if [ -f "$HOME/.netrc" ] && grep -q 'urs.earthdata.nasa.gov' "$HOME/.netrc" 2>/dev/null; then echo netrc
  elif [ -n "${EARTHDATA_USERNAME:-}${EARTHDATA_TOKEN:-}${EARTHDATA_LOGIN:-}" ]; then echo env
  else echo none; fi
}

# ---- subcommands -----------------------------------------------------------
cmd_path() {
  local d; d="$(subdir_for "${1:-}")"
  [ -n "$d" ] || { echo "usage: terrain_data.sh path <i_dat_type 0|1|2|-1>" >&2; return 2; }
  echo "$ROOT/$d"
}

cmd_init() {
  echo "Provisioning shared terrain store: $ROOT"
  mkdir -p "$ROOT" "$ROOT/globe" "$ROOT/nasadem" "$ROOT/srtm" "$ROOT/custom" \
    || { echo "ERROR: could not create $ROOT subfolders"; return 1; }
  [ -w "$ROOT" ] || { echo "ERROR: $ROOT is not writable"; return 1; }
  echo "  [ OK ] store + subfolders ready: globe/ nasadem/ srtm/ custom/"
  echo "Set each grid.inp data_path to the subfolder for its i_dat_type, e.g.:"
  echo "  i_dat_type 0 -> $ROOT/globe   |  1 -> $ROOT/nasadem   |  2 -> $ROOT/custom"
  return 0
}

cmd_status() {
  echo "WARM-X terrain elevation-data readiness (read-only)"
  echo "=================================================="
  echo "shared store root: $ROOT"
  if [ -d "$ROOT" ]; then
    [ -w "$ROOT" ] && echo "  [ OK ] store exists and is writable" || echo "  [WARN] store exists but is NOT writable"
  else
    echo "  [miss] store does not exist yet  ->  run: terrain_data.sh init"
  fi
  for s in globe nasadem srtm custom; do
    [ -d "$ROOT/$s" ] && echo "  [ OK ] subfolder $s/" || echo "  [miss] subfolder $s/  (run init)"
  done

  echo
  local g; g="$(globe_count)"
  echo "GLOBE   (i_dat_type 0, $ROOT/globe):  ${g:-0} / 16 tiles"
  if [ "${g:-0}" -eq 16 ]; then echo "  [ OK ] whole earth covered (no per-case GLOBE fetch needed)"
  elif [ "${g:-0}" -gt 0 ]; then echo "  [part] complete with: terrain_data.sh globe --from DIR | --download"
  else echo "  [opt ] optional bulk pre-download: terrain_data.sh globe --from DIR | --download"; fi

  local n; n="$(ls "$ROOT/nasadem"/*.hgt 2>/dev/null | wc -l)"
  echo "NASADEM (i_dat_type 1, $ROOT/nasadem):  ${n:-0} *.hgt tile(s) cached (fetched per case)"
  case "$(creds_state)" in
    netrc) echo "  [ OK ] Earthdata credentials present (~/.netrc)";;
    env)   echo "  [ OK ] Earthdata credentials present (environment)";;
    none)  echo "  [opt ] Earthdata credentials not found  ->  run: terrain_data.sh creds";;
  esac

  echo "custom  (i_dat_type 2, $ROOT/custom):  $( [ -e "$ROOT/custom/terrain.dat" ] && echo 'terrain.dat present' || echo 'drop your terrain.dat here' )"

  echo
  printf "downloader tools:"; for t in curl wget unzip gunzip; do command -v "$t" >/dev/null 2>&1 && printf " [%s]" "$t" || printf " [no-%s]" "$t"; done; echo
  echo "--------------------------------------------------------------------"
  echo "NOTE: missing OPTIONAL bulk data is not a failure."
  echo "      Per-case tiles are fetched at run time by stages/grid/scripts/fetch_terrain_tiles.sh."
  return 0
}

cmd_globe() {
  local from="" download=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --from) from="$2"; shift 2 ;;
      --download) download=1; shift ;;
      --store) shift 2 ;;
      *) shift ;;
    esac
  done
  local dest="$ROOT/globe"; mkdir -p "$dest" || { echo "ERROR: could not create $dest"; return 1; }

  if [ -n "$from" ]; then
    echo "Importing 16 GLOBE tiles by symlink from $from -> $dest"
    local miss=0
    for t in $GLOBE_TILES; do
      if [ -e "$dest/$t" ]; then echo "  [skip] $t already present"
      elif [ -e "$from/$t" ]; then ln -s "$from/$t" "$dest/$t" && echo "  [link] $t"
      else echo "  [MISS] $t not in $from"; miss=$((miss+1)); fi
    done
    echo "done; $(globe_count)/16 tiles in $dest"
    [ "$miss" -eq 0 ] || echo "WARNING: $miss tile(s) not found in $from"
    return 0
  fi
  if [ "$download" -eq 1 ]; then
    echo "Downloading 16 GLOBE tiles from $GLOBE_BASE_URL into $dest (~1.9 GB total)"
    command -v curl >/dev/null 2>&1 || { echo "ERROR: curl not found"; return 1; }
    for t in $GLOBE_TILES; do
      if [ -e "$dest/$t" ]; then echo "  [skip] $t present"; continue; fi
      echo "  [get ] $t"
      if curl -fsSL "$GLOBE_BASE_URL/$t.gz" -o "$dest/$t.gz" 2>/dev/null; then
        gunzip -f "$dest/$t.gz" 2>/dev/null && echo "         ok" || echo "         WARN: gunzip failed"
      else
        echo "         WARN: download failed; fetch $t manually from https://www.ngdc.noaa.gov/mgg/topo/gltiles.html"
        rm -f "$dest/$t.gz"
      fi
    done
    echo "done; $(globe_count)/16 tiles in $dest"
    return 0
  fi
  echo "usage: terrain_data.sh globe --from DIR | --download"; return 2
}

# ---- NASADEM (merged from the upstream download_nasahgt.sh; auth made non-interactive) ----
cmd_nasadem() {
  local list_file=""
  local args=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --list) list_file="$2"; shift 2 ;;
      --store) shift 2 ;;
      *) args+=("$1"); shift ;;
    esac
  done
  local dest="$ROOT/nasadem"; mkdir -p "$dest" || { echo "ERROR: could not create $dest"; return 1; }

  # Collect tile basenames (e.g. n40w105) from args, --list, or stdin (grid_generation output).
  local raw=""
  if [ "${#args[@]}" -gt 0 ]; then raw="$(printf '%s\n' "${args[@]}")"
  elif [ -n "$list_file" ]; then raw="$(cat "$list_file")"
  elif [ ! -t 0 ]; then raw="$(cat)"; fi
  local tiles
  tiles="$(printf '%s\n' "$raw" | grep -oiE '[ns][0-9]{2}[ew][0-9]{3}' | tr 'A-Z' 'a-z' | sort -u)"
  if [ -z "$tiles" ]; then
    echo "No NASADEM tiles to fetch (no tile names found in input)."
    return 0
  fi

  # Auth: build a temp netrc from ~/.netrc, else EARTHDATA_* env, else prompt. No secret stored.
  command -v curl >/dev/null 2>&1 || { echo "ERROR: curl not found"; return 1; }
  command -v unzip >/dev/null 2>&1 || { echo "ERROR: unzip not found"; return 1; }
  local NN CJ; NN="$(mktemp)"; CJ="$(mktemp)"; chmod 600 "$NN" "$CJ"
  trap 'rm -f "$NN" "$CJ"' RETURN
  if [ -f "$HOME/.netrc" ] && grep -q 'machine urs.earthdata.nasa.gov' "$HOME/.netrc"; then
    grep 'urs.earthdata.nasa.gov' "$HOME/.netrc" >> "$NN"; echo "Auth: ~/.netrc"
  elif [ -n "${EARTHDATA_USERNAME:-}" ] && [ -n "${EARTHDATA_PASSWORD:-}" ]; then
    echo "machine urs.earthdata.nasa.gov login $EARTHDATA_USERNAME password $EARTHDATA_PASSWORD" >> "$NN"; echo "Auth: EARTHDATA_* env"
  else
    echo "No ~/.netrc or EARTHDATA_* env found — enter your NASA Earthdata login (never stored):"
    local u p; read -r -p "  Username: " u; read -r -s -p "  Password: " p; echo
    echo "machine urs.earthdata.nasa.gov login $u password $p" >> "$NN"
  fi

  local loc zip link rc got=0 skip=0 ocean=0 fail=0
  for loc in $tiles; do
    if [ -e "$dest/$loc.hgt" ]; then echo "  [skip] $loc present"; skip=$((skip+1)); continue; fi
    zip="NASADEM_HGT_$loc.zip"
    link="$NASADEM_BASE_URL/NASADEM_HGT_$loc/$zip"
    if curl -fsSL -b "$CJ" -c "$CJ" --netrc-file "$NN" -o "$dest/$zip" "$link"; then
      if unzip -o -d "$dest" "$dest/$zip" >/dev/null 2>&1; then rm -f "$dest/$zip"; echo "  [get ] $loc"; got=$((got+1))
      else echo "  [FAIL] $loc (unzip)"; rm -f "$dest/$zip"; fail=$((fail+1)); fi
    else
      rc=$?
      rm -f "$dest/$zip"
      if [ "$rc" -eq 22 ]; then echo "  [ocean] $loc (server-absent -> ocean; use grid_generation -o)"; ocean=$((ocean+1))
      else echo "  [FAIL] $loc (curl rc=$rc -- credentials? or app not authorized in your Earthdata profile)"; fail=$((fail+1)); fi
    fi
  done
  echo "NASADEM: $got fetched, $skip already present, $ocean ocean, $fail failed -> $dest"
  [ "$fail" -eq 0 ]
}

cmd_creds() {
  echo "Earthdata credential check (NASADEM downloads) — no secrets are read or printed."
  case "$(creds_state)" in
    netrc) echo "  [ OK ] ~/.netrc has a 'urs.earthdata.nasa.gov' entry.";;
    env)   echo "  [ OK ] Earthdata credentials are present in the environment.";;
    none)
      echo "  [miss] No Earthdata credentials found."
      echo "  Configure them yourself (the agent must NEVER type or store your password):"
      echo "    1. Free account: https://urs.earthdata.nasa.gov/users/new"
      echo "    2. Add to ~/.netrc (then chmod 600 ~/.netrc):"
      echo "         machine urs.earthdata.nasa.gov login <YOUR_USER> password <YOUR_PASS>"
      echo "  Also authorize 'LP DAAC Data Pool' in your Earthdata profile (Applications)."
      echo "  Otherwise terrain_data.sh nasadem prompts once at download time.";;
  esac
  return 0
}

# ---- fill: the site's GLOBE tile directory into a staged deck --------------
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

GLOBE_KEY='${WARMX_TERRAIN_GLOBE}'
fill_refuse() { echo "terrain_data.sh fill: $*" >&2; return 1; }

cmd_fill() {
  local f="" v t g tmp rc dp
  while [ $# -gt 0 ]; do
    case "$1" in
      --store) shift; [ $# -gt 0 ] && shift ;;
      *) [ -z "$f" ] || { echo "usage: terrain_data.sh fill [DECK]" >&2; return 2; }
         f="$1"; shift ;;
    esac
  done
  f="${f:-grid.inp}"
  [ -L "$f" ] && { fill_refuse "$f is a symbolic link: stage the deck by copy, so that" \
                     "nothing writes through the link"; return 1; }
  [ -f "$f" ] || { fill_refuse "no terrain deck $f (run it in the staged run directory," \
                     "or name the deck)"; return 1; }
  if git -C "$(dirname "$f")" ls-files --error-unmatch -- "$(basename "$f")" \
       >/dev/null 2>&1; then
    fill_refuse "$f is a tracked file of the repository: fill the staged copy in the" \
                "run directory, never the committed deck"; return 1
  fi
  # the data_path line follows the blank line that ends the keyword block
  # (grid_keys.f gkey_prescan(); one such line is admitted)
  dp=$(mesh_data_path "$f") || { fill_refuse "$f $dp (grid_generation refuses it)"
                                 return 1; }
  [ -n "$dp" ] || { fill_refuse "$f carries no data_path line naming a path"; return 1; }
  v=${dp#* }
  case "$v" in
    "$GLOBE_KEY"|"$GLOBE_KEY/") ;;
    *) echo "fill: $f names data_path $v; left untouched"
       [ -d "$v" ] || echo "WARN: $v names no directory on this host"
       return 0 ;;
  esac
  t=$(mesh_key_int "$f" i_dat_type 0)
  [ "$t" = 0 ] || { fill_refuse "$f names WARMX_TERRAIN_GLOBE at i_dat_type $t; the key" \
                      "names the GLOBE tiles (i_dat_type 0) alone"; return 1; }
  g="${WARMX_TERRAIN_GLOBE:-}"
  [ -n "$g" ] || { fill_refuse "WARMX_TERRAIN_GLOBE is unset: set it to the site's GLOBE" \
                     "tile directory in the site file (skill/warmx/reference/site-template.env)" \
                     "or the environment"; return 1; }
  g="${g%/}/"
  if ! [[ $g =~ ^/[A-Za-z0-9_./+-]*$ ]] || [ ${#g} -gt 512 ]; then
    fill_refuse "WARMX_TERRAIN_GLOBE='$g' is not an absolute path of at most 512 plain" \
                "characters (grid_generation reads a data_path of at most 512 characters" \
                "with its trailing /)"; return 1
  fi
  [ -d "$g" ] || { fill_refuse "WARMX_TERRAIN_GLOBE names no directory ($g)"; return 1; }
  tmp="$f.fill.$$"
  LC_ALL=C awk -v n="${dp%% *}" -v g="$g" 'NR == n { print "data_path " g; next }
                                          { print }' "$f" > "$tmp" && cat "$tmp" > "$f"
  rc=$?
  rm -f "$tmp"
  [ "$rc" -eq 0 ] || { fill_refuse "cannot write $f"; return 1; }
  echo "fill: $f data_path $g (WARMX_TERRAIN_GLOBE)"
}

# ---- dispatch --------------------------------------------------------------
sub="${1:-}"; shift || true
parse_store "$@"
case "$sub" in
  status)  cmd_status ;;
  init)    cmd_init ;;
  path)    cmd_path "$@" ;;
  globe)   cmd_globe "$@" ;;
  nasadem) cmd_nasadem "$@" ;;
  creds)   cmd_creds ;;
  fill)    cmd_fill "$@" ;;
  *)
    echo "usage: terrain_data.sh {status|init|path <idt>|globe --from DIR|--download|nasadem [tiles]|creds|fill [DECK]} [--store DIR]"
    exit 2 ;;
esac
