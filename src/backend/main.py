from __future__ import annotations

import hmac
import logging
from pathlib import Path
import time
from typing import Any, Callable
from uuid import uuid4
from datetime import date

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Security, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field
from starlette.responses import FileResponse, JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from src.config import Settings
from src.database.analytics import AnalyticsFilters, SQLAnalyticsService
from src.database.connection import create_session_factory, create_sql_server_engine
from src.database.repository import (
    ConcurrentDatabaseConflict,
    DuplicateImageError as DatabaseDuplicateImageError,
    MasterDataError,
    RecordConflictError as DatabaseRecordConflictError,
    SQLProductionRepository,
)
from src.database.redis_cache import ExtractionMetrics, RedisExtractionCache
from src.excel_manager import ExcelManager
from src.image_processor import MAX_IMAGE_BYTES, process_image
from src.schemas import ProductionReport
from src.utils import image_sha256
from src.validation import validate_report
from src.vision_agent import extract_report
from src.workflow import build_workflow
from src.reporting.excel import ReportAlreadyExistsError
from src.reporting.email import ReportEmailService, SQLEmailLogRepository
from src.reporting.periods import monthly_period, previous_complete_month, previous_complete_quarter, quarterly_period
from src.reporting.repository import SQLReportHistoryRepository
from src.reporting.service import ProductionReportGenerator


logger = logging.getLogger("production_ai_agent.api")
API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
MAX_BATCH_FILES = 30


class APIError(BaseModel):
    code: str
    message: str


class APIEnvelope(BaseModel):
    success: bool
    request_id: str
    data: Any | None = None
    source: str | None = None
    cached: bool | None = None
    processing_time_seconds: float | None = None
    error: APIError | None = None


class ConfirmRequest(BaseModel):
    report: ProductionReport
    image_hash: str = Field(min_length=64, max_length=64, pattern=r"^[a-fA-F0-9]{64}$")
    filename: str = Field(min_length=1, max_length=255)
    allow_correction: bool = False


class EmailRequest(BaseModel):
    report_id: int = Field(ge=1)
    recipients: list[str] | None = Field(default=None, max_length=50)
    dry_run: bool = True


class TestEmailRequest(BaseModel):
    recipients: list[str] | None = Field(default=None, max_length=50)
    dry_run: bool = True


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "unknown")


def _error(request: Request, code: str, message: str, status_code: int, data: Any | None = None) -> JSONResponse:
    body = APIEnvelope(
        success=False,
        request_id=_request_id(request),
        data=data,
        error=APIError(code=code, message=message),
    )
    return JSONResponse(status_code=status_code, content=body.model_dump())


