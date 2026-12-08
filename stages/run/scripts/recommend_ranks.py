#!/usr/bin/env python3
"""Recommend an MPI rank count for a WARM-X run based on Nz.

WARM-X decomposes the domain across MPI ranks along z. If the rank count
passed to ``mpirun -np N`` does not evenly divide Nz, the work is split
unevenly across ranks and the run load-imbalances SILENTLY -- there is no
warning or error, just degraded throughput. This helper reads Nz (and Ny)
from a warmx.inp file and recommends the largest divisor of Nz that is at
or below the detected (or overridden) core count, so the launch divides
cleanly.

Usage:
    recommend_ranks.py [path-to-warmx.inp]      # default ./warmx.inp
    recommend_ranks.py --cores N [path]         # override the core cap

The warmx.inp format is "keyword value ..." per line; a '#' in column 1
marks a comment line; keywords are matched case-insensitively. Only Nz
and Ny are read here.

Exit status: 0 on success, non-zero on error (e.g. Nz not found).

SCOPE: this tool reasons from Nz divisibility alone, which is the
right rule for UNZONED decks at the historical (i_pencil_ion = 0)
layout.  On a zoned deck, or on any deck arming the ion-band
cost-model partitioner (i_pencil_ion 1, issues #150/#276/#281), the
solver places non-uniform z pencils and the divisibility rule does
not apply -- use check_decomp.py zones --i-pencil-ion 1 (which
reproduces the solver's exact partition) and estimate_mem instead.
On a chain that has calibrated its band weight (issue #332) the two
instruments differ: estimate_mem runs the solver's own pre-read of the
calibration record in the restart header, so it sizes the layout the
leg will actually run and names the weight source it resolved, while
check_decomp.py reads the deck alone and previews the FALLBACK layout
-- pass it the weight the run's own layout echo reports
(--w-pencil-ion, or --from-echo <run.log>) to preview the layout that
chain will actually take.
"""

import argparse
import os
import platform
import subprocess
import sys


def parse_inp(path):
    """Parse a warmx.inp file into a dict of lower-cased keyword -> value (str).

    Rules:
      - A '#' in column 1 (the first character) marks a full-line comment.
      - Blank lines are skipped.
      - Each remaining line is "keyword value ..."; only the first two
        whitespace-separated tokens matter (keyword, value).
      - Keywords are stored lower-cased so lookups are case-insensitive.
      - The first occurrence of a keyword wins.
    """
    values = {}
    with open(path, "r") as handle:
        for raw in handle:
            if raw and raw[0] == "#":
                continue
            line = raw.strip()
            if not line:
                continue
            tokens = line.split()
            if len(tokens) < 2:
                continue
            keyword = tokens[0].lower()
            if keyword not in values:
                values[keyword] = tokens[1]
    return values


# param_reader.f read_params(): a trailing lower-case c/k/m on a value token
# multiplies it by 10^2 / 10^3 / 10^6.
_MAGNITUDE = {"c": 100, "k": 1000, "m": 1000000}


def get_int(values, keyword):
    """Return the integer value for keyword, or None if absent/non-integer.

    Carries the param_reader magnitude grammar, so `Nz 1k` reads as 1000 here
    exactly as it does in the solver.
    """
    raw = values.get(keyword.lower())
    if raw is None:
        return None
    mult = _MAGNITUDE.get(raw[-1:], 1)
    if mult != 1:
        raw = raw[:-1]
    try:
        return int(float(raw) * mult)
    except ValueError:
        return None


def get_float(values, keyword):
    """Return the real value for keyword, or None if absent/non-numeric,
    with get_int's magnitude grammar and a Fortran d exponent read as e."""
    raw = values.get(keyword.lower())
    if raw is None:
        return None
    mult = _MAGNITUDE.get(raw[-1:], 1)
    if mult != 1:
        raw = raw[:-1]
    try:
        return float(raw.replace("d", "e").replace("D", "e")) * mult
    except ValueError:
        return None


