"""`template check`: the template rules (T001...) on top of the findings engine, and its CLI."""

import io
import json
import shutil
import zipfile
from pathlib import Path

import pandas as pd
import pytest
from lxml import etree

from py_tbparse import findings
from py_tbparse.cli import main
from py_tbparse.findings import FINDING_COLUMNS
from py_tbparse.template_check import RESERVED, check_template, template_rule_ids, _suspicious_literals
from py_tbparse.templates import MANIFEST_NAME, load_template, make_template

FIXTURES = Path(__file__).parent / "fixtures"
PUBLIC = FIXTURES / "public"


def _rewrite(path, manifest_fn=None, workbook_fn=None):
    """Rewrite a template's zip with an edited manifest and/or workbook (a hand-edited template)."""
    with zipfile.ZipFile(path) as z:
        members = [(i, z.read(i.filename)) for i in z.infolist()]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in members:
            if info.filename == MANIFEST_NAME and manifest_fn:
                m = json.loads(data)
                manifest_fn(m)
                data = json.dumps(m).encode("utf-8")
            elif info.filename.endswith(".twb") and workbook_fn:
                doc = etree.fromstring(data)
                workbook_fn(doc)
                data = etree.tostring(doc, xml_declaration=True, encoding="utf-8")
            z.writestr(info, data)
    Path(path).write_bytes(out.getvalue())
    return str(path)


def _template(tmp_path, fixture="filtering.twb", **kw):
    src = tmp_path / fixture
    shutil.copy(PUBLIC / fixture, src)
    return make_template(str(src), **kw)


@pytest.fixture
def clean(tmp_path):
    """A template none of the rules complains about."""
    path = _template(tmp_path, "Cache.twbx", name="Quota", description="Sales quota model")

    def tidy(m):
        for ds in m["datasources"]:
            ds["connections"] = []
        for ds in m["datasources"]:
            for f in ds["fields"]:
                if not f["required"]:
                    f["used_by"] = ["Some sheet"]     # so T006 has nothing to say either
    return _rewrite(path, tidy)


def ids(df, rule=None):
    rows = df if rule is None else df[df["rule"] == rule]
    return list(rows["object"])


def test_the_template_rules_have_stable_ids():
    assert template_rule_ids() == ["T001", "T002", "T003", "T004", "T005", "T006", "T007", "T008", "T009", "T010", "T011"]
    assert "T009" not in RESERVED     # built now (issue #36); the number was reserved so it is never reused


def test_a_clean_template_has_no_findings(clean):
    df = check_template(clean)
    assert df.empty, df.to_string()
    assert list(df.columns) == FINDING_COLUMNS


def test_check_accepts_a_loaded_template(clean):
    assert check_template(load_template(clean)).empty


def test_reserved_id_is_explained(clean, monkeypatch):
    monkeypatch.setitem(RESERVED, "T950", "a future rule")
    for kw in ({"only": ["T950"]}, {"skip": "t950"}):
        with pytest.raises(ValueError, match="T950.*future rule"):
            check_template(clean, **kw)


# --- T001 -------------------------------------------------------------------

def test_t001_hard_coded_connection(tmp_path):
    df = check_template(_template(tmp_path), only=["T001"])
    assert len(df) == 1 and df.iloc[0]["severity"] == "warning"
    assert "b5dpm3ihhu.database.windows.net" in df.iloc[0]["detail"]
    assert "server" in df.iloc[0]["detail"] and "dbname" in df.iloc[0]["detail"]


def test_t001_absolute_path_and_passing_case(clean, tmp_path):
    def local(m):
        m["datasources"][0]["connections"] = [{"class": "textscan", "directory": "/home/ann/data",
                                               "filename": "C:\\Users\\ann\\sales.csv"}]
    bad = _rewrite(shutil.copy(clean, tmp_path / "bad.twbx"), local)
    df = check_template(bad, only=["T001"])
    assert "directory" in df.iloc[0]["detail"] and "filename" in df.iloc[0]["detail"]
    assert check_template(clean, only=["T001"]).empty


def test_t001_relative_packaged_path_is_quiet(tmp_path):
    # Cache.twbx made without --keep-data keeps `dbname=Data/en_US-US/Sales Target.tde`: the normal packaged form
    path = _template(tmp_path, "Cache.twbx")
    assert check_template(path, only=["T001"]).empty


