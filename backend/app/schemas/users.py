from datetime import datetime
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


class ManagedUser(PublicUser):
    assigned_devices: list[str]


class DeviceAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table_names: list[str]


class Profile(ManagedUser):
    permissions: list[str]
    allowed_sources: list[str]
    stats: UserStats


class UserPage(BaseModel):
    items: list[ManagedUser]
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
