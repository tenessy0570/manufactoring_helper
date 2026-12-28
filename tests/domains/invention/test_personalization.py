from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.contracts.invention_skills import InventionSkill
from app.domains.accounts.invention_skills import InventionSkillsService
from app.domains.accounts.models import InventionSkills
from app.domains.invention.personalization import InventionPersonalizer
from app.domains.invention.skill_gateway import InventionSkillMetadata
from tests.domains.invention.test_invention import get_plan, request


async def test_account_default_skills_do_not_mutate_shared_requests() -> None:
    skills = AsyncMock(spec=InventionSkillsService)
    skills.get_skills.return_value = InventionSkills()
    metadata = AsyncMock(spec=InventionSkillMetadata)
    metadata.get_required_skills.return_value = [
        InventionSkill.HIGH_ENERGY_PHYSICS,
        InventionSkill.LASER_PHYSICS,
        InventionSkill.AMARR_ENCRYPTION_METHODS,
    ]
    personalizer = InventionPersonalizer(skills, metadata)
    shared = request()
    result = (await personalizer.personalize_requests({shared.key: shared}, uuid4()))[shared.key]
    assert result.result is not None
    assert result.result.best is not None
    assert shared.result is not None
    assert shared.result.best is not None
    assert result.result.best.plan.probability == shared.result.best.plan.probability * 153 / 172
    assert result.result.best.expected_cost_per_unit is not None
    assert shared.result.best.expected_cost_per_unit is not None
    assert result.result.best.expected_cost_per_unit > shared.result.best.expected_cost_per_unit
    assert shared.result.best.plan.probability == Decimal("0.5")
    metadata.get_required_skills.assert_awaited_once()


async def test_only_required_skills_change_the_chance_and_users_are_isolated() -> None:
    skills = AsyncMock(spec=InventionSkillsService)
    skilled = InventionSkills(
        levels={
            InventionSkill.HIGH_ENERGY_PHYSICS: 5,
            InventionSkill.LASER_PHYSICS: 5,
            InventionSkill.AMARR_ENCRYPTION_METHODS: 4,
            InventionSkill.ROCKET_SCIENCE: 1,
        }
    )
    skills.get_skills.side_effect = [skilled, InventionSkills()]
    metadata = AsyncMock(spec=InventionSkillMetadata)
    metadata.get_required_skills.return_value = [
        InventionSkill.HIGH_ENERGY_PHYSICS,
        InventionSkill.LASER_PHYSICS,
        InventionSkill.AMARR_ENCRYPTION_METHODS,
    ]
    personalizer = InventionPersonalizer(skills, metadata)
    plan = get_plan(probability="0.731")
    high = (await personalizer.adjust_plans([plan], uuid4()))[0]
    low = (await personalizer.adjust_plans([plan], uuid4()))[0]
    assert high.probability == plan.probability
    assert low.probability == plan.probability * 153 / 172
    assert metadata.get_required_skills.await_count == 2


@pytest.mark.parametrize("value", [0, 6, 2.5, True, "2"])
def test_skill_levels_reject_invalid_values(value: object) -> None:
    with pytest.raises(ValidationError):
        InventionSkills.model_validate({"levels": {"laser_physics": value}})


def test_unknown_skills_rejected_and_partial_preferences_fill_defaults() -> None:
    with pytest.raises(ValidationError):
        InventionSkills.model_validate({"levels": {"made_up_skill": 5}})
    skills = InventionSkills(levels={InventionSkill.LASER_PHYSICS: 4})
    assert skills.get_level(InventionSkill.HIGH_ENERGY_PHYSICS) == 3
    assert skills.get_level(InventionSkill.LASER_PHYSICS) == 4


async def test_invention_without_encryption_uses_only_required_science_skills() -> None:
    skills = AsyncMock(spec=InventionSkillsService)
    skills.get_skills.side_effect = [
        InventionSkills(),
        InventionSkills(levels={InventionSkill.AMARR_ENCRYPTION_METHODS: 4}),
        InventionSkills(levels={InventionSkill.HIGH_ENERGY_PHYSICS: 4}),
    ]
    metadata = AsyncMock(spec=InventionSkillMetadata)
    metadata.get_required_skills.return_value = [
        InventionSkill.HIGH_ENERGY_PHYSICS,
        InventionSkill.LASER_PHYSICS,
    ]
    personalizer = InventionPersonalizer(skills, metadata)
    plan = get_plan(probability="0.34").model_copy(update={"source_blueprint_id": 48107})
    default = (await personalizer.adjust_plans([plan], uuid4()))[0]
    encryption_changed = (await personalizer.adjust_plans([plan], uuid4()))[0]
    science_changed = (await personalizer.adjust_plans([plan], uuid4()))[0]
    assert default.probability == plan.probability * 9 / 10
    assert encryption_changed.probability == default.probability
    assert science_changed.probability == plan.probability * 37 / 40