def test_t001_absolute_path_inside_a_file_connection_still_warns(clean, tmp_path):
    def local(m):
        m["datasources"][0]["connections"] = [{"class": "hyper", "dbname": "C:\\Users\\ann\\Extracts\\Sales.hyper"}]
    df = check_template(_rewrite(shutil.copy(clean, tmp_path / "abs.twbx"), local), only=["T001"])
    assert len(df) == 1 and "Sales.hyper" in df.iloc[0]["detail"] and "ann" not in df.iloc[0]["detail"]


def test_t001_reads_the_workbook_not_only_the_manifest(tmp_path):
    path = _template(tmp_path)                         # sqlserver, from filtering.twb
    def emptied(m):
        for ds in m["datasources"]:
            ds["connections"] = []
    df = check_template(_rewrite(path, emptied), only=["T001"])
    assert len(df) == 1 and "b5dpm3ihhu.database.windows.net" in df.iloc[0]["detail"]


def test_t001_detail_hides_credentials_and_folders(clean, tmp_path):
    def local(m):
        m["datasources"][0]["connections"] = [{"class": "textscan", "directory": "/home/ann/data", "filename": "/home/ann/data/s.csv",
                                               "server": "https://u:pw@host.example/", "username": "ann", "password": "pw"}]
    out = check_template(_rewrite(shutil.copy(clean, tmp_path / "creds.twbx"), local), only=["T001"]).iloc[0]["detail"]
    assert "ann" not in out and "pw" not in out and "/home" not in out
    assert "s.csv" in out and "directory" in out


# --- T002 -------------------------------------------------------------------

def test_t002_version_1_manifest_cannot_be_updated():
    df = check_template(str(FIXTURES / "templates" / "filtering.v1.template.twbx"), only=["T002"])
    assert len(df) == 1 and df.iloc[0]["severity"] == "info"
    assert "template update" in df.iloc[0]["detail"]


def test_t002_missing_id(clean, tmp_path):
    bad = _rewrite(shutil.copy(clean, tmp_path / "noid.twbx"), lambda m: m.pop("id"))
    assert len(check_template(bad, only=["T002"])) == 1
    assert check_template(clean, only=["T002"]).empty


# --- T003 -------------------------------------------------------------------

def test_t003_parameter_value_problems(clean, tmp_path):
    def break_params(m):
        by_name = {p["name"]: p for p in m["parameters"]}
        by_name["[Base Salary]"]["value"] = None
        by_name["[Parameter 3]"]["value"] = '"Atlantis"'
    bad = _rewrite(shutil.copy(clean, tmp_path / "params.twbx"), break_params)
    df = check_template(bad, only=["T003"])
    assert set(df["severity"]) == {"error"}
    assert ids(df) == ["Base Salary", "State"]
    assert "no value" in df.iloc[0]["detail"] and "Atlantis" in df.iloc[1]["detail"]
    assert check_template(clean, only=["T003"]).empty


# --- T004 -------------------------------------------------------------------

def test_t004_datasource_with_several_tables(tmp_path):
    src = tmp_path / "wenjie.twb"
    shutil.copy(FIXTURES / "test_for_wenjie.twb", src)
    df = check_template(make_template(str(src)), only=["T004"])
    assert len(df) == 1 and df.iloc[0]["severity"] == "info" and "2 tables" in df.iloc[0]["detail"]
    assert check_template(_template(tmp_path), only=["T004"]).empty


# --- T005 -------------------------------------------------------------------

def test_t005_packaged_data_is_flagged_with_its_size(tmp_path):
    kept = _template(tmp_path, "Cache.twbx", keep_data=True)
    df = check_template(kept, only=["T005"])
    assert len(df) >= 1 and set(df["severity"]) == {"warning"}
    assert any("Sales Target.tde" in o for o in df["object"])
    assert any(unit in df.iloc[0]["detail"] for unit in ("bytes", "KB", "MB"))
    assert MANIFEST_NAME not in " ".join(df["object"])             # the manifest is not "data"


def test_t005_a_template_without_data_passes(tmp_path):
    assert check_template(_template(tmp_path, "Cache.twbx"), only=["T005"]).empty


def test_t005_extract_left_in_the_workbook(clean, tmp_path):
    def add_extract(doc):
        ds = doc.xpath("/workbook/datasources/datasource[@name!='Parameters']")[0]
        etree.SubElement(ds, "extract", enabled="true")
    bad = _rewrite(shutil.copy(clean, tmp_path / "extract.twbx"), workbook_fn=add_extract)
    df = check_template(bad, only=["T005"])
    assert len(df) == 1 and "extract" in df.iloc[0]["detail"]