def detect_cores():
    """Return the physical core count.

    On Darwin (macOS) prefer 'sysctl -n hw.physicalcpu'; otherwise fall back
    to os.cpu_count(). Returns a positive int, or 1 if nothing can be found.
    """
    if platform.system() == "Darwin":
        try:
            out = subprocess.check_output(
                ["sysctl", "-n", "hw.physicalcpu"],
                stderr=subprocess.DEVNULL,
            )
            cores = int(out.strip())
            if cores > 0:
                return cores
        except (OSError, ValueError, subprocess.CalledProcessError):
            pass
    cores = os.cpu_count()
    if cores and cores > 0:
        return cores
    return 1


def divisors(n):
    """Return the sorted list of positive divisors of n."""
    result = set()
    i = 1
    while i * i <= n:
        if n % i == 0:
            result.add(i)
            result.add(n // i)
        i += 1
    return sorted(result)


def largest_divisor_at_most(n, cap):
    """Return the largest divisor of n that is <= cap (always >= 1)."""
    best = 1
    for d in divisors(n):
        if d <= cap:
            best = d
        else:
            break
    return best


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Recommend an MPI rank count for WARM-X: the largest divisor of "
            "Nz that fits within the core count, so -np divides Nz cleanly."
        )
    )
    parser.add_argument(
        "inp",
        nargs="?",
        default="warmx.inp",
        help="path to warmx.inp (default: ./warmx.inp)",
    )
    parser.add_argument(
        "--cores",
        type=int,
        default=None,
        metavar="N",
        help="override the detected core count used as the rank cap",
    )
    args = parser.parse_args()

    if not os.path.isfile(args.inp):
        sys.stderr.write("error: warmx.inp not found: {}\n".format(args.inp))
        return 2

    try:
        values = parse_inp(args.inp)
    except OSError as exc:
        sys.stderr.write("error: cannot read {}: {}\n".format(args.inp, exc))
        return 2

    nz = get_int(values, "nz")
    ny = get_int(values, "ny")

    if nz is None:
        sys.stderr.write("error: integer Nz not found in {}\n".format(args.inp))
        return 1
    if nz <= 0:
        sys.stderr.write(
            "error: Nz must be a positive integer (got {})\n".format(nz)
        )
        return 1

    if args.cores is not None:
        if args.cores <= 0:
            sys.stderr.write(
                "error: --cores must be a positive integer (got {})\n".format(
                    args.cores
                )
            )
            return 2
        cap = args.cores
        cap_source = "--cores override"
    else:
        cap = detect_cores()
        cap_source = "detected"

    recommended = largest_divisor_at_most(nz, cap)
    all_divs = divisors(nz)
    valid_divs = [d for d in all_divs if d <= cap]

    print("WARM-X MPI rank recommendation")
    print("  input file        : {}".format(os.path.abspath(args.inp)))
    print("  Nz                : {}".format(nz))
    print("  Ny                : {}".format(ny if ny is not None else "not found"))
    print("  core cap          : {} ({})".format(cap, cap_source))
    print("  recommended -np   : {}".format(recommended))
    print("  mpirun command    : mpirun -np {} ./warmx".format(recommended))
    print(
        "  divisors of Nz    : {}".format(", ".join(str(d) for d in all_divs))
    )
    print(
        "  valid -np (<= cap): {}".format(", ".join(str(d) for d in valid_divs))
    )

    # Decomposition note: Ny == 1 is a 2-D (slab) case decomposed along z.
    if ny == 1:
        print(
            "  decomposition     : Ny=1 -> 2-D slab case; ranks decompose "
            "along z (each rank owns Nz/-np planes)."
        )
    else:
        print(
            "  decomposition     : ranks decompose along z (each rank owns "
            "Nz/-np planes); -np must divide Nz={}.".format(nz)
        )

    # If the core cap does not itself divide Nz, the recommendation snapped
    # down to the nearest divisor; call that out so it is not a surprise.
    if nz % cap != 0:
        print(
            "  note              : {} core cap {} does not divide Nz={}; "
            "snapped down to {} (the largest divisor <= {}).".format(
                cap_source, cap, nz, recommended, cap
            )
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
