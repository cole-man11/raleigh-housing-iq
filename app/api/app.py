from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes.health import router as health_router
from api.routes.alerts import router as alerts_router
from api.routes.listings import router as listings_router
from api.routes.feedback import router as feedback_router

app = FastAPI(title="Raleigh Housing IQ", version="0.3.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(alerts_router)
app.include_router(listings_router)
app.include_router(feedback_router)
