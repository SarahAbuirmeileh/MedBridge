"""
Creates scan_library/demo_mr_brain and demo_ct_brain: small synthetic series (not real anatomy).
Your real library = any folder of .dcm files copied to scan_library/<case_name>/ (e.g. your BraTS-to-DICOM output).
"""
from pathlib import Path

import numpy as np
import pydicom
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

SOP = {"MR": "1.2.840.10008.5.1.4.1.1.4", "CT": "1.2.840.10008.5.1.4.1.1.2"}


def make_case(root: Path, name: str, modality: str, slices: int = 8, size: int = 64):
    out = root / name
    out.mkdir(parents=True, exist_ok=True)
    study, series, frame = generate_uid(), generate_uid(), generate_uid()
    yy, xx = np.mgrid[:size, :size]
    for i in range(slices):
        sop = generate_uid()
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = SOP[modality]
        meta.MediaStorageSOPInstanceUID = sop
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds = FileDataset(str(out / f"{i:03d}.dcm"), {}, file_meta=meta, preamble=b"\0" * 128)
        ds.SOPClassUID, ds.SOPInstanceUID = SOP[modality], sop
        ds.StudyInstanceUID, ds.SeriesInstanceUID, ds.FrameOfReferenceUID = study, series, frame
        ds.Modality = modality
        ds.PatientName, ds.PatientID = "Source^Case", "SRC-001"   # will be overwritten by the RIS
        ds.AccessionNumber = "SOURCE"                              # will be overwritten by the RIS
        ds.SeriesDescription = f"synthetic {modality}"
        ds.InstanceNumber, ds.SeriesNumber = i + 1, 1
        ds.ImagePositionPatient = [0, 0, float(i * 3)]
        ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        ds.PixelSpacing, ds.SliceThickness = [1.0, 1.0], 3.0
        r = (size / 3) * np.sin(np.pi * (i + 1) / (slices + 1))
        img = (((xx - size / 2) ** 2 + (yy - size / 2) ** 2) < r ** 2).astype(np.uint16) * 800 + 100
        ds.Rows, ds.Columns = size, size
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME2"
        ds.BitsAllocated = ds.BitsStored = 16
        ds.HighBit, ds.PixelRepresentation = 15, 0
        ds.PixelData = img.tobytes()
        ds.save_as(out / f"{i:03d}.dcm", enforce_file_format=True)


if __name__ == "__main__":
    root = Path(__file__).parent / "scan_library"
    make_case(root, "demo_mr_brain", "MR")
    make_case(root, "demo_ct_brain", "CT")
    print("created", root)
