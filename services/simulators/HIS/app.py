import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse # return file instead of json
from fastapi.staticfiles import StaticFiles

from config import HOST, BASE_DIR
from routers import patients, orders, exams

app = FastAPI(title="HIS Simulator")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

app.include_router(patients.router)
app.include_router(orders.router)
app.include_router(exams.router)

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
