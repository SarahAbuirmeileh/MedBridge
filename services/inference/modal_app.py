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