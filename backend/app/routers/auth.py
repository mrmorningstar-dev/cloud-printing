import hmac
import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Request, Response
from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..bus import rate_limit
from ..config import get_settings
from ..db import Db, now
from ..deps import SESSION_COOKIE, Auth
from ..errors import ApiError, not_found
from ..mailer import send_mail
from ..models import EmailToken, User, WebSession
from ..security import hash_password, new_token, token_hash, verify_password

router = APIRouter(prefix="/auth", tags=["accounts"])

Email = Annotated[EmailStr, Field(max_length=320), AfterValidator(str.lower)]
Password = Annotated[str, Field(min_length=10, max_length=128)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Register(BaseModel):
    email: Email
    password: Password
    name: Name


class Login(BaseModel):
    email: Email
    password: str = Field(max_length=128)


class OnlyEmail(BaseModel):
    email: Email


class OnlyToken(BaseModel):
    token: str = Field(max_length=100)


class ResetPassword(OnlyToken):
    password: Password


class ChangePassword(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: Password


def client_ip(request: Request) -> str:
    secret = get_settings().proxy_secret.get_secret_value()
    given = request.headers.get("x-proxy-secret", "")
    visitor = request.headers.get("x-visitor-ip")
    if secret and visitor and hmac.compare_digest(given.encode(), secret.encode()):
        return visitor[:64]
    return request.client.host if request.client else "unknown"


async def add_email_token(db: AsyncSession, user: User, purpose: str, hours: int) -> str:
    await db.execute(
        delete(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == purpose)
    )
    token = new_token()
    db.add(
        EmailToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=token_hash(token),
            expires_at=now() + timedelta(hours=hours),
        )
    )
    return token


async def use_email_token(db: AsyncSession, token: str, purpose: str) -> User:
    user_id = await db.scalar(
        delete(EmailToken)
        .where(
            EmailToken.token_hash == token_hash(token),
            EmailToken.purpose == purpose,
            EmailToken.expires_at > now(),
        )
        .returning(EmailToken.user_id)
    )
    if not user_id:
        raise ApiError(
            400, "bad_link", "This link is not valid any more. Please ask for a new one."
        )
    return await db.get_one(User, user_id)


async def send_verify_link(db: AsyncSession, user: User, background: BackgroundTasks) -> None:
    token = await add_email_token(db, user, "verify", hours=24)
    background.add_task(
        send_mail,
        user.email,
        "Confirm your email address",
        f"Hello {user.name},\n\nOpen this link to confirm your email address:\n"
        f"{get_settings().web_url}/verify-email?token={token}\n\nThe link works for 24 hours.",
    )


@router.post("/register", status_code=202)
async def register(body: Register, request: Request, db: Db, background: BackgroundTasks) -> dict:
    """Create an account. The answer is the same whether or not the email is already used."""
    await rate_limit("register", client_ip(request), 10, 3600)
    password_hash = await hash_password(body.password)
    user = User(email=body.email, name=body.name, password_hash=password_hash)
    db.add(user)
    try:
        await db.flush()
        await send_verify_link(db, user, background)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        background.add_task(
            send_mail,
            body.email,
            "You already have an account",
            "Someone tried to sign up with this email address, which already has an account.\n"
            f"Sign in or reset your password here: {get_settings().web_url}/login",
        )
    return {"message": "Check your email to finish signing up."}


@router.post("/verify-email", status_code=204)
async def verify_email(body: OnlyToken, db: Db) -> None:
    user = await use_email_token(db, body.token, "verify")
    user.email_verified_at = user.email_verified_at or now()
    await db.commit()


@router.post("/resend-verification", status_code=202)
async def resend(body: OnlyEmail, request: Request, db: Db, background: BackgroundTasks) -> dict:
    await rate_limit("resend-ip", client_ip(request), 20, 3600)
    await rate_limit("resend", body.email, 3, 3600)
    user = await db.scalar(select(User).where(User.email == body.email))
    if user and not user.email_verified_at:
        await send_verify_link(db, user, background)
        await db.commit()
    return {"message": "If the account needs it, a new email is on its way."}


@router.post("/login")
async def login(body: Login, request: Request, response: Response, db: Db) -> dict:
    ip = client_ip(request)
    await rate_limit("login-ip", ip, 50, 900)
    await rate_limit("login", f"{body.email}:{ip}", 10, 900)
    user = await db.scalar(select(User).where(User.email == body.email))
    if not await verify_password(body.password, user.password_hash if user else None):
        raise ApiError(401, "wrong_login", "The email or password is not correct.")
    if not user.email_verified_at:
        raise ApiError(403, "email_not_verified", "Please confirm your email address first.")

    s, token = get_settings(), new_token()
    db.add(
        WebSession(
            user_id=user.id,
            token_hash=token_hash(token),
            user_agent=request.headers.get("user-agent", "")[:300],
            ip=ip,
            expires_at=now() + timedelta(days=s.session_days),
        )
    )
    await db.commit()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=s.session_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
    )
    return user_view(user)


