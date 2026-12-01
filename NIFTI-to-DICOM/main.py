# Convert a NIfTI volume into a DICOM series (one file per slice).
# Output is meant to be dropped into scan_library/<case_name>/ for the RIS.

import os
import time
from glob import glob
from pathlib import Path

import pydicom
import SimpleITK as sitk
from pydicom.uid import generate_uid

SOP_CLASS = {
    "MR": "1.2.840.10008.5.1.4.1.1.4",  # MR Image Storage
    "CT": "1.2.840.10008.5.1.4.1.1.2",  # CT Image Storage
}


def write_slice(series_tag_values, img, i, out_dir):
    """Write slice i of a 3D image as one DICOM file."""
    sl = img[:, :, i]
    writer = sitk.ImageFileWriter()
    writer.KeepOriginalImageUIDOn()

    for k, v in series_tag_values:
        sl.SetMetaData(k, v)

    sl.SetMetaData("0008|0018", generate_uid())  # SOP Instance UID, unique per slice
    sl.SetMetaData("0008|0012", time.strftime("%Y%m%d"))  # Instance Creation Date
    sl.SetMetaData("0008|0013", time.strftime("%H%M%S"))  # Instance Creation Time
    sl.SetMetaData(
        "0020|0032",  # Image Position (Patient)
        "\\".join(map(str, img.TransformIndexToPhysicalPoint((0, 0, i)))),
    )
    sl.SetMetaData("0020|0013", str(i + 1))  # Instance Number, 1-based

    writer.SetFileName(os.path.join(out_dir, f"slice{i:04d}.dcm"))
    writer.Execute(sl)


def fix_modality_and_sop_class(dicom_dir, modality):
    """Force Modality and SOP Class UID in dataset and file meta, whatever the writer did."""
    for f in sorted(Path(dicom_dir).glob("*.dcm")):
        ds = pydicom.dcmread(f)
        ds.Modality = modality
        ds.SOPClassUID = SOP_CLASS[modality]
        ds.file_meta.MediaStorageSOPClassUID = SOP_CLASS[modality]
        ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
        ds.save_as(f)


def convert_nifti_into_dicom_1file(in_file, out_dir, modality="MR"):
    """
    in_file:  path to .nii or .nii.gz
    out_dir:  parent folder; a subfolder named after the file is created
    modality: "MR" or "CT" (BraTS is MR)
    """
    name = os.path.basename(in_file)
    for ext in (".nii.gz", ".nii"):
        if name.endswith(ext):
            name = name[: -len(ext)]
            break

    dicom_out = os.path.join(out_dir, name)
    os.makedirs(dicom_out, exist_ok=True)

    img = sitk.ReadImage(in_file)
    print("pixel type:", img.GetPixelIDTypeAsString())

    # 16-bit MONOCHROME2 needs an integer type. Only touch float volumes.
    if img.GetPixelID() in (sitk.sitkFloat32, sitk.sitkFloat64):
        img = sitk.Cast(sitk.Clamp(img, sitk.sitkFloat32, 0, 65535), sitk.sitkUInt16)

    d = img.GetDirection()
    now_t, now_d = time.strftime("%H%M%S"), time.strftime("%Y%m%d")

    series_tag_values = [
        ("0008|0060", modality),                 # Modality
        ("0008|0016", SOP_CLASS[modality]),      # SOP Class UID
        ("0008|0008", "DERIVED\\SECONDARY"),     # Image Type
        ("0008|0031", now_t),                    # Series Time
        ("0008|0021", now_d),                    # Series Date
        ("0008|103e", f"BraTS {modality}"),      # Series Description
        ("0010|0010", "Source^Case"),            # Patient Name (RIS overwrites)
        ("0010|0020", "SRC-001"),                # Patient ID (RIS overwrites)
        ("0008|0050", "SOURCE"),                 # Accession Number (RIS overwrites)
        ("0020|000d", generate_uid()),           # Study Instance UID
        ("0020|000e", generate_uid()),           # Series Instance UID
        ("0020|0052", generate_uid()),           # Frame of Reference UID
        ("0020|0011", "1"),                      # Series Number
        ("0018|0050", str(img.GetSpacing()[2])), # Slice Thickness
        ("0020|0037", "\\".join(map(str, (d[0], d[3], d[6], d[1], d[4], d[7])))),  # Image Orientation (Patient)
    ]

    for i in range(img.GetDepth()):
        write_slice(series_tag_values, img, i, dicom_out)

    fix_modality_and_sop_class(dicom_out, modality)
    print("wrote", img.GetDepth(), "slices to", dicom_out)
    return dicom_out


def convert_nifti_into_dicom_mfiles(nifti_dir, out_dir, modality="MR"):
    images = glob(os.path.join(nifti_dir, "*.nii.gz")) + glob(os.path.join(nifti_dir, "*.nii"))
    for image in images:
        convert_nifti_into_dicom_1file(image, out_dir, modality)


if __name__ == "__main__":
    input_path = "/home/sarah/Downloads/Datasets/brain_test_challenge/HGG/BraTS19_2013_2_1/BraTS19_2013_2_1_t2.nii"
    output_path = "/home/sarah/Projects_Research/Projects/MedBridge/services/simulators/RIS/scan_library"

    out = convert_nifti_into_dicom_1file(input_path, output_path, modality="MR")

    # Quick check
    files = sorted(Path(out).glob("*.dcm"))
    ds = pydicom.dcmread(files[0])
    print(ds.Modality, ds.SOPClassUID, ds.file_meta.MediaStorageSOPClassUID)
    uids = {pydicom.dcmread(f).SOPInstanceUID for f in files}
    print(len(uids), "unique SOP UIDs for", len(files), "files")