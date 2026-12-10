from fastapi import FastAPI
from app.api.routes import router

app = FastAPI(title="Night Watch", version="0.7.0")
app.include_router(router)
