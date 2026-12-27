# Changelog

## 1.0.0 - 2026-12-26

Initial release.

* Offline audit of one Airtable table CSV export, one
  record per row, as Download CSV from a table view
  writes it. An Airtable schema is user-defined, so
  the first column is the primary field (or name
  another with `--primary`, matched case-insensitively)
  and every other column type is detected by sampling
  its values: email, url, attachment, date, number,
  checkbox, select (few distinct short values), text,
  or blank. The first typed shape covering at least
  half the filled cells wins, and a value that aims
  at a shape but misses it still counts toward that
  shape. Checks that cannot apply are named as
  skipped in the report. A file with no header row,
  or a `--primary` column that does not exist, is
  rejected with exit 2.
* Errors: duplicate primary field values (compared
  case-insensitively with whitespace collapsed), blank
  primary values, duplicate full rows, invalid emails
  in email-shaped columns, broken URLs in URL-shaped
  columns, unparseable dates in date-shaped columns,
  text in numeric columns, duplicate column names,
  malformed rows.
* Warnings: select values differing only by case, and
  select values differing only by whitespace or
  punctuation, columns blank in at least `--blank-warn`
  percent of records (default 50, exactly 50 counts),
  entirely blank columns, single-value columns,
  numbers wearing text formatting (currency symbols,
  thousands commas, percent), dates more than 10 years
  after the audit date or before 1950, mixed date
  formats in one column, mixed checkbox spellings,
  expired signed attachment URLs, leading or trailing
  whitespace in values, leading-zero and placeholder
  primary values, empty records, cells over
  `--long-text` characters (default 1000), blank
  column names.
* Dates accept ISO 8601 with or without a timezone
  and the forms spreadsheet round trips produce, such
  as Dec 26, 2026 and 26/12/2026. Checkbox cells
  accept checked and unchecked, true and false, and
  yes and no. Attachment cells read as Airtable
  writes them, a filename followed by the URL in
  parentheses.
* Report: records, columns, and primary field, health
  score (100 minus (100 times errors plus 20 times
  warnings) divided by records, floored at 0), audit
  date, blank warning threshold and long text limit,
  duplicate and blank primary and duplicate row
  counts, invalid email, URL, and date counts, text
  in numeric count, skipped checks, a per-column
  table (detected type, filled, blank, blank percent,
  distinct), per-record health table ranked riskiest
  first, findings by code, findings grouped by code.
* Flags: `--primary`, `--blank-warn`, `--long-text`,
  `--format text|json|csv`, `--json`, `--check`,
  `--strict`, `--fail-on error|warning|never`,
  `--as-of`, `--verbose`, `--max-examples`, `--out`.
  Exit codes 0 clean at the fail level, 1 findings at
  or above it, 2 file or usage error.
* Examples: `examples/clean.csv` (10 records, health
  100, exit 0), `examples/warnings-only.csv` (12
  records, 0 errors, 9 warnings, health 85, exit 0 by
  default and 1 with `--strict`), `examples/sample.csv`
  (33 data rows, one malformed, 32 records, 13 errors,
  20 warnings, health 47, exit 1), all run with
  `--as-of 2026-12-26`.
* Judgment calls: column types are detected from
  values, never assumed from column names, and the
  detected type prints in the report; blank cells are
  judged by the column blank rate, not one by one,
  except the primary field; a future date is a plan
  unless it is more than 10 years out; select checks
  run only on select-like columns.
* Zero dependencies, Python 3.9 or newer. 168 tests.
