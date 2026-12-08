# The background.neutral test corpus

These files are the inputs every reader of `background.neutral` is tested against: `kv_*` and `base_*` are valid
known-value files of each form and layout, each value a closed form of its indices; `bad_*` each break one rule of the
[specification](../../../reference/background-neutral.md) and differ from a valid base in one respect.
`expected.json` states, for each valid file, the closed forms and the values a reader returns (shortest round-trip
decimal strings, each naming one binary64; the composition between table nodes from the script's own transcription
of `spline_subs.f spline()` and `splint()`), and for each malformed file the rule it breaks, its location text and
the words its message contains (the first of those words is the path the reader was given; a test that stages the file as
`background.neutral` substitutes that name); a test compares a reader's output with these values, never with
another reader. The files are written by
`build_corpus.py` (no reader or writer of the repository); after a change of the specification run
`python3 build_corpus.py` here and commit its output with it, and `tests/test_neutral_corpus.py` checks that the
script rewrites the committed corpus byte for byte.
