import threading
from contextlib import asynccontextmanager
from fastapi import FastAPI
import uvicorn
from config import HOST
from config import MLLP_PORT
from database import db
from mllp import MllpServer, OrmHandler
from routes import router
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from fastapi.responses import FileResponse


BASE_DIR = Path(__file__).parent

# starting and stopping the application's background services safely
# We want out sys to run these 2 simultaneously : 
# HTTP -> revieved from frontend 
# MLLP -> for HL7 
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Thr fun define what happen during the life time of the FastAPI, 
    # before accepting req, while running, and when the app shout down
    
    # Before yield -> start up
    # after yield -> shout down
    
    # When system starts: 
    # 1. make DB connection
    # 2. MLLP for HL& recieving 
    # 3. Background thread to keep MLLP server running 
    
    db()
    # To receive HL7 from MedBridge
    server = MllpServer(
        ("0.0.0.0", MLLP_PORT),
        OrmHandler
    )

    # Create background thread
    # To make FastAPI & MLLP server run simultaneously (to not block each other)
    thread = threading.Thread(
        target=server.serve_forever, # Pass the fun itself to the thread
        daemon=True
    )
    thread.start() 

    try:
        # Now start handling req.s
        yield

    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        
        
# Tell FastAPI to use "lifespan"        
app = FastAPI(title="RIS Simulator", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(router)


@router.get("/")
def page():
    return FileResponse(BASE_DIR / "static" / "index.html")

if __name__ == "__main__":
    uvicorn.run(
        "app:app", # package.file_name:app_name (in code) 
        host=HOST,
        port=8002,
        reload=True
    )
