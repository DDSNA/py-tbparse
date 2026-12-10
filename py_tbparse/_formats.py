"""Table-to-bytes formats shared by the export service.

Internal. The export writes CSV with a UTF-8 byte order mark and CRLF line ends and JSON as a list of row
objects. The table is cut into row chunks so a big table never exists as one big string.
"""

from __future__ import annotations

from typing import Iterator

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


def iter_json_chunks(df: pd.DataFrame, chunk_rows: int = CHUNK_ROWS) -> Iterator[bytes]:
    """JSON bytes of `df`: a list of row objects (`[]` for no rows), one line per chunk of rows, UTF-8, no BOM."""
    if df.empty:
        yield b"[]\n"
        return
    first = True
    for part in _chunks(df, chunk_rows):
        text = part.to_json(orient="records", force_ascii=False, date_format="iso")
        # Drop the brackets of each piece and join the pieces; the text is never split inside, because a cell
        # may hold "},{" itself.
        yield (b"[\n" if first else b",\n") + text[1:-1].encode("utf-8")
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
