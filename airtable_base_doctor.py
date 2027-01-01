"""Airtable base audit CLI.

Reads an Airtable table CSV export (Download CSV
from a table view, one row per record) and audits it
for the data rot Airtable itself never reports in one
place. An Airtable schema is user-defined, so there
are no fixed column names to lean on: the first
column is the primary field (or name another one
with --primary), and every other column type is
detected by sampling its values. A column that is
mostly email addresses is judged as an email column,
a column that is mostly dates as a date column, and
so on, so the minority values that break the pattern
stand out: invalid emails, broken URLs, unparseable
dates, words mixed into a numeric column, select
values that differ only by case or punctuation,
duplicate and blank primary field values, duplicate
full rows, columns that are entirely blank or hold
one repeated value, and attachment URLs whose signed
links have long since expired.

Airtable shows the base as recorded, but no free
offline CLI audits the table CSV export itself for
these contradictions, so finding them takes a
per-record audit of the export. This tool does that
audit locally, with no account, no API token, and no
network, which matters when the export is the whole
base.

Checks that cannot apply to this export (for example
email checks when no column reads as an email column)
are named as skipped in the report, so a narrow
export never reads as a clean full audit.

Each problem is a finding with a record label (the
primary field value, or the row number when it is
blank, or "base" for a whole-file finding), a check
code, a severity (error or warning), and a message.
Errors are contradictions and badly recorded values;
warnings are patterns worth investigating. By default
the run exits 1 when any error is found; --strict
also fails on warnings, and --fail-on never makes
the run report only.

A bad row is reported as a finding and skipped, so
one bad row never crashes the run.

Zero dependencies, Python 3.9 or newer, standard
library only.

Usage:
    python3 airtable_base_doctor.py examples/sample.csv --as-of 2026-12-26
    python3 airtable_base_doctor.py table.csv --json --check
    python3 airtable_base_doctor.py table.csv --primary Name --blank-warn 60
    cat table.csv | python3 airtable_base_doctor.py -
"""

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

__version__ = "1.0.0"
VERSION = __version__

DEFAULT_BLANK_WARN = 50
DEFAULT_LONG_TEXT = 1000
DEFAULT_MAX_EXAMPLES = 5
# A date more than this many days after the audit
# date, or before this year, is almost always a typo
# (a swapped century, a year typed as 2046 for 2026).
FAR_FUTURE_DAYS = 3650
FAR_PAST_YEAR = 1950
# A select-like column has at most this many distinct
# values, and distinct values stay a small share of
# the filled cells, the way a single select field
# behaves. Long values are notes, not select options.
SELECT_MAX_DISTINCT = 12
SELECT_MAX_SHARE = 0.5
SELECT_MAX_LENGTH = 60

PLACEHOLDER_PRIMARY = ("", "untitled", "untitledrecord",
                       "none", "na", "test", "testing",
                       "tbd", "newrecord", "record",
                       "placeholder", "xxx")

TRUE_WORDS = ("true", "yes", "y", "1", "checked", "x")
FALSE_WORDS = ("false", "no", "n", "0", "unchecked")

