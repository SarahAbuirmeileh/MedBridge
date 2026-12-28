# (This from cluade it starts at line ) My nnU-Net BraTS model: a study guide for explaining every step

# How We Trained the BraTS 2020 Model with nnU-Net v2

> **Purpose:** interview-preparation reference.

## 1. The task: what was the model learning?

We used the **BraTS 2020 brain-tumor MRI dataset** to train a model for **3D semantic segmentation**.



Each case contains four MRI modalities, which are four different types of MRI images of the same brain:

| Input channel | MRI modality |
|---|---|
| 0 | FLAIR |
| 1 | T1 |
| 2 | T1ce / T1gd |
| 3 | T2 |

The four images are provided together as the model's input. The corresponding segmentation mask is the **ground truth**: the reference answer showing which voxels belong to each tumor region.

BraTS originally uses label values `0`, `1`, `2`, and `4`. In our nnU-Net dataset definition, the tumor labels were remapped to consecutive values `1`, `2`, and `3` (so original label `4`, enhancing tumor, becomes `3`). We then defined three overlapping regions:

- **Whole Tumor (WT):** labels `[1, 2, 3]`
- **Tumor Core (TC):** labels `[2, 3]`
- **Enhancing Tumor (ET):** label `[3]`

## 2. What is nnU-Net, and why did we use it?

**nnU-Net** is a deep-learning framework designed for biomedical image segmentation. It uses a U-Net-based neural network, but it also automates many decisions that researchers would otherwise have to make manually.

For a new dataset, nnU-Net examines properties such as image dimensions, voxel spacing, and image intensities. It uses this information to configure the preprocessing, network, and training setup. This is why it is called a *self-configuring* framework.

A useful distinction:

- **U-Net** is the neural-network architecture family used to make segmentation predictions.
- **nnU-Net** is the framework that configures and manages a segmentation pipeline around a U-Net.

We used **nnU-Net v2 (version 2.8.1)** rather than designing all network layers and training procedures ourselves.

## 3. What does `3d_fullres` mean?

We selected the `3d_fullres` configuration.

- **3D** means the network processes 3D image patches, so it can learn spatial information across neighboring MRI slices.
- **Full resolution** means it uses the high-resolution version of the preprocessed images rather than first training on a downsampled, low-resolution version.

It does **not** mean that the entire MRI volume must fit into the GPU at once. nnU-Net trains on 3D patches (smaller 3D regions sampled from the volumes), which makes training practical with limited GPU memory.

## 4. Preparing the data before training

The training script we used in Kaggle did **not** prepare raw BraTS files. Data preparation was a separate earlier stage performed in Google Colab.

We first organized the cases in the nnU-Net dataset format, with the four MRI modalities and their segmentation masks. Then we ran:

```bash
nnUNetv2_plan_and_preprocess -d 137 --verify_dataset_integrity -c 3d_fullres -np 2
```

What the important arguments mean:

- `-d 137`: use dataset ID 137, which we named `Dataset137_BraTS2020`.
- `--verify_dataset_integrity`: ask nnU-Net to check that the dataset structure and files meet its expected requirements.
- `-c 3d_fullres`: prepare the data for the 3D full-resolution configuration.
- `-np 2`: use two preprocessing processes.

During planning, nnU-Net analyzes the dataset and creates a dataset fingerprint and experiment plans. It then preprocesses the cases according to those plans. The resulting preprocessed dataset is what the training command uses; training does not start directly from the original files.

We backed up the preprocessed data as `preprocessed.tar` and made it available to the Kaggle training environment.

**Important interview distinction:** planning and preprocessing happened before the training script. The Kaggle script restores the already-preprocessed data; it does not repeat this step.

## 5. How nnU-Net splits the data: five-fold cross-validation

nnU-Net's usual training strategy is **5-fold cross-validation**.

In simple terms, the dataset is divided into five groups. nnU-Net trains five separate models:

- Fold 0: trains on four groups and validates on the remaining group.
- Fold 1: uses a different group for validation.
- The same process continues through folds 2, 3, and 4.

Each fold is an independent training run. Fold 1 does not continue from fold 0; it trains its own model using its own training/validation split.

Our dataset contained **369 labeled cases**. For fold 0, the split was:

- **295 training cases:** used to teach the model.
- **74 validation cases:** held out from weight updates and used to assess the model on unseen cases during that fold's training/evaluation.

Why do this? It gives a more reliable view of how the model performs across different data splits. The predictions from the five fold models can also be combined in an **ensemble**.

### What we actually did

Because of GPU time limitations, we trained **fold 0 only**. We did not train folds 1–4, so we did not produce a five-model ensemble or measure variation across all five folds.

we used the fold-0 split from the five-fold strategy; we did not complete the full five-fold experiment.

## 6. How the model learns during training

At a high level, one training step works like this:

1. nnU-Net takes a 3D patch from the four MRI input channels.
2. The U-Net processes the patch and predicts tumor-region probabilities for its voxels.
3. The prediction is compared with the corresponding ground-truth segmentation mask.
4. A loss function measures the difference between prediction and ground truth.
5. Backpropagation calculates how the network's parameters contributed to the error.
6. The optimizer updates the parameters to reduce the loss.
7. This process repeats over many batches and epochs.

An **epoch** is one pass through the training dataset (in nnU-Net, the training process is organized around sampled batches/patches). More epochs give the model more opportunities to learn from the training data, although more epochs do not automatically guarantee better performance.

nnU-Net uses a segmentation training setup that includes Dice-based and cross-entropy loss components. In our region-based task, the model learns the WT, TC, and ET regions. The framework handles the detailed network and optimization implementation; our script does not manually define the individual neural-network layers.

## 7. Our actual Kaggle training workflow

The Kaggle script was designed to **resume training safely in a time-limited session**. Its main steps were:

### Step 1 — Configure nnU-Net folders

nnU-Net expects three main directories:

- `nnUNet_raw`: raw datasets.
- `nnUNet_preprocessed`: prepared data used for training.
- `nnUNet_results`: trained models, checkpoints, and results.

The script sets these paths through environment variables. In Kaggle, input datasets are mounted read-only, so the script copies the preprocessed data and checkpoint files into writable storage before training.

### Step 2 — Check the runtime

The script checks that:

- The installed nnU-Net version is compatible with the experiment (we used `nnunetv2==2.8.1`).
- A CUDA-enabled GPU is available.
- For older GPU architectures, nnU-Net compilation is disabled as a compatibility measure.

We used a GPU because 3D segmentation training is computationally demanding.

### Step 3 — Restore the preprocessed dataset

The script locates `Dataset137_BraTS2020` in the Kaggle input files and copies it into the writable `nnUNet_preprocessed` directory.

It checks for the `nnUNetPlans_3d_fullres` folder, which contains the prepared data and plans needed for this configuration.

### Step 4 — Restore the training checkpoint

