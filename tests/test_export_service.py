"""The internal workbook export service: layout, formats, determinism, sanitize-first, memory and the name helper."""

import csv
import hashlib
import io
import json
import sys
import tempfile
import tracemalloc
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import py_tbparse
from py_tbparse import TwbParser, _formats, export
from py_tbparse._tables import TABLE_SPECS
from py_tbparse.export import ExportOptions, default_zip_name, write_export
from py_tbparse.workbook_audit import audit_rule_ids

SAMPLE_XML = """<?xml version='1.0' encoding='utf-8' ?>
<workbook version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <datasources>
    <datasource name='Parameters' hasconnection='false'>
      <column name='[Rate]' caption='Rate' datatype='real' param-domain-type='range' role='measure'>
        <calculation class='tableau' formula='0.15' />
      </column>
    </datasource>
    <datasource caption='Verkäufe 売上' name='federated.0abc' inline='true'>
      <connection class='federated'>
        <named-connections>
          <named-connection caption='db-prod.example.com' name='postgres.1xyz'>
            <connection class='postgres' dbname='SalesDB' port='5432' server='db-prod.example.com' username='alice.smith' schema='dw'/>
          </named-connection>
          <named-connection caption='data.csv' name='textscan.2'>
            <connection class='textscan' directory='C:\\Users\\alice.smith\\Documents\\Tableau' filename='data.csv'/>
          </named-connection>
        </named-connections>
        <relation connection='postgres.1xyz' name='Custom SQL Query' type='text'>SELECT * FROM dw.customers</relation>
      </connection>
      <column datatype='real' name='[Amount]' role='measure' type='quantitative'/>
      <column datatype='string' name='[Région]' role='dimension' type='nominal'/>
      <column caption='Doppelt' datatype='real' name='[Calculation_1]' role='measure' type='quantitative'>
        <calculation class='tableau' formula='[Amount] * 2'/>
      </column>
    </datasource>
  </datasources>
  <worksheets>
    <worksheet name='Blatt 1'><table><view><datasources><datasource caption='Verkäufe 売上' name='federated.0abc'/></datasources></view></table></worksheet>
  </worksheets>
</workbook>
"""
WHEN = datetime(2026, 12, 10, 14, 0, 0, tzinfo=timezone.utc)
OPTS = ExportOptions(generated_at=WHEN)


def _export(path, options=OPTS):
    buf = io.BytesIO()
    manifest = write_export(path, buf, options)
    return buf.getvalue(), manifest


@pytest.fixture
def twb(tmp_path):
    p = tmp_path / "Verkäufe 売上.twb"
    p.write_text(SAMPLE_XML, encoding="utf-8")
    return p


@pytest.fixture
def twbx(tmp_path):
    p = tmp_path / "pack.twbx"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("Inner.twb", SAMPLE_XML)
        zf.writestr("Data/Extracts/x.hyper", b"HYPER-SECRET" * 10)
        zf.writestr("Image/logo.png", b"\x89PNG-not-copied")
    return p


def _names(blob):
    return zipfile.ZipFile(io.BytesIO(blob)).namelist()


def _expected_names():
    names = ["README.md", "dictionary.md"]
    for t in TABLE_SPECS:
        names += [f"tables/{t}.csv", f"tables/{t}.json"]
    return names + ["audit/findings.csv", "audit/findings.json", "manifest.json"]


def test_layout_exact_names_and_order(twb):
    blob, _ = _export(twb)
    assert _names(blob) == _expected_names()
    assert "tables/validate.csv" not in _names(blob) and "tables/graph.csv" not in _names(blob)


def test_bom_crlf_and_json_list_of_objects(twb):
    blob, _ = _export(twb)
    zf = zipfile.ZipFile(io.BytesIO(blob))
    raw = zf.read("tables/fields.csv")
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    data = json.loads(zf.read("tables/fields.json").decode("utf-8"))
    assert isinstance(data, list) and all(isinstance(r, dict) for r in data)
    assert len(data) == len(rows) - 1 > 0
    assert list(data[0]) == rows[0]
    assert not zf.read("tables/fields.json").startswith(b"\xef\xbb\xbf")


def test_empty_table_files(twb):
    blob, manifest = _export(twb)
    zf = zipfile.ZipFile(io.BytesIO(blob))
    entry = {e["path"]: e for e in manifest["files"]}["tables/joins.csv"]
    assert entry["rows"] == 0 and entry["columns"]
    csv_bytes = zf.read("tables/joins.csv")
    assert csv_bytes.decode("utf-8-sig").count("\r\n") == 1
    assert zf.read("tables/joins.json").strip() == b"[]"


