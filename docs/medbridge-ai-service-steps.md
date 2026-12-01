# MedBridge AI service: nnU-Net brain tumor segmentation, step by step

Status of claims: items marked **[verified]** were checked against a source listed in the References. Items marked **[verify]** come from general knowledge and must be checked against the docs of the versions you install. Nothing here has been run.

---

## 0. Decisions (write these into `docs/decisions/`)

| Decision | Choice | Reason |
|---|---|---|
| Input | One MRI sequence per case: post-contrast T1 (T1c) | A published BraTS experiment found T1c-only models kept tumor-core performance close to the four-sequence model, while FLAIR-only failed (R1) **[verified]** |
| Target label | Tumor core (BraTS labels 1 and 4 merged) as one foreground class | T1c shows enhancing and necrotic tissue; edema needs FLAIR. Whole-tumor volume is out of scope. |
| Model | nnU-Net v2, `3d_fullres`, trained on all cases (`all` fold) plus a hold-out test set you keep aside | Fits a single-GPU budget; you still get an honest test number |
| Packaging | Docker image without weights; weights mounted as a volume | Small image, swappable models, easier licensing |
| Reported quantity | Tumor-core volume in mL | The FHIR `Observation` must say "tumor core", not "tumor" |

Known limits to state in the README: BraTS is skull-stripped, co-registered and resampled to 1 mm, so the model is only validated on that kind of input. Do not claim clinical generalization.

---

## 1. What a real brain tumor MRI study contains

The consensus Brain Tumor Imaging Protocol (BTIP) for glioma trials names these minimum sequences (R2) **[verified]**:

1. Pre-contrast 3D T1-weighted
2. Post-contrast 3D T1-weighted, parameter-matched to the pre-contrast scan
3. Axial 2D T2-weighted TSE
4. Axial 2D FLAIR
5. Axial 2D diffusion-weighted imaging (DWI)

So the protocol minimum is **5 sequences**. A real hospital exam usually has more series than that: localizers, derived maps such as ADC from DWI, extra planes of the post-contrast T1, sometimes SWI or perfusion. My estimate is roughly 6 to 12 series per study. **That range is not from a source** and varies by site and scanner. Ask the radiologists you visit through PCPCA what their brain tumor protocol looks like, which would give you a real number.

Consequence for MedBridge: **an order maps to a study, a study holds many series, and the model needs exactly one of them.** The pre-contrast and post-contrast 3D T1 look almost the same, so picking the wrong one fails silently. Series selection is therefore a real component, not a detail.

---

## 2. How this maps onto MedBridge

- The radiology simulator uploads **one study with four series** built from one BraTS case: T1, T1c, T2, FLAIR. Same `StudyInstanceUID` and `AccessionNumber`, different `SeriesInstanceUID`, `SeriesNumber` and `SeriesDescription`. This mirrors the real situation.
- The integration service keeps sending the whole study zip to `POST /v1/segment`. Your contract does not change.
- The inference service owns the question "which series do I need?". It selects the T1c series, runs nnU-Net, and returns the `SeriesInstanceUID` it used.
- That UID goes into the DICOM-SEG (referenced series) and into the FHIR `ImagingStudy.series` / `Provenance`.

---

## 3. Implementation phases

### Phase A: Data (T1c only)

- [ ] Obtain BraTS under its license and keep only the T1c file plus the segmentation per case. Check the data-use terms before you publish anything derived from it.
- [ ] Merge labels: BraTS 1 (necrotic/non-enhancing) and 4 (enhancing) become 1; everything else 0. Check the label numbering in the version you downloaded, since it changed between BraTS years **[verify]**.
- [ ] Build `Dataset501_BraTST1c/` with `imagesTr/<case>_0000.nii.gz`, `labelsTr/<case>.nii.gz`, and `dataset.json` containing `"channel_names": {"0": "T1c"}` and `"labels": {"background": 0, "tumor_core": 1}` **[verify exact fields in the dataset-format page of your nnU-Net version]**.
- [ ] Move 15 to 20 percent of cases to a separate test folder before training. Never touch them during training.
- [ ] If disk is tight, use a subset. The paper in R1 trained on 285 cases (3D U-Net, not nnU-Net).

**Done when:** `nnUNetv2_plan_and_preprocess -d 501 --verify_dataset_integrity` passes.

