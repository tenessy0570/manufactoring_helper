from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr

Percentage = Annotated[Decimal, Field(ge=0, le=100, decimal_places=6, allow_inf_nan=False)]


class ProductionDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid")
    buy_broker_fee: Percentage = Decimal(0)
    facility_tax: Percentage = Decimal(0)
    system_cost_index: Percentage = Decimal(0)


class User(BaseModel):
    id: UUID
    username: str
    is_superuser: bool = False
    is_active: bool = True
    created_at: datetime


class StoredUser(User):
    password_hash: str


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: SecretStr = Field(min_length=1, max_length=128)


class UserCreate(Credentials):
    password: SecretStr = Field(min_length=12, max_length=128)
    is_superuser: bool = False


class UserUpdate(BaseModel):
    is_active: bool | None = None
    password: SecretStr | None = Field(default=None, min_length=12, max_length=128)


class PasswordChange(BaseModel):
    current_password: SecretStr = Field(min_length=1, max_length=128)
    new_password: SecretStr = Field(min_length=12, max_length=128)
