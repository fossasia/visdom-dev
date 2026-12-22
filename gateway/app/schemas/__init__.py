# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""
Pydantic data schemas representing the payloads for user creation, token verification,
and API key provisioning. Standardizes the fields for API validation using UUID and Email.
"""

import datetime
import uuid
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.username import USERNAME_PATTERN as _USERNAME_RE

# --- USER SCHEMAS ---
USERNAME_PATTERN = _USERNAME_RE.pattern
MIN_PASSWORD_LENGTH = 6


class UserBase(BaseModel):
    email: EmailStr = Field(..., max_length=100)


class UserCreate(UserBase):
    password: str = Field(..., min_length=MIN_PASSWORD_LENGTH, max_length=100)
    username: Optional[str] = Field(default=None, pattern=USERNAME_PATTERN)


class UserResponse(UserBase):
    id: uuid.UUID
    username: str
    tier: str
    is_active: bool
    email_verified: bool
    created_at: datetime.datetime
    last_login_at: Optional[datetime.datetime] = None

    model_config = ConfigDict(from_attributes=True)


class UserProfile(UserResponse):
    has_staff_access: bool
    password_min_length: int


class UsernameUpdate(BaseModel):
    username: str = Field(..., pattern=USERNAME_PATTERN)


class UsernameAvailabilityResponse(BaseModel):
    available: bool


class GeneratedUsernameResponse(BaseModel):
    username: str


class PasswordResetRequest(BaseModel):
    email: EmailStr = Field(..., max_length=100)


class PasswordResetRequested(BaseModel):
    email_enabled: bool
    support_contact: str


class EmailVerificationRequest(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)


class EmailVerificationResponse(BaseModel):
    email_enabled: bool
    verified: bool
    support_contact: str


class PasswordChange(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=100)
    new_password: str = Field(..., min_length=MIN_PASSWORD_LENGTH, max_length=100)


class PasswordResetConfirm(BaseModel):
    token: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=MIN_PASSWORD_LENGTH, max_length=100)


class AccountDeletionRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=100)


class DeletionWorkspace(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    reason: Optional[str] = None


class DeletionPreview(BaseModel):
    grace_days: int
    blockers: List[DeletionWorkspace]
    leaving_with: List[DeletionWorkspace]
    renewing_plan: Optional[str] = None


class DeletionScheduled(BaseModel):
    delete_after: datetime.datetime


# --- TOKEN SCHEMAS ---
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    deletion_cancelled: bool = False



class TokenPayload(BaseModel):
    sub: Optional[str] = None  # Typically holds the User ID (UUID string)
    type: Optional[str] = None


# --- API KEY SCHEMAS ---
class APIKeyWorkspaceSummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str

    model_config = ConfigDict(from_attributes=True)


class APIKeyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    scope: Literal["org", "workspace"] = "org"
    workspace_ids: List[uuid.UUID] = Field(default_factory=list)
    expires_at: Optional[datetime.datetime] = None

    @model_validator(mode="after")
    def _validate_scope(self):
        if self.scope == "workspace" and not self.workspace_ids:
            raise ValueError("Select at least one workspace, or choose the org-wide scope.")
        if self.scope == "org" and self.workspace_ids:
            raise ValueError("workspace_ids is only valid when scope is 'workspace'.")
        return self


class APIKeyResponse(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    is_active: bool
    scope: str
    workspaces: List[APIKeyWorkspaceSummary] = Field(default_factory=list)
    created_at: datetime.datetime
    last_used_at: Optional[datetime.datetime] = None
    expires_at: Optional[datetime.datetime] = None

    model_config = ConfigDict(from_attributes=True)


class APIKeyCreatedResponse(APIKeyResponse):
    raw_key: str  # Only returned once on creation


# --- BILLING SCHEMAS ---
class PlanLimits(BaseModel):
    workspaces: Optional[int] = None
    members: Optional[int] = None
    api_keys: Optional[int] = None
    storage_mb: Optional[int] = None
    workspace_storage_mb: Optional[int] = None


class PlanResponse(BaseModel):
    id: str
    name: str
    price: Optional[int] = None
    limits: PlanLimits
    retention_days: Optional[int] = None
    features: List[str]
    checkout: bool = False


class UsageMetric(BaseModel):
    used: int
    limit: Optional[int] = None


class SubscriptionUsage(BaseModel):
    workspaces: UsageMetric
    members: UsageMetric
    api_keys: UsageMetric
    storage: UsageMetric


class BillingState(BaseModel):
    enabled: bool
    status: Optional[str] = None
    plan_id: Optional[str] = None
    renews_at: Optional[datetime.datetime] = None
    ends_at: Optional[datetime.datetime] = None
    can_manage: bool = False


class SubscriptionResponse(BaseModel):
    tier: str
    plan: PlanResponse
    usage: SubscriptionUsage
    support_contact: Optional[str] = None
    limits_bypassed: bool = False
    billing: BillingState


class SubscriptionUpdate(BaseModel):
    tier: str = Field(..., min_length=1, max_length=40)


class CheckoutStarted(BaseModel):
    session_id: str
    client_secret: str
    publishable_key: str


class CheckoutStatus(BaseModel):
    status: Optional[str] = None
    subscription: SubscriptionResponse


class PortalLink(BaseModel):
    url: str
