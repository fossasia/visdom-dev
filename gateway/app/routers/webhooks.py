
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.dependencies import commit_or_conflict, get_current_user, get_db
from app.models import (
    Membership,
    User,
    WebhookEndpoint,
    utcnow,
)
from app.schemas.webhook import (
    WebhookCreate,
    WebhookEndpointCreatedResponse,
    WebhookEndpointResponse,
    WebhookUpdate,
)
from app.services.webhook_security import (
    encrypt_secret,
    generate_webhook_secret,
    validate_webhook_url,
)

router = APIRouter(
    prefix="/workspaces/{workspace_id}/webhooks",
    tags=["webhooks"],
)


# --------------------------------------------------
# Workspace authorization
# --------------------------------------------------

def _require_member(
    db: Session,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Membership:
    """Ensure the user is an active member of the workspace."""

    membership = (
        db.query(Membership)
        .filter(
            Membership.workspace_id == workspace_id,
            Membership.user_id == user_id,
        )
        .first()
    )

    if not membership or membership.status != "active":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found.",
        )

    return membership


def _require_admin(
    db: Session,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Membership:
    """Ensure the user is an administrator of the workspace."""

    membership = _require_member(db, workspace_id, user_id)

    if membership.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only workspace admins can perform this action.",
        )

    return membership


# --------------------------------------------------
# Create webhook endpoint
# --------------------------------------------------

@router.post(
    "",
    response_model=WebhookEndpointCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_webhook(
    workspace_id: uuid.UUID,
    data: WebhookCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_admin(db, workspace_id, current_user.id)

    if not validate_webhook_url(data.url):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook URL is invalid or targets a non-public address.",
        )

    secret = generate_webhook_secret()

    endpoint = WebhookEndpoint(
        workspace_id=workspace_id,
        url=data.url,
        description=data.description,
        events=list(data.events),
        secret_ciphertext=encrypt_secret(secret),
        is_active=True,
    )

    db.add(endpoint)

    commit_or_conflict(
        db,
        "Unable to create webhook endpoint.",
    )

    db.refresh(endpoint)

    response = WebhookEndpointResponse.model_validate(endpoint)

    return WebhookEndpointCreatedResponse(
        **response.model_dump(),
        secret=secret,
    )


# --------------------------------------------------
# List workspace webhook endpoints
# --------------------------------------------------

@router.get(
    "",
    response_model=list[WebhookEndpointResponse],
)
def list_webhooks(
    workspace_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membership = _require_member(db, workspace_id, current_user.id)

    endpoints = (
        db.query(WebhookEndpoint)
        .filter(WebhookEndpoint.workspace_id == workspace_id)
        .order_by(WebhookEndpoint.created_at.desc())
        .all()
    )

    responses = [
        WebhookEndpointResponse.model_validate(endpoint).model_dump()
        for endpoint in endpoints
    ]

    if membership.role != "admin":
        for response in responses:
            response["url"] = None

    return responses

# --------------------------------------------------
# Update webhook endpoint
# --------------------------------------------------

@router.patch(
    "/{endpoint_id}",
    response_model=WebhookEndpointResponse,
)
def update_webhook(
    workspace_id: uuid.UUID,
    endpoint_id: uuid.UUID,
    data: WebhookUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_admin(db, workspace_id, current_user.id)

    endpoint = (
        db.query(WebhookEndpoint)
        .filter(
            WebhookEndpoint.id == endpoint_id,
            WebhookEndpoint.workspace_id == workspace_id,
        )
        .first()
    )

    if endpoint is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Webhook endpoint not found.",
        )

    updates = data.model_dump(exclude_unset=True)

    if "url" in updates and not validate_webhook_url(updates["url"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook URL is invalid or targets a non-public address.",
        )

    for field, value in updates.items():
        setattr(endpoint, field, value)

    endpoint.updated_at = utcnow()

    commit_or_conflict(
        db,
        "Unable to update webhook endpoint.",
    )

    db.refresh(endpoint)

    return endpoint


# --------------------------------------------------
# Delete webhook endpoint
# --------------------------------------------------

@router.delete(
    "/{endpoint_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_webhook(
    workspace_id: uuid.UUID,
    endpoint_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_admin(db, workspace_id, current_user.id)

    endpoint = (
        db.query(WebhookEndpoint)
        .filter(
            WebhookEndpoint.id == endpoint_id,
            WebhookEndpoint.workspace_id == workspace_id,
        )
        .first()
    )

    if endpoint is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Webhook endpoint not found.",
        )

    db.delete(endpoint)

    commit_or_conflict(
        db,
        "Unable to delete webhook endpoint.",
    )

    return Response(status_code=status.HTTP_204_NO_CONTENT)
