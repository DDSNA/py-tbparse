from pathlib import Path

import pandas as pd

from py_tbparse import TwbParser, diff_tables, diff_workbooks


def test_diff_tables_identical_frames_are_empty():
    a = pd.DataFrame([{"x": 1, "y": "a"}, {"x": 2, "y": "b"}])
    b = a.copy()
    out = diff_tables(a, b)
    assert out.empty


def test_diff_tables_detects_added_and_removed():
    a = pd.DataFrame([{"x": 1, "y": "a"}])
    b = pd.DataFrame([{"x": 2, "y": "b"}])
    out = diff_tables(a, b)
    assert len(out) == 2
    assert set(out["_diff"]) == {"added", "removed"}
    added = out[out["_diff"] == "added"].iloc[0]
    removed = out[out["_diff"] == "removed"].iloc[0]
    assert added["x"] == 2
    assert removed["x"] == 1


def test_diff_tables_both_empty():
    empty = pd.DataFrame(columns=["x", "y"])
    out = diff_tables(empty, empty)
    assert out.empty


def test_diff_workbooks_self_is_empty(wenjie_path):
    a = TwbParser(wenjie_path)
    b = TwbParser(wenjie_path)
    out = diff_workbooks(a, b, table="datasources")
    assert out.empty


def test_diff_workbooks_unknown_table_raises(wenjie_path):
    a = TwbParser(wenjie_path)
    b = TwbParser(wenjie_path)
    import pytest

    with pytest.raises(ValueError):
        diff_workbooks(a, b, table="not-a-table")


def test_diff_tables_handles_mismatched_dtypes_for_missing_columns():
    # A column that's all-missing on one side becomes object dtype while
    # the same column with real values on the other side is int64 --
    # routine for sparse Tableau attributes (e.g. dashboard-sheets'
    # x/y/w/h). Must not raise.
    a = pd.DataFrame([{"name": "z1", "x": None}])
    b = pd.DataFrame([{"name": "z1", "x": 5}])
    out = diff_tables(a, b)
    assert len(out) == 2
    assert set(out["_diff"]) == {"added", "removed"}


def test_diff_tables_is_multiset_aware():
    # A row appearing twice in a and once in b is a genuine removal of
    # one occurrence, not a no-op (as a naive merge would report, since
    # the single b-side row satisfies one of the two a-side matches).
    a = pd.DataFrame([{"x": 1}, {"x": 1}])
    b = pd.DataFrame([{"x": 1}])
    out = diff_tables(a, b)
    assert len(out) == 1
    assert out.iloc[0]["_diff"] == "removed"
    assert out.iloc[0]["x"] == 1


# --- --dashboard: an unknown name is an input error ---

import pytest  # noqa: E402

from py_tbparse import InputError, cli  # noqa: E402

_STYLE_FIX = Path(__file__).parent / "fixtures" / "style" / "format-source.twb"


@pytest.fixture
def renamed_dashboard_wb(tmp_path):
    p = tmp_path / "renamed.twb"
    p.write_text(_STYLE_FIX.read_text(encoding="utf-8").replace('name="setTest"', 'name="Other"')
                 .replace("name='setTest'", "name='Other'"), encoding="utf-8")
    return p


def test_diff_workbooks_unknown_dashboard_raises_input_error():
    a = TwbParser(str(_STYLE_FIX))
    with pytest.raises(InputError, match=r"no dashboard named 'NoSuchDash'.*'setTest'"):
        diff_workbooks(a, a, table="dashboard-sheets", dashboard="NoSuchDash")


def test_diff_workbooks_unknown_dashboard_in_workbooks_without_any(wenjie_path):
    a = TwbParser(wenjie_path)
    with pytest.raises(InputError, match="neither workbook has a dashboard"):
        diff_workbooks(a, a, dashboard="X")


def test_diff_workbooks_unknown_dashboard_list_is_capped(tmp_path):
    names = "".join(f'<dashboard name="D{i:02d}"/>' for i in range(12))
    p = tmp_path / "many.twb"
    p.write_text(f"<workbook><dashboards>{names}</dashboards></workbook>", encoding="utf-8")
    a = TwbParser(str(p))
    with pytest.raises(InputError) as ei:
        diff_workbooks(a, a, dashboard="Nope")
    assert "'D09'" in str(ei.value) and "'D10'" not in str(ei.value) and "and 2 more" in str(ei.value)


def test_diff_workbooks_existing_dashboard_unchanged():
    a = TwbParser(str(_STYLE_FIX))
    assert diff_workbooks(a, a, table="dashboard-sheets", dashboard="setTest").empty


def test_diff_workbooks_dashboard_in_one_workbook_is_a_difference(renamed_dashboard_wb):
    a, b = TwbParser(str(_STYLE_FIX)), TwbParser(str(renamed_dashboard_wb))
    out = diff_workbooks(a, b, table="dashboard-sheets", dashboard="setTest")
    assert set(out["_diff"]) == {"removed"} and len(out) == 4


def test_cli_diff_unknown_dashboard_exits_4(capsys):
    rc = cli.main(["diff", str(_STYLE_FIX), str(_STYLE_FIX), "--dashboard", "NoSuchDash"])
    cap = capsys.readouterr()
    assert rc == 4 and cap.out == ""
    assert "NoSuchDash" in cap.err and "'setTest'" in cap.err


def test_cli_diff_dashboard_in_one_workbook_exits_0(renamed_dashboard_wb, capsys):
    rc = cli.main(["diff", str(_STYLE_FIX), str(renamed_dashboard_wb), "dashboard-sheets", "--dashboard", "setTest"])
    assert rc == 0 and "removed" in capsys.readouterr().out


def test_cli_diff_existing_dashboard_exits_0(capsys):
    rc = cli.main(["diff", str(_STYLE_FIX), str(_STYLE_FIX), "dashboard-sheets", "--dashboard", "setTest"])
    assert rc == 0 and "(empty)" in capsys.readouterr().out
