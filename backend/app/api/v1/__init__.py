"""API v1 router aggregation."""

from fastapi import APIRouter

from app.api.v1 import admin, auth, health, investigations, uploads

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(uploads.router)
api_v1_router.include_router(investigations.router)
api_v1_router.include_router(admin.router)
