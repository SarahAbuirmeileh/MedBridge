#!/usr/bin/env python3
"""
nnU-Net v2 training/resume script for BraTS 2020 (Dataset137).

PIPELINE SCOPE
==============
This script configures nnU-Net, stages already-preprocessed data and a
checkpoint from Kaggle input storage into writable storage, registers a
small trainer variant, and runs fold 0 of the 3d_fullres configuration.

It does NOT convert raw BraTS files, run nnU-Net planning/preprocessing,
perform prediction, or calculate final validation metrics. Those are
separate pipeline stages. The preprocessed dataset must already exist.
The Colab notebook created it with 
`nnUNetv2_plan_and_preprocess -d 137 --verify_dataset_integrity -c 3d_fullres -np 2`
and backed it up as `preprocessed.tar` for transfer to Kaggle.

Install the same package version used for the experiment:
    pip install nnunetv2==2.8.1 nibabel SimpleITK

Optional environment variables:
    NNUNET_BASE          writable root for raw/preprocessed directories
    NNUNET_OUTPUT        writable root for nnUNet_results
    PREPROCESSED_SOURCE  exact Dataset137_BraTS2020 preprocessed directory
    CHECKPOINT_SOURCE    directory containing checkpoint_*.pth
    TRAIN_SECONDS        runtime limit; default is 10.5 hours

INTERVIEW SUMMARY
=================

"We used nnU-Net's default five-fold cross-validation strategy. It divides 
the dataset into five groups and trains five independent models, each using a
different group for validation. Due to GPU constraints, we trained only fold 0,
resulting in one trained model rather than five." 

Normally, when we create the model architecture ourselves using Python and
define the neural network layers, we also decide how to split the dataset into
training and validation data. For example, we might use 80% for training and 20%
for validation.

But here, in nnU-Net, the default is to use **5-fold cross-validation**. This
means nnU-Net divides the dataset into five groups and trains five separate
models.

The first model (fold 0) uses the first group for validation and the remaining
four groups for training. The second model (fold 1) uses the second group for
validation and the remaining four groups for training, and so on.

Each model is trained independently; they don't use the previously trained
models.

Finally, we have five trained models, one for each fold. However, in our
experiment, due to GPU time constraints, we trained only model 0 (fold 0) and
did not train the other four models.

combining the results of the 5 models -> ensembling

"We used nnU-Net v2 rather than implementing a 3D segmentation architecture
from scratch. The dataset had already been converted and preprocessed with
nnU-Net's planning pipeline. This script makes the Kaggle run resumable:
it configures nnU-Net paths, stages read-only inputs into writable storage,
and launches one 3D full-resolution fold. A custom trainer changes the
checkpoint interval to every five epochs."

KEY LIMITATIONS / TRADE-OFFS
============================
- One fold is a compute-budget choice, not a full five-fold evaluation.
  It does not measure fold-to-fold variability or provide a multi-fold
  ensemble.
- The 100-epoch trainer is a shortened schedule chosen for available GPU time.
- Resuming from a checkpoint restores training state, but a run resumed in a
  different session/environment is not guaranteed to be bit-for-bit identical.
- --npz saves validation probability maps. These can support ensembling or
  postprocessing selection, but cost extra storage. It is retained to match
  the notebook workflow and can be removed if not needed.
- The checkpoint is loaded with weights_only=False because nnU-Net stores
  more than model tensors. Only load checkpoint files from trusted sources.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import torch
from nnunetv2 import __version__ as nnunet_version


# 1. Experiment identity and runtime budget
# These IDs/names must agree with the dataset metadata, plans and checkpoint
# directory. 3d_fullres means nnU-Net's full-resolution 3D configuration.
DATASET_ID = 137
DATASET_NAME = "Dataset137_BraTS2020"
CONFIGURATION = "3d_fullres"
FOLD = 0
TRAINER_NAME = "nnUNetTrainer_100epochs_save5"
EXPECTED_NNUNET_VERSION = os.environ.get("EXPECTED_NNUNET_VERSION")

# Kaggle sessions have a finite lifetime. The timeout bounds this invocation;
# it does not intentionally remove checkpoints. A later session can resume.
TRAIN_SECONDS = int(float(os.environ.get("TRAIN_SECONDS", 10.5 * 60 * 60)))

# 2. nnU-Net directory layout
# nnU-Net uses separate roots for raw data, preprocessed data and results.
# Kaggle input mounts are read-only, so preprocessed data/checkpoints are
# copied into writable /kaggle/temp and /kaggle/working locations.
BASE_DIR = Path(os.environ.get("NNUNET_BASE", "/kaggle/temp/nnunet"))
OUTPUT_DIR = Path(os.environ.get("NNUNET_OUTPUT", "/kaggle/working/nnunet_brats"))
RAW_DIR = BASE_DIR / "nnUNet_raw"
PREPROCESSED_DIR = BASE_DIR / "nnUNet_preprocessed"
RESULTS_DIR = OUTPUT_DIR / "nnUNet_results"
DATASET_PREPROCESSED_DIR = PREPROCESSED_DIR / DATASET_NAME
FOLD_DIR = (
    RESULTS_DIR / DATASET_NAME
    / f"{TRAINER_NAME}__nnUNetPlans__{CONFIGURATION}" / f"fold_{FOLD}"
)

# Checkpoint roles: final is the end-of-run save, latest is the periodic
# resumable save, and best is selected according to the trainer's criterion.
CHECKPOINT_NAMES = (
    "checkpoint_final.pth", "checkpoint_latest.pth", "checkpoint_best.pth"
)


def configure_environment() -> None:
    """Set nnU-Net paths before invoking any nnU-Net command."""
    # Create local writable directories and expose their paths to nnU-Net.
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PREPROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["nnUNet_raw"] = str(RAW_DIR)
    os.environ["nnUNet_preprocessed"] = str(PREPROCESSED_DIR)
    os.environ["nnUNet_results"] = str(RESULTS_DIR)


def check_runtime() -> None:
    # Pinning/checking the version helps keep trainer APIs and checkpoint
    # behavior consistent with the environment used for the experiment.
    if EXPECTED_NNUNET_VERSION and nnunet_version != EXPECTED_NNUNET_VERSION:
        raise RuntimeError(
            f"Expected nnunetv2 {EXPECTED_NNUNET_VERSION}; found {nnunet_version}."
        )

    # This training run expects a CUDA GPU. Fail early instead of silently
    # running a potentially impractical CPU training job.
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU not detected. Select a GPU runtime.")

    # The notebook disabled nnU-Net compilation for older GPU architectures.
    # This is a runtime compatibility guard; it does not alter the model design.
    if torch.cuda.get_device_capability()[0] < 7:
        os.environ["nnUNet_compile"] = "0"

    print(f"nnunetv2: {nnunet_version}")
    print(f"GPU: {torch.cuda.get_device_name(0)}")


def find_preprocessed_dataset() -> Path:
    """Locate the existing nnU-Net preprocessed dataset."""
    # Use an explicit path if the Kaggle input folder has a custom name.
    explicit = os.environ.get("PREPROCESSED_SOURCE")
    if explicit:
        candidate = Path(explicit)
        if (candidate / "nnUNetPlans_3d_fullres").is_dir():
            return candidate
        raise FileNotFoundError(f"Invalid PREPROCESSED_SOURCE: {candidate}")

    # Otherwise search mounted Kaggle inputs for the expected 3D full-res plans.
    matches = [
        p for p in Path("/kaggle/input").glob(f"**/{DATASET_NAME}")
        if (p / "nnUNetPlans_3d_fullres").is_dir()
    ]
    if not matches:
        raise FileNotFoundError(
            f"Cannot find {DATASET_NAME}/nnUNetPlans_3d_fullres under /kaggle/input. "
            "Set PREPROCESSED_SOURCE to the dataset directory."
        )

    # This is a convenience heuristic if duplicate copies are attached.
    # For a controlled run, an explicit PREPROCESSED_SOURCE is less ambiguous.
    return max(matches, key=lambda p: len(list(p.iterdir())))


def restore_preprocessed_data() -> None:
    required = DATASET_PREPROCESSED_DIR / "nnUNetPlans_3d_fullres"

    # Reuse an existing local copy to avoid repeating a large copy operation.
    if required.is_dir():
        print(f"Using existing preprocessed data: {DATASET_PREPROCESSED_DIR}")
        return

    source = find_preprocessed_dataset()
    DATASET_PREPROCESSED_DIR.parent.mkdir(parents=True, exist_ok=True)

    # Copy from the read-only Kaggle input mount to writable scratch storage.
    if DATASET_PREPROCESSED_DIR.exists():
        shutil.rmtree(DATASET_PREPROCESSED_DIR)
    shutil.copytree(source, DATASET_PREPROCESSED_DIR)
    print(f"Copied preprocessed data from {source}")


def checkpoint_epoch(path: Path) -> int:
    # The checkpoint contains optimizer/scaler and other training state in
    # addition to model weights. Only deserialize checkpoints you trust.
    state = torch.load(path, map_location="cpu", weights_only=False)
    return int(state.get("current_epoch", -1))


def discover_checkpoint_folders() -> list[Path]:
    explicit = os.environ.get("CHECKPOINT_SOURCE")
    if explicit:
        folder = Path(explicit)
        if not folder.is_dir():
            raise FileNotFoundError(f"Invalid CHECKPOINT_SOURCE: {folder}")
        return [folder]

    # Find checkpoint files attached as Kaggle input datasets.
    folders: set[Path] = set()
    root = Path("/kaggle/input")
    if root.exists():
        for name in CHECKPOINT_NAMES:
            folders.update(p.parent for p in root.glob(f"**/{name}"))
    return sorted(folders)


def restore_latest_checkpoint() -> None:
    FOLD_DIR.mkdir(parents=True, exist_ok=True)

    # Never replace a checkpoint already staged in the writable output folder.
    if any((FOLD_DIR / name).is_file() for name in CHECKPOINT_NAMES):
        print(f"Working checkpoint already exists: {FOLD_DIR}")
        return

    candidates = []
    for folder in discover_checkpoint_folders():
        for name in CHECKPOINT_NAMES:
            path = folder / name
            if path.is_file():
                try:
                    candidates.append((checkpoint_epoch(path), folder, path))
                except Exception as exc:
                    print(f"Skipping unreadable checkpoint {path}: {exc}")

    if not candidates:
        print("No checkpoint found; training starts from epoch 0.")
        return

    # Compare current_epoch values; don't assume "best" or "final" is newest.
    epoch, source_folder, selected = max(candidates, key=lambda item: item[0])
    print(f"Restoring checkpoint at epoch {epoch}: {selected}")

    # Copy the selected checkpoint folder's files and relevant validation
    # artifacts into nnU-Net's expected trainer/configuration/fold directory.
    for item in source_folder.iterdir():
        destination = FOLD_DIR / item.name
        if item.is_file():
            shutil.copy2(item, destination)
        elif item.is_dir() and item.name in {"validation", "gt_niftis"}:
            shutil.copytree(item, destination, dirs_exist_ok=True)

    # nnU-Net's --c option expects checkpoint_latest.pth. If the most advanced
    # available file had another name, stage it under the expected name too.
    latest = FOLD_DIR / "checkpoint_latest.pth"
    if not latest.exists():
        shutil.copy2(selected, latest)


def install_custom_trainer() -> None:
    """Register the five-epoch checkpoint trainer in nnU-Net's trainer package."""
    import nnunetv2

    # Match the module location used in the Colab notebook. nnU-Net discovers
    # trainer classes from this package; keep the constructor signature explicit.
    trainer_dir = Path(nnunetv2.__path__[0]) / "training" / "nnUNetTrainer"
    trainer_file = trainer_dir / f"{TRAINER_NAME}.py"
    trainer_file.write_text(
        "from nnunetv2.training.nnUNetTrainer.variants.training_length."
        "nnUNetTrainer_Xepochs import nnUNetTrainer_100epochs\\n"
        "import torch\\n\\n"
        "class nnUNetTrainer_100epochs_save5(nnUNetTrainer_100epochs):\\n"
        "    def __init__(self, plans: dict, configuration: str, fold: int, "
        "dataset_json: dict, device: torch.device = torch.device('cuda')):\\n"
        "        super().__init__(plans, configuration, fold, dataset_json, device)\\n"
        "        self.save_every = 5\\n",
        encoding="utf-8",
    )


