"""The Templates view's style picker, server side (WP7 slice 4, spec section 8): `style` none/loaded/workbook on
/template/make, /template/apply, /template/save and the paged /template/style-plan. Nothing here was opened in Tableau."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest

from py_tbparse import load_template
from py_tbparse.templates import read_answers
from test_webgui_templates import Client, fixed_clock, server, server_mode  # noqa: F401

FIX = Path(__file__).parent / "fixtures" / "style"
STYLE = FIX / "format.style.json"


@pytest.fixture
def wb(tmp_path):
    p = tmp_path / "format-bare.twb"
    shutil.copy(FIX / "format-bare.twb", p)
    return p


@pytest.fixture
def client(server):
    return Client(server)


def _open(client, path):
    assert client.post("/load", {"path": str(path)})[0] == 200


def _load_style(client, path=STYLE):
    status, data = client.upload("/style/upload", Path(path).read_bytes(), Path(path).name)
    assert status == 200, data


def _csv_for(tmp_path, template_path):
    t = load_template(str(template_path))
    entry = next(e for e in t.manifest["datasources"] if e["fields"])
    p = tmp_path / "data.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow([f["remote"] for f in entry["fields"]])
    return p


def test_state_lists_the_style_sources(client, wb):
    status, raw, _ = client.get("/template/state")
    assert status == 200 and json.loads(raw)["style"] == {"loaded": None, "workbook": False}
    _open(client, wb)
    _load_style(client)
    _, raw, _ = client.get("/template/state")
    st = json.loads(raw)["style"]
    assert st["workbook"] is True and st["loaded"]["has_formatting"] is True and st["loaded"]["name"]


def test_make_with_loaded_style_bakes_it_in(client, wb):
    _open(client, wb)
    status, data = client.post("/template/make", {"name": "plain"})
    assert status == 200 and data["template"]["style"] is None
    _load_style(client)
    status, data = client.post("/template/make", {"name": "styled", "style": "loaded"})
    assert status == 200, data
    s = data["template"]["style"]
    assert s["applied"] > 0 and s["values_stored"] is True and s["scopes"] == ["workbook", "dashboards"] and len(s["sha256"]) == 12
    assert s["titles"] is False
    _, raw, _ = client.get("/template/state")
    assert json.loads(raw)["made"]["style"]["name"] == s["name"]
    # "none" and an absent key are the same thing
    status, data = client.post("/template/make", {"name": "p2", "style": "none"})
    assert status == 200 and data["template"]["style"] is None


def test_make_with_workbook_style_and_titles_scope(client, tmp_path):
    src = tmp_path / "format-titles-source.twb"
    shutil.copy(FIX / "format-titles-source.twb", src)
    _open(client, src)
    status, data = client.post("/template/make", {"name": "w", "style": "workbook", "style_scopes": ["titles"]})
    assert status == 200, data
    s = data["template"]["style"]
    assert s["titles"] is True and s["scopes"] == ["titles"] and s["values_stored"] is True


def test_style_errors_have_the_pages_words(client, wb):
    status, data = client.post("/template/make", {"style": "workbook"})
    assert (status, data["error"]) == (400, "Open a workbook first; the template is made from it.")
    _open(client, wb)
    status, data = client.post("/template/make", {"style": "loaded"})
    assert (status, data["error"]) == (400, "Add a .style.json with formatting first.")
    palettes = {"format": "py-tbparse-style", "version": 1, "name": "p", "palettes": [
        {"name": "A", "type": "regular", "colors": ["#112233", "#445566"]}]}
    assert client.upload("/style/upload", json.dumps(palettes).encode(), "p.style.json")[0] == 200
    status, data = client.post("/template/make", {"style": "loaded"})
    assert (status, data["error"]) == (400, "That file holds palettes only, no formatting.")
    for bad in ({"style": "bogus"}, {"style": "loaded", "style_scopes": ["x"]}, {"style": "loaded", "style_scopes": []},
                {"style": "loaded", "style_force": "yes"}, {"style": "loaded", "style_on_clash": "maybe"},
                {"style": "loaded", "style_force": True, "style_on_clash": "fail"}):
        assert client.post("/template/make", bad)[0] == 400, bad
    # a path-like key is still refused by name
    assert client.post("/template/make", {"style_path": "/etc/passwd"})[0] == 400


def test_style_plan_is_paged_and_capped(client, wb):
    _open(client, wb)
    _load_style(client)
    status, data = client.post("/template/style-plan", {"target": "template", "style": "loaded", "limit": 5000})
    assert status == 200, data
    assert data["total"] > 0 and len(data["rows"]) <= 100 and data["limit"] == 100
    assert data["will_apply"] == data["counts"].get("add", 0) + data["counts"].get("force", 0)
    assert "field_bound_present" in data and data["blocked"] is False and data["name"]
    status, data = client.post("/template/style-plan", {"target": "template", "style": "loaded", "offset": 1, "limit": 2})
    assert len(data["rows"]) == min(2, data["total"] - 1) and data["offset"] == 1
    for bad in ({"style": "loaded"}, {"target": "x", "style": "loaded"}, {"target": "template"},
                {"target": "template", "style": "loaded", "offset": "a"}, {"target": "template", "style": "loaded", "limit": True}):
        assert client.post("/template/style-plan", bad)[0] == 400, bad
    assert client.post("/template/style-plan", {"target": "output", "style": "loaded"})[1]["error"] == "Open a template first."


def test_a_fail_row_stops_make_and_apply_with_409(client, tmp_path):
    target = tmp_path / "format-target.twb"
    shutil.copy(FIX / "format-target.twb", target)
    _open(client, target)
    _load_style(client)
    plan = client.post("/template/style-plan", {"target": "template", "style": "loaded", "style_on_clash": "fail"})[1]
    assert plan["blocked"] is True and plan["counts"]["fail"] > 0
    assert client.post("/template/style-plan", {"target": "template", "style": "loaded", "style_on_clash": "skip"})[1]["blocked"] is False
    status, data = client.post("/template/make", {"name": "f", "style": "loaded", "style_on_clash": "fail"})
    assert status == 409 and "already set" in data["error"]
    _, raw, _ = client.get("/template/state")
    assert json.loads(raw)["made"] is None                     # nothing was made
    assert client.post("/template/make", {"name": "ok", "style": "loaded", "style_force": True})[0] == 200


def test_apply_with_a_style_and_the_output_plan(client, wb, tmp_path):
    _open(client, wb)
    status, data = client.post("/template/make", {"name": "base"})
    assert status == 200
    assert client.post("/template/use-made", {})[0] == 200
    # the data file: upload a CSV whose header is the template's columns
    status, raw, r = client.get("/template/made")
    made = tmp_path / "made.twbx"
    made.write_bytes(raw)
    data_csv = _csv_for(tmp_path, made)
    assert client.upload("/template/upload-data", data_csv.read_bytes(), "data.csv")[0] == 200
    _load_style(client)
    plan = client.post("/template/style-plan", {"target": "output", "style": "loaded"})[1]
    assert plan["total"] > 0 and plan["counts"].get("add", 0) > 0
    status, out = client.post("/template/apply", {"allow_missing": True, "style": "loaded"})
    assert status == 200, out
    assert out["style"]["applied"] == plan["will_apply"] and len(out["style"]["sha256"]) == 12
    _, raw, _ = client.get("/template/state")
    assert json.loads(raw)["output"]["style"]["applied"] == out["style"]["applied"]
    status, raw, _ = client.get("/template/output")
    answers = tmp_path / "out.twbx"
    answers.write_bytes(raw)
    stored = read_answers(str(answers))["style"]
    assert stored["values"] and stored["sha256"].startswith(out["style"]["sha256"])
    # no style: unchanged answer shape
    status, out2 = client.post("/template/apply", {"allow_missing": True})
    assert status == 200 and out2["style"] is None
    # an apply with a style option but nothing loaded
    client.post("/style/clear", {})
    assert client.post("/template/apply", {"allow_missing": True, "style": "loaded"})[1]["error"] == "Add a .style.json with formatting first."


def test_server_mode_takes_no_paths_for_the_style(server_mode):
    c = Client(server_mode, server_mode=True)
    status, data = c.post("/template/make", {"style": "workbook"})
    assert status == 400
    assert c.post("/template/style-plan", {"target": "template", "style": "loaded", "path": "/etc/passwd"})[0] == 400