def test_manifest_hashes_match_and_testzip(twb):
    blob, manifest = _export(twb)
    zf = zipfile.ZipFile(io.BytesIO(blob))
    assert zf.testzip() is None
    assert json.loads(zf.read("manifest.json")) == json.loads(json.dumps(manifest))
    listed = [e["path"] for e in manifest["files"]]
    assert listed == _expected_names()[:-1]                 # everything but the manifest itself
    for e in manifest["files"]:
        data = zf.read(e["path"])
        assert hashlib.sha256(data).hexdigest() == e["sha256"] and len(data) == e["size_bytes"]
    tables = {e["table"]: e for e in manifest["files"] if e["kind"] == "table" and e["path"].endswith(".csv")}
    assert set(tables) == set(TABLE_SPECS)
    assert manifest["audit"]["rules_run"] == audit_rule_ids()


def test_manifest_content(twb):
    _, m = _export(twb)
    assert m["schema_version"] == 1 and m["tool"] == {"name": "py-tbparse", "version": py_tbparse.__version__}
    assert m["generated_at"] == "2026-12-10T14:00:00Z"
    src = m["source"]
    assert src["file_name"] == twb.name and src["kind"] == "twb" and src["package_members"] == []
    assert src["size_bytes"] == twb.stat().st_size
    assert src["sha256"] == hashlib.sha256(twb.read_bytes()).hexdigest()
    assert str(twb.parent) not in json.dumps(m)
    assert "unmasked" in m["sensitive_content"]
    assert m["options"] == {"sanitize": False, "include_parameters": True, "include_inferred": True}
    assert m["sanitized"] is False and "sanitize" not in m


def test_parameters_and_inferred_on(twb):
    blob, _ = _export(twb)
    zf = zipfile.ZipFile(io.BytesIO(blob))
    assert "inferred-relationships" in " ".join(zf.namelist())
    assert b"Rate" in zf.read("tables/parameters.csv")
    off = ExportOptions(generated_at=WHEN, include_inferred=False)
    assert "tables/inferred-relationships.csv" not in _names(_export(twb, off)[0])


def test_deterministic_and_only_generated_at_differs(twb):
    a, _ = _export(twb)
    b, _ = _export(twb)
    assert hashlib.sha256(a).digest() == hashlib.sha256(b).digest()
    later = ExportOptions(generated_at=datetime(2027, 1, 2, 3, 4, 5, tzinfo=timezone.utc))
    c, _ = _export(twb, later)
    za, zc = zipfile.ZipFile(io.BytesIO(a)), zipfile.ZipFile(io.BytesIO(c))
    assert za.namelist() == zc.namelist()
    for name in za.namelist():
        if name != "manifest.json":
            assert za.read(name) == zc.read(name)
    ma, mc = json.loads(za.read("manifest.json")), json.loads(zc.read("manifest.json"))
    assert ma.pop("generated_at") != mc.pop("generated_at")
    assert ma == mc
    for info in za.infolist():
        assert info.date_time == (1980, 1, 1, 0, 0, 0)


def test_default_time_is_now_and_whole_seconds(twb):
    _, m = _export(twb, ExportOptions())
    assert datetime.strptime(m["generated_at"], "%Y-%m-%dT%H:%M:%SZ")


def test_unicode_names_and_content(twb):
    blob, m = _export(twb)
    zf = zipfile.ZipFile(io.BytesIO(blob))
    assert m["source"]["file_name"] == "Verkäufe 売上.twb"
    assert "Région" in zf.read("tables/raw-fields.csv").decode("utf-8-sig")
    assert "Verkäufe 売上" in zf.read("tables/datasources.json").decode("utf-8")
    assert "Verkäufe 売上" in zf.read("dictionary.md").decode("utf-8")


def test_dictionary_equals_docs_output(twb):
    from py_tbparse.docgen import workbook_markdown
    blob, _ = _export(twb)
    assert zipfile.ZipFile(io.BytesIO(blob)).read("dictionary.md").decode() == workbook_markdown(TwbParser(str(twb)))


def test_twbx_members_listed_not_copied(twbx):
    blob, m = _export(twbx)
    assert m["source"]["kind"] == "twbx"
    members = {x["name"]: x["size_bytes"] for x in m["source"]["package_members"]}
    assert members == {"Data/Extracts/x.hyper": 120, "Image/logo.png": 15}
    assert _names(blob) == _expected_names()
    assert b"HYPER-SECRET" not in blob and b"not-copied" not in blob
    assert m["source"]["sha256"] == hashlib.sha256(twbx.read_bytes()).hexdigest()
    assert m["source"]["file_name"] == "pack.twbx"


def test_audit_uses_all_rules_ignoring_skips(twb, monkeypatch):
    seen = {}
    real = export._audit

    def spy(parser, only=None, skip=()):
        seen.update(only=only, skip=tuple(skip))
        return real(parser, only=only, skip=skip)

    monkeypatch.setattr(export, "_audit", spy)
    _, m = _export(twb)
    assert seen == {"only": None, "skip": ()}
    assert m["audit"]["rules_run"] == audit_rule_ids()
    full = real(TwbParser(str(twb)))
    assert m["audit"]["findings"] == len(full) > 0


