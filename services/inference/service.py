"""segment_study(zip_bytes) -> result dict in the shape MedBridge's workflow.py consumes."""
import base64
import os
import tempfile
import numpy as np
import SimpleITK as sitk
import dicom_io as dio

MODEL_DIR = os.environ.get("MODEL_DIR", "/model")
MODEL_NAME = os.environ.get("MODEL_NAME", "nnunetv2-brats2020-3d_fullres-fold0")
MODEL_VERSION = os.environ.get("MODEL_VERSION", "100ep")
FOLD = int(os.environ.get("FOLD", "0"))
CHECKPOINT = os.environ.get("CHECKPOINT", "checkpoint_final.pth")
USE_MIRRORING = os.environ.get("USE_MIRRORING", "true").lower() in ("1", "true", "yes")
DEVICE = os.environ.get("DEVICE", "auto")
# Orientation the model was trained on, in ITK/DICOM letters (as returned by sitk for the training NIfTI).
# BraTS NIfTI files read through SimpleITK are "LPS" 
TARGET_ORIENTATION = os.environ.get("TARGET_ORIENTATION", "LPS")

_model = None


def load_model():
    global _model
    from nnunet_model import NnUNetModel          # imported here so tests can run without nnunetv2
    _model = NnUNetModel(MODEL_DIR, fold=FOLD, checkpoint=CHECKPOINT, use_mirroring=USE_MIRRORING, device=DEVICE)
    print(f"[inference] model loaded on {_model.device}, channels: {_model.dataset_json['channel_names']}", flush=True)


def model_info() -> dict:
    return {"model": MODEL_NAME, 
            "version": MODEL_VERSION, 
            "status": "ok",
            "device": str(_model.device), 
            "channels": _model.dataset_json["channel_names"]}


def segment_study(zip_bytes: bytes) -> dict:
    warnings = []
    with tempfile.TemporaryDirectory() as tmp:
        src, work, out = (os.path.join(tmp, d) for d in ("src", "work", "out"))
        
        for d in (src, work, out):
            os.makedirs(d)
        dio.extract_zip(zip_bytes, src)
        series = dio.scan_series(src)
        
        if not series:
            raise dio.InputError("no usable DICOM image series found in the study")

        ds_json = _model.dataset_json
        uids = dio.match_channels(series, ds_json["channel_names"], warnings)

        # reference = T1ce if the model has it (that is the series the SEG will point to), else channel 0
        names = [dio.canon_sequence(ds_json["channel_names"][k]) for k in sorted(ds_json["channel_names"], key=int)]
        ref_pos = names.index("t1ce") if "t1ce" in names else 0
        ref_files = series[uids[ref_pos]]["files"]
        ref = dio.read_volume(ref_files)
        orig_code = dio.orientation_code(ref)

        channel_paths = []
        for i, uid in enumerate(uids):
            img = ref if i == ref_pos else dio.read_volume(series[uid]["files"])
            
            if not dio.same_grid(img, ref):
                warnings.append(f"channel {i} was resampled onto the reference grid")
                img = sitk.Resample(img, ref, sitk.Transform(), sitk.sitkLinear, 0.0, sitk.sitkFloat32)
           
            p = os.path.join(work, f"case_{i:04d}{_model.file_ending}")
            sitk.WriteImage(sitk.DICOMOrient(img, TARGET_ORIENTATION), p)
            channel_paths.append(p)

        pred = sitk.ReadImage(_model.predict(channel_paths, out))
        pred = sitk.DICOMOrient(pred, orig_code)               # back onto the DICOM slice grid
        labels = sitk.GetArrayFromImage(pred).astype(np.int32)  # (slices, rows, cols)
        
        if labels.shape != tuple(reversed(ref.GetSize())):
            raise RuntimeError(f"prediction grid {labels.shape} does not match source grid {ref.GetSize()}")

        voxel_ml = float(np.prod(ref.GetSpacing())) / 1000.0
        mask = labels > 0                                       # whole tumor = every non-zero class
        n = int(mask.sum())
        regions = {int(v): round(int((labels == v).sum()) * voxel_ml, 3) for v in np.unique(labels) if v != 0}
        
        if n == 0:
            warnings.append("no tumor voxels predicted")

        seg_bytes, seg_uid = dio.build_dicom_seg(labels, ref_files, dio.segment_names(ds_json), MODEL_NAME, MODEL_VERSION)

    return {
        "model": {"name": MODEL_NAME, "version": MODEL_VERSION},
        "volume_ml": n * voxel_ml,
        "voxel_count": n,
        "regions_ml": regions,                 # extra, ignored by workflow.py 
        "warnings": warnings,
        "seg_sop_instance_uid": seg_uid,
        "seg_dicom_base64": base64.b64encode(seg_bytes).decode() if seg_bytes else None,
    }
