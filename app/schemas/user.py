import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field

from app.models.user import UserRole


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, description="Minimum 8 characters")
    full_name: str = Field(min_length=1, max_length=255)


class UserUpdate(BaseModel):
    """All fields optional — PATCH semantics."""
    full_name: Optional[str] = Field(None, max_length=255)
    birth_date: Optional[datetime] = None
    birth_city: Optional[str] = Field(None, max_length=255)
    birth_country: Optional[str] = Field(None, max_length=255)
    birth_lat: Optional[float] = Field(None, ge=-90, le=90)
    birth_lon: Optional[float] = Field(None, ge=-180, le=180)


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    is_verified: bool
    birth_date: Optional[datetime] = None
    birth_city: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
