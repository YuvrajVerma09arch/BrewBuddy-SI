"""FastAPI REST API server for Daily Brew (Brew Buddy AI & Support Order Desk)."""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Path as FastAPIPath, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, BeforeValidator, ConfigDict, StringConstraints
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src import db
from src.brew_buddy import answer as brew_buddy_answer
from src.config_loader import (
    get_eval_dir,
    get_project_root,
    get_providers_configured,
    get_public_config,
)
from src.kb_retriever import load_kb_entries
from src.llm_client import LLMProviderError

APP_VERSION = "1.0.0"

CORS_ALLOWLIST = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_HTTP_STATUS_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    500: "INTERNAL_SERVER_ERROR",
    502: "BAD_GATEWAY",
    503: "SERVICE_UNAVAILABLE",
}


def _configure_logger() -> logging.Logger:
    """Configure a single-line JSON structured logger for API telemetry."""
    api_logger = logging.getLogger("brewbuddy.api")
    if not api_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        api_logger.addHandler(handler)
    api_logger.setLevel(logging.INFO)
    api_logger.propagate = False
    return api_logger


logger = _configure_logger()


def _log_json(level: int, payload: dict[str, Any]) -> None:
    """Emit a structured JSON log record without exposing secrets."""
    logger.log(level, json.dumps(payload, separators=(",", ":"), ensure_ascii=False))


def _error_payload(
    code: str,
    message: str,
    details: Any = None,
) -> dict[str, Any]:
    """Build the standardized REST error envelope."""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": {} if details is None else details,
        }
    }


def _status_to_error_code(status_code: int) -> str:
    return _HTTP_STATUS_CODES.get(status_code, f"HTTP_{status_code}")


class APIError(HTTPException):
    """Structured HTTP error matching the Daily Brew API error envelope."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=message)
        self.code = code
        self.message = message
        self.details = details or {}


def _resolve_request_id(headers: list[tuple[bytes, bytes]]) -> str:
    """Accept a safe client X-Request-ID or generate a fresh UUID4."""
    for key, value in headers:
        if key.lower() == b"x-request-id":
            candidate = value.decode("latin-1", errors="ignore").strip()
            if _REQUEST_ID_RE.fullmatch(candidate):
                return candidate
            break
    return str(uuid.uuid4())


def _get_request_id(request: Request) -> str:
    """Read the active request correlation ID from request state."""
    return getattr(request.state, "request_id", None) or str(uuid.uuid4())


class RequestObservabilityAndSecurityMiddleware:
    """Pure ASGI middleware attaching correlation ID, security headers, and JSON logs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _resolve_request_id(scope.get("headers") or [])
        state = scope.setdefault("state", {})
        if isinstance(state, dict):
            state["request_id"] = request_id

        method = str(scope.get("method", "UNKNOWN"))
        path = str(scope.get("path", "/"))
        start_t = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = int(message.get("status", 500))
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            status_code = 500
            _log_json(
                logging.ERROR,
                {
                    "event": "unhandled_exception",
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "error_type": type(exc).__name__,
                },
            )
            if not response_started:
                fallback = JSONResponse(
                    status_code=500,
                    content=_error_payload(
                        code="INTERNAL_SERVER_ERROR",
                        message="An unexpected internal error occurred.",
                        details={"request_id": request_id},
                    ),
                )
                await fallback(scope, receive, send_wrapper)
        finally:
            duration_ms = round((time.perf_counter() - start_t) * 1000.0, 2)
            level = (
                logging.ERROR
                if status_code >= 500
                else (logging.WARNING if status_code >= 400 else logging.INFO)
            )
            _log_json(
                level,
                {
                    "event": "http_request",
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )


def _strip_upper(value: Any) -> Any:
    return value.strip().upper() if isinstance(value, str) else value


def _strip_lower(value: Any) -> Any:
    return value.strip().lower() if isinstance(value, str) else value


class ChatRequest(BaseModel):
    """Request schema for POST /api/chat."""

    model_config = ConfigDict(extra="forbid")

    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=1000),
    ]
    country: Annotated[Literal["IN", "AE"], BeforeValidator(_strip_upper)] = "IN"
    provider: Annotated[
        Literal["groq", "gemini", "tokenrouter"] | None,
        BeforeValidator(_strip_lower),
    ] = None
    bypass_cache: bool = False