A **checkpoint** is a saved training state. It contains the model weights and additional information needed to continue training, such as the optimizer state and the current epoch.

We had a checkpoint from an earlier training session (around epoch 38). The script searches for available checkpoint files, reads their saved epoch numbers, and selects the one with the highest `current_epoch`. It then places the selected checkpoint in the directory nnU-Net expects.

This is why the run can continue from previous progress instead of starting again from epoch 0.

### Step 5 — Register our custom trainer

We used a small custom trainer named:

```text
nnUNetTrainer_100epochs_save5
```

It inherits from nnU-Net's `nnUNetTrainer_100epochs` trainer. The change we made was:

```python
self.save_every = 5
```

This tells the trainer to save periodic checkpoints every five epochs. Frequent checkpoints are useful because Kaggle sessions have a time limit: if a session stops, we can continue from a recent saved state and avoid losing a large amount of training progress.

The custom trainer did not create a new network architecture. It mainly changed the checkpoint-saving interval while retaining the 100-epoch training schedule.

### Step 6 — Run the training command

The script builds and runs:

```bash
nnUNetv2_train 137 3d_fullres 0 \
    -tr nnUNetTrainer_100epochs_save5 \
    --npz \
    --c
```

Meaning of each part:

| Part | Meaning |
|---|---|
| `nnUNetv2_train` | Start nnU-Net v2 training. |
| `137` | BraTS 2020 dataset ID. |
| `3d_fullres` | Train the 3D full-resolution configuration. |
| `0` | Train fold 0. |
| `-tr ...` | Use our custom trainer. |
| `--npz` | Save validation probability maps in compressed `.npz` files. |
| `--c` | Continue training from an available checkpoint. |

The script also limits each Kaggle training invocation to approximately **10.5 hours**. If the time limit is reached, periodic checkpoints allow another session to resume training.

### Step 7 — Save the training outputs

The results are stored under the nnU-Net results directory, inside the dataset, trainer, configuration, and fold folders.

Important checkpoint names include:


- `checkpoint_best.pth`: the checkpoint selected by the trainer's best-model criterion.
- `checkpoint_final.pth`: the final checkpoint saved at the end of training.

The `.npz` files contain validation probability maps, not just the final hard segmentation masks. They can be useful for later model comparison or ensembling, but they require additional storage.

## 8. What was the final result, and what should we claim?

We completed the fold-0 training schedule of **100 epochs**. The later validation summary reported a mean Dice score of **0.8698** across the 74 fold-0 validation cases.

Dice measures the overlap between the predicted segmentation and the ground-truth segmentation. A score of 1 means perfect overlap; a score of 0 means no overlap. The reported mean should be described together with the evaluation setup and the region-wise metrics if those are being discussed.

Be precise about the scope:

- We trained one fold, not all five folds.
- The score is from the fold-0 validation set, not an independent external test set.
- `--npz` saves probability maps; it does not itself calculate or improve the Dice score.
- The training script manages training and checkpoint restoration. A separate validation/evaluation output is where we obtain the final reported metrics.

## 9. Interview questions to be ready for

**Q: Did you build the neural network architecture yourself?**  
A: No. We used nnU-Net v2, which configures a U-Net-based segmentation pipeline based on the dataset. We focused on preparing the BraTS dataset, configuring the experiment, managing checkpoint resumption, and running training.

**Q: What is the difference between nnU-Net and U-Net?**  
A: U-Net is the neural-network architecture. nnU-Net is a framework that configures and manages the segmentation pipeline using a U-Net-based architecture.

**Q: Why did you choose `3d_fullres`?**  
A: Our input is 3D MRI data, and we wanted the model to learn spatial relationships across slices while using the full-resolution preprocessed images.

**Q: Why did you train only fold 0?**  
A: GPU time was limited. We therefore trained one of the five cross-validation folds. This gave us one trained model, but not the full five-fold evaluation or ensemble.

**Q: What is a checkpoint, and why resume from it?**  
A: A checkpoint stores the model's training state. Resuming lets us continue from saved progress rather than restarting from epoch 0, which is important when compute sessions have time limits.

**Q: What did your custom trainer change?**  
A: It inherited from the 100-epoch nnU-Net trainer and changed periodic checkpoint saving to every five epochs. It did not introduce a new network architecture.

**Q: What is the difference between training and validation?**  
A: Training data contributes to model learning and weight updates. Validation data is held out from those updates and is used to assess how the model performs on cases it did not train on.

**Q: What does the Dice score tell you?**  
A: It measures overlap between the predicted segmentation and the ground truth. Higher Dice means better overlap, but it should be interpreted per tumor region and alongside the evaluation protocol.

## 10. One-minute explanation of our experiment

"We trained a 3D brain-tumor segmentation model using nnU-Net v2. Our dataset was BraTS 2020, with four MRI modalities—FLAIR, T1, T1ce, and T2—and segmentation masks defining whole tumor, tumor core, and enhancing tumor. We first converted and preprocessed the dataset using nnU-Net's planning and preprocessing pipeline for the `3d_fullres` configuration. We then trained the model in Kaggle. nnU-Net uses five-fold cross-validation by default, but because of GPU time limitations, we trained fold 0 only, using 295 cases for training and 74 for validation. We resumed from an existing checkpoint and used a small custom trainer based on the 100-epoch trainer, modified to save checkpoints every five epochs. The fold-0 training completed 100 epochs, and the later validation summary reported a mean Dice of 0.8698 across the 74 validation cases."

---
---


# My nnU-Net BraTS model: a study guide for explaining every step

Goal of this file: after reading it you can say what each step does, why it was done, and why that choice was made over the alternatives. It is built from your two notebooks (including the outputs saved inside them) and from the nnU-Net **2.8.1** source code, which is the version your notebook installed (`Version: 2.8.1` in the output).

## 0. Read this first

### How much to trust each statement

Every technical claim carries a tag, so you know what you can say with confidence.

| Tag | Meaning |
|---|---|
| `[src]` | I read it in the nnU-Net 2.8.1 source code today. |
| `[doc]` | It is stated in the nnU-Net GitHub documentation (`documentation/` folder). |
| `[paper]` | It comes from a paper I know but did not re-open today. Verify before quoting numbers. |
| `[check]` | I could not verify it from your files. A command in section 11 shows you how to check it on your own machine. |


### What your two notebooks are



**What is missing.** The Colab cells 4 to 7 (download BraTS, convert to nnU-Net format, plan and preprocess, back up) are not in these files. Section 4 explains what that stage must have produced. Open the Colab notebook and read those cells too, because an interviewer will ask about conversion first.

### The two sets of numbers you must not mix up

| Number | Source | What it really is |
|---|---|---|
| Dice 0.895 (whole tumor), 0.833 (tumor core), 0.802 (enhancing tumor) | Notebook B, cell 23 | Mean over **3** validation cases, using the **epoch-38** checkpoint (38 of 100 epochs). A sanity check, not a result. |
| Mean validation Dice 0.8698 | Your project notes | Final model, 100 epochs, **74** validation cases. |

