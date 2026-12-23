-- Additive SQL Server reporting views. Existing views are left unchanged.
-- Run after tables.sql and indexes.sql in SSMS.
IF OBJECT_ID(N'dbo.vw_ApprovedHourlyProduction', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_ApprovedHourlyProduction AS
    SELECT
        h.HourlyProductionID,
        p.ProductionID,
        p.ProductionDate,
        p.MachineID,
        p.SourceFileName,
        s.ShiftNumber,
        s.ComponentName,
        s.CavityCount,
        s.ProductionTarget,
        s.TargetUnit,
        s.OperatorName,
        h.RecordType,
        h.HourNumber,
        h.HourStartDateTime,
        h.HourEndDateTime,
        CASE WHEN h.HourStartDateTime IS NOT NULL AND h.HourEndDateTime IS NOT NULL
             THEN DATEDIFF(MINUTE, h.HourStartDateTime, h.HourEndDateTime) END AS PlannedMinutes,
        h.ShotCounter,
        h.TotalShots,
        h.OKShots,
        h.RejectedShots,
        h.TotalBreakdownMinutes,
        h.RejectionCode,
        h.TypeOfRejection,
        h.BreakdownCode,
        h.TypeOfBreakdown,
        h.FieldStatusJson,
        CAST(CASE
            WHEN h.RecordType = ''hourly'' THEN 1
            WHEN h.RecordType = ''shift_total'' AND NOT EXISTS (
                SELECT 1
                FROM dbo.HourlyProduction h2
                WHERE h2.ShiftProductionID = h.ShiftProductionID
                  AND h2.RecordType = ''hourly''
                  AND h2.RecordStatus = ''Active''
                  AND h2.ValidationStatus = ''Approved''
            ) THEN 1
            ELSE 0
        END AS bit) AS IncludeInAnalytics
    FROM dbo.HourlyProduction h
    INNER JOIN dbo.ShiftProduction s ON s.ShiftProductionID = h.ShiftProductionID
    INNER JOIN dbo.ProductionHeader p ON p.ProductionID = s.ProductionID
    WHERE p.RecordStatus = ''Approved''
      AND p.ValidationStatus = ''Approved''
      AND h.RecordStatus = ''Active''
      AND h.ValidationStatus = ''Approved''');
END;
GO

IF OBJECT_ID(N'dbo.vw_ApprovedShiftTarget', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_ApprovedShiftTarget AS
    SELECT
        p.ProductionID,
        p.ProductionDate,
        p.MachineID,
        p.SourceFileName,
        s.ShiftProductionID,
        s.ShiftNumber,
        s.ComponentName,
        s.CavityCount,
        s.ProductionTarget,
        s.TargetUnit,
        s.OperatorName,
        s.ShiftStartTime,
        s.ShiftEndTime
    FROM dbo.ShiftProduction s
    INNER JOIN dbo.ProductionHeader p ON p.ProductionID = s.ProductionID
    WHERE p.RecordStatus = ''Approved''
      AND p.ValidationStatus = ''Approved''');
END;
GO

