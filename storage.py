"""Local JSON and CSV persistence used by the application modules."""
import csv
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Union


class StorageError(Exception):
    """Raised when local application data cannot be read or written."""


class Storage:
    """JSON/CSV storage rooted at a single application data directory."""

    def __init__(self, base_dir: Union[str, Path] = "data") -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _resolve(self, relative_path: Union[str, Path]) -> Path:
        path = Path(relative_path)
        if path.is_absolute():
            raise ValueError("Storage paths must be relative to the data directory.")
        resolved = (self.base_dir / path).resolve()
        try:
            resolved.relative_to(self.base_dir)
        except ValueError as exc:
            raise ValueError("Storage path must remain inside the data directory.") from exc
        return resolved

    def read_json(self, relative_path: Union[str, Path], default: Any = None) -> Any:
        path = self._resolve(relative_path)
        if not path.exists():
            return default
        try:
            with path.open("r", encoding="utf-8") as file:
                return json.load(file)
        except (OSError, json.JSONDecodeError) as exc:
            raise StorageError("Could not read JSON data from %s: %s" % (path, exc)) from exc

    def write_json(self, relative_path: Union[str, Path], data: Any) -> None:
        path = self._resolve(relative_path)
        self._write_atomically(path, lambda file: json.dump(data, file, indent=2, ensure_ascii=False))

    def read_records(self, relative_path: Union[str, Path]) -> List[Dict[str, Any]]:
        data = self.read_json(relative_path, default=[])
        if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
            raise StorageError("Expected a JSON array of records in %s." % relative_path)
        return data

    def upsert_record(
        self,
        relative_path: Union[str, Path],
        record: Mapping[str, Any],
        key: str,
    ) -> bool:
        """Insert or replace a record by key; return True only when inserted."""
        if not key or key not in record or record[key] is None:
            raise ValueError("Record must contain a non-null value for key %r." % key)

        records = self.read_records(relative_path)
        inserted = True
        updated_records = []
        found = False
        for existing in records:
            if existing.get(key) == record[key]:
                if not found:
                    updated_records.append(dict(record))
                    found = True
                inserted = False
            else:
                updated_records.append(existing)
        if not found:
            updated_records.append(dict(record))
        self.write_json(relative_path, updated_records)
        return inserted

    def read_csv(self, relative_path: Union[str, Path]) -> List[Dict[str, str]]:
        path = self._resolve(relative_path)
        if not path.exists():
            return []
        try:
            with path.open("r", newline="", encoding="utf-8") as file:
                return list(csv.DictReader(file))
        except (OSError, csv.Error) as exc:
            raise StorageError("Could not read CSV data from %s: %s" % (path, exc)) from exc

    def write_csv(
        self,
        relative_path: Union[str, Path],
        records: Iterable[Mapping[str, Any]],
        fieldnames: Optional[List[str]] = None,
    ) -> None:
        rows = [dict(record) for record in records]
        columns = list(fieldnames) if fieldnames is not None else (
            list(rows[0].keys()) if rows else []
        )
        if not columns:
            raise ValueError("CSV fieldnames are required when writing no records.")
        path = self._resolve(relative_path)

        def write(file):
            writer = csv.DictWriter(file, fieldnames=columns, extrasaction="raise")
            writer.writeheader()
            writer.writerows(rows)

        self._write_atomically(path, write, newline="")

    @staticmethod
    def _write_atomically(path: Path, writer, newline: Optional[str] = None) -> None:
        temporary_path = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline=newline,
                dir=str(path.parent),
                prefix=path.name + ".",
                suffix=".tmp",
                delete=False,
            ) as file:
                temporary_path = Path(file.name)
                writer(file)
                file.flush()
                os.fsync(file.fileno())
            os.replace(str(temporary_path), str(path))
        except (OSError, TypeError, ValueError, csv.Error) as exc:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass
            raise StorageError("Could not write data to %s: %s" % (path, exc)) from exc
