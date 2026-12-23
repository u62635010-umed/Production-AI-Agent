-- Additive SQL Server schema generated from src.database.models.
-- Existing tables are left unchanged. Review schema drift before upgrading an existing database.
SET XACT_ABORT ON;
GO
IF OBJECT_ID(N'dbo.BreakdownMaster', N'U') IS NULL
BEGIN
    CREATE TABLE [BreakdownMaster] (
        [BreakdownCode] NVARCHAR(32) NOT NULL,
        [BreakdownDescription] NVARCHAR(250) NOT NULL,
        [IsActive] BIT NOT NULL DEFAULT 1,
        PRIMARY KEY ([BreakdownCode])
    );
END;
GO
IF OBJECT_ID(N'dbo.ExtractionLogs', N'U') IS NULL
BEGIN
    CREATE TABLE [ExtractionLogs] (
        [ExtractionID] INTEGER NOT NULL IDENTITY,
        [ImageHash] VARCHAR(64) NOT NULL,
        [ModelName] NVARCHAR(100) NOT NULL,
        [CacheHit] BIT NOT NULL DEFAULT 0,
        [ProcessingTime] FLOAT NOT NULL,
        [ExtractionStatus] VARCHAR(24) NOT NULL,
        [RequestID] VARCHAR(80) NULL,
        [CreatedAt] DATETIMEOFFSET NOT NULL DEFAULT sysutcdatetime(),
        PRIMARY KEY ([ExtractionID]),
        CONSTRAINT [CK_ExtractionLogs_ProcessingTime] CHECK (ProcessingTime >= 0),
        CONSTRAINT [CK_ExtractionLogs_Status] CHECK (ExtractionStatus IN ('Completed', 'Failed'))
    );
END;
GO
IF OBJECT_ID(N'dbo.MachineMaster', N'U') IS NULL
BEGIN
    CREATE TABLE [MachineMaster] (
        [MachineID] NVARCHAR(50) NOT NULL,
        [MachineName] NVARCHAR(150) NULL,
        [IsActive] BIT NOT NULL DEFAULT 1,
        [CreatedAt] DATETIMEOFFSET NOT NULL DEFAULT sysutcdatetime(),
        PRIMARY KEY ([MachineID])
    );
END;
GO
IF OBJECT_ID(N'dbo.RejectionMaster', N'U') IS NULL
BEGIN
    CREATE TABLE [RejectionMaster] (
        [RejectionCode] NVARCHAR(32) NOT NULL,
        [RejectionDescription] NVARCHAR(250) NOT NULL,
        [IsActive] BIT NOT NULL DEFAULT 1,
        PRIMARY KEY ([RejectionCode])
    );
END;
GO
IF OBJECT_ID(N'dbo.ReportHistory', N'U') IS NULL
BEGIN
    CREATE TABLE [ReportHistory] (
        [ReportID] INTEGER NOT NULL IDENTITY,
        [ReportType] VARCHAR(16) NOT NULL,
        [StartDate] DATE NOT NULL,
        [EndDate] DATE NOT NULL,
        [FilePath] NVARCHAR(450) NOT NULL,
        [GeneratedAt] DATETIMEOFFSET NOT NULL DEFAULT sysutcdatetime(),
        [ReportStatus] VARCHAR(16) NOT NULL DEFAULT 'Generated',
        PRIMARY KEY ([ReportID]),
        CONSTRAINT [CK_ReportHistory_Type] CHECK (ReportType IN ('daily', 'monthly', 'quarterly')),
        CONSTRAINT [CK_ReportHistory_Status] CHECK (ReportStatus IN ('Generated', 'Failed')),
        CONSTRAINT [UQ_ReportHistory_FilePath] UNIQUE ([FilePath]),
        CONSTRAINT [CK_ReportHistory_DateRange] CHECK (EndDate >= StartDate)
    );
END;
GO
IF OBJECT_ID(N'dbo.SchedulerLogs', N'U') IS NULL
BEGIN
    CREATE TABLE [SchedulerLogs] (
        [JobID] INTEGER NOT NULL IDENTITY,
        [JobName] NVARCHAR(120) NOT NULL,
        [ScheduledTime] DATETIMEOFFSET NOT NULL,
        [ExecutionTime] FLOAT NULL,
        [ExecutionStatus] VARCHAR(16) NOT NULL,
        [ErrorMessage] NVARCHAR(1000) NULL,
        [CreatedAt] DATETIMEOFFSET NOT NULL DEFAULT sysutcdatetime(),
        PRIMARY KEY ([JobID]),
        CONSTRAINT [CK_SchedulerLogs_Status] CHECK (ExecutionStatus IN ('Running', 'Succeeded', 'Failed', 'Skipped'))
    );