In an interview quote the 74-case number, say which mean it is, and describe the 3-case numbers only as an early check.

---

## 1. The 90-second explanation

Rehearse this until it sounds like yours.

> I trained a 3D U-Net for brain tumor segmentation on BraTS 2020 (369 labeled cases, four MRI sequences per patient: FLAIR, T1, T1 with contrast, T2). I used nnU-Net v2, a framework that reads the dataset, then configures preprocessing, network size, patch size and training settings by rule. I trained the `3d_fullres` configuration on fold 0 of a 5-fold split (295 training cases, 74 validation), for 100 epochs. Training is region-based: the network predicts the three overlapping regions BraTS scores (whole tumor, tumor core, enhancing tumor) with a sigmoid output and a Dice plus binary cross-entropy loss. I trained on free GPUs, so the run started on Colab, died at epoch 38, and I resumed it on Kaggle from the checkpoint. The final model reached a mean validation Dice of 0.87 on the 74 held-out cases. I did not invent the architecture; my work was the data conversion, the resumable training setup, the evaluation, and the integration into MedBridge.

The last sentence is deliberate. Saying plainly what you built and what you used earns more trust than overclaiming, and interviewers test exactly that.

---

## 2. The problem

### 2.1 The data

Each BraTS 2020 case is one patient with four co-registered MRI volumes `[paper: R5, R6, R7]`:

- **FLAIR**: fluid is suppressed, so edema (swelling around the tumor) is bright.
- **T1**: basic anatomy.
- **T1ce** (called `T1gd` in your `dataset.json`): contrast agent leaks where the blood-brain barrier is broken, so active tumor lights up.
- **T2**: edema and tumor are bright.

Your preprocessed volumes are 240 x 240 x 155 voxels at 1 mm isotropic spacing. You can see this in notebook B, cell 24: the predicted label counts for case 011 add up to 8,928,000 voxels, which is exactly 240 x 240 x 155.

The raw BraTS labels are 0 (background), 1 (necrotic and non-enhancing core), 2 (edema) and 4 (enhancing tumor).

### 2.2 Why your labels look different in `dataset.json`