# --- T006 -------------------------------------------------------------------

def test_t006_required_field_nothing_uses(tmp_path):
    path = _template(tmp_path)

    def hand_edit(m):                      # marks a field required that nothing in the workbook uses
        f = next(f for f in m["datasources"][0]["fields"] if not f["required"] and not f["used_by"])
        f["required"] = True
        hand_edit.name = f["name"]
    bad = _rewrite(path, hand_edit)
    df = check_template(bad, only=["T006"])
    row = df[df["detail"].str.contains("required")]
    assert len(row) == 1 and row.iloc[0]["severity"] == "info"
    assert hand_edit.name.strip("[]") in row.iloc[0]["object"]


def test_t006_optional_fields_used_by_nothing_are_one_row_per_datasource(tmp_path):
    df = check_template(_template(tmp_path), only=["T006"])
    assert len(df) == 1                                # filtering has 39 fields, a few required
    assert "optional" in df.iloc[0]["detail"] and "drop" in df.iloc[0]["fix"]


# --- T007 -------------------------------------------------------------------

def test_t007_dangling_reference(clean, tmp_path):
    def dangle(doc):
        w = doc.xpath("/workbook/windows/window[@name]")[0]
        w.set("name", "No such sheet")
    bad = _rewrite(shutil.copy(clean, tmp_path / "dangling.twbx"), workbook_fn=dangle)
    df = check_template(bad, only=["T007"])
    assert len(df) == 1 and df.iloc[0]["severity"] == "error" and "window-name" in df.iloc[0]["detail"]
    assert "No such sheet" in df.iloc[0]["object"]
    assert check_template(clean, only=["T007"]).empty


def test_t007_rows_keep_their_datasource(clean, tmp_path):
    def two_datasources_same_calc(doc):
        for ds in doc.xpath("/workbook/datasources/datasource[@name!='Parameters']")[:1]:
            col = etree.SubElement(ds, "column", name="[Broken]", datatype="real", role="measure", type="quantitative")
            etree.SubElement(col, "calculation", {"class": "tableau", "formula": "SUM([No Such Field])"})
    bad = _rewrite(shutil.copy(clean, tmp_path / "calc.twbx"), workbook_fn=two_datasources_same_calc)
    df = check_template(bad, only=["T007"])
    rows = df[df["detail"].str.startswith("calc-reference")]
    assert len(rows) >= 1 and all(":" in o for o in rows["object"])         # "<datasource>: <calculation>"


def test_the_help_says_t007_has_errors_and_warnings():
    from py_tbparse.template_check import rules_help
    line = next(l for l in rules_help().splitlines() if l.strip().startswith("T007"))
    assert "warn" in line


# --- T008 -------------------------------------------------------------------

@pytest.mark.parametrize("formula,expected", [
    ('IF [x] = "East" THEN "A" END', []),
    ('"https://intranet.example.com/report"', ["https://intranet.example.com/report"]),
    ("'http://x.example'", ["http://x.example"]),
    (r'"\\fileserver\share\data.csv"', [r"\\fileserver\share\data.csv"]),
    (r'"C:\data\sales.csv"', [r"C:\data\sales.csv"]),
    ('"ann@example.com"', ["ann@example.com"]),
    ('"' + "a long literal " * 4 + '"', ["a long literal " * 4]),
    ('"say ""hi"" to http://x.example"', ['say "hi" to http://x.example']),
    ("SUM([Sales])", []),
])
def test_t008_literal_heuristic(formula, expected):
    assert _suspicious_literals(formula) == expected


def test_t008_in_a_template(clean, tmp_path):
    def plant(doc):
        ds = doc.xpath("/workbook/datasources/datasource[@name!='Parameters']")[0]
        col = etree.SubElement(ds, "column", name="[Customer URL]", datatype="string", role="dimension", type="nominal")
        etree.SubElement(col, "calculation", {"class": "tableau", "formula": '"https://customer.example.com/x"'})
    bad = _rewrite(shutil.copy(clean, tmp_path / "lit.twbx"), workbook_fn=plant)
    df = check_template(bad, only=["T008"])
    assert len(df) == 1 and "heuristic" in df.iloc[0]["detail"] and df.iloc[0]["severity"] == "info"
    assert check_template(clean, only=["T008"]).empty