END;
GO
IF OBJECT_ID(N'dbo.EmailLogs', N'U') IS NULL
BEGIN
    CREATE TABLE [EmailLogs] (
        [EmailLogID] INTEGER NOT NULL IDENTITY,
        [ReportID] INTEGER NULL,
        [DeliveryKey] VARCHAR(400) NOT NULL,
        [Recipient] NVARCHAR(320) NOT NULL,
        [EmailStatus] VARCHAR(16) NOT NULL,
        [SentAt] DATETIMEOFFSET NULL,
        [RetryCount] INTEGER NOT NULL DEFAULT 0,
        [ErrorMessage] NVARCHAR(1000) NULL,
        PRIMARY KEY ([EmailLogID]),
        CONSTRAINT [CK_EmailLogs_Status] CHECK (EmailStatus IN ('DryRun', 'Sent', 'Failed', 'Skipped')),
        CONSTRAINT [CK_EmailLogs_RetryCount] CHECK (RetryCount >= 0),
        CONSTRAINT [UQ_EmailLogs_DeliveryKey] UNIQUE ([DeliveryKey]),
        FOREIGN KEY([ReportID]) REFERENCES [ReportHistory] ([ReportID])
    );
END;
GO
IF OBJECT_ID(N'dbo.ProductionHeader', N'U') IS NULL
BEGIN
    CREATE TABLE [ProductionHeader] (
        [ProductionID] INTEGER NOT NULL IDENTITY,
        [ProductionDate] DATE NOT NULL,
        [MachineID] NVARCHAR(50) NOT NULL,
        [ImageHash] VARCHAR(64) NOT NULL,
        [PayloadHash] VARCHAR(64) NOT NULL,
        [SourceFileName] NVARCHAR(255) NOT NULL,
        [FieldStatusJson] NVARCHAR(max) NOT NULL DEFAULT N'{}',
        [ExtractionStatus] VARCHAR(24) NOT NULL DEFAULT 'Completed',
        [ValidationStatus] VARCHAR(24) NOT NULL DEFAULT 'Validated',
        [RecordStatus] VARCHAR(24) NOT NULL DEFAULT 'Pending',
        [CorrectionOfProductionID] INTEGER NULL,
        [ExcelSyncStatus] VARCHAR(24) NOT NULL DEFAULT 'Pending',
        [ExcelRecordCount] INTEGER NOT NULL DEFAULT 0,
        [CreatedAt] DATETIMEOFFSET NOT NULL DEFAULT sysutcdatetime(),
        [UpdatedAt] DATETIMEOFFSET NOT NULL DEFAULT sysutcdatetime(),
        [ApprovedAt] DATETIMEOFFSET NULL,
        PRIMARY KEY ([ProductionID]),
        CONSTRAINT [UQ_ProductionHeader_ImageHash] UNIQUE ([ImageHash]),
        CONSTRAINT [CK_ProductionHeader_ImageHashLength] CHECK (LEN(ImageHash) = 64),
        CONSTRAINT [CK_ProductionHeader_PayloadHashLength] CHECK (LEN(PayloadHash) = 64),
        CONSTRAINT [CK_ProductionHeader_ExtractionStatus] CHECK (ExtractionStatus IN ('Completed', 'Failed')),
        CONSTRAINT [CK_ProductionHeader_ValidationStatus] CHECK (ValidationStatus IN ('ReviewRequired', 'Validated', 'Approved')),
        CONSTRAINT [CK_ProductionHeader_RecordStatus] CHECK (RecordStatus IN ('Pending', 'Approved', 'Superseded', 'Rejected')),
        CONSTRAINT [CK_ProductionHeader_ExcelSyncStatus] CHECK (ExcelSyncStatus IN ('Pending', 'Completed', 'Failed')),
        CONSTRAINT [CK_ProductionHeader_ExcelRecordCount] CHECK (ExcelRecordCount >= 0),
        CONSTRAINT [CK_ProductionHeader_FieldStatusJson] CHECK (ISJSON(FieldStatusJson) = 1),
        FOREIGN KEY([MachineID]) REFERENCES [MachineMaster] ([MachineID]),
        FOREIGN KEY([CorrectionOfProductionID]) REFERENCES [ProductionHeader] ([ProductionID])
    );
