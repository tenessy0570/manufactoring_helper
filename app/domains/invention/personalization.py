"""Apply account skills to shared baseline plans without duplicating remote calculations."""

from decimal import Decimal
from math import gcd
from uuid import UUID

from app.contracts.invention_skills import ENCRYPTION_SKILLS, SCIENCE_SKILLS, InventionSkill
from app.core.concurrency import gather_all
from app.domains.accounts.invention_skills import InventionSkillsService
from app.domains.accounts.models import InventionSkills
from app.domains.invention.models import (
    ENCRYPTION_LEVEL,
    SCIENCE_LEVEL,
    InventionPlan,
    InventionRequest,
)
from app.domains.invention.skill_gateway import InventionSkillMetadata


class InventionPersonalizer:
    def __init__(self, skills: InventionSkillsService, metadata: InventionSkillMetadata) -> None:
        self._skills, self._metadata = skills, metadata

    async def adjust_plans(self, plans: list[InventionPlan], user_id: UUID) -> list[InventionPlan]:
        return await self._adjust_plans(plans, await self._skills.get_skills(user_id))

    async def _adjust_plans(
        self, plans: list[InventionPlan], skills: InventionSkills
    ) -> list[InventionPlan]:
        science = {
            skills.get_level(InventionSkill(name)) for name in SCIENCE_SKILLS if name != "science"
        }
        encryption = {skills.get_level(InventionSkill(name)) for name in ENCRYPTION_SKILLS}
        result = []
        requirements: dict[int, list[InventionSkill]] = {}
        for plan in plans:
            if len(science) == len(encryption) == 1:
                science_sum, encryption_level = 2 * next(iter(science)), next(iter(encryption))
            else:
                if plan.source_blueprint_id not in requirements:
                    requirements[
                        plan.source_blueprint_id
                    ] = await self._metadata.get_required_skills(plan.source_blueprint_id)
                required = requirements[plan.source_blueprint_id]
                scientific = [name for name in required if name.value in SCIENCE_SKILLS]
                encrypted = [name for name in required if name.value in ENCRYPTION_SKILLS]
                if len(scientific) != 2 or len(encrypted) != 1:
                    raise ValueError("Unsupported invention skill requirements")
                science_sum = sum(skills.get_level(name) for name in scientific)
                encryption_level = skills.get_level(encrypted[0])
            numerator = 120 + 4 * science_sum + 3 * encryption_level
            denominator = 120 + 8 * SCIENCE_LEVEL + 3 * ENCRYPTION_LEVEL
            divisor = gcd(numerator, denominator)
            probability = plan.probability * (numerator // divisor) / (denominator // divisor)
            result.append(plan.model_copy(update={"probability": min(Decimal(1), probability)}))
        return result

    async def personalize_requests(
        self, requests: dict[str, InventionRequest], user_id: UUID
    ) -> dict[str, InventionRequest]:
        skills = await self._skills.get_skills(user_id)

        async def personalize(key: str, request: InventionRequest) -> tuple[str, InventionRequest]:
            if request.result is None:
                return key, request
            plans = await self._adjust_plans(
                [option.plan for option in request.result.options], skills
            )
            options = [
                option.model_copy(
                    update={
                        "plan": plan,
                        "expected_cost_per_unit": option.cost_per_attempt
                        / (plan.probability * plan.runs_per_copy * plan.units_per_run)
                        if option.cost_per_attempt is not None
                        else None,
                    }
                )
                for option, plan in zip(request.result.options, plans, strict=True)
            ]
            available = [option for option in options if option.expected_cost_per_unit is not None]
            best = (
                min(available, key=lambda option: option.expected_cost_per_unit or Decimal(0))
                if available
                else None
            )
            return key, request.model_copy(
                update={
                    "result": request.result.model_copy(update={"options": options, "best": best})
                }
            )

        return dict(
            await gather_all(personalize(key, request) for key, request in requests.items())
        )
