"""DICOM study (zip) -> aligned channel volumes for nnU-Net, and label map -> multi-segment DICOM-SEG."""
import os
import re
import zipfile
import io
from collections import defaultdict

import numpy as np
import pydicom
import SimpleITK as sitk
import highdicom as hd
from pydicom.sr.coding import Code
from highdicom.seg import (Segmentation, SegmentDescription, SegmentationTypeValues,
                           SegmentAlgorithmTypeValues)

SEG_SOP_CLASS = "1.2.840.10008.5.1.4.1.1.66.4"
NON_IMAGE_MODALITIES = {"SEG", "SR", "KO", "PR", "REG", "RTSTRUCT"}


class InputError(Exception):
    """Permanent problem with the submitted study (MedBridge maps this to PermanentError)."""


# ------------------------------------------------------------------ reading
def extract_zip(zip_bytes: bytes, dest: str):
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            z.extractall(dest)
    except zipfile.BadZipFile:
        raise InputError("the uploaded study is not a valid zip file")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


_PATTERNS = [  
    ("flair", re.compile(r"flair$")),
    ("t1ce", re.compile(r"t1w?(ce|gd|gad|c|contrast|post|postcontrast|postgd)w?$")),
    ("t1", re.compile(r"t1[wn]?(native)?$")),
    ("t2", re.compile(r"t2w?$")),
]


def _match_end(text: str):
    for name, pat in _PATTERNS:
        if pat.search(text):
            return name
    return None


def canon_sequence(desc: str):
    """Map a series/channel name to t1 | t1ce | t2 | flair | None.
    Works with prefixes ('BraTS19_2013_2_1_t1ce'), separators ('T1 CE', 'T2-FLAIR') and model names ('T1w', 't1gd')."""
    
    low = (desc or "").lower()
    hit = _match_end(_norm(low))
    
    if hit:
        return hit
    tokens = [t for t in re.split(r"[^a-z0-9]+", low) if t]       # sequence name in the middle, e.g. BraTS_t1_001
    
    for i in range(len(tokens) - 1, -1, -1):
        hit = _match_end(tokens[i]) or (_match_end(tokens[i] + tokens[i + 1]) if i + 1 < len(tokens) else None)
        if hit:
            return hit
   
    return None


def scan_series(root: str) -> dict:
    """series_uid -> {'desc', 'files': [paths sorted along the slice normal]}. Skips SEG/SR etc. and duplicates."""
    
    series = defaultdict(dict)       # uid -> sop_uid -> (path, ds)
    for dirpath, _, names in os.walk(root):
        for name in names:
            p = os.path.join(dirpath, name)
            
            try:
                ds = pydicom.dcmread(p, stop_before_pixels=True)
            except Exception:
                continue
            
            if getattr(ds, "SOPClassUID", "") == SEG_SOP_CLASS or getattr(ds, "Modality", "") in NON_IMAGE_MODALITIES:
                continue
            
            if not all(hasattr(ds, t) for t in ("SeriesInstanceUID", "SOPInstanceUID", "ImagePositionPatient", "ImageOrientationPatient")):
                continue
            
            series[ds.SeriesInstanceUID][ds.SOPInstanceUID] = (p, ds)
    
    out = {}
    for uid, items in series.items():
        entries = list(items.values())
        iop = np.array(entries[0][1].ImageOrientationPatient, float)
        normal = np.cross(iop[:3], iop[3:])
        
        entries.sort(key=lambda e: float(np.dot(np.array(e[1].ImagePositionPatient, float), normal)))
        ds0 = entries[0][1]
        
        out[uid] = {"desc": str(getattr(ds0, "SeriesDescription", "") or getattr(ds0, "ProtocolName", "")),
                    "files": [e[0] for e in entries]}
    return out


def match_channels(series: dict, channel_names: dict, warnings: list) -> list:
    """Return series uids in nnU-Net channel order (0000, 0001, ...), matched by sequence type."""
    by_seq = defaultdict(list)
    for uid, s in series.items():
        c = canon_sequence(s["desc"])
        if c:
            by_seq[c].append(uid)
    
    order = []
    for idx in sorted(channel_names, key=int):
        want = canon_sequence(channel_names[idx])
        if want is None:
            raise InputError(f"cannot interpret model channel {idx} name '{channel_names[idx]}'")
        
        cands = by_seq.get(want, [])
        
        if not cands:
            found = sorted(s["desc"] or "<no description>" for s in series.values())
            raise InputError(f"no series for model channel {idx} ('{channel_names[idx]}'); series in study: {found}")
       
        if len(cands) > 1:
            cands.sort(key=lambda u: len(series[u]["files"]), reverse=True)
            warnings.append(f"{len(cands)} series match '{want}', using the one with most slices")
        order.append(cands[0])
    
    if len(set(order)) != len(order):
        raise InputError("the same series was matched to two channels")
    return order