END;
GO
IF OBJECT_ID(N'dbo.ShiftProduction', N'U') IS NULL
BEGIN
    CREATE TABLE [ShiftProduction] (
        [ShiftProductionID] INTEGER NOT NULL IDENTITY,
        [ProductionID] INTEGER NOT NULL,
        [ShiftNumber] SMALLINT NOT NULL,
        [ComponentName] NVARCHAR(200) NULL,
        [CavityCount] SMALLINT NULL,
        [ProductionTarget] INTEGER NULL,
        [TargetUnit] NVARCHAR(40) NULL,
        [HeatNumber] NVARCHAR(100) NULL,
        [OperatorName] NVARCHAR(150) NULL,
        [OperatorSignature] NVARCHAR(150) NULL,
        [ShiftICSignature] NVARCHAR(150) NULL,
        [ShiftStartTime] DATETIMEOFFSET NULL,
        [ShiftEndTime] DATETIMEOFFSET NULL,
        [Remarks] NVARCHAR(max) NULL,
        PRIMARY KEY ([ShiftProductionID]),
        CONSTRAINT [UQ_ShiftProduction_Production_Shift] UNIQUE ([ProductionID], [ShiftNumber]),
        CONSTRAINT [CK_ShiftProduction_ShiftNumber] CHECK (ShiftNumber BETWEEN 1 AND 3),
        CONSTRAINT [CK_ShiftProduction_CavityCount] CHECK (CavityCount IS NULL OR CavityCount >= 0),
        CONSTRAINT [CK_ShiftProduction_Target] CHECK (ProductionTarget IS NULL OR ProductionTarget >= 0),
        CONSTRAINT [CK_ShiftProduction_TimeRange] CHECK (ShiftEndTime IS NULL OR ShiftStartTime IS NULL OR ShiftEndTime > ShiftStartTime),
        FOREIGN KEY([ProductionID]) REFERENCES [ProductionHeader] ([ProductionID])
    );
END;
GO
IF OBJECT_ID(N'dbo.ValidationErrors', N'U') IS NULL
BEGIN
    CREATE TABLE [ValidationErrors] (
        [ValidationErrorID] INTEGER NOT NULL IDENTITY,
        [ProductionID] INTEGER NOT NULL,
        [FieldName] NVARCHAR(150) NOT NULL,
        [ExtractedValue] NVARCHAR(max) NULL,
        [CorrectedValue] NVARCHAR(max) NULL,
        [ErrorMessage] NVARCHAR(1000) NOT NULL,
        [ResolutionStatus] VARCHAR(24) NOT NULL DEFAULT 'Open',
        [CreatedAt] DATETIMEOFFSET NOT NULL DEFAULT sysutcdatetime(),
        PRIMARY KEY ([ValidationErrorID]),
        CONSTRAINT [CK_ValidationErrors_Status] CHECK (ResolutionStatus IN ('Open', 'Corrected', 'AcceptedBlank', 'Rejected')),
        FOREIGN KEY([ProductionID]) REFERENCES [ProductionHeader] ([ProductionID])
    );
