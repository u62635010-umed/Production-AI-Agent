from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker


@dataclass(frozen=True)
class AnalyticsFilters:
    start_date: date | None = None
    end_date: date | None = None
    machine_id: str | None = None
    shift_number: int | None = None
    component_name: str | None = None
    operator_name: str | None = None


DIMENSIONS = {
    "machine": "MachineID",
    "shift": "ShiftNumber",
    "component": "ComponentName",
}


def _number(value: Any) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        value = float(value)
    elif hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, (int, float)):
        return value
    return float(value)


def _percent(numerator: int | float | None, denominator: int | float | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    return round(float(numerator) * 100 / float(denominator), 2)


def _add_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 + months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    last_day = (next_month - date.resolution).day
    return date(year, month, min(value.day, last_day))


def _growth(current: int | float | None, previous: int | float | None) -> float | None:
    if current is None or previous in (None, 0):
        return None
    return round((float(current) - float(previous)) * 100 / float(previous), 2)


class SQLAnalyticsService:
    """Read-only, parameterized queries over approved reporting views."""

    def __init__(self, session_factory: sessionmaker[Session]):
        self.session_factory = session_factory

    @staticmethod
    def _filters(
        filters: AnalyticsFilters, include_dates: bool = True
    ) -> tuple[str, dict[str, Any]]:
        if filters.start_date and filters.end_date and filters.start_date > filters.end_date:
            raise ValueError("start_date must be on or before end_date.")
        values = {
            "start_date": filters.start_date,
            "end_date": filters.end_date,
            "machine_id": filters.machine_id,
            "shift_number": filters.shift_number,
            "component_name": filters.component_name,
            "operator_name": filters.operator_name,
        }
        conditions = []
        for key, column, operator in (
            ("start_date", "ProductionDate", ">="),
            ("end_date", "ProductionDate", "<="),
            ("machine_id", "MachineID", "="),
            ("shift_number", "ShiftNumber", "="),
            ("component_name", "ComponentName", "="),
            ("operator_name", "OperatorName", "="),
        ):
            if not include_dates and key in {"start_date", "end_date"}:
                continue
            if values[key] is not None:
                conditions.append(f"{column} {operator} :{key}")
        params = {
            key: value
            for key, value in values.items()
            if value is not None and (include_dates or key not in {"start_date", "end_date"})
        }
        return " AND ".join(conditions) or "1=1", params

    def _all(self, query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = session.execute(text(query), params).mappings().all()
        return [dict(row) for row in rows]

    def _one(self, query: str, params: dict[str, Any]) -> dict[str, Any]:
        with self.session_factory() as session:
            row = session.execute(text(query), params).mappings().one()
        return dict(row)

    def summary(self, filters: AnalyticsFilters) -> dict:
        filter_sql, params = self._filters(filters)
        production = self._one(
            f"""
            SELECT SUM(TotalShots) AS total_production_shots,
                   SUM(OKShots) AS total_ok_shots,
                   SUM(RejectedShots) AS total_rejected_shots,
                   SUM(TotalBreakdownMinutes) AS breakdown_minutes,
                   SUM(CASE WHEN TotalShots IS NOT NULL AND CavityCount > 0
                            THEN TRY_CONVERT(decimal(38, 0), TotalShots) * CavityCount END) AS theoretical_pieces,
                   COUNT_BIG(*) AS production_rows,
                   COUNT_BIG(TotalShots) AS rows_with_total_shots,
                   COUNT_BIG(CASE WHEN TotalShots IS NOT NULL AND CavityCount > 0 THEN 1 END) AS rows_with_cavity_count,
                   COUNT_BIG(OKShots) AS rows_with_ok_shots,
                   COUNT_BIG(RejectedShots) AS rows_with_rejected_shots
            FROM dbo.vw_ApprovedHourlyProduction
            WHERE IncludeInAnalytics = 1 AND {filter_sql}
            """,
            params,
        )
        targets = self._one(
            f"""
            SELECT SUM(CASE WHEN LOWER(LTRIM(RTRIM(TargetUnit))) IN ('shot', 'shots')
                            THEN ProductionTarget END) AS production_target_shots,
                   COUNT_BIG(*) AS target_rows
            FROM dbo.vw_ApprovedShiftTarget
            WHERE {filter_sql}
            """,
            params,
        )
        availability = self._one(
            f"""
            SELECT COUNT_BIG(*) AS shift_count,
                   COUNT_BIG(MachineAvailabilityPercentage) AS reliable_shift_count,
                   SUM(CASE WHEN MachineAvailabilityPercentage IS NOT NULL THEN PlannedMinutes END) AS planned_minutes,
                   SUM(CASE WHEN MachineAvailabilityPercentage IS NOT NULL THEN TotalBreakdownMinutes END) AS reliable_breakdown_minutes
            FROM dbo.vw_ShiftPerformance
            WHERE {filter_sql}
            """,
            params,
        )
        total = _number(production["total_production_shots"])
        ok = _number(production["total_ok_shots"])
        rejected = _number(production["total_rejected_shots"])
        target = _number(targets["production_target_shots"])
        shot_rows = int(production["rows_with_total_shots"] or 0)
        cavity_rows = int(production["rows_with_cavity_count"] or 0)
        shift_count = int(availability["shift_count"] or 0)
        reliable_shift_count = int(availability["reliable_shift_count"] or 0)
        planned_minutes = _number(availability["planned_minutes"])
        reliable_downtime = _number(availability["reliable_breakdown_minutes"])
        availability_percentage = None
        if shift_count > 0 and reliable_shift_count == shift_count and planned_minutes not in (None, 0):
            availability_percentage = _percent(planned_minutes - (reliable_downtime or 0), planned_minutes)
        return {
            "total_production_shots": total,
            "total_ok_shots": ok,
            "total_rejected_shots": rejected,
            "rejection_percentage": _percent(rejected, total),
            "quality_percentage": _percent(ok, total),
            "breakdown_minutes": _number(production["breakdown_minutes"]),
            "production_target_shots": target,
            "target_achievement_percentage": _percent(total, target),
            "machine_availability_percentage": availability_percentage,
            "theoretical_production_pieces": (
                _number(production["theoretical_pieces"]) if shot_rows == cavity_rows else None
            ),
            "production_rows": int(production["production_rows"] or 0),
            "target_rows": int(targets["target_rows"] or 0),
            "data_completeness": {
                "rows_with_total_shots": shot_rows,
                "rows_with_cavity_count": cavity_rows,
                "rows_with_ok_shots": int(production["rows_with_ok_shots"] or 0),
                "rows_with_rejected_shots": int(production["rows_with_rejected_shots"] or 0),
            },
        }

    def grouped(
        self, dimension: str, filters: AnalyticsFilters, limit: int = 100, offset: int = 0
    ) -> dict:
        if dimension not in DIMENSIONS:
            raise ValueError("Unsupported analytics dimension.")
        column = DIMENSIONS[dimension]
        filter_sql, filter_params = self._filters(filters)
        params = {**filter_params, "limit": limit, "offset": offset}
        query = f"""
            WITH Actual AS (
                SELECT {column} AS GroupKey,
                       SUM(TotalShots) AS total_production_shots,
                       SUM(OKShots) AS total_ok_shots,
                       SUM(RejectedShots) AS total_rejected_shots,
                       SUM(TotalBreakdownMinutes) AS breakdown_minutes,
                       COUNT_BIG(*) AS production_rows
                FROM dbo.vw_ApprovedHourlyProduction
                WHERE IncludeInAnalytics = 1 AND {filter_sql}
                GROUP BY {column}
            ), Targets AS (
                SELECT {column} AS GroupKey,
                       SUM(CASE WHEN LOWER(LTRIM(RTRIM(TargetUnit))) IN ('shot', 'shots')
                                THEN ProductionTarget END) AS production_target_shots
                FROM dbo.vw_ApprovedShiftTarget
                WHERE {filter_sql}
                GROUP BY {column}
            ), Combined AS (
                SELECT a.GroupKey, a.total_production_shots, a.total_ok_shots,
                       a.total_rejected_shots, a.breakdown_minutes, a.production_rows,
                       t.production_target_shots
                FROM Actual a
                LEFT JOIN Targets t ON t.GroupKey = a.GroupKey
                    OR (t.GroupKey IS NULL AND a.GroupKey IS NULL)
            )
            SELECT GroupKey AS [key], total_production_shots, total_ok_shots,
                   total_rejected_shots, breakdown_minutes, production_rows,
                   production_target_shots, COUNT_BIG(*) OVER() AS total_groups
            FROM Combined
            ORDER BY CASE WHEN total_production_shots IS NULL THEN 1 ELSE 0 END,
                     total_production_shots DESC, GroupKey
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
        """
        rows = self._all(query, params)
        total_count = int(rows[0]["total_groups"]) if rows else 0
        items = []
        for row in rows:
            actual = _number(row["total_production_shots"])
            ok = _number(row["total_ok_shots"])
            rejected = _number(row["total_rejected_shots"])
            target = _number(row["production_target_shots"])
            key = _number(row["key"]) if dimension == "shift" else row["key"]
            items.append(
                {
                    "key": key,
                    "total_production_shots": actual,
                    "total_ok_shots": ok,
                    "total_rejected_shots": rejected,
                    "rejection_percentage": _percent(rejected, actual),
                    "breakdown_minutes": _number(row["breakdown_minutes"]),
                    "production_target_shots": target,
                    "target_achievement_percentage": _percent(actual, target),
                    "production_rows": int(row["production_rows"] or 0),
                }
            )
        return {"items": items, "total": total_count, "limit": limit, "offset": offset}

    def trend(
        self, period: str, filters: AnalyticsFilters, limit: int = 100, offset: int = 0
    ) -> dict:
        bucket_definitions = {
            "hourly": (
                "CAST(ProductionDate AS date), ShiftNumber, HourNumber",
                "CAST(ProductionDate AS date) AS ProductionDate, ShiftNumber, HourNumber",
                "ProductionDate, ShiftNumber, HourNumber",
            ),
            "daily": (
                "ProductionDate",
                "ProductionDate AS PeriodStart",
                "ProductionDate",
            ),
            "monthly": (
                "YEAR(ProductionDate), MONTH(ProductionDate)",
                "DATEFROMPARTS(YEAR(ProductionDate), MONTH(ProductionDate), 1) AS PeriodStart",
                "YEAR(ProductionDate), MONTH(ProductionDate)",
            ),
            "quarterly": (
                "YEAR(ProductionDate), DATEPART(QUARTER, ProductionDate)",
                "DATEFROMPARTS(YEAR(ProductionDate), (DATEPART(QUARTER, ProductionDate) - 1) * 3 + 1, 1) AS PeriodStart",
                "YEAR(ProductionDate), DATEPART(QUARTER, ProductionDate)",
            ),
        }
        if period not in bucket_definitions:
            raise ValueError("Unsupported analytics trend period.")
        select_fields, grouping_fields = bucket_definitions[period][1], bucket_definitions[period][2]
        filter_sql, filter_params = self._filters(filters)
        params = {**filter_params, "limit": limit, "offset": offset}
        hourly_only = " AND RecordType = 'hourly'" if period == "hourly" else ""
        rows = self._all(
            f"""
            WITH Buckets AS (
                SELECT {select_fields},
                       SUM(TotalShots) AS TotalProductionShots,
                       SUM(OKShots) AS TotalOKShots,
                       SUM(RejectedShots) AS TotalRejectedShots,
                       SUM(TotalBreakdownMinutes) AS TotalBreakdownMinutes,
                       COUNT_BIG(*) AS ProductionRows
                FROM dbo.vw_ApprovedHourlyProduction
                WHERE IncludeInAnalytics = 1 AND {filter_sql}{hourly_only}
                GROUP BY {grouping_fields}
            )
            SELECT *, COUNT_BIG(*) OVER() AS TotalBuckets
            FROM Buckets
            ORDER BY {"ProductionDate, ShiftNumber, HourNumber" if period == "hourly" else "PeriodStart"}
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            params,
        )
        items = []
        for row in rows:
            if period == "hourly":
                item = {
                    "production_date": row["ProductionDate"].isoformat(),
                    "shift_number": int(row["ShiftNumber"]),
                    "hour_number": int(row["HourNumber"]),
                }
            else:
                item = {"period_start": row["PeriodStart"].isoformat()}
            item.update(
                {
                    "total_production_shots": _number(row["TotalProductionShots"]),
                    "total_ok_shots": _number(row["TotalOKShots"]),
                    "total_rejected_shots": _number(row["TotalRejectedShots"]),
                    "breakdown_minutes": _number(row["TotalBreakdownMinutes"]),
                    "production_rows": int(row["ProductionRows"] or 0),
                }
            )
            items.append(item)
        return {
            "period": period,
            "items": items,
            "total": int(rows[0]["TotalBuckets"]) if rows else 0,
            "limit": limit,
            "offset": offset,
        }

    def periods(self, filters: AnalyticsFilters, as_of_date: date | None = None) -> dict:
        as_of = as_of_date or date.today()
        month_start = date(as_of.year, as_of.month, 1)
        prior_month_start = _add_months(month_start, -1)
        prior_month_end = _add_months(as_of, -1)
        quarter_month = ((as_of.month - 1) // 3) * 3 + 1
        quarter_start = date(as_of.year, quarter_month, 1)
        prior_quarter_start = _add_months(quarter_start, -3)
        prior_quarter_end = _add_months(as_of, -3)
        year_start = date(as_of.year, 1, 1)
        filter_sql, params = self._filters(filters, include_dates=False)
        row = self._one(
            f"""
            SELECT SUM(CASE WHEN ProductionDate >= :month_start AND ProductionDate <= :as_of
                            THEN TotalShots END) AS MTD,
                   SUM(CASE WHEN ProductionDate >= :prior_month_start AND ProductionDate <= :prior_month_end
                            THEN TotalShots END) AS PreviousMTD,
                   SUM(CASE WHEN ProductionDate >= :quarter_start AND ProductionDate <= :as_of
                            THEN TotalShots END) AS QTD,
                   SUM(CASE WHEN ProductionDate >= :prior_quarter_start AND ProductionDate <= :prior_quarter_end
                            THEN TotalShots END) AS PreviousQTD,
                   SUM(CASE WHEN ProductionDate >= :year_start AND ProductionDate <= :as_of
                            THEN TotalShots END) AS YTD
            FROM dbo.vw_ApprovedHourlyProduction
            WHERE IncludeInAnalytics = 1 AND {filter_sql}
            """,
            {
                **params,
                "as_of": as_of,
                "month_start": month_start,
                "prior_month_start": prior_month_start,
                "prior_month_end": prior_month_end,
                "quarter_start": quarter_start,
                "prior_quarter_start": prior_quarter_start,
                "prior_quarter_end": prior_quarter_end,
                "year_start": year_start,
            },
        )
        current_mtd = _number(row["MTD"])
        previous_mtd = _number(row["PreviousMTD"])
        current_qtd = _number(row["QTD"])
        previous_qtd = _number(row["PreviousQTD"])
        return {
            "as_of_date": as_of.isoformat(),
            "month_to_date_shots": current_mtd,
            "previous_month_same_period_shots": previous_mtd,
            "month_over_month_growth_percentage": _growth(current_mtd, previous_mtd),
            "quarter_to_date_shots": current_qtd,
            "previous_quarter_same_period_shots": previous_qtd,
            "quarter_over_quarter_growth_percentage": _growth(current_qtd, previous_qtd),
            "year_to_date_shots": _number(row["YTD"]),
        }

    def history(self, filters: AnalyticsFilters, limit: int = 100, offset: int = 0) -> dict:
        filter_sql, filter_params = self._filters(filters)
        rows = self._all(
            f"""
            SELECT ProductionID, SourceFileName, ProductionDate, MachineID, ShiftNumber,
                   ComponentName, OperatorName, CavityCount, ProductionTarget, TargetUnit,
                   TotalProductionShots, TotalOKShots, TotalRejectedShots,
                   TotalBreakdownMinutes, MachineAvailabilityPercentage,
                   ProductionRows, COUNT_BIG(*) OVER() AS TotalRows
            FROM dbo.vw_ShiftPerformance
            WHERE {filter_sql}
            ORDER BY ProductionDate DESC, ProductionID DESC, ShiftNumber
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            {**filter_params, "limit": limit, "offset": offset},
        )
        return {
            "items": [
                {
                    "production_id": int(row["ProductionID"]),
                    "source_file_name": row["SourceFileName"],
                    "production_date": row["ProductionDate"].isoformat(),
                    "machine_id": row["MachineID"],
                    "shift_number": int(row["ShiftNumber"]),
                    "component_name": row["ComponentName"],
                    "operator_name": row["OperatorName"],
                    "cavity_count": _number(row["CavityCount"]),
                    "production_target": _number(row["ProductionTarget"]),
                    "target_unit": row["TargetUnit"],
                    "total_production_shots": _number(row["TotalProductionShots"]),
                    "total_ok_shots": _number(row["TotalOKShots"]),
                    "total_rejected_shots": _number(row["TotalRejectedShots"]),
                    "breakdown_minutes": _number(row["TotalBreakdownMinutes"]),
                    "machine_availability_percentage": _number(row["MachineAvailabilityPercentage"]),
                    "production_rows": int(row["ProductionRows"] or 0),
                }
                for row in rows
            ],
            "total": int(rows[0]["TotalRows"]) if rows else 0,
            "limit": limit,
            "offset": offset,
        }

    def production_detail(self, production_id: int) -> dict | None:
        rows = self._all(
            """
            SELECT ProductionID, SourceFileName, ProductionDate, MachineID, ShiftNumber,
                   ComponentName, OperatorName, CavityCount, ProductionTarget, TargetUnit,
                   TotalProductionShots, TotalOKShots, TotalRejectedShots,
                   TotalBreakdownMinutes, MachineAvailabilityPercentage, ProductionRows
            FROM dbo.vw_ShiftPerformance
            WHERE ProductionID = :production_id
            ORDER BY ShiftNumber
            """,
            {"production_id": production_id},
        )
        if not rows:
            return None
        return {
            "production_id": int(rows[0]["ProductionID"]),
            "source_file_name": rows[0]["SourceFileName"],
            "production_date": rows[0]["ProductionDate"].isoformat(),
            "machine_id": rows[0]["MachineID"],
            "shifts": [
                {
                    "shift_number": int(row["ShiftNumber"]),
                    "component_name": row["ComponentName"],
                    "operator_name": row["OperatorName"],
                    "cavity_count": _number(row["CavityCount"]),
                    "production_target": _number(row["ProductionTarget"]),
                    "target_unit": row["TargetUnit"],
                    "total_production_shots": _number(row["TotalProductionShots"]),
                    "total_ok_shots": _number(row["TotalOKShots"]),
                    "total_rejected_shots": _number(row["TotalRejectedShots"]),
                    "breakdown_minutes": _number(row["TotalBreakdownMinutes"]),
                    "machine_availability_percentage": _number(row["MachineAvailabilityPercentage"]),
                    "production_rows": int(row["ProductionRows"] or 0),
                }
                for row in rows
            ],
        }

    def detailed_rows(self, filters: AnalyticsFilters) -> list[dict[str, Any]]:
        filter_sql, params = self._filters(filters)
        rows = self._all(
            f"""
            SELECT ProductionID, ProductionDate, MachineID, ShiftNumber, ComponentName,
                   CavityCount, OperatorName, RecordType, HourNumber, HourStartDateTime,
                   HourEndDateTime, ShotCounter, TotalShots, OKShots, RejectedShots,
                   TypeOfRejection, RejectionCode, BreakdownCode, TypeOfBreakdown,
                   TotalBreakdownMinutes, FieldStatusJson
            FROM dbo.vw_ApprovedHourlyProduction
            WHERE IncludeInAnalytics = 1 AND {filter_sql}
            ORDER BY ProductionDate, MachineID, ShiftNumber, HourNumber
            """,
            params,
        )
        output = []
        for row in rows:
            output.append(
                {
                    "production_id": int(row["ProductionID"]),
                    "production_date": row["ProductionDate"].isoformat(),
                    "machine_id": row["MachineID"],
                    "shift_number": int(row["ShiftNumber"]),
                    "component_name": row["ComponentName"],
                    "cavity_count": _number(row["CavityCount"]),
                    "operator_name": row["OperatorName"],
                    "record_type": row["RecordType"],
                    "hour_number": _number(row["HourNumber"]),
                    "hour_start_datetime": row["HourStartDateTime"].isoformat() if row["HourStartDateTime"] else None,
                    "hour_end_datetime": row["HourEndDateTime"].isoformat() if row["HourEndDateTime"] else None,
                    "shot_counter": _number(row["ShotCounter"]),
                    "total_shots": _number(row["TotalShots"]),
                    "ok_shots": _number(row["OKShots"]),
                    "rejected_shots": _number(row["RejectedShots"]),
                    "type_of_rejection": row["TypeOfRejection"],
                    "rejection_code": row["RejectionCode"],
                    "breakdown_code": row["BreakdownCode"],
                    "type_of_breakdown": row["TypeOfBreakdown"],
                    "breakdown_minutes": _number(row["TotalBreakdownMinutes"]),
                    "field_status_json": row["FieldStatusJson"],
                }
            )
        return output

    def rejection(self, filters: AnalyticsFilters, limit: int = 100, offset: int = 0) -> dict:
        return self._pareto(
            "dbo.vw_ApprovedRejectionDetail", "RejectionCode", "RejectionDescription",
            "RejectionQuantity", filters, limit, offset,
        )

    def breakdown(self, filters: AnalyticsFilters, limit: int = 100, offset: int = 0) -> dict:
        return self._pareto(
            "dbo.vw_ApprovedBreakdownDetail", "BreakdownCode", "BreakdownDescription",
            "BreakdownMinutes", filters, limit, offset,
        )

    def _pareto(
        self,
        view: str,
        code_column: str,
        label_column: str,
        measure_column: str,
        filters: AnalyticsFilters,
        limit: int,
        offset: int,
    ) -> dict:
        filter_sql, filter_params = self._filters(filters)
        params = {**filter_params, "limit": limit, "offset": offset}
        rows = self._all(
            f"""
            WITH Grouped AS (
                SELECT {code_column} AS Code, {label_column} AS Description,
                       SUM({measure_column}) AS Measure
                FROM {view}
                WHERE {filter_sql}
                GROUP BY {code_column}, {label_column}
            ), Ranked AS (
                SELECT Code, Description, Measure,
                       COUNT_BIG(*) OVER() AS total,
                       SUM(Measure) OVER() AS total_measure,
                       SUM(Measure) OVER(
                           ORDER BY Measure DESC, Code, Description
                           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                       ) AS cumulative_measure
                FROM Grouped
            )
            SELECT Code, Description, Measure, total,
                   CASE WHEN total_measure = 0 OR total_measure IS NULL THEN NULL
                        ELSE CAST(Measure AS decimal(19, 4)) * 100 / total_measure END AS percentage,
                   CASE WHEN total_measure = 0 OR total_measure IS NULL THEN NULL
                        ELSE CAST(cumulative_measure AS decimal(19, 4)) * 100 / total_measure END AS cumulative_percentage
            FROM Ranked
            ORDER BY Measure DESC, Code, Description
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            params,
        )
        return {
            "items": [
                {
                    "code": row["Code"],
                    "description": row["Description"],
                    "quantity_or_minutes": _number(row["Measure"]),
                    "percentage": _number(row["percentage"]),
                    "cumulative_percentage": _number(row["cumulative_percentage"]),
                }
                for row in rows
            ],
            "total": int(rows[0]["total"]) if rows else 0,
            "limit": limit,
            "offset": offset,
        }
