from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

Role = Literal["guest", "engineer", "admin"]
Username = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^@\s]+$"
    ),
]
DisplayName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
]


class Register(BaseModel):
    username: Username
    email: EmailStr = Field(max_length=128)
    password: SecretStr = Field(min_length=8, max_length=256)
    display_name: DisplayName | None = None


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=256)


class Refresh(BaseModel):
    refresh_token: SecretStr = Field(min_length=1, max_length=256)


class PublicUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    email: str
    display_name: str
    role: Role
    is_active: bool
    last_login_at: datetime | None


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: PublicUser


class UserStats(BaseModel):
    session_count: int
    diagnosis_record_count: int
    private_manual_count: int


class QuotaOverrides(BaseModel):
    daily_token_limit: int | None
    daily_cost_limit_usd: Decimal | None
    max_concurrent_runs: int | None


class QuotaDefaults(BaseModel):
    daily_token_limit: int
    daily_cost_limit_usd: Decimal
    max_concurrent_runs: int


class UserQuotaSummary(QuotaDefaults):
    day: date
    used_tokens: int
    estimated_cost_usd: Decimal
    remaining_tokens: int | None
    remaining_cost_usd: Decimal | None
    is_custom: bool
    overrides: QuotaOverrides


class ManagedUser(PublicUser):
    assigned_devices: list[str]
    quota: UserQuotaSummary


class DeviceAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table_names: list[str]


class Profile(PublicUser):
    assigned_devices: list[str]
    permissions: list[str]
    allowed_sources: list[str]
    stats: UserStats


class UserPage(BaseModel):
    items: list[ManagedUser]
    quota_defaults: QuotaDefaults
    total: int
    page: int
    page_size: int


class UpdateUser(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def check_changes(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, key) is None for key in self.model_fields_set
        ):
            raise ValueError("Supply a role or active status")
        return self