EMAIL_RE = re.compile(
    r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
# A plain number Airtable would store as a number:
# optional sign, digits, optional decimal part.
PLAIN_NUMBER_RE = re.compile(r"^[+-]?(\d+(\.\d+)?|\.\d+)$")
# A number wearing formatting: currency symbols,
# thousands commas, a trailing percent, or accounting
# parentheses. Numeric in intent, text in the export.
FORMATTED_NUMBER_RE = re.compile(
    r"^\(?[$€£¥]?\s*[+-]?\d{1,3}(,\d{3})+(\.\d+)?\)?%?$"
    r"|^\(?[$€£¥]\s*[+-]?\d+(\.\d+)?\)?%?$"
    r"|^\(?[+-]?\d+(\.\d+)?%\)?$")
LEADING_ZERO_RE = re.compile(r"^0\d+$")
# Date-shaped text: digit groups split by a date
# separator, or a month name next to a day and year.
DATE_SHAPED_RE = re.compile(
    r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}"
    r"([ T]\d{1,2}:\d{2}(:\d{2})?)?$"
    r"|^\d{1,2}[- ]?[A-Za-z]{3,9}[- ,]+\d{2,4}$"
    r"|^[A-Za-z]{3,9}[- ]+\d{1,2},?\s+\d{2,4}$"
    r"|^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
MONTH_WORDS = ("jan", "feb", "mar", "apr", "may", "jun",
               "jul", "aug", "sep", "oct", "nov", "dec",
               "january", "february", "march", "april",
               "june", "july", "august", "september",
               "october", "november", "december")
# An Airtable attachment cell reads like
# "photo.jpg (https://dl.airtable.com/...)" and
# several attachments are comma joined in one cell.
ATTACHMENT_URL_RE = re.compile(r"\((https?://[^)\s]+)\)")

TIMESTAMP_FORMATS = (
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%d/%b/%y %I:%M %p",
    "%d/%b/%Y %I:%M %p",
    "%d/%b/%y %H:%M",
    "%d/%b/%Y %H:%M",
    "%d/%b/%y",
    "%d/%b/%Y",
    "%d %b %Y %H:%M",
    "%d %b %Y",
    "%b %d %Y %I:%M %p",
    "%b %d %Y %H:%M",
    "%b %d %Y",
    "%B %d %Y %I:%M %p",
    "%B %d %Y",
    "%d %B %Y",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%d/%m/%Y %H:%M",
    "%m/%d/%Y %H:%M",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%d.%m.%Y",
    "%Y.%m.%d",
)

# Column types in detection order. The first type
# whose shape covers at least half the filled cells
# wins, so a column of mostly dates with two typos is
# a date column and the typos are the findings.
COLUMN_TYPES = ("email", "url", "attachment", "date",
                "number", "checkbox", "select", "text")

SKIPPED_BY_TYPE = {
    "email": "invalid email checks (no email-shaped column)",
    "url": "broken URL checks (no URL-shaped column)",
    "date": "invalid and far-off date checks "
            "(no date-shaped column)",
    "number": "text-in-numeric-column checks "
              "(no numeric column)",
    "select": "select case and near-duplicate checks "
              "(no select-like column)",
    "attachment": "expired attachment URL checks "
                  "(no attachment column)",
}


class Finding:
    """One audit finding for one record.

    record is the primary field value (or the row
    number when it is blank, or "base" for a
    whole-file finding); code is the check code, for
    example "duplicate-primary".
    """

    def __init__(self, record, code, severity, message,
                 line=None):
        self.record = record
        self.code = code
        self.severity = severity
        self.message = message
        self.line = line

    def as_dict(self):
        """Return the finding as a plain dict."""
        return {"record": self.record, "code": self.code,
                "severity": self.severity,
                "message": self.message}

    def __str__(self):
        return "%s [%s] %s: %s" % (self.severity.upper(),
                                   self.code, self.record,
                                   self.message)


def parse_timestamp(text):
    """Parse a timestamp string into an aware datetime, or None.

    Accepts ISO 8601 with or without a timezone (a
    trailing Z is handled) plus the date forms
    spreadsheet round trips produce, such as Dec 26,
    2026 and 26/12/2026. A naive timestamp is read as
    UTC. Returns None for an empty string or a value
    that matches no known format, so callers can
    report it instead of crashing.
    """
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    candidate = text.replace(",", " ")
    candidate = " ".join(candidate.split())
    iso_candidate = text
    if iso_candidate.endswith(("Z", "z")):
        iso_candidate = iso_candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(iso_candidate)
    except ValueError:
        parsed = None
    if parsed is None:
        for fmt in TIMESTAMP_FORMATS:
            try:
                parsed = datetime.strptime(candidate, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def normalize_header(name):
    """Normalize a header cell for --primary matching."""
    cleaned = name.strip().lower().lstrip("\ufeff")
    for char in "_-()/:.":
        cleaned = cleaned.replace(char, " ")
    return " ".join(cleaned.split())


def normalize_value(text):
    """Normalize a value for duplicate comparison.

    Lowercases and drops every character that is not
    a letter or digit, so "Acme Corp", "ACME CORP!",
    and "acme-corp" all normalize the same way.
    """
    if text is None:
        return ""
    return "".join(char for char in text.strip().lower()
                   if char.isalnum())


def is_valid_email(text):
    """Return True for a plainly valid email address."""
    return bool(EMAIL_RE.match(text.strip()))


def is_valid_url(text):
    """Return True for a plainly valid web address.

    A scheme of http or https and a host with a dot
    and a real-looking top level domain. Anything
    else (a missing scheme, spaces, a bare word) is
    a broken link waiting to be clicked.
    """
    cleaned = text.strip()
    if not cleaned or " " in cleaned:
        return False
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        return False
    host = parsed.netloc.split("@")[-1].split(":")[0]
    if "." not in host:
        return False
    tld = host.rsplit(".", 1)[-1]
    return len(tld) >= 2 and tld.isalpha()


def looks_like_url(text):
    """Return True when a value aims to be a web address."""
    cleaned = text.strip().lower()
    return ("://" in cleaned
            or cleaned.startswith(("www.", "http", "ftp."))
            or bool(re.match(
                r"^[a-z0-9-]+(\.[a-z0-9-]+)+(/\S*)?$",
                cleaned)))


def looks_like_date(text):
    """Return True when a value aims to be a date."""
    cleaned = text.strip()
    if DATE_SHAPED_RE.match(cleaned):
        return True
    lowered = cleaned.lower()
    return (any(word in lowered for word in MONTH_WORDS)
            and any(char.isdigit() for char in cleaned))


def date_format_family(text):
    """Name the format family a date value is written in.

    Two families in one column (ISO dates next to
    slash dates, say) mean the column was filled from
    more than one source and sorts and filters will
    misread half of it.
    """
    cleaned = text.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", cleaned):
        return "ISO (YYYY-MM-DD)"
    if "/" in cleaned:
        return "slash (D/M/YYYY or M/D/YYYY)"
    if re.match(r"^\d{1,2}\.\d{1,2}\.\d{2,4}", cleaned) \
            or re.match(r"^\d{4}\.\d{1,2}\.\d{1,2}", cleaned):
        return "dotted"
    if any(word in cleaned.lower() for word in MONTH_WORDS):
        return "month name"
    if re.match(r"^\d{1,2}-\d{1,2}-\d{2,4}", cleaned):
        return "dashed (D-M-YYYY or M-D-YYYY)"
    return "other"


def is_plain_number(text):
    """Return True for a bare number with no formatting."""
    return bool(PLAIN_NUMBER_RE.match(text.strip()))


def is_formatted_number(text):
    """Return True for a number wearing text formatting.

    Currency symbols, thousands commas, a trailing
    percent, or accounting parentheses: numeric in
    intent, but text in the export, so rollups and
    sorts treat it as a string.
    """
    cleaned = text.strip()
    if is_plain_number(cleaned):
        return False
    return bool(FORMATTED_NUMBER_RE.match(cleaned))


def parse_checkbox(text):
    """Parse a checkbox cell, returning True, False, or None.

    Airtable exports a checkbox as checked or
    unchecked in some views and true or false in
    others. None means the value reads as neither.
    """
    cleaned = text.strip().lower()
    if cleaned in TRUE_WORDS:
        return True
    if cleaned in FALSE_WORDS:
        return False
    return None


def attachment_urls(text):
    """Return the URLs inside an attachment cell."""
    return ATTACHMENT_URL_RE.findall(text or "")


def signed_url_expired(url, as_of):
    """Return True when a signed URL looks expired.

    Airtable attachment links are signed and stop
    working shortly after the export, so a stored
    link is a dead link. An explicit expiry in the
    query string that has passed is certain; any
    other signature parameter is treated the same,
    because the signature is what expires.
    """
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    for key in ("Expires", "expires", "expiry", "exp"):
        for raw in params.get(key, []):
            try:
                stamp = int(float(raw))
            except ValueError:
                continue
            moment = datetime.fromtimestamp(
                stamp, tz=timezone.utc)
            if moment < as_of:
                return True
    host = parsed.netloc.lower()
    if "airtable" in host:
        return True
    signature_keys = ("x-amz-signature", "signature",
                      "sig", "token", "x-goog-signature")
    lowered = {key.lower() for key in params}
    return any(key in lowered for key in signature_keys)


def value_shape(text):
    """Classify one filled cell by its shape.

    Returns one of email, url, attachment, date,
    number, checkbox, or text. A value that aims at
    a shape but misses it (an email with no dot in
    the domain, a date with month 13) still counts
    toward that shape, so a column of mostly good
    values with a few broken ones detects as that
    type and the broken ones become findings.
    """
    cleaned = text.strip()
    if not cleaned:
        return "blank"
    if attachment_urls(cleaned):
        return "attachment"
    if "@" in cleaned and " " not in cleaned:
        return "email"
    if is_plain_number(cleaned) \
            or is_formatted_number(cleaned):
        return "number"
    if looks_like_date(cleaned):
        return "date"
    if looks_like_url(cleaned):
        return "url"
    if parse_checkbox(cleaned) is not None:
        return "checkbox"
    return "text"


def detect_column_type(values):
    """Detect a column type by sampling its filled values.

    The first typed shape covering at least half the
    filled cells wins. Failing that, a column with
    few distinct short values reads as a select
    field; anything else is text. An all-blank column
    is "blank".
    """
    filled = [value.strip() for value in values
              if value.strip()]
    if not filled:
        return "blank"
    shapes = Counter(value_shape(value) for value in filled)
    for kind in ("email", "url", "attachment", "date",
                 "number", "checkbox"):
        if shapes.get(kind, 0) * 2 >= len(filled) \
                and shapes.get(kind, 0) >= 1:
            # A single 1 or 0 in a text column is not
            # a checkbox column; demand company.
            if kind == "checkbox" and len(filled) < 3:
                continue
            return kind
    distinct = set(filled)
    longest = max(len(value) for value in filled)
    if len(distinct) <= SELECT_MAX_DISTINCT \
            and len(distinct) <= SELECT_MAX_SHARE * len(filled) \
            and longest <= SELECT_MAX_LENGTH \
            and len(filled) >= 4:
        return "select"
    return "text"


def default_opts():
    """Return the default audit options."""
    return {
        "primary": None,
        "blank_warn": DEFAULT_BLANK_WARN,
        "long_text": DEFAULT_LONG_TEXT,
        "max_examples": DEFAULT_MAX_EXAMPLES,
        "verbose": False,
    }


def parse_csv_text(text, as_of, opts=None):
    """Parse CSV text and return (records, findings)."""
    reader = csv.reader(io.StringIO(text))
    return _parse_reader(reader, "<text>", as_of, opts)


def parse_csv(path, as_of, opts=None, *, encoding=None):
    """Parse an Airtable table CSV export.

    Returns (records, findings). Rows with the wrong
    number of fields are reported and skipped, never
    a crash. Files default to UTF-8 with an optional BOM.
    The path "-" reads from stdin, using its existing text
    encoding unless an encoding is specified. The primary
    field is the first column unless opts names another one.
    """
    if path == "-" and encoding is None:
        reader = csv.reader(sys.stdin)
        return _parse_reader(reader, "stdin", as_of, opts)
    source = "stdin" if path == "-" else path
    if encoding is None:
        encoding = "utf-8-sig"
    try:
        if path == "-":
            raw_stdin = getattr(sys.stdin, "buffer", None)
            if raw_stdin is None:
                raise ValueError("--encoding requires a binary stdin stream")
            handle = io.TextIOWrapper(raw_stdin, encoding=encoding,
                                      newline="")
        else:
            handle = open(path, newline="", encoding=encoding)
    except LookupError as exc:
        raise ValueError("invalid text encoding %r" % encoding) from exc
    except OSError as exc:
        raise ValueError("cannot read %s: %s" % (path, exc))
    try:
        return _parse_reader(csv.reader(handle), source, as_of, opts)
    except UnicodeError as exc:
        raise ValueError("cannot decode %s as %r; use --encoding to specify "
                         "the CSV encoding" % (source, encoding)) from exc
    finally:
        if path == "-":
            handle.detach()
        else:
            handle.close()


def _parse_reader(reader, source, as_of, opts):
    """Parse rows from a csv reader into records and findings."""
    if opts is None:
        opts = default_opts()
    findings = []
    records = []
    try:
        header = next(reader)
    except StopIteration:
        raise ValueError("%s is empty, no header row found"
                         % source)
    except csv.Error as exc:
        raise ValueError("%s is not a readable CSV file: %s"
                         % (source, exc))
    header = [name.strip().lstrip("\ufeff")
              for name in header]
    if not header or all(not name for name in header):
        raise ValueError(
            "%s has no header row, so it does not look "
            "like an Airtable table export" % source)
    primary_index = 0
    if opts.get("primary"):
        wanted = normalize_header(opts["primary"])
        matches = [index for index, name in enumerate(header)
                   if normalize_header(name) == wanted]
        if not matches:
            raise ValueError(
                "%s has no column named %r for --primary "
                "(columns are: %s)"
                % (source, opts["primary"],
                   ", ".join(name or "(blank)"
                             for name in header)))
        primary_index = matches[0]
    # Header hygiene: a duplicated or blank column
    # name makes every downstream mapping guesswork.
    seen_headers = {}
    for index, name in enumerate(header):
        if not name:
            findings.append(Finding(
                "base", "blank-column-name", "warning",
                "column %d has a blank name, so imports "
                "and scripts cannot address it by name"
                % (index + 1)))
            continue
        key = normalize_header(name)
        if key in seen_headers:
            findings.append(Finding(
                "base", "duplicate-column-name", "error",
                "column name %r appears more than once "
                "(columns %d and %d), so imports mapping "
                "by name will silently pick one"
                % (name, seen_headers[key] + 1, index + 1)))
        else:
            seen_headers[key] = index
    for line_number, row in enumerate(reader, start=2):
        if not row:
            continue
        if len(row) != len(header):
            findings.append(Finding(
                "row %d" % line_number, "malformed-row",
                "error",
                "row has %d fields but the header has %d, "
                "so the row was skipped"
                % (len(row), len(header)),
                line=line_number))
            continue
        primary = row[primary_index].strip()
        label = primary or "row %d" % line_number
        records.append({
            "label": label,
            "primary": primary,
            "primary_index": primary_index,
            "headers": header,
            "values": row,
            "line": line_number,
        })
    return records, findings


def column_values(records, index):
    """Return every cell in one column, in row order."""
    return [record["values"][index] for record in records]


def audit(records, as_of, opts=None):
    """Audit parsed records and return findings."""
    if opts is None:
        opts = default_opts()
    findings = []
    if not records:
        return findings
    header = records[0]["headers"]
    primary_index = records[0]["primary_index"]
    primary_name = header[primary_index] or "primary field"
    types = [detect_column_type(column_values(records, index))
             for index in range(len(header))]
    skipped = [note for kind, note in SKIPPED_BY_TYPE.items()
               if kind not in types]
    for record in records:
        record["column_types"] = types
        record["skipped_checks"] = skipped

    def add(record, code, severity, message):
        findings.append(Finding(record["label"], code,
                                severity, message,
                                line=record["line"]))

    def add_base(code, severity, message):
        findings.append(Finding("base", code, severity,
                                message))

    # Primary field checks. The primary field is the
    # record's name everywhere in Airtable, so a blank
    # or duplicated one breaks linked records, search,
    # and every report grouped by it.
    first_primary = {}
    first_folded = {}
    for record in records:
        primary = record["primary"]
        if not primary:
            if all(not value.strip()
                   for value in record["values"]):
                add(record, "empty-record", "warning",
                    "record is blank in every column, so "
                    "it inflates counts and exports as a "
                    "ghost row")
            else:
                add(record, "blank-primary", "error",
                    "primary field %r is blank, so the "
                    "record has no name in linked fields, "
                    "search, or grouped views"
                    % primary_name)
            continue
        folded = normalize_value(primary)
        if folded in PLACEHOLDER_PRIMARY:
            add(record, "placeholder-primary", "warning",
                "primary field value %r is a bare "
                "placeholder, so the record cannot be "
                "told apart from unfinished work"
                % primary)
        if LEADING_ZERO_RE.match(primary):
            add(record, "primary-leading-zero", "warning",
                "primary field value %r is a number with "
                "leading zeros stored as text, so a "
                "spreadsheet round trip will strip the "
                "zeros and break lookups" % primary)
        key = " ".join(primary.lower().split())
        original = first_primary.get(key)
        if original is not None:
            add(record, "duplicate-primary", "error",
                "primary field value %r duplicates row %d, "
                "so linked records and lookups cannot "
                "tell the two records apart"
                % (primary, original["line"]))
            continue
        first_primary[key] = record
        if not folded:
            continue
        original = first_folded.get(folded)
        if original is None:
            first_folded[folded] = record
        else:
            add(record, "near-duplicate-primary", "warning",
                "primary field value %r matches %r on row %d "
                "when spaces and punctuation are ignored"
                % (primary, original["primary"], original["line"]))

    # Duplicate full rows: every cell identical to an
    # earlier record, the classic double import.
    first_row = {}
    for record in records:
        key = tuple(value.strip()
                    for value in record["values"])
        if all(not value for value in key):
            continue
        original = first_row.get(key)
        if original is None:
            first_row[key] = record
        else:
            add(record, "duplicate-row", "error",
                "row is identical in every column to "
                "row %d, so the record was imported or "
                "pasted twice" % original["line"])

    # Per-cell checks, driven by the detected type of
    # each column. Blank cells are judged by the
    # column blank rate below, not one by one.
    for record in records:
        whitespace_columns = []
        for index, raw in enumerate(record["values"]):
            name = header[index] or "column %d" % (index + 1)
            value = raw.strip()
            if raw != value and value:
                whitespace_columns.append(name)
            if not value:
                continue
            kind = types[index]
            if kind == "email" and not is_valid_email(value):
                add(record, "invalid-email", "error",
                    "%s value %r is not a valid email "
                    "address, so mail merges and "
                    "notifications will bounce or skip "
                    "this record" % (name, value))
            elif kind == "url" and not is_valid_url(value):
                add(record, "invalid-url", "error",
                    "%s value %r is not a valid web "
                    "address, so the link is broken for "
                    "anyone who clicks it" % (name, value))
            elif kind == "date":
                parsed = parse_timestamp(value)
                if parsed is None:
                    add(record, "invalid-date", "error",
                        "%s value %r is not a readable "
                        "date, so date filters and "
                        "calendars will skip this record"
                        % (name, value))
                elif parsed > as_of + timedelta(
                        days=FAR_FUTURE_DAYS):
                    add(record, "far-future-date", "warning",
                        "%s date %s is more than %d years "
                        "after the audit date, which is "
                        "almost always a mistyped year"
                        % (name,
                           parsed.strftime("%Y-%m-%d"),
                           FAR_FUTURE_DAYS // 365))
                elif parsed.year < FAR_PAST_YEAR:
                    add(record, "far-past-date", "warning",
                        "%s date %s is before %d, which is "
                        "almost always a mistyped year"
                        % (name,
                           parsed.strftime("%Y-%m-%d"),
                           FAR_PAST_YEAR))
            elif kind == "number":
                if is_formatted_number(value):
                    add(record, "formatted-number", "warning",
                        "%s value %r is a number wearing "
                        "text formatting (currency symbol, "
                        "thousands commas, or percent), so "
                        "rollups and sorts treat it as text"
                        % (name, value))
                elif not is_plain_number(value):
                    add(record, "text-in-numeric", "error",
                        "%s value %r is text in a numeric "
                        "column, so sums, averages, and "
                        "rollups will skip or misread this "
                        "record" % (name, value))
            elif kind == "attachment":
                for url in attachment_urls(value):
                    if signed_url_expired(url, as_of):
                        add(record, "expired-attachment-url",
                            "warning",
                            "%s attachment link is a signed "
                            "URL, and signed Airtable links "
                            "expire shortly after export, so "
                            "the stored link is dead; keep "
                            "the file, not the link" % name)
                        break
            if len(value) > opts["long_text"]:
                add(record, "very-long-text", "warning",
                    "%s cell holds %d characters, over "
                    "the %d character limit, which "
                    "usually means a pasted document or "
                    "email thread landed in one record"
                    % (name, len(value), opts["long_text"]))
        if whitespace_columns:
            add(record, "whitespace-value", "warning",
                "value in %s has leading or trailing "
                "whitespace, so exact-match filters and "
                "lookups miss this record"
                % ", ".join(repr(name)
                            for name in whitespace_columns))

    # Whole-column checks.
    total = len(records)
    for index, name in enumerate(header):
        label = name or "column %d" % (index + 1)
        values = column_values(records, index)
        filled = [value.strip() for value in values
                  if value.strip()]
        blank = total - len(filled)
        if not filled:
            add_base("blank-column", "warning",
                     "column %r is blank in every record, "
                     "so it is either dead schema or a "
                     "field nobody fills in" % label)
            continue
        blank_share = 100.0 * blank / total
        if blank and blank_share >= opts["blank_warn"] \
                and index != primary_index:
            add_base("high-blank-rate", "warning",
                     "column %r is blank in %d of %d "
                     "records (%d%%, at or over the %d%% "
                     "limit), so reports built on it "
                     "describe a minority of the base"
                     % (label, blank, total,
                        round(blank_share),
                        opts["blank_warn"]))
        distinct = Counter(filled)
        if len(distinct) == 1 and len(filled) >= 3:
            add_base("single-value-column", "warning",
                     "column %r holds the single value %r "
                     "in all %d filled records, so it "
                     "separates nothing and may be a "
                     "stuck default"
                     % (label, filled[0], len(filled)))
        kind = types[index]
        if kind == "date":
            families = Counter(
                date_format_family(value) for value in filled
                if parse_timestamp(value) is not None)
            if len(families) > 1:
                add_base("mixed-date-formats", "warning",
                         "column %r mixes date formats "
                         "(%s), so the column was filled "
                         "from more than one source and "
                         "text sorts misorder it"
                         % (label, ", ".join(
                             "%s x%d" % item for item in
                             sorted(families.items()))))
        if kind == "checkbox":
            forms = set()
            for value in filled:
                lowered = value.lower()
                if lowered in ("checked", "unchecked"):
                    forms.add("checked/unchecked")
                elif lowered in ("true", "false"):
                    forms.add("true/false")
                elif lowered in ("1", "0"):
                    forms.add("1/0")
                elif lowered in ("yes", "no", "y", "n", "x"):
                    forms.add("yes/no")
            if len(forms) > 1:
                add_base("mixed-checkbox-values", "warning",
                         "column %r mixes checkbox spellings "
                         "(%s), so filters written for one "
                         "spelling miss the others"
                         % (label, ", ".join(sorted(forms))))
        if kind == "select":
            # Case variants: Done, done, DONE.
            by_lower = defaultdict(set)
            for value in distinct:
                by_lower[value.lower()].add(value)
            for key in sorted(by_lower):
                variants = sorted(by_lower[key])
                if len(variants) > 1:
                    add_base("select-case-variants", "warning",
                             "column %r holds %s, select "
                             "values that differ only by "
                             "case, so grouped views split "
                             "one option into several"
                             % (label, " and ".join(
                                 repr(v) for v in variants)))
            # Near duplicates: In Progress, In-Progress,
            # "In  Progress" once punctuation and
            # spacing are folded away.
            by_folded = defaultdict(set)
            for value in distinct:
                by_folded[normalize_value(value)].add(value)
            for key in sorted(by_folded):
                variants = sorted(by_folded[key])
                lowered = {v.lower() for v in variants}
                if len(variants) > 1 and len(lowered) > 1:
                    add_base("select-near-duplicates",
                             "warning",
                             "column %r holds %s, select "
                             "values that differ only by "
                             "whitespace or punctuation, so "
                             "grouped views split one option "
                             "into several"
                             % (label, " and ".join(
                                 repr(v) for v in variants)))
    return findings


def risk_level(score):
    """Return the risk level for a per-record risk score."""
    if score >= 20:
        return "HIGH"
    if score >= 6:
        return "MEDIUM"
    return "LOW"


def summarize(records, findings, as_of, opts=None):
    """Return the summary counts for records and findings."""
    if opts is None:
        opts = default_opts()
    errors = [item for item in findings
              if item.severity == "error"]
    warnings = [item for item in findings
                if item.severity == "warning"]
    by_line = defaultdict(lambda: [0, 0])
    for item in findings:
        if item.line is None:
            continue
        if item.severity == "error":
            by_line[item.line][0] += 1
        else:
            by_line[item.line][1] += 1

    per_record = []
    for record in records:
        record_errors, record_warnings = by_line[record["line"]]
        score = 10 * record_errors + 3 * record_warnings
        per_record.append({
            "record": record["label"],
            "errors": record_errors,
            "warnings": record_warnings,
            "score": score,
            "risk": risk_level(score),
        })
    per_record.sort(key=lambda entry: (-entry["score"],
                                       entry["record"]))

    header = records[0]["headers"] if records else []
    primary_index = (records[0]["primary_index"]
                     if records else 0)
    types = (records[0].get("column_types")
             if records else None)
    if types is None:
        types = [detect_column_type(
            column_values(records, index))
            for index in range(len(header))]
    per_column = []
    for index, name in enumerate(header):
        values = column_values(records, index)
        filled = [value.strip() for value in values
                  if value.strip()]
        blank = len(values) - len(filled)
        per_column.append({
            "column": name or "column %d" % (index + 1),
            "type": types[index],
            "primary": index == primary_index,
            "filled": len(filled),
            "blank": blank,
            "blank_percent": (round(100.0 * blank / len(values))
                              if values else 0),
            "distinct": len(set(filled)),
        })

    def count_code(code):
        return sum(1 for item in findings if item.code == code)

    skipped = (records[0].get("skipped_checks", [])
               if records else [])
    denom = max(len(records), 1)
    health = max(
        0, 100 - (100 * len(errors)
                  + 20 * len(warnings)) // denom)
    by_code = Counter(item.code for item in findings)
    return {
        "records": len(records),
        "columns": len(header),
        "primary_column": (header[primary_index]
                           if header else ""),
        "findings": len(findings),
        "errors": len(errors),
        "warnings": len(warnings),
        "health_score": health,
        "duplicate_primary": count_code("duplicate-primary"),
        "blank_primary": count_code("blank-primary"),
        "duplicate_rows": count_code("duplicate-row"),
        "invalid_emails": count_code("invalid-email"),
        "invalid_urls": count_code("invalid-url"),
        "invalid_dates": count_code("invalid-date"),
        "text_in_numeric": count_code("text-in-numeric"),
        "blank_columns": count_code("blank-column"),
        "skipped_checks": skipped,
        "findings_by_code": dict(sorted(
            by_code.items(),
            key=lambda item: (-item[1], item[0]))),
        "per_column": per_column,
        "per_record": per_record,
    }


def render_text(summary, findings, opts, as_of):
    """Render the text report."""
    lines = []
    lines.append("airtable-base-doctor %s" % VERSION)
    lines.append("Records: %d  Columns: %d  "
                 "Primary field: %s"
                 % (summary["records"], summary["columns"],
                    summary["primary_column"] or "-"))
    lines.append(
        "Audit date: %s  Blank warning at: %d%%  "
        "Long text over: %d chars"
        % (as_of.strftime("%Y-%m-%d %H:%M"),
           opts["blank_warn"], opts["long_text"]))
    lines.append("Health score: %d/100"
                 % summary["health_score"])
    lines.append("Errors: %d  Warnings: %d"
                 % (summary["errors"],
                    summary["warnings"]))
    lines.append("Duplicate primary: %d  Blank primary: %d  "
                 "Duplicate rows: %d"
                 % (summary["duplicate_primary"],
                    summary["blank_primary"],
                    summary["duplicate_rows"]))
    lines.append("Invalid emails: %d  Invalid URLs: %d  "
                 "Invalid dates: %d  Text in numeric: %d"
                 % (summary["invalid_emails"],
                    summary["invalid_urls"],
                    summary["invalid_dates"],
                    summary["text_in_numeric"]))
    if summary["skipped_checks"]:
        lines.append("Skipped checks (no matching column): %s"
                     % "; ".join(summary["skipped_checks"]))
    if summary["per_column"]:
        lines.append("")
        lines.append("Columns:")
        lines.append("%-24s %-11s %7s %6s %9s %9s"
                     % ("column", "type", "filled",
                        "blank", "blank %", "distinct"))
        for entry in summary["per_column"]:
            name = entry["column"]
            if entry["primary"]:
                name += " *"
            lines.append("%-24s %-11s %7d %6d %8d%% %9d"
                         % (name[:24], entry["type"],
                            entry["filled"], entry["blank"],
                            entry["blank_percent"],
                            entry["distinct"]))
        lines.append("(* = primary field)")
    lines.append("")
    lines.append("Per-record health table (riskiest first):")
    lines.append("%-32s %6s %8s %5s %-6s"
                 % ("record", "errors", "warnings",
                    "score", "risk"))
    for entry in summary["per_record"]:
        lines.append("%-32s %6d %8d %5d %-6s"
                     % (entry["record"][:32],
                        entry["errors"], entry["warnings"],
                        entry["score"], entry["risk"]))
    if findings:
        lines.append("")
        lines.append("Findings by code:")
        for code, count in \
                summary["findings_by_code"].items():
            lines.append("  %s x%d" % (code, count))
        lines.append("")
        lines.append("Findings:")
        grouped = defaultdict(list)
        for item in findings:
            grouped[(item.severity, item.code)].append(item)
        for (severity, code), group in sorted(
                grouped.items(),
                key=lambda kv: (
                    0 if kv[0][0] == "error" else 1,
                    -len(kv[1]), kv[0][1])):
            lines.append("[%s] %s x%d"
                         % (severity.upper(), code,
                            len(group)))
            if opts["verbose"]:
                shown = group
            else:
                shown = group[:opts["max_examples"]]
            for item in shown:
                lines.append("  %s: %s"
                             % (item.record, item.message))
            if len(group) > len(shown):
                lines.append(
                    "  ... and %d more (use --verbose)"
                    % (len(group) - len(shown)))
    else:
        lines.append("")
        lines.append("No findings. This export is clean.")
    return "\n".join(lines) + "\n"


def render_json(summary, findings, as_of):
    """Render the JSON report."""
    report = {
        "tool": "airtable-base-doctor",
        "version": VERSION,
        "as_of": as_of.strftime("%Y-%m-%dT%H:%M:%S"),
        "summary": summary,
        "findings": [item.as_dict() for item in findings],
    }
    return json.dumps(report, indent=2) + "\n"


def render_csv(findings):
    """Render findings as CSV, one finding per row."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["record", "code", "severity", "message"])
    for item in findings:
        writer.writerow([item.record, item.code,
                         item.severity, item.message])
    return buffer.getvalue()


def parse_as_of(text):
    """Parse an --as-of date into an aware datetime, or None."""
    if text is None:
        return datetime.now(timezone.utc)
    return parse_timestamp(text)


def build_parser():
    """Build the command line parser."""
    parser = argparse.ArgumentParser(
        prog="airtable-base-doctor",
        description="Audit an Airtable table CSV export "
                    "for duplicate and blank primary "
                    "values, invalid emails, URLs and "
                    "dates, text in numeric columns, and "
                    "select values that differ only by "
                    "case or punctuation.")
    parser.add_argument("csv_file",
                        help="Airtable table CSV to audit, "
                        "or - to read from stdin")
    parser.add_argument(
        "--encoding", metavar="NAME",
        help="input encoding, for example latin-1 or windows-1252 "
        "(files default to UTF-8 with optional BOM)")
    parser.add_argument(
        "--primary", default=None,
        help="name of the primary field column "
        "(default: the first column)")
    parser.add_argument(
        "--blank-warn", type=int,
        default=DEFAULT_BLANK_WARN,
        help="warn when a column is blank in at least "
        "this percent of records (default: 50)")
    parser.add_argument(
        "--long-text", type=int,
        default=DEFAULT_LONG_TEXT,
        help="warn when a cell holds more than this "
        "many characters (default: 1000)")
    parser.add_argument(
        "--as-of", default=None,
        help="date to judge far-off dates and expired "
        "signed URLs against, for example 2026-12-26 "
        "(default: now)")
    parser.add_argument(
        "--format", choices=["text", "json", "csv"],
        default=None,
        help="report format; csv is one finding per "
        "row (default: text)")
    parser.add_argument("--json", action="store_true",
                        help="emit JSON instead of text")
    parser.add_argument("--check", action="store_true",
                        help="exit 1 if any error is found")
    parser.add_argument(
        "--strict", action="store_true",
        help="also exit 1 on warnings")
    parser.add_argument(
        "--fail-on", choices=["error", "warning",
                              "never"],
        default="error",
        help="severity that makes the run exit 1 "
        "(default: error; never is report only)")
    parser.add_argument(
        "--verbose", action="store_true",
        help="show every finding, not just examples")
    parser.add_argument(
        "--max-examples", type=int,
        default=DEFAULT_MAX_EXAMPLES,
        help="findings shown per code in the text "
        "report (default: 5)")
    parser.add_argument("--out", default=None,
                        help="write the report to a file")
    parser.add_argument("--version", action="version",
                        version="airtable-base-doctor "
                        + VERSION)
    return parser


def main(argv=None):
    """Run the CLI and return the exit code."""
    args = build_parser().parse_args(argv)
    for name, value in (
            ("--max-examples", args.max_examples),
            ("--long-text", args.long_text)):
        if value < 0:
            print("error: %s must be at least 0" % name,
                  file=sys.stderr)
            return 2
    if not 0 <= args.blank_warn <= 100:
        print("error: --blank-warn must be between 0 "
              "and 100", file=sys.stderr)
        return 2
    as_of = parse_as_of(args.as_of)
    if as_of is None:
        print("error: --as-of %r is not a readable date"
              % args.as_of, file=sys.stderr)
        return 2
    opts = default_opts()
    opts.update({
        "primary": args.primary,
        "blank_warn": args.blank_warn,
        "long_text": args.long_text,
        "max_examples": args.max_examples,
        "verbose": args.verbose,
    })
    try:
        records, findings = parse_csv(args.csv_file, as_of,
                                      opts, encoding=args.encoding)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    findings.extend(audit(records, as_of, opts))
    summary = summarize(records, findings, as_of, opts)
    report_format = args.format or "text"
    if args.json:
        report_format = "json"
    if report_format == "json":
        report = render_json(summary, findings, as_of)
    elif report_format == "csv":
        report = render_csv(findings)
    else:
        report = render_text(summary, findings, opts,
                             as_of)
    if args.out is not None:
        try:
            with open(args.out, "w",
                      encoding="utf-8") as handle:
                handle.write(report)
        except OSError as exc:
            print("error: cannot write %s: %s"
                  % (args.out, exc), file=sys.stderr)
            return 2
    else:
        sys.stdout.write(report)
    fail_on = args.fail_on
    if args.strict:
        fail_on = "warning"
    elif args.check:
        fail_on = "error"
    if fail_on == "never":
        return 0
    if summary["errors"]:
        return 1
    if fail_on == "warning" and summary["warnings"]:
        return 1
    return 0


def main_entry():
    """Console script entry point."""
    sys.exit(main())


if __name__ == "__main__":
    main_entry()