nnU-Net needs consecutive integers, so the official BraTS conversion script remaps `4 -> 3``. That gives:

| nnU-Net label | Meaning |
|---|---|
| 0 | background |
| 1 | edema |
| 2 | necrotic and non-enhancing tumor core |
| 3 | enhancing tumor |

Your `dataset.json` (printed in notebook B, cell 12) then defines **regions** instead of plain labels:

```
'whole tumor': [1, 2, 3]
'tumor core': [2, 3]
'enhancing tumor': [3]
```

These regions overlap. Whole tumor contains the tumor core, which contains the enhancing tumor. This is the format the nnU-Net docs prescribe for BraTS, together with an entry 

**Why regions instead of the four labels?** The challenge scores the three regions, not the individual labels, because those regions are what matters clinically. The nnU-Net authors reported that optimizing the overlapping regions directly gives better-scoring models than optimizing individual labels `[doc: region_based_training.md, which cites R4]`.

**Hard question you may get: "Why did you make the network predict overlapping regions? A voxel is only one tissue type."** Answer: the evaluation metric is defined on the regions, and a voxel of enhancing tumor really does belong to all three regions at once. Training on the regions puts the loss on exactly what is scored, and it shifts weight toward the small enhancing region, which a four-way softmax would underweight.

### 2.3 The metric: Dice

For a region, with TP, FP and FN counted in voxels:

```
Dice = 2 TP / (2 TP + FP + FN)
IoU  = TP / (TP + FP + FN)
```

Dice is 1 for a perfect overlap and 0 for none. nnU-Net's evaluator returns `NaN` when a region is empty in both prediction and reference (`tp + fp + fn == 0`), and the means ignore those cases `[src: evaluate_predictions.py]`. This matters for the enhancing tumor, because some low-grade gliomas have no enhancing tumor at all.

---

## 3. nnU-Net in one picture

nnU-Net is a framework that **configures itself** from the dataset `[paper: R1]`. It runs in three phases.

| Phase | Command | What happens | Where it is in your files |
|---|---|---|---|
| A. Plan and preprocess | `nnUNetv2_plan_and_preprocess` `[check: exact command in your Colab notebook]` | Reads the data, computes a "fingerprint" (image sizes, spacings, intensity statistics), applies rules to produce a plan, preprocesses the data | Inside your `preprocessed` Kaggle dataset: `dataset_fingerprint.json`, `nnUNetPlans.json`, `nnUNetPlans_3d_fullres/`, `gt_segmentations/` |
| B. Train | `nnUNetv2_train 137 3d_fullres 0 ...` | Trains one network on one fold | Notebook A, cell 15 |
| C. Predict | `nnUNetv2_predict ...` | Preprocesses new images the same way, runs the network over the whole volume, converts output back to labels | Notebook B, cell 21 |

### Why nnU-Net and not something else

The honest answer has three parts.

**1. It is a strong default, not a fashion choice.** nnU-Net won the BraTS 2020 segmentation task `[paper: R3, verify the exact ranking in the paper]`. A later study by the same group argued that carefully configured convolutional U-Nets still match or beat newer transformer and Mamba-based architectures in 3D medical segmentation `[paper: R14, verify]`.

**2. The configuration is where results come from.** Many published "better architectures" lose to a well-tuned U-Net because patch size, normalization, augmentation and training schedule differ, not because the architecture differs `[paper: R14]`. nnU-Net removes that variable.

**3. It is realistic for your constraints.** You have a free-tier GPU. nnU-Net plans for a fixed memory target (8 GB by default `[src: gpu_memory_target_in_gb = 8]`), so it runs on a T4.

**Alternatives and the honest trade-off:**

| Alternative | What it offers | Why not here |
|---|---|---|
| MONAI (own training script) | Flexible building blocks, many models (SegResNet, UNETR, SwinUNETR) `[paper: R16]` | You would have to make every configuration decision yourself, and a wrong decision costs more than the architecture gain. Good choice when you need custom logic. |
| Swin UNETR or other transformers | Global context through attention | More memory and compute, no consistent advantage over a tuned U-Net `[paper: R14]`. |
| 2D U-Net | Cheap | Loses 3D context. Tumors are 3D structures. |
| Writing your own 3D U-Net in PyTorch | Maximum learning | No tuned defaults, easy to under-train. Reasonable as a learning exercise, not as the strongest baseline. |

If asked "why not a transformer?" answer: *"A well-configured CNN is the strongest published baseline for this task, so I chose it as my reference. Transformers would be the comparison to run next."*

---

## 4. Preprocessing: what is in your `preprocessed` dataset


**What preprocessing does to every case** `[paper: R1; src for details]`:

1. **Crop to the nonzero region.** MRI volumes have a large black margin. Cropping shrinks what the network has to process.
2. **Resample to the target spacing.** The target is the median spacing of the dataset. BraTS is already 1 mm isotropic, so this changes almost nothing.
3. **Normalize intensities per case and per channel with z-scoring** (subtract the mean, divide by the standard deviation). nnU-Net picks z-score for any channel not named `CT`-for any non-CT modality `[doc: explanation_normalization.md]`. Your channel names (`FLAIR`, `T1w`, `T1gd`, `T2w`) therefore all get z-scoring.

**Why per-case z-scoring?** MRI intensities have no physical unit. The same tissue gives different numbers on different scanners and protocols, so absolute values would not transfer between cases. CT is different: Hounsfield units are physical, which is why CT gets a dataset-wide scheme.

**Whether the mean and standard deviation are computed inside the nonzero mask** is stored per channel as `use_mask_for_norm` in `nnUNetPlans.json` `[check]`.

**File format.** In 2.8.1 the default preprocessed format is Blosc2 `[src: default_preprocessor.py imports nnUNetDatasetBlosc2]`. The AI-written note in cell 8 of notebook A says nnU-Net "writes unpacked `.npy` files next to the `.npz` files". That describes the older NumPy dataset class. Look at the file extensions in your folder to see which applies to you `[check]`. Copying the data to writable scratch space is harmless either way.

**Alternative you can mention:** you could skip nnU-Net's cropping and normalization and do your own with SimpleITK or MONAI transforms. You would lose guaranteed consistency between training and inference, because nnU-Net stores the exact preprocessing parameters in the plans and reapplies them at prediction time.

---

## 5. Training internals

This is the section interviewers probe hardest. Every value below was read from the 2.8.1 trainer unless tagged otherwise.

### 5.1 The network

A **3D U-Net** `[paper: R8, R9]`: an encoder that halves the resolution and doubles the features at each stage, a decoder that reverses this, and skip connections that carry fine detail from encoder to decoder.

**Why instance normalization and not batch normalization?** The batch size is tiny (2 by default, see 5.2). Batch statistics from two samples are noisy, so batch norm behaves badly. Instance norm computes statistics per sample and does not depend on batch size `[paper: R1, R11]`.

**Why LeakyReLU?** It avoids the "dead unit" problem of ReLU. This is a convention from the nnU-Net authors, not something with a decisive proof behind it, so do not defend it more strongly than that.

### 5.2 Patches and batch size

A whole 3D volume with four channels does not fit in GPU memory together with the gradients of a deep network. So training uses **patches**: random 3D crops of fixed size. The planner picks the patch size from the median image shape and the memory target, and the batch size from what fits `[src: UNet_min_batch_size = 2; the planner caps the batch so that one iteration covers at most 5% of the dataset voxels]`.

Your exact patch size and batch size are in `nnUNetPlans.json` under `configurations > 3d_fullres` `[check]`. Section 11 gives a script that prints them.

**Foreground oversampling.** nnU-Net forces part of each batch to contain tumor, with `oversample_foreground_percent = 0.33` `[src]`. The implementation forces the *last* samples of the batch: sample `j` is forced foreground if `j >= round(batch_size * (1 - 0.33))` `[src: data_loader.py]`. With a batch size of 2, `round(2 * 0.67) = 1`, so 1 of 2 samples (50%, not 33%) is forced to contain foreground. This is a detail almost nobody knows, so it is a strong thing to say, but only if your plans really have batch size 2 `[check]`.

**Why oversample?** In BraTS the tumor is a small fraction of the volume. Without oversampling, many random patches would contain no tumor and the network would learn mostly background.

### 5.3 The loss

Because you train on regions, `_build_loss` selects `DC_and_BCE_loss` `[src]`:

```
loss = 1.0 * soft_Dice_loss + 1.0 * binary_cross_entropy
```

Both weights are 1 `[src: weight_ce=1, weight_dice=1]`. Settings: `do_bg=True`, `smooth=1e-5`.

- The final layer outputs **one channel per region** and applies a **sigmoid** at inference `[src: label_handling.py, inference_nonlin = torch.sigmoid if has_regions]`. Each region is an independent yes/no decision, which is what you need when regions overlap. A softmax would force the regions to compete, which is wrong for nested regions.
- For plain labels nnU-Net would use `DC_and_CE_loss` (softmax with cross-entropy) instead `[src]`.
- **Why Dice plus cross-entropy?** Cross-entropy gives stable gradients and is calibrated per voxel. Dice optimizes overlap directly and does not drown in the huge background class `[paper: R10 for soft Dice]`. Each fixes the other's weakness.
- `batch_dice` is set per configuration in the plans. For BraTS, which normally gets no low-resolution configuration, I expect `False` (Dice computed per sample) `[src: planner sets batch_dice False for 3d_fullres when no 3d_lowres is planned; check your plans]`.

**Deep supervision** `[paper: R12; src]`: the decoder produces outputs at several resolutions. The loss is computed at each, with weights `1, 1/2, 1/4, ...`, the lowest-resolution output dropped (weight 0), and the rest normalized to sum to 1. Why: it gives the deeper layers a direct gradient signal and speeds up learning. Only the full-resolution output is used at inference.

### 5.4 Optimizer and learning rate

- **SGD with Nesterov momentum 0.99**, initial learning rate **0.01**, weight decay **3e-5** `[src]`.
- **Poly learning-rate schedule:** `lr = 0.01 * (1 - epoch / num_epochs) ** 0.9` `[src: polylr.py]`.
- **Gradient clipping** at norm 12 `[src: clip_grad_norm_(..., 12)]`.

**Why SGD and not Adam?** nnU-Net's authors found SGD with a decaying learning rate generalizes well for segmentation, and it is part of their tuned recipe `[paper: R1]`. I do not have a controlled proof that Adam would be worse on BraTS, so say "this is the framework's tuned default" rather than "SGD is better".

**What the poly schedule means for your run.** The learning rate depends on `num_epochs`, which is 100 for your trainer `[src: nnUNetTrainer_100epochs]`:

| Epoch | Learning rate |
|---|---|
| 0 | 0.0100 |
| 38 | 0.0065 |
| 50 | 0.0054 |
| 90 | 0.0013 |
| 99 | 0.00016 |

(computed from the formula above). At epoch 38 the learning rate is still high, so that checkpoint has not gone through the low-rate phase where the network settles. That is exactly why the epoch-38 Dice (3 cases) is expected to be below the final model.

### 5.5 Data augmentation

Applied on the fly to every patch `[src: get_training_transforms]`:

| Transform | Probability or range |
|---|---|
| Rotation | applied with p = 0.2 |
| Scaling | p = 0.2, factor 0.7 to 1.4 |
| Gaussian noise | p = 0.1 |
| Gaussian blur | p = 0.2 |
| Brightness | p = 0.15 |
| Contrast | p = 0.15, range 0.75 to 1.25 |
| Simulated low resolution | p = 0.25 |
| Gamma | applied with some probability |
| Mirroring | along all three axes `[src: mirror_axes = (0, 1, 2)]` |

For isotropic 3D patches the rotation range is plus or minus 30 degrees `[src: configure_rotation_dummyDA_mirroring_and_inital_patch_size]`.

**Why so much augmentation?** 295 training cases is small. Augmentation makes each patch look different on every visit, which fights overfitting.

### 5.6 Mixed precision and compile

- **Automatic mixed precision** through `torch.autocast` and a `GradScaler` `[src]`: the forward pass runs in half precision where safe, the gradients are scaled to avoid underflow. Benefit: less memory and faster on the T4's tensor cores `[paper: R13]`.
- **`torch.compile`** is on by default in recent versions `[src: _do_i_compile, "new default: compile is enabled"]`. Notebook cell 6 disables it for GPUs with compute capability below 7 (the P100), because Triton needs 7.0 or higher. The notebook itself flags this as unverified, so repeat that caveat if asked.

### 5.7 What "an epoch" means here

In nnU-Net an epoch is **250 training iterations** and **50 validation iterations** `[src]`. It is not one pass over the dataset.

Budget for your run:

```
100 epochs x 250 iterations x batch size 2 = 50,000 patches
50,000 / 295 training cases ~ 170 patches per case
```

That is correct if the batch size is 2 `[check]`. The default of 1000 epochs would be 10 times more. The epoch time in your logs is about 442 to 570 seconds, so 100 epochs is roughly 12.8 hours of pure compute at 460 s each.

### 5.8 Validation during training, "pseudo Dice", and what "best" means

After each epoch nnU-Net runs 50 validation iterations on random **patches** from the validation cases and computes a Dice from the summed TP, FP and FN `[src: on_validation_epoch_end]`. This is called **pseudo Dice** because it is computed on patches, not on full volumes, so it is not the number you would report.

nnU-Net also keeps an **exponential moving average** of the mean pseudo Dice: `ema = 0.9 * previous + 0.1 * new` `[src: nnunet_logger.py]`. When the EMA reaches a new maximum, it saves `checkpoint_best.pth`.

Consequences you should know:

- `checkpoint_best` is selected by a noisy proxy, not by full-volume Dice.
- By default, final validation and normal prediction use `checkpoint_final.pth` (the last epoch). With a decaying learning rate the last epoch is usually the best or close to it.
- In notebook B you predicted with `-chk checkpoint_best.pth`, because at epoch 38 no final checkpoint existed.

**Checkpoint rules** `[src: on_epoch_end]`:

- `checkpoint_latest.pth` is written every `save_every` epochs (50 by default, 5 in your custom trainer).
- `checkpoint_best.pth` is written whenever the EMA pseudo Dice improves.
- `checkpoint_final.pth` is written at the end.

This explains your cell 11 output exactly: best had 38 finished epochs, latest had 35, because 35 is the last multiple of 5 before 38.

A checkpoint stores network weights, optimizer state, scaler state, the training log, the best EMA value and `current_epoch` (number of finished epochs) `[src: save_checkpoint]`.

### 5.9 The validation split

`do_split` builds 5 folds using `KFold(n_splits=5, shuffle=True, random_state=12345)` over the **sorted** case identifiers, and saves them in `splits_final.json` `[src: generate_crossval_split, do_split]`. Fold 0 gives 295 training and 74 validation cases from your 369.

Notebook B cells 15 to 17 rebuild that split with the same call. I compared your code against the 2.8.1 source and it matches. The only remaining risk is that identifiers sort differently than the file names, which is unlikely. The definitive proof is to open the `splits_final.json` that Colab created in its preprocessed folder and compare the validation list `[check]`. Do this once. It protects you from the worst possible question: "are you sure you evaluated on held-out cases?"

### 5.10 Why only fold 0 and only 100 epochs

State these as constraints plus consequences, not as defects.

- **One fold** gives one model and one 74-case estimate. Five folds would give five models, a cross-validated estimate over all 369 cases, and an ensemble. You were limited by free GPU time. Cost: no variance estimate across folds, no ensemble gain.
- **100 epochs** instead of 1000. Same reason. The poly schedule adapts to the shorter length (the learning rate still decays to near zero by epoch 100), so the model is trained to a proper endpoint, just with less total optimization. Cost: probably a few Dice points below a full run `[check: I have no number for this; compare with R3 and with your own curves]`.

---

## 6. The notebooks, cell by cell

For each step: what it does, why, and the alternative.

Cell numbers below are the 0-based positions in each file, not the numbered headings in the markdown cells (those say 3, 3b, 8, 9, 10 and so on).

### 6.1 Notebook A (`nnunet-brats.ipynb`), training

| Cell | What it does | Why | Alternative |
|---|---|---|---|
| 2 | `nvidia-smi`, checks CUDA | Confirms a GPU exists before spending hours. Output shows two Tesla T4 GPUs with 15 GB each. | none needed |
| 4 | `pip install nnunetv2 nibabel SimpleITK`, prints version | Kaggle sessions start empty, so the install repeats every time. Version printed so you can compare with Colab (2.8.1). | Pin it: `nnunetv2==2.8.1`. Unpinned installs can change behavior between sessions, so pinning is the better practice. |
| 6 | Sets paths, environment variables, `TRAIN_SECONDS`, defines `ckpt_epoch` | nnU-Net finds everything through three environment variables: `nnUNet_raw`, `nnUNet_preprocessed`, `nnUNet_results`. Scratch space (`/kaggle/temp`) holds data, `/kaggle/working` holds results because Kaggle keeps that folder when you save a version. | none, the three variables are mandatory |
| 6 (compile line) | Disables `torch.compile` on GPUs with capability below 7 | P100 compatibility | Always leave on for T4 |
| 8 | Writes a subclass `nnUNetTrainer_100epochs_save5` into the installed package | Two changes in one: 100 epochs (inherited) and checkpoints every 5 epochs (`save_every = 5`). The default every-50 would have lost almost an entire Colab session. | Edit `save_every` through a config option (none exists in this version `[check]`). Subclassing is the normal nnU-Net extension mechanism `[doc: extending_nnunet.md]`. |
| 8 (explicit signature) | `__init__` lists its parameters instead of `*args, **kwargs` | The base class records the init arguments by reading the subclass signature and looking each name up in `locals()`, so `*args` raises `KeyError: 'args'` `[src: nnUNetTrainer.__init__ builds my_init_kwargs this way, as the notebook says]` | none |
| 9 (first) | `pip show nnunetv2` | Leftover check | delete it |
| 11 | Copies preprocessed data from the read-only input dataset to `/kaggle/temp` | `/kaggle/input` is read-only and nnU-Net may write beside the data | train directly from input if the format needs no writes |
| 13 | Picks the most advanced checkpoint among all attached inputs and copies it into the results folder. If `checkpoint_best` is further ahead than `checkpoint_latest`, it overwrites `latest` with it. | In 2.8.1, `--c` loads `final`, then `latest`, then `best`, **in that order**, and does not compare epochs `[src: maybe_load_checkpoint]`. The current GitHub docs say it takes whichever has more finished epochs `[doc: how_to_use_nnunet.md]`. The two disagree, so your cell is the safe move: it forces the right file to be named `latest`. | Upgrade nnU-Net and rely on the docs. Unverified, so your approach is safer. |
| 15 | Resumes with `--c` if any checkpoint exists, under `timeout $TRAIN_SECONDS` | `--c` continues training. `timeout` ends the run before Kaggle's session cap (10.5 h of 12 h) so the notebook can save outputs. | Run unlimited and risk losing the output. |
| 15 (`--npz`) | Saves softmax or sigmoid outputs of the final validation | Needed only for `nnUNetv2_find_best_configuration` and ensembling `[doc: how_to_use_nnunet.md]`. You train a single configuration and fold, so it is not needed. It costs disk space. Say this honestly. | Drop the flag. |
| 17 | `nnUNetv2_predict ...` | Predicts a folder of cases | see 6.2 |
| 19 | `nnUNetv2_evaluate_folder` | Computes Dice, IoU, TP, FP, FN, TN per case and region | see 6.2 |
| 21 | Zips `fold_0` for moving back to Colab | Portability | none |

**Resume correctness.** When training resumes, the learning rate is recomputed from `current_epoch` at the start of each epoch `[src: on_train_epoch_start calls lr_scheduler.step(current_epoch)]`, and the checkpoint restores weights, optimizer momentum and the gradient scaler. So the optimization trajectory continues properly. It is not bit-for-bit identical to an uninterrupted run, because random number generator and data-loader states are not restored `[check: I did not find code that restores them]`. A hard question like "does your resume change the result?" gets this answer.

**Colab to Kaggle.** The folder name `nnUNetTrainer_100epochs_save5__nnUNetPlans__3d_fullres` encodes trainer, plans and configuration. Keeping the same names is what lets checkpoints move between platforms unchanged.

### 6.2 Notebook B (`nnunet-brats__1_.ipynb`), prediction session (cells 9 to 27)

| Cell | What it does | Why |
|---|---|---|
| 9 | Copies model folder from a previous notebook output if missing; prints `channel_names` and `labels` | Verifies the model's input channel order and region definition. |
| 10, 11 | Lists inputs, checkpoint sizes, and the epoch stored in each checkpoint | Found that `best` = epoch 38, `latest` = epoch 35. |
| 12 | Builds the model folder by hand: copies `dataset.json`, `nnUNetPlans.json` (renamed `plans.json`), `dataset_fingerprint.json` and `checkpoint_best.pth` | `nnUNetv2_predict` expects a results folder with exactly these files. You assembled it without retraining. |
| 13 | Counts `*_flair.nii*` files: 494 | 369 training + 125 validation cases (the validation cases have no labels). |
| 15 to 17 | Rebuilds fold 0's validation list with `KFold(5, shuffle=True, random_state=12345)` over sorted names | Reproduces nnU-Net's split without `splits_final.json` (see 5.9). Output: 369 cases, 74 validation. Cell 17 handles `.nii` vs `.nii.gz` names. |
| 20 | Maps `channel_names` to file suffixes, copies the 3 chosen cases to `CASE_000X.nii.gz` names | nnU-Net requires `<case>_<channel:04d>.nii.gz`. Channel order must match training: FLAIR=0000, T1=0001, T1ce=0002, T2=0003. Building the mapping from `dataset.json` instead of hard-coding it removes the biggest silent failure mode: swapped channels would give plausible-looking garbage. |
| 21 | `nnUNetv2_predict -i ... -o ... -d 137 -c 3d_fullres -tr nnUNetTrainer_100epochs_save5 -p nnUNetPlans -f 0 -chk checkpoint_best.pth -device cuda` | Runs inference (flags explained in section 7). |
| 22, 23 | `nnUNetv2_evaluate_folder`, then reads `summary.json` | Produces the Dice table. |
| 24 | Plots prediction vs ground truth on the slice with the most tumor | Visual check. The label counts confirm the model predicts all three nnU-Net labels. |
| 25, 26 | Zips predictions, copies the originals plus ground truth plus prediction per case | Export for viewing in an external viewer (and, I assume, for MedBridge testing). |

The three validation cases are the **first three** of the 74 (`val_cases[:3]`, cell 17), not a random sample. That is one more reason the 3-case numbers are only a sanity check.

---

## 7. Inference: what `nnUNetv2_predict` does

The command in notebook B, cell 21:

```
nnUNetv2_predict -i IN_DIR -o OUT_PRED -d 137 -c 3d_fullres \
  -tr nnUNetTrainer_100epochs_save5 -p nnUNetPlans -f 0 \
  -chk checkpoint_best.pth -device cuda
