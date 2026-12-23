from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class ReportingPeriod:
    report_type: str
    start_date: date
    end_date: date
    previous_start_date: date
    previous_end_date: date
    label: str
    file_stem: str


def _add_months(value: date, month_delta: int) -> date:
    month_index = value.year * 12 + value.month - 1 + month_delta
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    last_day = (next_month - timedelta(days=1)).day
    return date(year, month, min(value.day, last_day))


def previous_complete_month(as_of: date | None = None) -> ReportingPeriod:
    today = as_of or date.today()
    current_month_start = date(today.year, today.month, 1)
    end = current_month_start - timedelta(days=1)
    start = date(end.year, end.month, 1)
    return monthly_period(start.year, start.month)


def previous_complete_quarter(as_of: date | None = None) -> ReportingPeriod:
    today = as_of or date.today()
    current_quarter_start_month = ((today.month - 1) // 3) * 3 + 1
    current_quarter_start = date(today.year, current_quarter_start_month, 1)
    start = _add_months(current_quarter_start, -3)
    quarter_number = ((start.month - 1) // 3) + 1
    return quarterly_period(start.year, quarter_number)


def monthly_period(year: int, month: int) -> ReportingPeriod:
    if year < 2000 or year > 9998 or month not in range(1, 13):
        raise ValueError("A valid report year and month are required.")
    start = date(year, month, 1)
    next_month = _add_months(start, 1)
    end = next_month - timedelta(days=1)
    previous_end = start - timedelta(days=1)
    previous_start = date(previous_end.year, previous_end.month, 1)
    return ReportingPeriod(
        report_type="monthly",
        start_date=start,
        end_date=end,
        previous_start_date=previous_start,
        previous_end_date=previous_end,
        label=start.strftime("%B %Y"),
        file_stem=f"Production_Monthly_{start.year}_{start.month:02d}",
    )


def quarterly_period(year: int, quarter: int) -> ReportingPeriod:
    if year < 2000 or year > 9998 or quarter not in (1, 2, 3, 4):
        raise ValueError("A valid report year and quarter are required.")
    start = date(year, (quarter - 1) * 3 + 1, 1)
    next_quarter = _add_months(start, 3)
    end = next_quarter - timedelta(days=1)
    previous_start = _add_months(start, -3)
    previous_end = start - timedelta(days=1)
    return ReportingPeriod(
        report_type="quarterly",
        start_date=start,
        end_date=end,
        previous_start_date=previous_start,
        previous_end_date=previous_end,
        label=f"Q{quarter} {year}",
        file_stem=f"Production_Quarterly_{year}_Q{quarter}",
    )