def read_volume(files: list) -> sitk.Image:
    r = sitk.ImageSeriesReader()
    r.SetFileNames(files)
    
    return sitk.Cast(r.Execute(), sitk.sitkFloat32)


def same_grid(a: sitk.Image, b: sitk.Image) -> bool:
    
    return (a.GetSize() == b.GetSize()
            and np.allclose(a.GetSpacing(), b.GetSpacing(), atol=1e-3)
            and np.allclose(a.GetOrigin(), b.GetOrigin(), atol=1e-2)
            and np.allclose(a.GetDirection(), b.GetDirection(), atol=1e-4))


def orientation_code(img: sitk.Image) -> str:
    return sitk.DICOMOrientImageFilter.GetOrientationFromDirectionCosines(img.GetDirection())


# writing the SEG
def _sct(code, meaning):
    return Code(code, "SCT", meaning)


GENERIC_STRUCTURE = _sct("49755003", "Morphologically abnormal structure")
EDEMA = _sct("79654002", "Edema")
NEOPLASM = _sct("108369006", "Neoplasm")
NECROSIS = _sct("6574001", "Necrosis")

# Used when dataset.json defines region-based labels (BraTS: WT/TC/ET). nnU-Net then writes exclusive
# integer classes in regions_class_order: 1 = WT minus TC, 2 = TC minus ET, 3 = ET (check against your dataset.json).

DEFAULT_REGION_SEGMENTS = {
    1: ("Peritumoral edema", EDEMA),
    2: ("Necrotic / non-enhancing tumor core", GENERIC_STRUCTURE),
    3: ("Enhancing tumor", NEOPLASM),
}


def segment_names(dataset_json: dict) -> dict:
    """value -> (label, SCT code). Plain integer labels come from dataset.json, region labels use the default map."""
    labels = dataset_json.get("labels", {})
    
    if labels and all(isinstance(v, int) for v in labels.values()):
        out = {}
        
        for name, v in labels.items():
            if v == 0:
                continue
            ln = name.lower()
            code = EDEMA if "edema" in ln or "oedema" in ln else NECROSIS if "necro" in ln else \
                NEOPLASM if "enhanc" in ln and "non" not in ln else GENERIC_STRUCTURE
            out[v] = (name, code)
        
        return out
    return DEFAULT_REGION_SEGMENTS


def build_dicom_seg(label_array: np.ndarray, source_files: list, names: dict, model_name: str, model_version: str):
    """label_array: (n_slices, rows, cols) ints, slice order == source_files order. Returns (bytes, sop_uid)."""
    sources = [pydicom.dcmread(f) for f in source_files]
    present = [int(v) for v in np.unique(label_array) if v != 0]
    
    if not present:
        return None, None
    
    algo = hd.AlgorithmIdentificationSequence(
        name=model_name, 
        version=model_version, 
        family=_ai_family()
        )
    descs, remap = [], np.zeros(int(label_array.max()) + 1, dtype=np.uint8)
    
    for n, v in enumerate(present, start=1):
        label, code = names.get(v, (f"Label {v}", GENERIC_STRUCTURE))
        remap[v] = n
        
        descs.append(SegmentDescription(
            segment_number=n, segment_label=label,
            segmented_property_category=GENERIC_STRUCTURE, segmented_property_type=code,
            algorithm_type=SegmentAlgorithmTypeValues.AUTOMATIC, algorithm_identification=algo)
            )
    
    pixels = remap[label_array.astype(np.int64)]
    sop_uid = hd.UID()
    
    seg = Segmentation(
        source_images=sources, pixel_array=pixels,
        segmentation_type=SegmentationTypeValues.BINARY, segment_descriptions=descs,
        series_instance_uid=hd.UID(), series_number=900, sop_instance_uid=sop_uid, instance_number=1,
        manufacturer="MedBridge", manufacturer_model_name=model_name, software_versions=model_version,
        device_serial_number="0", series_description=f"AI tumor segmentation ({model_name})"
        )
    
    buf = io.BytesIO()
    seg.save_as(buf)
    return buf.getvalue(), str(sop_uid)


def _ai_family():
    
    from pydicom.sr.codedict import codes
    return codes.cid7162.ArtificialIntelligence