```

| Flag | Meaning |
|---|---|
| `-i`, `-o` | input folder (files named `CASE_0000.nii.gz` ... `CASE_0003.nii.gz`), output folder |
| `-d 137` | dataset ID, so nnU-Net finds `Dataset137_BraTS2020` in the results folder. 137 is the ID used by nnU-Net's own BraTS 2021 conversion script `[src: Dataset137_BraTS21.py]`, which is probably where you got it. |
| `-c 3d_fullres` | the configuration |
| `-tr`, `-p` | trainer class name and plans name; together with `-c` they form the model folder name |
| `-f 0` | use the model trained on fold 0 (a list of folds would ensemble them) |
| `-chk` | which checkpoint to load. The default is `checkpoint_final.pth`. |
| `-device cuda` | run on the GPU |

**What happens inside** `[src: predict_from_raw_data.py; paper: R1]`:

1. **Same preprocessing as training**: crop, resample, z-score, using the stored plans.
2. **Sliding window.** The cropped volume is larger than one training patch, so the network runs on overlapping patches. The default step is **0.5 of the patch size** (50% overlap) `[src: tile_step_size = 0.5]`. The progress bar `8/8` in your output means this case needed 8 windows.
3. **Gaussian weighting** (`use_gaussian=True`): predictions near the centre of a patch count more than predictions at its edge, because the network is less reliable near borders. This avoids visible seams.
4. **Mirroring test-time augmentation** (`use_mirroring=True`): each window is predicted on the original and on flipped versions, and the outputs are averaged. It costs several times more compute for a small, consistent gain. `--disable_tta` turns it off.
5. **Sigmoid, then threshold.** For region-based models the logits go through a sigmoid `[src: inference_nonlin]` and each region is thresholded.
6. **Regions back to labels.** `regions_class_order` decides the order in which labels are written: whole tumor first (label 1), then tumor core overwrites with label 2, then enhancing tumor overwrites with label 3 `[doc: region_based_training.md]`. This is why the output is a normal integer label map, even though the network predicted overlapping regions.
7. **Resample back** to the geometry of the input image and write NIfTI.

Timing from your output: 6 to 11 seconds per case on a T4.

**Label numbering warning.** Your predictions use nnU-Net numbering (1 edema, 2 core, 3 enhancing). The original BraTS convention is 1 core, 2 edema, 4 enhancing. If a BraTS tool or a viewer expects the original numbers you must convert back, as `convert_labels_back_to_BraTS` does in `Dataset137_BraTS21.py` `[src]`. This matters for MedBridge when you build the DICOM-SEG segments.

---

## 8. Reading your results correctly

Notebook B, cell 23 (3 cases, epoch-38 checkpoint):

| Region (nnU-Net key) | Dice | IoU | TP | FP | FN |
|---|---|---|---|---|---|
| Whole tumor `(1, 2, 3)` | 0.895 | 0.811 | 38,653 | 3,477 | 5,006 |
| Tumor core `(2, 3)` | 0.833 | 0.717 | 32,412 | 6,674 | 5,366 |
| Enhancing tumor `(3,)` | 0.802 | 0.669 | 6,096 | 1,916 | 1,091 |

All values are means over the 3 cases. TN is about 8.88 million, because the volume has 8,928,000 voxels and almost all are background. This is why accuracy is useless here, and why Dice is used.

**Things worth saying out loud:**

- **Dice of the mean counts is not the mean of the Dice values.** From the table, `2*TP / (2*TP + FP + FN)` gives 0.901 for whole tumor and 0.843 for tumor core, but the mean of per-case Dice is 0.895 and 0.833. The two differ because the evaluator averages per-case Dice scores, which weights a small tumor as much as a large one. Enhancing tumor matches (0.802 vs 0.802). Knowing this shows you understand what the number is.
- **Where the errors are.** Whole tumor has more false negatives than false positives (under-segmentation). Tumor core and enhancing tumor have more false positives (over-segmentation).
- **Enhancing tumor is the lowest, and that is expected.** It is the smallest region (about 7,187 reference voxels on average here, about 7 mL at 1 mm³ per voxel), so a few misplaced voxels move Dice a lot, and its boundary depends on contrast uptake, which is ambiguous.
- **Volume.** With 1 mm isotropic voxels, reference whole tumor is about 43,659 voxels, or about 43.7 mL. In MedBridge the tumor volume is `voxel count x voxel volume`, where voxel volume comes from the image spacing (never assume 1 mm in production code).
- **Three cases prove nothing statistical.** There is no confidence interval, and the cases are the first three of the 74, not a random sample.

**What a proper evaluation would add** `[paper: R15 for metric selection]`:

1. The full 74-case `summary.json` with per-case values, shown as box plots, not only the mean.
2. A boundary metric such as the 95th percentile Hausdorff distance, which BraTS also reports `[paper: R5, R7]`. Dice alone ignores how far errors are from the true boundary.
3. A confidence interval across cases (bootstrap).
4. An external test set from a different institution. Your 74 cases come from the same BraTS pool as the training cases.
5. Evaluation on the 125 unlabeled BraTS validation cases through the challenge's online platform. I do not know whether the BraTS 2020 portal still accepts submissions, so check before you say you can `[check]`.

---

## 9. The weak points an interviewer will find, and honest answers

Strong candidates raise these first. Nobody penalizes a limitation you name before they find it.

| Weak point | What to say |
|---|---|
| "You didn't write the code." | "The notebooks were AI-assisted and nnU-Net is the Isensee et al. framework. I did the data conversion, set up resumable training across two platforms, rebuilt the validation split, evaluated the model and integrated it into MedBridge. I studied the training internals so I can explain every setting."  Use your own words and claim only what you did. |
| One fold, one seed, 100 epochs | "Compute limit. It gives a single estimate with no variance across folds. The next step is five folds, which also gives an ensemble." |
| Validation set used for model selection and reporting | `checkpoint_best` is chosen by the validation pseudo Dice, and the same cases give the reported score, so the number is slightly optimistic. With `checkpoint_final` (no selection) the issue is smaller. The clean fix is a held-out test set. |
| The 3-case result | "That was a sanity check on an intermediate checkpoint. The reported figure is the full 74-case validation." |
| Same data source for train and validation | BraTS pools cases from several institutions, but the split is random, not by institution, so it does not measure generalization to a new hospital. |
| Resume changed the training | "Weights, optimizer, scaler and learning-rate position are restored. Random states are not, so the run is not bit-identical to an uninterrupted one." |
| `--npz` was unnecessary | "Carried over from a template. It is only needed for ensembling configurations." |
| No post-processing | nnU-Net can determine post-processing (for example removing small components) with `nnUNetv2_find_best_configuration`, which needs `--npz` outputs `[doc: how_to_use_nnunet.md]`. BraTS winners also used tumor-specific post-processing for the enhancing region `[paper: R3, I recall this but verify]`. |
| Not for clinical use | "This is a research model. It is not validated or cleared for clinical use, and MedBridge is a simulation." |

---

## 10. Question bank

Short answers. Say them in your own words.

### Design choices

**1. Why 3D and not 2D?** Tumors are 3D structures and context along the slice axis disambiguates edema from other bright tissue. BraTS is isotropic at 1 mm, so 3D convolutions use that resolution fully. 2D is cheaper but loses that context `[paper: R1, R9]`.

**2. Why patches?** Full volumes do not fit in GPU memory with training overhead. Patches also act as augmentation, since each epoch sees different crops.

**3. Why not `3d_lowres` or the cascade?** nnU-Net only plans a low-resolution stage when images are too large for the patch size. BraTS volumes are small, and there is no `3d_lowres` folder in your preprocessed data.

**4. Why four input channels in one network instead of one network per modality?** Each sequence carries different contrast information. Stacking them as channels lets the first layer combine them at every voxel. The cost is that all four must be present at inference, so missing a sequence breaks the model.

**5. What is deep supervision?** Auxiliary outputs at lower decoder resolutions get their own loss terms, weighted `1, 1/2, 1/4, ...`. It helps gradients reach deep layers `[src; paper: R12]`.

**6. Why is the last output layer a sigmoid?** Regions overlap, so each region is an independent binary decision. Softmax assumes exactly one class per voxel.

**7. Why z-score per case?** MRI intensities are arbitrary units that vary by scanner and protocol.

**8. Why batch size 2?** The planner takes the largest batch that fits its memory budget with a minimum of 2 `[src]`. 3D patches are large. Your actual value is in the plans `[check]`.

**9. Why instance norm?** Batch statistics from 2 samples are unreliable. Instance norm does not depend on the batch.

**10. Why SGD with momentum 0.99?** It is nnU-Net's tuned recipe. Momentum that high smooths the noisy gradients you get from tiny batches. I have no controlled comparison against Adam.

### Training mechanics

**11. What is an epoch?** 250 iterations, not a pass over the data `[src]`.

**12. How many patches did the model see?** About 50,000 over 100 epochs (if batch size is 2), roughly 170 per training case.

**13. What is the learning rate at epoch 38?** About 0.0065 (poly schedule with exponent 0.9 over 100 epochs).

**14. Why does the epoch-38 model do worse than the final?** Learning rate still high, only 38% of the updates done, and the late low-rate phase that refines boundaries has not happened.

**15. What is pseudo Dice?** Dice on random validation patches, from summed TP, FP, FN. It tracks progress cheaply. It is not the final metric.

**16. What is `checkpoint_best`?** The epoch with the best exponential moving average of pseudo Dice (`0.9 old + 0.1 new`). A smoothed proxy, so it can differ from the best full-volume model.

**17. How do you know the model is not overfitting?** Compare training and validation loss in `progress.png` and the log. A widening gap with rising validation loss means overfitting. I have not seen your curves, so look at them before answering `[check]`.

**18. What does mixed precision risk?** Underflow of small gradients in half precision. The `GradScaler` multiplies the loss to prevent it, and the optimizer works on float32 weights `[paper: R13]`.

**19. What is gradient clipping at 12 for?** It caps the gradient norm, protecting against rare exploding updates with momentum 0.99.

**20. Why did you switch from Colab to Kaggle?** Free-tier Colab sessions disconnect (one dropped around epoch 21) and the run stopped at epoch 38; Kaggle offered longer sessions with a weekly GPU quota. (Check the current quota yourself before quoting it `[check]`.)

### Data and evaluation

**21. How were the validation cases chosen?** nnU-Net's default seeded 5-fold split over sorted case names. Fold 0 is 74 cases `[src]`.

**22. How do you know your rebuilt split matches the training split?** I compared my `KFold(5, shuffle=True, random_state=12345)` code with the nnU-Net source and it is the same call. I can also compare it to `splits_final.json` from the training run.

**23. Is there patient leakage?** BraTS 2020 training data is one case per patient to my knowledge, so a random split should not put the same patient in both sets `[check: R6, R7]`.

**24. Why is enhancing tumor the hardest?** Smallest region, ambiguous enhancement boundary, and absent in some cases (which makes Dice undefined for those; nnU-Net skips them when averaging).

**25. What does Dice not tell you?** Boundary distance, per-lesion detection, calibration, and anything about patients unlike the training set `[paper: R15]`.

**26. What would you change to improve the score?** Train all five folds and ensemble, run the default 1000 epochs, try the larger residual-encoder presets (`resenc_presets.md` in the nnU-Net docs `[doc]`), add post-processing.

**27. How would you detect failure cases?** Per-case Dice and volume plots to find outliers, then visual review. For deployment, add uncertainty (the network outputs probabilities, and `--save_probabilities` keeps them) or ensemble disagreement. This links to your uncertainty research.

### Engineering

**28. Why a custom trainer class?** To checkpoint every 5 epochs. Subclassing is nnU-Net's intended extension mechanism `[doc: extending_nnunet.md]`.

**29. Why copy checkpoint best over latest?** In 2.8.1, `--c` loads `final`, then `latest`, then `best` in that order without comparing epochs `[src]`. Without the copy, resuming could restart from epoch 35 instead of 38.

**30. Why `timeout`?** To stop training before the session limit so the output folder is saved.

**31. How do you make this reproducible?** Pin `nnunetv2==2.8.1` and the PyTorch version, store `plans.json`, `dataset.json`, `splits_final.json` and the training log with the checkpoint, record the seed (nnU-Net is not fully deterministic on GPU `[check]`).

**32. What does the model folder need for inference?** `dataset.json`, `plans.json`, `dataset_fingerprint.json`, and `fold_0/checkpoint_*.pth` `[from your cell 12]`.

**33. What breaks inference silently?** Channel order, spacing or orientation differences, and wrong label numbering. Mismatched channel order gives plausible-looking wrong masks, so build the mapping from `dataset.json`, as your cell 20 does.

### MedBridge links

**34. How does this model plug into MedBridge?** Input: four co-registered series of one study (T1, T1ce, T2, FLAIR) converted to NIfTI as `case_0000` to `case_0003` in training order. Output: an integer label map (nnU-Net numbering). MedBridge converts it to DICOM-SEG and computes volume from voxel spacing.

**35. Why is the order of channels important in a DICOM study?** DICOM series have no guaranteed order. MedBridge must identify each series (by `SeriesDescription` or similar metadata) and map it to the right channel index. A wrong mapping fails silently.

**36. Is this a medical device?** No. It is a research model on public data, running inside a simulation.

---

## 11. Fill in your own numbers

Run these once. They turn every `[check]` above into a fact you can quote. Use the Kaggle notebook or any machine that has the files. Paths follow your notebook; adjust as needed.

```python
import json, glob, torch, numpy as np

