-- Additive SQL Server indexes generated from src.database.models.
-- This script only creates indexes whose names are not already present.
SET XACT_ABORT ON;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_ExtractionLogs_ImageHash_CreatedAt' AND object_id = OBJECT_ID(N'dbo.ExtractionLogs'))
BEGIN
    CREATE INDEX [IX_ExtractionLogs_ImageHash_CreatedAt] ON [ExtractionLogs] ([ImageHash], [CreatedAt]);
END;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_SchedulerLogs_Job_ScheduledTime' AND object_id = OBJECT_ID(N'dbo.SchedulerLogs'))
BEGIN
    CREATE INDEX [IX_SchedulerLogs_Job_ScheduledTime] ON [SchedulerLogs] ([JobName], [ScheduledTime]);
END;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_EmailLogs_ReportID' AND object_id = OBJECT_ID(N'dbo.EmailLogs'))
BEGIN
    CREATE INDEX [IX_EmailLogs_ReportID] ON [EmailLogs] ([ReportID]);
END;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_ProductionHeader_Date_Machine' AND object_id = OBJECT_ID(N'dbo.ProductionHeader'))
BEGIN
    CREATE INDEX [IX_ProductionHeader_Date_Machine] ON [ProductionHeader] ([ProductionDate], [MachineID]);
END;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_ValidationErrors_ProductionID' AND object_id = OBJECT_ID(N'dbo.ValidationErrors'))
BEGIN
    CREATE INDEX [IX_ValidationErrors_ProductionID] ON [ValidationErrors] ([ProductionID]);
END;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_HourlyProduction_Shift_Hour' AND object_id = OBJECT_ID(N'dbo.HourlyProduction'))
BEGIN
    CREATE INDEX [IX_HourlyProduction_Shift_Hour] ON [HourlyProduction] ([ShiftProductionID], [HourNumber]);
END;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_HourlyProduction_RecordKey_Active' AND object_id = OBJECT_ID(N'dbo.HourlyProduction'))
BEGIN
    CREATE UNIQUE INDEX [UX_HourlyProduction_RecordKey_Active] ON [HourlyProduction] ([RecordKey]) WHERE RecordStatus = 'Active';
END;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_BreakdownDetails_HourlyProductionID' AND object_id = OBJECT_ID(N'dbo.BreakdownDetails'))
BEGIN
    CREATE INDEX [IX_BreakdownDetails_HourlyProductionID] ON [BreakdownDetails] ([HourlyProductionID]);
END;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_RejectionDetails_HourlyProductionID' AND object_id = OBJECT_ID(N'dbo.RejectionDetails'))
BEGIN
    CREATE INDEX [IX_RejectionDetails_HourlyProductionID] ON [RejectionDetails] ([HourlyProductionID]);
END;
GO