### Phase B: Training

- [ ] Set `nnUNet_raw`, `nnUNet_preprocessed`, `nnUNet_results`. Install PyTorch first, then `nnunetv2` (R3) **[verified]**.
- [ ] Smoke test: a handful of cases and very few epochs, only to prove the whole chain works. You can limit epochs through a custom trainer class, which is described in the nnU-Net docs **[verify]**.
- [ ] Full run: `nnUNetv2_train 501 3d_fullres all`.
- [ ] Predict the hold-out set with `nnUNetv2_predict ... -f all` and evaluate.
- [ ] Report Dice for tumor core **and** relative volume error in mL. Volume is what MedBridge sends to the hospital, so it is the number that matters.

**Done when:** a documented hold-out Dice and volume error exist, with the nnunetv2 and torch versions recorded.

### Phase C: Export the weights

- [ ] `nnUNetv2_export_model_to_zip` (check `-h` for the arguments) **[verified that the command exists, arguments verify]**.
- [ ] Store the zip in `models/`, compute its SHA-256, and write `model_card.json`: dataset ID, channel (`T1c`), label definition, nnunetv2 version, torch version, config (`3d_fullres`), fold (`all`), checksum, hold-out metrics.
- [ ] Test the install path from a clean environment: `nnUNetv2_install_pretrained_model_from_zip` (R3) **[verified]**.

### Phase D: Multi-series test data in the radiology simulator

- [ ] Extend your BraTS-to-DICOM code to write four series per case. Set `SeriesDescription` (for example `T1`, `T1c`, `T2`, `FLAIR`), distinct `SeriesNumber`, `Modality = MR`, shared `AccessionNumber` and `StudyInstanceUID`.
- [ ] Also write attributes the selector will use: `ContrastBolusAgent (0018,0010)` on the T1c series only, `MRAcquisitionType (0018,0023) = 3D` for the T1 family, `ImageType (0008,0008)` as ORIGINAL.
- [ ] Add one deliberately hard case: a study where T1c is missing, and one where two series both claim to be post-contrast.

### Phase E: The series selector (`services/inference/series_selector.py`)

Rules, in order, all configurable:

1. Group files by `SeriesInstanceUID`. Drop series that are not `Modality = MR`, have fewer slices than a minimum, or have `ImageType` containing DERIVED unless your config allows it.
2. Keep series that are 3D acquisitions and T1-like. The relevant tags are `ScanningSequence (0018,0020)`, `SequenceVariant (0018,0021)`, `MRAcquisitionType (0018,0023)`. No single tag says "T1", so combine them with a case-insensitive match on `SeriesDescription (0008,103E)`, which is free text and differs between sites **[verify each tag in the DICOM standard]**.
3. Require **positive evidence of contrast**: a non-empty `ContrastBolusAgent` or a description match such as `T1c`, `post`, `+C`, `CE`, `gad`. Absence of evidence means reject, never "assume it is post-contrast".
4. If several candidates remain, prefer the one with the finest, most isotropic spacing. If two are still tied, reject with a clear error.
5. If none remain, return HTTP 422 with reason code `NO_SUITABLE_SERIES`. The integration service already treats 422 as permanent, which is the correct behavior.

Return `selected_series_uid` and a short `selection_reason` in the response.

### Phase F: Inference pipeline (`services/inference/`)

- [ ] `dicom_to_nifti`: read the selected series with SimpleITK's series reader. Compute spacing from the geometry it returns, not from `SliceThickness`, because the two can disagree.
- [ ] `predictor`: start with `nnUNetv2_predict` through `subprocess`. Move to the Python predictor class only after you confirm its exact name and method signatures in the installed version (the docs list `nnunetv2.inference.predict_from_raw_data`) **[verify]**. Load the model once at startup, not per request.
- [ ] `postprocess`: decide how to treat multiple components. The placeholder kept the largest connected component. For a real model, removing small components under a size threshold is safer, because multifocal tumors exist. Document the choice.
- [ ] `volume`: voxel count times the product of the three spacings in mm, divided by 1000 for mL.
- [ ] `seg_builder`: your existing highdicom code, with the source images being the selected series only. Confirm that slice order of the mask matches the DICOM instances **[verify with a visual overlay in OHIF]**.
- [ ] Empty mask: return volume 0 and a normal 200 response with a flag `tumor_detected: false`. This is a valid result, not an error.
- [ ] Response includes `model_card` fields from Phase C.