def _planted(clean, tmp_path, formula, name="lit.twbx"):
    def plant(doc):
        ds = doc.xpath("/workbook/datasources/datasource[@name!='Parameters']")[0]
        col = etree.SubElement(ds, "column", name="[Planted]", datatype="string", role="dimension", type="nominal")
        etree.SubElement(col, "calculation", {"class": "tableau", "formula": formula})
    return _rewrite(shutil.copy(clean, tmp_path / name), workbook_fn=plant)


@pytest.mark.parametrize("formula,secrets", [
    ('"https://api.example.com/v1?apikey=AKIAIOSFODNN7EXAMPLE&secret=xyz123"', ["AKIAIOSFODNN7EXAMPLE", "xyz123", "api.example.com"]),
    ('"https://admin:hunter2@intranet.example.com/x"', ["hunter2", "admin", "intranet.example.com"]),
    ('"ann.secret@example.com"', ["ann.secret"]),
    (r'"C:\Users\alice\payroll.csv"', ["alice", "payroll"]),
])
def test_t008_never_echoes_the_literal(clean, tmp_path, capsys, formula, secrets):
    bad = _planted(clean, tmp_path, formula)
    df = check_template(bad, only=["T008"])
    assert len(df) == 1 and "***" in df.iloc[0]["detail"] and "Planted" in df.iloc[0]["object"]   # the location stays
    for fmt in ("table", "csv", "json"):
        assert main(["template", "check", bad, "--only", "T008", "--format", fmt]) == 0
        out = capsys.readouterr()
        for secret in secrets:
            assert secret not in out.out and secret not in out.err, (fmt, secret)


def test_t008_apostrophe_in_a_field_name_is_not_a_literal():
    assert _suspicious_literals("[Customer's Name] + [Other's] + \"x\"") == []
    assert _suspicious_literals("[a]]b's] + \"https://x.example\"") == ["https://x.example"]
    # a bracket holding a quote and a URL-looking name is still a field name, not a literal
    assert _suspicious_literals("[Don't http://x.example's] + [y]") == []


@pytest.mark.parametrize("formula,expected", [
    ('/* "https://x.example/a" */ 1', []),
    ('1 /* multi\nline "ann@example.com" */ + 2', []),
    ('1 // "https://x.example/a"\n+ 2', []),
    ('"v@1.2"', []),
    ('"user@host.co"', ["user@host.co"]),
])
def test_t008_comments_and_email(formula, expected):
    assert _suspicious_literals(formula) == expected


@pytest.mark.parametrize("lit", ["www.example.com/a", "file:///srv/data.csv", "s3://bucket/key", "jdbc:mysql://h/db",
                                 "mailto:ann@example.com", "sftp://h/x"])
def test_t008_scheme_list(lit):
    assert _suspicious_literals(f'"{lit}"') == [lit]


def test_t008_ignores_parameter_defaults(clean):
    # a parameter's value is stored as a literal formula; that is not a hard-coded customer
    assert check_template(clean, only=["T008"]).empty


# --- T009 -------------------------------------------------------------------

def _token_template(tmp_path, title="Sales for {{customer}}", formula=None, **kw):
    src = tmp_path / "tok.twb"

    def edit(root):
        root.xpath("//worksheet/layout-options/title//run")[0].text = title
        if formula:
            root.xpath("//column[@caption='SHOW']/calculation")[0].set("formula", formula)
    doc = etree.parse(str(PUBLIC / "filtering.twb"))
    edit(doc.getroot())
    src.write_bytes(etree.tostring(doc, xml_declaration=True, encoding="utf-8"))
    return make_template(str(src), **kw)


def test_t009_token_without_a_default(tmp_path):
    df = check_template(_token_template(tmp_path), only=["T009"])
    assert len(df) == 1 and df.iloc[0]["severity"] == "info" and df.iloc[0]["object"] == "{{customer}}"
    assert "no default" in df.iloc[0]["detail"] and "--token" in df.iloc[0]["fix"]
    ok = _token_template(tmp_path, tokens={"customer": "Your company"}, output_path=str(tmp_path / "ok.twbx"))
    assert check_template(ok, only=["T009"]).empty


def test_t009_token_inside_a_formula(tmp_path):
    with pytest.warns(UserWarning):
        path = _token_template(tmp_path, formula='"{{customer}} HQ"', tokens={"customer": "x"})
    df = check_template(path, only=["T009"])
    assert len(df) == 1 and df.iloc[0]["severity"] == "warning" and "SHOW" in df.iloc[0]["object"]
    assert "formula" in df.iloc[0]["detail"] and "HQ" not in df.iloc[0]["detail"]


