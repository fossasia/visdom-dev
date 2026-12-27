
import datetime
import uuid
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

WebhookEvent = Literal[
    "workspace.member_joined",
    "api_key.revoked",
    "usage.quota_warning",
    "plan.updated",
]


class WebhookCreate(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    description: Optional[str] = Field(default=None, max_length=255)
    events: list[WebhookEvent] = Field(..., min_length=1)


class WebhookUpdate(BaseModel):
    url: Optional[str] = Field(default=None, min_length=8, max_length=2048)
    description: Optional[str] = Field(default=None, max_length=255)
    events: Optional[list[WebhookEvent]] = Field(default=None, min_length=1)
    is_active: Optional[bool] = None

    @field_validator("url", "events", "is_active", mode="before")
    @classmethod
    def reject_null(cls, value, info):
        if value is None:
            raise ValueError(f"{info.field_name} cannot be null")
        return value


class WebhookEndpointResponse(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    url: Optional[str] = None
    description: Optional[str] = None
    events: list[str]
    is_active: bool
    created_at: datetime.datetime
    updated_at: datetime.datetime

    model_config = ConfigDict(from_attributes=True)


class WebhookEndpointCreatedResponse(WebhookEndpointResponse):
    # Returned only once when the endpoint is created.
    secret: str


class WebhookDeliveryResponse(BaseModel):
    id: uuid.UUID
    endpoint_id: uuid.UUID
    event_id: str
    event_type: str
    status: str
    attempt_count: int
    next_retry_at: Optional[datetime.datetime] = None
    created_at: datetime.datetime
    delivered_at: Optional[datetime.datetime] = None

    model_config = ConfigDict(from_attributes=True)