def run_training() -> None:
    # --npz saves validation probability maps. It was present in the notebook
    # and is retained for consistency; it can be removed if not needed.
    command = [
        "nnUNetv2_train", str(DATASET_ID), CONFIGURATION, str(FOLD),
        "-tr", TRAINER_NAME, "--npz",
    ]

    # --c tells nnU-Net to continue from checkpoint_latest.pth when available.
    if any((FOLD_DIR / name).is_file() for name in CHECKPOINT_NAMES):
        command.append("--c")

    print("Running:", " ".join(command))

    # Exit status 124 from GNU timeout means the session time budget expired.
    # The script treats that as an expected interruption, not a model failure.
    result = subprocess.run(
        ["timeout", "--signal=TERM", str(TRAIN_SECONDS), *command],
        check=False,
    )
    if result.returncode == 124:
        print("Training time limit reached; periodic checkpoints can be resumed.")
    elif result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, command)
    else:
        print("Training completed.")


def main() -> None:
    # Execution order: set paths, validate runtime, stage dataset, register
    # trainer, restore checkpoint, then launch the nnU-Net training command.
    configure_environment()
    check_runtime()
    restore_preprocessed_data()
    install_custom_trainer()
    restore_latest_checkpoint()
    run_training()


if __name__ == "__main__":
    main()
