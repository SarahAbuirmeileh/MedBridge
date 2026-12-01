"""Thin wrapper around nnUNetPredictor (API checked against nnunetv2 2.8.1: re-check if you use another version)."""
import os

import torch
from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor


class NnUNetModel:
    def __init__(self, model_dir: str, fold: int = 0, checkpoint: str = "checkpoint_final.pth",
                 use_mirroring: bool = True, device: str = "auto"):
        
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        
        self.device = torch.device(device)
        self.predictor = nnUNetPredictor(
            tile_step_size=0.5,
            use_gaussian=True, 
            use_mirroring=use_mirroring,
            perform_everything_on_device=(self.device.type == "cuda"),
            device=self.device, 
            verbose=False, 
            verbose_preprocessing=False, 
            allow_tqdm=False
        )
        
        self.predictor.initialize_from_trained_model_folder(
            model_dir, use_folds=(fold,), 
            checkpoint_name=checkpoint
            )
        
        self.dataset_json = self.predictor.dataset_json
        self.file_ending = self.dataset_json["file_ending"]

    def predict(self, channel_files: list, out_dir: str) -> str:
        """channel_files: paths in channel order (0000, 0001, ...). Returns the path of the label map."""
        out_trunc = os.path.join(out_dir, "pred")
        
        # sequential variant: no multiprocessing inside a web server worker
        self.predictor.predict_from_files_sequential([channel_files], [out_trunc], save_probabilities=False, overwrite=True)
        
        return out_trunc + self.file_ending
