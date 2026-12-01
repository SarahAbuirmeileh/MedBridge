from pathlib import Path
from typing import Optional

import pydicom
from fastapi import HTTPException

from config import LIBRARY

_lib_cache: dict = {}


def _case_dir(case: str) -> Path:
    root = LIBRARY.resolve()
    path = (LIBRARY / case).resolve()
    # must be inside the library, and must be an existing directory
    if root not in path.parents or not path.is_dir():
        raise HTTPException(404, "Unknown case")
    return path


def _files_in(folder: Path) -> list[Path]:
    # skip hidden files such as .DS_Store, which pydicom cannot read
    return sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith("."))


def case_series(case: str) -> dict[str, list[Path]]:
    """series name (subfolder name) -> sorted DICOM files."""
    root = _case_dir(case)

    series = {}
    for sub in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        files = _files_in(sub)
        if files:
            series[sub.name] = files

    if series:
        return series

    # Backward compatible: flat folder = one series
    files = _files_in(root)
    return {root.name: files} if files else {}


def case_files(case: str):
    """Flat list of every file, kept in case other code still calls it."""
    return [f for files in case_series(case).values() for f in files]


def describe_case(case: str) -> Optional[dict]:
    if case in _lib_cache:
        return _lib_cache[case]

    series = case_series(case)
    if not series:
        return None

    # One header per series is enough, so listing stays fast
    first = next(iter(series.values()))[0]
    modality = str(pydicom.dcmread(first, stop_before_pixels=True).get("Modality", ""))

    _lib_cache[case] = {
        "case": case,
        "modality": modality,
        "series": len(series),
        "series_names": list(series),
        "images": sum(len(f) for f in series.values()),
    }
    return _lib_cache[case]