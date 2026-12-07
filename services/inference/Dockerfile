FROM python:3.11-slim

# Use the SAME nnunetv2 version as in training (the notebook prints it after `pip install`).
ARG NNUNET_VERSION=2.8.1
# CPU wheels by default (small image). For a GPU build use:
#   --build-arg TORCH_INDEX_URL=https://download.pytorch.org/whl/cu121   (pick the CUDA build that matches your driver)
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu

RUN test -n "$NNUNET_VERSION" || (echo "ERROR: pass --build-arg NNUNET_VERSION=<version used for training>" && false)
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir torch --index-url ${TORCH_INDEX_URL}
RUN pip install --no-cache-dir nnunetv2==${NNUNET_VERSION}
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# custom trainer class referenced by the checkpoint
COPY nnUNetTrainer_100epochs_save5.py /tmp/
RUN cp /tmp/nnUNetTrainer_100epochs_save5.py \
    "$(python -c 'import nnunetv2,os;print(os.path.join(nnunetv2.__path__[0],"training","nnUNetTrainer"))')/"

# nnU-Net only warns if these are missing; dummies keep the logs clean
ENV nnUNet_raw=/tmp/nnUNet_raw nnUNet_preprocessed=/tmp/nnUNet_preprocessed nnUNet_results=/tmp/nnUNet_results
ENV MODEL_DIR=/model

WORKDIR /app
COPY dicom_io.py nnunet_model.py service.py app.py /app/
EXPOSE 8000
# one worker on purpose: the model lives in this process and inference is serialized
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
