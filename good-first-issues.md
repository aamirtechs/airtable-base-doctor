# Good first issues

Seeded issues for new contributors. File each one on GitHub with
the `good first issue` and `help wanted` labels.

## 1. Flag near-duplicate primary values

Title: Warn on primary values that differ only by punctuation

Description: Duplicate primary values are caught when
they match after case and whitespace are folded, so
`Apollo Website` and `apollo  website` collide. Two
records named `Apollo Website` and `Apollo-Website`
do not, even though linked record pickers, search,
and anyone reading a grouped view will treat them as
the same project, and a spreadsheet lookup that strips
punctuation will match both. Add a
`near-duplicate-primary` warning for primary values
that become identical once every character that is
not a letter or digit is dropped, the same folding
the select near-duplicate check already uses, while
leaving exact duplicates as the existing
`duplicate-primary` error and not double reporting a
pair under both codes.

Difficulty: Easy

Acceptance criteria: a fixture holding
`Apollo Website` and `Apollo-Website` reports one
`near-duplicate-primary` warning naming both values;
an exact duplicate pair still reports only the
`duplicate-primary` error; the three bundled
examples report exactly as before; tests cover the
punctuation pair, the exact pair, and a pair that
differs by a real word.

## 2. Read re-saved exports in other encodings

Title: Add an --encoding flag for latin-1 and windows-1252 exports

Description: The export is opened as UTF-8 only, so a
table file re-saved by a spreadsheet in latin-1 or
windows-1252, which is how accented names often arrive
from a European Excel, fails with a decode error and
cannot be audited at all. Add an `--encoding NAME`
flag that opens the CSV with the named encoding
instead, so those exports audit with the names
intact. UTF-8 with an optional byte order mark stays
the default.

Difficulty: Easy

Acceptance criteria: a latin-1 fixture with an
accented primary value audits cleanly with
`--encoding latin-1` and the name prints intact; the
same fixture without the flag exits 2 with a clean
decode error instead of a traceback; an unknown
encoding name is a usage error with exit 2; running
without the flag on the three bundled examples is
byte-identical to today; tests cover the latin-1,
default and unknown cases.

## 3. Add a second-file diff mode

Title: Add a diff mode comparing two table exports

Description: Add a `--diff OLD.csv` flag that
compares two exports by primary field value and
reports records added, records removed, and records
whose other columns changed since the old export. A
weekly base clean then answers "what got fixed, what
is new, and what did the cleanup actually close"
without a spreadsheet VLOOKUP session. The normal
audit of the new file still runs.

Difficulty: Medium

Acceptance criteria: diffing the sample against the
clean file lists the added and removed primary
values; a changed cell on a shared primary value is
reported with old and new values; JSON gains a `diff`
block; running without `--diff` is byte-identical to
today; tests cover added, removed, changed and
unchanged.

## 4. Let users pin a column type

Title: Add --type COLUMN=TYPE overrides for detected column types

Description: Column types are detected by sampling
values, which is right for most bases, but a column
of short codes that happens to look like dates, or a
notes column full of email addresses quoted in text,
can detect as the wrong type and draw findings that
do not apply. Add a repeatable `--type COLUMN=TYPE`
flag that pins a column to one of email, url,
attachment, date, number, checkbox, select, text, or
blank, overriding detection for that column only, and
name pinned columns in the report so the override is
visible.

Difficulty: Easy

Acceptance criteria: pinning the sample Budget column
to text removes its text-in-numeric and
formatted-number findings and changes nothing else;
an unknown column name or type exits 2; the three
bundled examples without the flag report exactly as
before; tests cover the pin, the unknown column, and
the unknown type.
