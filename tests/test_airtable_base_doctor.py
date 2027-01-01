"""Tests for airtable_base_doctor."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import airtable_base_doctor as doctor

AS_OF = datetime(2026, 12, 26, tzinfo=timezone.utc)
EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")


def audit_text(text, **opt_overrides):
    opts = doctor.default_opts()
    opts.update(opt_overrides)
    records, findings = doctor.parse_csv_text(text, AS_OF, opts)
    findings.extend(doctor.audit(records, AS_OF, opts))
    return records, findings


def audit_rows(header, rows, **opt_overrides):
    lines = [",".join(header)]
    for row in rows:
        cells = []
        for value in row:
            value = str(value)
            if "," in value or '"' in value:
                value = '"%s"' % value.replace('"', '""')
            cells.append(value)
        lines.append(",".join(cells))
    return audit_text("\n".join(lines) + "\n", **opt_overrides)


def codes(findings):
    return [item.code for item in findings]


def run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = doctor.main(argv)
    return code, out.getvalue(), err.getvalue()


def write_temp(text):
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".csv", delete=False, encoding="utf-8")
    handle.write(text)
    handle.close()
    return handle.name


class TestParsingHelpers(unittest.TestCase):
    def test_parse_timestamp_iso_z(self):
        parsed = doctor.parse_timestamp("2026-12-12T09:30:00Z")
        self.assertEqual(parsed.hour, 9)
        self.assertEqual(parsed.tzinfo, timezone.utc)

    def test_parse_timestamp_iso_offset(self):
        parsed = doctor.parse_timestamp("2026-12-12T09:30:00+02:00")
        self.assertEqual(parsed.utcoffset().total_seconds(), 7200)

    def test_parse_timestamp_space_form(self):
        parsed = doctor.parse_timestamp("2026-12-12 09:30")
        self.assertEqual((parsed.month, parsed.day), (12, 12))

    def test_parse_timestamp_plain_date(self):
        parsed = doctor.parse_timestamp("2026-12-26")
        self.assertEqual(parsed.year, 2026)

    def test_parse_timestamp_month_name(self):
        parsed = doctor.parse_timestamp("Dec 26, 2026")
        self.assertEqual((parsed.month, parsed.day), (12, 26))

    def test_parse_timestamp_day_month_name(self):
        parsed = doctor.parse_timestamp("26 Dec 2026")
        self.assertEqual((parsed.month, parsed.day), (12, 26))

    def test_parse_timestamp_slash(self):
        parsed = doctor.parse_timestamp("26/12/2026")
        self.assertEqual((parsed.month, parsed.day), (12, 26))

    def test_parse_timestamp_dotted(self):
        parsed = doctor.parse_timestamp("26.12.2026")
        self.assertEqual((parsed.month, parsed.day), (12, 26))

    def test_parse_timestamp_invalid(self):
        self.assertIsNone(doctor.parse_timestamp("next Friday"))

    def test_parse_timestamp_bad_month(self):
        self.assertIsNone(doctor.parse_timestamp("2026-13-45"))

    def test_parse_timestamp_blank(self):
        self.assertIsNone(doctor.parse_timestamp("  "))

    def test_parse_timestamp_none(self):
        self.assertIsNone(doctor.parse_timestamp(None))

    def test_normalize_header_folds(self):
        self.assertEqual(doctor.normalize_header("Due_Date"),
                         "due date")
        self.assertEqual(doctor.normalize_header("DUE-DATE"),
                         "due date")

    def test_normalize_value_folds_punctuation(self):
        self.assertEqual(doctor.normalize_value("Acme Corp!"),
                         doctor.normalize_value("acme-corp"))

    def test_valid_email(self):
        self.assertTrue(doctor.is_valid_email("sara@example.com"))

    def test_valid_email_plus(self):
        self.assertTrue(
            doctor.is_valid_email("sara+ops@example.co.uk"))

    def test_invalid_email_no_tld(self):
        self.assertFalse(doctor.is_valid_email("sara@example"))

    def test_invalid_email_no_at(self):
        self.assertFalse(doctor.is_valid_email("not-an-email"))

    def test_invalid_email_space(self):
        self.assertFalse(doctor.is_valid_email("sara @example.com"))

    def test_valid_url(self):
        self.assertTrue(
            doctor.is_valid_url("https://example.com/path"))

    def test_valid_url_http(self):
        self.assertTrue(doctor.is_valid_url("http://example.com"))

    def test_invalid_url_scheme_typo(self):
        self.assertFalse(doctor.is_valid_url("htp://example.com"))

    def test_invalid_url_no_scheme(self):
        self.assertFalse(doctor.is_valid_url("www.example.com"))

    def test_invalid_url_no_tld(self):
        self.assertFalse(doctor.is_valid_url("https://example"))

    def test_invalid_url_space(self):
        self.assertFalse(
            doctor.is_valid_url("https://exa mple.com"))

    def test_looks_like_url_www(self):
        self.assertTrue(doctor.looks_like_url("www.example.com"))

    def test_looks_like_url_bare_domain(self):
        self.assertTrue(doctor.looks_like_url("example.com/x"))

    def test_looks_like_url_word(self):
        self.assertFalse(doctor.looks_like_url("hello"))

    def test_looks_like_date_iso(self):
        self.assertTrue(doctor.looks_like_date("2026-12-26"))

    def test_looks_like_date_bad_month_still_shaped(self):
        self.assertTrue(doctor.looks_like_date("2026-13-45"))

    def test_looks_like_date_month_name(self):
        self.assertTrue(doctor.looks_like_date("Dec 26, 2026"))

    def test_looks_like_date_word(self):
        self.assertFalse(doctor.looks_like_date("soon"))

    def test_date_family_iso(self):
        self.assertIn("ISO", doctor.date_format_family("2026-12-26"))

    def test_date_family_slash(self):
        self.assertIn("slash",
                      doctor.date_format_family("26/12/2026"))

    def test_date_family_month_name(self):
        self.assertEqual(doctor.date_format_family("Dec 26, 2026"),
                         "month name")

    def test_date_family_dotted(self):
        self.assertEqual(doctor.date_format_family("26.12.2026"),
                         "dotted")

    def test_plain_number_int(self):
        self.assertTrue(doctor.is_plain_number("12000"))

    def test_plain_number_decimal(self):
        self.assertTrue(doctor.is_plain_number("-12.50"))

    def test_plain_number_rejects_currency(self):
        self.assertFalse(doctor.is_plain_number("$12"))

    def test_formatted_number_currency_commas(self):
        self.assertTrue(doctor.is_formatted_number("$1,200"))

    def test_formatted_number_percent(self):
        self.assertTrue(doctor.is_formatted_number("12.5%"))

    def test_formatted_number_accounting(self):
        self.assertTrue(doctor.is_formatted_number("(1,200)"))

    def test_formatted_number_plain_is_not(self):
        self.assertFalse(doctor.is_formatted_number("1200"))

    def test_formatted_number_word_is_not(self):
        self.assertFalse(doctor.is_formatted_number("about 8000"))

    def test_parse_checkbox_checked(self):
        self.assertIs(doctor.parse_checkbox("checked"), True)

    def test_parse_checkbox_unchecked(self):
        self.assertIs(doctor.parse_checkbox("unchecked"), False)

    def test_parse_checkbox_true_false(self):
        self.assertIs(doctor.parse_checkbox("TRUE"), True)
        self.assertIs(doctor.parse_checkbox("false"), False)

    def test_parse_checkbox_unknown(self):
        self.assertIsNone(doctor.parse_checkbox("maybe"))

    def test_attachment_urls_extracted(self):
        urls = doctor.attachment_urls(
            "a.pdf (https://example.com/a.pdf)")
        self.assertEqual(urls, ["https://example.com/a.pdf"])

    def test_attachment_urls_none(self):
        self.assertEqual(doctor.attachment_urls("plain"), [])

    def test_signed_url_airtable_host(self):
        self.assertTrue(doctor.signed_url_expired(
            "https://dl.airtable.com/x/file.pdf", AS_OF))

    def test_signed_url_past_expiry(self):
        self.assertTrue(doctor.signed_url_expired(
            "https://example.com/f?Expires=1700000000", AS_OF))

    def test_signed_url_future_expiry(self):
        future = int((AS_OF + timedelta(days=30)).timestamp())
        self.assertFalse(doctor.signed_url_expired(
            "https://example.com/f?Expires=%d" % future, AS_OF))

    def test_signed_url_signature_param(self):
        self.assertTrue(doctor.signed_url_expired(
            "https://example.com/f?X-Amz-Signature=abc", AS_OF))

    def test_signed_url_plain(self):
        self.assertFalse(doctor.signed_url_expired(
            "https://example.com/file.pdf", AS_OF))


class TestTypeDetection(unittest.TestCase):
    def test_shape_email(self):
        self.assertEqual(doctor.value_shape("a@example.com"),
                         "email")

    def test_shape_broken_email_still_email(self):
        self.assertEqual(doctor.value_shape("a@example"), "email")

    def test_shape_url(self):
        self.assertEqual(doctor.value_shape("https://example.com"),
                         "url")

    def test_shape_date(self):
        self.assertEqual(doctor.value_shape("2026-12-26"), "date")

    def test_shape_number(self):
        self.assertEqual(doctor.value_shape("42.5"), "number")

    def test_shape_formatted_number(self):
        self.assertEqual(doctor.value_shape("$1,200"), "number")

    def test_shape_checkbox(self):
        self.assertEqual(doctor.value_shape("checked"), "checkbox")

    def test_shape_attachment(self):
        self.assertEqual(
            doctor.value_shape("a.pdf (https://example.com/a)"),
            "attachment")

    def test_shape_text(self):
        self.assertEqual(doctor.value_shape("hello world"), "text")

    def test_shape_blank(self):
        self.assertEqual(doctor.value_shape("  "), "blank")

    def test_detect_email_column_with_one_bad(self):
        values = ["a@example.com", "b@example.com", "broken"]
        self.assertEqual(doctor.detect_column_type(values), "email")

    def test_detect_url_column(self):
        values = ["https://a.example.com", "https://b.example.com",
                  "www.broken"]
        self.assertEqual(doctor.detect_column_type(values), "url")

    def test_detect_date_column(self):
        values = ["2026-01-01", "2026-02-01", "2026-13-01"]
        self.assertEqual(doctor.detect_column_type(values), "date")

    def test_detect_number_column(self):
        values = ["10", "20", "about 30"]
        self.assertEqual(doctor.detect_column_type(values), "number")

    def test_detect_checkbox_column(self):
        values = ["checked", "unchecked", "checked"]
        self.assertEqual(doctor.detect_column_type(values),
                         "checkbox")

    def test_detect_select_column(self):
        values = ["Done", "To Do"] * 4
        self.assertEqual(doctor.detect_column_type(values), "select")

    def test_detect_text_column(self):
        values = ["alpha one", "beta two", "gamma three",
                  "delta four", "epsilon five"]
        self.assertEqual(doctor.detect_column_type(values), "text")

    def test_detect_blank_column(self):
        self.assertEqual(doctor.detect_column_type(["", " "]),
                         "blank")

    def test_detect_ignores_blanks(self):
        values = ["a@example.com", "", "b@example.com", ""]
        self.assertEqual(doctor.detect_column_type(values), "email")

    def test_detect_single_checkbox_word_not_checkbox(self):
        self.assertNotEqual(
            doctor.detect_column_type(["checked", "notes here"]),
            "checkbox")


class TestParsing(unittest.TestCase):
    def test_empty_file_rejected(self):
        with self.assertRaises(ValueError):
            doctor.parse_csv_text("", AS_OF)

    def test_blank_header_rejected(self):
        with self.assertRaises(ValueError):
            doctor.parse_csv_text(",\n1,2\n", AS_OF)

    def test_header_only_no_records(self):
        records, findings = audit_text("Name,Status\n")
        self.assertEqual(records, [])
        self.assertEqual(findings, [])

    def test_malformed_row_reported_and_skipped(self):
        records, findings = audit_text(
            "Name,Status\nAlpha,Done\nBroken\nBeta,Done\n")
        self.assertEqual(len(records), 2)
        self.assertIn("malformed-row", codes(findings))

    def test_bom_header_handled(self):
        records, _ = audit_text("\ufeffName,Status\nAlpha,Done\n")
        self.assertEqual(records[0]["headers"][0], "Name")

    def test_duplicate_column_name_error(self):
        _, findings = audit_text("Name,Name\nAlpha,Beta\n")
        self.assertIn("duplicate-column-name", codes(findings))

    def test_duplicate_column_name_case_insensitive(self):
        _, findings = audit_text("Name,name\nAlpha,Beta\n")
        self.assertIn("duplicate-column-name", codes(findings))

    def test_blank_column_name_warning(self):
        _, findings = audit_text("Name,\nAlpha,Beta\n")
        self.assertIn("blank-column-name", codes(findings))

    def test_primary_defaults_to_first_column(self):
        records, _ = audit_text("Name,Code\nAlpha,A1\n")
        self.assertEqual(records[0]["primary"], "Alpha")

    def test_primary_flag_names_column(self):
        records, _ = audit_text(
            "Name,Code\nAlpha,A1\n", primary="Code")
        self.assertEqual(records[0]["primary"], "A1")

    def test_primary_flag_case_insensitive(self):
        records, _ = audit_text(
            "Name,Code\nAlpha,A1\n", primary="code")
        self.assertEqual(records[0]["primary_index"], 1)

    def test_primary_unknown_column_rejected(self):
        with self.assertRaises(ValueError):
            audit_text("Name,Code\nAlpha,A1\n", primary="Nope")

    def test_blank_lines_skipped(self):
        records, findings = audit_text(
            "Name,Status\nAlpha,Done\n\nBeta,Done\n")
        self.assertEqual(len(records), 2)
        self.assertNotIn("malformed-row", codes(findings))

    def test_quoted_commas_kept(self):
        records, _ = audit_text(
            'Name,Notes\nAlpha,"one, two"\n')
        self.assertEqual(records[0]["values"][1], "one, two")


class TestPrimaryChecks(unittest.TestCase):
    def test_near_duplicate_primary_names_both_values(self):
        _, findings = audit_rows(
            ["Name"], [["Apollo Website"], ["Apollo-Website"]])
        self.assertEqual(codes(findings), ["near-duplicate-primary"])
        warning = findings[0]
        self.assertEqual(warning.severity, "warning")
        self.assertEqual(warning.line, 3)
        self.assertIn("Apollo Website", warning.message)
        self.assertIn("Apollo-Website", warning.message)

    def test_exact_primary_not_also_near_duplicate(self):
        _, findings = audit_rows(
            ["Name"], [["Apollo Website"], ["apollo  website"]])
        self.assertEqual(codes(findings), ["duplicate-primary"])

    def test_near_duplicate_primary_skips_repeated_variant(self):
        _, findings = audit_rows(
            ["ID", "Name"], [["A", "Apollo Website"],
                             ["B", "Apollo-Website"],
                             ["C", "APOLLO-WEBSITE"]], primary="Name")
        self.assertEqual(codes(findings).count("near-duplicate-primary"), 1)
        self.assertEqual(codes(findings).count("duplicate-primary"), 1)

    def test_distinct_words_and_punctuation_only_do_not_collide(self):
        _, findings = audit_rows(
            ["Name"], [["Apollo Website"], ["Apollo Web App"], ["!"], ["?"]])
        self.assertNotIn("near-duplicate-primary", codes(findings))

    def test_duplicate_primary_error(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["Alpha", "Done"], ["Alpha", "To Do"],
             ["Beta", "Done"], ["Gamma", "To Do"]])
        self.assertEqual(codes(findings).count("duplicate-primary"),
                         1)

    def test_duplicate_primary_case_insensitive(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["Alpha", "Done"], ["ALPHA", "To Do"],
             ["Beta", "Done"], ["Gamma", "To Do"]])
        self.assertIn("duplicate-primary", codes(findings))

    def test_duplicate_primary_whitespace_collapsed(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["Alpha Corp", "Done"], ["Alpha  Corp", "To Do"],
             ["Beta", "Done"], ["Gamma", "To Do"]])
        self.assertIn("duplicate-primary", codes(findings))

    def test_blank_primary_error(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["Alpha", "Done"], ["", "To Do"],
             ["Beta", "Done"], ["Gamma", "To Do"]])
        self.assertIn("blank-primary", codes(findings))

    def test_empty_record_warning_not_blank_primary(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["Alpha", "Done"], ["", ""],
             ["Beta", "Done"], ["Gamma", "To Do"]])
        self.assertIn("empty-record", codes(findings))
        self.assertNotIn("blank-primary", codes(findings))

    def test_placeholder_primary_warning(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["Untitled", "Done"], ["Beta", "Done"],
             ["Gamma", "To Do"], ["Delta", "Done"]])
        self.assertIn("placeholder-primary", codes(findings))

    def test_leading_zero_primary_warning(self):
        _, findings = audit_rows(
            ["Code", "Status"],
            [["00123", "Done"], ["00456", "Done"],
             ["00789", "To Do"], ["01011", "Done"]])
        self.assertEqual(
            codes(findings).count("primary-leading-zero"), 4)

    def test_zero_alone_no_leading_zero_warning(self):
        _, findings = audit_rows(
            ["Code", "Status"],
            [["0", "Done"], ["1", "Done"],
             ["2", "To Do"], ["3", "Done"]])
        self.assertNotIn("primary-leading-zero", codes(findings))

    def test_duplicate_full_row_error(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["Alpha", "Done"], ["Beta", "To Do"],
             ["Alpha", "Done"], ["Gamma", "Done"]])
        self.assertIn("duplicate-row", codes(findings))

    def test_duplicate_row_ignores_surrounding_space(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["Alpha", "Done"], ["Beta", "To Do"],
             [" Alpha ", "Done"], ["Gamma", "Done"]])
        self.assertIn("duplicate-row", codes(findings))


class TestTypedColumnChecks(unittest.TestCase):
    def test_invalid_email_flagged(self):
        _, findings = audit_rows(
            ["Name", "Email"],
            [["A", "a@example.com"], ["B", "b@example.com"],
             ["C", "broken"], ["D", "d@example.com"]])
        self.assertEqual(codes(findings).count("invalid-email"), 1)

    def test_valid_emails_quiet(self):
        _, findings = audit_rows(
            ["Name", "Email"],
            [["A", "a@example.com"], ["B", "b@example.com"],
             ["C", "c@example.com"], ["D", "d@example.com"]])
        self.assertNotIn("invalid-email", codes(findings))

    def test_invalid_url_flagged(self):
        _, findings = audit_rows(
            ["Name", "Site"],
            [["A", "https://a.example.com"],
             ["B", "https://b.example.com"],
             ["C", "www.broken"],
             ["D", "https://d.example.com"]])
        self.assertEqual(codes(findings).count("invalid-url"), 1)

    def test_invalid_date_flagged(self):
        _, findings = audit_rows(
            ["Name", "Due"],
            [["A", "2026-01-01"], ["B", "2026-02-01"],
             ["C", "2026-13-45"], ["D", "2026-03-01"]])
        self.assertEqual(codes(findings).count("invalid-date"), 1)

    def test_far_future_date_warning(self):
        _, findings = audit_rows(
            ["Name", "Due"],
            [["A", "2026-01-01"], ["B", "2026-02-01"],
             ["C", "2046-01-01"], ["D", "2026-03-01"]])
        self.assertIn("far-future-date", codes(findings))

    def test_far_past_date_warning(self):
        _, findings = audit_rows(
            ["Name", "Due"],
            [["A", "2026-01-01"], ["B", "2026-02-01"],
             ["C", "1901-01-01"], ["D", "2026-03-01"]])
        self.assertIn("far-past-date", codes(findings))

    def test_near_future_date_quiet(self):
        _, findings = audit_rows(
            ["Name", "Due"],
            [["A", "2027-01-01"], ["B", "2027-02-01"],
             ["C", "2027-03-01"], ["D", "2027-04-01"]])
        self.assertNotIn("far-future-date", codes(findings))

    def test_text_in_numeric_error(self):
        _, findings = audit_rows(
            ["Name", "Budget"],
            [["A", "100"], ["B", "200"],
             ["C", "about 300"], ["D", "400"]])
        self.assertEqual(codes(findings).count("text-in-numeric"), 1)

    def test_formatted_number_warning_not_error(self):
        _, findings = audit_rows(
            ["Name", "Budget"],
            [["A", "100"], ["B", "200"],
             ["C", "$1,200"], ["D", "400"]])
        self.assertIn("formatted-number", codes(findings))
        self.assertNotIn("text-in-numeric", codes(findings))

    def test_expired_attachment_flagged(self):
        _, findings = audit_rows(
            ["Name", "File"],
            [["A", "a.pdf (https://dl.airtable.com/x/a.pdf)"],
             ["B", "b.pdf (https://dl.airtable.com/y/b.pdf)"],
             ["C", "c.pdf (https://dl.airtable.com/z/c.pdf)"],
             ["D", "d.pdf (https://dl.airtable.com/w/d.pdf)"]])
        self.assertEqual(
            codes(findings).count("expired-attachment-url"), 4)

    def test_whitespace_value_warning(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["Alpha", " Done"], ["Beta", "Done"],
             ["Gamma", "To Do"], ["Delta", "Done"]])
        self.assertEqual(
            codes(findings).count("whitespace-value"), 1)

    def test_whitespace_one_finding_per_record(self):
        _, findings = audit_rows(
            ["Name", "Status", "Owner"],
            [[" Alpha", " Done", " Sara"], ["Beta", "Done", "Tom"],
             ["Gamma", "To Do", "Ana"], ["Delta", "Done", "Maya"]])
        self.assertEqual(
            codes(findings).count("whitespace-value"), 1)

    def test_very_long_text_warning(self):
        _, findings = audit_rows(
            ["Name", "Notes"],
            [["A", "x" * 1001], ["B", "short"],
             ["C", "short"], ["D", "short"]])
        self.assertIn("very-long-text", codes(findings))

    def test_long_text_at_limit_quiet(self):
        _, findings = audit_rows(
            ["Name", "Notes"],
            [["A", "x" * 1000], ["B", "short"],
             ["C", "short"], ["D", "short"]])
        self.assertNotIn("very-long-text", codes(findings))

    def test_long_text_custom_limit(self):
        _, findings = audit_rows(
            ["Name", "Notes"],
            [["A", "x" * 50], ["B", "short"],
             ["C", "short"], ["D", "short"]],
            long_text=10)
        self.assertIn("very-long-text", codes(findings))


class TestColumnChecks(unittest.TestCase):
    def test_blank_column_warning(self):
        _, findings = audit_rows(
            ["Name", "Legacy"],
            [["A", ""], ["B", ""], ["C", ""], ["D", ""]])
        self.assertIn("blank-column", codes(findings))

    def test_high_blank_rate_at_threshold(self):
        _, findings = audit_rows(
            ["Name", "Sponsor"],
            [["A", "Acme"], ["B", ""], ["C", "Globex"], ["D", ""]])
        self.assertIn("high-blank-rate", codes(findings))

    def test_high_blank_rate_below_threshold_quiet(self):
        _, findings = audit_rows(
            ["Name", "Sponsor"],
            [["A", "Acme"], ["B", "Globex"],
             ["C", "Initech"], ["D", ""]])
        self.assertNotIn("high-blank-rate", codes(findings))

    def test_blank_warn_custom_threshold(self):
        _, findings = audit_rows(
            ["Name", "Sponsor"],
            [["A", "Acme"], ["B", ""], ["C", "Globex"], ["D", ""]],
            blank_warn=60)
        self.assertNotIn("high-blank-rate", codes(findings))

    def test_single_value_column_warning(self):
        _, findings = audit_rows(
            ["Name", "Team"],
            [["A", "Core"], ["B", "Core"],
             ["C", "Core"], ["D", "Core"]])
        self.assertIn("single-value-column", codes(findings))

    def test_single_value_two_rows_quiet(self):
        _, findings = audit_rows(
            ["Name", "Team"], [["A", "Core"], ["B", "Core"]])
        self.assertNotIn("single-value-column", codes(findings))

    def test_mixed_date_formats_warning(self):
        _, findings = audit_rows(
            ["Name", "Due"],
            [["A", "2026-01-01"], ["B", "02/02/2026"],
             ["C", "2026-03-01"], ["D", "2026-04-01"]])
        self.assertIn("mixed-date-formats", codes(findings))

    def test_single_date_format_quiet(self):
        _, findings = audit_rows(
            ["Name", "Due"],
            [["A", "2026-01-01"], ["B", "2026-02-01"],
             ["C", "2026-03-01"], ["D", "2026-04-01"]])
        self.assertNotIn("mixed-date-formats", codes(findings))

    def test_mixed_checkbox_values_warning(self):
        _, findings = audit_rows(
            ["Name", "Reviewed"],
            [["A", "checked"], ["B", "unchecked"],
             ["C", "true"], ["D", "checked"]])
        self.assertIn("mixed-checkbox-values", codes(findings))

    def test_single_checkbox_form_quiet(self):
        _, findings = audit_rows(
            ["Name", "Reviewed"],
            [["A", "checked"], ["B", "unchecked"],
             ["C", "checked"], ["D", "unchecked"]])
        self.assertNotIn("mixed-checkbox-values", codes(findings))

    def test_select_case_variants_warning(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["B", "done"],
             ["C", "To Do"], ["D", "Done"],
             ["E", "To Do"], ["F", "Done"],
             ["G", "To Do"], ["H", "done"]])
        self.assertIn("select-case-variants", codes(findings))

    def test_select_near_duplicates_warning(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["A", "In Progress"], ["B", "In-Progress"],
             ["C", "To Do"], ["D", "In Progress"],
             ["E", "To Do"], ["F", "In Progress"],
             ["G", "To Do"], ["H", "In-Progress"]])
        self.assertIn("select-near-duplicates", codes(findings))

    def test_select_consistent_quiet(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["B", "To Do"],
             ["C", "Done"], ["D", "To Do"],
             ["E", "Done"], ["F", "To Do"],
             ["G", "Done"], ["H", "To Do"]])
        self.assertNotIn("select-case-variants", codes(findings))
        self.assertNotIn("select-near-duplicates", codes(findings))

    def test_case_variants_not_also_near_duplicates(self):
        _, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["B", "done"],
             ["C", "To Do"], ["D", "Done"],
             ["E", "To Do"], ["F", "Done"],
             ["G", "To Do"], ["H", "done"]])
        self.assertNotIn("select-near-duplicates", codes(findings))


class TestSummaryAndRender(unittest.TestCase):
    def test_health_score_formula(self):
        records, findings = audit_rows(
            ["Name", "Email"],
            [["A", "a@example.com"], ["B", "b@example.com"],
             ["C", "broken"], ["D", "d@example.com"]])
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(summary["errors"], 1)
        self.assertEqual(summary["health_score"], 75)

    def test_health_score_floor_zero(self):
        records, findings = audit_rows(
            ["Name", "Email"],
            [["A", "broken@x"], ["A", "also-broken@y"]])
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(summary["health_score"], 0)

    def test_risk_level_boundaries(self):
        self.assertEqual(doctor.risk_level(20), "HIGH")
        self.assertEqual(doctor.risk_level(6), "MEDIUM")
        self.assertEqual(doctor.risk_level(5), "LOW")

    def test_summary_counts(self):
        records, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["A", "To Do"],
             ["B", "Done"], ["C", "To Do"]])
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(summary["records"], 4)
        self.assertEqual(summary["columns"], 2)
        self.assertEqual(summary["primary_column"], "Name")
        self.assertEqual(summary["duplicate_primary"], 1)

    def test_per_column_types(self):
        records, findings = audit_rows(
            ["Name", "Email", "Budget"],
            [["A", "a@example.com", "100"],
             ["B", "b@example.com", "200"],
             ["C", "c@example.com", "300"],
             ["D", "d@example.com", "400"]])
        summary = doctor.summarize(records, findings, AS_OF)
        types = {entry["column"]: entry["type"]
                 for entry in summary["per_column"]}
        self.assertEqual(types["Email"], "email")
        self.assertEqual(types["Budget"], "number")

    def test_per_column_blank_percent(self):
        records, findings = audit_rows(
            ["Name", "Sponsor"],
            [["A", "Acme"], ["B", ""], ["C", "Globex"], ["D", ""]])
        summary = doctor.summarize(records, findings, AS_OF)
        sponsor = summary["per_column"][1]
        self.assertEqual(sponsor["blank_percent"], 50)
        self.assertEqual(sponsor["distinct"], 2)

    def test_skipped_checks_named(self):
        records, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["B", "To Do"],
             ["C", "Done"], ["D", "To Do"]])
        summary = doctor.summarize(records, findings, AS_OF)
        joined = " ".join(summary["skipped_checks"])
        self.assertIn("email", joined)
        self.assertIn("attachment", joined)

    def test_findings_by_code_counts(self):
        records, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["A", "To Do"],
             ["A", "Done"], ["B", "To Do"]])
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(
            summary["findings_by_code"]["duplicate-primary"], 2)

    def test_render_text_header(self):
        records, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["B", "To Do"],
             ["C", "Done"], ["D", "To Do"]])
        summary = doctor.summarize(records, findings, AS_OF)
        text = doctor.render_text(
            summary, findings, doctor.default_opts(), AS_OF)
        self.assertIn("airtable-base-doctor 1.0.0", text)
        self.assertIn("Health score:", text)

    def test_render_text_clean_message(self):
        records, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["B", "To Do"],
             ["C", "Done"], ["D", "To Do"]])
        summary = doctor.summarize(records, findings, AS_OF)
        text = doctor.render_text(
            summary, findings, doctor.default_opts(), AS_OF)
        self.assertIn("No findings", text)

    def test_render_json_structure(self):
        records, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["A", "To Do"],
             ["B", "Done"], ["C", "To Do"]])
        summary = doctor.summarize(records, findings, AS_OF)
        report = json.loads(
            doctor.render_json(summary, findings, AS_OF))
        self.assertEqual(report["tool"], "airtable-base-doctor")
        self.assertEqual(report["summary"]["records"], 4)
        self.assertTrue(report["findings"])

    def test_render_csv_header_and_rows(self):
        records, findings = audit_rows(
            ["Name", "Status"],
            [["A", "Done"], ["A", "To Do"],
             ["B", "Done"], ["C", "To Do"]])
        text = doctor.render_csv(findings)
        self.assertTrue(
            text.startswith("record,code,severity,message"))
        self.assertIn("duplicate-primary", text)

    def test_max_examples_truncates(self):
        rows = [["A", "Done"]] + [["A", "To Do"]] * 7
        records, findings = audit_rows(["Name", "Status"], rows)
        summary = doctor.summarize(records, findings, AS_OF)
        opts = doctor.default_opts()
        opts["max_examples"] = 2
        text = doctor.render_text(summary, findings, opts, AS_OF)
        self.assertIn("more (use --verbose)", text)

    def test_verbose_shows_all(self):
        rows = [["A", "Done"]] + [["A", "To Do"]] * 7
        records, findings = audit_rows(["Name", "Status"], rows)
        summary = doctor.summarize(records, findings, AS_OF)
        opts = doctor.default_opts()
        opts["verbose"] = True
        text = doctor.render_text(summary, findings, opts, AS_OF)
        self.assertNotIn("more (use --verbose)", text)

    def test_finding_str(self):
        finding = doctor.Finding("A", "duplicate-primary",
                                 "error", "msg")
        self.assertIn("ERROR", str(finding))
        self.assertEqual(finding.as_dict()["code"],
                         "duplicate-primary")


class TestCli(unittest.TestCase):
    def test_cli_reads_named_csv_encodings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "table.csv"
            for encoding, name in (("latin-1", "Café"),
                                   ("windows-1252", "Café – Est")):
                with self.subTest(encoding=encoding):
                    path.write_bytes(("Project\n%s\n" % name).encode(encoding))
                    code, out, err = run_cli([str(path), "--encoding", encoding])
                    self.assertEqual((code, err), (0, ""))
                    self.assertIn(name, out)

    def test_cli_default_encoding_keeps_bom_support_and_reports_decode_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "table.csv"
            path.write_bytes("Project\nCafé\n".encode("utf-8-sig"))
            code, out, err = run_cli([str(path)])
            self.assertEqual((code, err), (0, ""))
            self.assertIn("Primary field: Project", out)
            self.assertIn("Café", out)

            path.write_bytes("Project\nCafé\n".encode("latin-1"))
            code, out, err = run_cli([str(path)])
            self.assertEqual((code, out), (2, ""))
            self.assertEqual(len(err.splitlines()), 1)
            self.assertIn("cannot decode", err)
            self.assertIn("--encoding", err)

    def test_cli_rejects_unknown_and_non_text_encodings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "table.csv"
            path.write_bytes(b"Project\nExample\n")
            for encoding in ("no-such-encoding", "base64_codec"):
                with self.subTest(encoding=encoding):
                    code, out, err = run_cli([str(path), "--encoding", encoding])
                    self.assertEqual((code, out), (2, ""))
                    self.assertEqual(len(err.splitlines()), 1)
                    self.assertIn("encoding", err)
                    self.assertIn(encoding, err)

    def test_cli_reads_stdin_in_named_encoding(self):
        result = subprocess.run(
            [sys.executable, doctor.__file__, "-", "--encoding", "latin-1"],
            input="Project\nCafé\n".encode("latin-1"),
            capture_output=True, check=False)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertIn("Café", result.stdout.decode("utf-8"))

    def test_cli_clean_exit_zero(self):
        path = write_temp(
            "Name,Status\nA,Done\nB,To Do\nC,Done\nD,To Do\n")
        self.addCleanup(os.unlink, path)
        code, out, _ = run_cli([path, "--as-of", "2026-12-26"])
        self.assertEqual(code, 0)
        self.assertIn("Health score: 100/100", out)

    def test_cli_error_exit_one(self):
        path = write_temp(
            "Name,Status\nA,Done\nA,To Do\nB,Done\nC,To Do\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli([path, "--as-of", "2026-12-26"])
        self.assertEqual(code, 1)

    def test_cli_check_flag(self):
        path = write_temp(
            "Name,Status\nA,Done\nA,To Do\nB,Done\nC,To Do\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli(
            [path, "--check", "--as-of", "2026-12-26"])
        self.assertEqual(code, 1)

    def test_cli_strict_fails_on_warning(self):
        path = write_temp(
            "Name,Team\nA,Core\nB,Core\nC,Core\nD,Core\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli(
            [path, "--strict", "--as-of", "2026-12-26"])
        self.assertEqual(code, 1)

    def test_cli_warning_only_default_exit_zero(self):
        path = write_temp(
            "Name,Team\nA,Core\nB,Core\nC,Core\nD,Core\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli([path, "--as-of", "2026-12-26"])
        self.assertEqual(code, 0)

    def test_cli_fail_on_never(self):
        path = write_temp(
            "Name,Status\nA,Done\nA,To Do\nB,Done\nC,To Do\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli(
            [path, "--fail-on", "never", "--as-of", "2026-12-26"])
        self.assertEqual(code, 0)

    def test_cli_fail_on_warning(self):
        path = write_temp(
            "Name,Team\nA,Core\nB,Core\nC,Core\nD,Core\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli(
            [path, "--fail-on", "warning",
             "--as-of", "2026-12-26"])
        self.assertEqual(code, 1)

    def test_cli_json_flag(self):
        path = write_temp(
            "Name,Status\nA,Done\nB,To Do\nC,Done\nD,To Do\n")
        self.addCleanup(os.unlink, path)
        code, out, _ = run_cli(
            [path, "--json", "--as-of", "2026-12-26"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["summary"]["records"], 4)

    def test_cli_format_csv(self):
        path = write_temp(
            "Name,Status\nA,Done\nA,To Do\nB,Done\nC,To Do\n")
        self.addCleanup(os.unlink, path)
        code, out, _ = run_cli(
            [path, "--format", "csv", "--as-of", "2026-12-26"])
        self.assertEqual(code, 1)
        self.assertIn("duplicate-primary", out)

    def test_cli_missing_file_exit_two(self):
        code, _, err = run_cli(["/nonexistent/nope.csv"])
        self.assertEqual(code, 2)
        self.assertIn("error", err)

    def test_cli_bad_as_of_exit_two(self):
        path = write_temp("Name\nA\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli([path, "--as-of", "banana"])
        self.assertEqual(code, 2)

    def test_cli_bad_blank_warn_exit_two(self):
        path = write_temp("Name\nA\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli([path, "--blank-warn", "101"])
        self.assertEqual(code, 2)

    def test_cli_negative_long_text_exit_two(self):
        path = write_temp("Name\nA\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli([path, "--long-text", "-1"])
        self.assertEqual(code, 2)

    def test_cli_negative_max_examples_exit_two(self):
        path = write_temp("Name\nA\n")
        self.addCleanup(os.unlink, path)
        code, _, _ = run_cli([path, "--max-examples", "-1"])
        self.assertEqual(code, 2)

    def test_cli_primary_flag(self):
        path = write_temp(
            "Name,Code\nA,X1\nB,X1\nC,X2\nD,X3\n")
        self.addCleanup(os.unlink, path)
        code, out, _ = run_cli(
            [path, "--primary", "Code", "--as-of", "2026-12-26"])
        self.assertEqual(code, 1)
        self.assertIn("Primary field: Code", out)

    def test_cli_out_file(self):
        path = write_temp(
            "Name,Status\nA,Done\nB,To Do\nC,Done\nD,To Do\n")
        self.addCleanup(os.unlink, path)
        out_path = path + ".out"
        self.addCleanup(
            lambda: os.path.exists(out_path) and os.unlink(out_path))
        code, out, _ = run_cli(
            [path, "--out", out_path, "--as-of", "2026-12-26"])
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        with open(out_path) as handle:
            self.assertIn("airtable-base-doctor", handle.read())

    def test_cli_version(self):
        with self.assertRaises(SystemExit) as caught:
            with redirect_stdout(io.StringIO()):
                doctor.main(["--version"])
        self.assertEqual(caught.exception.code, 0)

    def test_parse_as_of_none_is_now(self):
        self.assertIsNotNone(doctor.parse_as_of(None))

    def test_parse_as_of_bad_is_none(self):
        self.assertIsNone(doctor.parse_as_of("banana"))


class TestExamples(unittest.TestCase):
    def run_example(self, name, extra=None):
        argv = [os.path.join(EXAMPLES, name),
                "--as-of", "2026-12-26"] + (extra or [])
        return run_cli(argv)

    def test_clean_example(self):
        code, out, _ = self.run_example("clean.csv")
        self.assertEqual(code, 0)
        self.assertIn("Records: 10", out)
        self.assertIn("Errors: 0  Warnings: 0", out)
        self.assertIn("Health score: 100/100", out)

    def test_warnings_only_example(self):
        code, out, _ = self.run_example("warnings-only.csv")
        self.assertEqual(code, 0)
        self.assertIn("Records: 12", out)
        self.assertIn("Errors: 0  Warnings: 9", out)
        self.assertIn("Health score: 85/100", out)

    def test_warnings_only_strict_fails(self):
        code, _, _ = self.run_example(
            "warnings-only.csv", ["--strict"])
        self.assertEqual(code, 1)

    def test_warnings_only_check_passes(self):
        code, _, _ = self.run_example(
            "warnings-only.csv", ["--check"])
        self.assertEqual(code, 0)

    def test_sample_example(self):
        code, out, _ = self.run_example("sample.csv")
        self.assertEqual(code, 1)
        self.assertIn("Records: 32", out)
        self.assertIn("Errors: 13  Warnings: 20", out)
        self.assertIn("Health score: 47/100", out)

    def test_sample_covers_most_checks(self):
        code, out, _ = self.run_example(
            "sample.csv", ["--json"])
        report = json.loads(out)
        found = set(report["summary"]["findings_by_code"])
        expected = {
            "duplicate-primary", "blank-primary", "duplicate-row",
            "invalid-email", "invalid-url", "invalid-date",
            "text-in-numeric", "formatted-number",
            "far-future-date", "far-past-date", "blank-column",
            "high-blank-rate", "single-value-column",
            "whitespace-value", "primary-leading-zero",
            "placeholder-primary", "empty-record",
            "expired-attachment-url", "mixed-date-formats",
            "mixed-checkbox-values", "select-case-variants",
            "select-near-duplicates", "very-long-text",
            "malformed-row",
        }
        self.assertTrue(expected.issubset(found),
                        expected - found)


if __name__ == "__main__":
    unittest.main()
