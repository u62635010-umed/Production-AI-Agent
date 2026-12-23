-- Power BI star-shaped views over approved production records.
-- Run after src/database/sql/tables.sql and src/database/sql/views.sql.
-- These views do not write to or change production tables.

CREATE OR ALTER VIEW dbo.vw_PbiDimMachine
AS
SELECT MachineID, MachineName, IsActive
FROM dbo.MachineMaster;
GO

CREATE OR ALTER VIEW dbo.vw_PbiDimShift
AS
SELECT ShiftNumber, ShiftName, StartTime, EndTime
FROM (VALUES
    (CONVERT(smallint, 1), CONVERT(nvarchar(20), N'Shift 1'), CONVERT(time(0), '07:00'), CONVERT(time(0), '15:00')),
    (CONVERT(smallint, 2), CONVERT(nvarchar(20), N'Shift 2'), CONVERT(time(0), '15:00'), CONVERT(time(0), '23:00')),
    (CONVERT(smallint, 3), CONVERT(nvarchar(20), N'Shift 3'), CONVERT(time(0), '23:00'), CONVERT(time(0), '07:00'))
) AS ShiftDimension(ShiftNumber, ShiftName, StartTime, EndTime);
GO

CREATE OR ALTER VIEW dbo.vw_PbiDimHour
AS
SELECT HourNumber, HourLabel
FROM (VALUES
    (CONVERT(smallint, 0), CONVERT(nvarchar(40), N'Shift total / no hour')),
    (CONVERT(smallint, 1), CONVERT(nvarchar(40), N'Hour 1')),
    (CONVERT(smallint, 2), CONVERT(nvarchar(40), N'Hour 2')),
    (CONVERT(smallint, 3), CONVERT(nvarchar(40), N'Hour 3')),
    (CONVERT(smallint, 4), CONVERT(nvarchar(40), N'Hour 4')),
    (CONVERT(smallint, 5), CONVERT(nvarchar(40), N'Hour 5')),
    (CONVERT(smallint, 6), CONVERT(nvarchar(40), N'Hour 6')),
    (CONVERT(smallint, 7), CONVERT(nvarchar(40), N'Hour 7')),
    (CONVERT(smallint, 8), CONVERT(nvarchar(40), N'Hour 8'))
) AS HourDimension(HourNumber, HourLabel);
GO

CREATE OR ALTER VIEW dbo.vw_PbiDimComponent
AS
SELECT DISTINCT ComponentName
FROM dbo.vw_ApprovedShiftTarget
WHERE ComponentName IS NOT NULL AND LEN(LTRIM(RTRIM(ComponentName))) > 0;
GO

CREATE OR ALTER VIEW dbo.vw_PbiDimRejection
AS
SELECT RejectionCode, RejectionDescription, IsActive
FROM dbo.RejectionMaster;
GO

CREATE OR ALTER VIEW dbo.vw_PbiDimBreakdown
AS
SELECT BreakdownCode, BreakdownDescription, IsActive
FROM dbo.BreakdownMaster;
GO

-- Grain: one approved hourly record, or the approved shift-total fallback
-- where that shift has no hourly rows. Do not add shift target to this grain.
CREATE OR ALTER VIEW dbo.vw_PbiFactHourlyProduction
AS
SELECT
    HourlyProductionID,
    ProductionID,
    ProductionDate,
    MachineID,
    ShiftNumber,
    ComponentName,
    RecordType,
    COALESCE(HourNumber, CONVERT(smallint, 0)) AS HourNumber,
    HourStartDateTime,
    HourEndDateTime,
    ShotCounter,
    TotalShots,
    OKShots,
    RejectedShots,
    TotalBreakdownMinutes
FROM dbo.vw_ApprovedHourlyProduction
WHERE IncludeInAnalytics = 1;
GO

-- Grain: one approved shift. Targets belong at shift grain to avoid counting
-- the same target once for each hourly record.
CREATE OR ALTER VIEW dbo.vw_PbiFactShiftTarget
AS
SELECT
    ShiftProductionID,
    ProductionID,
    ProductionDate,
    MachineID,
    ShiftNumber,
    ComponentName,
    CavityCount,
    ProductionTarget,
    TargetUnit,
    CASE WHEN LOWER(LTRIM(RTRIM(TargetUnit))) IN ('shot', 'shots')
         THEN ProductionTarget END AS ProductionTargetShots
FROM dbo.vw_ApprovedShiftTarget;
GO

-- Separate detail facts preserve their own grain and avoid multiplying hourly
-- shot totals when a row has multiple rejection or breakdown codes.
CREATE OR ALTER VIEW dbo.vw_PbiFactRejection
AS
SELECT
    rd.RejectionDetailID,
    rd.HourlyProductionID,
    ap.ProductionID,
    ap.ProductionDate,
    ap.MachineID,
    ap.ShiftNumber,
    ap.ComponentName,
    COALESCE(ap.HourNumber, CONVERT(smallint, 0)) AS HourNumber,
    rd.RejectionCode,
    rd.RejectionQuantity
FROM dbo.RejectionDetails rd
INNER JOIN dbo.vw_ApprovedHourlyProduction ap
    ON ap.HourlyProductionID = rd.HourlyProductionID
   AND ap.IncludeInAnalytics = 1
INNER JOIN dbo.RejectionMaster rm
    ON rm.RejectionCode = rd.RejectionCode
   AND rm.IsActive = 1;
GO

CREATE OR ALTER VIEW dbo.vw_PbiFactBreakdown
AS
SELECT
    bd.BreakdownDetailID,
    bd.HourlyProductionID,
    ap.ProductionID,
    ap.ProductionDate,
    ap.MachineID,
    ap.ShiftNumber,
    ap.ComponentName,
    COALESCE(ap.HourNumber, CONVERT(smallint, 0)) AS HourNumber,
    bd.BreakdownCode,
    bd.BreakdownMinutes
FROM dbo.BreakdownDetails bd
INNER JOIN dbo.vw_ApprovedHourlyProduction ap
    ON ap.HourlyProductionID = bd.HourlyProductionID
   AND ap.IncludeInAnalytics = 1
INNER JOIN dbo.BreakdownMaster bm
    ON bm.BreakdownCode = bd.BreakdownCode
   AND bm.IsActive = 1;
GO
