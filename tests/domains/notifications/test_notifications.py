from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
import respx
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.application_errors import ApplicationError
from app.core.orm import Base
from app.core.repository import SQLAlchemyUnitOfWork
from app.domains.accounts.tables import UserTable
from app.domains.notifications.crypto import get_encryption_key
from app.domains.notifications.dispatch import NotificationDispatchService
from app.domains.notifications.gateway import HttpTelegramGateway
from app.domains.notifications.models import (
    DelayUnit,
    NotificationInput,
    NotificationStatus,
    TelegramSettingsInput,
)
from app.domains.notifications.repository import SQLNotificationRepository
from app.domains.notifications.service import NotificationService
from tests.helpers import make_settings

Setup = tuple[AsyncSession, SQLNotificationRepository, NotificationService, UUID, Fernet]

TOKEN = "123456:" + "a" * 35


@pytest.fixture
async def setup() -> AsyncIterator[Setup]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        user_id = uuid4()
        session.add(
            UserTable(
                id=user_id,
                username="notify",
                password_hash="unused",
                is_active=True,
                is_superuser=False,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()
        repository = SQLNotificationRepository(session)
        key = Fernet.generate_key().decode()
        service = NotificationService(repository, SQLAlchemyUnitOfWork(session), key)
        yield session, repository, service, user_id, Fernet(key.encode())
    await engine.dispose()


def test_persistent_key_and_explicit_key(tmp_path: Path) -> None:
    settings = make_settings(telegram_key_file=str(tmp_path / "key"))
    first = get_encryption_key(settings)
    assert get_encryption_key(settings) == first
    assert get_encryption_key(make_settings(telegram_encryption_key=first)) == first


async def test_settings_are_encrypted_and_never_return_token(setup: Setup) -> None:
    _, repository, service, user_id, _ = setup
    assert not (await service.get_settings(user_id)).token_saved
    with pytest.raises(ApplicationError):
        await service.save_settings(user_id, TelegramSettingsInput(chat_id="123"))
    with pytest.raises(ApplicationError):
        await service.save_settings(
            user_id, TelegramSettingsInput(chat_id="123", bot_token=SecretStr("x" * 30))
        )
    result = await service.save_settings(
        user_id, TelegramSettingsInput(chat_id="123", bot_token=SecretStr(TOKEN))
    )
    assert result.token_saved
    assert TOKEN not in result.model_dump_json()
    stored = await repository.get_settings(user_id)
    assert stored is not None
    assert TOKEN not in stored[1]
    await service.save_settings(user_id, TelegramSettingsInput(chat_id="456"))
    updated = await repository.get_settings(user_id)
    assert updated is not None
    assert updated[1] == stored[1]


async def test_delay_units_isolation_and_cancel(setup: Setup) -> None:
    _, _, service, user_id, _ = setup
    with pytest.raises(ApplicationError):
        await service.create(user_id, NotificationInput(text="test", delay=1))
    await service.save_settings(
        user_id, TelegramSettingsInput(chat_id="123", bot_token=SecretStr(TOKEN))
    )
    now = datetime.now(UTC)
    item = await service.create(
        user_id, NotificationInput(text="test", delay=2, unit=DelayUnit.HOURS)
    )
    assert item.scheduled_at >= now + timedelta(hours=2)
    assert await service.find(uuid4()) == []
    with pytest.raises(ApplicationError):
        await service.cancel(uuid4(), item.id)
    await service.cancel(user_id, item.id)
    assert (await service.find(user_id))[0].status == NotificationStatus.CANCELLED
    with pytest.raises(ApplicationError):
        await service.cancel(user_id, item.id)
    with pytest.raises(ApplicationError):
        await service.create(
            user_id, NotificationInput(text="test", delay=525600, unit=DelayUnit.HOURS)
        )


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        ("success", NotificationStatus.SENT),
        ("rejected", NotificationStatus.FAILED),
        ("rate", NotificationStatus.PENDING),
        ("connect", NotificationStatus.PENDING),
        ("timeout", NotificationStatus.UNCERTAIN),
    ],
)
async def test_overdue_after_downtime_and_duplicate_protection(
    setup: Setup, outcome: str, status: NotificationStatus
) -> None:
    session, repository, service, user_id, cipher = setup
    await service.save_settings(
        user_id, TelegramSettingsInput(chat_id="123", bot_token=SecretStr(TOKEN))
    )
    item = await service.create(user_id, NotificationInput(text="Finished", delay=10))
    item.scheduled_at = datetime.now(UTC) - timedelta(days=2)
    await repository.save(user_id, item)
    await session.commit()
    with respx.mock as mock:
        route = mock.post("https://api.telegram.org/bot" + TOKEN + "/sendMessage")
        if outcome == "connect":
            route.mock(side_effect=httpx.ConnectError("private-token"))
        elif outcome == "timeout":
            route.mock(side_effect=httpx.ReadTimeout("private-token"))
        else:
            code = 200 if outcome == "success" else 429 if outcome == "rate" else 403
            route.respond(
                code, json={"ok": outcome == "success", "parameters": {"retry_after": 60}}
            )
        assert await NotificationDispatchService(
            repository, SQLAlchemyUnitOfWork(session), HttpTelegramGateway(), cipher
        ).dispatch_one()
        saved = (await repository.find(user_id))[0]
        assert saved.status == status
        assert saved.last_attempt_at is not None
        assert bool(saved.sent_at) == (outcome == "success")
        assert TOKEN not in saved.model_dump_json()
        assert "private-token" not in saved.model_dump_json()
        assert not await NotificationDispatchService(
            repository, SQLAlchemyUnitOfWork(session), HttpTelegramGateway(), cipher
        ).dispatch_one()
        assert route.call_count == 1


