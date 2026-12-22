from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from dishka import Provider, Scope, make_async_container
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.repository import SQLAlchemyUnitOfWork, UnitOfWork
from app.domains.accounts.invention_skills import InventionSkillsService
from app.domains.accounts.models import InventionSkills
from app.domains.accounts.repository import SQLAccountRepository
from app.domains.accounts.service import AccountService
from app.domains.accounts.skill_repository import (
    InventionSkillsRepository,
    SQLInventionSkillsRepository,
)
from app.main import create_app
from tests.domains.accounts.test_accounts import Limiter, credentials, make_user
from tests.domains.manufacturing.test_manufacturing import session as session
from tests.helpers import make_settings


async def test_skill_preferences_are_private_persistent_and_validated(
    session: AsyncSession,
) -> None:
    work = SQLAlchemyUnitOfWork(session)
    accounts = AccountService(SQLAccountRepository(session), work, Limiter())
    owner = await make_user(accounts, "skills-owner", False)
    await make_user(accounts, "skills-other", False)
    preferences = InventionSkillsService(SQLInventionSkillsRepository(session), work)
    provider = Provider(scope=Scope.REQUEST)
    provider.provide(lambda: accounts, provides=AccountService)
    provider.provide(lambda: preferences, provides=InventionSkillsService)
    container = make_async_container(provider)
    _, owner_token = await accounts.login(credentials("skills-owner"), "test")
    _, other_token = await accounts.login(credentials("skills-other"), "test")
    path = "/api/v1/accounts/invention-skills"
    headers = {"X-Requested-With": "XMLHttpRequest"}
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(create_app(container, make_settings())),
            base_url="http://test",
        ) as client:
            assert (await client.get(path)).status_code == 401
            client.cookies.set("eve_session", owner_token)
            assert set((await client.get(path)).json()["levels"].values()) == {3}
            assert (
                await client.put(path, json={"levels": {"laser_physics": 5}}, headers=headers)
            ).status_code == 200
            assert (await client.get(path)).json()["levels"]["laser_physics"] == 5
            assert (
                await client.put(path, json={"levels": {"laser_physics": 6}}, headers=headers)
            ).status_code == 422
            assert (
                await client.put(
                    path, json={"levels": {}, "user_id": str(uuid4())}, headers=headers
                )
            ).status_code == 422
            client.cookies.set("eve_session", other_token)
            assert set((await client.get(path)).json()["levels"].values()) == {3}
            reloaded = InventionSkillsService(SQLInventionSkillsRepository(session), work)
            assert (await reloaded.get_skills(owner.id)).model_dump(mode="json")["levels"][
                "laser_physics"
            ] == 5
    finally:
        await container.close()


async def test_skill_preference_failure_rolls_back() -> None:
    repository = AsyncMock(spec=InventionSkillsRepository)
    repository.save.side_effect = RuntimeError("write failed")
    work = AsyncMock(spec=UnitOfWork)
    with pytest.raises(RuntimeError):
        await InventionSkillsService(repository, work).save_skills(uuid4(), InventionSkills())
    work.rollback.assert_awaited_once()
    work.commit.assert_not_awaited()
