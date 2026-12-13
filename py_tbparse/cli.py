"""Command-line interface: `py-tbparse WORKBOOK [TABLE] [options]`.

Three reserved subcommands, dispatched on the first argument before the
normal single-workbook parser runs: `py-tbparse diff A.twb B.twb [TABLE]`,
`py-tbparse batch DIR [TABLE]` and `py-tbparse rename WORKBOOK [-r OLD.twb]`, plus the two-level
`py-tbparse template ...`, `py-tbparse library ...` (calculated fields and parameters),
`py-tbparse style ...` (colour palettes), `py-tbparse scaffold ...` (dashboard layouts), `py-tbparse sheet copy ...` (worksheets between workbooks), `py-tbparse dashboard copy ...` (dashboards between workbooks), and the workbook `py-tbparse audit WORKBOOK` (findings) and
`py-tbparse docs WORKBOOK` (a Markdown data dictionary; `dictionary` is the same command),
`py-tbparse sanitize IN OUT` (a share-safe copy), `py-tbparse prune WORKBOOK` (remove what the audit
finds unused; a dry run unless `--write -o OUT`) and
`py-tbparse diff-xml A B` (a normalised line diff of the two workbooks' XML).
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import sys
import traceback
import warnings
import zipfile
from pathlib import Path

import pandas as pd
from lxml import etree

from . import _output
from .errors import INTERRUPTED, ExitCode, RefusedError, InputError, OutputRefusedError, UsageError, _ENVIRONMENT_ERRNOS, exit_code_for
from ._tables import TABLE_NAMES, TABLE_SPECS
from .batch import scan_folder
from .diff import diff_workbooks
from .library import (
    CLASH_POLICIES,
    export_library,
    import_library,
    library_table,
    load_library,
    plan_import,
    save_library,
)
from .parser import TwbParser
from . import scaffold as _scaffold
from . import style as _style
from .templates import (
    apply_template,
    broken_sheets,
    check_data,
    explain,
    load_answers,
    load_mapping,
    load_template,
    make_template,
    resolve_apply,
)
from .template_batch import DEFAULT_PATTERNS as DEFAULT_BATCH_PATTERNS, BatchStopped, apply_template_folder
from .template_update import template_update_report, update_from_answers
from .prune import format_report as prune_report, prune
from .dashboardcopy import copy_dashboards, format_report as dashcopy_report, plan_dashboard_copy
from .sheetcopy import SheetCopyAbort, copy_sheets, format_report as sheetcopy_report, plan_sheet_copy
from .slicer import format_report as slice_report, slice_workbook
from .sanitize import CATEGORIES as SANITIZE_CATEGORIES, format_report as sanitize_report, sanitize
from .workbook_audit import audit, rules_help as audit_rules_help
from .docgen import template_markdown, workbook_markdown
from .ci_formats import CI_FORMATS
from .findings import exceeds, format_findings, summary as findings_summary
from .validators import validation_findings
from .template_check import check_template, rules_help
from .template_drift import check_drift, rules_help as drift_rules_help, save_union_answers
from .templates import TemplateError, _token_values
from .xmldiff import normalised_diff
from .rename import (
    DEFAULT_ACRONYMS,
    STYLES,
    apply_field_renames,
    compare_field_schemas,
    KINDS,
    load_rename_mapping,
    suggest_field_renames,
    suggest_renames,
)


def _df_text(df: pd.DataFrame, fmt: str) -> str:
    if fmt == "csv":
        return df.to_csv(index=False)
    if fmt == "json":
        return df.to_json(orient="records", indent=2)
    if df.empty:
        return "(empty)"
    with pd.option_context(
        "display.max_rows", None, "display.max_columns", None, "display.width", 200
    ):
        return df.to_string(index=False)


def _create_output(output, text: str, inputs=()) -> None:
    """Write ``text`` to a new file ``output``; never replace anything.

    ``OutputRefusedError`` when ``output`` is one of ``inputs`` or already exists ("x" mode, so a file created
    after the check is refused as well). Other ``OSError`` (missing folder, no permission) pass through. A file this call created is removed again
    if writing it fails.
    """
    out = Path(output)
    # text mode used to translate "\n" to the platform's line ending; keep that
    _output.write_new(out, text.replace("\n", os.linesep).encode("utf-8"), False, inputs=inputs,
                      exists_message=f"{out} already exists; move or delete it first",
                      input_message=f"{out} is the input file; refusing to overwrite it, give another -o")


def _write(text: str, output: str | None, stream=None, inputs=()) -> None:
    """Print ``text``, or create the file ``output``. Failures are not caught here: they reach ``main``, which turns
    them into an exit code (an existing file or the input is 5, a missing folder or no permission is 4)."""
    if not output:
        print(text, file=stream)
        return
    _create_output(output, text, inputs)


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="py-tbparse",
        description="Parse a Tableau .twb/.twbx workbook and print one of its tables. "
        "See also: 'py-tbparse diff A.twb B.twb [TABLE]' and 'py-tbparse batch DIR [TABLE]'.",
    )
    ap.add_argument("workbook", help="path to a .twb or .twbx file")
    ap.add_argument(
        "table",
        nargs="?",
        default="overview",
        choices=[*TABLE_NAMES, "validate", "tables", "graph"],
        help="which table to print (default: overview); 'tables' lists options; "
        "'validate' checks relationships; 'graph' prints a Graphviz DOT digraph "
        "of joins/relationships",
    )
    ap.add_argument(
        "--format", "-f", choices=["table", "csv", "json", *CI_FORMATS], default="table",
        help="output format (default: table); junit, sarif and github (CI annotations) are for 'validate' only",
    )
    ap.add_argument("--output", "-o", help="write to this file instead of stdout")
    ap.add_argument(
        "--dashboard", help="restrict 'dashboard-sheets' to one dashboard by name"
    )
    ap.add_argument(
        "--include-parameters", action="store_true",
        help="include the 'Parameters' datasource in 'calculated-fields'",
    )
    ap.add_argument(
        "--include-inferred", action="store_true",
        help="for 'graph': also include dashed edges from inferred_relationships",
    )
    return ap


def build_diff_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="py-tbparse diff",
        description="Diff one table between two workbooks (row-level added/removed).",
    )
    ap.add_argument("workbook_a", help="the 'before' .twb/.twbx file")
    ap.add_argument("workbook_b", help="the 'after' .twb/.twbx file")
    ap.add_argument("table", nargs="?", default="datasources", choices=TABLE_NAMES)
    ap.add_argument("--format", "-f", choices=["table", "csv", "json"], default="table")
    ap.add_argument("--output", "-o", help="write to this file instead of stdout")
    ap.add_argument("--dashboard", help="restrict 'dashboard-sheets' to one dashboard by name")
    ap.add_argument(
        "--include-parameters", action="store_true",
        help="include the 'Parameters' datasource in 'calculated-fields'",
    )
    return ap


class _UnreadableWorkbook(InputError):
    """A workbook file that exists but cannot be parsed; the message is the one-line CLI error."""


def _load_workbook(path) -> TwbParser:
    """TwbParser(path), with a malformed .twb or a corrupt .twbx turned into one clean error line.

    It is a ValueError, so every handler that already catches ValueError keeps its exit code.
    """
    try:
        return TwbParser(path)
    except etree.XMLSyntaxError as e:
        reason = getattr(e, "msg", None) or str(e)
    except zipfile.BadZipFile as e:
        reason = str(e)
    raise _UnreadableWorkbook(f"{path}: not a readable Tableau workbook ({reason})")


def _run_diff(argv: list[str]) -> int:
    args = build_diff_arg_parser().parse_args(argv)
    a = _load_workbook(args.workbook_a)
    b = _load_workbook(args.workbook_b)

    df = diff_workbooks(
        a, b, table=args.table, dashboard=args.dashboard, include_parameters=args.include_parameters
    )
    _write(_df_text(df, args.format), args.output, inputs=(args.workbook_a, args.workbook_b))
    return int(ExitCode.OK)


def build_batch_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="py-tbparse batch",
        description="Run one table across every .twb/.twbx file in a directory.",
    )
    ap.add_argument("directory", help="folder to scan for .twb/.twbx files")
    ap.add_argument("table", nargs="?", default="overview", choices=TABLE_NAMES)
    ap.add_argument("--format", "-f", choices=["table", "csv", "json"], default="table")
    ap.add_argument("--output", "-o", help="write to this file instead of stdout")
    ap.add_argument("--dashboard", help="restrict 'dashboard-sheets' to one dashboard by name")
    ap.add_argument(
        "--include-parameters", action="store_true",
        help="include the 'Parameters' datasource in 'calculated-fields'",
    )
    return ap


def _run_batch(argv: list[str]) -> int:
    args = build_batch_arg_parser().parse_args(argv)
    if not Path(args.directory).is_dir():
        raise InputError(f"not a directory: {args.directory}")

    df = scan_folder(
        args.directory,
        table=args.table,
        dashboard=args.dashboard,
        include_parameters=args.include_parameters,
    )
    _write(_df_text(df, args.format), args.output)
    return int(ExitCode.OK)


def build_rename_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="py-tbparse rename",
        description="Suggest clean field names, e.g. after switching to a new datasource. "
        "Read-only: prints a mapping, never edits the workbook.",
    )
    ap.add_argument("workbook", help="the .twb/.twbx file with the ugly names")
    ap.add_argument(
        "--reference", "-r",
        help="a workbook from before the switch; matching fields take its names",
    )
    ap.add_argument("--style", choices=STYLES, default="title", help="naming style (default: title)")
    ap.add_argument(
        "--cutoff", type=float, default=0.85,
        help="0..1 similarity needed to match a reference name approximately (default: 0.85)",
    )
    ap.add_argument(
        "--acronyms", action="append", metavar="WORD[,WORD...]",
        help="words to keep in capitals with --style title (e.g. ROI,SKU), added to the built-in list "
        "(id, url, sku, sql, ...); repeat the option or separate with commas",
    )
    ap.add_argument(
        "--kinds", metavar="KIND[,KIND...]",
        help="rename more than fields: any of " + ", ".join(KINDS) + ", or 'all' (default: field)",
    )
    ap.add_argument("--all", action="store_true", help="shorthand for --kinds all")
    ap.add_argument("--only-changed", action="store_true", help="hide fields that need no rename")
    ap.add_argument("--datasource", help="only this datasource (its internal name), e.g. the newly added one")
    ap.add_argument(
        "--write-workbook", nargs="?", const="", metavar="PATH",
        help="also save a copy of the workbook with the renames applied "
        "(default PATH: <name>_renamed.<ext> beside the original; never overwrites)",
    )
    ap.add_argument(
        "--apply", metavar="MAPPING.csv",
        help="skip the suggestions and apply this edited mapping (the CSV from `-f csv`, with the "
        "`suggested` column changed by hand) to a copy of the workbook; "
        "PATH from --write-workbook is optional",
    )
    ap.add_argument(
        "--missing", action="store_true",
        help="instead of renames, list fields with no counterpart between --reference and the workbook "
        "(what stays broken after Replace Data Source)",
    )
    ap.add_argument("--format", "-f", choices=["table", "csv", "json"], default="table")
    ap.add_argument("--output", "-o", help="write to this file instead of stdout")
    return ap


def _acronym_warnings(args) -> list[str]:
    """Why `--acronyms` has no effect (or only partly), one message each. Empty when it does what it says."""
    if not args.acronyms:
        return []
    out = []
    if args.apply:
        out.append("--acronyms is ignored with --apply: the names come from the mapping file")
    elif args.missing:
        out.append("--acronyms is ignored with --missing: nothing is renamed")
    elif args.style != "title":
        out.append(f"--acronyms is ignored with --style {args.style}: acronyms only apply to --style title")
    entries = [w.strip() for chunk in args.acronyms for w in chunk.split(",") if w.strip()]
    spaced = [w for w in entries if any(ch.isspace() for ch in w)]
    if spaced:
        out.append("--acronyms entries with a space can never match, names are split into words first: "
                   + ", ".join(repr(w) for w in spaced))
    return out


def _run_rename(argv: list[str]) -> int:
    ap = build_rename_arg_parser()
    args = ap.parse_args(argv)
    for msg in _acronym_warnings(args):
        print(f"warning: {msg}", file=sys.stderr)
    if args.missing and not args.reference:
        ap.error("--missing needs --reference")
    if args.missing and args.apply:
        ap.error("--missing and --apply cannot be combined")
    try:
        wb = _load_workbook(args.workbook)
    except Exception as e:
        return _fail(e)
    if args.apply:
        try:
            mapping = load_rename_mapping(args.apply)
            out = apply_field_renames(wb, renames=mapping, output_path=args.write_workbook or None)
        except Exception as e:
            return _fail(e)
        print(f"wrote {out} ({int(mapping['changed'].sum())} renames from {args.apply})", file=sys.stderr)
        return int(ExitCode.OK)
    try:
        ref = _load_workbook(args.reference) if args.reference else None
    except _UnreadableWorkbook as e:
        print(f"error: reference workbook: {e}", file=sys.stderr)
        return exit_code_for(e)
    except Exception as e:  # unreadable / malformed reference workbook
        code = exit_code_for(e)
        if code == int(ExitCode.CRASH):
            return _fail(e)   # a bug or a full disk: same output as every other command
        print(f"error: cannot read reference workbook: {e}", file=sys.stderr)
        return code

    if args.missing:
        try:
            gaps = compare_field_schemas(
                wb, ref, datasource=args.datasource, style=args.style, fuzzy_cutoff=args.cutoff
            )
        except Exception as e:
            return _fail(e)
        _write(_df_text(gaps, args.format), args.output, inputs=(args.workbook,))
        return int(ExitCode.OK)

    kwargs = dict(reference=ref, style=args.style, fuzzy_cutoff=args.cutoff, datasource=args.datasource)
    if args.acronyms:
        extra = [w.strip() for chunk in args.acronyms for w in chunk.split(",") if w.strip()]
        kwargs["acronyms"] = DEFAULT_ACRONYMS | {w.lower() for w in extra}
    kinds = None
    if args.all or args.kinds:
        kinds = KINDS if args.all or args.kinds.strip() == "all" else tuple(
            k.strip() for k in args.kinds.split(",") if k.strip()
        )
    try:
        everything = suggest_renames(wb, kinds=kinds, **kwargs) if kinds else suggest_field_renames(wb, **kwargs)
    except Exception as e:  # e.g. --cutoff outside 0..1
        return _fail(e)
    df = everything[everything["changed"]].reset_index(drop=True) if args.only_changed else everything
    _write(_df_text(df, args.format), args.output, inputs=(args.workbook,))
    if args.write_workbook is not None:
        try:
            out = apply_field_renames(
                wb, renames=everything, output_path=args.write_workbook or None
            )
        except Exception as e:
            return _fail(e)
        print(f"wrote {out}", file=sys.stderr)
    return int(ExitCode.OK)


def build_template_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="py-tbparse template",
        description="Make a reusable template from a workbook, or apply one to new data.",
    )
    sub = ap.add_subparsers(dest="action", required=True)

    mk = sub.add_parser("make", help="save WORKBOOK as a template (.twbx with a template.json manifest)")
    mk.add_argument("workbook")
    mk.add_argument("--output", "-o", help="template file (default: <name>.template.twbx beside the workbook)")
    mk.add_argument("--name", help="template name (default: the workbook's)")
    mk.add_argument("--description", help="what the template is for")
    mk.add_argument("--keep-data", action="store_true", help="keep extracts and packaged data as sample data")
    mk.add_argument("--token", "-t", action="append", default=[], metavar="NAME=DEFAULT",
                    help="a default for a {{token}} the workbook uses (repeatable); a token with none must be "
                         "given when the template is applied")
    mk.add_argument("--with-style", metavar="STYLE",
                    help="write this style (a .style.json, or a .twb/.twbx whose formatting is extracted) into the "
                         "template's workbook once; a format the workbook already has is kept unless --style-force")
    _add_style_options(mk)

    sh = sub.add_parser("show", help="list the fields and parameters a template needs")
    sh.add_argument("template")
    sh.add_argument("--format", "-f", choices=["table", "csv", "json"], default=None,
                    help="table (default), csv or json; not with --markdown")
    sh.add_argument("--markdown", action="store_true",
                    help="print a documentation page instead (fields, parameters, connections without secrets, "
                         "sheets, dashboards)")
    sh.add_argument("--output", "-o", help="with --markdown: write the page to this file instead of printing it")

    ck = sub.add_parser(
        "check", help="lint a template: leftovers, empty parameters, dangling references",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Look for what a template author probably did not mean. Findings go to stdout, a count to "
                    "stderr; the exit code is 1 when a finding is at or above --fail-on, 2 when an "
                    "option is wrong, 3 when a rule crashed (whatever --fail-on says; the traceback goes to "
                    "stderr) or py-tbparse itself failed, 4 when the template cannot be read. Rule ids are stable: use them in CI configs.",
        epilog="rules:\n" + rules_help(),
    )
    ck.add_argument("template")
    ck.add_argument("--format", "-f", choices=["table", "csv", "json", *CI_FORMATS], default="table",
                    help="table, csv, json, or a CI format: junit (XML), sarif (2.1.0) or github (workflow commands)")
    ck.add_argument("--fail-on", choices=["error", "warning", "info", "never"], default="error",
                    help="exit 1 when a finding has this severity or worse (default: error)")
    ck.add_argument("--only", help="comma-separated rule ids to run, e.g. T001,T003")
    ck.add_argument("--skip", help="comma-separated rule ids not to run")

    dr = sub.add_parser(
        "drift", help="do many data files (a folder or glob) still fit a template or saved answers?",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Read the CSV, TSV and Excel files as one source and report, per file, what differs from the "
                    "template's mapping or the saved answers: a missing column, another encoding or separator, a "
                    "renamed or new column, a type conflict, a moved Excel header, an empty file. Findings go to "
                    "stdout, a count and the fingerprints to stderr; the exit code is 1 when a finding is at or "
                    "above --fail-on, 4 when the template or files cannot be read, 2 when an option is wrong, 3 when a "
                    "rule crashed. Nothing is written unless --save-answers is given. Rule ids are stable.",
        epilog="rules:\n" + drift_rules_help(),
    )
    dr.add_argument("template", metavar="TEMPLATE_OR_ANSWERS",
                    help="a template (.twbx), or answers (.json, or a workbook made by 'template apply')")
    dr.add_argument("files", nargs="+", metavar="GLOB_OR_FOLDER",
                    help="a folder, a quoted glob such as 'data/sales_*.csv' ('**' reaches subfolders), or files")
    dr.add_argument("--answers", "-a", metavar="PATH", help="with a template: saved answers (their mapping, columns and files are the reference)")
    dr.add_argument("--sheet", help="the worksheet of every Excel file (a name, or an index from 0)")
    dr.add_argument("--datasource", help="which template datasource to check (when it has several)")
    dr.add_argument("--max-files", type=int, default=500, help="refuse to read more files than this (default 500)")
    dr.add_argument("--format", "-f", choices=["table", "csv", "json", *CI_FORMATS], default="table",
                    help="table, csv, json, or a CI format: junit (XML), sarif (2.1.0) or github (workflow commands)")
    dr.add_argument("--fail-on", choices=["error", "warning", "info", "never"], default="error",
                    help="exit 1 when a finding has this severity or worse (default: error)")
    dr.add_argument("--only", help="comma-separated rule ids to run, e.g. D001,D002")
    dr.add_argument("--skip", help="comma-separated rule ids not to run")
    dr.add_argument("--save-answers", metavar="PATH",
                    help="also write a copy of the answers whose data block lists these files and their fingerprints "
                         "(never overwrites; needs answers)")

    sub.add_parser("targets", help="list the database connection classes a target file can use, and how well each is known")

    tm = sub.add_parser(
        "target-make", help="write (and check) a target file: a table in a database, to apply a template to",
        description="A target file describes where the data lives and what its columns are; nothing is read from "
                    "the database and no username or password is ever stored (Tableau asks for them when the "
                    "workbook opens). The columns come from --schema-file (a CREATE TABLE statement or a JSON "
                    "column list) or repeated --column NAME:TYPE.",
    )
    tm.add_argument("--class", dest="conn_class", required=True, metavar="CLASS", help="see 'template targets'")
    tm.add_argument("--server", required=True)
    tm.add_argument("--dbname", required=True, help="the database (MySQL: the schema too)")
    tm.add_argument("--table", help="the table (default: its name in the CREATE TABLE)")
    tm.add_argument("--schema", help="the schema of the table (not for MySQL)")
    tm.add_argument("--port", help="the port (not for SQL Server; default: the class's)")
    tm.add_argument("--warehouse", help="Snowflake only")
    tm.add_argument("--authentication", help="only values Tableau was seen to write for the class")
    tm.add_argument("--schema-file", metavar="PATH", help="a .sql file with one CREATE TABLE, or a .json column list")
    tm.add_argument("--column", "-c", action="append", default=[], metavar="NAME:TYPE", help="a column (repeatable)")
    tm.add_argument("--output", "-o", required=True, metavar="PATH", help="the target file (name it *.target.json)")
    tm.add_argument("--overwrite", action="store_true")
    tm.add_argument("--experimental", action="store_true", help="allow a connection class that was never checked against a workbook Tableau wrote (see 'template targets')")

    up = sub.add_parser(
        "update", help="bring a workbook made by 'template apply' up to date with a newer template revision",
        description="Without --write this only prints what the new revision changes for the workbook's saved "
                    "answers (mapping, parameters) and writes nothing.",
    )
    up.add_argument("template", help="the new revision (make it with 'template make' and the same id: see revision_of)")
    up.add_argument("workbook", help="a workbook made by 'template apply', or an answers file")
    up.add_argument("--old", metavar="TEMPLATE", help="the revision the workbook was made from "
                                                      "(needed only if its answers do not keep that)")
    up.add_argument("--data", "-d", help="use this data file instead of the one the answers name")
    up.add_argument("--sheet", help="the worksheet of an Excel --data file, by name or by index from 0")
    up.add_argument("--datasource", help="which template datasource to update (when it has several)")
    up.add_argument("--mapping", "-m", help="use this edited mapping CSV instead of the saved one")
    up.add_argument("--allow-missing", action="store_true",
                    help="write even if required fields have no column (their sheets will break)")
    up.add_argument("--experimental", action="store_true",
                    help="allow a connection class that was never checked against a workbook Tableau wrote (see 'template targets')")
    up.add_argument("--token", "-t", action="append", default=[], metavar="NAME=VALUE", help="fill a template {{token}} (repeatable), e.g. --token customer=ACME")
    up.add_argument("--style", metavar="STYLE",
                    help="write this style (a .style.json, or a .twb/.twbx) onto the new workbook, in place of the style "
                         "the old workbook kept; without it a style the old workbook was made with is applied again")
    up.add_argument("--no-style", action="store_true",
                    help="do not apply the style the old workbook kept (for this run only; the new workbook keeps none)")
    _add_style_options(up)
    up.add_argument("--write", "-w", nargs="?", const="", metavar="PATH",
                    help="make the workbook (default PATH: <workbook>_r<revision>.twbx; never overwrites)")
    up.add_argument("--format", "-f", choices=["table", "csv", "json"], default="table")

    fo = sub.add_parser(
        "apply-folder", help="make one workbook per data file in a folder, with a summary.csv of what happened",
        description="Each .csv/.tsv/.xlsx/.xlsm in DIR (and each *.target.json, a database table: see "
                    "'template target-make') is matched on its own. A file whose required fields do not "
                    "all find a column is skipped and reported (see --min-mapped). Exit status 0 when every file was "
                    "written, 7 when some file was skipped or failed, 4 or 5 for an error before the run.",
    )
    fo.add_argument("template")
    fo.add_argument("directory", help="the folder of data files")
    fo.add_argument("--output-dir", "-o", metavar="DIR", help="where the workbooks and summary.csv go (default: DIR/out)")
    fo.add_argument("--inputs", "-i", metavar="CSV", help="a sidecar CSV: a 'file' column, an optional 'sheet' column, "
                                                          "and one column per parameter caption, one row per file")
    fo.add_argument("--pattern", action="append", default=[], metavar="GLOB",
                    help="which files to take (repeatable; default: *.csv *.tsv *.xlsx *.xlsm *.target.json)")
    fo.add_argument("--answers", "-a", metavar="PATH", help="saved answers: their mapping is the prior for every file")
    fo.add_argument("--profile", help="a named set of parameters inside the answers file")
    fo.add_argument("--mapping", "-m", help="apply this one edited mapping CSV to every file")
    fo.add_argument("--param", "-p", action="append", default=[], metavar="NAME=VALUE",
                    help="set a parameter for every file (repeatable); the sidecar can override it per file")
    fo.add_argument("--sheet", help="the worksheet for every Excel file (the sidecar can override it per file)")
    fo.add_argument("--datasource", help="which template datasource to fill (when it has several)")
    fo.add_argument("--min-mapped", type=float, metavar="SHARE",
                    help="write a file when at least this share (0..1) of the required fields map, and report the "
                         "sheets that break; default: all required fields must map")
    fo.add_argument("--on-error", choices=["skip", "stop"], default="skip", help="what to do with a file that fails")
    fo.add_argument("--workers", type=int, default=1, help="processes to use (default 1; at most the CPU count)")
    fo.add_argument("--overwrite", action="store_true", help="replace outputs and summary.csv that already exist")
    fo.add_argument("--experimental", action="store_true",
                    help="allow a connection class that was never checked against a workbook Tableau wrote (see 'template targets')")
    fo.add_argument("--token", "-t", action="append", default=[], metavar="NAME=VALUE",
                    help="fill a {{token}} for every file (repeatable); the sidecar can override it per file")
    fo.add_argument("--style", metavar="STYLE",
                    help="write this style (a .style.json, or a .twb/.twbx) onto every output; a format the template "
                         "already has is kept unless --style-force; summary.csv gets style_* columns")
    _add_style_options(fo)
    fo.add_argument("--format", "-f", choices=["table", "csv", "json"], default="table")

    ap_apply = sub.add_parser(
        "apply", help="map a template's fields to new data; with --write, make the workbook",
        description="Without --write this only prints the suggested mapping and what would break.",
    )
    ap_apply.add_argument("template")
    ap_apply.add_argument("--data", "-d", help="the new data: a .csv, an .xlsx/.xlsm (see --sheet; needs "
                                          "py-tbparse[excel]), a *.target.json that describes a database table "
                                          "('template target-make'), or a .twb/.twbx/.tds connected to it "
                                          "(leave out when --answers or --profile name the data)")
    ap_apply.add_argument("--experimental", action="store_true",
                     help="allow a connection class that was never checked against a workbook Tableau wrote (see 'template targets')")
    ap_apply.add_argument("--sheet", help="the worksheet of an Excel --data file, by name or by index from 0 "
                                     "(needed when several are visible)")
    ap_apply.add_argument("--answers", "-a", metavar="PATH",
                     help="an answers file (*.answers.json) or a workbook made by 'template apply': "
                          "its saved mapping and parameters are the starting point")
    ap_apply.add_argument("--profile", help="a named set of parameters and data inside the answers file")
    ap_apply.add_argument("--explain", action="store_true",
                     help="also list what this changes besides the connection: new field types, dropped "
                          "fields and what they break (to stderr)")
    ap_apply.add_argument("--xml-diff", action="store_true",
                     help="also show the normalised XML diff of the template's workbook and the one this would "
                          "write (to stderr; see 'diff-xml'); builds the workbook in a temporary folder")
    ap_apply.add_argument("--check", action="store_true",
                     help="also check the new data: missing dimensions, empty columns, repeated keys (to stderr)")
    ap_apply.add_argument("--deep", action="store_true", help="with --check, read the whole CSV, not its first 2000 rows")
    ap_apply.add_argument("--token", "-t", action="append", default=[], metavar="NAME=VALUE", help="fill a template {{token}} (repeatable), e.g. --token customer=ACME")
    ap_apply.add_argument("--datasource", help="which template datasource to fill (when it has several)")
    ap_apply.add_argument("--data-datasource", help="which datasource of a --data workbook to use")
    ap_apply.add_argument("--mapping", "-m", help="use this edited mapping CSV instead of the suggestion")
    ap_apply.add_argument("--mapping-out", help="save the mapping as CSV, to edit and pass back with --mapping")
    ap_apply.add_argument("--param", "-p", action="append", default=[], metavar="NAME=VALUE",
                     help="set a parameter (repeatable), e.g. -p 'Top N=10'")
    ap_apply.add_argument("--cutoff", type=float, default=0.85, help="0..1 similarity for approximate matches")
    ap_apply.add_argument("--allow-missing", action="store_true",
                     help="write even if required fields have no column (their sheets will break)")
    ap_apply.add_argument(
        "--write", "-w", nargs="?", const="", metavar="PATH",
        help="make the workbook (default PATH: <template>_<data>.twbx beside the template; never overwrites)",
    )
    ap_apply.add_argument("--style", metavar="STYLE",
                          help="write this style (a .style.json, or a .twb/.twbx) onto the output; without --write the "
                               "style plan is printed after the mapping (exit 1 if a format would fail under "
                               "--style-on-clash fail); a format the template already has is kept unless --style-force")
    _add_style_options(ap_apply)
    ap_apply.add_argument("--format", "-f", choices=["table", "csv", "json"], default="table")
    return ap


def _add_style_options(p) -> None:
    p.add_argument("--style-scope", metavar="LIST", default=None,
                   help="workbook,dashboards,sheets,titles (default workbook,dashboards); sheet formats only with sheets, title fonts only with titles")
    p.add_argument("--style-force", action="store_true", help="replace formats the template already has (in place)")
    p.add_argument("--style-on-clash", choices=("skip", "fail"), default=None,
                   help="a format already set with another value: skip (default, keep it and say so) or fail (write nothing)")
    p.add_argument("--style-palettes", action="store_true", help="also add the style's palettes (a clash with other colours stops)")


def _style_options(ap, args, style) -> dict:
    """The `style_*` keyword arguments for the library from the options, or a usage error (exit 2)."""
    given = args.style_scope is not None or args.style_force or args.style_on_clash is not None or args.style_palettes
    if style is None:
        if given:
            ap.error("the --style-* options need a style: --with-style for 'make', --style for 'apply' and 'apply-folder'")
        return {}
    scopes = tuple(x.strip() for x in (args.style_scope or "workbook,dashboards").split(",") if x.strip())
    bad = [x for x in scopes if x not in _style.FORMAT_SCOPES]
    if bad or not scopes:
        ap.error(f"--style-scope: unknown scope {bad[0] if bad else ''!r}; choose from {', '.join(_style.FORMAT_SCOPES)}")
    on_clash = args.style_on_clash or "skip"
    if args.style_force and on_clash == "fail":
        ap.error("--style-force and --style-on-clash fail contradict each other: --style-force replaces what 'fail' refuses")
    return dict(style=style, style_scopes=scopes, style_force=args.style_force, style_on_clash=on_clash,
                style_palettes=args.style_palettes)


def _field_bound_note(counts) -> None:
    """One stderr line when planned keys also have a format bound to a field (information only; never touched)."""
    n = sum((counts or {}).values())
    if n:
        print(f"{n} key(s) also have a format bound to a field; those are not touched", file=sys.stderr)


def _print_style_report(s: dict) -> None:
    """The lines `style apply` prints after a write, for the style part of `template apply`."""
    for scope, c in s["counts"].items():
        print(f"style {scope}: applied {c['applied']} (added {c['added']}, forced {c['forced']}), same {c['same']}, "
              f"skipped {c['skipped']}, unsupported {c['unsupported']}, no target {c['no_target']}", file=sys.stderr)
    if s.get("boilerplate_kept"):
        print(f"{s['boilerplate_kept']} of the kept formats are values Tableau writes by default "
              "(margin 4, no border); --style-force replaces them", file=sys.stderr)
    _field_bound_note(s.get("field_bound_present"))
    if s["skipped"]:
        print(f"{len(s['skipped'])} format(s) kept (the template already sets them; --style-force replaces them): "
              + ", ".join(s["skipped"]), file=sys.stderr)
    if "palettes" in s:
        pc = s["palettes"]["counts"]
        print(f"palettes: added {pc['added']}, already there {pc['skipped_identical']}, renamed {pc['renamed']}, "
              f"replaced {pc['replaced']}, skipped {pc['skipped']}, invalid {pc['invalid']}", file=sys.stderr)
    for w in s["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    print("formats were added to the workbook; marks keep their colours; nothing here has been opened in Tableau",
          file=sys.stderr)


def _token_args(ap, items: list[str]) -> dict[str, str]:
    values = {}
    for item in items:
        if "=" not in item:
            ap.error(f"--token expects NAME=VALUE, got {item!r}")
        name, value = item.split("=", 1)
        values[name.strip()] = value
    return values


def _param_args(ap, items: list[str]) -> dict[str, str]:
    params = {}
    for item in items:
        if "=" not in item:
            ap.error(f"--param expects NAME=VALUE, got {item!r}")
        k, v = item.split("=", 1)
        params[k.strip()] = v
    return params


def _run_apply_folder(ap, args, style_kw) -> int:
    try:
        table = apply_template_folder(
            args.template, args.directory, output_dir=args.output_dir, patterns=args.pattern or DEFAULT_BATCH_PATTERNS,
            mapping=args.mapping, params=_param_args(ap, args.param), answers=args.answers, profile=args.profile,
            sheet=_sheet_arg(args.sheet), inputs=args.inputs, datasource=args.datasource, min_mapped=args.min_mapped,
            on_error=args.on_error, overwrite=args.overwrite, workers=args.workers, experimental=args.experimental,
            tokens=_token_args(ap, args.token), **style_kw)
    except BatchStopped as e:
        if not e.written:
            raise
        print(f"error: {e}", file=sys.stderr)   # --on-error stop after some files were written: a partial result
        return int(ExitCode.PARTIAL)
    _write(_df_text(table, args.format), None)
    counts = table["status"].value_counts().to_dict()
    where = args.output_dir or str(Path(args.directory) / "out")
    print(f"{counts.get('ok', 0)} written, {counts.get('skipped', 0)} skipped, {counts.get('error', 0)} failed; "
          f"summary in {Path(where) / 'summary.csv'}", file=sys.stderr)
    if style_kw:
        total = {c: int(table[c].fillna(0).sum()) for c in ("style_added", "style_kept", "style_forced", "style_unwritten")}
        print(f"style: {total['style_added']} format(s) added, {total['style_kept']} kept because the template already sets "
              f"them (--style-force replaces them), {total['style_forced']} forced, {total['style_unwritten']} not written; "
              "nothing here has been opened in Tableau", file=sys.stderr)
    return int(ExitCode.OK) if (table["status"] == "ok").all() else int(ExitCode.PARTIAL)


def _run_targets() -> int:
    from .connections import CLASSES
    rows = [{"class": c.name, "evidence": c.evidence, "schema": c.schema, "needs": " ".join(("server", "dbname", "table") + c.needs),
             "port": c.default_port or "-", "authentication": ", ".join(c.authentication) or "-"}
            for c in CLASSES.values()]
    _write(_df_text(pd.DataFrame(rows).sort_values("class"), "table"), None)
    print("evidence 'corpus': the connection is copied from workbooks Tableau wrote. Types that no corpus workbook "
          "shows for a class are copied from a sibling class and reported as unverified. No target file has been "
          "opened in Tableau yet.", file=sys.stderr)
    return int(ExitCode.OK)


def _run_target_make(ap, args) -> int:
    from .connections import TARGET_FORMAT, check_target
    from .schema import read_schema
    out = Path(args.output)
    if out.exists() and not args.overwrite:
        raise OutputRefusedError(f"refusing to overwrite {out} (pass --overwrite)")
    if bool(args.schema_file) == bool(args.column):
        ap.error("give the columns with --schema-file or with --column NAME:TYPE, not both or neither")
    body = {"format": TARGET_FORMAT, "version": 1, "class": args.conn_class, "server": args.server, "dbname": args.dbname}
    table = args.table
    if args.schema_file:
        schema_path = Path(args.schema_file)
        found = read_schema(str(schema_path))
        table = table or found.table
        shown = os.path.relpath(schema_path, out.resolve().parent)
        body["schema_file"] = Path(shown).as_posix()
    else:
        columns = []
        for item in args.column:
            if ":" not in item:
                ap.error(f"--column expects NAME:TYPE, got {item!r}")
            name, sql_type = item.rsplit(":", 1)
            columns.append({"name": name.strip(), "type": sql_type.strip()})
        body["columns"] = columns
    if not table:
        ap.error("--table is needed (the schema file names none)")
    body["table"] = table
    for key in ("schema", "port", "warehouse", "authentication"):
        if getattr(args, key):
            body[key] = getattr(args, key)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(body, indent=2, ensure_ascii=False) + "\n"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        target = check_target(json.loads(text), out, experimental=args.experimental)   # nothing is written if it fails
    tmp = out.with_name(f".{out.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, out)                   # an existing good file is replaced only by a complete, checked one
    finally:
        tmp.unlink(missing_ok=True)
    for w in caught:
        print(f"note: {w.message}", file=sys.stderr)
    if target["unverified_types"]:
        print(f"note: not seen in Tableau's own output for class {target['class']}: {', '.join(target['unverified_types'])}",
              file=sys.stderr)
    print(f"wrote {out} ({len(target['columns'])} column(s)); not opened in Tableau", file=sys.stderr)
    return int(ExitCode.OK)


def _sheet_arg(value):
    """`--sheet 2` is an index, `--sheet Orders` a name (a sheet really named `2` can be reached by index)."""
    return int(value) if value is not None and value.lstrip("-").isdigit() else value


def _run_template_update(ap, args) -> int:
    if args.no_style and args.style:
        ap.error("--no-style and --style contradict each other: give a style or drop the stored one, not both")
    given_opts = args.style_scope is not None or args.style_force or args.style_on_clash is not None or args.style_palettes
    if args.style is None and given_opts:
        ap.error("the --style-* options need --style (without it the stored style is applied again as it was recorded)")
    style_kw: dict = {}
    if args.style is not None:
        style_kw = _style_options(ap, args, args.style)
    style_kw["no_style"] = args.no_style
    t = load_template(args.template)
    report: dict = {}
    if args.write is None:
        table = template_update_report(t, args.workbook, old=args.old, data=args.data, **style_kw)
        if t.manifest_sha256 == (load_answers(args.workbook).get("template") or {}).get("manifest_sha256"):
            print("this workbook was made from exactly this template: nothing to update", file=sys.stderr)
            return int(ExitCode.OK)
        print(f"template revision {t.revision}: {len(table)} change(s)" if len(table) else "no changes that touch the answers",
              file=sys.stderr)
        _write(_df_text(table, args.format), None)
        if (table["impact"] == "needs-mapping").any():
            print("new required fields need a column: edit a mapping (template apply --mapping-out) and pass --mapping, "
                  "or use --allow-missing", file=sys.stderr)
        if (table["impact"] == "needs-value").any():
            print("new tokens need a value: pass --token NAME=VALUE (or give the token a default in the template)",
                  file=sys.stderr)
        if (table["impact"] == "needs-style").any():
            print("the old workbook recorded a style without its values; pass --style to apply one", file=sys.stderr)
        return _update_style_plan(ap, args, t, style_kw, table)
    try:
        out = update_from_answers(
            t, args.workbook, output_path=args.write or None, report=report, allow_missing=args.allow_missing,
            mapping=load_mapping(args.mapping) if args.mapping else None, old=args.old, data=args.data,
            datasource=args.datasource, sheet=_sheet_arg(args.sheet), experimental=args.experimental,
            tokens=_token_args(ap, args.token), **style_kw)
    except TemplateError:
        if report.get("changes") is not None and len(report["changes"]):
            _write(_df_text(report["changes"], args.format), None, stream=sys.stderr)
        raise
    if out is None:
        print("this workbook was made from exactly this template: nothing to update", file=sys.stderr)
        return int(ExitCode.OK)
    if not report["id_checked"]:
        print("note: the template or the answers have no template id, so they could not be matched", file=sys.stderr)
    for label, key in (("columns added", "columns_added"), ("columns gone", "columns_removed"),
                       ("saved parameter values dropped", "dropped_parameters"),
                       ("saved token values dropped", "dropped_tokens"),
                       ("saved columns that no longer fit", "conflicts")):
        if report.get(key):
            print(f"note: {label}: {', '.join(report[key])}", file=sys.stderr)
    for note in report.get("style_notes") or []:
        print(f"note: {note}", file=sys.stderr)
    print(f"wrote {out} (template revision {t.revision}, {len(report['changes'])} change(s))", file=sys.stderr)
    if "style" in report:
        _print_style_report(report["style"])
        s = report["style"]
        if s["unsupported"] or s["no_target"]:
            print("not written (unsupported or no target): " + ", ".join(s["unsupported"] + s["no_target"]), file=sys.stderr)
            return int(ExitCode.PARTIAL)
    return int(ExitCode.OK)


def _update_style_plan(ap, args, t, style_kw, table) -> int:
    """`template update` without --write: when a style would be applied (the one given, or the one the old workbook
    kept), its plan against the new workbook, built in memory. 1 when a format would fail under `--style-on-clash
    fail`, else 0. A plan that cannot be built (a required field with no column, ...) is said, not an error."""
    if not (table["kind"] == "style").any() or not (table.loc[table["kind"] == "style", "impact"] == "re-applied").any():
        return int(ExitCode.OK)
    report: dict = {}
    try:
        update_from_answers(t, args.workbook, report=report, allow_missing=True, old=args.old, data=args.data,
                            mapping=load_mapping(args.mapping) if args.mapping else None, datasource=args.datasource,
                            sheet=_sheet_arg(args.sheet), experimental=args.experimental,
                            tokens=_token_args(ap, args.token), plan_only=True, **style_kw)
    except TemplateError as e:
        print(f"note: the style plan was not built: {e}", file=sys.stderr)
        return int(ExitCode.OK)
    for note in report.get("style_notes") or []:
        print(f"note: {note}", file=sys.stderr)
    plan = report.get("style_plan")
    if plan is None:
        return int(ExitCode.OK)
    if args.format == "table":
        print("\nStyle plan:")
    _write(_df_text(plan, args.format), None)
    kept = plan[plan["action"].isin(("skip", "fail"))]
    _field_bound_note(plan.attrs.get("field_bound_present"))
    if int((plan["action"] == "fail").sum()):
        print(f"{len(kept)} format(s) already set in the new workbook with another value; --style-on-clash fail writes "
              "nothing (--style-on-clash skip keeps them, --style-force replaces them)", file=sys.stderr)
        return int(ExitCode.FINDING)
    if len(kept):
        print(f"{len(kept)} format(s) would be kept because the workbook already sets them (any existing format counts, "
              "even Tableau's defaults); --style-force replaces them", file=sys.stderr)
    print("style plan only, nothing written; add --write to write the workbook", file=sys.stderr)
    return int(ExitCode.OK)


def _ids(text: str | None, option: str = "--only") -> list[str] | None:
    """Rule ids from a comma-separated option. Nothing given (`None` or `""`) is None; a text that holds no id
    (`" "`, `","`) is an error, so a CI variable that expands to blanks cannot switch the check off."""
    if not text:
        return None
    ids = [i.strip() for i in text.split(",") if i.strip()]
    if not ids:
        raise UsageError(f"{option}: no rule ids in {text!r}")
    return ids


def _finding_exit(found, fail_on: str, crashed) -> ExitCode:
    """Exit code of a rule run: 3 when a rule crashed (a bug, whatever the findings), else 1 when a finding is at
    or above ``fail_on``, else 0."""
    if crashed:
        return ExitCode.CRASH
    return ExitCode.FINDING if exceeds(found, fail_on) else ExitCode.OK


def _run_template_check(args) -> int:
    found = check_template(args.template, only=_ids(args.only, "--only"), skip=_ids(args.skip, "--skip") or ())
    _write(format_findings(found, args.format, path=args.template), None)
    print(findings_summary(found), file=sys.stderr)
    crashed = found.attrs.get("crashed") or []
    if crashed:
        for rule_id in crashed:
            print(f"rule {rule_id} crashed (a bug in py-tbparse, not a finding about the template):\n"
                  + found.attrs["tracebacks"][rule_id], file=sys.stderr)
    return _finding_exit(found, args.fail_on, crashed)


def _run_template_drift(args) -> int:
    files = args.files if len(args.files) > 1 else args.files[0]
    found = check_drift(args.template, files, answers=args.answers, datasource=args.datasource,
                        sheet=_sheet_arg(args.sheet), only=_ids(args.only, "--only"),
                        skip=_ids(args.skip, "--skip") or (), max_files=args.max_files)
    if args.save_answers:
        save_union_answers(args.template, files, args.save_answers, answers=args.answers,
                           datasource=args.datasource, sheet=_sheet_arg(args.sheet))
    _write(format_findings(found, args.format, path=found.attrs.get("path")), None)
    saved = found.attrs.get("saved_fingerprint")
    print(f"{found.attrs['files']} file(s), merged fingerprint {found.attrs['fingerprint']}"
          + (f" ({'same as' if saved == found.attrs['fingerprint'] else 'differs from'} the saved answers)" if saved else ""),
          file=sys.stderr)
    print(findings_summary(found), file=sys.stderr)
    crashed = found.attrs.get("crashed") or []
    if crashed:
        for rule_id in crashed:
            print(f"rule {rule_id} crashed (a bug in py-tbparse, not a finding about the files):\n"
                  + found.attrs["tracebacks"][rule_id], file=sys.stderr)
        return _finding_exit(found, args.fail_on, crashed)
    if args.save_answers:
        print(f"wrote {args.save_answers}", file=sys.stderr)
    return _finding_exit(found, args.fail_on, crashed)


def _template_style_plan(t, data, mapping, plan, datasource, args, style_kw) -> int:
    """`template apply --style` without --write: the style plan against the workbook this would write (built in
    memory, nothing written). 1 when a format would fail under --style-on-clash fail, else 0."""
    report: dict = {}
    try:
        apply_template(t, data, mapping=mapping, params=plan.params, datasource=datasource, allow_missing=True,
                       report=report, tokens=plan.tokens, _dry_run=True, **style_kw)
    except TemplateError as e:
        print(f"note: the style plan was not built: {e}", file=sys.stderr)
        return int(ExitCode.OK)
    table = report["style_plan"]
    if args.format == "table":
        print("\nStyle plan:")
    _write(_df_text(table, args.format), None)
    kept = table[table["action"].isin(("skip", "fail"))]
    _field_bound_note(table.attrs.get("field_bound_present"))
    if int((table["action"] == "fail").sum()):
        print(f"{len(kept)} format(s) already set in the template with another value; --style-on-clash fail writes "
              "nothing (--style-on-clash skip keeps them, --style-force replaces them)", file=sys.stderr)
        return int(ExitCode.FINDING)
    if len(kept):
        n_bp = _style._boilerplate_kept(table.to_dict("records"))
        if n_bp:
            print(f"{n_bp} of them are values Tableau writes by default (margin 4, no border); --style-force replaces them",
                  file=sys.stderr)
        print(f"{len(kept)} format(s) would be kept because the template already sets them (any existing format counts, "
              "even Tableau's defaults); --style-force replaces them", file=sys.stderr)
    print("style plan only, nothing written; add --write to write the workbook", file=sys.stderr)
    return int(ExitCode.OK)


def _run_template(argv: list[str]) -> int:
    ap = build_template_arg_parser()
    args = ap.parse_args(argv)
    if args.action == "show" and args.output and not args.markdown:
        ap.error("--output needs --markdown")
    if args.action == "show":
        if args.markdown and args.format:
            ap.error("--format has no effect with --markdown")
        args.format = args.format or "table"
    style_kw = {}
    if args.action in ("make", "apply", "apply-folder"):     # usage mistakes (exit 2) come before anything is read
        style_kw = _style_options(ap, args, args.with_style if args.action == "make" else args.style)
    if args.action == "check":
        return _run_template_check(args)
    if args.action == "drift":
        return _run_template_drift(args)
    try:
        if args.action == "make":
            out = make_template(args.workbook, output_path=args.output, name=args.name,
                                description=args.description, keep_data=args.keep_data,
                                tokens=_token_args(ap, args.token) or None, **style_kw)
            t = load_template(out)
            req = int(t.fields()["required"].sum())
            tokens = t.manifest.get("tokens")
            print(f"wrote {out} ({req} required field(s), {len(t.parameters())} parameter(s)"
                  + (f", {len(tokens)} token(s): {', '.join(x['name'] for x in tokens)}" if tokens else "") + ")",
                  file=sys.stderr)
            made = t.manifest.get("style")
            if made:
                print(f"style {made['name']}: {made['applied']} format(s) written into the template's workbook, "
                      f"{made['skipped']} kept because the workbook already sets them"
                      + ("" if args.style_force or not made["skipped"] else " (--style-force replaces them)"),
                      file=sys.stderr)
                print("formats were added to the workbook; marks keep their colours; nothing here has been opened in Tableau",
                      file=sys.stderr)
            return int(ExitCode.OK)

        if args.action == "targets":
            return _run_targets()
        if args.action == "target-make":
            return _run_target_make(ap, args)
        if args.action == "update":
            return _run_template_update(ap, args)
        if args.action == "apply-folder":
            return _run_apply_folder(ap, args, style_kw)

        t = load_template(args.template)
        if args.action == "show" and args.markdown:
            page = template_markdown(t)
            if args.output and Path(args.output).resolve() == Path(args.template).resolve():
                raise OutputRefusedError(f"--output {args.output} is the template itself; it would be overwritten")
            if args.output:
                _create_output(args.output, page, inputs=(args.template,))
                print(f"wrote {args.output}", file=sys.stderr)
            else:
                sys.stdout.write(page)
            return int(ExitCode.OK)
        if args.action == "show":
            if t.manifest.get("description"):
                print(t.manifest["description"], file=sys.stderr)
            _write(_df_text(t.fields(), args.format), None)
            if args.format == "table" and len(t.parameters()):
                print("\nParameters:")
                _write(_df_text(t.parameters(), args.format), None)
            if args.format == "table" and len(t.tokens()):
                print("\nTokens ({{name}}; give them with --token NAME=VALUE):")
                _write(_df_text(t.tokens(), args.format), None)
            return int(ExitCode.OK)

        params = {}
        for item in args.param:
            if "=" not in item:
                ap.error(f"--param expects NAME=VALUE, got {item!r}")
            k, v = item.split("=", 1)
            params[k.strip()] = v
        plan = resolve_apply(t, args.data, mapping=load_mapping(args.mapping) if args.mapping else None,
                             params=params, datasource=args.datasource, data_datasource=args.data_datasource,
                             answers=args.answers, profile=args.profile, fuzzy_cutoff=args.cutoff,
                             sheet=_sheet_arg(args.sheet), experimental=args.experimental, tokens=_token_args(ap, args.token))
        data, mapping = plan.data, plan.mapping
        datasource = plan.entry["name"]
        _write(_df_text(mapping, args.format), None)
        if args.mapping_out:
            _write(mapping.to_csv(index=False), args.mapping_out)
        if plan.changed:
            print("note: the data's columns differ from the answers' last run", file=sys.stderr)
        for field in plan.stale:
            print(f"note: saved mapping for {field} no longer fits the data", file=sys.stderr)
        broken = broken_sheets(t, mapping, datasource=datasource)
        for r in broken.to_dict("records"):
            name = r["caption"] or r["field"].strip("[]")
            more = "".join(f"; {label}: {r[key]}" for key, label in
                           (("dashboards", "dashboards"), ("calculations", "calculations"), ("filters", "filtered by")) if r[key])
            print(f"missing: {name} (breaks: {r['sheets'] or 'no sheet'}{more})", file=sys.stderr)
        if args.explain:
            print("\nWhat applying changes:", file=sys.stderr)
            _write(_df_text(explain(t, data, mapping, datasource=datasource), args.format), None, stream=sys.stderr)
        if args.xml_diff:
            import tempfile

            print("\nXML changes (normalised diff, template -> output):", file=sys.stderr)
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    probe = apply_template(t, data, mapping=mapping, params=plan.params,
                                           output_path=str(Path(tmp) / "probe.twbx"), datasource=datasource,
                                           allow_missing=args.allow_missing, tokens=plan.tokens)
                    text = normalised_diff(t.path, probe, name_a=Path(t.path).name, name_b="(output)")
                    sys.stderr.write(text or "no difference\n")
                except TemplateError as e:
                    print(f"not built: {e}", file=sys.stderr)
        if args.check:
            found = check_data(t, data, mapping, datasource=datasource, deep=args.deep)
            print("\nData checks:" + ("" if len(found) else " nothing found"), file=sys.stderr)
            if len(found):
                _write(_df_text(found, args.format), None, stream=sys.stderr)
        if args.write is None:
            try:
                _token_values(t, plan.tokens)    # what a write would refuse about the tokens, said before it is tried
            except TemplateError as e:
                print(f"note: --write would stop: {e}", file=sys.stderr)
            if not broken.empty:
                print("required fields are unmapped; edit the mapping (--mapping-out / --mapping) "
                      "or pass --allow-missing", file=sys.stderr)
            if style_kw:
                return _template_style_plan(t, data, mapping, plan, datasource, args, style_kw)
            return int(ExitCode.OK)
        report: dict = {}
        out = apply_template(t, data, mapping=mapping, params=plan.params, output_path=args.write or None,
                             datasource=datasource, allow_missing=args.allow_missing, report=report,
                             answers=args.answers, profile=args.profile, tokens=plan.tokens, **style_kw)
        print(f"wrote {out} ({report['mapped']} field(s) mapped, {report['missing']} missing, "
              f"{report['parameters']} parameter(s) set)", file=sys.stderr)
        if "style" in report:
            _print_style_report(report["style"])
            s = report["style"]
            if s["unsupported"] or s["no_target"]:
                print("not written (unsupported or no target): " + ", ".join(s["unsupported"] + s["no_target"]), file=sys.stderr)
                return int(ExitCode.PARTIAL)
        return int(ExitCode.OK)
    except Exception as e:
        return _fail(e)


def build_library_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="py-tbparse library",
        description="Take calculated fields and parameters out of one workbook (a *.library.json file) and add "
                    "them to another. The output follows what Tableau writes but was never opened in Tableau.",
    )
    sub = ap.add_subparsers(dest="action", required=True)

    ex = sub.add_parser("export", help="save the calculated fields and parameters of WORKBOOK as a library")
    ex.add_argument("workbook")
    ex.add_argument("--output", "-o", required=True, help="library file, e.g. sales.library.json")
    ex.add_argument("--overwrite", action="store_true", help="replace the library file if it exists")
    ex.add_argument("--datasource", help="internal name or caption (needed when several have a connection)")
    ex.add_argument("--folder", help="only the calculations and parameters in this folder")
    ex.add_argument("--field", action="append", default=[], metavar="NAME",
                    help="only this calculation or parameter, by name or caption (repeatable)")
    ex.add_argument("--no-dependencies", action="store_true",
                    help="do not add the calculations and parameters a chosen one uses (they become required)")
    ex.add_argument("--no-parameters", action="store_true", help="leave out parameters nobody picked")
    ex.add_argument("--name", help="library name (default: the workbook's)")
    ex.add_argument("--description", help="what the library is for")

    sh = sub.add_parser("show", help="list what a library holds and needs")
    sh.add_argument("library")
    sh.add_argument("--markdown", action="store_true", help="print a Markdown page")

    im = sub.add_parser(
        "import", help="add a library to WORKBOOK: print the plan; with --write, make the workbook",
        description="Without --write nothing is written: the plan says what would be added, skipped or "
                    "renamed. With --write a copy of the workbook is written (never over the original). "
                    "The default clash policy is fail (it used to be rename). "
                    "Exit codes: 4 error, 5 a clash under --on-clash fail or an existing output, 7 when an entry could not be imported.",
    )
    im.add_argument("workbook")
    im.add_argument("library")
    im.add_argument("--datasource", help="target datasource (internal name or caption)")
    im.add_argument("--mapping", help="CSV with `field` and `mapped_to` (a column name) to say which field a required one is")
    im.add_argument("--on-clash", choices=CLASH_POLICIES, default="fail",
                    help="a name already in use: fail (default, nothing is written), rename the new caption, or skip it")
    im.add_argument("--output", "-o", help="output workbook (default: <name>_library.<ext> beside the workbook)")
    im.add_argument("--overwrite", action="store_true", help="replace the output file if it exists (never the input)")
    im.add_argument("--write", action="store_true", help="write the workbook")
    im.add_argument("--format", choices=("table", "csv", "json"), default="table", help="plan format (default: table)")
    return ap


def _library_markdown(lib: dict) -> str:
    lines = [f"# {lib['name']}", ""]
    if lib.get("description"):
        lines += [lib["description"], ""]
    src = lib.get("source", {})
    lines += [f"From {src.get('workbook')}, datasource {src.get('datasource_caption') or src.get('datasource')}.", ""]
    lines += ["## Calculations and parameters", ""]
    for e in lib["entries"]:
        lines += [f"### {e.get('caption') or e['name']} ({e['kind']}, {e.get('datatype')})", "",
                  "```", e.get("formula_display") or e.get("formula") or "", "```", ""]
    lines += ["## Needs", "", "| kind | name | used by |", "| --- | --- | --- |"]
    by_uid = {e["uid"]: e for e in lib["entries"]}
    for r in lib["required"]:
        users = ", ".join((by_uid[u].get("caption") or by_uid[u]["name"]) for u in r.get("used_by", []) if u in by_uid)
        lines.append(f"| {r['kind']} | {r.get('caption') or r['name']} | {users} |")
    return "\n".join(lines) + "\n"


def _run_library(argv: list[str]) -> int:
    ap = build_library_arg_parser()
    args = ap.parse_args(argv)
    try:
        if args.action == "export":
            report: dict = {}
            lib = export_library(TwbParser(args.workbook), datasource=args.datasource, select=args.field or None,
                                 folder=args.folder, with_dependencies=not args.no_dependencies,
                                 include_parameters=not args.no_parameters, name=args.name,
                                 description=args.description, report=report)
            out = save_library(lib, args.output, overwrite=args.overwrite, inputs=(args.workbook,))
            print(f"wrote {out} ({report['exported']} entries, {report['required']} required)", file=sys.stderr)
            if report["unsupported"]:
                print(f"not exported (they refer to another datasource): {', '.join(report['unsupported_names'])}",
                      file=sys.stderr)
            return int(ExitCode.OK)
        if args.action == "show":
            lib = load_library(args.library)
            if args.markdown:
                sys.stdout.write(_library_markdown(lib))
                return int(ExitCode.OK)
            if lib.get("description"):
                print(lib["description"], file=sys.stderr)
            print(_df_text(library_table(lib), "table"))
            for e in lib["entries"]:
                print(f"\n{e.get('caption') or e['name']} ({e['kind']}):\n{e.get('formula_display') or e.get('formula')}")
            return int(ExitCode.OK)
        parser = TwbParser(args.workbook)
        library = load_library(args.library)
        try:
            plan = plan_import(parser, library, datasource=args.datasource, mapping=args.mapping or None,
                               on_clash=args.on_clash)
        except RefusedError as e:
            if args.write:
                raise
            print(f"error: {e}", file=sys.stderr)   # a dry run that finds what --write would refuse
            return int(ExitCode.FINDING)
        print(_df_text(plan, args.format))
        if not args.write:
            rows = plan[plan["uid"] != ""]
            bad = rows["action"].str.startswith("fail").sum()
            print(f"plan only, nothing written; add --write to make the workbook"
                  + (f" ({bad} entries cannot be imported; edit a mapping, see --mapping)" if bad else ""), file=sys.stderr)
            return int(ExitCode.FINDING) if bad else int(ExitCode.OK)
        report = {}
        out = import_library(parser, library, datasource=args.datasource, mapping=args.mapping or None,
                             on_clash=args.on_clash, output_path=args.output, overwrite=args.overwrite, report=report)
        print(f"wrote {out}", file=sys.stderr)
        print(f"added {report['added']}, already there {report['skipped_identical']}, renamed {report['renamed']}, "
              f"skipped {report['skipped']}, failed {report['failed']}, skipped as dependents {report['skipped_dependents']}",
              file=sys.stderr)
        if report["failed"] or report["skipped_dependents"]:
            names = report["failed_names"] + report["skipped_dependents_names"]
            print(f"not imported: {', '.join(names)}", file=sys.stderr)
            return int(ExitCode.PARTIAL)
        return int(ExitCode.OK)
    except Exception as e:
        return _fail(e)


def build_style_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="py-tbparse style",
        description="Colour palettes and formatting: list the named custom palettes of workbooks, Preferences.tps "
                    "files and *.style.json files, export them, and add them to a new Preferences.tps or a copy "
                    "of a workbook. Palettes become selectable in the colour picker; nothing is recoloured. "
                    "'extract' saves the fonts, workbook style rules and dashboard zone styles of a workbook as a "
                    "style file; 'apply' writes the fonts and workbook rules of a style file onto a copy of a workbook "
                    "and never replaces a format the workbook already has unless --force. Never opened in Tableau.",
    )
    sub = ap.add_subparsers(dest="action", required=True)
    clash = dict(choices=_style.CLASH_POLICIES, default="fail",
                 help="a palette name already used with other colours: fail (default), skip, rename or replace")

    sh = sub.add_parser("show", help="list the palettes (default) or formatting in each SRC")
    sh.add_argument("source", nargs="+", metavar="SRC", help=".twb, .twbx, .tps or .style.json")
    sh.add_argument("--what", choices=("palettes", "formats", "all"), default="palettes",
                    help="palettes (default), formats (fonts, workbook rules, dashboard roles; no .tps) or all")
    sh.add_argument("--include-inline", action="store_true",
                    help="also list/use the colour ramps written inside sheets, as palettes with generated names (adds columns origin, sheet and field); "
                         "the sheets keep their own ramps and nothing is recoloured")
    sh.add_argument("--scope", default="workbook,dashboards", metavar="LIST",
                    help="with --what formats on a workbook: workbook,dashboards,sheets,titles (default workbook,dashboards)")

    xt = sub.add_parser(
        "extract", help="save the name-free fonts, workbook rules and dashboard zone styles of SRC as a style file",
        description="Reads SRC (.twb or .twbx) and writes a new *.style.json (version 2; version 3 only when --scope titles found title run formatting). Formats bound to a field, "
                    "colour encodings, device layouts and feature-flag (_.fcp.*) elements are not read and are "
                    "counted. Nothing is invented: a workbook without such formatting gives empty sections. "
                    "Exit codes: 0 written, 4 error, 5 output exists.",
    )
    xt.add_argument("source", metavar="SRC", help=".twb or .twbx")
    xt.add_argument("--output", "-o", required=True, help="OUT.style.json (a new file)")
    xt.add_argument("--dashboard", metavar="NAME", help="take dashboard styles from this dashboard only")
    xt.add_argument("--scope", default="workbook,dashboards", metavar="LIST",
                    help="workbook,dashboards,sheets,titles (default workbook,dashboards); sheets reads every worksheet's name-free table style; "
                         "titles reads the font attributes of sheet and dashboard title runs (a version 3 file; the text is never read)")
    xt.add_argument("--no-palettes", action="store_true", help="leave the palettes out")
    xt.add_argument("--name", help="name stored in the style file (default: the workbook's name)")
    xt.add_argument("--overwrite", action="store_true", help="replace the output if it exists (never an input)")
    sh.add_argument("--format", choices=("table", "csv", "json"), default="table", help="output format (default: table)")

    ex = sub.add_parser("export", help="save the palettes of the SRC files as a Preferences.tps or a style file")
    ex.add_argument("source", nargs="+", metavar="SRC")
    ex.add_argument("--output", "-o", required=True, help="OUT.tps or OUT.style.json (a new file)")
    ex.add_argument("--palette", action="append", default=[], metavar="NAME", help="only this palette (repeatable)")
    ex.add_argument("--include-inline", action="store_true",
                    help="also list/use the colour ramps written inside sheets, as palettes with generated names (workbook sources only; --palette can name them); "
                         "the sheets keep their own ramps and nothing is recoloured")
    ex.add_argument("--on-clash", **clash)
    ex.add_argument("--name", help="name stored in a style file")
    ex.add_argument("--overwrite", action="store_true", help="replace the output if it exists (never an input or a Preferences.tps)")

    im = sub.add_parser(
        "import", help="add the palettes of LIB to TARGET: print the plan; with --write, write a new file",
        description="Without --write nothing is written. With --write a new file is written next to TARGET "
                    "(or at --output): never over the input and never over an existing Preferences.tps. "
                    "Exit codes: 4 error, 5 output exists or a name clash under --on-clash fail, 7 when a palette was "
                    "invalid but the rest were written.",
    )
    im.add_argument("library", metavar="LIB", help=".twb, .twbx, .tps or .style.json to take palettes from")
    im.add_argument("target", metavar="TARGET", help=".tps, .twb or .twbx to add them to (it is not modified)")
    im.add_argument("--palette", action="append", default=[], metavar="NAME", help="only this palette (repeatable)")
    im.add_argument("--include-inline", action="store_true",
                    help="also list/use the colour ramps written inside sheets, as palettes with generated names (LIB may be the target itself); "
                         "the sheets keep their own ramps and nothing is recoloured")
    im.add_argument("--on-clash", **clash)
    im.add_argument("--output", "-o", help="new file (default: <name>_palettes.<ext> beside TARGET)")
    im.add_argument("--overwrite", action="store_true", help="replace an earlier output (never the input or a Preferences.tps)")
    im.add_argument("--write", action="store_true", help="write the file")
    im.add_argument("--format", choices=("table", "csv", "json"), default="table", help="plan format (default: table)")

    ap_apply = sub.add_parser(
        "apply", help="write the fonts and workbook rules of STYLE onto a copy of TARGET: print the plan; with --write, write a new file",
        description="Without --write nothing is written. With --write a new file is written next to TARGET (or at "
                    "--output): never over the input and never over an existing file unless --overwrite. A format "
                    "the target already has is kept (even Tableau's own defaults) unless --force. This writes "
                    "the workbook and dashboard scopes by default; sheet formats (sheet_defaults) are written only "
                    "with --scope sheets. Exit codes: 4 error, 5 output exists or, under --on-clash fail, a format that would be kept; "
                    "7 a dashboard or sheet had no target (for example no title zone) but the rest was written.",
    )
    ap_apply.add_argument("style", metavar="STYLE", help="a .style.json, or a .twb/.twbx whose formatting is extracted")
    ap_apply.add_argument("target", metavar="TARGET", help=".twb or .twbx to restyle (it is not modified)")
    ap_apply.add_argument("--scope", default="workbook,dashboards", metavar="LIST",
                     help="workbook,dashboards,sheets,titles (default workbook,dashboards); sheet formats are written only with sheets, "
                          "title run fonts only with titles (they set attributes on existing title runs and never create a title or change its text)")
    ap_apply.add_argument("--dashboard", action="append", default=[], metavar="NAME", help="only this dashboard of the target (repeatable, exact name)")
    ap_apply.add_argument("--sheet", action="append", default=[], metavar="NAME", help="only this sheet of the target (repeatable, exact name)")
    ap_apply.add_argument("--on-clash", choices=("skip", "fail"), default=None,
                     help="a format the target already has with another value: skip (default, keep it and say so) or fail (write nothing)")
    ap_apply.add_argument("--force", action="store_true", help="replace formats the target already has (in place)")
    ap_apply.add_argument("--palettes", action="store_true", help="also add the style's palettes (ignored otherwise)")
    ap_apply.add_argument("--palette-on-clash", **clash)
    ap_apply.add_argument("--output", "-o", help="new file (default: <name>_styled.<ext> beside TARGET)")
    ap_apply.add_argument("--overwrite", action="store_true", help="replace an earlier output (never the input)")
    ap_apply.add_argument("--write", action="store_true", help="write the file")
    ap_apply.add_argument("--format", choices=("table", "csv", "json"), default="table", help="plan format (default: table)")

    ck = sub.add_parser("check", help="look for problems in a .tps or .style.json file (exit 1 if a problem is found, 4 if the file cannot be read)")
    ck.add_argument("file")
    return ap


def _print_ramp_note(inline: dict) -> None:
    print(f"{inline['exported']} colour ramp(s) written as named palettes; their sheets still use their own ramps; "
          f"ramp settings (reverse, steps, centre) are not part of a palette ({inline['settings_dropped']} ramps had some)",
          file=sys.stderr)


def _run_style(argv: list[str]) -> int:
    ap = build_style_arg_parser()
    args = ap.parse_args(argv)
    try:
        if args.action == "show":
            scopes = tuple(x.strip() for x in args.scope.split(",") if x.strip())
            if args.what in ("palettes", "all"):
                print(_df_text(_style.palettes_table(args.source, include_inline=args.include_inline), args.format))
            if args.what in ("formats", "all"):
                srcs = [x for x in args.source if not x.lower().endswith(".tps")]
                print(_df_text(_style.format_table(srcs, scopes=scopes), args.format))
            return int(ExitCode.OK)
        if args.action == "extract":
            out = Path(args.output)
            if not out.name.lower().endswith(".style.json"):
                raise _style.StyleUsageError(f"the output must end in .style.json, got {out.name}")
            if out.exists() and Path(args.source).exists() and out.resolve() == Path(args.source).resolve():
                raise OutputRefusedError(f"refusing to overwrite the input: {out}")
            rep: dict = {}
            scopes_read = tuple(x.strip() for x in args.scope.split(",") if x.strip())
            style = _style.extract_style(
                args.source, dashboard=args.dashboard, palettes=not args.no_palettes, name=args.name, report=rep,
                scopes=scopes_read)
            _style.save_style(style, out, overwrite=args.overwrite)
            c = rep["counts"]
            print(f"wrote {out}", file=sys.stderr)
            print(f"read {c['fonts']} font format(s), {c['workbook_rules']} workbook rule format(s), "
                  f"{c['dashboard_roles']} dashboard role format(s), {c['dashboard_rules']} dashboard rule "
                  f"format(s), {c['sheet_defaults']} sheet format(s), "
                  + (f"{c['title_runs']} title run attribute(s) (names and values only, never the text), "
                     if "titles" in scopes_read else "")
                  + f"{c['palettes']} palette(s)", file=sys.stderr)
            print(f"not read: {c['field_skipped']} bound to a field, {c['encoding_skipped']} colour encoding(s), "
                  f"{c['fcp_skipped']} feature-flag element(s), {c['unsupported']} outside the whitelist",
                  file=sys.stderr)
            if not any(c[k] for k in ("fonts", "workbook_rules", "dashboard_roles", "dashboard_rules", "sheet_defaults", "title_runs", "palettes")):
                print("nothing to extract: the workbook has no such formatting (no defaults were invented)", file=sys.stderr)
            for m in rep["mixed"]:
                print(f"mixed (the most frequent value was kept): {m}", file=sys.stderr)
            for w in rep["warnings"]:
                print(f"warning: {w}", file=sys.stderr)
            for w in _style.style_warnings(style):
                print(f"warning: {w}", file=sys.stderr)
            print("a summary of what the workbook does, not a record of one zone; not opened in Tableau", file=sys.stderr)
            return int(ExitCode.OK)
        if args.action == "apply":
            scopes = tuple(x.strip() for x in args.scope.split(",") if x.strip())
            opts = dict(scopes=scopes, dashboards=args.dashboard or None, sheets=args.sheet or None, force=args.force,
                        on_clash=args.on_clash or "skip")
            plan = _style.plan_style(args.target, args.style, **opts)
            print(_df_text(plan, args.format))
            kept = plan[plan["action"].isin(("skip", "fail"))]
            _field_bound_note(plan.attrs.get("field_bound_present"))
            if int((plan["action"] == "fail").sum()):
                print(f"{len(kept)} format(s) already set in the target with another value; --on-clash fail writes nothing "
                      "(--on-clash skip keeps them, --force replaces them)", file=sys.stderr)
                return int(ExitCode.REFUSED) if args.write else int(ExitCode.FINDING)
            if not args.write:
                if len(kept):
                    n_bp = _style._boilerplate_kept(plan.to_dict("records"))
                    if n_bp:
                        print(f"{n_bp} of them are values Tableau writes by default (margin 4, no border); "
                              "--force replaces them", file=sys.stderr)
                    print(f"{len(kept)} format(s) would be kept because the target already sets them (any existing "
                          "format counts, even Tableau's defaults); --force replaces them", file=sys.stderr)
                print("plan only, nothing written; add --write to write a new file", file=sys.stderr)
                return int(ExitCode.OK)
            report = {}
            out = _style.apply_style(args.target, args.style, output_path=args.output, overwrite=args.overwrite,
                                     palettes=args.palettes, palette_on_clash=args.palette_on_clash, report=report, **opts)
            print(f"wrote {out}", file=sys.stderr)
            for scope, c in report["counts"].items():
                print(f"{scope}: applied {c['applied']} (added {c['added']}, forced {c['forced']}), same {c['same']}, "
                      f"skipped {c['skipped']}, unsupported {c['unsupported']}, no target {c['no_target']}", file=sys.stderr)
            if report.get("boilerplate_kept"):
                print(f"{report['boilerplate_kept']} of the kept formats are values Tableau writes by default "
                      "(margin 4, no border); --force replaces them", file=sys.stderr)
            if report["skipped"]:
                print("kept (the target already sets them): " + ", ".join(report["skipped"]), file=sys.stderr)
            if "palettes" in report:
                pc = report["palettes"]["counts"]
                print(f"palettes: added {pc['added']}, already there {pc['skipped_identical']}, renamed {pc['renamed']}, "
                      f"replaced {pc['replaced']}, skipped {pc['skipped']}, invalid {pc['invalid']}", file=sys.stderr)
            for w in report["warnings"]:
                print(f"warning: {w}", file=sys.stderr)
            print("formats were added to the workbook; marks keep their colours; nothing here has been opened in Tableau",
                  file=sys.stderr)
            if report["unsupported"] or report["no_target"]:
                print("not written (unsupported or no target): " + ", ".join(report["unsupported"] + report["no_target"]),
                      file=sys.stderr)
                return int(ExitCode.PARTIAL)
            return int(ExitCode.OK)
        if args.action == "check":
            try:
                problems = _style.check_style_file(args.file, raise_unreadable=True)
            except (InputError, UsageError) as e:   # unreadable (4) or wrong file type (2); not a problem found
                return _fail(e)
            for line in problems:
                print(line)
            hard = [p for p in problems if not p.startswith("warning:")]
            print(f"{args.file}: {len(hard)} problem(s)" if hard else f"{args.file}: no problems found", file=sys.stderr)
            return int(ExitCode.FINDING) if hard else int(ExitCode.OK)
        report: dict = {}
        if args.action == "export":
            out = _style.export_palettes(args.source, args.output, select=args.palette or None,
                                         on_clash=args.on_clash, name=args.name, overwrite=args.overwrite, report=report,
                                         include_inline=args.include_inline)
            print(f"wrote {out}", file=sys.stderr)
            if args.include_inline and report["inline"]["exported"]:
                _print_ramp_note(report["inline"])
        else:
            lib = args.library
            if args.include_inline:
                lib = [r for r in _style.palette_records(lib, include_inline=True) if not r.get("_skip")]
            plan = _style.plan_palette_import(args.target, lib, on_clash=args.on_clash,
                                              select=args.palette or None)
            if not args.write:
                print(_df_text(plan, args.format))
                clashes = int((plan["action"] == "fail").sum())
                if clashes:
                    print(f"{clashes} palette name(s) clash with other colours; --on-clash replace, rename or skip "
                          "decides what happens (the default, fail, writes nothing)", file=sys.stderr)
                    return int(ExitCode.FINDING)
                print("plan only, nothing written; add --write to write a new file", file=sys.stderr)
                return int(ExitCode.OK)
            out = _style.import_palettes(args.target, lib, output_path=args.output, on_clash=args.on_clash,
                                         select=args.palette or None, overwrite=args.overwrite, report=report)
            print(f"wrote {out}", file=sys.stderr)
            print("palettes are now in the colour picker; existing marks keep their colours", file=sys.stderr)
            if out.lower().endswith(".tps"):
                print("copy it over My Tableau Repository/Preferences.tps (keep a backup) and restart Tableau "
                      "Desktop; py-tbparse never writes that file itself", file=sys.stderr)
        c = report["counts"]
        print(f"added {c['added']}, already there {c['skipped_identical']}, renamed {c['renamed']}, "
              f"replaced {c['replaced']}, skipped {c['skipped']}, invalid {c['invalid']}", file=sys.stderr)
        print("not opened in Tableau: check a copy first", file=sys.stderr)
        for w in report["warnings"]:
            print(f"warning: {w}", file=sys.stderr)
        if report["invalid"]:
            print(f"not written (invalid): {', '.join(report['invalid'])}", file=sys.stderr)
            return int(ExitCode.PARTIAL)
        return int(ExitCode.OK)
    except Exception as e:
        return _fail(e)


def build_scaffold_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="py-tbparse scaffold",
        description="Dashboard layouts: save the layout of one dashboard (a *.scaffold.json file) and use it to "
                    "make a NEW dashboard in a copy of a workbook, with your own sheets in its slots. First slice: "
                    "the source needs a single tiled root; filters, legends, parameter controls, images, buttons "
                    "and device layouts are dropped and listed. The output was never opened in Tableau.",
    )
    sub = ap.add_subparsers(dest="action", required=True)

    mk = sub.add_parser("make", help="save the layout of a dashboard of WORKBOOK as a scaffold")
    mk.add_argument("workbook")
    mk.add_argument("--dashboard", "-d", help="dashboard to take the layout from (optional when there is only one)")
    mk.add_argument("--output", "-o", required=True, help="scaffold file, e.g. overview.scaffold.json")
    mk.add_argument("--name", help="scaffold name (default: the dashboard's)")
    mk.add_argument("--description", default="", help="what the layout is for")
    mk.add_argument("--overwrite", action="store_true", help="replace the scaffold file if it exists")

    sh = sub.add_parser("show", help="list the slots of a scaffold and what was dropped from it")
    sh.add_argument("scaffold")
    sh.add_argument("--format", choices=("table", "csv", "json"), default="table", help="output format (default: table)")

    ap_ = sub.add_parser(
        "apply", help="make a new dashboard in a copy of WORKBOOK: print the plan; with --write, write the copy",
        description="Without --write nothing is written. With --write a new file is written next to WORKBOOK (or "
                    "at --output): never over the input. The dashboard is always new; existing ones are not "
                    "touched. Exit codes: 4 on an error, 5 when the output exists.",
    )
    ap_.add_argument("workbook")
    ap_.add_argument("scaffold")
    ap_.add_argument("--name", required=True, help="name of the new dashboard (must be unused)")
    ap_.add_argument("--sheet", action="append", default=[], metavar="SHEET",
                     help="sheet for the next slot (repeatable, in slot order)")
    ap_.add_argument("--sheets", metavar="A,B,C", help="the same as comma-separated names (use --sheet if a name has a comma)")
    ap_.add_argument("--allow-empty", action="store_true", help="leave slots without a sheet blank instead of failing")
    ap_.add_argument("--output", "-o", help="new file (default: <name>_scaffold.<ext> beside WORKBOOK)")
    ap_.add_argument("--overwrite", action="store_true", help="replace an earlier output (never the input)")
    ap_.add_argument("--write", action="store_true", help="write the file")
    ap_.add_argument("--format", choices=("table", "csv", "json"), default="table", help="plan format (default: table)")
    return ap


def _run_scaffold(argv: list[str]) -> int:
    ap = build_scaffold_arg_parser()
    args = ap.parse_args(argv)
    try:
        if args.action == "make":
            sc = _scaffold.make_scaffold(args.workbook, args.dashboard, name=args.name, description=args.description)
            out = _scaffold.save_scaffold(sc, args.output, overwrite=args.overwrite, inputs=(args.workbook,))
            print(f"wrote {out}", file=sys.stderr)
            print(f"{len(sc['slots'])} slot(s); dropped {len(sc['dropped'])} item(s) (scaffold show lists them)",
                  file=sys.stderr)
            return int(ExitCode.OK)
        if args.action == "show":
            sc = _scaffold.load_scaffold(args.scaffold)
            if args.format == "json":
                print(json.dumps({k: sc.get(k) for k in ("name", "description", "source", "slots", "dropped")},
                                 indent=2, ensure_ascii=False))
                return int(ExitCode.OK)
            if args.format == "table":
                print(f"scaffold {sc.get('name')!r} from dashboard {sc.get('source', {}).get('dashboard')!r}")
                print("\nslots")
            print(_df_text(_scaffold.scaffold_slots(sc), args.format))
            if args.format == "table":
                print("\ndropped")
                print(_df_text(_scaffold.scaffold_dropped(sc), "table"))
            return int(ExitCode.OK)
        sheets = list(args.sheet)
        if args.sheets:
            sheets += [s.strip() for s in args.sheets.split(",") if s.strip()]
        sc = _scaffold.load_scaffold(args.scaffold)
        if not args.write:
            plan = _scaffold.scaffold_plan(args.workbook, sc, args.name, sheets, allow_empty=args.allow_empty)
            print(_df_text(plan, args.format))
            print("plan only, nothing written; add --write to write a new file", file=sys.stderr)
            return int(ExitCode.OK)
        report: dict = {}
        out = _scaffold.apply_scaffold(args.workbook, sc, args.name, sheets, output_path=args.output,
                                       overwrite=args.overwrite, allow_empty=args.allow_empty, report=report)
        print(f"wrote {out}", file=sys.stderr)
        print(f"new dashboard {args.name!r}: {report['zones']} zone(s); existing dashboards untouched", file=sys.stderr)
        print("not opened in Tableau: check a copy first", file=sys.stderr)
        return int(ExitCode.OK)
    except Exception as e:
        return _fail(e)


def _is_reserved_subcommand(argv: list[str], name: str) -> bool:
    """True if `argv` invokes the `name` subcommand -- but don't let that
    shadow an actual workbook that happens to be named exactly "diff" or
    "batch" (no extension) sitting in the current directory. A folder of that
    name (`docs/` in a project root) is not a workbook and does not count."""
    return argv[:1] == [name] and not Path(name).is_file()


_WORKBOOK_ERRORS = (FileNotFoundError, ValueError, OSError, zipfile.BadZipFile, etree.XMLSyntaxError)


def _run_audit(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="py-tbparse audit",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Look for what a workbook author probably did not mean: unused calculations and parameters, "
                    "duplicate or circular calculations, custom SQL, extract leftovers. Findings go to stdout, a "
                    "count to stderr; the exit code is 1 when a finding is at or above --fail-on, 2 when "
                    "an option is wrong, 3 when a rule crashed (whatever --fail-on says; the traceback goes to "
                    "stderr) or py-tbparse itself failed, 4 when the workbook cannot be read. Rule ids are stable: use them in CI configs. Nothing "
                    "is written or changed, and nothing is opened in Tableau.",
        epilog="rules:\n" + audit_rules_help(),
    )
    ap.add_argument("workbook")
    ap.add_argument("--format", "-f", choices=["table", "csv", "json", *CI_FORMATS], default="table",
                    help="table, csv, json, or a CI format: junit (XML), sarif (2.1.0) or github (workflow commands)")
    ap.add_argument("--fail-on", choices=["error", "warning", "info", "never"], default="error",
                    help="exit 1 when a finding has this severity or worse (default: error)")
    ap.add_argument("--only", help="comma-separated rule ids to run, e.g. A001,A003")
    ap.add_argument("--skip", help="comma-separated rule ids not to run")
    ap.add_argument("--output", "-o", help="write the findings to this file instead of printing them")
    args = ap.parse_args(argv)
    found = audit(args.workbook, only=_ids(args.only, "--only"), skip=_ids(args.skip, "--skip") or ())
    _write(format_findings(found, args.format, path=args.workbook), args.output, inputs=(args.workbook,))
    print(findings_summary(found), file=sys.stderr)
    crashed = found.attrs.get("crashed") or []
    if crashed:
        for rule_id in crashed:
            print(f"rule {rule_id} crashed (a bug in py-tbparse, not a finding about the workbook):\n"
                  + found.attrs["tracebacks"][rule_id], file=sys.stderr)
    return _finding_exit(found, args.fail_on, crashed)


def _lineage_text(df: pd.DataFrame, fmt: str, server, generated_at, header: str, complete: bool) -> str:
    if fmt == "json":
        return json.dumps({"server": server, "generated_at": generated_at, "complete": complete,
                           "rows": df.to_dict(orient="records")}, indent=2)
    return header + "\n" + _df_text(df, fmt)


def _fail_redacted(e: BaseException, secrets: list[str]) -> int:
    """``_fail`` for the live command: the message is scrubbed of the token, and an unexpected error prints only the
    frames (file, line, function) and never the source lines, local values or an exception chain."""
    from . import live
    code = int(ExitCode.CRASH) if isinstance(e, live.LiveStop) else exit_code_for(e)
    if code in (0, INTERRUPTED) or isinstance(e, OSError):
        return _fail(e)
    msg = live.redact(str(e), secrets)
    if code == 3 and not isinstance(e, live.LiveStop):
        print(f"internal error: {type(e).__name__}: {msg}", file=sys.stderr)
        for fr in traceback.extract_tb(e.__traceback__):
            print(f"  {fr.filename}:{fr.lineno} in {fr.name}", file=sys.stderr)
        print("this is a bug in py-tbparse; please report it (the traceback is shortened so that it cannot hold a token)",
              file=sys.stderr)
    else:
        print(f"error: {msg}", file=sys.stderr)
    return code


def _run_lineage(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="py-tbparse lineage",
        description="List the published data sources (SQL Proxy connections) of a workbook and their fields. Without "
                    "--live this is offline: nothing is sent anywhere and every row says not_queried. With --live "
                    "the Tableau Metadata API is asked, read-only, which database table and column each field comes "
                    "from. The token comes ONLY from the environment variables " + "TABLEAU_PAT_NAME and TABLEAU_PAT_SECRET "
                    "(there is no flag, file or GUI field for it). https only. No redirect is followed. Nothing "
                    "is written to the server and no data values are read. Exit codes: 0 all found or no published "
                    "data source, 1 a data source not found, ambiguous or not visible to this user, 2 usage, 3 crash "
                    "or the network stopped before any answer, 4 workbook unreadable, 5 refused (sign-in, Metadata "
                    "API off, http, 429, output exists), 6 the answer was not the shape expected, 7 the run stopped "
                    "part way (the table says which data sources are missing).",
    )
    ap.add_argument("workbook")
    ap.add_argument("--live", action="store_true", help="ask the server (default: offline, nothing is sent)")
    ap.add_argument("--server", help="with --live: the https:// address of Tableau Server or Tableau Cloud")
    ap.add_argument("--site", help="with --live: the site's content URL (empty for the default site of Tableau Server)")
    ap.add_argument("--timeout", type=float, help="with --live: seconds per request (default 20, at most 120)")
    ap.add_argument("--delay", type=float, help="with --live: seconds between requests (default 0.5)")
    ap.add_argument("--max-datasources", type=int, default=25, help="refuse a workbook with more published data sources (default 25)")
    ap.add_argument("--max-requests", type=int, help="with --live: stop after this many requests (default 100)")
    ap.add_argument("--api-version", help="with --live: the REST API version for sign-in (default 3.21)")
    ap.add_argument("--format", "-f", choices=["table", "csv", "json"], default="table")
    ap.add_argument("--output", "-o", help="write to this new file instead of stdout (an existing file is refused)")
    args = ap.parse_args(argv)
    live_only = {"--server": args.server, "--site": args.site, "--timeout": args.timeout, "--delay": args.delay,
                 "--max-requests": args.max_requests, "--api-version": args.api_version}
    if not args.live:
        used = [k for k, v in live_only.items() if v is not None]
        if used:
            ap.error(f"{used[0]} is only used with --live")
    if args.timeout is not None and not 0 < args.timeout <= 120:
        ap.error("--timeout must be more than 0 and at most 120")
    if args.delay is not None and not 0 <= args.delay <= 60:
        ap.error("--delay must be between 0 and 60")
    if args.max_datasources < 1 or (args.max_requests is not None and args.max_requests < 1):
        ap.error("--max-datasources and --max-requests must be 1 or more")
    if args.live and not args.server:
        ap.error("--live needs --server https://...; nothing was sent")
    if args.live and not re.fullmatch(r"[0-9]+\.[0-9]+", args.api_version or "3.21"):
        ap.error("--api-version must look like 3.21")

    secrets: list[str] = []
    try:
        if args.live:
            from . import live
            creds = live.Credentials.from_environment()
            secrets = creds.values()
            allow_http = os.environ.get(live.ENV_ALLOW_HTTP_LOOPBACK) == "1"
            live.check_server(args.server, allow_http)   # usage and https checks before anything is read or sent
        out = Path(args.output) if args.output else None
        if out is not None and (out.exists() or _output.is_same_file(out, args.workbook)):
            _create_output(out, "", inputs=(args.workbook,))   # raises the usual refusal before any request is made
        parser = _load_workbook(args.workbook)
        from .live import COLUMNS, header_line, offline_rows, published_datasources
        sources = published_datasources(parser)
        if len(sources) > args.max_datasources:
            raise UsageError(f"the workbook has {len(sources)} published data sources, more than --max-datasources "
                             f"{args.max_datasources}; nothing was sent")
        if not sources:
            print(f"{args.workbook}: no published data source (sqlproxy connection); nothing was sent", file=sys.stderr)
        if not args.live:
            header = "# offline: nothing was sent to any server; run with --live to look up the upstream tables"
            _write(_lineage_text(offline_rows(sources), args.format, None, None, header, True), args.output,
                   inputs=(args.workbook,))
            return int(ExitCode.OK)
        if not sources:
            now = live.now_utc()
            _write(_lineage_text(pd.DataFrame(columns=COLUMNS), args.format, None, now,
                                 "# no published data source in the workbook; nothing was sent", True),
                   args.output, inputs=(args.workbook,))
            return int(ExitCode.OK)
        cfg = live.LiveConfig(args.server, args.site or "", args.timeout or 20.0,
                              0.5 if args.delay is None else args.delay, args.max_requests or 100,
                              api_version=args.api_version or live.DEFAULT_API_VERSION)
        client = live.MetadataClient(cfg, creds, allow_http_loopback=allow_http)
        print(f"contacting {client.host} (site {args.site or '(default)'}): {len(sources)} published data source(s); "
              "read-only", file=sys.stderr)
        res = live.lookup(sources, client)
        secrets = client.secrets() + secrets
        text = _lineage_text(res.table, args.format, res.server, res.generated_at, header_line(res.server, res.generated_at),
                             not res.stopped)
        _write(text, args.output, inputs=(args.workbook,))
        counts = res.table["status"].value_counts().to_dict()
        print("lineage: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) + f"; {res.requests} request(s)",
              file=sys.stderr)
        if res.stopped:
            missing = [k for k, v in res.statuses.items() if v == "not_queried"]
            print(f"{res.stopped}; the table is partial, not queried: " + ", ".join(missing), file=sys.stderr)
        return live.exit_code(res)
    except Exception as e:
        return _fail_redacted(e, secrets)


def _run_sanitize(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="py-tbparse sanitize",
        description="Write a copy of a workbook that is safer to share: user names, passwords, server, database and "
                    "schema names, absolute folders, custom SQL, extracts and packaged data, comments, field "
                    "descriptions, user filters, author ids, thumbnails and the repository location are taken out. "
                    "The input is never written and an existing OUT is refused unless --overwrite. The report lists "
                    "what was removed and the leftovers it could not judge (a USERNAME() calculation, a removed "
                    "name that still appears elsewhere, titles and captions it keeps). Read it, and the result, "
                    "before sharing; nothing is opened in Tableau. A second run on OUT removes nothing. "
                    "Categories: " + ", ".join(SANITIZE_CATEGORIES) + ".",
    )
    ap.add_argument("workbook", help="the .twb or .twbx to read")
    ap.add_argument("output", help="the .twb or .twbx to write (same format as the input; .twbx with --fake-data)")
    ap.add_argument("--report", action="store_true", help="print the full report (counts per category and leftovers)")
    ap.add_argument("--placeholders", action="store_true",
                    help="write stand-in values (server.example.com, database, schema, user) instead of blanks")
    ap.add_argument("--keep", action="append", default=[], metavar="CATEGORY",
                    help="leave this category alone (repeatable)")
    ap.add_argument("--fake-data", action="store_true",
                    help="also make a small synthetic CSV per simple datasource from its fields and connect to it "
                         "(optional, experimental; the output is a .twbx)")
    ap.add_argument("--seed", type=int, default=0, help="seed of the synthetic data (default 0)")
    ap.add_argument("--rows", type=int, default=20, help="rows of synthetic data per datasource (default 20)")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing OUT (never the input)")
    args = ap.parse_args(argv)
    report: dict = {}
    try:
        sanitize(args.workbook, args.output, keep=args.keep, placeholders=args.placeholders,
                 fake_data=args.fake_data, seed=args.seed, fake_rows=args.rows, overwrite=args.overwrite,
                 report=report)
    except Exception as e:
        return _fail(e)
    if args.report:
        print(sanitize_report(report))
    else:
        print(f"wrote {report['output']}: {sum(report['removed'].values())} item(s) removed, "
              f"{len(report['leftovers'])} leftover(s) listed (use --report to see them)", file=sys.stderr)
    return int(ExitCode.OK)


def _run_prune(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="py-tbparse prune",
        description="Remove what the audit finds unused, if nothing that stays refers to it: unused calculations "
                    "(A001), unused parameters (A005) and, only with --sheets, worksheets that are on no dashboard "
                    "(A006). A calculation that a set, group, bin, action, filter, dashboard, window entry, extract "
                    "or another calculation still names is kept, and the report says what names it. Every trace of a "
                    "removed field goes with it (column, instances, folder entries, hierarchy entries, colour "
                    "entries, dependency lists). A dry run by default: it prints what would be removed and why. "
                    "--write -o OUT writes a NEW file (the input is never written; an existing OUT is refused "
                    "unless --overwrite). A second run on OUT removes nothing. The audit only sees this workbook: "
                    "another workbook or a published datasource may use a field, and nothing is opened in Tableau, "
                    "so open the result before you rely on it.",
    )
    ap.add_argument("workbook", help="the .twb or .twbx to read")
    ap.add_argument("--write", action="store_true", help="write the pruned copy to -o OUT (otherwise a dry run)")
    ap.add_argument("--output", "-o", help="the .twb or .twbx to write, same format as the input (needs --write)")
    ap.add_argument("--sheets", action="store_true",
                    help="also remove worksheets that are on no dashboard, story or tooltip (A006; off by default)")
    ap.add_argument("--datasources", action="store_true",
                    help="also remove datasources nothing names any more (off by default; the Parameters "
                         "datasource only when it is empty and unnamed; the last datasource is never removed)")
    ap.add_argument("--no-calculations", action="store_true", help="leave calculations alone")
    ap.add_argument("--no-parameters", action="store_true", help="leave parameters alone")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing OUT (never the input)")
    ap.add_argument("--format", "-f", choices=["table", "json"], default="table", help="the report as text or JSON")
    args = ap.parse_args(argv)
    if args.write and not args.output:
        ap.error("--write needs -o OUT")
    if args.output and not args.write:
        ap.error("-o OUT is only used with --write (without it prune is a dry run)")
    if args.overwrite and not args.write:
        ap.error("--overwrite is only used with --write")
    try:
        report = prune(args.workbook, args.output if args.write else None, sheets=args.sheets,
                       calculations=not args.no_calculations, parameters=not args.no_parameters,
                       overwrite=args.overwrite, datasources=args.datasources)
    except Exception as e:
        return _fail(e)
    if args.format == "json":
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(prune_report(report))
    return int(ExitCode.OK)


def _run_sheet(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="py-tbparse sheet",
        description="Worksheet operations. `sheet copy SRC --sheets A,B --to TARGET` copies worksheets into a copy "
                    "of TARGET. Same-name slice: the target needs a datasource with the same connection AND the "
                    "same internal name. Calculations and parameters the sheets need are added; action filters "
                    "(and tooltip sheets that are not copied) are dropped and reported. A dry run by default. "
                    "Nothing is opened in Tableau.",
    )
    sub = ap.add_subparsers(dest="action", required=True)
    cp = sub.add_parser(
        "copy", help="copy worksheets from SRC into TARGET (a new file with --write)",
        description="Exit codes: 0 done, 2 usage, 3 crash, 4 unreadable file or name not found, 5 refused (a clash under --on-clash fail, "
                    "--strict refusal, nothing copyable, output exists), 7 some sheet was refused (the others are written).")
    cp.add_argument("source", metavar="SRC", help="the .twb or .twbx to copy from")
    cp.add_argument("--sheets", action="append", default=[], metavar="A,B", help="comma-separated worksheet names")
    cp.add_argument("--sheet", action="append", default=[], metavar="NAME",
                    help="one worksheet name (repeatable; use it for names that contain a comma)")
    cp.add_argument("--to", required=True, metavar="TARGET", help="the .twb or .twbx to copy into")
    cp.add_argument("--on-clash", choices=CLASH_POLICIES, default="fail",
                    help="a calculation, parameter or sheet name already in use: fail (default), rename or skip")
    cp.add_argument("--strict", action="store_true", help="refuse instead of dropping action filters")
    cp.add_argument("--write", action="store_true", help="write the result to -o OUT (otherwise a dry run)")
    cp.add_argument("--output", "-o", help="output file (default: <TARGET>_sheetcopy.<ext>; needs --write)")
    cp.add_argument("--overwrite", action="store_true", help="replace an existing output (never an input)")
    cp.add_argument("--format", "-f", choices=("text", "json"), default="text")
    args = ap.parse_args(argv)
    if args.output and not args.write:
        ap.error("-o OUT is only used with --write (without it sheet copy is a dry run)")
    sheets = [x.strip() for v in args.sheets for x in v.split(",") if x.strip()] + args.sheet
    try:
        if args.write:
            out, report = copy_sheets(args.source, args.to, sheets, args.output, args.on_clash, args.strict,
                                      args.overwrite)
        else:
            out, report = None, plan_sheet_copy(args.source, args.to, sheets, args.on_clash, args.strict)
    except RefusedError as e:
        if args.write:
            return _fail(e)
        print(f"error: {e}", file=sys.stderr)   # a dry run that finds what --write would refuse
        return int(ExitCode.FINDING)
    except Exception as e:
        return _fail(e)
    print(json.dumps(report, indent=2, ensure_ascii=False, default=str) if args.format == "json"
          else sheetcopy_report(report))
    if out:
        print(f"wrote {out}", file=sys.stderr)
    elif report["copied"]:
        print("plan only, nothing written; add --write to make the workbook", file=sys.stderr)
    if not report["copied"] and not report["skipped"]:
        print("error: no sheet can be copied", file=sys.stderr)
        return int(ExitCode.REFUSED) if out else int(ExitCode.FINDING)
    if report["refused"]:
        return int(ExitCode.PARTIAL) if out else int(ExitCode.FINDING)   # a dry run reports it as a finding
    return int(ExitCode.OK)


def _run_dashboard(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="py-tbparse dashboard",
        description="Dashboard operations. `dashboard copy SRC --dashboards A,B --to TARGET` copies dashboards, "
                    "with every sheet on them, into a copy of TARGET. Same rules as `sheet copy` (same connection "
                    "AND same internal name; calculations and parameters are added). The dashboard's own "
                    "datasources and filter/parameter/legend dependencies come along, and so do the actions whose "
                    "source and targets are all copied; other actions are dropped and reported. A new dashboard "
                    "window with fresh uuids. A dry run by default. Nothing is opened in Tableau.",
    )
    sub = ap.add_subparsers(dest="action", required=True)
    cp = sub.add_parser(
        "copy", help="copy dashboards from SRC into TARGET (a new file with --write)",
        description="Exit codes: 0 done, 2 usage, 3 crash, 4 unreadable file or name not found, 5 refused (a clash under --on-clash fail, "
                    "--strict refusal, nothing copyable, output exists), 7 some dashboard was refused (the others are written).")
    cp.add_argument("source", metavar="SRC", help="the .twb or .twbx to copy from")
    cp.add_argument("--dashboards", action="append", default=[], metavar="A,B", help="comma-separated dashboard names")
    cp.add_argument("--dashboard", action="append", default=[], metavar="NAME",
                    help="one dashboard name (repeatable; use it for names that contain a comma)")
    cp.add_argument("--to", required=True, metavar="TARGET", help="the .twb or .twbx to copy into")
    cp.add_argument("--on-clash", choices=CLASH_POLICIES, default="fail",
                    help="a calculation, parameter, sheet or dashboard name already in use: fail (default), "
                         "rename or skip")
    cp.add_argument("--strict", action="store_true",
                    help="refuse instead of dropping actions, action filters and tooltip sheets")
    cp.add_argument("--write", action="store_true", help="write the result to -o OUT (otherwise a dry run)")
    cp.add_argument("--output", "-o", help="output file (default: <TARGET>_dashcopy.<ext>; needs --write)")
    cp.add_argument("--overwrite", action="store_true", help="replace an existing output (never an input)")
    cp.add_argument("--format", "-f", choices=("text", "json"), default="text")
    args = ap.parse_args(argv)
    if args.output and not args.write:
        ap.error("-o OUT is only used with --write (without it dashboard copy is a dry run)")
    names = [x.strip() for v in args.dashboards for x in v.split(",") if x.strip()] + args.dashboard
    try:
        if args.write:
            out, report = copy_dashboards(args.source, args.to, names, args.output, args.on_clash, args.strict,
                                          args.overwrite)
        else:
            out, report = None, plan_dashboard_copy(args.source, args.to, names, args.on_clash, args.strict)
    except RefusedError as e:
        if args.write:
            return _fail(e)
        print(f"error: {e}", file=sys.stderr)   # a dry run that finds what --write would refuse
        return int(ExitCode.FINDING)
    except Exception as e:
        return _fail(e)
    print(json.dumps(report, indent=2, ensure_ascii=False, default=str) if args.format == "json"
          else dashcopy_report(report))
    if out:
        print(f"wrote {out}", file=sys.stderr)
    elif report["copied"]:
        print("plan only, nothing written; add --write to make the workbook", file=sys.stderr)
    if not report["copied"] and not report["skipped"]:
        print("error: no dashboard can be copied", file=sys.stderr)
        return int(ExitCode.REFUSED) if out else int(ExitCode.FINDING)
    if report["refused"]:
        return int(ExitCode.PARTIAL) if out else int(ExitCode.FINDING)   # a dry run reports it as a finding
    return int(ExitCode.OK)


def _run_slice(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="py-tbparse slice",
        description="Keep the selected dashboards of a workbook and drop the rest: the other dashboards, the "
                    "worksheets no kept dashboard (or tooltip, or story) uses, their windows, and then, by prune, the "
                    "calculations, parameters and datasources only they used. Actions that depend on something not "
                    "kept are dropped and reported (--strict refuses instead). An unknown dashboard name fails and "
                    "lists the valid names. A dry run by default; --write -o OUT writes a NEW file (the input is "
                    "never written). Nothing is opened in Tableau, so open the result before you rely on it.",
    )
    ap.add_argument("workbook", help="the .twb or .twbx to read")
    ap.add_argument("--dashboards", "-d", action="append", required=True, metavar="A,B",
                    help="dashboards to keep, comma-separated (may be repeated)")
    ap.add_argument("--write", action="store_true", help="write the sliced copy to -o OUT (otherwise a dry run)")
    ap.add_argument("--output", "-o", help="the .twb or .twbx to write, same format as the input (needs --write)")
    ap.add_argument("--strict", action="store_true",
                    help="refuse instead of dropping actions (and their filters) that depend on removed sheets")
    ap.add_argument("--no-prune", action="store_true",
                    help="do not prune calculations, parameters and datasources left unused after the slice")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing OUT (never the input)")
    ap.add_argument("--format", "-f", choices=["table", "json"], default="table", help="the report as text or JSON")
    args = ap.parse_args(argv)
    if args.write and not args.output:
        ap.error("--write needs -o OUT")
    if args.output and not args.write:
        ap.error("-o OUT is only used with --write (without it slice is a dry run)")
    if args.overwrite and not args.write:
        ap.error("--overwrite is only used with --write")
    try:
        report = slice_workbook(args.workbook, args.dashboards, args.output if args.write else None,
                                strict=args.strict, prune=not args.no_prune, overwrite=args.overwrite)
    except Exception as e:
        return _fail(e)
    if args.format == "json":
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(slice_report(report))
    if report["dry_run"] and report["integrity_new"]:
        # --write would refuse this result with exit 6, so the dry run predicts it
        print("error: the result has new integrity problems; --write would refuse it and write nothing",
              file=sys.stderr)
        return int(ExitCode.INTEGRITY)
    return int(ExitCode.OK)


def _run_docs(argv: list[str], prog: str = "py-tbparse docs") -> int:
    ap = argparse.ArgumentParser(
        prog=prog,
        description="Write a Markdown data dictionary of a workbook: overview, datasources with their connections "
                    "(no user names or passwords, files by name only), fields with formulas and what uses them, "
                    "parameters, worksheets and dashboards. The same workbook always gives the same text. "
                    "Formulas and captions are printed as the workbook has them. Nothing is opened in Tableau.",
    )
    ap.add_argument("workbook")
    ap.add_argument("--output", "-o", help="write the page to this file instead of printing it")
    ap.add_argument("--graph", action="store_true", help="add the relationship graph as a DOT block")
    args = ap.parse_args(argv)
    page = workbook_markdown(_load_workbook(args.workbook), graph=args.graph)
    if args.output and Path(args.output).resolve() == Path(args.workbook).resolve():
        raise OutputRefusedError("--output is the workbook itself; refusing to overwrite it")
    if args.output:
        _write(page, args.output, inputs=(args.workbook,))
        print(f"wrote {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(page)
    return int(ExitCode.OK)


def _run_diff_xml(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="py-tbparse diff-xml",
        description="Unified diff of two workbooks' XML after normalising attribute order, quotes, empty-element "
                    "style and indentation, so only real changes show. Takes .twb or .twbx (the workbook member "
                    "is compared, other archive members are not). Exit code 0: no differences, 1: differences, "
                    "2: usage, 3: crash, 4: a file cannot be read, 5: --output is one of the inputs. Nothing is written or opened in Tableau.",
    )
    ap.add_argument("workbook_a", help="the 'before' .twb/.twbx file")
    ap.add_argument("workbook_b", help="the 'after' .twb/.twbx file")
    ap.add_argument("--context", "-U", type=int, default=3, metavar="N", help="lines of context (default 3)")
    ap.add_argument("--output", "-o", help="write the diff to this file instead of printing it")
    args = ap.parse_args(argv)
    if args.context < 0:
        ap.error("--context must be 0 or more")
    text = normalised_diff(args.workbook_a, args.workbook_b, context=args.context)
    if args.output:
        if any(Path(args.output).resolve() == Path(w).resolve() for w in (args.workbook_a, args.workbook_b)):
            raise OutputRefusedError("--output is one of the workbooks; refusing to overwrite it")
        _write(text, args.output, inputs=(args.workbook_a, args.workbook_b))
    else:
        sys.stdout.write(text)
    return int(ExitCode.FINDING) if text else int(ExitCode.OK)


# subcommand name -> (runner, extra keyword arguments); the one place that lists the subcommands
_SUBCOMMANDS = {
    "diff": (_run_diff, {}),
    "diff-xml": (_run_diff_xml, {}),
    "batch": (_run_batch, {}),
    "rename": (_run_rename, {}),
    "template": (_run_template, {}),
    "library": (_run_library, {}),
    "audit": (_run_audit, {}),
    "sanitize": (_run_sanitize, {}),
    "lineage": (_run_lineage, {}),
    "prune": (_run_prune, {}),
    "sheet": (_run_sheet, {}),
    "dashboard": (_run_dashboard, {}),
    "slice": (_run_slice, {}),
    "docs": (_run_docs, {}),
    "dictionary": (_run_docs, {"prog": "py-tbparse dictionary"}),
    "style": (_run_style, {}),
    "scaffold": (_run_scaffold, {}),
}


def _to_devnull(stream) -> None:
    """Point the file descriptor behind ``stream`` (1 for stdout, 2 for stderr) at the null device, so the flush
    Python does at shutdown cannot fail again."""
    try:
        fd = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(fd, stream.fileno())
        finally:
            os.close(fd)
    except (OSError, ValueError, AttributeError):
        pass   # no file descriptor (captured by a test runner, replaced by a host program)


def _stdout_to_devnull() -> None:
    _to_devnull(sys.stdout)


def _is_closed_pipe(e: BaseException) -> bool:
    """A reader that went away (``| head``). ``BrokenPipeError`` is EPIPE; Windows reports a closed pipe as
    ``OSError(EINVAL)`` when stdout is flushed, so that counts too (not testable on Linux)."""
    if isinstance(e, BrokenPipeError):
        return True
    return isinstance(e, OSError) and (e.errno == errno.EPIPE or (sys.platform == "win32" and e.errno == errno.EINVAL))


def _fail(e: BaseException) -> int:
    """Print the error the way the CLI does and return its exit code (``errors.exit_code_for``).

    A closed pipe (``| head``) is not an error: nothing is printed and stdout is pointed at the null device, so
    Python does not complain when it flushes at shutdown. An unexpected error (code 3) prints ``internal error:``,
    the traceback and a request to report it; a full disk or similar (also code 3) is the machine's fault, so it
    gets one ``error:`` line and no request to report a bug.
    """
    code = exit_code_for(e)
    if code == 0:
        _stdout_to_devnull()
    elif code == INTERRUPTED:
        print(file=sys.stderr)
    elif code == 3 and isinstance(e, OSError) and e.errno in _ENVIRONMENT_ERRNOS:
        print(f"error: {e.strerror or e}" + (f": {e.filename}" if e.filename is not None else ""), file=sys.stderr)
    elif code == 3:
        print(f"internal error: {type(e).__name__}: {e}", file=sys.stderr)
        print("".join(traceback.format_exception(type(e), e, e.__traceback__)), end="", file=sys.stderr)
        print("this is a bug in py-tbparse; please report it with the command you ran", file=sys.stderr)
    elif isinstance(e, OSError) and e.strerror and e.filename is not None:
        print(f"error: {e.strerror}: {e.filename}", file=sys.stderr)   # no "[Errno 2]" noise
    else:
        print(f"error: {e}", file=sys.stderr)
    return code


def _flush_stdout() -> None:
    """Flush stdout inside ``main``'s try. Otherwise a closed pipe or a full disk is found only when Python flushes
    at shutdown, where it prints "Exception ignored" and exits 120. After a failed flush stdout goes to the null
    device so the shutdown flush has nothing left to fail on."""
    if sys.stdout is None:
        return
    try:
        sys.stdout.flush()
    except OSError as e:
        _stdout_to_devnull()
        if not _is_closed_pipe(e):
            raise


class _PipeSafeStream:
    """Stands in for ``sys.stdout`` (and ``sys.stderr``) while a command runs. When the reader goes away
    (``| head``, or ``2>&1 | head`` where both share the pipe) the first failed write or flush points the stream's
    file descriptor at the null device and every later write is dropped, so the command keeps running to its real
    result and ``main`` returns that exit code (findings 1, refusal 5, crash 3, ...) instead of 0. Anything else
    (a full disk, say) is raised as before."""

    def __init__(self, stream) -> None:
        self._stream = stream
        self._closed = False

    def _lost(self, e: OSError) -> None:
        if not _is_closed_pipe(e):
            raise e
        self._closed = True
        _to_devnull(self._stream)

    def write(self, text):
        if self._closed:
            return len(text)
        try:
            return self._stream.write(text)
        except OSError as e:
            self._lost(e)
            return len(text)

    def flush(self) -> None:
        if self._closed:
            return
        try:
            self._stream.flush()
        except OSError as e:
            self._lost(e)

    def __getattr__(self, name):
        return getattr(self._stream, name)


def _settle(stream) -> None:
    """Flush a real stream while ``main`` can still handle a failure. Bytes left in its buffer would otherwise be
    flushed at interpreter shutdown, and a closed (shared) pipe turns that into exit code 120. On any failure
    the descriptor goes to the null device; there is nothing useful left to say about it."""
    if stream is None:   # the process started with that descriptor closed (`2>&-`)
        return
    try:
        stream.flush()
    except (OSError, ValueError):
        _to_devnull(stream)


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return its exit code. Every exception that escapes a command is mapped here
    with ``errors.exit_code_for``; ``SystemExit`` (argparse usage errors, ``--help``) passes through.

    A closed output pipe never changes the result: output is discarded from then on and the command's own exit
    code is returned (see ``_PipeSafeStream``), for stdout and for stderr alike. ``BrokenPipeError`` that still
    escapes (not from stdout or stderr) is 0."""
    real, real_err = sys.stdout, sys.stderr   # None when that descriptor was closed at start
    # A descriptor that was closed at start (`2>&-`) leaves sys.stdout/sys.stderr as None; Python 3.9's argparse
    # writes to sys.stderr without checking. A null-device stream keeps every writer working on every Python.
    nulls = []
    if real is None:
        real = open(os.devnull, "w", encoding="utf-8")
        nulls.append(real)
    if real_err is None:
        real_err = open(os.devnull, "w", encoding="utf-8")
        nulls.append(real_err)
    orig_out, orig_err = sys.stdout, sys.stderr
    sys.stdout = _PipeSafeStream(real)
    sys.stderr = _PipeSafeStream(real_err)
    try:
        code = _main(argv)
        _flush_stdout()
        return code
    except (Exception, KeyboardInterrupt) as e:
        if _is_closed_pipe(e):
            _stdout_to_devnull()
            return int(ExitCode.OK)
        return _fail(e)
    finally:
        sys.stdout, sys.stderr = orig_out, orig_err
        _settle(orig_err)
        _settle(orig_out)
        for n in nulls:
            n.close()


