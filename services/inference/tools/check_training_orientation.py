"""Run once on ONE training NIfTI (e.g. BraTS20_Training_011_t1ce.nii) to confirm TARGET_ORIENTATION.
usage: python check_training_orientation.py path/to/file.nii[.gz]"""
import sys
import SimpleITK as sitk

img = sitk.ReadImage(sys.argv[1])
print("size", img.GetSize(), "spacing", img.GetSpacing())
print("orientation (ITK/DICOM letters):", sitk.DICOMOrientImageFilter.GetOrientationFromDirectionCosines(img.GetDirection()))
print("-> set TARGET_ORIENTATION to this value (service default is LPS)")