def create_app(
    settings: Settings | None = None,
    manager_factory: Callable[[], ExcelManager] | None = None,
    extractor: Callable[..., ProductionReport] | None = None,
    database_repository_factory: Callable[[], SQLProductionRepository] | None = None,
    extraction_cache=None,
    analytics_service_factory: Callable[[], SQLAnalyticsService] | None = None,
    report_generator_factory: Callable[[], ProductionReportGenerator] | None = None,
    report_history_repository_factory: Callable[[], SQLReportHistoryRepository] | None = None,
    email_service_factory: Callable[[], ReportEmailService] | None = None,
) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(
        title="HPDC Production AI Agent API",
        description="Image extraction, validation, and confirmed Excel persistence for HPDC reports.",
        version="1.0.0",
    )
    app.state.settings = settings
    app.state.manager_factory = manager_factory or ExcelManager
    app.state.extractor = extractor or extract_report
    app.state.database_repository_factory = database_repository_factory
    app.state.analytics_service_factory = analytics_service_factory
    app.state.report_generator_factory = report_generator_factory
    app.state.report_history_repository_factory = report_history_repository_factory
    app.state.email_service_factory = email_service_factory
    app.state.extraction_metrics = ExtractionMetrics()
    app.state.extraction_cache = extraction_cache
    if settings.redis_enabled and extraction_cache is None:
        app.state.extraction_cache = RedisExtractionCache.from_settings(settings)
    if settings.sql_enabled and database_repository_factory is None:
        app.state.sql_engine = create_sql_server_engine(settings)
        app.state.sql_session_factory = create_session_factory(app.state.sql_engine)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        supplied = request.headers.get("X-Request-ID", "")
        valid_supplied = supplied and len(supplied) <= 80 and all(ch.isalnum() or ch in "-_" for ch in supplied)
        request.state.request_id = supplied if valid_supplied else uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        code = detail.get("code", "http_error")
        message = detail.get("message", "The request could not be completed.")
        return _error(request, code, message, exc.status_code, detail.get("data"))

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(request: Request, exc: RequestValidationError):
        return _error(request, "invalid_request", "Request fields or uploaded data are invalid.", 422)

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception):
        logger.error(
            "Unhandled API error request_id=%s error_type=%s",
            _request_id(request), type(exc).__name__,
        )
        return _error(request, "internal_error", "The request could not be completed.", 500)

    async def require_api_key(request: Request, supplied_key: str | None = Security(API_KEY_HEADER)):
        configured_key = request.app.state.settings.api_key
        if not configured_key:
            raise HTTPException(
                status_code=503,
                detail={"code": "api_auth_not_configured", "message": "API authentication is not configured."},
            )
        if not supplied_key or not hmac.compare_digest(supplied_key, configured_key):
            raise HTTPException(
                status_code=401,
                detail={"code": "unauthorized", "message": "A valid API key is required."},
            )

    def get_analytics_filters(
        start_date: date | None = Query(default=None),
        end_date: date | None = Query(default=None),
        machine_id: str | None = Query(default=None, min_length=1, max_length=100),
        shift_number: int | None = Query(default=None, ge=1, le=3),
        component_name: str | None = Query(default=None, min_length=1, max_length=200),
        operator_name: str | None = Query(default=None, min_length=1, max_length=200),
    ) -> AnalyticsFilters:
        return AnalyticsFilters(
            start_date=start_date,
            end_date=end_date,
            machine_id=machine_id,
            shift_number=shift_number,
            component_name=component_name,
            operator_name=operator_name,
        )

    def analytics_service(request: Request) -> SQLAnalyticsService:
        if not request.app.state.settings.sql_enabled:
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_not_enabled", "message": "SQL Server analytics are not enabled."},
            )
        factory = request.app.state.analytics_service_factory
        if factory is not None:
            return factory()
        session_factory = getattr(request.app.state, "sql_session_factory", None)
        if session_factory is None:
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_unavailable", "message": "SQL Server analytics are not configured."},
            )
        return SQLAnalyticsService(session_factory)

    def report_generator(request: Request) -> ProductionReportGenerator:
        if not request.app.state.settings.sql_enabled:
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_not_enabled", "message": "SQL Server reporting is not enabled."},
            )
        factory = request.app.state.report_generator_factory
        if factory is not None:
            return factory()
        session_factory = getattr(request.app.state, "sql_session_factory", None)
        if session_factory is None:
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_unavailable", "message": "SQL Server reporting is not configured."},
            )
        return ProductionReportGenerator(
            SQLAnalyticsService(session_factory),
            SQLReportHistoryRepository(session_factory),
            request.app.state.settings.output_dir / "reports",
        )

    def report_history_repository(request: Request) -> SQLReportHistoryRepository:
        if not request.app.state.settings.sql_enabled:
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_not_enabled", "message": "SQL Server report history is not enabled."},
            )
        factory = request.app.state.report_history_repository_factory
        if factory is not None:
            return factory()
        session_factory = getattr(request.app.state, "sql_session_factory", None)
        if session_factory is None:
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_unavailable", "message": "SQL Server report history is not configured."},
            )
        return SQLReportHistoryRepository(session_factory)

    def report_email_service(request: Request) -> ReportEmailService:
        if not request.app.state.settings.sql_enabled:
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_not_enabled", "message": "SQL-backed email history is not enabled."},
            )
        factory = request.app.state.email_service_factory
        if factory is not None:
            return factory()
        session_factory = getattr(request.app.state, "sql_session_factory", None)
        if session_factory is None:
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_unavailable", "message": "SQL Server email history is not configured."},
            )
        return ReportEmailService(
            request.app.state.settings,
            SQLReportHistoryRepository(session_factory),
            SQLAnalyticsService(session_factory),
            SQLEmailLogRepository(session_factory),
            output_dir=request.app.state.settings.output_dir / "reports",
        )

    def analytics_response(request: Request, operation: Callable[[SQLAnalyticsService], dict]) -> APIEnvelope:
        started = time.perf_counter()
        try:
            data = operation(analytics_service(request))
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_analytics_filter", "message": str(exc)},
            ) from exc
        except SQLAlchemyError as exc:
            logger.error("Analytics query failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_unavailable", "message": "SQL Server analytics could not be loaded."},
            ) from exc
        return APIEnvelope(
            success=True,
            request_id=_request_id(request),
            data=data,
            source="sql_server",
            cached=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
        )

    def validate_upload_name(upload: UploadFile) -> str:
        filename = Path(upload.filename or "").name
        if not filename or Path(filename).suffix.lower() not in SUPPORTED_SUFFIXES:
            raise HTTPException(
                status_code=415,
                detail={"code": "unsupported_file_type", "message": "Upload a JPG, JPEG, PNG, or WEBP image."},
            )
        return filename

    async def process_upload(upload: UploadFile, rotation_degrees: int) -> tuple[bytes, str, str, str]:
        filename = validate_upload_name(upload)
        raw = await upload.read(MAX_IMAGE_BYTES + 1)
        if len(raw) > MAX_IMAGE_BYTES:
            raise HTTPException(
                status_code=413,
                detail={"code": "file_too_large", "message": "The image exceeds the 30 MB upload limit."},
            )
        try:
            prepared, mime_type = process_image(raw, rotation_degrees)
        except ValueError as exc:
            raise HTTPException(
                status_code=415,
                detail={"code": "invalid_image", "message": str(exc)},
            ) from exc
        return prepared, mime_type, filename, image_sha256(raw)

    def extract_validated_report(
        request: Request,
        prepared: bytes,
        mime_type: str,
        digest: str,
        force_refresh: bool,
    ) -> tuple[ProductionReport, str, bool, float]:
        started = time.perf_counter()
        cache = request.app.state.extraction_cache
        metrics: ExtractionMetrics = request.app.state.extraction_metrics
        try:
            if cache is not None and not force_refresh:
                cached_report = cache.get_report(digest, request.app.state.settings.gemini_model)
                if cached_report is not None:
                    metrics.cache_hit()
                    checked = validate_report(cached_report)
                    return checked, "redis", True, time.perf_counter() - started
                metrics.cache_miss()

            metrics.gemini_call()
            extracted = request.app.state.extractor(
                prepared, mime_type, request.app.state.settings
            )
            checked = validate_report(extracted)
            if cache is not None:
                cache.set_report(digest, request.app.state.settings.gemini_model, checked)
            return checked, "gemini", False, time.perf_counter() - started
        finally:
            metrics.processing_time(time.perf_counter() - started)

    @app.get("/health", response_model=APIEnvelope)
    async def health(request: Request):
        return APIEnvelope(success=True, request_id=_request_id(request), data={"status": "ok"})

    @app.post("/api/v1/extract", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    async def extract(
        request: Request,
        file: UploadFile = File(...),
        rotation_degrees: int = Form(0),
        force_refresh: bool = Form(False),
    ):
        try:
            prepared, mime_type, filename, digest = await process_upload(file, rotation_degrees)
            report, source, cached, processing_time = extract_validated_report(
                request, prepared, mime_type, digest, force_refresh
            )
        except Exception as exc:
            if isinstance(exc, HTTPException):
                raise
            logger.error("Extraction failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
            raise HTTPException(
                status_code=502,
                detail={"code": "extraction_failed", "message": "AI extraction failed. Review the image or retry later."},
            ) from exc
        finally:
            await file.close()
        return APIEnvelope(
            success=True,
            request_id=_request_id(request),
            source=source,
            cached=cached,
            processing_time_seconds=round(processing_time, 4),
            data={
                "filename": filename,
                "image_hash": digest,
                "report": report.model_dump(),
                "metrics": request.app.state.extraction_metrics.snapshot(),
            },
        )

    @app.post("/api/v1/extract/batch", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    async def extract_batch(
        request: Request,
        files: list[UploadFile] = File(...),
        rotation_degrees: int = Form(0),
        force_refresh: bool = Form(False),
    ):
        if not files or len(files) > MAX_BATCH_FILES:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_batch_size", "message": f"Upload between 1 and {MAX_BATCH_FILES} images."},
            )
        started = time.perf_counter()
        results = []
        for upload in files:
            try:
                prepared, mime_type, filename, digest = await process_upload(upload, rotation_degrees)
                report, source, cached, elapsed = extract_validated_report(
                    request, prepared, mime_type, digest, force_refresh
                )
                results.append({
                    "success": True,
                    "filename": filename,
                    "image_hash": digest,
                    "source": source,
                    "cached": cached,
                    "processing_time_seconds": round(elapsed, 4),
                    "report": report.model_dump(),
                })
            except HTTPException as exc:
                detail = exc.detail if isinstance(exc.detail, dict) else {}
                results.append({
                    "success": False,
                    "filename": Path(upload.filename or "unknown").name,
                    "error": {"code": detail.get("code", "invalid_upload"), "message": detail.get("message", "Image could not be processed.")},
                })
            except Exception as exc:
                logger.error("Batch extraction failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
                results.append({
                    "success": False,
                    "filename": Path(upload.filename or "unknown").name,
                    "error": {"code": "extraction_failed", "message": "AI extraction failed. Review the image or retry later."},
                })
            finally:
                await upload.close()
        successful_results = [item for item in results if item.get("success")]
        sources = {item["source"] for item in successful_results}
        batch_source = next(iter(sources)) if len(sources) == 1 else ("mixed" if sources else "gemini")
        return APIEnvelope(
            success=True,
            request_id=_request_id(request),
            source=batch_source,
            cached=bool(successful_results) and all(item.get("cached", False) for item in successful_results),
            processing_time_seconds=round(time.perf_counter() - started, 4),
            data={
                "results": results,
                "success_count": sum(result["success"] for result in results),
                "metrics": request.app.state.extraction_metrics.snapshot(),
            },
        )

    @app.post("/api/v1/validate", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    async def validate(request: Request, report: ProductionReport):
        checked = validate_report(report)
        return APIEnvelope(
            success=True,
            request_id=_request_id(request),
            source="python",
            cached=False,
            processing_time_seconds=0.0,
            data=checked.model_dump(),
        )

    @app.get("/api/v1/analytics/summary", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_summary(request: Request, filters: AnalyticsFilters = Depends(get_analytics_filters)):
        return analytics_response(request, lambda service: service.summary(filters))

    @app.get("/api/v1/analytics/metrics", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_metrics(request: Request):
        data = request.app.state.extraction_metrics.snapshot()
        data["redis_enabled"] = bool(request.app.state.settings.redis_enabled)
        return APIEnvelope(
            success=True,
            request_id=_request_id(request),
            data=data,
            source="process_metrics",
            cached=False,
            processing_time_seconds=0.0,
        )

    @app.get("/api/v1/analytics/machine", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_machine(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.grouped("machine", filters, limit, offset))

    @app.get("/api/v1/analytics/shift", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_shift(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.grouped("shift", filters, limit, offset))

    @app.get("/api/v1/analytics/component", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_component(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.grouped("component", filters, limit, offset))

    @app.get("/api/v1/analytics/rejection", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_rejection(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.rejection(filters, limit, offset))

    @app.get("/api/v1/analytics/breakdown", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_breakdown(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.breakdown(filters, limit, offset))

    @app.get("/api/v1/analytics/hourly", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_hourly(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.trend("hourly", filters, limit, offset))

    @app.get("/api/v1/analytics/daily", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_daily(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.trend("daily", filters, limit, offset))

    @app.get("/api/v1/analytics/monthly", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_monthly(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.trend("monthly", filters, limit, offset))

    @app.get("/api/v1/analytics/quarterly", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_quarterly(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.trend("quarterly", filters, limit, offset))

    @app.get("/api/v1/analytics/periods", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def analytics_periods(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        as_of_date: date | None = Query(default=None),
    ):
        return analytics_response(request, lambda service: service.periods(filters, as_of_date))

    @app.get("/api/v1/production", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def production_history(
        request: Request,
        filters: AnalyticsFilters = Depends(get_analytics_filters),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return analytics_response(request, lambda service: service.history(filters, limit, offset))

    @app.get("/api/v1/production/{production_id}", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def production_detail(request: Request, production_id: int):
        def load_detail(service: SQLAnalyticsService):
            data = service.production_detail(production_id)
            if data is None:
                raise HTTPException(
                    status_code=404,
                    detail={"code": "production_not_found", "message": "The approved production record was not found."},
                )
            return data

        return analytics_response(request, load_detail)

    def generated_report_response(request: Request, period) -> APIEnvelope:
        started = time.perf_counter()
        try:
            data = report_generator(request).generate(period)
        except HTTPException:
            raise
        except ReportAlreadyExistsError as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "report_already_exists", "message": str(exc)},
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_report_period", "message": str(exc)},
            ) from exc
        except SQLAlchemyError as exc:
            logger.error("Report SQL failure request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_unavailable", "message": "Approved production data or report history could not be loaded."},
            ) from exc
        except Exception as exc:
            logger.error("Report generation failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
            raise HTTPException(
                status_code=500,
                detail={"code": "report_generation_failed", "message": "The Excel report could not be generated."},
            ) from exc
        return APIEnvelope(
            success=True,
            request_id=_request_id(request),
            data=data,
            source="sql_server",
            cached=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
        )

    @app.post("/api/v1/reports/monthly", response_model=APIEnvelope, status_code=201, dependencies=[Depends(require_api_key)])
    def generate_monthly_report(
        request: Request,
        year: int | None = Query(default=None, ge=2000, le=9998),
        month: int | None = Query(default=None, ge=1, le=12),
    ):
        if (year is None) != (month is None):
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_report_period", "message": "Provide both year and month, or neither for the previous complete month."},
            )
        try:
            period = previous_complete_month() if year is None else monthly_period(year, month)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "invalid_report_period", "message": str(exc)}) from exc
        return generated_report_response(request, period)

    @app.post("/api/v1/reports/quarterly", response_model=APIEnvelope, status_code=201, dependencies=[Depends(require_api_key)])
    def generate_quarterly_report(
        request: Request,
        year: int | None = Query(default=None, ge=2000, le=9998),
        quarter: int | None = Query(default=None, ge=1, le=4),
    ):
        if (year is None) != (quarter is None):
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_report_period", "message": "Provide both year and quarter, or neither for the previous complete quarter."},
            )
        try:
            period = previous_complete_quarter() if year is None else quarterly_period(year, quarter)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "invalid_report_period", "message": str(exc)}) from exc
        return generated_report_response(request, period)

    @app.get("/api/v1/reports/history", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def report_history(
        request: Request,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        started = time.perf_counter()
        try:
            data = report_history_repository(request).list(limit, offset)
        except SQLAlchemyError as exc:
            logger.error("Report history query failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_unavailable", "message": "Report history could not be loaded."},
            ) from exc
        return APIEnvelope(
            success=True,
            request_id=_request_id(request),
            data=data,
            source="sql_server",
            cached=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
        )

    @app.get("/api/v1/reports/download/{report_id}", dependencies=[Depends(require_api_key)])
    def download_report(request: Request, report_id: int):
        try:
            report = report_history_repository(request).get(report_id)
        except SQLAlchemyError as exc:
            logger.error("Report download lookup failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_unavailable", "message": "Report history could not be loaded."},
            ) from exc
        if report is None:
            raise HTTPException(status_code=404, detail={"code": "report_not_found", "message": "The report was not found."})
        report_root = (request.app.state.settings.output_dir / "reports").resolve()
        report_path = Path(report["file_path"]).resolve()
        if not report_path.is_relative_to(report_root):
            raise HTTPException(status_code=403, detail={"code": "invalid_report_path", "message": "The stored report path is outside the configured report folder."})
        if not report_path.is_file():
            raise HTTPException(status_code=404, detail={"code": "report_file_missing", "message": "The generated report file is no longer available."})
        return FileResponse(
            report_path,
            filename=report_path.name,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def email_response(request: Request, operation: Callable[[ReportEmailService], dict]) -> APIEnvelope:
        started = time.perf_counter()
        try:
            data = operation(report_email_service(request))
        except (LookupError, FileNotFoundError) as exc:
            raise HTTPException(
                status_code=404,
                detail={"code": "report_not_found", "message": "The report or attachment was not found."},
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_email_request", "message": str(exc)},
            ) from exc
        except SQLAlchemyError as exc:
            logger.error("Email log SQL failure request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"code": "sql_server_unavailable", "message": "Email delivery history could not be recorded."},
            ) from exc
        except Exception as exc:
            logger.error("Email delivery failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
            raise HTTPException(
                status_code=502,
                detail={"code": "email_delivery_failed", "message": "The report email could not be delivered."},
            ) from exc
        return APIEnvelope(
            success=True,
            request_id=_request_id(request),
            data=data,
            source="email_service",
            cached=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
        )

    @app.post("/api/v1/reports/send-email", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def send_report_email(request: Request, payload: EmailRequest):
        return email_response(
            request,
            lambda service: service.send_report(payload.report_id, payload.recipients, payload.dry_run),
        )

    @app.post("/api/v1/reports/test-email", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    def send_test_email(request: Request, payload: TestEmailRequest):
        return email_response(
            request,
            lambda service: service.send_test_email(payload.recipients, payload.dry_run),
        )

    @app.post("/api/v1/confirm", response_model=APIEnvelope, dependencies=[Depends(require_api_key)])
    async def confirm(request: Request, payload: ConfirmRequest):
        started = time.perf_counter()
        manager = request.app.state.manager_factory()
        repository_factory = request.app.state.database_repository_factory
        if repository_factory is not None:
            repository = repository_factory()
        elif request.app.state.settings.sql_enabled:
            repository = SQLProductionRepository(request.app.state.sql_session_factory)
        else:
            repository = None

        database_result = None
        if repository is not None:
            try:
                database_result = repository.find_by_image_hash(
                    payload.report, payload.image_hash, payload.filename
                )
            except DatabaseDuplicateImageError:
                raise HTTPException(
                    status_code=409,
                    detail={"code": "duplicate_image", "message": "This image was already confirmed with different reviewed data."},
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "invalid_production_data", "message": str(exc)},
                ) from exc
            except SQLAlchemyError as exc:
                logger.error("SQL lookup failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
                raise HTTPException(
                    status_code=503,
                    detail={"code": "sql_server_unavailable", "message": "SQL Server could not confirm this production record."},
                ) from exc

            try:
                workbook_conflicts = manager.inspect_conflicts(payload.report, payload.image_hash)
            except Exception as exc:
                logger.error("Excel preflight failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
                raise HTTPException(
                    status_code=503,
                    detail={"code": "excel_preflight_failed", "message": "The existing workbook could not be checked safely."},
                ) from exc

            if workbook_conflicts.get("duplicate_image"):
                if database_result is None:
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "duplicate_image", "message": "This image already exists in Excel and has not been reconciled with SQL Server."},
                    )
                if database_result.excel_sync_status != "Completed":
                    count = database_result.excel_record_count or max(1, database_result.expected_record_count)
                    try:
                        repository.mark_excel_synced(database_result.production_id, count)
                    except SQLAlchemyError as exc:
                        logger.error("SQL sync status update failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
                        raise HTTPException(
                            status_code=202,
                            detail={
                                "code": "excel_sync_status_pending",
                                "message": "Excel already contains the record; retry to finish SQL sync bookkeeping.",
                                "data": {"production_id": database_result.production_id, "saved": True},
                            },
                        ) from exc
                return APIEnvelope(
                    success=True,
                    request_id=_request_id(request),
                    source="sql_server",
                    cached=False,
                    processing_time_seconds=round(time.perf_counter() - started, 4),
                    data={
                        "saved": True,
                        "already_confirmed": True,
                        "records_added": database_result.excel_record_count or max(1, database_result.expected_record_count),
                        "backup_path": None,
                        "production_id": database_result.production_id,
                    },
                )

            if workbook_conflicts.get("conflicts") and not payload.allow_correction:
                raise HTTPException(
                    status_code=409,
                    detail={"code": "production_conflict", "message": "A matching active production row already exists."},
                )

            if database_result is None or database_result.excel_sync_status != "Completed":
                try:
                    database_result = repository.save_confirmed_report(
                        payload.report,
                        payload.image_hash,
                        payload.filename,
                        payload.allow_correction,
                    )
                except (DatabaseDuplicateImageError, DatabaseRecordConflictError, ConcurrentDatabaseConflict) as exc:
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "production_conflict", "message": "A matching production image or active row already exists."},
                    ) from exc
                except MasterDataError as exc:
                    raise HTTPException(
                        status_code=422,
                        detail={"code": "master_data_not_configured", "message": f"Configure the extracted {exc.kind} codes in SQL Server master data before confirming."},
                    ) from exc
                except ValueError as exc:
                    raise HTTPException(
                        status_code=422,
                        detail={"code": "invalid_production_data", "message": str(exc)},
                    ) from exc
                except SQLAlchemyError as exc:
                    logger.error("SQL save failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
                    raise HTTPException(
                        status_code=503,
                        detail={"code": "sql_server_unavailable", "message": "SQL Server could not save this production record."},
                    ) from exc

        result = build_workflow(manager=manager, settings=request.app.state.settings).invoke(
            {
                "report": payload.report.model_dump(),
                "confirmed": True,
                "filename": payload.filename,
                "image_hash": payload.image_hash,
                "allow_correction": payload.allow_correction,
                "demo_mode": False,
            }
        )
        if not result.get("saved"):
            message = str(result.get("error", ""))
            if "already recorded" in message.lower() or "already exist" in message.lower():
                raise HTTPException(
                    status_code=409,
                    detail={"code": "production_conflict", "message": "A matching production record already exists."},
                )
            if repository is not None and database_result is not None:
                try:
                    repository.mark_excel_failed(database_result.production_id)
                except SQLAlchemyError as exc:
                    logger.error("SQL failure status update failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
                raise HTTPException(
                    status_code=202,
                    detail={
                        "code": "excel_sync_pending",
                        "message": "SQL Server saved the confirmed report, but the Excel update needs a retry.",
                        "data": {"production_id": database_result.production_id, "saved": False, "excel_sync_status": "Pending"},
                    },
                )
            raise HTTPException(
                status_code=500,
                detail={"code": "confirmation_failed", "message": "The production record could not be saved."},
            )
        if repository is not None and database_result is not None:
            try:
                repository.mark_excel_synced(database_result.production_id, result.get("records_added", 0))
            except SQLAlchemyError as exc:
                logger.error("SQL sync status update failed request_id=%s error_type=%s", _request_id(request), type(exc).__name__)
                raise HTTPException(
                    status_code=202,
                    detail={
                        "code": "excel_sync_status_pending",
                        "message": "Excel was updated; retry confirmation to finish SQL sync bookkeeping.",
                        "data": {"production_id": database_result.production_id, "saved": False, "excel_sync_status": "Pending"},
                    },
                ) from exc
        return APIEnvelope(
            success=True,
            request_id=_request_id(request),
            source="excel",
            cached=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
            data={
                "saved": True,
                "records_added": result.get("records_added", 0),
                "backup_path": Path(result["backup_path"]).name if result.get("backup_path") else None,
                **({"production_id": database_result.production_id} if database_result is not None else {}),
            },
        )

    return app


app = create_app()