class TicketReplyRequest(BaseModel):
    """Request schema for POST /api/support/tickets/{ticket_id}/reply."""

    model_config = ConfigDict(extra="forbid")

    reply_text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=2000),
    ]


def _get_spa_dist_dir() -> Path:
    return (get_project_root() / "frontend" / "dist").resolve()


def _is_api_path(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def _try_serve_spa_response(request: Request) -> FileResponse | None:
    """Serve static assets or index.html when frontend/dist exists (never for /api/*)."""
    if request.method not in ("GET", "HEAD") or _is_api_path(request.url.path):
        return None

    dist_dir = _get_spa_dist_dir()
    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        return None

    rel_path = request.url.path.lstrip("/")
    if rel_path:
        candidate = (dist_dir / rel_path).resolve()
        if candidate.is_relative_to(dist_dir) and candidate.is_file():
            return FileResponse(candidate)

    return FileResponse(index_file)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize and seed SQLite database on startup."""
    init_result = db.init_db()
    _log_json(
        logging.INFO,
        {
            "event": "api_startup",
            "orders_count": init_result["orders_count"],
            "tickets_count": init_result["tickets_count"],
        },
    )
    yield
    _log_json(logging.INFO, {"event": "api_shutdown"})


def create_app() -> FastAPI:
    """Create and configure the Daily Brew FastAPI application."""
    application = FastAPI(
        title="Daily Brew — Brew Buddy AI & Support Desk API",
        version=APP_VERSION,
        lifespan=lifespan,
    )

    # Order: CORSMiddleware added last so it sits outermost and covers all responses.
    application.add_middleware(RequestObservabilityAndSecurityMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ALLOWLIST,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse | FileResponse:
        if exc.status_code == 404:
            spa_response = _try_serve_spa_response(request)
            if spa_response is not None:
                return spa_response

        if isinstance(exc, APIError):
            return JSONResponse(
                status_code=exc.status_code,
                content=_error_payload(exc.code, exc.message, exc.details),
            )

        message = exc.detail if isinstance(exc.detail, str) else "HTTP request error."
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(
                code=_status_to_error_code(exc.status_code),
                message=message,
                details={"path": request.url.path},
            ),
        )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid input.")),
                "type": str(err.get("type", "validation_error")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                code="VALIDATION_ERROR",
                message="Request validation failed.",
                details={"errors": errors},
            ),
        )

    @application.exception_handler(ValueError)
    async def value_error_handler(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                code="VALIDATION_ERROR",
                message=str(exc) or "Invalid request value.",
                details={},
            ),
        )

    @application.exception_handler(LLMProviderError)
    async def llm_provider_error_handler(
        _request: Request, exc: LLMProviderError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content=_error_payload(
                code=exc.code,
                message=exc.message,
                details=exc.details,
            ),
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        request_id = _get_request_id(request)
        _log_json(
            logging.ERROR,
            {
                "event": "unhandled_exception",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "error_type": type(exc).__name__,
            },
        )
        return JSONResponse(
            status_code=500,
            content=_error_payload(
                code="INTERNAL_SERVER_ERROR",
                message="An unexpected internal error occurred.",
                details={"request_id": request_id},
            ),
        )

    @application.get("/api/health", tags=["system"])
    def health_check() -> dict[str, Any]:
        """Return database, knowledge base, and provider readiness telemetry."""
        stats = db.get_db_stats()
        kb_entries = load_kb_entries()
        providers_configured = get_providers_configured()
        return {
            "status": "ok" if stats["db_ready"] else "degraded",
            "version": APP_VERSION,
            "db_ready": stats["db_ready"],
            "orders_count": stats["orders_count"],
            "tickets_count": stats["tickets_count"],
            "kb_count": len(kb_entries),
            "providers_configured": providers_configured,
        }

    @application.get("/api/config", tags=["system"])
    def get_config() -> dict[str, Any]:
        """Return non-secret public configuration for UI localization and routing."""
        return get_public_config()

    @application.post("/api/chat", tags=["brew-buddy"])
    def chat(payload: ChatRequest) -> dict[str, Any]:
        """Run the optimized Brew Buddy AI pipeline and return telemetry."""
        return brew_buddy_answer(
            question=payload.question,
            country=payload.country,
            provider=payload.provider,
            bypass_cache=payload.bypass_cache,
        )

    @application.get("/api/eval/results", tags=["eval"])
    def get_eval_results() -> dict[str, Any]:
        """Return the Part B baseline vs. optimized evaluation judge report."""
        report_path = get_eval_dir() / "judge_report.json"
        if not report_path.is_file():
            raise APIError(
                status_code=404,
                code="EVAL_REPORT_NOT_FOUND",
                message="Evaluation report not found. Run 'python -m src.eval_runner' first.",
                details={"file": "eval/judge_report.json"},
            )
        with report_path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    @application.get("/api/support/orders/search", tags=["support"])
    def search_support_orders(
        q: Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=2, max_length=100),
            Query(description="Customer phone, Order ID (e.g. DB10231), or AWB"),
        ],
    ) -> dict[str, Any]:
        """Search orders and tickets by phone, order_id, or AWB."""
        result = db.search_orders(q)
        if result is None:
            raise APIError(
                status_code=404,
                code="ORDER_NOT_FOUND",
                message=f"No customer, order, or shipment found matching '{q}'.",
                details={"query": q},
            )
        return result

    @application.get("/api/support/tickets", tags=["support"])
    def get_support_tickets(
        status: Annotated[
            Literal["open", "resolved", "all"],
            BeforeValidator(_strip_lower),
            Query(description="Filter tickets by status"),
        ] = "open",
        flag: Annotated[
            Literal["all", "shipped_over_7d", "multi_open_tickets"],
            BeforeValidator(_strip_lower),
            Query(description="Filter tickets by operational urgency flag"),
        ] = "all",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """List paginated support tickets enriched with latest order and suggested reply."""
        return db.list_tickets(
            status=status,
            flag=flag,
            limit=limit,
            offset=offset,
        )

    @application.get("/api/support/flags", tags=["support"])
    def get_support_flags(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """Return flagged overdue orders and customers with multiple open tickets."""
        return db.get_flags(limit=limit, offset=offset)

    @application.post("/api/support/tickets/{ticket_id}/reply", tags=["support"])
    def reply_to_ticket(
        ticket_id: Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
            FastAPIPath(description="Support ticket ID (e.g. T501)"),
        ],
        payload: TicketReplyRequest,
    ) -> dict[str, Any]:
        """Persist an edited support reply, mark ticket resolved, and refresh flags."""
        result = db.resolve_ticket(
            ticket_id=ticket_id,
            reply_text=payload.reply_text,
        )
        if result is None:
            raise APIError(
                status_code=404,
                code="TICKET_NOT_FOUND",
                message=f"Ticket '{ticket_id}' was not found.",
                details={"ticket_id": ticket_id},
            )
        return result

    # Optional production SPA static assets mount (never intercepts /api/*)
    dist_dir = _get_spa_dist_dir()
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        application.mount(
            "/assets",
            StaticFiles(directory=str(assets_dir)),
            name="spa-assets",
        )
    if (dist_dir / "index.html").is_file():

        @application.api_route(
            "/", methods=["GET", "HEAD"], include_in_schema=False
        )
        def serve_spa_root() -> FileResponse:
            return FileResponse(dist_dir / "index.html")

    return application


app = create_app()