### Phase G: Docker

Untested skeleton, to be checked and pinned:

```dockerfile
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 nnUNet_results=/models
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir nnunetv2 fastapi uvicorn python-multipart SimpleITK highdicom pydicom
RUN useradd -m app
USER app
WORKDIR /app
COPY --chown=app services/inference/ .
EXPOSE 8001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
```

```yaml
inference:
  build: { context: ., dockerfile: services/inference/Dockerfile }
  volumes: ["./models:/models:ro"]
  ports: ["8001:8001"]
```

- [ ] `/health` returns OK only after the model is loaded. Add a Docker `HEALTHCHECK` that calls it.
- [ ] Weights stay outside the image. Pin the base image and every package version.
- [ ] CPU first. GPU needs the NVIDIA Container Toolkit and a compose GPU reservation, so read Docker's current docs before adding it.
- [ ] Time one case on CPU. 3D nnU-Net on CPU can be slow, and your integration client has a 600 s timeout, so confirm it fits.
- [ ] Check image size with `docker images`. If disk is tight, `docker system prune` and avoid CUDA wheels.
- [ ] Whether inference needs `nnUNet_raw` and `nnUNet_preprocessed` set: test without them **[verify]**.

### Phase H: Integrate and test

Replace only the `model` module behind the existing interface. Automated tests:

| Case | Expected |
|---|---|
| Four-series study | T1c selected, result returned, correct `selected_series_uid` |
| T1c missing | 422 `NO_SUITABLE_SERIES`, order marked failed, no FHIR result |
| Two post-contrast candidates, tie | 422 with explanation |
| Healthy brain or empty mask | 200, volume 0, `tumor_detected: false` |
| Corrupt zip | 422 |
| Model weights absent | `/health` fails, container reports unhealthy |
| Same study twice | Existing duplicate protection prevents double processing |

Check the DICOM-SEG in OHIF through Orthanc DICOMweb.

### Phase I: Documentation

- [ ] `docs/decisions/` entries for every row of section 0.
- [ ] Model card and a limitations section (skull-stripped input, tumor core only, single sequence, no clinical validation).
- [ ] `conformance-statement.md`: what series the service accepts, how it chooses, what it rejects.
- [ ] Record all versions: nnunetv2, torch, Python, base image digest.

---

## 4. Order of work

1. Phase A and D in parallel (data, multi-series simulator).
2. Phase E and F with a **fake predictor** that returns a thresholded mask, so selection and plumbing are tested early.
3. Phase B smoke test, then Phase G, then plug the weak model into MedBridge.
4. Full training (B), export (C), swap the weights volume, rerun Phase H.

---

## 5. Open points to resolve

- Which GPU or cloud option you will use for training. It decides between `3d_fullres` on a subset and `2d`.
- Real hospital protocols near you (series count, naming, contrast tags). Replace the estimate in section 1 with what you observe.
- Whether OHIF shows your SEG alignment correctly for the selected series.

---

## References

- **R1** Frontiers in Radiology 2025, "Brain tumor segmentation using deep learning: high performance with minimized MRI data", DOI 10.3389/fradi.2025.1616293 (3D U-Net on BraTS, sequence-subset comparison). Read via PMC12281592.
- **R2** Ellingson BM et al., "Consensus recommendations for a standardized Brain Tumor Imaging Protocol in clinical trials", Neuro-Oncology 2015;17(9):1188-1198, DOI 10.1093/neuonc/nov095, PMID 26250565.
- **R3** nnU-Net v2 documentation and repository, https://github.com/MIC-DKFZ/nnUNet (installation instructions, command list including `nnUNetv2_install_pretrained_model_from_zip` and `nnUNetv2_export_model_to_zip`).
- Isensee F et al., nnU-Net, Nature Methods, 2021 (as listed in your project plan; confirm the full citation before using it).
- Bakas S et al., BraTS, arXiv:1811.02629 (as listed in your project plan; confirm before citing).
- Ellingson BM et al., brain metastases protocol (BTIP-BM), Neuro-Oncology 2020;22(6):757-772, DOI 10.1093/neuonc/noaa030, relevant only if you extend beyond glioma.
