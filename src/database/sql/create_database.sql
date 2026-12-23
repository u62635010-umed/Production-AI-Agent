-- Creates the suggested database only when it does not already exist.
-- Run this script in SSMS while connected to master.
IF DB_ID(N'ProductionAnalyticsDB') IS NULL
BEGIN
    EXEC(N'CREATE DATABASE [ProductionAnalyticsDB]');
END;
GO
