# services/inference: nnU-Net BraTS service

Layout expected in `model/` (copy from the Kaggle output, folder `nnUNetTrainer_100epochs_save5__nnUNetPlans__3d_fullres`):

    model/dataset.json
    model/plans.json
    model/fold_0/checkpoint_final.pth

`dataset.json` and `plans.json` sit one level ABOVE `fold_0/` in the nnU-Net results folder, so downloading only `fold_0` is not enough.

Build and run:

    docker compose build --build-arg NNUNET_VERSION=<version from training> inference
    docker compose up inference
    curl localhost:8000/health        # 503 while loading, then {"model": ..., "version": ...}

Environment: MODEL_DIR, MODEL_NAME, MODEL_VERSION, FOLD, CHECKPOINT, USE_MIRRORING (default true, as in validation),
DEVICE (auto|cpu|cuda), TARGET_ORIENTATION (default LPS; confirm with tools/check_training_orientation.py).