async def test_interrupted_send_is_not_blindly_repeated(setup: Setup) -> None:
    session, repository, service, user_id, cipher = setup
    await service.save_settings(
        user_id, TelegramSettingsInput(chat_id="123", bot_token=SecretStr(TOKEN))
    )
    item = await service.create(user_id, NotificationInput(text="Finished", delay=1))
    item.status = NotificationStatus.SENDING
    item.last_attempt_at = datetime.now(UTC) - timedelta(hours=1)
    await repository.save(user_id, item)
    await session.commit()
    with respx.mock:
        assert not await NotificationDispatchService(
            repository, SQLAlchemyUnitOfWork(session), HttpTelegramGateway(), cipher
        ).dispatch_one()
    assert (await repository.find(user_id))[0].status == NotificationStatus.UNCERTAIN


async def test_repository_pending_query_and_no_config_or_invalid_key_fail_safely(
    setup: Setup,
) -> None:
    session, repository, service, user_id, _cipher = setup
    await service.save_settings(
        user_id, TelegramSettingsInput(chat_id="123", bot_token=SecretStr(TOKEN))
    )
    item = await service.create(user_id, NotificationInput(text="test", delay=1))
    item.scheduled_at = datetime.now(UTC) - timedelta(minutes=5)
    await repository.save(user_id, item)
    await session.commit()
    due = await repository.get_next_due(datetime.now(UTC), datetime.now(UTC))
    assert due is not None
    assert due[1].id == item.id
    assert await repository.get(user_id, uuid4()) is None
    with respx.mock:
        assert await NotificationDispatchService(
            repository,
            SQLAlchemyUnitOfWork(session),
            HttpTelegramGateway(),
            Fernet(Fernet.generate_key()),
        ).dispatch_one()
    assert (await repository.find(user_id))[0].status == NotificationStatus.FAILED


def test_notification_migration_preserves_users() -> None:
    import runpy

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect

    migration = runpy.run_path("alembic/versions/0021_notifications.py")
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        connection.exec_driver_sql("CREATE TABLE users (id CHAR(32) PRIMARY KEY)")
        migration["upgrade"]()
        assert "notifications" in inspect(connection).get_table_names()
        migration["downgrade"]()
        assert inspect(connection).get_table_names() == ["users"]
    engine.dispose()


async def test_api_masks_credentials_and_scopes_reminders(setup: Setup) -> None:
    from collections.abc import Awaitable, Callable
    from types import SimpleNamespace

    from dishka import Provider, Scope, make_async_container
    from fastapi import Request, Response

    from app.main import create_app

    _, _, service, user_id, _ = setup
    provider = Provider(scope=Scope.REQUEST)
    provider.provide(lambda: service, provides=NotificationService)
    container = make_async_container(provider)
    app = create_app(container=container, settings=make_settings(), require_login=False)

    @app.middleware("http")
    async def identify(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.user = SimpleNamespace(id=user_id)
        return await call_next(request)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        response = await client.put(
            "/api/v1/notifications/settings", json={"chat_id": "123", "bot_token": TOKEN}
        )
        assert response.status_code == 200
        assert TOKEN not in response.text
        assert response.headers["cache-control"] == "no-store"
        created = await client.post(
            "/api/v1/notifications", json={"text": "test", "delay": 5, "unit": "minutes"}
        )
        assert created.status_code == 201
        assert (await client.get("/api/v1/notifications")).json()[0]["id"] == created.json()["id"]
        cancelled = await client.delete("/api/v1/notifications/" + created.json()["id"])
        assert cancelled.status_code == 204
        invalid = await client.put(
            "/api/v1/notifications/settings", json={"chat_id": "123", "bot_token": "SECRET123"}
        )
        assert invalid.status_code == 422
        assert "SECRET123" not in invalid.text
    await container.close()


async def test_dispatch_service_uses_abstract_dependencies_and_commits_claim_before_http() -> None:
    from unittest.mock import AsyncMock

    from app.core.repository import UnitOfWork
    from app.domains.notifications.gateway import TelegramGateway
    from app.domains.notifications.models import DeliveryResult, DeliveryStatus, Notification
    from app.domains.notifications.repository import NotificationRepository

    repository = AsyncMock(spec=NotificationRepository)
    unit_of_work = AsyncMock(spec=UnitOfWork)
    gateway = AsyncMock(spec=TelegramGateway)
    now = datetime.now(UTC)
    cipher = Fernet(Fernet.generate_key())
    item = Notification(
        id=uuid4(),
        text="ready",
        scheduled_at=now - timedelta(days=1),
        created_at=now,
        status=NotificationStatus.PENDING,
    )
    user_id = uuid4()
    repository.get_next_due.return_value = (user_id, item)
    repository.get_settings.return_value = ("123", cipher.encrypt(TOKEN.encode()).decode())

    async def send(token: str, chat_id: str, text: str) -> DeliveryResult:
        unit_of_work.commit.assert_awaited_once()
        assert item.status == NotificationStatus.SENDING
        assert item.last_attempt_at == now
        return DeliveryResult(status=DeliveryStatus.SENT)

    gateway.send_message.side_effect = send
    dispatcher = NotificationDispatchService(repository, unit_of_work, gateway, cipher, lambda: now)
    assert await dispatcher.dispatch_one()
    assert unit_of_work.commit.await_count == 2
    assert item.sent_at == now
    unit_of_work.rollback.assert_not_awaited()
    unit_of_work.reset_mock()
    unit_of_work.commit.side_effect = RuntimeError("database unavailable")
    gateway.reset_mock()
    with pytest.raises(RuntimeError):
        await dispatcher.dispatch_one()
    unit_of_work.rollback.assert_awaited_once()
    gateway.send_message.assert_not_awaited()
