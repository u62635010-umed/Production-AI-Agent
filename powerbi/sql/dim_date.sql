-- Additive Power BI date dimension. Run in ProductionAnalyticsDB.
-- Re-running the procedure inserts only dates that are not already present.
IF OBJECT_ID(N'dbo.DimDate', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.DimDate (
        DateKey int NOT NULL,
        CalendarDate date NOT NULL,
        CalendarYear smallint NOT NULL,
        QuarterNumber tinyint NOT NULL,
        MonthNumber tinyint NOT NULL,
        MonthName nvarchar(20) NOT NULL,
        YearMonth char(7) NOT NULL,
        DayOfMonth tinyint NOT NULL,
        DayOfYear smallint NOT NULL,
        ISOWeekNumber tinyint NOT NULL,
        DayOfWeekNumber tinyint NOT NULL,
        DayName nvarchar(20) NOT NULL,
        IsWeekend bit NOT NULL,
        FirstOfMonth date NOT NULL,
        FirstOfQuarter date NOT NULL,
        FirstOfYear date NOT NULL,
        CONSTRAINT PK_DimDate PRIMARY KEY CLUSTERED (DateKey),
        CONSTRAINT UQ_DimDate_CalendarDate UNIQUE (CalendarDate),
        CONSTRAINT CK_DimDate_DateKey CHECK (DateKey = YEAR(CalendarDate) * 10000 + MONTH(CalendarDate) * 100 + DAY(CalendarDate))
    );
END;
GO

CREATE OR ALTER PROCEDURE dbo.usp_RefreshDimDate
    @StartDate date,
    @EndDate date
AS
BEGIN
    SET NOCOUNT ON;
    IF @StartDate IS NULL OR @EndDate IS NULL OR @EndDate < @StartDate
        THROW 51000, 'Provide a valid inclusive date range.', 1;

    ;WITH CalendarDates(CalendarDate) AS (
        SELECT @StartDate
        UNION ALL
        SELECT DATEADD(day, 1, CalendarDate)
        FROM CalendarDates
        WHERE CalendarDate < @EndDate
    )
    INSERT INTO dbo.DimDate (
        DateKey, CalendarDate, CalendarYear, QuarterNumber, MonthNumber,
        MonthName, YearMonth, DayOfMonth, DayOfYear, ISOWeekNumber,
        DayOfWeekNumber, DayName, IsWeekend, FirstOfMonth, FirstOfQuarter, FirstOfYear
    )
    SELECT
        YEAR(c.CalendarDate) * 10000 + MONTH(c.CalendarDate) * 100 + DAY(c.CalendarDate),
        c.CalendarDate,
        YEAR(c.CalendarDate),
        DATEPART(quarter, c.CalendarDate),
        MONTH(c.CalendarDate),
        DATENAME(month, c.CalendarDate),
        CONVERT(char(7), c.CalendarDate, 126),
        DAY(c.CalendarDate),
        DATEPART(dayofyear, c.CalendarDate),
        DATEPART(iso_week, c.CalendarDate),
        (((DATEDIFF(day, CONVERT(date, '19000101', 112), c.CalendarDate) % 7 + 7) % 7) + 1),
        DATENAME(weekday, c.CalendarDate),
        CASE WHEN (((DATEDIFF(day, CONVERT(date, '19000101', 112), c.CalendarDate) % 7 + 7) % 7) + 1) IN (6, 7) THEN 1 ELSE 0 END,
        DATEFROMPARTS(YEAR(c.CalendarDate), MONTH(c.CalendarDate), 1),
        DATEFROMPARTS(YEAR(c.CalendarDate), ((DATEPART(quarter, c.CalendarDate) - 1) * 3) + 1, 1),
        DATEFROMPARTS(YEAR(c.CalendarDate), 1, 1)
    FROM CalendarDates c
    WHERE NOT EXISTS (
        SELECT 1 FROM dbo.DimDate d WHERE d.CalendarDate = c.CalendarDate
    )
    OPTION (MAXRECURSION 0);
END;
GO

-- Example: build a calendar through the current planning horizon.
-- EXEC dbo.usp_RefreshDimDate @StartDate = '2020-01-01', @EndDate = '2035-12-31';
