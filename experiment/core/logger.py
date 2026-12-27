"""CSV logging with deferred reporting of storage failures."""
from __future__ import annotations

import csv
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
import zlib

from .utils import resolve_runtime_path


class CsvLogger:
    _COMPACT_AT_BYTES = 64 * 1024

    def __init__(self, directory, filename_prefix: str, context: dict[str, Any] | None = None):
        self.path = resolve_runtime_path(Path(directory) / f"{filename_prefix}.csv")
        self._journal = bytearray()
        self._compressed: list[bytes] = []
        self._attempted = 0
        self.errors: list[str] = []
        self._write_failed = False
        self.recovered = False
        self._owns_path = False
        self._file = None
        self._writer = None
        self._context = context or {}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._file = self.path.open("xb")
            self._owns_path = True
        except OSError as exc:
            self.errors.append(f"open: {exc}")

    def write_row(self, row: dict[str, Any]) -> None:
        self._attempted += 1
        if self._file is None:
            return
        row = {**self._context, **row}
        try:
            if self._writer is None:
                # Serialize each row once, for both the file and its recovery copy.
                self._writer = csv.DictWriter(self, fieldnames=tuple(row))
                self._writer.writeheader()
            self._writer.writerow(row)
        except (UnicodeError, csv.Error, ValueError) as exc:
            self.errors.append(f"write: {exc}")

    def write(self, text: str) -> None:
        """Consume a serialized CSV record from the writer above."""
        data = text.encode("utf-8")
        self._journal.extend(data)
        if self._write_failed:
            return
        try:
            self._write_bytes(self._file, data)
        except OSError as exc:
            self._write_failed = True
            self.errors.append(f"write: {exc}")

    @staticmethod
    def _write_bytes(file, data: bytes | bytearray) -> None:
        file.write(data)

    @property
    def attempted(self) -> int:
        return self._attempted

    def write_rows(self, rows) -> None:
        for row in rows:
            self.write_row(row)

    def checkpoint(self) -> None:
        """Flush the stage to disk and shrink its in-memory recovery copy."""
        if self._file is not None and not self._write_failed:
            try:
                self._file.flush()
            except OSError as exc:
                self._write_failed = True
                self.errors.append(f"flush: {exc}")
        if len(self._journal) >= self._COMPACT_AT_BYTES:
            try:
                self._compressed.append(zlib.compress(self._journal, level=1))
            except (zlib.error, MemoryError):
                return  # Keep the original bytes available for recovery.
            self._journal.clear()

    def close(self) -> None:
        if self._file is None:
            return
        try:
            self._file.close()
        except OSError as exc:
            self._write_failed = True
            self.errors.append(f"close: {exc}")
        finally:
            self._file = None
            self._writer = None
        if self._write_failed and (self._journal or self._compressed):
            self._recover()
        self._journal.clear()
        self._compressed.clear()

    def _recover(self) -> None:
        """Retry the whole CSV after acquisition, preserving the original on failure."""
        temporary = None
        try:
            with NamedTemporaryFile(mode="wb", dir=self.path.parent, suffix=".csv.tmp", delete=False) as file:
                temporary = Path(file.name)
                for chunk in self._compressed:
                    self._write_bytes(file, zlib.decompress(chunk))
                self._write_bytes(file, self._journal)
            temporary.replace(self.path)
            self.recovered = True
        except (OSError, zlib.error) as exc:
            self.errors.append(f"recovery: {exc}")
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError as exc:
                    self.errors.append(f"recovery cleanup: {exc}")

    def read_saved_rows(self) -> list[dict]:
        return list(self._saved_rows())

    def count_saved_rows(self) -> int:
        return sum(1 for _ in self._saved_rows())

    def _saved_rows(self):
        count = 0
        if not self._owns_path:
            return
        try:
            with self.path.open(encoding="utf-8", newline="") as file:
                for row in csv.DictReader(file, strict=True):
                    if None in row or any(value is None for value in row.values()):
                        raise csv.Error("Incomplete CSV row")
                    count += 1
                    yield row
        except (OSError, UnicodeError, csv.Error) as exc:
            self.recovered = False
            self.errors.append(f"verify: {exc}")
        if count != self.attempted:
            self.recovered = False
            self.errors.append(f"Saved {count} of {self.attempted} rows")


TrialLogger = CsvLogger
EventLogger = CsvLogger
