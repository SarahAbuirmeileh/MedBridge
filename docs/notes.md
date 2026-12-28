# MedBridge Inference Architecture

## 1. Architecture: How It Works

MedBridge uses **Docker and Modal** to package and deploy its AI inference service.

- **Docker:** Packages the inference application into a portable, reproducible image. The image contains the Python runtime, required dependencies, inference code, and the logic needed to load the model and perform segmentation. It does **not** contain the trained model weights.
- **Modal:** Provides cloud infrastructure to run the containerized inference service, including access to GPU resources when needed.
- **Modal Volume:** Stores the trained nnU-Net model files, such as checkpoints, `dataset.json`, and `plans.json`. The volume is mounted into the running container at `/model`, allowing the application to access the model without embedding large weight files in the Docker image.
- **GitHub Actions (CI/CD):** Automatically builds and tests the Docker image. It publishes the image to GitHub Container Registry (GHCR) and can deploy it to Modal when a release is created or deployment is explicitly requested.

**The key idea:** Docker packages the inference software, Modal runs it, and the Modal Volume provides the trained model files.

## 2. Why This Architecture Fits MedBridge

This architecture separates the application, model artifacts, and computing infrastructure. That is useful for MedBridge because:

1. **Maintainability:** I can update the inference code or dependencies without rebuilding and redistributing large model checkpoints.
2. **Reproducibility:** Docker provides a consistent runtime environment, reducing differences between development, testing, and deployment.
3. **Scalability:** Modal provides cloud execution and GPU resources without requiring MedBridge to manage its own GPU server.
4. **Automation:** GitHub Actions automates image building, testing, publishing, and deployment, reducing manual deployment errors.
5. **Separation of responsibilities:** MedBridge handles the integration workflow, while the inference service focuses on AI segmentation.

## 3. How to Defend the Design in an Interview

**Why did you use Docker?**

I used Docker to package the inference application and its dependencies into a consistent, portable environment. This makes deployment more predictable and avoids dependency conflicts between machines.

**Why are the model weights stored separately?**

Model checkpoints are relatively large and may change independently of the application code. Storing them in a Modal Volume avoids rebuilding the Docker image every time the model is updated.

**Why Modal instead of running everything locally?**

The inference workload may require GPU resources. Modal provides managed cloud execution, so I do not need to maintain dedicated GPU infrastructure.

**Why separate the inference service from the rest of MedBridge?**

AI segmentation is a distinct responsibility. Keeping it as a separate service makes the system easier to maintain, test, and upgrade without tightly coupling the AI implementation to the integration layer.

**What happens when I update the inference application?**

GitHub Actions builds a new Docker image, runs a smoke test, and publishes the image to GHCR. For a release deployment, the workflow deploys the application to Modal. The existing model files remain in the Modal Volume unless they are explicitly updated.

---

**One sentence to remember:**

I separated the inference software from the trained model artifacts and the compute infrastructure: Docker packages the software, Modal runs it, and a Modal Volume stores the model files. This gives MedBridge a reproducible, maintainable, and scalable inference deployment.



---
---

# CI workflow (ci.yml)

* The problem it solves:
    * Continuous Integration means automatically checking code changes to detect problems as early as possible.
    * Your workflow tells GitHub:

    > When someone pushes code to main or opens a pull request, automatically prepare an environment, install the integration service dependencies, and check the code and tests." 
<br>
<br> it checks that it meets cretin defined requirements 

## security decision:
    ```
    permissions:
    contents: read
    ```

    * GitHub Actions workflows can receive a temporary GITHUB_TOKEN that allows them to interact with your repository.
    * We don't need to push commits, create releases, or modify repository contents.
      * `principle of least privilege:`
        Give a process only the permissions it needs to perform its task. 


## Concurrency
```
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
```
- Purpose: Prevent redundant CI runs and save GitHub Actions resources by prioritizing newer runs.
- github.ref: A GitHub Actions context variable that identifies the Git reference triggering the workflow, such as refs/heads/main for a push to main or a PR-specific reference.
- group: ci-${{ github.ref }}: Groups workflow runs by their Git reference, so runs on different references have separate concurrency groups.
- cancel-in-progress: true: Cancels an older running workflow when a newer run starts in the same group.


## CI pipeline:

1. Checkout repository
   
   Download the repository source code into the runner.
   
   actions/checkout@v6
2. Set up Python
   
   Install and configure the required Python runtime.
   
   actions/setup-python@v5
3. Install dependencies
   
   Install the integration package and development dependencies.
   
   pip install -e ".[dev]"
4. Lint
   
   Detect code-quality and potential programming errors.
   
   ruff check .
5. Check formatting
   
   Verify that the code follows the configured formatting rules.
   
   ruff format --check .
6. Run tests
   
   Execute the automated test suite.
   
   python -m pytest -q
All steps pass → job succeeds




# AI workflow (inference-image.yml)