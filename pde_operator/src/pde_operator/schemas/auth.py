from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str
    returnTo: str | None = None


class Identity(BaseModel):
    username: str
    canWrite: bool
    provider: str


class LoginResult(Identity):
    returnTo: str


class CanWriteRequest(BaseModel):
    username: str
    groups: list[str] = Field(default_factory=list)


class CanWriteResult(BaseModel):
    canWrite: bool
