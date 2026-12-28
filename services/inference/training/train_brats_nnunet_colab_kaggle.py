#!/usr/bin/env python3
"""Resume nnU-Net v2 BraTS 2020 training on Kaggle.

Requires nnunetv2==2.8.1 and an already converted/preprocessed
Dataset137_BraTS2020 dataset. Preprocessing was performed in Colab with `nnUNetv2_plan_and_preprocess -d 137 --verify_dataset_integrity -c 3d_fullres -np 2`, then transferred to Kaggle. This script does not repeat preprocessing,
prediction, or final evaluation.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import torch
from nnunetv2 import __version__ as nnunet_version

DATASET_ID = 137
DATASET_NAME = "Dataset137_BraTS2020"
CONFIGURATION = "3d_fullres"
FOLD = 0
TRAINER_NAME = "nnUNetTrainer_100epochs_save5"
EXPECTED_NNUNET_VERSION = os.environ.get("EXPECTED_NNUNET_VERSION")
TRAIN_SECONDS = int(float(os.environ.get("TRAIN_SECONDS", 10.5 * 60 * 60)))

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
CHECKPOINT_NAMES = (
    "checkpoint_final.pth", "checkpoint_latest.pth", "checkpoint_best.pth"
)


def configure_environment() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PREPROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["nnUNet_raw"] = str(RAW_DIR)
    os.environ["nnUNet_preprocessed"] = str(PREPROCESSED_DIR)
    os.environ["nnUNet_results"] = str(RESULTS_DIR)


def check_runtime() -> None:
    if EXPECTED_NNUNET_VERSION and nnunet_version != EXPECTED_NNUNET_VERSION:
        raise RuntimeError(
            f"Expected nnunetv2 {EXPECTED_NNUNET_VERSION}; found {nnunet_version}."
        )
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU not detected. Select a GPU runtime.")
    if torch.cuda.get_device_capability()[0] < 7:
        os.environ["nnUNet_compile"] = "0"
    print(f"nnunetv2: {nnunet_version}")
    print(f"GPU: {torch.cuda.get_device_name(0)}")


def find_preprocessed_dataset() -> Path:
    explicit = os.environ.get("PREPROCESSED_SOURCE")
    if explicit:
        candidate = Path(explicit)
        if (candidate / "nnUNetPlans_3d_fullres").is_dir():
            return candidate
        raise FileNotFoundError(f"Invalid PREPROCESSED_SOURCE: {candidate}")

    matches = [
        p for p in Path("/kaggle/input").glob(f"**/{DATASET_NAME}")
        if (p / "nnUNetPlans_3d_fullres").is_dir()
    ]
    if not matches:
        raise FileNotFoundError(
            f"Cannot find {DATASET_NAME}/nnUNetPlans_3d_fullres under /kaggle/input. "
            "Set PREPROCESSED_SOURCE to the dataset directory."
        )
    return max(matches, key=lambda p: len(list(p.iterdir())))


def restore_preprocessed_data() -> None:
    if (DATASET_PREPROCESSED_DIR / "nnUNetPlans_3d_fullres").is_dir():
        print(f"Using existing preprocessed data: {DATASET_PREPROCESSED_DIR}")
        return
    source = find_preprocessed_dataset()
    DATASET_PREPROCESSED_DIR.parent.mkdir(parents=True, exist_ok=True)
    if DATASET_PREPROCESSED_DIR.exists():
        shutil.rmtree(DATASET_PREPROCESSED_DIR)
    shutil.copytree(source, DATASET_PREPROCESSED_DIR)
    print(f"Copied preprocessed data from {source}")


def checkpoint_epoch(path: Path) -> int:
    # nnU-Net checkpoints contain full training state, not just model weights.
    state = torch.load(path, map_location="cpu", weights_only=False)
    return int(state.get("current_epoch", -1))


def discover_checkpoint_folders() -> list[Path]:
    explicit = os.environ.get("CHECKPOINT_SOURCE")
    if explicit:
        folder = Path(explicit)
        if not folder.is_dir():
            raise FileNotFoundError(f"Invalid CHECKPOINT_SOURCE: {folder}")
        return [folder]

    folders: set[Path] = set()
    root = Path("/kaggle/input")
    if root.exists():
        for name in CHECKPOINT_NAMES:
            folders.update(p.parent for p in root.glob(f"**/{name}"))
    return sorted(folders)


def restore_latest_checkpoint() -> None:
    FOLD_DIR.mkdir(parents=True, exist_ok=True)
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

    epoch, source_folder, selected = max(candidates, key=lambda item: item[0])
    print(f"Restoring checkpoint at epoch {epoch}: {selected}")
    for item in source_folder.iterdir():
        destination = FOLD_DIR / item.name
        if item.is_file():
            shutil.copy2(item, destination)
        elif item.is_dir() and item.name in {"validation", "gt_niftis"}:
            shutil.copytree(item, destination, dirs_exist_ok=True)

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
    command = [
        "nnUNetv2_train", str(DATASET_ID), CONFIGURATION, str(FOLD),
        "-tr", TRAINER_NAME, "--npz",
    ]
    if any((FOLD_DIR / name).is_file() for name in CHECKPOINT_NAMES):
        command.append("--c")

    print("Running:", " ".join(command))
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
    configure_environment()
    check_runtime()
    restore_preprocessed_data()
    install_custom_trainer()
    restore_latest_checkpoint()
    run_training()


if __name__ == "__main__":
    main()