def test_readme_states_notice(twb):
    blob, _ = _export(twb)
    text = zipfile.ZipFile(io.BytesIO(blob)).read("README.md").decode()
    assert "unmasked" in text and "formulas, SQL, connection details, server names and file paths" in text
    assert "sanitized copy" not in text


LEAKS = [b"db-prod.example.com", b"SalesDB", b"5432"]       # in the plain export, gone after sanitize
NEVER = [b"alice.smith", b"C:\\Users", b"C:\\\\Users"]            # the tables and dictionary never print these


def test_unsanitized_export_has_the_sensitive_values(twb):
    """The control for the sanitize test: without it the same values are in the zip (so the check above can fail)."""
    blob, _ = _export(twb)
    zf = zipfile.ZipFile(io.BytesIO(blob))
    everything = b"\n".join(zf.read(n) for n in zf.namelist() if n != "manifest.json")
    for secret in LEAKS:
        assert secret in everything, secret
    assert b"SELECT * FROM dw.customers" in everything
    assert not any(secret in everything for secret in NEVER)


def test_sanitize_first(twb):
    blob, m = _export(twb, ExportOptions(generated_at=WHEN, sanitize=True))
    zf = zipfile.ZipFile(io.BytesIO(blob))
    assert m["sanitized"] is True and m["audit"]["sanitized_input"] is True
    assert m["sanitize"]["applied"] and m["sanitize"]["caveats"] and m["sanitize"]["removed"]
    assert m["source"]["file_name"] == twb.name and m["source"]["sha256"] == hashlib.sha256(twb.read_bytes()).hexdigest()
    assert "SELECT 1" in zf.read("tables/custom-sql.csv").decode("utf-8-sig")
    everything = b"\n".join(zf.read(n) for n in zf.namelist() if n != "manifest.json")
    for secret in LEAKS + NEVER:
        assert secret not in everything, secret
    assert b"SELECT * FROM dw.customers" not in everything
    readme = zf.read("README.md").decode()
    assert "sanitized copy" in readme and "SELECT 1" in readme
    assert "tbparse-export-" not in blob.decode("latin-1")
    assert zf.testzip() is None


def _tmp_listing():
    return sorted(p.name for p in Path(tempfile.gettempdir()).glob("tbparse-export-*"))


def test_sanitize_cleans_temp_dir_on_success(twb):
    before = _tmp_listing()
    _export(twb, ExportOptions(generated_at=WHEN, sanitize=True))
    assert _tmp_listing() == before


def test_sanitize_cleans_temp_dir_when_parsing_fails(twb, monkeypatch):
    made = []
    real_tmp = tempfile.TemporaryDirectory

    def tracking(*a, **k):
        d = real_tmp(*a, **k)
        made.append(d.name)
        return d

    monkeypatch.setattr(export.tempfile, "TemporaryDirectory", tracking)
    calls = {"n": 0}
    real_parser = export._load

    def failing(path):
        calls["n"] += 1
        if calls["n"] == 2:                      # the second parse is the sanitized copy
            raise ValueError("boom")
        return real_parser(path)

    monkeypatch.setattr(export, "_load", failing)
    with pytest.raises(ValueError, match="boom"):
        write_export(str(twb), io.BytesIO(), ExportOptions(sanitize=True))
    assert len(made) == 1 and not Path(made[0]).exists()


def test_sanitize_cleans_temp_dir_when_a_table_fails(twb, monkeypatch):
    made = []
    real_tmp = tempfile.TemporaryDirectory
    monkeypatch.setattr(export.tempfile, "TemporaryDirectory",
                        lambda *a, **k: made.append(real_tmp(*a, **k)) or made[-1])

    def broken(p, **kw):
        raise RuntimeError("table broke")

    monkeypatch.setattr(export, "TABLE_SPECS", {"overview": broken})
    with pytest.raises(RuntimeError):
        write_export(str(twb), io.BytesIO(), ExportOptions(sanitize=True))
    assert not Path(made[0].name).exists()


def test_accepts_parser_and_real_temporary_file(twb):
    with tempfile.TemporaryFile() as fh:
        m = write_export(TwbParser(str(twb)), fh, OPTS)
        fh.seek(0)
        assert zipfile.ZipFile(fh).namelist() == _expected_names()
    assert m["files"]


# ----- name helper --------------------------------------------------------------------------------

D = date(2026, 12, 10)


