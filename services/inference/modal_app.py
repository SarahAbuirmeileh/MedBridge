# We deployed our tumor segmentation model as a FastAPI service using Modal.

# Modal builds the environment our application needs to run. It uses Debian
# Slim and Python 3.11, then installs PyTorch, nnU-Net 2.8.1, and the other
# required Python packages.

# We also copy our custom trainer into the nnU-Net package. We need it because
# the trained model was created using this trainer, and nnU-Net must be able
# to find it when loading the checkpoint.

# The model weights are stored separately in a persistent Modal Volume
# called "nnunet-brats-weights", which is mounted inside the container
# at /weights. This means we can update the model weights without rebuilding
# the entire environment.

# Our application code files (dicom_io, nnunet_model, service, and app)
# are added to the container at deployment. The app.py file is renamed
# to medbridge_api.py so we can import it using that name.

# The environment variables tell nnU-Net where to find the model and where
# to store its required data and results.

# The @modal.asgi_app() decorator tells Modal to serve our FastAPI application
# as a web service. The web() function imports our application and returns
# its FastAPI instance.

# When we run "modal deploy", Modal deploys the service and gives it a public
# URL. Our MedBridge integration service sends a medical study to this URL
# and receives the segmentation result (DICOM-SEG), tumor volume, and model
# information.

# The container can run for up to 15 minutes per request. After a request,
# Modal keeps it running for another 5 minutes in case a new request arrives.
# If no request arrives during that time, the container shuts down. The next
# request must start a new container, which causes a cold start.

import pathlib
import modal

HERE = pathlib.Path(__file__).parent
NNUNET_VERSION = "2.8.1"  

app = modal.App("medbridge-inference") 
weights = modal.Volume.from_name("nnunet-brats-weights")


def install_trainer():
    """Same job as the Dockerfile's cp: make the custom trainer findable by nnU-Net."""
    import os, shutil, nnunetv2
    dst = os.path.join(nnunetv2.__path__[0], "training", "nnUNetTrainer")
    shutil.copy("/tmp/nnUNetTrainer_100epochs_save5.py", dst)


image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libgomp1")
    .pip_install("torch")                      
    .pip_install(f"nnunetv2=={NNUNET_VERSION}")
    .pip_install_from_requirements(str(HERE / "requirements.txt"))
    .add_local_file(str(HERE / "nnUNetTrainer_100epochs_save5.py"),
                    "/tmp/nnUNetTrainer_100epochs_save5.py", copy=True)
    .run_function(install_trainer)
    .env({
        "MODEL_DIR": "/weights/model",
        "nnUNet_raw": "/tmp/nnUNet_raw",
        "nnUNet_preprocessed": "/tmp/nnUNet_preprocessed",
        "nnUNet_results": "/tmp/nnUNet_results",
    })
    .add_local_file(str(HERE / "dicom_io.py"), "/app/dicom_io.py")
    .add_local_file(str(HERE / "nnunet_model.py"), "/app/nnunet_model.py")
    .add_local_file(str(HERE / "service.py"), "/app/service.py")
    .add_local_file(str(HERE / "app.py"), "/app/medbridge_api.py")
)


@app.function(
    image=image,
    volumes={"/weights": weights},
    timeout=900,
    scaledown_window=300,  
)
@modal.asgi_app()
def web():
    import sys, importlib
    sys.path.insert(0, "/app")
    mod = importlib.import_module("medbridge_api")
    print("loaded:", mod.__file__, [n for n in dir(mod) if not n.startswith("_")])
    return mod.app   # must be a FastAPI instance named `app`