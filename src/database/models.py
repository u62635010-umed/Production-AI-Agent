from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Unicode,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.dialects.mssql import DATE


def utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class MachineMaster(Base):
    __tablename__ = "MachineMaster"

    machine_id: Mapped[str] = mapped_column("MachineID", Unicode(50), primary_key=True)
    machine_name: Mapped[str | None] = mapped_column("MachineName", Unicode(150))
    is_active: Mapped[bool] = mapped_column("IsActive", Boolean, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column("CreatedAt", DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())

    production_headers: Mapped[list["ProductionHeader"]] = relationship(back_populates="machine")


class ProductionHeader(Base):
    __tablename__ = "ProductionHeader"
    __table_args__ = (
        UniqueConstraint("ImageHash", name="UQ_ProductionHeader_ImageHash"),
        CheckConstraint("LEN(ImageHash) = 64", name="CK_ProductionHeader_ImageHashLength"),
        CheckConstraint("LEN(PayloadHash) = 64", name="CK_ProductionHeader_PayloadHashLength"),
        CheckConstraint("ExtractionStatus IN ('Completed', 'Failed')", name="CK_ProductionHeader_ExtractionStatus"),
        CheckConstraint("ValidationStatus IN ('ReviewRequired', 'Validated', 'Approved')", name="CK_ProductionHeader_ValidationStatus"),
        CheckConstraint("RecordStatus IN ('Pending', 'Approved', 'Superseded', 'Rejected')", name="CK_ProductionHeader_RecordStatus"),
        CheckConstraint("ExcelSyncStatus IN ('Pending', 'Completed', 'Failed')", name="CK_ProductionHeader_ExcelSyncStatus"),
        CheckConstraint("ExcelRecordCount >= 0", name="CK_ProductionHeader_ExcelRecordCount"),
        CheckConstraint("ISJSON(FieldStatusJson) = 1", name="CK_ProductionHeader_FieldStatusJson"),
        Index("IX_ProductionHeader_Date_Machine", "ProductionDate", "MachineID"),
    )

    production_id: Mapped[int] = mapped_column("ProductionID", Integer, primary_key=True, autoincrement=True)
    production_date: Mapped[date] = mapped_column("ProductionDate", DATE, nullable=False)
    machine_id: Mapped[str] = mapped_column("MachineID", Unicode(50), ForeignKey("MachineMaster.MachineID"), nullable=False)
    image_hash: Mapped[str] = mapped_column("ImageHash", String(64), nullable=False)
    payload_hash: Mapped[str] = mapped_column("PayloadHash", String(64), nullable=False)
    source_file_name: Mapped[str] = mapped_column("SourceFileName", Unicode(255), nullable=False)
    field_status_json: Mapped[str] = mapped_column("FieldStatusJson", Unicode(None), nullable=False, server_default=text("N'{}'"))
    extraction_status: Mapped[str] = mapped_column("ExtractionStatus", String(24), nullable=False, server_default=text("'Completed'"))
    validation_status: Mapped[str] = mapped_column("ValidationStatus", String(24), nullable=False, server_default=text("'Validated'"))
    record_status: Mapped[str] = mapped_column("RecordStatus", String(24), nullable=False, server_default=text("'Pending'"))
    correction_of_production_id: Mapped[int | None] = mapped_column(
        "CorrectionOfProductionID", Integer, ForeignKey("ProductionHeader.ProductionID")
    )
    excel_sync_status: Mapped[str] = mapped_column("ExcelSyncStatus", String(24), nullable=False, server_default=text("'Pending'"))
    excel_record_count: Mapped[int] = mapped_column("ExcelRecordCount", Integer, nullable=False, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column("CreatedAt", DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())
    updated_at: Mapped[datetime] = mapped_column("UpdatedAt", DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime(), onupdate=utc_now)
    approved_at: Mapped[datetime | None] = mapped_column("ApprovedAt", DateTime(timezone=True))

    machine: Mapped[MachineMaster] = relationship(back_populates="production_headers")
    correction_of: Mapped["ProductionHeader | None"] = relationship(remote_side=[production_id])
    shifts: Mapped[list["ShiftProduction"]] = relationship(back_populates="production", cascade="all, delete-orphan")
    validation_errors: Mapped[list["ValidationError"]] = relationship(back_populates="production")


class ShiftProduction(Base):
    __tablename__ = "ShiftProduction"
    __table_args__ = (
        UniqueConstraint("ProductionID", "ShiftNumber", name="UQ_ShiftProduction_Production_Shift"),
        CheckConstraint("ShiftNumber BETWEEN 1 AND 3", name="CK_ShiftProduction_ShiftNumber"),
        CheckConstraint("CavityCount IS NULL OR CavityCount >= 0", name="CK_ShiftProduction_CavityCount"),
        CheckConstraint("ProductionTarget IS NULL OR ProductionTarget >= 0", name="CK_ShiftProduction_Target"),
        CheckConstraint("ShiftEndTime IS NULL OR ShiftStartTime IS NULL OR ShiftEndTime > ShiftStartTime", name="CK_ShiftProduction_TimeRange"),
    )

    shift_production_id: Mapped[int] = mapped_column("ShiftProductionID", Integer, primary_key=True, autoincrement=True)
    production_id: Mapped[int] = mapped_column("ProductionID", Integer, ForeignKey("ProductionHeader.ProductionID"), nullable=False)
    shift_number: Mapped[int] = mapped_column("ShiftNumber", SmallInteger, nullable=False)
    component_name: Mapped[str | None] = mapped_column("ComponentName", Unicode(200))
    cavity_count: Mapped[int | None] = mapped_column("CavityCount", SmallInteger)
    production_target: Mapped[int | None] = mapped_column("ProductionTarget", Integer)
    target_unit: Mapped[str | None] = mapped_column("TargetUnit", Unicode(40))
    heat_number: Mapped[str | None] = mapped_column("HeatNumber", Unicode(100))
    operator_name: Mapped[str | None] = mapped_column("OperatorName", Unicode(150))
    operator_signature: Mapped[str | None] = mapped_column("OperatorSignature", Unicode(150))
    shift_ic_signature: Mapped[str | None] = mapped_column("ShiftICSignature", Unicode(150))
    shift_start_time: Mapped[datetime | None] = mapped_column("ShiftStartTime", DateTime(timezone=True))
    shift_end_time: Mapped[datetime | None] = mapped_column("ShiftEndTime", DateTime(timezone=True))
    remarks: Mapped[str | None] = mapped_column("Remarks", Unicode(None))

    production: Mapped[ProductionHeader] = relationship(back_populates="shifts")
    hourly_records: Mapped[list["HourlyProduction"]] = relationship(back_populates="shift", cascade="all, delete-orphan")


class HourlyProduction(Base):
    __tablename__ = "HourlyProduction"
    __table_args__ = (
        CheckConstraint("RecordType IN ('hourly', 'shift_total', 'report')", name="CK_HourlyProduction_RecordType"),
        CheckConstraint(
            "(RecordType = 'hourly' AND ShiftProductionID IS NOT NULL AND HourNumber BETWEEN 1 AND 8) "
            "OR (RecordType = 'shift_total' AND ShiftProductionID IS NOT NULL AND HourNumber IS NULL) "
            "OR (RecordType = 'report' AND ShiftProductionID IS NULL AND HourNumber IS NULL)",
            name="CK_HourlyProduction_RecordShape",
        ),
        CheckConstraint("HourNumber IS NULL OR HourNumber BETWEEN 1 AND 8", name="CK_HourlyProduction_HourNumber"),
        CheckConstraint("ShotCounter IS NULL OR ShotCounter >= 0", name="CK_HourlyProduction_ShotCounter"),
        CheckConstraint("TotalShots IS NULL OR TotalShots >= 0", name="CK_HourlyProduction_TotalShots"),
        CheckConstraint("OKShots IS NULL OR OKShots >= 0", name="CK_HourlyProduction_OKShots"),
        CheckConstraint("RejectedShots IS NULL OR RejectedShots >= 0", name="CK_HourlyProduction_RejectedShots"),
        CheckConstraint("TotalBreakdownMinutes IS NULL OR TotalBreakdownMinutes >= 0", name="CK_HourlyProduction_BreakdownMinutes"),
        CheckConstraint("ValidationStatus IN ('ReviewRequired', 'Validated', 'Approved')", name="CK_HourlyProduction_ValidationStatus"),
        CheckConstraint("ISJSON(FieldStatusJson) = 1", name="CK_HourlyProduction_FieldStatusJson"),
        CheckConstraint("RecordStatus IN ('Active', 'Superseded')", name="CK_HourlyProduction_RecordStatus"),
        CheckConstraint("HourEndDateTime IS NULL OR HourStartDateTime IS NULL OR HourEndDateTime > HourStartDateTime", name="CK_HourlyProduction_TimeRange"),
        Index(
            "UX_HourlyProduction_RecordKey_Active",
            "RecordKey",
            unique=True,
            mssql_where=text("RecordStatus = 'Active'"),
        ),
        Index("IX_HourlyProduction_Shift_Hour", "ShiftProductionID", "HourNumber"),
    )

    hourly_production_id: Mapped[int] = mapped_column("HourlyProductionID", Integer, primary_key=True, autoincrement=True)
    shift_production_id: Mapped[int | None] = mapped_column("ShiftProductionID", Integer, ForeignKey("ShiftProduction.ShiftProductionID"))
    record_type: Mapped[str] = mapped_column("RecordType", String(16), nullable=False)
    hour_number: Mapped[int | None] = mapped_column("HourNumber", SmallInteger)
    record_key: Mapped[str] = mapped_column("RecordKey", String(200), nullable=False)
    field_status_json: Mapped[str] = mapped_column("FieldStatusJson", Unicode(None), nullable=False, server_default=text("N'{}'"))
    hour_start_datetime: Mapped[datetime | None] = mapped_column("HourStartDateTime", DateTime(timezone=True))
    hour_end_datetime: Mapped[datetime | None] = mapped_column("HourEndDateTime", DateTime(timezone=True))
    shot_counter: Mapped[int | None] = mapped_column("ShotCounter", BigInteger)
    total_shots: Mapped[int | None] = mapped_column("TotalShots", BigInteger)
    ok_shots: Mapped[int | None] = mapped_column("OKShots", BigInteger)
    rejected_shots: Mapped[int | None] = mapped_column("RejectedShots", BigInteger)
    total_breakdown_minutes: Mapped[int | None] = mapped_column("TotalBreakdownMinutes", Integer)
    validation_status: Mapped[str] = mapped_column("ValidationStatus", String(24), nullable=False, server_default=text("'Validated'"))
    record_status: Mapped[str] = mapped_column("RecordStatus", String(24), nullable=False, server_default=text("'Active'"))
    type_of_rejection: Mapped[str | None] = mapped_column("TypeOfRejection", Unicode(150))
    rejection_code: Mapped[str | None] = mapped_column("RejectionCode", Unicode(32))
    rejection_reason: Mapped[str | None] = mapped_column("RejectionReason", Unicode(250))
    type_of_breakdown: Mapped[str | None] = mapped_column("TypeOfBreakdown", Unicode(150))
    breakdown_code: Mapped[str | None] = mapped_column("BreakdownCode", Unicode(32))
    breakdown_reason: Mapped[str | None] = mapped_column("BreakdownReason", Unicode(250))
    produced_parts: Mapped[int | None] = mapped_column("ProducedParts", BigInteger)
    remarks: Mapped[str | None] = mapped_column("Remarks", Unicode(None))

    shift: Mapped[ShiftProduction | None] = relationship(back_populates="hourly_records")
    rejection_details: Mapped[list["RejectionDetail"]] = relationship(back_populates="hourly_record", cascade="all, delete-orphan")
    breakdown_details: Mapped[list["BreakdownDetail"]] = relationship(back_populates="hourly_record", cascade="all, delete-orphan")


class RejectionMaster(Base):
    __tablename__ = "RejectionMaster"

    rejection_code: Mapped[str] = mapped_column("RejectionCode", Unicode(32), primary_key=True)
    rejection_description: Mapped[str] = mapped_column("RejectionDescription", Unicode(250), nullable=False)
    is_active: Mapped[bool] = mapped_column("IsActive", Boolean, nullable=False, server_default=text("1"))

    details: Mapped[list["RejectionDetail"]] = relationship(back_populates="rejection")


class RejectionDetail(Base):
    __tablename__ = "RejectionDetails"
    __table_args__ = (
        CheckConstraint("RejectionQuantity >= 0", name="CK_RejectionDetails_Quantity"),
        UniqueConstraint("HourlyProductionID", "RejectionCode", name="UQ_RejectionDetails_Hourly_Code"),
        Index("IX_RejectionDetails_HourlyProductionID", "HourlyProductionID"),
    )

    rejection_detail_id: Mapped[int] = mapped_column("RejectionDetailID", Integer, primary_key=True, autoincrement=True)
    hourly_production_id: Mapped[int] = mapped_column("HourlyProductionID", Integer, ForeignKey("HourlyProduction.HourlyProductionID"), nullable=False)
    rejection_code: Mapped[str] = mapped_column("RejectionCode", Unicode(32), ForeignKey("RejectionMaster.RejectionCode"), nullable=False)
    rejection_quantity: Mapped[int] = mapped_column("RejectionQuantity", BigInteger, nullable=False)

    hourly_record: Mapped[HourlyProduction] = relationship(back_populates="rejection_details")
    rejection: Mapped[RejectionMaster] = relationship(back_populates="details")


class BreakdownMaster(Base):
    __tablename__ = "BreakdownMaster"

    breakdown_code: Mapped[str] = mapped_column("BreakdownCode", Unicode(32), primary_key=True)
    breakdown_description: Mapped[str] = mapped_column("BreakdownDescription", Unicode(250), nullable=False)
    is_active: Mapped[bool] = mapped_column("IsActive", Boolean, nullable=False, server_default=text("1"))

    details: Mapped[list["BreakdownDetail"]] = relationship(back_populates="breakdown")


class BreakdownDetail(Base):
    __tablename__ = "BreakdownDetails"
    __table_args__ = (
        CheckConstraint("BreakdownMinutes >= 0", name="CK_BreakdownDetails_Minutes"),
        UniqueConstraint("HourlyProductionID", "BreakdownCode", name="UQ_BreakdownDetails_Hourly_Code"),
        Index("IX_BreakdownDetails_HourlyProductionID", "HourlyProductionID"),
    )

    breakdown_detail_id: Mapped[int] = mapped_column("BreakdownDetailID", Integer, primary_key=True, autoincrement=True)
    hourly_production_id: Mapped[int] = mapped_column("HourlyProductionID", Integer, ForeignKey("HourlyProduction.HourlyProductionID"), nullable=False)
    breakdown_code: Mapped[str] = mapped_column("BreakdownCode", Unicode(32), ForeignKey("BreakdownMaster.BreakdownCode"), nullable=False)
    breakdown_minutes: Mapped[int] = mapped_column("BreakdownMinutes", Integer, nullable=False)

    hourly_record: Mapped[HourlyProduction] = relationship(back_populates="breakdown_details")
    breakdown: Mapped[BreakdownMaster] = relationship(back_populates="details")


class ExtractionLog(Base):
    __tablename__ = "ExtractionLogs"
    __table_args__ = (
        CheckConstraint("ProcessingTime >= 0", name="CK_ExtractionLogs_ProcessingTime"),
        CheckConstraint("ExtractionStatus IN ('Completed', 'Failed')", name="CK_ExtractionLogs_Status"),
        Index("IX_ExtractionLogs_ImageHash_CreatedAt", "ImageHash", "CreatedAt"),
    )

    extraction_id: Mapped[int] = mapped_column("ExtractionID", Integer, primary_key=True, autoincrement=True)
    image_hash: Mapped[str] = mapped_column("ImageHash", String(64), nullable=False)
    model_name: Mapped[str] = mapped_column("ModelName", Unicode(100), nullable=False)
    cache_hit: Mapped[bool] = mapped_column("CacheHit", Boolean, nullable=False, server_default=text("0"))
    processing_time: Mapped[float] = mapped_column("ProcessingTime", Float, nullable=False)
    extraction_status: Mapped[str] = mapped_column("ExtractionStatus", String(24), nullable=False)
    request_id: Mapped[str | None] = mapped_column("RequestID", String(80))
    created_at: Mapped[datetime] = mapped_column("CreatedAt", DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())


class ValidationError(Base):
    __tablename__ = "ValidationErrors"
    __table_args__ = (
        CheckConstraint("ResolutionStatus IN ('Open', 'Corrected', 'AcceptedBlank', 'Rejected')", name="CK_ValidationErrors_Status"),
        Index("IX_ValidationErrors_ProductionID", "ProductionID"),
    )

    validation_error_id: Mapped[int] = mapped_column("ValidationErrorID", Integer, primary_key=True, autoincrement=True)
    production_id: Mapped[int] = mapped_column("ProductionID", Integer, ForeignKey("ProductionHeader.ProductionID"), nullable=False)
    field_name: Mapped[str] = mapped_column("FieldName", Unicode(150), nullable=False)
    extracted_value: Mapped[str | None] = mapped_column("ExtractedValue", Unicode(None))
    corrected_value: Mapped[str | None] = mapped_column("CorrectedValue", Unicode(None))
    error_message: Mapped[str] = mapped_column("ErrorMessage", Unicode(1000), nullable=False)
    resolution_status: Mapped[str] = mapped_column("ResolutionStatus", String(24), nullable=False, server_default=text("'Open'"))
    created_at: Mapped[datetime] = mapped_column("CreatedAt", DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())

    production: Mapped[ProductionHeader] = relationship(back_populates="validation_errors")


class ReportHistory(Base):
    __tablename__ = "ReportHistory"
    __table_args__ = (
        CheckConstraint("ReportType IN ('daily', 'monthly', 'quarterly')", name="CK_ReportHistory_Type"),
        CheckConstraint("ReportStatus IN ('Generated', 'Failed')", name="CK_ReportHistory_Status"),
        UniqueConstraint("FilePath", name="UQ_ReportHistory_FilePath"),
        CheckConstraint("EndDate >= StartDate", name="CK_ReportHistory_DateRange"),
    )

    report_id: Mapped[int] = mapped_column("ReportID", Integer, primary_key=True, autoincrement=True)
    report_type: Mapped[str] = mapped_column("ReportType", String(16), nullable=False)
    start_date: Mapped[date] = mapped_column("StartDate", DATE, nullable=False)
    end_date: Mapped[date] = mapped_column("EndDate", DATE, nullable=False)
    file_path: Mapped[str] = mapped_column("FilePath", Unicode(450), nullable=False)
    generated_at: Mapped[datetime] = mapped_column("GeneratedAt", DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())
    report_status: Mapped[str] = mapped_column("ReportStatus", String(16), nullable=False, server_default=text("'Generated'"))

    email_logs: Mapped[list["EmailLog"]] = relationship(back_populates="report")


class EmailLog(Base):
    __tablename__ = "EmailLogs"
    __table_args__ = (
        CheckConstraint("EmailStatus IN ('DryRun', 'Sent', 'Failed', 'Skipped')", name="CK_EmailLogs_Status"),
        CheckConstraint("RetryCount >= 0", name="CK_EmailLogs_RetryCount"),
        UniqueConstraint("DeliveryKey", name="UQ_EmailLogs_DeliveryKey"),
        Index("IX_EmailLogs_ReportID", "ReportID"),
    )

    email_log_id: Mapped[int] = mapped_column("EmailLogID", Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int | None] = mapped_column("ReportID", Integer, ForeignKey("ReportHistory.ReportID"))
    delivery_key: Mapped[str] = mapped_column("DeliveryKey", String(400), nullable=False)
    recipient: Mapped[str] = mapped_column("Recipient", Unicode(320), nullable=False)
    email_status: Mapped[str] = mapped_column("EmailStatus", String(16), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column("SentAt", DateTime(timezone=True))
    retry_count: Mapped[int] = mapped_column("RetryCount", Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column("ErrorMessage", Unicode(1000))

    report: Mapped[ReportHistory | None] = relationship(back_populates="email_logs")


class SchedulerLog(Base):
    __tablename__ = "SchedulerLogs"
    __table_args__ = (
        CheckConstraint("ExecutionStatus IN ('Running', 'Succeeded', 'Failed', 'Skipped')", name="CK_SchedulerLogs_Status"),
        Index("IX_SchedulerLogs_Job_ScheduledTime", "JobName", "ScheduledTime"),
    )

    job_id: Mapped[int] = mapped_column("JobID", Integer, primary_key=True, autoincrement=True)
    job_name: Mapped[str] = mapped_column("JobName", Unicode(120), nullable=False)
    scheduled_time: Mapped[datetime] = mapped_column("ScheduledTime", DateTime(timezone=True), nullable=False)
    execution_time: Mapped[float | None] = mapped_column("ExecutionTime", Float)
    execution_status: Mapped[str] = mapped_column("ExecutionStatus", String(16), nullable=False)
    error_message: Mapped[str | None] = mapped_column("ErrorMessage", Unicode(1000))
    created_at: Mapped[datetime] = mapped_column("CreatedAt", DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())

