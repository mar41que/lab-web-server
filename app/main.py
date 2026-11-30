import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from .db import SessionRecord, User, connect
from .events import context, emit, make_logger
from .security import (
    COOKIE,
    DUMMY_HASH,
    RateLimiter,
    decode_token,
    issue_token,
    password_hash,
    token_digest,
)
from .settings import Settings

HERE = Path(__file__).parent
USERNAME = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")


def create_app(settings=None):
    cfg = settings or Settings.from_env()
    engine, DB = connect(cfg.database_url)
    log = make_logger(cfg.log_path)
    limit = RateLimiter()
    app = FastAPI(
        title="SOC Training Lab", docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.engine, app.state.db, app.state.limiter = engine, DB, limit
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")

    @app.middleware("http")
    async def request_context(request, call_next):
        request.state.lab_context = context(request)
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.lab_context[1]
        response.headers["Cache-Control"] = "no-store"
        return response

    def page(request, template="login.html", status=200, **kwargs):
        return templates.TemplateResponse(
            request=request, name=template, context=kwargs, status_code=status
        )

    def record(request, action, outcome, status, username=None, reason=None):
        emit(log, request, action, outcome, status, username, reason)

    def origin_ok(request):
        origin = request.headers.get("origin")
        # Browsers send Origin on same-origin POST. Explicit Origin also required for test clients.
        return origin == cfg.origin

    def current(db, token):
        claims = decode_token(token, cfg.jwt_secret)
        if not claims:
            return None
        stmt = (
            select(SessionRecord, User)
            .join(User, User.id == SessionRecord.user_id)
            .where(
                SessionRecord.id == claims["jti"],
                SessionRecord.token_hash == token_digest(token),
                SessionRecord.revoked.is_(False),
                SessionRecord.expires_at > datetime.now(UTC),
                User.active.is_(True),
            )
        )
        row = db.execute(stmt).first()
        return row if row and str(row[1].id) == claims["sub"] else None

    def unavailable(request, username=None):
        record(
            request, "service_error", "unknown", 503, username, "database_unavailable"
        )
        return page(request, status=503, error="Сервис временно недоступен.")

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        record(request, "access_denied", "unknown", 422, reason="invalid_request")
        return page(request, status=422, error="Некорректный формат запроса.")

    @app.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/login", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request):
        return page(request)

    @app.post("/auth/login", response_class=HTMLResponse)
    def login(
        request: Request,
        username: Annotated[str, Form(min_length=1, max_length=64)],
        password: Annotated[str, Form(min_length=1, max_length=256)],
    ):
        if not origin_ok(request):
            record(request, "access_denied", "unknown", 403, reason="origin_rejected")
            return page(request, status=403, error="Запрос отклонён.")
        if not USERNAME.fullmatch(username):
            record(request, "access_denied", "unknown", 422, reason="invalid_username")
            return page(request, status=422, error="Некорректный формат имени.")
        if not limit.allow(request.state.lab_context[0] or "unknown"):
            record(request, "access_denied", "unknown", 429, username, "rate_limit")
            response = page(
                request, status=429, error="Слишком много попыток. Повторите позже."
            )
            response.headers["Retry-After"] = "60"
            return response
        try:
            with DB.begin() as db:
                user = db.scalar(select(User).where(User.username == username))
                valid = password_hash.verify(
                    password, user.password_hash if user else DUMMY_HASH
                )
                if not user or not user.active or not valid:
                    record(
                        request,
                        "user_login",
                        "failure",
                        401,
                        username,
                        "invalid_credentials",
                    )
                    return page(
                        request,
                        status=401,
                        error="Неверное имя пользователя или пароль.",
                    )
                old = current(db, request.cookies.get(COOKIE))
                if old:
                    old[0].revoked = True
                token, jti, expires = issue_token(
                    user.id, cfg.jwt_secret, cfg.session_seconds
                )
                db.add(
                    SessionRecord(
                        id=jti,
                        user_id=user.id,
                        token_hash=token_digest(token),
                        expires_at=expires,
                        revoked=False,
                    )
                )
                name = user.username
        except SQLAlchemyError:
            return unavailable(request, username)
        record(request, "user_login", "success", 200, name)
        response = page(
            request,
            "profile.html",
            username=name,
            welcome=True,
            training=cfg.training_mode,
        )
        response.set_cookie(
            COOKIE,
            token,
            max_age=cfg.session_seconds,
            httponly=True,
            secure=True,
            samesite="strict",
            path="/",
        )
        return response

    @app.get("/profile", response_class=HTMLResponse)
    def profile(request: Request):
        try:
            with DB() as db:
                row = current(db, request.cookies.get(COOKIE))
                if row:
                    return page(
                        request,
                        "profile.html",
                        username=row[1].username,
                        training=cfg.training_mode,
                    )
        except SQLAlchemyError:
            return unavailable(request)
        record(request, "access_denied", "failure", 401, reason="session_required")
        return page(request, status=401, error="Требуется вход в систему.")

    @app.post("/logout", response_class=HTMLResponse)
    def logout(request: Request):
        if not origin_ok(request):
            record(request, "access_denied", "unknown", 403, reason="origin_rejected")
            return page(request, status=403, error="Запрос отклонён.")
        try:
            with DB.begin() as db:
                row = current(db, request.cookies.get(COOKIE))
                if not row:
                    record(
                        request,
                        "access_denied",
                        "failure",
                        401,
                        reason="session_required",
                    )
                    return page(request, status=401, error="Требуется вход в систему.")
                row[0].revoked = True
                name = row[1].username
        except SQLAlchemyError:
            return unavailable(request)
        record(request, "user_logout", "success", 200, name)
        response = page(request, info="Сессия завершена.")
        response.delete_cookie(
            COOKIE, path="/", secure=True, httponly=True, samesite="strict"
        )
        return response

    @app.get("/healthz")
    def health(request: Request):
        try:
            with DB() as db:
                db.execute(text("SELECT 1"))
            return {"status": "ok", "database": "ok"}
        except SQLAlchemyError:
            record(
                request, "service_error", "unknown", 503, reason="database_unavailable"
            )
            return JSONResponse({"status": "unavailable"}, status_code=503)

    if cfg.training_mode:
        from .training import register_training

        register_training(app, cfg, DB, current, record)
    return app
