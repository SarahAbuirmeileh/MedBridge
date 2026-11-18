from typing import Optional

import pydicom
from fastapi import HTTPException

from config import LIBRARY

# --------------------------------
# scan library

# We put the summary of DICOM data
_lib_cache: dict = {}

def case_files(case: str): # case -> this imaging data (1 scan)
    """
    Retrieve all DICOM files for a given case.
    """
    # LIBRARY : The path for our dicom folder data
    
    # MAke the path -> absolute path
    case_absolute_path = (LIBRARY / case).resolve()

    if LIBRARY.resolve() not in case_absolute_path.parents or not case_absolute_path.is_dir():
        # The 1st condition to make sure that the case path is in the Library not outside it
        # 2nd: Check if the path is a directory and exits
        raise HTTPException(404, "Unknown case")

    # Return all files recursively, sorted by path
    return sorted(
        p for p in case_absolute_path.rglob("*")
        if p.is_file()
    )


def describe_case(case: str) -> Optional[dict]:
    # Check if it's in the cache
    if case in _lib_cache:
        return _lib_cache[case]

    files = case_files(case)

    if not files:
        return None

    # in the series we put the UID for each series
    series, modality = set(), ""

    for f in files:
        # B. we just want to read the metadata not the whole image data
        h = pydicom.dcmread(f, stop_before_pixels=True)

        series.add(str(h.get("SeriesInstanceUID", "")))
        modality = modality or str(h.get("Modality", ""))

    _lib_cache[case] = {
        "case": case,
        "modality": modality,
        "series": len(series),
        "images": len(files)
    }

    return _lib_cache[case]
