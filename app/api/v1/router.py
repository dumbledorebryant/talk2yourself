from fastapi import APIRouter

from app.api.v1 import chat, reports, subscriptions, users

router = APIRouter(prefix="/api/v1")

router.include_router(users.router)
router.include_router(chat.router)
router.include_router(reports.router)
router.include_router(subscriptions.router)
