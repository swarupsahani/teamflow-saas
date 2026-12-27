from __future__ import annotations

from fastapi import APIRouter, Depends, Form
from sqlalchemy.ext.asyncio import AsyncSession

from public_api.database import get_db_session
from public_api.schemas.v1 import OAuthTokenResponse
from public_api.services.domain import issue_oauth_token

router = APIRouter(prefix="/oauth", tags=["OAuth2"])


@router.post("/token", response_model=OAuthTokenResponse)
async def token_endpoint(
    grant_type: str = Form("client_credentials"),
    client_id: str = Form(...),
    client_secret: str = Form(...),
    scope: str | None = Form(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> OAuthTokenResponse:
    if grant_type != "client_credentials":
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "unsupported_grant_type",
                    "message": "Only client_credentials is supported.",
                }
            },
        )
    result = await issue_oauth_token(
        session,
        client_id=client_id,
        client_secret=client_secret,
        scope=scope,
    )
    return OAuthTokenResponse(**result)