@router.post("/logout", status_code=204)
async def logout(auth: Auth, response: Response, db: Db) -> None:
    await db.delete(auth.session)
    await db.commit()
    response.delete_cookie(SESSION_COOKIE)


@router.post("/forgot-password", status_code=202)
async def forgot(body: OnlyEmail, request: Request, db: Db, background: BackgroundTasks) -> dict:
    await rate_limit("forgot-ip", client_ip(request), 20, 3600)
    await rate_limit("forgot", body.email, 3, 3600)
    user = await db.scalar(select(User).where(User.email == body.email))
    if user:
        token = await add_email_token(db, user, "reset", hours=1)
        await db.commit()
        background.add_task(
            send_mail,
            user.email,
            "Reset your password",
            f"Open this link to choose a new password:\n{get_settings().web_url}"
            f"/reset-password?token={token}\n\nThe link works for 1 hour. "
            "If you did not ask for it, you can ignore this email.",
        )
    return {"message": "If there is an account, a reset link is on its way."}


@router.post("/reset-password", status_code=204)
async def reset_password(body: ResetPassword, db: Db) -> None:
    user = await use_email_token(db, body.token, "reset")
    user.password_hash = await hash_password(body.password)
    user.email_verified_at = user.email_verified_at or now()  # the link proved the address
    await db.execute(delete(WebSession).where(WebSession.user_id == user.id))
    await db.commit()


def user_view(user: User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name}


@router.get("/me")
async def me(auth: Auth) -> dict:
    return user_view(auth.user)


@router.post("/change-password", status_code=204)
async def change_password(body: ChangePassword, auth: Auth, db: Db) -> None:
    """Change the password and sign out every other device."""
    await rate_limit("change-password", str(auth.user.id), 10, 900)
    if not await verify_password(body.current_password, auth.user.password_hash):
        raise ApiError(400, "wrong_password", "The current password is not correct.")
    auth.user.password_hash = await hash_password(body.new_password)
    await db.execute(
        delete(WebSession).where(
            WebSession.user_id == auth.user.id, WebSession.id != auth.session.id
        )
    )
    await db.commit()


@router.get("/sessions")
async def list_sessions(auth: Auth, db: Db) -> list[dict]:
    rows = await db.scalars(
        select(WebSession)
        .where(WebSession.user_id == auth.user.id, WebSession.expires_at > now())
        .order_by(WebSession.last_used_at.desc())
    )
    return [
        {
            "id": s.id,
            "current": s.id == auth.session.id,
            "user_agent": s.user_agent,
            "ip": s.ip,
            "created_at": s.created_at,
            "last_used_at": s.last_used_at,
        }
        for s in rows
    ]


@router.delete("/sessions/{session_id}", status_code=204)
async def end_session(session_id: uuid.UUID, auth: Auth, db: Db) -> None:
    session = await db.get(WebSession, session_id)
    if not session or session.user_id != auth.user.id:
        raise not_found("Session")
    await db.delete(session)
    await db.commit()