END;
GO
IF OBJECT_ID(N'dbo.HourlyProduction', N'U') IS NULL
BEGIN
    CREATE TABLE [HourlyProduction] (
        [HourlyProductionID] INTEGER NOT NULL IDENTITY,
        [ShiftProductionID] INTEGER NULL,
        [RecordType] VARCHAR(16) NOT NULL,
        [HourNumber] SMALLINT NULL,
        [RecordKey] VARCHAR(200) NOT NULL,
        [FieldStatusJson] NVARCHAR(max) NOT NULL DEFAULT N'{}',
        [HourStartDateTime] DATETIMEOFFSET NULL,
        [HourEndDateTime] DATETIMEOFFSET NULL,
        [ShotCounter] BIGINT NULL,
        [TotalShots] BIGINT NULL,
        [OKShots] BIGINT NULL,
        [RejectedShots] BIGINT NULL,
        [TotalBreakdownMinutes] INTEGER NULL,
        [ValidationStatus] VARCHAR(24) NOT NULL DEFAULT 'Validated',
        [RecordStatus] VARCHAR(24) NOT NULL DEFAULT 'Active',
        [TypeOfRejection] NVARCHAR(150) NULL,
        [RejectionCode] NVARCHAR(32) NULL,
        [RejectionReason] NVARCHAR(250) NULL,
        [TypeOfBreakdown] NVARCHAR(150) NULL,
        [BreakdownCode] NVARCHAR(32) NULL,
        [BreakdownReason] NVARCHAR(250) NULL,
        [ProducedParts] BIGINT NULL,
        [Remarks] NVARCHAR(max) NULL,
        PRIMARY KEY ([HourlyProductionID]),
        CONSTRAINT [CK_HourlyProduction_RecordType] CHECK (RecordType IN ('hourly', 'shift_total', 'report')),
        CONSTRAINT [CK_HourlyProduction_RecordShape] CHECK ((RecordType = 'hourly' AND ShiftProductionID IS NOT NULL AND HourNumber BETWEEN 1 AND 8) OR (RecordType = 'shift_total' AND ShiftProductionID IS NOT NULL AND HourNumber IS NULL) OR (RecordType = 'report' AND ShiftProductionID IS NULL AND HourNumber IS NULL)),
        CONSTRAINT [CK_HourlyProduction_HourNumber] CHECK (HourNumber IS NULL OR HourNumber BETWEEN 1 AND 8),
        CONSTRAINT [CK_HourlyProduction_ShotCounter] CHECK (ShotCounter IS NULL OR ShotCounter >= 0),
        CONSTRAINT [CK_HourlyProduction_TotalShots] CHECK (TotalShots IS NULL OR TotalShots >= 0),
        CONSTRAINT [CK_HourlyProduction_OKShots] CHECK (OKShots IS NULL OR OKShots >= 0),
        CONSTRAINT [CK_HourlyProduction_RejectedShots] CHECK (RejectedShots IS NULL OR RejectedShots >= 0),
        CONSTRAINT [CK_HourlyProduction_BreakdownMinutes] CHECK (TotalBreakdownMinutes IS NULL OR TotalBreakdownMinutes >= 0),
        CONSTRAINT [CK_HourlyProduction_ValidationStatus] CHECK (ValidationStatus IN ('ReviewRequired', 'Validated', 'Approved')),
        CONSTRAINT [CK_HourlyProduction_FieldStatusJson] CHECK (ISJSON(FieldStatusJson) = 1),
        CONSTRAINT [CK_HourlyProduction_RecordStatus] CHECK (RecordStatus IN ('Active', 'Superseded')),
        CONSTRAINT [CK_HourlyProduction_TimeRange] CHECK (HourEndDateTime IS NULL OR HourStartDateTime IS NULL OR HourEndDateTime > HourStartDateTime),
        FOREIGN KEY([ShiftProductionID]) REFERENCES [ShiftProduction] ([ShiftProductionID])
    );
END;
GO
IF OBJECT_ID(N'dbo.BreakdownDetails', N'U') IS NULL
BEGIN
    CREATE TABLE [BreakdownDetails] (
        [BreakdownDetailID] INTEGER NOT NULL IDENTITY,
        [HourlyProductionID] INTEGER NOT NULL,
        [BreakdownCode] NVARCHAR(32) NOT NULL,
        [BreakdownMinutes] INTEGER NOT NULL,
        PRIMARY KEY ([BreakdownDetailID]),
        CONSTRAINT [CK_BreakdownDetails_Minutes] CHECK (BreakdownMinutes >= 0),
        CONSTRAINT [UQ_BreakdownDetails_Hourly_Code] UNIQUE ([HourlyProductionID], [BreakdownCode]),
        FOREIGN KEY([HourlyProductionID]) REFERENCES [HourlyProduction] ([HourlyProductionID]),
        FOREIGN KEY([BreakdownCode]) REFERENCES [BreakdownMaster] ([BreakdownCode])
    );
END;
GO
IF OBJECT_ID(N'dbo.RejectionDetails', N'U') IS NULL
BEGIN
    CREATE TABLE [RejectionDetails] (
        [RejectionDetailID] INTEGER NOT NULL IDENTITY,
        [HourlyProductionID] INTEGER NOT NULL,
        [RejectionCode] NVARCHAR(32) NOT NULL,
        [RejectionQuantity] BIGINT NOT NULL,
        PRIMARY KEY ([RejectionDetailID]),
        CONSTRAINT [CK_RejectionDetails_Quantity] CHECK (RejectionQuantity >= 0),
        CONSTRAINT [UQ_RejectionDetails_Hourly_Code] UNIQUE ([HourlyProductionID], [RejectionCode]),
        FOREIGN KEY([HourlyProductionID]) REFERENCES [HourlyProduction] ([HourlyProductionID]),
        FOREIGN KEY([RejectionCode]) REFERENCES [RejectionMaster] ([RejectionCode])
    );
END;
GO
