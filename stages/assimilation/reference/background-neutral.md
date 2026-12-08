# background.neutral: the specification

Recurring task: a reader or a writer of `background.neutral` is written or changed, a file is built by hand or by a
tool, or a refusal of the file is to be understood. This page is the one statement of the file: its two forms, their
grammar, units and byte layout, what the solver takes from them and derives, and every stop. The readers are the
module `neutral_file` of the solver (and the tools that link it) and
[`wind_file.py`](../scripts/wind_file.py); both follow this page, and the corpus under
[`tests/fixtures/neutral/`](../tests/fixtures/neutral/README.md) holds a known-value file of each form and layout
and one malformed file per stop.

Contents: [The two forms](#the-two-forms) · [Text, lines and characters](#text-lines-and-characters) ·
[Tags, order and names lines](#tags-order-and-names-lines) · [Numbers](#numbers) · [#provenance](#provenance) ·
[#gravity](#gravity) · [#composition](#composition) · [The column form](#the-column-form) ·
[The lattice form](#the-lattice-form) · [Units, datum and time reference](#units-datum-and-time-reference) ·
[What the solver takes and derives](#what-the-solver-takes-and-derives) · [Validity rules](#validity-rules) ·
[Stops](#stops) · [Where the readers run](#where-the-readers-run) ·
[What the file does not hold](#what-the-file-does-not-hold) ·
[Writers](#writers) · [Choices of this specification](#choices-of-this-specification)

## The two forms

Every run that builds an atmospheric background reads it from the file `background.neutral` in its run directory.
Line 1 states the form, and the form selects the engine:

| Form | Line 1 (exact text) | What follows | Engine |
|---|---|---|---|
| column | `#neutral column` | a text preamble and the column blocks; the whole file is text | the one-dimensional column of `set_bak_prof.f set_bak_prof()` and `background_frames.f bak_frames_read()` |
| lattice | `#neutral lattice hdr=dddddddd` | a text preamble, a 240-byte block, then a binary body | the four-dimensional lattice of `read_background_wind.f read_background_wind()` and `background_interp.f interp_background()` |

Whether a background is static or time-dependent is read from the file: a column file with a `#records` block of
two or more records, or a lattice with `Ntwind` above 1, is time-dependent. The line-1 word pair is the version of
the format: a change of meaning of any part of either form takes a new line-1 text.

The solver reads the file on the root rank and broadcasts what it read. A stop of the reader or of the background
build ends every rank before the first step. Programs that build no background need no file.

## Text, lines and characters

The text of a file is the whole column file, and the header of a lattice (bytes 1 to `hdr`). In it:

- A line is a run of bytes ended by a line feed (LF, byte 10). The column file ends with the LF of its last line,
  and no byte follows it. Bytes after the last LF form a final unterminated line, numbered as the next line; the
  `eol` stop is located there.
- Every byte of the text is printable ASCII (32 to 126) or LF. A carriage return (13) and a tab (9) are each a stop
  of their own; any other byte outside that set is a stop. The byte rules read the first 512 bytes of a line; the
  first byte there that breaks one names the rule. The 240-byte block of a lattice is text for these rules: all its
  240 bytes are read before its form rule, a byte located at line L + m, with L the block's first line and m the
  count of LFs before the byte within the block, at most 2 (so a byte of the blank padding is located at the block's
  third line).
- A line holds at most 512 bytes before its LF; this rule follows the byte rules of the line.
- No line is blank: a line that is empty or holds only blanks is a stop, wherever it stands, the end of the file
  included.
- Inside a line, tokens are separated by one or more blanks (32). Leading blanks are admitted on a row; trailing
  blanks on every line except line 1, which holds exactly its text (a trailing blank on line 1 is a `line1` stop); a
  tag line opens at byte 1 of its line.
- Lines are numbered from 1 at the first byte of the file. In a lattice the numbering runs through the preamble and
  the three lines of the 240-byte block.

## Tags, order and names lines

A line whose first byte is `#` is one of three kinds:

- A **tag line**: `#` followed at once by a tag word (no blank between them), the word ending at a blank or at the
  LF. The tag words are `neutral`, `provenance`, `gravity`, `composition`, `static`, `records` and `t`, written in
  lower case.
- A **names line**: `#` followed by a blank, then the names of the block's columns. A names line stands only on the
  line after a block tag (`#composition`, `#static`, `#records`); it is required there. When the text, or a
  lattice preamble, ends at a block tag, the missing names line is a `names` stop located at the tag line.
- Inside the lattice's 240-byte block, the block's own three lines (see [the lattice form](#the-lattice-form)),
  which the tag grammar does not read; the byte rules read all 240 bytes of the block.

Any other line that opens with `#` is a stop. Two rules divide the misplaced and the unknown lines:

- `tag`: a `#` line that is not a tag of the form (an unknown word, a word in the wrong case, `# provenance` with a
  blank, `#static`, `#records` or `#t` in a lattice preamble), a names line where none stands, or `#t` outside
  `#records`.
- `order`: a tag of the form that stands after a later tag of the table below, or a second time (`#t` excepted).

A line that does not open with `#` is a row; it stands only among the rows of a block.

The tags, in the one order they take; each stands at most once, except `#t`:

| Tag line | Form | Required | Followed by |
|---|---|---|---|
| `#neutral column` or `#neutral lattice hdr=dddddddd` | both | yes, line 1 | the preamble |
| `#provenance key=value ...` | both | no | the next tag |
| `#gravity g0=<number> reff=<number>` or `#gravity g0=0` | both | no | the next tag |
| `#composition` | both | yes | its names line and one or more rows |
| `#static` | column | see the layouts | its names line and two or more rows |
| `#records N` | column | see the layouts | its names line and exactly N `#t` blocks; the last block of the file |
| `#t <time>` | column, inside `#records` | one per record | two or more rows |

A tag line carries exactly the tokens shown: `#composition` and `#static` none, `#records` one count (decimal
digits, leading zeros admitted, value at least 1), `#t` one number, `#provenance` and `#gravity` at least one (a
`#provenance` or `#gravity` line with no token is a `tag-args` stop). A count of more than nine significant digits
exceeds every block count a file can hold, and is refused by `count` at the end of the text like any count above
the blocks that follow. In the lattice the preamble ends with the rows of `#composition`: `#static`, `#records` and
`#t` are not admitted there.

The names lines, compared token by token after the `#` and case-sensitive (the spacing between the tokens is free):

| Block | Names | Columns of each row |
|---|---|---|
| `#composition` | `z gamma R` | height, ratio of specific heats, specific gas constant |
| `#static` | `z u v` or `z u v T` | height, the two wind components[, temperature] |
| `#records` | `z T` or `z T u v` | height, temperature[, the two wind components] |

Each row of a block holds exactly as many tokens as its names line names.

## Numbers

Every value of a row, of a `#t` line, of `#gravity` and of the numeric `#provenance` keys (`f107`, `f107a`, `ap`,
`lat`, `lon`; the value of a `key=value` token is the text after its first `=`, an empty value included) is one
token of the form

```
[+-]? ( digits [ . digits? ] | . digits ) ( [eE] [+-]? digits )?
```

so `287.0`, `287.`, `.5`, `-2E+3`, `+1.4015e+0` and `3` are numbers. A token names the IEEE-754 binary64 value
nearest its decimal value (ties to the even significand); the default REAL of the solver and the Python `float` hold
that value. A token that is not a number is refused, and classed by the first of these tests it meets, in this
order:

1. it holds a comma, such as `12,75` (`comma`);
2. it holds a slash (`slash`);
3. it holds an asterisk, such as the repeat count `3*1.0` (`asterisk`);
4. it is of the number form with `D` or `d` in place of `e`, such as `2.955D+02` (`d-exponent`);
5. it is `NaN`, `Inf` or `Infinity` with an optional sign in any letter case, or a number whose value rounds beyond
   the largest binary64, such as `9.5e999` (`finite`);
6. anything else, such as `3.5x`, `1.2.3`, `1.0+5`, `nand`, `1.0d` or an empty value (`number`); and a token of the
   number form whose decimal value is nonzero and of magnitude below 2⁻¹⁰²², the smallest normal binary64, such as
   `1.0e-310` or `1e-400` (`number`).

The subnormal test of class 6 is made on the token's decimal value, before any conversion to binary64, so that no
reader converts a subnormal; a zero in any spelling (`0e-400`, `0e-99999999999999999999999`) is a number. The test and
the test of class 5 are exact for every token: no significant digit is dropped (a token of 56 digits just above 2⁻¹⁰²²
is admitted, one just below is a `number` stop), and an exponent of any length is read, one beyond ±999999999 being
held at that bound, which leaves the class unchanged (`1e-9999999999` is `number`, `1e1000000` is `finite`). Within
one line the tokens are classed from the left, each before the rule its value then meets.

## #provenance

`#provenance` states the epoch and the space weather the composition table was formed for. It holds one or more
`key=value` tokens, each key at most once, in any order:

| Key | Value | Read by the solver |
|---|---|---|
| `when` | `YYYY-MM-DDThh:mm`, sixteen characters: a UTC time on the proleptic Gregorian calendar, month 01 to 12, day 01 to 31, hour 00 to 23, minute 00 to 59 | yes: the composition epoch, compared with the deck's `iono_date` (a WARNING on another date) and `ut0_iono` (a WARNING beyond 30 minutes) when `i_ionosphere >= 1` |
| `f107` | number | yes: compared with the deck's `f107` (a WARNING) when `i_ionosphere >= 1` |
| `f107a` | number | yes: compared with the deck's `f107a` (a WARNING) when `i_ionosphere >= 1` |
| `ap` | number | no (recorded) |
| `lat` | number, degrees north | no (recorded) |
| `lon` | number, degrees east | no (recorded) |

The tokens are read from the left, each in the order: its form `key=value` (a token without `=` is a `provenance`
stop), its key (another key, or a key that stands a second time, is a `provenance` stop), then its value. A `when=`
value outside its syntax or its field ranges is a `provenance` stop; `when=` is a record of the epoch, not a clock,
and is checked by the field ranges of the table only (a date such as `2023-02-30` is admitted). The value of
`f107`, `f107a`, `ap`, `lat` and `lon` takes the classes of [Numbers](#numbers): a value that is not a number is a
stop of its class (`comma`, ..., `number`), never `provenance`. On a lattice, `#provenance` is the composition's
epoch; the frame-1 epoch of the lattice is the 240-byte block's own `when=` and `f107=` (they differ on a reanalysis
lattice and stay separate).

## #gravity

`#gravity` states the law g(z) of the column's and the lattice's gravity. Three laws:

| Statement | Law | g(z) [m s⁻²] | Geopotential Φ(z) [m² s⁻²] |
|---|---|---|---|
| no `#gravity` line | default | GM/(R_grav + z)², GM = 3.986019E+14 m³ s⁻², R_grav the deck key | GM z/(R_grav (R_grav + z)) |
| `#gravity g0=<g0> reff=<reff>` | stated | g0 (reff/(reff + z))² | g0 reff z/(reff + z) |
| `#gravity g0=0` | zero | 0 exactly | 0 exactly |

(`set_atmos.f bak_gravity()`, `set_atmos.f bak_geopot()`; z is the height of [the datum](#units-datum-and-time-reference).)
A stated law takes 1 ≤ g0 ≤ 100 and 1e6 < reff ≤ 1e30 (m); a very large reff states uniform gravity g0. The tokens
are `g0=` then `reff=`, in that order. The zero law is a `g0=` whose value is zero, in any spelling (`0`, `0.0`,
`-0`, `0e0`); writers write `g0=0`. The line is read token by token, and the first rule broken is reported:

1. the first token opens with `g0=` (`gravity` otherwise); the text after it is a number (the classes of
   [Numbers](#numbers), an empty value being `number`);
2. a zero `g0` followed by any token, or a non-zero `g0` followed by none, is `g0-reff`;
3. a non-zero `g0` lies in its range (`g0-range`);
4. the second token opens with `reff=` (`gravity` otherwise); the text after it is a number (the classes of
   [Numbers](#numbers)) and lies in its range (`reff-range`);
5. no third token stands (`gravity`).

So `#gravity g0=0 reff=abc` is `g0-reff`, whatever follows `g0=0`, and `#gravity g0=NaN` is `finite`.

Under the zero law the static column is written directly (p = po, ρ = po/(R T) at every row). A records column
under the zero law is written the same way for every record (p = po, ρ = po/(R T) at every row). The deck check
refuses `i_ionosphere >= 1` under the zero law (the ion seed divides by g).

## #composition

`#composition` states the gas: γ(z) and R(z) [J kg⁻¹ K⁻¹], functions of height alone, the same at every horizontal
position and every time. Its rows are `z gamma R`, z strictly increasing, γ > 1 and R > 0.

- **One row**: a constant gas. γ(z) = γ₁ and R(z) = R₁ at every height, bit for bit the values of the row, with zero
  derivatives; the row's height adds no node to the quadrature of the hydrostatic column.
- **Two or more rows**: the natural cubic spline through the table's own nodes (second derivative zero at both
  ends), fitted by `spline_subs.f spline()` with both end flags 0 and both end parameters 0.0 and evaluated by
  `spline_subs.f splint()`, as `atmos_master.f am_gas()` calls them; beyond the end nodes the end cubic is extended.
  Every reader returns the bits these two routines return, computed in binary64 with one rounding per operation, in
  the order below (no fused multiply-add, no reassociation). With two rows the spline is the straight line through
  them in exact arithmetic only: between the nodes the computed value may differ from the line, and from the common
  value of a two-row table of equal rows, in the last bits (1.4 and 287.0 return 1.4000000000000001 and
  287.00000000000006 at a height between their nodes).
- **Coverage**: a table of two or more rows whose γ or R rows name more than one binary64 value reaches both faces
  of the domain: z₁ ≤ z_b + 10⁻⁴ |z_b| and z_N ≥ z_t − 10⁻⁴ |z_t|, with z_b = `zg(1)` and z_t = `zg(Nz+1)` the
  bottom and top faces of the column ladder (the reference heights on a terrain mesh, `i_grid` 2). Otherwise the
  background build stops. A table of equal rows is constant and exempt.

The fit and the evaluation, for nodes z₁ < ... < z_N (N ≥ 2) and values y₁ ... y_N of γ or of R (each line one
statement of `spline_subs.f`; c6 = 1/6 and every quotient and product rounded to binary64):

```
fit (spline and tridag):
  for i = 2 .. N-1:  dm = z(i) - z(i-1);  d0 = z(i+1) - z(i)
                     a(i) = c6*dm;  c(i) = c6*d0;  b(i) = 2*(a(i) + c(i))
                     r(i) = (y(i+1) - y(i))/d0 - (y(i) - y(i-1))/dm
  a(1) = 0;  b(1) = 1;  c(1) = -0;  r(1) = 0;   a(N) = -0;  b(N) = 1;  c(N) = 0;  r(N) = 0
  q = 1/b(1);  u(1) = r(1)*q
  for i = 2 .. N:    w(i) = c(i-1)*q;  q = 1/(b(i) - a(i)*w(i));  u(i) = (r(i) - a(i)*u(i-1))*q
  s(N) = u(N);  for i = N-1 .. 1:  s(i) = u(i) - w(i+1)*s(i+1)
evaluation at z (splint):
  if z < z(1): lo = 1, hi = 2
  else: lo = 1, hi = N; while hi - lo > 1: k = (hi + lo) div 2; if z(k) > z: hi = k else lo = k
  h = z(hi) - z(lo);  f1 = h/6;  f2 = h*f1;  f3 = 1/h
  A = (z(hi) - z)*f3;  B = (z - z(lo))*f3
  C = ((A*A)*A - A)*f2;  D = ((B*B)*B - B)*f2
  y = ((A*y(lo) + B*y(hi)) + C*s(lo)) + D*s(hi);  if |y| < 1e-16: y = 0
```

A height equal to a node takes that node as `lo`. The rows i = 1 and N of the fit's loop in `spline()`, computed
there with periodic neighbours, are overwritten by the end conditions and do not enter the result.

## The column form

The whole file is text. After the preamble (`#provenance`, `#gravity`, `#composition`) it holds `#static`,
`#records` or both, in that order.

**Layouts.** T is stated exactly once, and (u, v) exactly once. That admits three layouts:

| Layout | `#static` names | `#records` names | Background |
|---|---|---|---|
| static u v T | `z u v T` | (no block) | static |
| static u v, T records | `z u v` | `z T` | T time-dependent (static when N = 1) |
| T, u and v records | (no block) | `z T u v` | T, u and v time-dependent (static when N = 1) |

T or (u, v) stated twice is a stop at the names line of `#records` that states it the second time; T or (u, v) not
stated is a stop at the last line of the file.

**#static.** Two or more rows, z strictly increasing. The heights are evaluated by the deck's `i_spline` (1: the
linear segments; 3: the natural cubic spline, `atmos_master.f am_col_val()`): below the first node the first
segment (at `i_spline` 1) or the first chord (at `i_spline` 3) is continued, with a WARNING when the lowest row of
the column lies below it; the last node reaches the top face, z_N ≥ z_t − 10⁻⁴ |z_t|, or the build stops. Above the
last node (the ghost rows over the top face) the last segment (`i_spline` 1) or the end cubic (`i_spline` 3) is
continued. The deck's `rot_coords` (degrees) rotates the static (u, v) by the angle r = `rot_coords` π/180
(u' = u cos r − v sin r, v' = v cos r + u sin r).

**#records N.** N `#t <time>` blocks follow the names line, and the file ends with the last row of the last one.
Each block holds two or more rows, z strictly increasing; the times increase strictly from block to block; each
block reaches both faces (z₁ ≤ z_b + 10⁻⁴ |z_b| and z_N ≥ z_t − 10⁻⁴ |z_t|), or the build stops. The record
heights need not agree between records. Within a record the interpolant of `#static` is used (by `i_spline`),
extrapolated beyond the record's end nodes for the ghost rows. Record winds are not rotated by `rot_coords`.

**The records clock.** A `#t` time is model time in seconds, on the run's own clock (the clock of the deck's
`t_initial` and of the run's history). At model time t the background is the linear interpolant in time of the two
records that bracket t, weight (t − t_a)/(t_b − t_a); at or before the first time it is the first record, at or
after the last time the last record (`background_frames.f bak_frames_bracket()`). N = 1 holds its one record at
every time. The derived header rows `To` and `rho_o` are record 1's, whatever the deck's `t_initial`.

## The lattice form

A lattice is a text header of `hdr` bytes followed by a binary body:

```
bytes 1 .. hdr-240        the preamble: line 1, [#provenance], [#gravity], #composition with its rows
bytes hdr-239 .. hdr      the 240-byte block
bytes hdr+1 .. end        the body: the explicit axes, then the frames
```

**Line 1 and hdr.** Line 1 is `#neutral lattice hdr=` followed by exactly eight decimal digits and LF (30 bytes).
`hdr` is the byte count of the whole text header, preamble and block. The scan of the preamble ends at byte
`hdr − 240`, which is the LF of the last composition row; byte `hdr − 239` is the `#` that opens the block. A `hdr`
for which either fails, or that exceeds the file's size, is a stop.

**The 240-byte block.** Three lines, each opening with `#` and ended by LF, followed by blanks to byte 240 (none
when the three lines fill it). It is handed alone to `wind_header.f wind_header()`, so the preamble cannot shadow its
tokens. Its reading rule (`wind_header.f get_value()`), on the block lower-cased (A-Z to a-z), positions 1 to 240:

1. Find the first occurrence p of the token name. If there is none, the value (both values of a pair) is 0.
2. Let e = p + length(name) − 1, s = e + 5, and `stop` the smaller of 240 and the first positions, searched in
   positions s + 1 to 240, of the strings `range` and `=`.
3. The first value is the run of characters of the set `0123456789.-` that starts at the first such character in
   positions e + 1 to `stop`, and continues while the characters belong to the set; with no such character the
   value is 0. A pair reads its second value the same way, from the character after the first run to `stop`.
4. A run is read as a number; a run that is not of the form `-? ( digits [ . digits? ] | . digits )` is a
   `block-number` stop.

The tokens read this way, and their rules, in the order in which they are read and checked:

| Token name | Value | Unit | Rule |
|---|---|---|---|
| `nxwind`, `nywind`, `nzwind`, `ntwind` | Nx, Ny, Nz, Nt | count | a run of decimal digits only (leading zeros admitted; `3.0` and `-3` are refused) of value from 1 to 2³¹ − 1 = 2147483647; Nz ≥ 2 (`dims`) |
| `time` (pair) | t0, t1 | hours | with Nt > 1: t1 ≠ 0 and t1 > t0, an absent pair reading 0, 0 (`time-range`) |
| `pressure` | pressure flag | 1 | the body carries a p block in every frame (`pressure-flag`) |
| `x_range`, `y_range`, `z_range` (pairs) | x0, x1; y0, y1; z0, z1 | degrees (i_grid < 0) or km (i_grid > 0) for x and y; km for z | read here; the bounds below once i_grid is read |
| `grid` | i_grid | −3..−1, 1..3 | negative: a latitude-longitude lattice; magnitude: [the datum](#units-datum-and-time-reference) (`grid`) |
| (after `grid`) `x_range`, then `y_range` | | | on a latitude-longitude lattice, for an axis with more than one node: −180 ≤ x0 ≤ 180, −180 ≤ x1 ≤ 360, −90 ≤ y0, y1 ≤ 90, read before the date-line raise (`latlon`) |

Each token is read (its runs, `block-number`) and then checked by its rule before the next token is read, so a
block with two violations names the first in this order (`i_pressure = 2` with `i_grid = 5` is `pressure-flag`). A
stop of a token is located at the line that holds the first character of its first occurrence; an absent token
(read 0) at the block's first line. Before the tokens, the block's 240 bytes pass the byte rules of
[the text](#text-lines-and-characters) and then the form rule `block` (located at the block's first line); no
other rule of a line (`length`, `blank`, the tag and names grammar) applies to the block's three lines.

On a latitude-longitude lattice with Nx > 1 and x0 > x1, x1 is raised by 360 (a range across the date line). The
block's `when=` and `f107=` (`wind_header.f wind_prov_parse_check()`) are the frame-1 epoch and its F10.7, read from
the lower-cased block at the first occurrence of each token. `when=` is read as five integer fields at fixed offsets
after the token: characters 1-4, 6-7, 9-10, 12-13 and 15-16 after `when=` are the year, month, day, hour and minute.
The separator characters and the field ranges are not read, and blanks inside a field are ignored: a field reads when,
its blanks removed, it is empty (read 0) or an optional sign followed by at least one decimal digit. A field that does
not read (a sign alone such as `+` or ` -` included), or a token whose last field would pass byte 240, makes `when=`
absent. A `when=` that reads is held as the date 10000 year + 100 month + day and the UT seconds 3600 hour + 60
minute, whatever the values of the fields (`0000-00-00T00:00` is the date 0 at 0 s, `T+1:-5` is 3300 s), and a reader
that prints it prints it whenever it reads. `f107=` is one number token: it starts at the character after `f107=` and
ends before the first blank, LF, comma or slash, or at byte 240. It is adopted when it has the form of
[Numbers](#numbers) with `d` admitted in place of `e` (the block is lower-cased, and is today's bytes), a leading `+`
admitted (`f107=+116.9` reads 116.9) and a leading `-` making it absent (`-0` included), and its value is positive,
finite and, its decimal value compared exactly as in [Numbers](#numbers), not below 2⁻¹⁰²²; otherwise (an empty token
or a repeat count such as `2*58.` included) it is absent. Neither token stops a read. A case name in the block holds
none of the token names (a writer's rule, below).

**Explicit axes.** An axis (in the order x, y, z) carries explicit node values in the body when it has more than one
node and its range, after the date-line raise, has a1 ≤ a0: an absent range (read 0, 0), a degenerate one or a
reversed one. Its
values are binary32: degrees on a latitude-longitude lattice for x and y, metres on an x-y lattice for x and y, and
metres for z. They are finite and strictly increasing as stored (an explicit longitude axis across the date line is
stored unwrapped, such as 359.5, 360.5). Every other axis is uniform: node i is a0 + Δ (i − 1), Δ = (a1 − a0)/(N − 1),
in binary64 after the range is scaled to the solver's units (×1000 for z, and for x and y on an x-y lattice); with
one node it is a0. A lattice with Nx = Ny = 1 is one column: its x and y ranges are neither scaled nor checked, and
no horizontal coordinate is read from them.

**The body.** Little-endian IEEE-754 binary32, with no record markers and no padding. First the explicit axes, x
then y then z, each N values. Then, for each frame n = 1 to Nt, the blocks U, V, T and p; each block is Nx·Ny·Nz
values with x varying fastest, then y, then z. The byte offset of variable v (0 for U, 1 for V, 2 for T, 3 for p) at
frame n and node (i, j, k) is

```
hdr + 4 A + 4 ( ((n−1) V + v) Nx Ny Nz + (k−1) Nx Ny + (j−1) Nx + (i−1) )
```

with A the count of explicit-axis values and V = 4 the count of variables. The file's size is exactly
`hdr + 4 A + 4 Nt V Nx Ny Nz` bytes.

**The level-1 fill.** On level k = 1, a value below −200 is replaced by the value of the same variable, frame and
column at level 2 (`read_background_wind.f read_background_wind()`), for every variable. The fill is applied before
the validity rules.

**Byte order.** A file is little-endian. A file in the other byte order is a `byte-order` stop, decided on the
stored bytes in reading order (the axes, then the frames), each test before the value rules it guards:

- an explicit axis, before its own rules: the axis read as stored is not finite and strictly increasing, and it is
  so when every one of its values is read in the other order (located at `<a> axis`);
- a frame, before any value rule of that frame (its U, V, T and p): a value of the frame's T block, read as stored
  and given the level-1 fill, is not finite or lies outside (1 K, 1e5 K), and every value of the T block read in the
  other order, given the level-1 fill on the values so read, lies in (1 K, 1e5 K) (located at `frame <n>`). The fill
  is applied to the stored and to the swapped temperatures before the test, each from its own level 2, so a stored
  −999 at level 1 neither makes nor hides the test.

Otherwise the axis or the frame meets its value rules: an axis node by node, `finite` and then `increasing` against
the node before; a frame value by value in storage order (U, V, T, then p; within a block x fastest, then y, then
z), each `finite` and then its variable's rule (`temperature`, `pressure`). A U or V value that is not finite when
read little-endian therefore does not hide a frame stored in the other order.

**Static and time-dependent.** Nt = 1 is a static lattice; its Time pair is not used. With Nt > 1, file frame m is
current at model time

```
t_adjust_wind + (m − n_frame0_w) Δt,     Δt = (3600 t1 − 3600 t0)/(Nt − 1) seconds
```

(`background_adjust.f bak_clock()`, `background_adjust.f bak_frame_idx()`): the block's t0 enters only through Δt.
The frame pair is one function of model time: frame `n_frame0_w` is held before `t_adjust_wind`, the pair
bracketing t is read after it, at `t_initial` on a fresh start and at the frame's time on a restart; between frames
the fields are interpolated linearly in time (`background_adjust.f advance_winds()`); past the last frame the last
frame is held, with a WARNING.

**Reach.** Horizontally, a domain edge outside the file's range by less than the end node interval is held at the
end value (the interpolation weight clamped to [0, 1]); further outside, the build stops
(`background_interp.f interp_background()`). Vertically, above the top node every field but p is held at its
top-node value and p is continued log-linearly; below the bottom node the fields are extrapolated from the lowest
interval; a non-positive delivered p or T stops the build.

## Units, datum and time reference

The two forms state their quantities in different units.

| Quantity | Column form | Lattice form |
|---|---|---|
| height | z in m (rows of every block) | `z_range` in km; an explicit z axis in m; composition rows in m |
| horizontal position | none | `x_range`, `y_range` in degrees (i_grid < 0) or km (i_grid > 0); explicit x, y axes in degrees or m |
| wind | u, v in m s⁻¹ along the mesh's x and y, rotated by `rot_coords` (static winds) | U, V in m s⁻¹ along x and y (east and north on a latitude-longitude lattice) |
| temperature | T in K | T in K |
| pressure | not stated | p in Pa |
| γ, R | γ dimensionless, R in J kg⁻¹ K⁻¹ | the same |
| gravity | g0 in m s⁻², reff in m | the same |
| time | `#t` in model seconds | `Time[t0:t1]` in hours, mapped by `t_adjust_wind` and `n_frame0_w` |
| epoch | `#provenance when=` (UTC) of the composition | the block's `when=` (UTC) of frame 1; `#provenance when=` of the composition |

**Vertical datum.** Heights are geometric. On the column form and in `#composition`, z is the height coordinate of
the mesh (the height a cell centre carries in `grid.dat`); the background is a function of that height alone. On the
lattice, `i_grid` states the datum as `wind_header.f wind_header()` reads it: magnitude 1, absolute altitude on the
mesh's height coordinate; 2, height above ground, the surface elevation added on a terrain mesh (`i_grid` 2) and
absolute altitude on any other; 3, height above ground applied directly to the column ladder.

**Time reference.** Model time t maps to UT through the deck's epoch (UT = `ut0_iono` + t on the day `iono_date`).
Record times are model times. Lattice frames are placed on the model clock by `t_adjust_wind` and `n_frame0_w`; the
block's `when=` states frame 1's UT. On a lattice with Nt > 1 it is compared with the frame-1 epoch the deck implies,
UT = `ut0_iono` + `t_adjust_wind` − (`n_frame0_w` − 1) Δt on the day `iono_date` (a WARNING when they differ by more
than max(1800 s, Δt/2) and `i_ionosphere >= 1`); a static lattice's `when=` is recorded and not compared. The
block's `f107=` is compared with the deck's `f107` (a WARNING) when `i_ionosphere >= 1`.

## What the solver takes and derives

| Layout | Stated by the file | Taken from the deck | Derived by the solver |
|---|---|---|---|
| column, static u v T | T(z), u(z), v(z); γ(z), R(z); the gravity law | `po` at `z0`; `R_grav` (default law); `R_gas`; `i_spline`; `rot_coords` | p(z) by hydrostatic integration from po at z0 (p = po under the zero law); ρ = p/(R T); θ, N²; `To` = T(z0); `rho_o` = po/(R_gas To); every quantity at each cell's own height on every mesh (`atmos_master.f am_cell()`) |
| column, static u v with T records | T(z) per record; static u(z), v(z); γ, R; the law | the same | p and ρ of each record; `To` = record 1's T(z0); `rho_o` = po/(R(z0) To) |
| column, T, u and v records | T, u, v per record; γ, R; the law | the same | as the previous row; the winds of each time the record interpolant |
| lattice | U, V, T, p at every node and frame; γ(z), R(z); the law | `z0`; the reference point (x_ref, y_ref) | ρ = p/(R T); `po` and `To` at z0 from frame `n_frame0_w`'s column interpolated to the mesh column at the reference point (the first interior cell centre at or beyond x_ref and y_ref; the middle column when none), linear in z between file nodes (linear from the two lowest nodes below the first, with a WARNING); `rho_o` = po/(R̄ To), with R̄ the linear interpolant at z0 of R between the two ladder rows that bracket z0 (`background_interp.f interp_background()`); the deck's `po` is not used |

In every layout T is authoritative where the file states it, p is authoritative only in a lattice, and ρ is
always derived. The pressure of a lattice is the file's: the frames of a time-dependent lattice, and a
static lattice on the full grid, are brought to the discrete hydrostatic balance when they are loaded
under a nonzero gravity law (`get_background.f get_background()`); any other lattice, and every lattice under
the zero law, is taken as supplied. The deck's `po` is the column form's one deck anchor; `To` and `rho_o` are header rows the program
derives. A program that builds the background of a column file writes the column it built to `column.out`
(z ρ p T θ N² g R γ u v) in its run directory, on the root rank, at each primary build
(`set_bak_prof.f set_bak_prof()` under `get_background.f get_background()`): `warmx` builds once per run,
`vel2slice` and the verify programs at each build they make (`atmos_verify` also at each rebuild of its column).
The re-carve of a restart (`background_adjust.f replace_background()`) writes none, and a program on a lattice has
no one column and writes none. No run writes a file under a staged input name.

## Validity rules

A file is valid when it follows the grammar above and:

- the heights of every block, every record and every explicit axis increase strictly;
- every value is finite (lattice values after the level-1 fill), and no number token of the text is nonzero below
  2⁻¹⁰²² in magnitude;
- every temperature T lies in the open interval (1 K, 1e5 K);
- every γ is above 1, every R above 0, and every lattice p above 0;
- the gravity statement is in its ranges, the record times increase strictly, and the record count equals N;
- the domain lies within the file as [the coverage rules](#composition) and the faces rules of the column form state.

## Stops

Each stop prints one line that opens with `ERROR:` and names the file read, the location, and the rule by its
identifier (`rule <id>`). The location is written in one text per kind, the same in every reader:

| Kind | Location text |
|---|---|
| a line of the text, the lines of the 240-byte block included | `line <n>` |
| a value of a lattice frame | `frame <n> <var> node (<i>,<j>,<k>)`, `<var>` one of `U`, `V`, `T`, `p`, no blank inside the parentheses (`frame 2 V node (1,1,2)`) |
| a lattice frame (`byte-order`) | `frame <n>` |
| an explicit axis | `<a> axis`, `<a>` one of `x`, `y`, `z` |
| the file's size | `bytes <found> found, <expected> expected` |

A reader reports the first violation in this order; each rule is decided at the point where it becomes decidable,
and the reported location is the one the table below names:

1. Line 1 (`line1`); on a lattice then `hdr`.
2. The text line by line from line 2 (on a lattice, the preamble). Within a line: the byte rules over its first
   512 bytes (`cr`, `tab`, `byte`, named by the first byte that breaks one), `length`, `blank`; then by the kind of
   line:
   - the line after a block tag: `names`, then on the names line of `#records` `layout`;
   - any other line that opens with `#`: `tag`; on a tag line then `rows` of the block the line ends, `order`,
     `composition` (the first tag that follows its place), `tag-args`, `count` (a `#t` beyond N), and the value
     rules token by token from the left (`#provenance` and `#gravity` as their sections state; on `#t` the time's
     number class, then `times`);
   - a row: `row`, `tokens`, then token by token from the left the token's number class and its column's rule
     (`increasing` for z against the row before, `gamma`, `gas-constant`, `temperature`).
3. The end of the text. On a column file: `names` (the text ends at a block tag), `rows` of the last block,
   `composition`, `count` (fewer blocks), `layout` (not stated), then `eol`. At the end of a lattice preamble:
   `names`, `rows`, then `composition`.
4. On a lattice: the 240-byte block (its byte rules over all 240 bytes, `block`, then its tokens in the order of
   [the lattice form](#the-lattice-form)); `size`; the explicit axes x, y, z and then the frames, each with its
   `byte-order` test before its value rules ([Byte order](#the-lattice-form)).
5. With the mesh's faces, after the file is read: `coverage` (the composition rows in order), `top-face`, then
   `faces` record by record.

The corpus column names the stops the corpus holds a file for.

| Id | Form | Rule | Location | Corpus |
|---|---|---|---|---|
| `line1` | both | line 1 is exactly `#neutral column` or `#neutral lattice hdr=` with eight digits (an empty file included) | line 1 | yes |
| `cr` | both | no carriage return in the text (a line's first 512 bytes; the 240 bytes of the block) | line; a byte of the block's padding at the block's third line | yes |
| `tab` | both | no tab in the text (as `cr`) | line; as `cr` | yes |
| `byte` | both | every other byte of the text is printable ASCII or LF (as `cr`) | line; as `cr` | yes |
| `length` | both | a line holds at most 512 bytes before its LF | line | yes |
| `blank` | both | no blank line | line | yes |
| `eol` | column | the file ends with the LF of its last line | last line | yes |
| `tag` | both | a `#` line is a tag of the form, or the names line after a block tag; `#t` stands inside `#records` | line | yes |
| `order` | both | no tag of the form stands after a later tag of the table or a second time (`#t` excepted) | line of the tag out of order | yes |
| `tag-args` | both | a tag line carries exactly its tokens (`#provenance` and `#gravity` at least one); the `#records` count is decimal digits, leading zeros admitted, of value ≥ 1 | line | yes |
| `names` | both | a block tag is followed by its names line with admitted names | the line after the tag; the tag line when the text or the preamble ends at it | yes |
| `row` | both | a row stands only among the rows of a block | line | yes |
| `rows` | both | `#composition` holds ≥ 1 row, `#static` ≥ 2, each record ≥ 2 | the block's tag line | yes |
| `tokens` | both | a row holds exactly as many tokens as its names | line | yes |
| `comma` | both | no comma in a number token | line | yes |
| `slash` | both | no slash in a number token | line | yes |
| `asterisk` | both | no asterisk (repeat count) in a number token | line | yes |
| `d-exponent` | both | no `D` or `d` exponent | line | yes |
| `number` | both | a number token has the form of [Numbers](#numbers), and its decimal value is zero or of magnitude at least 2⁻¹⁰²² | line | yes |
| `finite` | both | every value is finite | line, frame value, or axis | yes |
| `temperature` | both | 1 K < T < 1e5 K | line, or frame value | yes |
| `gamma` | both | γ > 1 | line | yes |
| `gas-constant` | both | R > 0 | line | yes |
| `pressure` | lattice | p > 0 | frame value | yes |
| `increasing` | both | heights of a block and of a record, and an explicit axis, increase strictly | line, or axis | yes |
| `times` | column | record times increase strictly | the `#t` line | yes |
| `count` | column | `#records N` is followed by exactly N `#t` blocks | the `#t` line beyond N, or the `#records` line when fewer | yes |
| `layout` | column | T stated exactly once and (u, v) exactly once | the second names line, or the last line | yes |
| `composition` | both | `#composition` is present | the first tag that follows its place; at the end of a column text, the last line; on a lattice without a later tag, the block's first line (byte `hdr − 239`) | yes |
| `provenance` | both | `#provenance` tokens are `key=value` with admitted keys, once each; `when=` in its syntax and field ranges (the other values take the number classes) | line | yes |
| `gravity` | both | `#gravity` tokens are `g0=` then `reff=` and no more (their values take the number classes) | line | yes |
| `g0-reff` | both | a zero `g0` stands without a further token; a non-zero `g0` with `reff=` | line | yes |
| `g0-range` | both | 1 ≤ g0 ≤ 100 for a stated law | line | yes |
| `reff-range` | both | 1e6 < reff ≤ 1e30 | line | yes |
| `hdr` | lattice | byte `hdr − 240` is the LF that ends the preamble, byte `hdr − 239` is `#`, `hdr` ≤ size | line 1 | yes |
| `block` | lattice | the block is three lines opening with `#` and ended by LF, then blanks | first line of the block | yes |
| `block-number` | lattice | a run read after a block token is a number | the line of the token | yes |
| `dims` | lattice | Nx, Ny, Nz, Nt runs of decimal digits only, of value from 1 to 2³¹ − 1, Nz ≥ 2 | the line of the token | yes |
| `time-range` | lattice | with Nt > 1 the Time pair is present, t1 ≠ 0 and t1 > t0 | the line of the token; the block's first line when absent | yes |
| `grid` | lattice | i_grid is a whole number in −3..−1 or 1..3 | the line of the token | yes |
| `pressure-flag` | lattice | the pressure flag is 1 | the line of the token; the block's first line when absent | yes |
| `latlon` | lattice | latitude-longitude ranges of live axes within their bounds | the line of the range | yes |
| `size` | lattice | the file's size equals the size the header states | `bytes <found> found, <expected> expected` | yes |
| `byte-order` | lattice | the body is little-endian | `frame <n>`, or axis | yes |
| `top-face` | column | the last node of `#static` reaches the top face | the last row | yes, with faces |
| `faces` | column | each record reaches both faces | the record's `#t` line | yes, with faces |
| `coverage` | both | a varying composition table reaches both faces | the composition row that fails | yes, with faces |
| `reach` | lattice | a domain edge lies within one end node interval of the file's range | axis | no (mesh) |
| `z0-rows` | column | z0 lies within the rows of the column, ghost rows included | (deck) | no (deck) |
| `z0-lattice` | lattice | z0 lies at or below the top node of the file's z axis | (deck) | no (deck) |
| `delivered` | lattice | the delivered p and T are positive | node | no (mesh) |
| `absent` | both | a run that builds a background finds `background.neutral` | (file) | no |
| `zero-law-ionosphere` | both | under the zero law `i_ionosphere` is 0 | (deck) | no (deck) |
| `ramp-records` | column | records that state (u, v) are refused under the wind ramp (`i_damp_wind 1`) | (deck) | no (deck) |
| `records-envelope` | column | records run on the plain Cartesian single-zone class (`i_grid 1`, no full grid, no zones, no `i_restart 2`) | (deck) | no (deck) |
| `lattice-wave-source` | lattice | a fresh start of a lattice states no wave source | (deck) | no (deck) |
| `isothermal-bc` | lattice | a lattice with Nt > 1 takes no isothermal boundary condition | (deck) | no (deck) |
| `restart-stamp` | both | a restart at the default `i_hdr_stamp` reads the `background.neutral` its frame was written with | (header) | no |

## Where the readers run

- The deck check reads the staged file through `nf_probe()` of the module `neutral_file`, which reads what the deck
  rules need and no more: on a column file the whole text (whether records exist and whether they state u and v), by
  the line rules (the byte rules, `length`, `blank`, `eol`), the tag lines with their value rules (`#t` times and
  `times` included), the names lines, `row`, the rows of `#composition` with all their rules, the row counts
  (`rows`) and the end-of-text rules; the rows of `#static` and of the records are counted, and their `tokens` and
  value rules are not read; on a lattice line 1 (with `hdr`), the preamble and the 240-byte block (its counts and its
  clock), never `size` nor the body. Within that reach it names the rule and the location `nf_read()` names.
- `nf_read()` validates the whole file once, on the root rank, in the order of [Stops](#stops); the solver then reads
  the lattice frames through `nf_frame()`, so that no second routine parses the body.
- `nf_faces()` (the face rules `coverage`, `top-face` and `faces`) and the readers of the rows and of the axes run on
  the root rank. `nf_bcast()` sends the form record, the composition table, the record times and the 240-byte block
  to every rank; before every rank stops, the caller broadcasts the error state and its message.
- [`wind_file.py`](../scripts/wind_file.py) applies the same rules and returns the same values.

## What the file does not hold

- Composition that varies in time or across the horizontal (per-record or per-column γ and R); a lattice R block.
- Absolute record times or an epoch-based clock: records are model seconds, lattice frames are placed by deck keys.
- A version token, a checksum, units tokens or a self-describing container: line 1 is the version, the restart
  header stamps the file, and this page fixes the units.
- Another byte order (a reader refuses it and never converts), a missing-value mask (beyond the level-1 fill of the
  lattice), comment lines.
- Deck parameters: `po`, `z0`, `R_grav`, `R_gas`, `i_spline`, `t_adjust_wind`, `n_frame0_w`,
  `rot_coords` stay in the deck; `To` and `rho_o` are derived.
- A report of the hydrostatic residual of the p block.

## Writers

A writer writes each line in its canonical text, so that two writers of the same content write the same bytes:

- Line 1: `#neutral column`, or `#neutral lattice hdr=%08d` with the header's byte count.
- `#provenance` then ` key=value` for each key it states, in the order `when f107 f107a ap lat lon`.
- `#gravity g0=<g0> reff=<reff>`, or `#gravity g0=0`.
- A block tag line (`#composition`, `#static`, `#records N`, `#t <time>`), then the names line `#` followed by each
  name after one blank (`# z gamma R`, `# z u v T`), then each row as its tokens, each after one blank. The
  `#records` count is the number of records the writer writes, in canonical decimal (no sign, no leading zero), so a
  file read with a count such as `0000000002` is written back as `#records 2`.
- A value the writer forms is written as the shortest decimal that reads back to its binary64 (Python `repr`); a
  token the writer is given (the g0, reff, γ and R of an idealized background, so `reff=1.0E+22` stays that text) or
  copies from another file is written unchanged.
- A lattice writer writes the four blocks U, V, T and p of every frame.
- The 240-byte block as `get_wind_header.f get_wind_header()` writes it. Line 1:
  `# Case = ` + the case name in 16 characters (blank-padded, cut at 16) + `i_grid = ` + i_grid left-justified in 4
  + `i_pressure = ` + `1` left-justified in 4 + `Time[` + t0 + `:` + t1 + `] ` + ` |`. Line 2 without
  provenance: `# Nxwind = ` + Nx left-justified in 8 + `Nywind = ` + Ny in 8 + `Nzwind = ` + Nz in 8 + `Ntwind = ` +
  Nt in 8 + eight blanks + `|`. Line 2 with provenance: `# Nxwind=<Nx> Nywind=<Ny> Nzwind=<Nz> Ntwind=<Nt>` + one
  blank + the provenance, which is `when=YYYY-MM-DDThh:mm f107=<F10.7 to one decimal>`, `when=...` alone, or a blank
  and `f107=...` (two blanks before `f107=` when `when=` is absent); when that line exceeds 79 characters, the line
  without provenance. Line 3: `# x_range` + R(x) + `y_range` + R(y) + `z_range` + R(z) + ` |`, with
  R(a) = `[` + a0 + `:` + a1 + `] ` for a range axis and eighteen blanks for an explicit axis. Every number of lines
  1 and 3 is written `f7.2` (seven characters, two decimals): t0, t1 in hours, x and y in degrees or km, z in km.
  Each line ends with LF, and blanks fill the block to 240 bytes.
- The case name holds none of `nxwind nywind nzwind ntwind time pressure grid range composition f107 when=` in any
  letter case; a writer stops on such a name, and stops on a range endpoint whose value rounded to 0.01 lies below
  −999.99 or above 9999.99 (the `f7.2` field).

The writers of the repository follow these rules: [`wind_file.py`](../scripts/wind_file.py) (`column_text`,
`lattice_block`, `lattice_text`, `write_column`, `write_lattice`) and, through it, `gen_background_gas.py` (the quiet
NRLMSIS column, its `#static` opening with rows at −3 km and −1 km at the temperature of the 0-km level) and
`idealized_background.py` (analytic columns and lattices); `neutral_file.f nf_preamble()` with
`get_wind_header.f get_wind_header()` in `merge_wind` (the lattice, with the preamble of its composition column)
and `stabilize_wind` (`background.neutral_stable`, the input's preamble and block). `tests/test_preparation_tools.py`
holds the Python and the Fortran header writers to equal bytes and a file written by Python, read by the Fortran reader and written again to its own
bytes.

## Choices of this specification

The plan of #1109 and the present code leave these open; this page decides them.

- **Names lines are compared token by token**, case-sensitive, with free spacing; the canonical text is fixed for
  writers. The names carry the meaning, and converted files keep their own alignment.
- **No blank line anywhere, one LF at the end, at most 512 bytes a line, printable ASCII only.** Each malformed form
  then has one located stop, and the Fortran reader reads a line into one fixed buffer; the byte rules therefore
  read a line's first 512 bytes, and `length` follows them.
- **The number syntax admits a sign, `.5`, `5.` and an `e` or `E` exponent, and refuses `D` and subnormal values.**
  Python and Fortran then read the same tokens to the same binary64 with no mapping, and no reader converts a
  subnormal. The values of `#gravity` and of the numeric `#provenance` keys take the same classes, so one token
  names one rule wherever it stands.
- **The tag order is fixed and each tag stands once**; `#provenance` needs at least one key, its keys are a closed
  set in any order. One order gives one canonical file and one location for a misplaced tag.
- **Row minimums**: `#composition` 1, `#static` 2, each record 2. A static column of one node has no interpolant.
- **T lies in (1 K, 1e5 K) on both forms, γ > 1, lattice p > 0**: stricter than positive. γ ≤ 1 makes c_v infinite
  or negative, and the T interval is the one plausibility test that recognises the other byte order.
- **The `#gravity` ranges** are today's (1 ≤ g0 ≤ 100, reff > 1e6) with the plan's upper bound reff ≤ 1e30.
- **The lattice size is exact.** Today's reader admits one more byte; no tracked lattice carries it.
- **The 240-byte block** is three `#` lines and blank padding, its number runs are numbers, its counts runs of digits
  of value at most 2³¹ − 1 (the solver's default integer), its pressure flag 1, and with Nt > 1 its Time pair
  satisfies t1 > t0 besides today's t1 ≠ 0. Each was an abort or a silent misreading. Its tokens are read and checked
  one at a time in a fixed order, and its padding is text for the byte rules.
- **Every lattice carries p.** The integration of p from T needs an anchor in every column and every frame. The
  column form takes one from the deck's `po` at `z0`; `merge_wind` integrates the p of a lattice from an anchor
  stated for each column and frame (`ref_p` at the height of the source level `ref_k`).
- **The byte-order stop** is recognised from the temperatures and the explicit axes read in the other order, in
  place of a decoded body of denormal values, and a frame's test precedes its value rules: on a real lattice stored
  in the other order a U value often reads as a non-finite pattern, which would otherwise be reported first.
- **Explicit axes increase strictly as stored**, an explicit longitude across the date line stored unwrapped.
- **The level-1 fill precedes the validity rules**, so a stored −999 at level 1 is a fill, not a stop; the
  byte-order test, made before the value rules, fills the temperatures it reads as stored and those it reads in the
  other order alike.
- **A stop names `rule <id>`** beside the file and the location, so that every reader and its test read one
  vocabulary.
- **Writers write the shortest round-trip decimal for a value they form, and copy a token they are given or copy
  unchanged**; the Python and Fortran writers then agree byte for byte, and an idealized background keeps the
  gravity and composition tokens of its source.
- **A lattice writer stops on a range endpoint outside the `f7.2` field.** An endpoint within the field is written
  to 0.01 of its unit; a writer that needs more writes the explicit axis.
- **The block's `when=` and `f107=` stay advisory**: `when=` is read by the fixed-offset rule above, as today, since
  the block is kept byte for byte, and `f107=` as one number token (a list-directed read admits forms such as a
  repeat count that a second reader would have to reproduce); neither stops a read. The preamble's `#provenance` is
  strict, its `when=` checked by its field ranges only.
- **The value rules hold at every node of the file**, not only at the nodes the mesh consumes (the present rule of
  #231 in `background_interp.f interp_background()`, under which a poisoned node that no mesh column brackets does not
  stop a run): a file is valid or not independently of the mesh. Every tracked lattice passes them; a file that
  carries a non-finite or out-of-range node outside the domain is refused.
- **A stop is decided where it becomes decidable** (the order under [Stops](#stops)) and located where the table
  says; a token that fails several number tests takes the first class of [Numbers](#numbers). Two readers then name
  the same rule on a file with two violations.
- **A misplaced tag of the form is `order`, a line that is not a tag of the form is `tag`**, and an empty
  `#provenance` or `#gravity` line is `tag-args`.
- **Line 1 admits no trailing blank**; every other line does. Line 1 is the version and is compared as text.
- **The zero law is read by value**: any spelling of zero in `g0=` states it, since the readers compare numbers.
- **A records column under the zero law takes the deck's `po`**: a records deck lies on the column class
  (`atmos_master.f am_col_on()`), whose column under the zero law is p = po at every row of every record.
- **Composition between nodes is the bits of `spline()` and `splint()`**, the solver's own arithmetic, which every
  reader reproduces operation for operation; the two-row straight line is exact only in exact arithmetic.
- **One location text per kind**, so that a test compares a reader's message with one string.
- **The coverage faces are the faces of the column ladder**, `zg(1)` and `zg(Nz+1)`, the heights the records faces
  rule already reads (`background_frames.f bak_frames_read()`).
