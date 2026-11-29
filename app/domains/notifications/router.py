from uuid import UUID

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Request, Response

from app.domains.notifications.models import (
    Notification,
    NotificationInput,
    TelegramSettingsInput,
    TelegramSettingsView,
)
from app.domains.notifications.service import NotificationService

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"], route_class=DishkaRoute)


@router.get("/settings")
async def get_settings(
    request: Request, response: Response, service: FromDishka[NotificationService]
) -> TelegramSettingsView:
    response.headers["Cache-Control"] = "no-store"
    return await service.get_settings(request.state.user.id)


@router.put("/settings")
async def save_settings(
    data: TelegramSettingsInput,
    request: Request,
    response: Response,
    service: FromDishka[NotificationService],
) -> TelegramSettingsView:
    response.headers["Cache-Control"] = "no-store"
    return await service.save_settings(request.state.user.id, data)


@router.get("")
async def find_notifications(
    request: Request, service: FromDishka[NotificationService]
) -> list[Notification]:
    return await service.find(request.state.user.id)


@router.post("", status_code=201)
async def create_notification(
    data: NotificationInput, request: Request, service: FromDishka[NotificationService]
) -> Notification:
    return await service.create(request.state.user.id, data)


@router.delete("/{item_id}", status_code=204)
async def cancel_notification(
    item_id: UUID, request: Request, service: FromDishka[NotificationService]
) -> None:
    await service.cancel(request.state.user.id, item_id)
