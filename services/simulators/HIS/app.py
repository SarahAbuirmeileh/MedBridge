import threading
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse # return file instead of json
from fastapi.staticfiles import StaticFiles

from config import HOST, BASE_DIR, ORU_PORT
from mllp import MllpServer, OruHandler
from routers import patients, orders, exams, status

# Run the ORU listener in a background thread next to FastAPI
# so `python app.py` starts both (HTTP for the frontend, MLLP for MedBridge results)
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Before yield -> start up, after yield -> shut down
    server = MllpServer(("0.0.0.0", ORU_PORT), OruHandler)

    thread = threading.Thread(
        target=server.serve_forever, # Pass the fun itself to the thread
        daemon=True
    )
    thread.start()

    try:
        yield

    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


app = FastAPI(title="HIS Simulator", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

app.include_router(patients.router)
app.include_router(orders.router)
app.include_router(exams.router)
app.include_router(status.router)

# --------------------------------------
# endpoints

@app.get("/")
def home():
    return FileResponse(BASE_DIR / "static" / "index.html")


if __name__ == "__main__":
    uvicorn.run(
        "app:app", # file_name:app_name (in code) 
        host=HOST,
        port=8001,
        reload=True
    )
