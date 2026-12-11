"""`<relation>` dump and modern (2020.2+) `<relationships>` extraction.

Ports of R/relationships.R (`extract_relations`,
`build_object_table_mapping`, `extract_relationships`).
"""

from __future__ import annotations

import re
from typing import Optional

import pandas as pd

from ._clean import attr_safe_get, bracket_tokens, clean_table
from ._xml import ANY_RELATION

_FUNC_START_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\s*\(")
_FUNC_CALL_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\([^)]*\)")
# Tableau disambiguates duplicate column names as "Field (Table)", which
# also matches _FUNC_START_RE. R has the same false positive; excluded here.
_DISAMBIGUATED_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\s+\([^()\[\]'\",]*\)$")

_RELATION_COLUMNS = ["name", "table", "connection", "type", "join", "custom_sql"]
_RELATIONSHIP_COLUMNS = [
    "relationship_type", "left_table", "right_table", "left_field",
    "operator", "right_field", "left_is_calc", "right_is_calc",
    "cardinality", "left_cardinality", "right_cardinality",
    "left_referential_integrity", "right_referential_integrity",
]

# Tableau stores the relationship's performance options on the two end points:
#   unique-key="true"       this side is the "one" side (the key is unique); "false" is the "many" side
#   guaranteed-value="true" every row on this side has a match on the other (referential integrity assumed)
# Absent attribute = not recorded (empty). Unknown values are passed through as text.
_UNIQUE_KEY_WORDS = {"true": "one", "false": "many"}


def _endpoint_cardinality(ep) -> str:
    raw = ep.get("unique-key") if ep is not None else None
    if raw is None:
        return ""
    return _UNIQUE_KEY_WORDS.get(raw.strip().lower(), raw)


def _endpoint_integrity(ep) -> str:
    raw = ep.get("guaranteed-value") if ep is not None else None
    return "" if raw is None else raw


def _cardinality_text(left: str, right: str) -> str:
    if not left and not right:
        return ""
    return f"{left or 'unknown'}-to-{right or 'unknown'}"


def _member_names(node) -> list[str]:
    return [n.get("name") or n.get("table") or "?" for n in node.xpath(f".//{ANY_RELATION}[not(@type='join' or @type='collection')]")]


def _list_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _join_name(node) -> str:
    """A readable name for a join container: "inner join of a, b and c" (every table below it)."""
    leaves = _member_names(node)
    kind = node.get("join")
    head = f"{kind} join" if kind else "join"
    return f"{head} of {_list_names(leaves)}" if leaves else head


def _collection_name(node) -> str:
    """A readable name for a collection (the group of physical tables one logical model sits on):
    "collection of a, b and c". A collection has no name or table of its own in the XML."""
    leaves = _member_names(node)
    return f"collection of {_list_names(leaves)}" if leaves else "empty collection"


def extract_relations(xml_doc) -> pd.DataFrame:
    """Port of `extract_relations()`. A join container has no name or table of its own, so it is named
    after the tables it joins; a `collection` (type `collection`, the group of physical tables under a
    logical model) is named "collection of ..." after its member tables the same way. Neither carries the text of its subtree (unlike the R original)."""
    nodes = xml_doc.xpath(f".//relation | .//{ANY_RELATION}[@type='collection']")
    if not nodes:
        return pd.DataFrame(columns=_RELATION_COLUMNS)

    rows = []
    for node in nodes:
        attrs = dict(node.attrib)
        is_join = attrs.get("type") == "join"
        is_collection = attrs.get("type") == "collection"
        is_container = is_join or is_collection
        rows.append(
            {
                "name": (
                    _join_name(node) if is_join and "name" not in attrs
                    else _collection_name(node) if is_collection and "name" not in attrs
                    else attr_safe_get(attrs, "name")
                ),
                "table": attr_safe_get(attrs, "table"),
                "connection": attr_safe_get(attrs, "connection"),
                "type": attr_safe_get(attrs, "type"),
                "join": attr_safe_get(attrs, "join"),
                # R's xml_text() always returns a string (never NULL), so
                # a relation with no text keeps "" rather than becoming NA.
                "custom_sql": "" if is_container else "".join(node.itertext()),
            }
        )
    return pd.DataFrame(rows, columns=_RELATION_COLUMNS).drop_duplicates()


def _is_calc(x: Optional[str]) -> bool:
    return bool(x and _FUNC_START_RE.match(x) and not _DISAMBIGUATED_NAME_RE.match(x))


def _rel_field_expr(node) -> Optional[str]:
    """Port of `.rel_field_expr`."""
    if node is None:
        return None

    vals: list[str] = []
    vals.extend(dict(node.attrib).values())
    op = node.get("op")
    if op:
        vals.append(op)
    value = node.get("value")
    if value:
        vals.append(value)
    for expr in node.xpath(".//expression"):
        v = expr.get("op")
        if v:
            vals.append(v)
        v = expr.get("value")
        if v:
            vals.append(v)
    for calc in node.xpath(".//calculation"):
        v = calc.get("formula")
        if v:
            vals.append(v)

    vals = [v for v in vals if v]
    if not vals:
        return None

    br: list[str] = []
    for v in vals:
        br.extend(bracket_tokens(v))

    if br:
        clean = [b.strip("[]") for b in br]
        idx_fun = [c for c in clean if _is_calc(c)]
        if idx_fun:
            return idx_fun[-1]
        return clean[-1]

    fn: list[str] = []
    for v in vals:
        fn.extend(_FUNC_CALL_RE.findall(v))
    if fn:
        return fn[-1]
    return None


def build_object_table_mapping(xml_doc) -> dict:
    """Port of `build_object_table_mapping()`."""
    mapping: dict = {}

    objs = xml_doc.xpath("//*[contains(local-name(), 'object-graph')]//object[@id]")
    for obj in objs:
        obj_id = obj.get("id")
        cap = obj.get("caption")
        if obj_id and cap:
            mapping[obj_id] = clean_table(cap)

    for lt in xml_doc.xpath("//logical-table[@id]"):
        lt_id = lt.get("id")
        nm = lt.get("name")
        if lt_id and nm:
            mapping[lt_id] = clean_table(nm)

    for rel in xml_doc.xpath("//relation[@name]"):
        nm = rel.get("name")
        tb = rel.get("table")
        if nm:
            mapping[nm] = clean_table(tb or nm)

    return mapping


def _leaf_comparisons(ex) -> list:
    """Split a logical AND/OR relationship expression into its comparisons.

    A multi-key relationship is stored as ``<expression op="AND">`` wrapping
    one comparison per key; treating the AND node itself as the comparison
    would pair the first clause's field with the second's. Deviates from R,
    which has the same bug.
    """
    if (ex.get("op") or "").upper() not in ("AND", "OR"):
        return [ex]
    leaves = []
    for child in ex.findall("./expression"):
        if len(child.findall("./expression")) >= 2:
            leaves.extend(_leaf_comparisons(child))
    return leaves or [ex]


def _relationship_comparisons(rel_nodes):
    for rel_node in rel_nodes:
        candidates = rel_node.xpath(".//expression[@op][count(./expression) >= 2]")
        if not candidates:
            continue
        for ex in _leaf_comparisons(candidates[0]):
            yield rel_node, ex


def extract_relationships(xml_doc) -> pd.DataFrame:
    """Port of `extract_relationships()` (Tableau 2020.2+ relationships)."""
    rel_nodes = xml_doc.xpath("//relationships/relationship")
    if not rel_nodes:
        return pd.DataFrame(columns=_RELATIONSHIP_COLUMNS)

    id_map = build_object_table_mapping(xml_doc)

    rows = []
    for rel_node, ex in _relationship_comparisons(rel_nodes):
        first_ep = rel_node.find(".//first-end-point")
        second_ep = rel_node.find(".//second-end-point")
        e1 = first_ep.get("object-id") if first_ep is not None else None
        e2 = second_ep.get("object-id") if second_ep is not None else None
        left_table = clean_table(id_map.get(e1, e1))
        right_table = clean_table(id_map.get(e2, e2))

        # xpath predicate [@op] guarantees the attribute is present (though
        # possibly empty) -- preserve "" rather than forcing "=".
        op = ex.get("op")
        expr_children = ex.findall("./expression")
        lhs = expr_children[0] if len(expr_children) > 0 else None
        rhs = expr_children[1] if len(expr_children) > 1 else None
        left_field = _rel_field_expr(lhs)
        right_field = _rel_field_expr(rhs)

        rows.append(
            {
                "relationship_type": "Relationship",
                "left_table": left_table,
                "right_table": right_table,
                "left_field": left_field,
                "operator": op,
                "right_field": right_field,
                "left_is_calc": _is_calc(left_field),
                "right_is_calc": _is_calc(right_field),
                "cardinality": _cardinality_text(_endpoint_cardinality(first_ep), _endpoint_cardinality(second_ep)),
                "left_cardinality": _endpoint_cardinality(first_ep),
                "right_cardinality": _endpoint_cardinality(second_ep),
                "left_referential_integrity": _endpoint_integrity(first_ep),
                "right_referential_integrity": _endpoint_integrity(second_ep),
            }
        )

    if not rows:
        return pd.DataFrame(columns=_RELATIONSHIP_COLUMNS)

    df = pd.DataFrame(rows, columns=_RELATIONSHIP_COLUMNS)
    df = df[df["left_field"].notna() & df["right_field"].notna()]
    df = df[(df["left_field"] != "") & (df["right_field"] != "")]
    return df.drop_duplicates().reset_index(drop=True)