def test_t009_broken_syntax(tmp_path):
    with pytest.warns(UserWarning):
        path = _token_template(tmp_path, title="Sales for {{customer")
    df = check_template(path, only=["T009"])
    assert len(df) == 1 and df.iloc[0]["severity"] == "warning"
    assert "title" in df.iloc[0]["object"] and "{{" in df.iloc[0]["detail"]


def test_t009_has_nothing_to_say_about_a_template_without_tokens(clean, tmp_path):
    assert check_template(clean, only=["T009"]).empty
    assert check_template(_template(tmp_path), only=["T009"]).empty            # a version 2 manifest, no `tokens` key


def test_t009_on_the_command_line(tmp_path, capsys):
    path = _token_template(tmp_path)
    assert main(["template", "check", path, "--only", "T009", "--format", "json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["rule"] for r in rows] == ["T009"]
    assert main(["template", "check", path, "--only", "T009", "--fail-on", "info"]) == 1
    capsys.readouterr()


# --- T010 -------------------------------------------------------------------

def test_t010_no_description_and_default_name(tmp_path):
    df = check_template(_template(tmp_path), only=["T010"])
    assert len(df) == 2 and set(df["severity"]) == {"info"}
    assert any("description" in d for d in df["detail"]) and any("name" in d for d in df["detail"])


def test_t010_passes_with_name_and_description(tmp_path):
    ok = _template(tmp_path, name="Filtering demo", description="Shows filters")
    assert check_template(ok, only=["T010"]).empty


# --- engine behaviour on templates -----------------------------------------

def test_only_skip_and_determinism(tmp_path):
    path = _template(tmp_path)
    a, b = check_template(path), check_template(path)
    pd.testing.assert_frame_equal(a, b)
    assert list(a["rule"]) == sorted(a["rule"])
    assert "T001" not in set(check_template(path, skip=["T001"])["rule"])
    assert set(check_template(path, only=["T001", "T010"])["rule"]) <= {"T001", "T010"}
    with pytest.raises(ValueError, match="T999"):
        check_template(path, only=["T999"])


def test_a_workbook_that_is_not_a_template_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="template"):
        check_template(str(PUBLIC / "Cache.twbx"))


# --- CLI --------------------------------------------------------------------

def test_cli_check_default_fails_only_on_errors(tmp_path, capsys):
    path = _template(tmp_path)                       # warnings and info only
    assert main(["template", "check", path]) == 0
    out = capsys.readouterr()
    assert "T001" in out.out and "warning" in out.err


def test_cli_check_fail_on_warning(tmp_path, capsys):
    assert main(["template", "check", _template(tmp_path), "--fail-on", "warning"]) == 1
    capsys.readouterr()


def test_cli_check_fail_on_error_and_never(clean, tmp_path, capsys):
    bad = _rewrite(shutil.copy(clean, tmp_path / "bad.twbx"), lambda m: m["parameters"][0].update(value=None))
    assert main(["template", "check", bad]) == 1
    assert main(["template", "check", bad, "--fail-on", "never"]) == 0
    capsys.readouterr()


def test_cli_check_clean_template(clean, capsys):
    assert main(["template", "check", clean, "--fail-on", "info"]) == 0
    out = capsys.readouterr()
    assert "no findings" in out.err


def test_cli_check_formats(tmp_path, capsys):
    path = _template(tmp_path)
    assert main(["template", "check", path, "--format", "json", "--only", "T001,T010"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert {r["rule"] for r in rows} == {"T001", "T010"} and set(rows[0]) == set(FINDING_COLUMNS)
    assert main(["template", "check", path, "--format", "csv", "--skip", "T001,T006"]) == 0
    head = capsys.readouterr().out.splitlines()[0]
    assert head == ",".join(FINDING_COLUMNS)


def test_cli_check_usage_errors_exit_2(tmp_path, capsys):
    path = _template(tmp_path)
    assert main(["template", "check", path, "--only", "T999"]) == 2
    assert "T999" in capsys.readouterr().err
    assert main(["template", "check", str(tmp_path / "missing.twbx")]) == 4
    assert main(["template", "check", str(PUBLIC / "filtering.twb")]) == 4
    capsys.readouterr()


def test_cli_help_lists_the_rules(capsys):
    with pytest.raises(SystemExit):
        main(["template", "check", "--help"])
    text = capsys.readouterr().out
    for rid in ("T001", "T007", "T010", "--fail-on", "--only", "--skip", "--format"):
        assert rid in text
    assert "T009" in text and "token" in text.lower()


def test_check_leaves_the_template_untouched(tmp_path):
    path = _template(tmp_path)
    before = Path(path).read_bytes()
    check_template(path)
    assert Path(path).read_bytes() == before
    assert not findings.exceeds(pd.DataFrame(columns=FINDING_COLUMNS), "info")


# --- exit codes and crashes (issue #28) -------------------------------------

def _manifest_replaced(path, manifest):
    with zipfile.ZipFile(path) as z:
        members = [(i, z.read(i.filename)) for i in z.infolist()]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in members:
            z.writestr(info, json.dumps(manifest).encode("utf-8") if info.filename == MANIFEST_NAME else data)
    Path(path).write_bytes(out.getvalue())
    return str(path)


def test_cli_check_malformed_manifest_is_exit_4(clean, tmp_path, capsys):
    def nameless(m):
        del m["datasources"][0]["name"]
    for label, bad in (("nameless", _rewrite(shutil.copy(clean, tmp_path / "a.twbx"), nameless)),
                       ("list", _manifest_replaced(shutil.copy(clean, tmp_path / "b.twbx"), [])),
                       ("datasources", _rewrite(shutil.copy(clean, tmp_path / "c.twbx"),
                                                lambda m: m.update(datasources="x")))):
        assert main(["template", "check", bad]) == 4, label
        err = capsys.readouterr().err
        assert "error:" in err and "Traceback" not in err, label
    # the other template subcommands report it as an error too (exit 1 there), not as a traceback
    assert main(["template", "show", _manifest_replaced(shutil.copy(clean, tmp_path / "d.twbx"), [])]) == 4
    capsys.readouterr()


@pytest.fixture
def crashing_rule():
    saved = dict(findings._RULES)

    @findings.rule("T990", "template", severity="info")
    def boom(subject):
        """A rule that always fails (test only)."""
        raise KeyError("used_by")
    yield
    findings._RULES.clear()
    findings._RULES.update(saved)


def test_cli_check_crashing_rule_has_its_own_exit_code(clean, crashing_rule, capsys):
    for fail_on in ("never", "error", "info"):
        assert main(["template", "check", clean, "--fail-on", fail_on]) == 3, fail_on
        out = capsys.readouterr()
        assert "T990" in out.out and "rule failed" in out.out
        assert "Traceback" in out.err and "T990" in out.err and "Traceback" not in out.out
    assert main(["template", "check", clean, "--skip", "T990"]) == 0
    capsys.readouterr()


def test_crash_output_has_no_absolute_path(clean, crashing_rule, capsys):
    @findings.rule("T991", "template", severity="info")
    def leaky(subject):
        """leaks a path (test only)"""
        raise OSError(f"cannot read {subject.path}")
    assert main(["template", "check", clean, "--only", "T991", "--format", "csv"]) == 3
    out = capsys.readouterr().out
    assert str(Path(clean).parent) not in out and "<path>" in out


@pytest.mark.parametrize("value", [" ", ",", " , "])
def test_only_whitespace_is_an_error(clean, value, capsys):
    assert main(["template", "check", clean, "--only", value]) == 2
    assert "--only" in capsys.readouterr().err
    assert main(["template", "check", clean, "--skip", value]) == 2
    capsys.readouterr()


def test_only_and_skip_cancel_is_an_error(clean, capsys):
    assert main(["template", "check", clean, "--only", "T001", "--skip", "T001"]) == 2
    assert "no rule to run" in capsys.readouterr().err


def test_only_string_is_one_id(tmp_path):
    path = _template(tmp_path)
    assert set(check_template(path, only="T001")["rule"]) == {"T001"}
    rules_run = set(check_template(path, skip="T001")["rule"])
    assert "T001" not in rules_run and "T010" in rules_run


def test_show_markdown_with_format_is_an_error(clean, capsys):
    with pytest.raises(SystemExit) as e:
        main(["template", "show", clean, "--markdown", "--format", "json"])
    assert e.value.code == 2 and "--format" in capsys.readouterr().err


def test_show_markdown_output_never_overwrites_the_template(clean, capsys):
    before = Path(clean).read_bytes()
    assert main(["template", "show", clean, "--markdown", "-o", clean]) == 5
    assert "template" in capsys.readouterr().err and Path(clean).read_bytes() == before
