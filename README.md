# airtable-base-doctor

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/aamirtechs/airtable-base-doctor/blob/main/LICENSE) [![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](https://github.com/aamirtechs/airtable-base-doctor/issues)

A zero-dependency Python CLI that audits an Airtable
table CSV export offline. Airtable will happily keep
the same primary field value on two records, a blank
primary field, an email column with `not-an-email` in
it, a budget column mixing `12000` with `about 8000`
and `$9,750`, a Status field holding `Done`, `done`
and `DONE` as if they were three options, dates in
two formats with one mistyped to 2046, a column nobody
has filled in for a year, and attachment links whose
signed URLs expired the week they were exported, and
nobody notices until the sync, the mail merge, or the
grouped view stops adding up. Airtable's own views
chart the base as recorded. This tool audits the
export itself for the contradictions.

It runs on your own machine, in CI, or inside a
cleanup script, with no account, no API token and no
network. No base data leaves the machine, which
matters when the file is the whole base.

## Try it in your browser

No install needed:
[aamirtechs.github.io/airtable-base-doctor](https://aamirtechs.github.io/airtable-base-doctor/)
runs the same audit 100% in your browser, with the
bundled sample loaded. Nothing is uploaded.

## Install

Requires Python 3.9 or newer. No dependencies beyond
the standard library.

```bash
pip install airtable-base-doctor
```

Or run it straight from the source checkout:

```bash
python3 airtable_base_doctor.py examples/sample.csv --as-of 2026-12-26
```

## Input

One record per row, as Download CSV from an Airtable
table view writes it. An Airtable schema is
user-defined, so there are no fixed column names to
lean on: the first column is the primary field, or
name another one with `--primary`. Every other column
type is detected by sampling its values. A column
that is mostly email addresses is judged as an email
column, a column that is mostly dates as a date
column, and so on, so the minority values that break
the pattern stand out. Detected types: `email`, `url`,
`attachment`, `date`, `number`, `checkbox`, `select`
(few distinct short values, the way a single select
field behaves), `text`, and `blank`. The report shows
the detected type, filled and blank counts, blank
percent, and distinct count for every column, so a
detection you disagree with is visible at a glance.

Checks that cannot apply to this export, for example
email checks when no column reads as an email column,
are named as skipped in the report, so a narrow export
never reads as a clean full audit.

Dates accept ISO 8601 with or without a timezone and
the forms spreadsheet round trips produce, such as
`Dec 26, 2026`, `26 Dec 2026`, and `26/12/2026`.
Checkbox cells accept `checked` and `unchecked`,
`true` and `false`, and `yes` and `no`. Attachment
cells read as Airtable writes them, `brief.pdf
(https://...)`, with several attachments comma joined
in one cell.

Far-off dates and expired signed URLs are judged as
of now by default. `--as-of YYYY-MM-DD` pins the audit
date, which is how the bundled examples are run below
so their numbers never drift.

## Usage

```bash
# Audit a table export (exit 1 if any error is found)
python3 airtable_base_doctor.py table-export.csv

# CI gate: fail on warnings too
python3 airtable_base_doctor.py table.csv --strict

# The primary field is not the first column
python3 airtable_base_doctor.py table.csv --primary Name

# Audit a CSV re-saved in Windows-1252
python3 airtable_base_doctor.py table.csv --encoding windows-1252

# A column blank in 60% of records is worth a warning
python3 airtable_base_doctor.py table.csv --blank-warn 60

# Machine-readable findings for a fixing spreadsheet
python3 airtable_base_doctor.py table.csv --format csv --out findings.csv
python3 airtable_base_doctor.py table.csv --json

# Read from stdin
cat table.csv | python3 airtable_base_doctor.py -
```

| Flag | Default | Meaning |
| --- | --- | --- |
| `csv_file` | required | Airtable table CSV path, or `-` for stdin |
| `--encoding NAME` | UTF-8 with optional BOM for files | Decode the input with a named text encoding such as `latin-1` or `windows-1252`. With `-`, the flag overrides Python's stdin encoding |
| `--primary NAME` | first column | Name of the primary field column |
| `--blank-warn PERCENT` | `50` | Warn when a column is blank in at least this percent of records |
| `--long-text CHARS` | `1000` | Warn when a cell holds more than this many characters |
| `--format text\|json\|csv` | `text` | Report format; csv is one finding per row |
| `--json` | off | Shortcut for `--format json` |
| `--check` | off | CI gate: exit 1 when any error is found |
| `--strict` | off | Exit 1 on warnings as well as errors |
| `--fail-on error\|warning\|never` | `error` | Fail level; `--strict` and `--check` override it |
| `--as-of YYYY-MM-DD` | now | Judge far-off dates and expired signed URLs as of this date |
| `--verbose` | off | Show every finding, not just examples |
| `--max-examples N` | `5` | Example findings per check code in text mode |
| `--out FILE` | stdout | Write the report to a file |

Exit codes: 0 clean at the fail level, 1 findings at
or above the fail level, 2 file or usage error
(missing file, no header row, or a `--primary` column
that does not exist).

## Example

Real output from the bundled messy sample
(`examples/sample.csv`, 33 data rows, one of them
malformed, so 32 records), first 45 lines:

```text
airtable-base-doctor 1.0.0
Records: 32  Columns: 12  Primary field: Project
Audit date: 2026-12-26 00:00  Blank warning at: 50%  Long text over: 1000 chars
Health score: 47/100
Errors: 13  Warnings: 20
Duplicate primary: 2  Blank primary: 1  Duplicate rows: 1
Invalid emails: 2  Invalid URLs: 2  Invalid dates: 2  Text in numeric: 2

Columns:
column                   type         filled  blank   blank %  distinct
Project *                text             30      2        6%        28
Status                   select           31      1        3%         7
Owner Email              email            31      1        3%        30
Website                  url              31      1        3%        30
Due Date                 date             31      1        3%        30
Budget                   number           31      1        3%        30
Priority                 select           31      1        3%         4
Notes                    text             31      1        3%        30
Legacy Code              blank             0     32      100%         0
Attachment               attachment        2     30       94%         2
Reviewed                 checkbox         31      1        3%         3
Source                   select           31      1        3%         1
(* = primary field)

Per-record health table (riskiest first):
record                           errors warnings score risk  
Apollo Website                        2        0    20 HIGH  
Apollo Website                        1        0    10 MEDIUM
Ember Newsletter                      1        0    10 MEDIUM
Falcon Launch                         1        0    10 MEDIUM
Garnet Audit                          1        0    10 MEDIUM
Harbor Support                        1        0    10 MEDIUM
Iris Release                          1        0    10 MEDIUM
Juniper Research                      1        0    10 MEDIUM
Onyx Billing                          1        0    10 MEDIUM
Pioneer CRM                           1        0    10 MEDIUM
row 29                                1        0    10 MEDIUM
River Analytics                       0        2     6 MEDIUM
00123                                 0        1     3 LOW   
Lumen Pricing                         0        1     3 LOW   
Mango Portal                          0        1     3 LOW   
Nimbus Docs                           0        1     3 LOW   
Quartz Mobile                         0        1     3 LOW   
Summit Support                        0        1     3 LOW   
Tundra Store                          0        1     3 LOW   
```

Every finding then prints grouped by code, with the
record and what is wrong. The sample exits 1. Its 13
errors and 20 warnings cover most checks in the tool:
two duplicate primary values, a blank primary, a
duplicate full row, two invalid emails, two broken
URLs, two unreadable dates, two text values in the
numeric Budget column, and a malformed row, plus
warnings for select case variants in Status and
Priority, a near-duplicate select value, mixed date
formats, far future and far past dates, a formatted
number, an entirely blank column, a column blank in
94% of records, a single-value column, whitespace in
values, a leading-zero and a placeholder primary, an
empty record, two expired attachment URLs, mixed
checkbox spellings, and a very long notes cell.

The other bundled examples:

* `examples/clean.csv`: 10 records, 0 errors, 0
  warnings, health 100/100, exit 0. A small project
  table with consistent select values, valid emails
  and URLs, ISO dates, and plain numbers.
* `examples/warnings-only.csv`: 12 records, 0 errors,
  9 warnings (select case variants and a near
  duplicate in Status, mixed date formats, a far
  future date, a formatted number, a single-value
  Team column, a Sponsor column blank in 75% of
  records, a leading-zero primary, and a whitespace
  value), health 85/100, exit 0 by default and 1 with
  `--strict`.

## What it checks

Errors:

* `duplicate-primary`: the same primary field value
  on two records, compared case-insensitively with
  whitespace collapsed, so linked records and lookups
  cannot tell them apart.
* `blank-primary`: a record with no primary field
  value, so it has no name in linked fields, search,
  or grouped views.
* `duplicate-row`: a row identical in every column to
  an earlier one, the classic double import.
* `invalid-email`: a value in an email-shaped column
  that is not a valid email address.
* `invalid-url`: a value in a URL-shaped column that
  is not a valid web address (scheme typo, missing
  scheme, no top level domain).
* `invalid-date`: a value in a date-shaped column
  that does not parse as a date.
* `text-in-numeric`: text such as `about 8000` or
  `TBD` in a numeric column, so sums and rollups skip
  or misread the record.
* `duplicate-column-name`: the same column name
  twice, so imports mapping by name silently pick one.
* `malformed-row`: more or fewer cells than the
  header, the sign of an unquoted comma shifting the
  columns. The row is skipped and reported.

Warnings:

* `near-duplicate-primary`: names such as `Apollo Website`
  and `Apollo-Website` match after removing everything
  except letters and digits. A repeat that differs only
  in case or collapsed whitespace still gets just the
  `duplicate-primary` error.
* `select-case-variants`: select values such as
  `Done` and `done` that differ only by case, so
  grouped views split one option into several.
* `select-near-duplicates`: select values such as
  `In Progress` and `In-Progress` that differ only by
  whitespace or punctuation.
* `high-blank-rate`: a column blank in at least
  `--blank-warn` percent of records (default 50), so
  reports built on it describe a minority of the base.
* `blank-column`: a column blank in every record,
  dead schema or a field nobody fills in.
* `single-value-column`: one repeated value in every
  filled record, so the column separates nothing and
  may be a stuck default.
* `formatted-number`: a number wearing text
  formatting, `$9,750` or `12.5%`, so rollups and
  sorts treat it as text.
* `far-future-date`, `far-past-date`: a date more
  than 10 years after the audit date, or before 1950,
  almost always a mistyped year.
* `mixed-date-formats`: one date column mixing ISO
  dates with slash dates or month names, so text
  sorts misorder it.
* `mixed-checkbox-values`: one checkbox column mixing
  `checked` with `true`, so filters written for one
  spelling miss the other.
* `expired-attachment-url`: an attachment link that
  is a signed URL. Signed Airtable links expire
  shortly after export, so the stored link is dead;
  keep the file, not the link.
* `whitespace-value`: leading or trailing whitespace
  in a value, so exact-match filters miss the record.
* `primary-leading-zero`: a primary value such as
  `00123`, a number with leading zeros stored as text
  that a spreadsheet round trip will strip.
* `placeholder-primary`: a bare placeholder primary
  such as `Untitled` or `TBD`.
* `empty-record`: a record blank in every column,
  inflating counts as a ghost row.
* `very-long-text`: a cell over `--long-text`
  characters (default 1000), usually a pasted
  document or email thread in one record.
* `blank-column-name`: a column with no name, so
  imports and scripts cannot address it by name.

The health score is 100 minus (100 times errors plus
20 times warnings) divided by records, floored at 0.

## Judgment calls

* Column types are detected, never assumed from the
  column name, because Airtable schemas are
  user-defined. The first typed shape covering at
  least half the filled cells wins, and the detected
  type prints in the report so a wrong call is
  visible.
* A value that aims at a shape but misses it, an email
  with no dot in the domain or a date with month 13,
  still counts toward that shape, so a column of
  mostly good values with a few broken ones detects
  as that type and the broken ones are the findings.
* Blank cells are judged by the column blank rate,
  not one by one, except the primary field, where a
  blank is always an error.
* A future date is a plan, never flagged, unless it is
  more than 10 years out, which reads as a typo.
* Select checks run only on select-like columns, few
  distinct short values, so a notes column with two
  similar sentences is never flagged.

## Development

```bash
python3 -m unittest discover -s tests
```

176 tests, standard library only.

## License

MIT. See [LICENSE](LICENSE).
