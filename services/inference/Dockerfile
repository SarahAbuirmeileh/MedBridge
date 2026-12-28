FROM python:3.11-slim

# Use the SAME nnunetv2 version as in training (the notebook prints it after `pip install`).
ARG NNUNET_VERSION=2.8.1
# CPU wheels by default (small image). For a GPU build use:
#   --build-arg TORCH_INDEX_URL=https://download.pytorch.org/whl/cu121   (pick the CUDA build that matches your driver)
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu

# Fail early if the nnU-Net version is not explicitly provided.
RUN test -n "$NNUNET_VERSION" || \
    (echo "ERROR: pass --build-arg NNUNET_VERSION=<version used for training>" && false)

# Install the OpenMP runtime required by PyTorch and its native dependencies.
# Remove package manager metadata afterward to reduce image size.
RUN apt-get update && \
    apt-get install -y --no-install-recommends libgomp1 && \
    rm -rf /var/lib/apt/lists/*

# Install PyTorch from the selected wheel index 
RUN pip install --no-cache-dir torch --index-url ${TORCH_INDEX_URL}

# Install the pinned nnU-Net version to maintain model compatibility.
RUN pip install --no-cache-dir nnunetv2==${NNUNET_VERSION}

# Install the remaining inference service dependencies.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Register the custom trainer class required to reconstruct the
# training architecture and load checkpoints produced by that trainer.
COPY nnUNetTrainer_100epochs_save5.py /tmp/
RUN cp /tmp/nnUNetTrainer_100epochs_save5.py \
    "$(python -c 'import nnunetv2,os;print(os.path.join(nnunetv2.__path__[0],"training","nnUNetTrainer"))')/"

# Define nnU-Net environment variables.
# These temporary directories satisfy nnU-Net configuration requirements;
# actual model weights are provided separately through MODEL_DIR.
ENV nnUNet_raw=/tmp/nnUNet_raw \
    nnUNet_preprocessed=/tmp/nnUNet_preprocessed \
    nnUNet_results=/tmp/nnUNet_results

# Define the mount point for externally supplied model artifacts.
ENV MODEL_DIR=/model

# Set the application working directory.
WORKDIR /app

# Copy only the inference service modules into the image.
COPY dicom_io.py nnunet_model.py service.py app.py /app/

# Document the port exposed by the inference API.
EXPOSE 8000

# Run a single Uvicorn worker because the model is loaded into process memory.
# A single worker avoids redundant model loading and keeps inference serialized.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