M = "/kaggle/working/nnunet_brats/nnUNet_results/Dataset137_BraTS2020/nnUNetTrainer_100epochs_save5__nnUNetPlans__3d_fullres"

# 1. The full 3d_fullres plan: patch size, batch size, spacing, architecture, normalization
plans = json.load(open(f"{M}/plans.json"))
print(json.dumps(plans["configurations"]["3d_fullres"], indent=1))

# 2. Dataset definition
print(json.dumps(json.load(open(f"{M}/dataset.json")), indent=1))

# 3. Parameter count (from the checkpoint, no model building needed)
ck = torch.load(f"{M}/fold_0/checkpoint_final.pth", map_location="cpu", weights_only=False)
print("epochs finished:", ck["current_epoch"])
print("parameters:", sum(v.numel() for v in ck["network_weights"].values()))

# 4. Final validation results (full volumes, all 74 cases)
s = json.load(open(f"{M}/fold_0/validation/summary.json"))
print(json.dumps(s["mean"], indent=1))
print("foreground_mean:", s["foreground_mean"])

# 5. Split check: compare Colab's saved split with your rebuilt one
#    (the file is in the Colab nnUNet_preprocessed/Dataset137_BraTS2020 folder)
# splits = json.load(open("splits_final.json"))
# print(sorted(splits[0]["val"]) == sorted(val_cases))   # val_cases from notebook B, cell 17
```

For the training curves, read the log:

```bash
grep -E "Epoch time|Pseudo dice|Current learning rate|train_loss|val_loss" fold_0/training_log_*.txt | tail -40
```

and open `fold_0/progress.png` (loss curves, pseudo Dice, learning rate, epoch time).

**What to write down after running it:** patch size, batch size, number of stages, parameter count, final `foreground_mean` and the three region means, epoch time, final learning rate. Those eight numbers answer most of the "what exactly did you train" questions.
