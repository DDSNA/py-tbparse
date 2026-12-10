"""Table-to-bytes formats shared by the export service.

Internal. The export writes CSV with a UTF-8 byte order mark and CRLF line ends and JSON as a list of row
objects. The table is cut into row chunks so a big table never exists as one big string.
"""

from __future__ import annotations

import json
from typing import Iterator

import numpy as np
import pandas as pd

BOM = b"\xef\xbb\xbf"
CHUNK_ROWS = 5000


def _chunks(df: pd.DataFrame, rows: int) -> Iterator[pd.DataFrame]:
    for start in range(0, len(df), rows):
        yield df.iloc[start:start + rows]


def iter_csv_chunks(df: pd.DataFrame, *, bom: bool = True, newline: str = "\r\n",
                    chunk_rows: int = CHUNK_ROWS) -> Iterator[bytes]:
    """CSV bytes of `df` (no index, comma, UTF-8), in pieces. The header comes first, so an empty table gives
    the header line only. `bom` puts a UTF-8 byte order mark in front (Excel then opens it as UTF-8)."""
    head = df.iloc[0:0].to_csv(index=False, lineterminator=newline).encode("utf-8")
    yield (BOM + head) if bom else head
    for part in _chunks(df, chunk_rows):
        yield part.to_csv(index=False, header=False, lineterminator=newline).encode("utf-8")


def _json_default(value):
    if hasattr(value, "isoformat"):               # Timestamp, datetime, date
        return value.isoformat()
    if hasattr(value, "item"):                    # numpy scalar
        return value.item()
    return str(value)


def _records(part: pd.DataFrame) -> list:
    """Row dicts with plain Python values. NaN, NaT, None and +/-inf all become None (null): JSON cannot write
    them. Floats stay exact (`json` writes the shortest text that reads back as the same float; pandas' own
    `to_json` stops at 15 digits and would turn 0.30000000000000004 into 0.3, while the CSV keeps it)."""
    if len(part.columns) == 0:                    # to_dict gives no rows for a frame without columns
        return [{} for _ in range(len(part))]
    missing = part.isna()
    for col in part.columns:
        if pd.api.types.is_float_dtype(part[col].dtype):
            missing[col] = missing[col] | np.isinf(part[col].to_numpy(dtype="float64", na_value=np.nan))
    return part.astype(object).where(~missing, None).to_dict("records")


def iter_json_chunks(df: pd.DataFrame, chunk_rows: int = CHUNK_ROWS) -> Iterator[bytes]:
    """JSON bytes of `df`: a list of row objects (`[]` for no rows), one row per line, UTF-8, no BOM."""
    if len(df) == 0:                  # not df.empty: a frame with rows but no columns still has rows
        yield b"[]\n"
        return
    first = True
    for part in _chunks(df, chunk_rows):
        lines = ",\n".join(json.dumps(r, ensure_ascii=False, default=_json_default) for r in _records(part))
        yield (b"[\n" if first else b",\n") + lines.encode("utf-8")
        first = False
    yield b"\n]\n"


def df_to_csv_bytes(df: pd.DataFrame, *, bom: bool, newline: str) -> bytes:
    return b"".join(iter_csv_chunks(df, bom=bom, newline=newline))


def df_to_json_bytes(df: pd.DataFrame) -> bytes:
    return b"".join(iter_json_chunks(df))


def df_to_text(df: pd.DataFrame) -> str:
    """The plain-text table the CLI prints (same as `cli._df_text(df, "table")`)."""
    if df.empty:
        return "(empty)"
    with pd.option_context("display.max_rows", None, "display.max_columns", None, "display.width", 200):
        return df.to_string(index=False)