def test_zip_name_basic():
    assert default_zip_name("Sales.twbx", today=D) == "Sales-export-2026-12-10.zip"
    assert default_zip_name("Verkäufe 売上.twb", today=D) == "Verkäufe 売上-export-2026-12-10.zip"


@pytest.mark.parametrize("bad", ["../../etc/passwd.twb", "..\\..\\evil.twb", "a/b/c.twbx", "x\x00y.twb", "..", "../",
                                 "", "///", 'a<b>c:d"e|f?g*.twb'])
def test_zip_name_never_a_path(bad):
    name = default_zip_name(bad, today=D)
    assert name.endswith("-export-2026-12-10.zip")
    assert not any(c in name for c in '/\\\x00<>:"|?*') and ".." not in name
    assert name == Path(name).name and not name.startswith(".")


@pytest.mark.parametrize("reserved", ["CON.twb", "nul.twbx", "Com1.twb", "LPT9", "aux"])
def test_zip_name_windows_reserved(reserved):
    assert default_zip_name(reserved, today=D).startswith("_")


def test_zip_name_long_and_empty():
    long = default_zip_name("x" * 500 + ".twb", today=D)
    assert len(long) < 140
    assert default_zip_name("", today=D).startswith("workbook-export-")
    assert default_zip_name("...twb", today=D).startswith("workbook-export-") or "..." not in default_zip_name("...twb", today=D)


def test_zip_name_cut_by_utf8_bytes():
    name = default_zip_name("売" * 100 + ".twbx", today=D)
    stem = name[: -len("-export-2026-12-10.zip")]
    assert len(stem.encode("utf-8")) <= 100 and stem == "売" * 33
    assert len(name.encode("utf-8")) < 255


def test_zip_name_default_date():
    assert default_zip_name("a.twb").startswith("a-export-")


# ----- formats ------------------------------------------------------------------------------------

def test_formats_chunked_equal_whole():
    df = pd.DataFrame({"a": range(25), "b": ["x},{y é"] * 25, "c": [1.5, None] * 12 + [2.0]})
    whole = _formats.df_to_csv_bytes(df, bom=True, newline="\r\n")
    chunked = b"".join(_formats.iter_csv_chunks(df, chunk_rows=7))
    assert whole == chunked and whole.startswith(b"\xef\xbb\xbf")
    j = b"".join(_formats.iter_json_chunks(df, chunk_rows=7))
    assert json.loads(j) == json.loads(df.to_json(orient="records"))
    assert _formats.df_to_json_bytes(df.iloc[0:0]).strip() == b"[]"
    assert b"\r" not in _formats.df_to_csv_bytes(df, bom=False, newline="\n")
    assert _formats.df_to_text(df.iloc[0:0]) == "(empty)"


def test_json_keeps_float_precision_and_nulls_non_finite():
    df = pd.DataFrame({"x": [0.1 + 0.2, float("inf"), float("-inf"), float("nan"), 1e-20]})
    data = json.loads(_formats.df_to_json_bytes(df))
    assert data[0]["x"] == 0.1 + 0.2 and data[4]["x"] == 1e-20
    assert [r["x"] for r in data[1:4]] == [None, None, None]
    assert "0.30000000000000004" in _formats.df_to_csv_bytes(df, bom=False, newline="\n").decode()


def test_frame_with_rows_but_no_columns_is_consistent(twb, monkeypatch):
    monkeypatch.setattr(export, "TABLE_SPECS", {"odd": lambda p, **kw: pd.DataFrame(index=range(3))})
    buf = io.BytesIO()
    m = write_export(str(twb), buf, OPTS)
    entry = {e["path"]: e for e in m["files"]}["tables/odd.json"]
    assert entry["rows"] == 3 and entry["columns"] == []
    assert json.loads(zipfile.ZipFile(buf).read("tables/odd.json")) == [{}, {}, {}]


# ----- memory -------------------------------------------------------------------------------------

def _peak(twb, monkeypatch, n):
    big = pd.DataFrame({"id": range(n), "text": ["row %d é" % i for i in range(n)], "val": [i / 7 for i in range(n)]})
    monkeypatch.setattr(export, "TABLE_SPECS", {"big": lambda p, **kw: big})
    parser = TwbParser(str(twb))
    with tempfile.TemporaryFile() as fh:
        tracemalloc.start()
        try:
            write_export(parser, fh, OPTS)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        return peak, fh.seek(0, 2)


@pytest.mark.slow
def test_memory_stays_flat_with_a_large_table(twb, monkeypatch):
    small_peak, small_size = _peak(twb, monkeypatch, 20_000)
    big_peak, big_size = _peak(twb, monkeypatch, 200_000)
    assert big_size > 5 * small_size                # ten times the rows really were written
    assert big_peak < 1.5 * small_peak + 2_000_000, (small_peak, big_peak)   # and the peak did not follow
    assert big_peak < 20_000_000, big_peak