IF OBJECT_ID(N'dbo.vw_ApprovedRejectionDetail', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_ApprovedRejectionDetail AS
    SELECT
        ap.ProductionDate,
        ap.MachineID,
        ap.ShiftNumber,
        ap.ComponentName,
        ap.OperatorName,
        rm.RejectionCode,
        rm.RejectionDescription,
        rd.RejectionQuantity
    FROM dbo.RejectionDetails rd
    INNER JOIN dbo.vw_ApprovedHourlyProduction ap
        ON ap.HourlyProductionID = rd.HourlyProductionID AND ap.IncludeInAnalytics = 1
    INNER JOIN dbo.RejectionMaster rm ON rm.RejectionCode = rd.RejectionCode
    WHERE rm.IsActive = 1');
END;
GO

IF OBJECT_ID(N'dbo.vw_ApprovedBreakdownDetail', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_ApprovedBreakdownDetail AS
    SELECT
        ap.ProductionDate,
        ap.MachineID,
        ap.ShiftNumber,
        ap.ComponentName,
        ap.OperatorName,
        bm.BreakdownCode,
        bm.BreakdownDescription,
        bd.BreakdownMinutes
    FROM dbo.BreakdownDetails bd
    INNER JOIN dbo.vw_ApprovedHourlyProduction ap
        ON ap.HourlyProductionID = bd.HourlyProductionID AND ap.IncludeInAnalytics = 1
    INNER JOIN dbo.BreakdownMaster bm ON bm.BreakdownCode = bd.BreakdownCode
    WHERE bm.IsActive = 1');
END;
GO

IF OBJECT_ID(N'dbo.vw_DailyProduction', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_DailyProduction AS
    WITH Actual AS (
        SELECT ProductionDate, MachineID,
               SUM(TotalShots) AS TotalProductionShots,
               SUM(OKShots) AS TotalOKShots,
               SUM(RejectedShots) AS TotalRejectedShots,
               SUM(TotalBreakdownMinutes) AS TotalBreakdownMinutes,
               COUNT_BIG(*) AS ProductionRows,
               COUNT_BIG(TotalShots) AS RowsWithTotalShots,
               COUNT_BIG(CASE WHEN TotalShots IS NOT NULL AND CavityCount > 0 THEN 1 END) AS RowsWithCavityCount,
               SUM(CASE WHEN TotalShots IS NOT NULL AND CavityCount > 0
                        THEN CAST(TotalShots AS decimal(38, 0)) * CavityCount END) AS TheoreticalPiecesPartial
        FROM dbo.vw_ApprovedHourlyProduction
        WHERE IncludeInAnalytics = 1
        GROUP BY ProductionDate, MachineID
    ), Targets AS (
        SELECT ProductionDate, MachineID,
               SUM(CASE WHEN LOWER(LTRIM(RTRIM(TargetUnit))) IN (''shot'', ''shots'')
                        THEN ProductionTarget END) AS ProductionTargetShots,
               COUNT_BIG(*) AS TargetRows
        FROM dbo.vw_ApprovedShiftTarget
        GROUP BY ProductionDate, MachineID
    )
    SELECT COALESCE(a.ProductionDate, t.ProductionDate) AS ProductionDate,
           COALESCE(a.MachineID, t.MachineID) AS MachineID,
           a.TotalProductionShots, a.TotalOKShots, a.TotalRejectedShots, a.TotalBreakdownMinutes,
           t.ProductionTargetShots,
           CASE WHEN a.RowsWithTotalShots = a.RowsWithCavityCount
                THEN a.TheoreticalPiecesPartial END AS TheoreticalProductionPieces,
           a.ProductionRows, a.RowsWithTotalShots, a.RowsWithCavityCount,
           t.TargetRows
    FROM Actual a
    FULL OUTER JOIN Targets t ON t.ProductionDate = a.ProductionDate AND t.MachineID = a.MachineID');
END;
GO

IF OBJECT_ID(N'dbo.vw_MonthlyProduction', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_MonthlyProduction AS
    SELECT YEAR(ProductionDate) AS ProductionYear,
           MONTH(ProductionDate) AS ProductionMonth,
           MachineID,
           SUM(TotalProductionShots) AS TotalProductionShots,
           SUM(TotalOKShots) AS TotalOKShots,
           SUM(TotalRejectedShots) AS TotalRejectedShots,
           SUM(TotalBreakdownMinutes) AS TotalBreakdownMinutes,
           SUM(ProductionTargetShots) AS ProductionTargetShots,
           CASE WHEN SUM(RowsWithTotalShots) = SUM(RowsWithCavityCount)
                THEN SUM(TheoreticalProductionPieces) END AS TheoreticalProductionPieces,
           SUM(ProductionRows) AS ProductionRows,
           SUM(RowsWithTotalShots) AS RowsWithTotalShots,
           SUM(RowsWithCavityCount) AS RowsWithCavityCount
    FROM dbo.vw_DailyProduction
    GROUP BY YEAR(ProductionDate), MONTH(ProductionDate), MachineID');
END;
GO

IF OBJECT_ID(N'dbo.vw_QuarterlyProduction', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_QuarterlyProduction AS
    SELECT YEAR(ProductionDate) AS ProductionYear,
           DATEPART(QUARTER, ProductionDate) AS ProductionQuarter,
           MachineID,
           SUM(TotalProductionShots) AS TotalProductionShots,
           SUM(TotalOKShots) AS TotalOKShots,
           SUM(TotalRejectedShots) AS TotalRejectedShots,
           SUM(TotalBreakdownMinutes) AS TotalBreakdownMinutes,
           SUM(ProductionTargetShots) AS ProductionTargetShots,
           CASE WHEN SUM(RowsWithTotalShots) = SUM(RowsWithCavityCount)
                THEN SUM(TheoreticalProductionPieces) END AS TheoreticalProductionPieces,
           SUM(ProductionRows) AS ProductionRows,
           SUM(RowsWithTotalShots) AS RowsWithTotalShots,
           SUM(RowsWithCavityCount) AS RowsWithCavityCount
    FROM dbo.vw_DailyProduction
    GROUP BY YEAR(ProductionDate), DATEPART(QUARTER, ProductionDate), MachineID');
END;
GO

IF OBJECT_ID(N'dbo.vw_ShiftPerformance', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_ShiftPerformance AS
    WITH Actual AS (
        SELECT ProductionID, ShiftProductionID, ProductionDate, MachineID, ShiftNumber,
               ComponentName, OperatorName,
               SUM(TotalShots) AS TotalProductionShots,
               SUM(OKShots) AS TotalOKShots,
               SUM(RejectedShots) AS TotalRejectedShots,
               SUM(TotalBreakdownMinutes) AS TotalBreakdownMinutes,
               SUM(PlannedMinutes) AS PlannedMinutes,
               COUNT_BIG(*) AS ProductionRows,
               SUM(CASE WHEN RecordType = ''hourly'' THEN 1 ELSE 0 END) AS HourlyRows,
               SUM(CASE WHEN RecordType = ''shift_total'' THEN 1 ELSE 0 END) AS ShiftTotalRows,
               COUNT_BIG(PlannedMinutes) AS RowsWithPlannedMinutes,
               COUNT_BIG(TotalBreakdownMinutes) AS RowsWithBreakdownMinutes
        FROM dbo.vw_ApprovedHourlyProduction
        WHERE IncludeInAnalytics = 1
        GROUP BY ProductionID, ShiftProductionID, ProductionDate, MachineID, ShiftNumber, ComponentName, OperatorName
    )
    , Prepared AS (
        SELECT t.ProductionID, t.SourceFileName, t.ShiftProductionID, t.ProductionDate, t.MachineID, t.ShiftNumber, t.ComponentName,
               t.OperatorName, a.TotalProductionShots, a.TotalOKShots,
               a.TotalRejectedShots, a.TotalBreakdownMinutes,
               CASE WHEN a.ShiftTotalRows = 1 AND t.ShiftStartTime IS NOT NULL AND t.ShiftEndTime IS NOT NULL
                    THEN DATEDIFF(MINUTE, t.ShiftStartTime, t.ShiftEndTime)
                    ELSE a.PlannedMinutes END AS PlannedMinutes,
               t.ProductionTarget, t.TargetUnit, t.CavityCount,
               COALESCE(a.ProductionRows, 0) AS ProductionRows,
               COALESCE(a.HourlyRows, 0) AS HourlyRows,
               COALESCE(a.ShiftTotalRows, 0) AS ShiftTotalRows,
               a.RowsWithPlannedMinutes, a.RowsWithBreakdownMinutes
        FROM dbo.vw_ApprovedShiftTarget t
        LEFT JOIN Actual a ON a.ShiftProductionID = t.ShiftProductionID
    )
    SELECT ProductionID, SourceFileName, ProductionDate, MachineID, ShiftNumber, ComponentName, OperatorName,
           TotalProductionShots, TotalOKShots, TotalRejectedShots, TotalBreakdownMinutes,
           PlannedMinutes, ProductionTarget, TargetUnit, CavityCount,
           ProductionRows, HourlyRows, ShiftTotalRows,
           RowsWithPlannedMinutes, RowsWithBreakdownMinutes,
           CASE WHEN ((HourlyRows = 8 AND ShiftTotalRows = 0)
                       OR (HourlyRows = 0 AND ShiftTotalRows = 1))
                     AND RowsWithBreakdownMinutes = ProductionRows
                     AND (ShiftTotalRows = 1 OR RowsWithPlannedMinutes = ProductionRows)
                     AND PlannedMinutes > 0
                     AND TotalBreakdownMinutes <= PlannedMinutes
                THEN CAST(PlannedMinutes - TotalBreakdownMinutes AS decimal(19, 4))
                     * 100 / PlannedMinutes END AS MachineAvailabilityPercentage
    FROM Prepared');
END;
GO

IF OBJECT_ID(N'dbo.vw_MachinePerformance', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_MachinePerformance AS
    WITH Availability AS (
        SELECT MachineID, COUNT_BIG(*) AS ShiftCount,
               COUNT_BIG(MachineAvailabilityPercentage) AS ReliableShiftCount,
               SUM(CASE WHEN MachineAvailabilityPercentage IS NOT NULL THEN PlannedMinutes END) AS PlannedMinutes,
               SUM(CASE WHEN MachineAvailabilityPercentage IS NOT NULL THEN TotalBreakdownMinutes END) AS BreakdownMinutes
        FROM dbo.vw_ShiftPerformance
        GROUP BY MachineID
    )
    SELECT d.MachineID,
           SUM(TotalProductionShots) AS TotalProductionShots,
           SUM(TotalOKShots) AS TotalOKShots,
           SUM(TotalRejectedShots) AS TotalRejectedShots,
           SUM(TotalBreakdownMinutes) AS TotalBreakdownMinutes,
           SUM(ProductionTargetShots) AS ProductionTargetShots,
           CASE WHEN SUM(RowsWithTotalShots) = SUM(RowsWithCavityCount)
                THEN SUM(TheoreticalProductionPieces) END AS TheoreticalProductionPieces,
           SUM(ProductionRows) AS ProductionRows,
           CASE WHEN a.ShiftCount > 0 AND a.ReliableShiftCount = a.ShiftCount AND a.PlannedMinutes > 0
                THEN CAST(a.PlannedMinutes - a.BreakdownMinutes AS decimal(19, 4)) * 100 / a.PlannedMinutes
           END AS MachineAvailabilityPercentage
    FROM dbo.vw_DailyProduction d
    LEFT JOIN Availability a ON a.MachineID = d.MachineID
    GROUP BY d.MachineID, a.ShiftCount, a.ReliableShiftCount, a.PlannedMinutes, a.BreakdownMinutes');
END;
GO

IF OBJECT_ID(N'dbo.vw_ComponentPerformance', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_ComponentPerformance AS
    SELECT ComponentName,
           SUM(TotalProductionShots) AS TotalProductionShots,
           SUM(TotalOKShots) AS TotalOKShots,
           SUM(TotalRejectedShots) AS TotalRejectedShots,
           SUM(TotalBreakdownMinutes) AS TotalBreakdownMinutes,
           SUM(CASE WHEN LOWER(LTRIM(RTRIM(TargetUnit))) IN (''shot'', ''shots'')
                    THEN ProductionTarget END) AS ProductionTargetShots,
           COUNT_BIG(*) AS ShiftRows
    FROM dbo.vw_ShiftPerformance
    GROUP BY ComponentName');
END;
GO

IF OBJECT_ID(N'dbo.vw_RejectionAnalysis', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_RejectionAnalysis AS
    SELECT ProductionDate, MachineID, ShiftNumber, ComponentName, OperatorName,
           RejectionCode, RejectionDescription,
           SUM(RejectionQuantity) AS RejectionQuantity
    FROM dbo.vw_ApprovedRejectionDetail
    GROUP BY ProductionDate, MachineID, ShiftNumber, ComponentName, OperatorName,
             RejectionCode, RejectionDescription');
END;
GO

IF OBJECT_ID(N'dbo.vw_BreakdownAnalysis', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_BreakdownAnalysis AS
    SELECT ProductionDate, MachineID, ShiftNumber, ComponentName, OperatorName,
           BreakdownCode, BreakdownDescription,
           SUM(BreakdownMinutes) AS BreakdownMinutes
    FROM dbo.vw_ApprovedBreakdownDetail
    GROUP BY ProductionDate, MachineID, ShiftNumber, ComponentName, OperatorName,
             BreakdownCode, BreakdownDescription');
END;
GO

IF OBJECT_ID(N'dbo.vw_ProductionSummary', N'V') IS NULL
BEGIN
    EXEC(N'CREATE VIEW dbo.vw_ProductionSummary AS
    SELECT SUM(TotalProductionShots) AS TotalProductionShots,
           SUM(TotalOKShots) AS TotalOKShots,
           SUM(TotalRejectedShots) AS TotalRejectedShots,
           SUM(TotalBreakdownMinutes) AS TotalBreakdownMinutes,
           (SELECT SUM(CASE WHEN LOWER(LTRIM(RTRIM(TargetUnit))) IN (''shot'', ''shots'')
                            THEN ProductionTarget END)
            FROM dbo.vw_ApprovedShiftTarget) AS ProductionTargetShots,
           CASE WHEN SUM(RowsWithTotalShots) = SUM(RowsWithCavityCount)
                THEN SUM(TheoreticalProductionPieces) END AS TheoreticalProductionPieces,
           SUM(ProductionRows) AS ProductionRows,
           (SELECT CASE WHEN COUNT_BIG(*) > 0
                             AND COUNT_BIG(MachineAvailabilityPercentage) = COUNT_BIG(*)
                             AND SUM(PlannedMinutes) > 0
                        THEN CAST(SUM(PlannedMinutes) - SUM(TotalBreakdownMinutes) AS decimal(19, 4))
                             * 100 / SUM(PlannedMinutes) END
            FROM dbo.vw_ShiftPerformance) AS MachineAvailabilityPercentage
    FROM dbo.vw_DailyProduction');
END;
GO
