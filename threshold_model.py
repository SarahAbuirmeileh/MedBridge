"""
Placeholder segmentation model: intensity threshold + largest connected component.

Contract (what the real nnU-Net/MONAI model must keep):
    segment_study(zip_bytes) -> dict with the JSON fields built at the bottom of this file.
Swap the body of `predict_mask` and bump MODEL_VERSION. Nothing else in MedBridge changes.
"""
import io
import os
import zipfile
from collections import defaultdict

import numpy as np
import pydicom
import highdicom as hd
from pydicom.sr.codedict import codes
from pydicom.sr.coding import Code
from scipy import ndimage

MODEL_NAME = "medbridge-threshold"
MODEL_VERSION = os.getenv("MODEL_VERSION", "0.1.0")
K_STD = float(os.getenv("THRESHOLD_K_STD", "2.0"))   # threshold = mean + K_STD * std of non-zero voxels


# ---------------------------------------------------------------- reading the study
def read_instances(zip_bytes: bytes):
    """Every readable DICOM image in the zip. Existing SEG objects are skipped so that a
    study which already holds our own output can be processed again without feeding it back in."""
    out = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        # get the name of all files inside the zip   
        for name in z.namelist():
            if name.endswith("/"):
                continue
            try:
                ds = pydicom.dcmread(io.BytesIO(z.read(name)))
            except Exception:
                continue  # not DICOM (e.g. a DICOMDIR text file)
            if getattr(ds, "Modality", "") == "SEG" or "PixelData" not in ds:
                # We do not want to process seg data
                continue
            out.append(ds)
    return out


def pick_series(instances):
    """Placeholder rule: the series with the most slices."""
    # Groups the DICOM instances according to their SeriesInstanceUID
    # creates a dictionary where each new key automatically gets an empty list as its value
    by_series = defaultdict(list)
    for ds in instances:
        by_series[ds.SeriesInstanceUID].append(ds)
        
    if not by_series:
        raise ValueError("no image series with pixel data in the study")
    return max(by_series.values(), key=len)


def sort_slices(series):
    """Order slices along the slice normal, using ImageOrientationPatient and ImagePositionPatient."""
    # InstanceNumber is an identifier used to distinguish instances. 
    # It is not a guaranteed measurement of the slice's physical position.
    
    # ImageOrientationPatient and ImagePositionPatient: 
    # These two DICOM attributes tell us where each image is located in physical space
    # and how it is oriented.
    
    #For every DICOM slice:
    # 1. Get its 3D physical position (ImagePositionPatient).
    # 2. Calculate the dot product between that position and the normal vector.
    # 3. Get a single number representing its position along the slice direction.
    
    iop = np.array(series[0].ImageOrientationPatient, dtype=float)
    
    # Calculates the normal vector perpendicular to the image plane.
    normal = np.cross(iop[:3], iop[3:])
    pos = np.array([
        float(np.dot(
            normal,
            np.array(ds.ImagePositionPatient, dtype=float)
        ))
        for ds in series
    ])
    order = np.argsort(pos)
    return [series[i] for i in order], pos[order]


def voxel_geometry(series, positions):
    """(voxel volume in mm3, warnings). Slice spacing comes from the positions, not SliceThickness,
    because the two disagree whenever slices are spaced or overlapping."""
    warnings = []
    row_mm, col_mm = (float(v) for v in series[0].PixelSpacing)
    if len(positions) < 2:
        raise ValueError("need at least 2 slices to compute a volume")
    
    gaps = np.diff(positions)
    spacing = float(np.median(gaps))
    if not np.allclose(gaps, spacing, rtol=0.02):
        warnings.append("non-uniform slice spacing; volume uses the median gap")
        
    return row_mm * col_mm * spacing, warnings


def to_volume(series):
    vol = []
    for ds in series:
        arr = ds.pixel_array.astype(np.float32)
        # Apply intensity rescaling
        arr = arr * float(getattr(ds, "RescaleSlope", 1)) + float(getattr(ds, "RescaleIntercept", 0))
        vol.append(arr)
    return np.stack(vol)                                   # (slices, rows, cols)


# ---------------------------------------------------------------- the placeholder "model"
def predict_mask(volume: np.ndarray) -> np.ndarray:
    nonzero = volume[volume > 0]
    if nonzero.size == 0:
        return np.zeros(volume.shape, dtype=bool)

    threshold = nonzero.mean() + K_STD * nonzero.std()
    mask = volume > threshold

    # Find connected components
    # identifies each separate group and assigns it a label, then keep just the largest contacted component
    labels, n = ndimage.label(
        mask,
        structure=np.ones((3, 3, 3))
    )
    if n == 0:
        return mask

    sizes = ndimage.sum(
        mask, labels, index=range(1, n + 1)
    )
    # return  a boolean mask that contains only the largest component
    return labels == (int(np.argmax(sizes)) + 1)



# ---------------------------------------------------------------- DICOM-SEG
def build_seg(series, mask):
    # Build a DICOM-SEG from the seg mask
    tumor = hd.seg.SegmentDescription(
        segment_number=1,
        segment_label="Tumor",
        segmented_property_category=Code("49755003", "SCT", "Morphologically Abnormal Structure"),
        segmented_property_type=Code("108369006", "SCT", "Neoplasm"),
        algorithm_type=hd.seg.SegmentAlgorithmTypeValues.AUTOMATIC,
        algorithm_identification=hd.AlgorithmIdentificationSequence(
            name=MODEL_NAME, version=MODEL_VERSION, family=codes.cid7162.ArtificialIntelligence),
    )
    seg = hd.seg.Segmentation(
        source_images=series,
        pixel_array=mask,
        segmentation_type=hd.seg.SegmentationTypeValues.BINARY,
        segment_descriptions=[tumor],
        series_instance_uid=hd.UID(),
        series_number=900,
        sop_instance_uid=hd.UID(),
        instance_number=1,
        manufacturer="MedBridge",
        manufacturer_model_name=MODEL_NAME,
        software_versions=MODEL_VERSION,
        device_serial_number="simulation",
    )
    buf = io.BytesIO()
    pydicom.dcmwrite(buf, seg)
    return seg, buf.getvalue()


# ---------------------------------------------------------------- entry point
def segment_study(zip_bytes: bytes) -> dict:
    series = pick_series(read_instances(zip_bytes))
    series, positions = sort_slices(series)
    
    voxel_mm3, warnings = voxel_geometry(series, positions)
    mask = predict_mask(to_volume(series))
    voxels = int(mask.sum())
    
    result = {
        "model": {"name": MODEL_NAME, "version": MODEL_VERSION, "kind": "placeholder-threshold"},
        "study_instance_uid": str(series[0].StudyInstanceUID),
        "source_series_uid": str(series[0].SeriesInstanceUID),
        "voxel_count": voxels,
        "voxel_volume_mm3": voxel_mm3,
        "volume_mm3": voxels * voxel_mm3,
        "volume_ml": voxels * voxel_mm3 / 1000.0,        # 1 mL = 1000 mm3 = 1 cm3
        "warnings": warnings,
        "seg_sop_instance_uid": None,
        "seg_dicom_base64": None,
    }
    
    if voxels == 0:
        result["warnings"].append("empty mask: no SEG object produced")
        return result
    
    import base64
    seg, data = build_seg(series, mask)
    result["seg_sop_instance_uid"] = str(seg.SOPInstanceUID)
    result["seg_dicom_base64"] = base64.b64encode(data).decode("ascii")
    
    return result
