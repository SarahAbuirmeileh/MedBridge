# Understanding the MedBridge Inference Dockerfile

## 30-second interview explanation

"I containerized the MedBridge inference service using a slim Python
base image. The Dockerfile installs a pinned version of nnU-Net,
CPU-based PyTorch, the required system library, and the other Python
dependencies. I also copy in our custom trainer because the trained
checkpoint references that trainer class and nnU-Net must be able to
import it when loading the model. Then I copy the FastAPI application
into the image and use Uvicorn to run it on port 8000 with one worker.
The trained weights are stored separately and made available under
`/model`, rather than being packaged inside the Docker image."

## What does this Dockerfile do?

This Dockerfile builds a Docker image for the MedBridge AI inference
service.

It creates a consistent environment by installing Python, PyTorch,
nnU-Net, the required dependencies, and the application code. When the
container starts, it launches the FastAPI application using Uvicorn.

**Important:** The Docker image contains the software and application
code. The trained model files are stored separately and are made
available to the container through `/model` (for example, using a Modal
volume).

------------------------------------------------------------------------

## 1. Choose the base environment

``` dockerfile
FROM python:3.11-slim
```

-   `FROM` selects the starting image for the Docker image we are
    building.
-   `python:3.11-slim` provides Python 3.11 with a minimal Linux
    environment.
-   `slim` helps keep the image smaller by avoiding unnecessary
    packages.

**Interview answer:**\
"I use a slim Python base image to provide a consistent Python
environment while keeping the Docker image relatively small."

## 2. Set build-time arguments

``` dockerfile
ARG NNUNET_VERSION=2.8.1
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
```

`ARG` defines variables that can be used while building the Docker
image.

-   `NNUNET_VERSION` specifies the nnU-Net version to install.
-   `TORCH_INDEX_URL` specifies the package source from which PyTorch is
    installed.
-   The default URL installs the CPU version of PyTorch.

These values can be overridden during the build using `--build-arg`.

**Why specify the nnU-Net version?**\
The inference environment should use the same nnU-Net version as the
training environment. This helps avoid compatibility problems when
loading the trained model.

## 3. Install system and Python dependencies

``` dockerfile
RUN test -n "$NNUNET_VERSION" || (echo "ERROR: pass --build-arg NNUNET_VERSION=<version used for training>" && false)

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir torch --index-url ${TORCH_INDEX_URL}
RUN pip install --no-cache-dir nnunetv2==${NNUNET_VERSION}

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
```

This section installs everything the inference application needs.

1.  **Check the nnU-Net version:** Makes the build fail with a clear
    error if `NNUNET_VERSION` is empty.
2.  **Install `libgomp1`:** A system library required by some compiled
    numerical and machine-learning packages.
3.  **Install PyTorch:** Uses the package index selected by
    `TORCH_INDEX_URL`. By default, this is CPU-only PyTorch.
4.  **Install nnU-Net:** Installs the exact version specified by
    `NNUNET_VERSION`.
5.  **Install other dependencies:** Copies `requirements.txt` into the
    image and installs the Python packages listed in it.

`--no-cache-dir` tells pip not to keep its download cache, which helps
reduce the image size.

**Interview answer:**\
"I install the required system library, PyTorch, the pinned nnU-Net
version, and the remaining Python dependencies. I use `--no-cache-dir`
to avoid storing pip's package cache in the image."

## 4. Install the custom nnU-Net trainer

``` dockerfile
COPY nnUNetTrainer_100epochs_save5.py /tmp/

RUN cp /tmp/nnUNetTrainer_100epochs_save5.py \
    "$(python -c 'import nnunetv2,os;print(os.path.join(nnunetv2.__path__[0],"training","nnUNetTrainer"))')/"
```

Our trained checkpoint refers to a custom trainer class named
`nnUNetTrainer_100epochs_save5`.

When nnU-Net loads the checkpoint, it needs to be able to import that
trainer class. This code makes the custom trainer available inside
nnU-Net's installed trainer package.

What happens:

1.  `COPY` puts the custom trainer file in `/tmp`.
2.  The Python command finds the location where nnU-Net is installed.
3.  It builds the path to nnU-Net's `training/nnUNetTrainer` directory.
4.  `cp` copies the custom trainer file into that directory.

**Why is this necessary?**\
If the checkpoint refers to a custom trainer that nnU-Net cannot import,
loading the checkpoint can fail.

## 5. Define environment variables

``` dockerfile
ENV nnUNet_raw=/tmp/nnUNet_raw nnUNet_preprocessed=/tmp/nnUNet_preprocessed nnUNet_results=/tmp/nnUNet_results
ENV MODEL_DIR=/model
```

`ENV` defines environment variables that are available when the
container runs.

-   `nnUNet_raw`: path where nnU-Net expects raw datasets.
-   `nnUNet_preprocessed`: path where nnU-Net expects preprocessed
    datasets.
-   `nnUNet_results`: path where nnU-Net expects training results and
    model files.
-   `MODEL_DIR`: path where this inference service expects the trained
    model files.

The first three variables are set to temporary paths to satisfy
nnU-Net's environment configuration. The service is performing
inference, not training or preprocessing.

`MODEL_DIR=/model` tells the application where to find the model files.
The Dockerfile does not put the trained weights there; the deployment
environment must make them available, for example by mounting a Modal
volume at that location.

**Important distinction:** The Docker image contains the runtime and
application code. The trained model weights are supplied separately.

## 6. Set the working directory and copy the application

``` dockerfile
WORKDIR /app
COPY dicom_io.py nnunet_model.py service.py app.py /app/
```

-   `WORKDIR /app` sets `/app` as the working directory for subsequent
    Docker instructions and the default working directory when the
    container starts.
-   `COPY` places the four application files inside `/app`.

The files have different responsibilities:

  File                Responsibility
  ------------------- --------------------------------------------------------
  `dicom_io.py`       Handles DICOM input and output.
  `nnunet_model.py`   Handles nnU-Net model loading and inference.
  `service.py`        Contains the inference service logic.
  `app.py`            Defines the FastAPI application and its API endpoints.

## 7. Document the application port

``` dockerfile
EXPOSE 8000
```

This documents that the application is expected to listen on port `8000`
inside the container.

`EXPOSE` does not itself publish the port or make it accessible from
outside the container. Port publishing or deployment networking must be
configured separately.

## 8. Start the API when the container runs

``` dockerfile
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
```

`CMD` defines the default command Docker runs when the container starts.

-   `uvicorn`: starts the ASGI server that runs the FastAPI application.
-   `app:app`: means "import the object named `app` from the Python
    module `app.py`."
-   `--host 0.0.0.0`: makes the server listen on all network interfaces
    inside the container.
-   `--port 8000`: makes the server listen on port 8000.
-   `--workers 1`: starts one worker process.

**Why use one worker?**\
The model is held in the worker process's memory. Multiple workers could
each load their own model copy, increasing memory usage. Using one
worker avoids that duplication and keeps inference within one process.
The application may still need its own logic to control how simultaneous
requests are handled.

------------------------------------------------------------------------

## How the pieces fit together

1.  Docker starts from a minimal Python image.
2.  It installs PyTorch, nnU-Net, system libraries, and Python
    dependencies.
3.  It installs the custom trainer required by the checkpoint.
4.  It defines the paths nnU-Net and the application use.
5.  It copies the MedBridge application code into the image.
6.  When the container starts, Uvicorn launches the FastAPI application
    on port 8000.
7.  The application accesses the trained model files through `/model`,
    which must be provided by the deployment environment.