def _main(argv: list[str] | None) -> int:
    raw_argv = sys.argv[1:] if argv is None else list(argv)
    for name, (run, extra) in _SUBCOMMANDS.items():
        if _is_reserved_subcommand(raw_argv, name):
            return run(raw_argv[1:], **extra)

    ap = build_arg_parser()
    args = ap.parse_args(argv)
    if args.format in CI_FORMATS and args.table != "validate":
        ap.error(f"--format {args.format} is for 'validate' (and `audit` / `template check`), not for {args.table!r}")

    if args.table == "tables":
        for name in TABLE_NAMES:
            print(name)
        return int(ExitCode.OK)

    parser = _load_workbook(args.workbook)

    if args.table == "graph":
        dot = parser.get_relationship_graph_dot(include_inferred=args.include_inferred)
        _write(dot, args.output, inputs=(args.workbook,))
        return int(ExitCode.OK)

    if args.table == "validate":
        result = parser.validate()
        if args.format in CI_FORMATS:
            # the exit code stays the one of the plain formats: 0, or 6 when a relationship is broken
            _write(format_findings(validation_findings(result, args.workbook), args.format, path=args.workbook),
                   args.output, inputs=(args.workbook,))
        elif args.format == "json":
            payload = {
                "ok": result["ok"],
                "issues": {
                    name: df.to_dict(orient="records")
                    for name, df in result["issues"].items()
                },
            }
            _write(json.dumps(payload, indent=2, default=str), args.output, inputs=(args.workbook,))
        else:
            lines = [f"ok: {result['ok']}"]
            for name, df in result["issues"].items():
                lines.append(f"\n{name}:")
                lines.append(df.to_string(index=False))
            _write("\n".join(lines), args.output, inputs=(args.workbook,))
        return int(ExitCode.OK) if result["ok"] else int(ExitCode.INTEGRITY)

    getter = TABLE_SPECS[args.table]
    df = getter(
        parser,
        dashboard=args.dashboard,
        include_parameters=args.include_parameters,
    )
    _write(_df_text(df, args.format), args.output, inputs=(args.workbook,))
    return int(ExitCode.OK)


if __name__ == "__main__":
    raise SystemExit(main())
