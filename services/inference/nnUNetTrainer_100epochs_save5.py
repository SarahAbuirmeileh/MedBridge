import torch
from nnunetv2.training.nnUNetTrainer.variants.training_length.nnUNetTrainer_Xepochs import nnUNetTrainer_100epochs


class nnUNetTrainer_100epochs_save5(nnUNetTrainer_100epochs):
    """Same class as in the training notebook (cell 3b). The checkpoint stores this class name,
    so inference needs it importable from nnunetv2.training.nnUNetTrainer."""
    
    def __init__(self, plans: dict, configuration: str, fold: int, dataset_json: dict,
                 device: torch.device = torch.device('cuda')):
       
        super().__init__(plans, configuration, fold, dataset_json, device)
        self.save_every = 5
