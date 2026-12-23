# Power BI integration readiness

This folder defines a proposed star-shaped Power BI model over the approved
SQL Server views. It does not contain a PBIX file or a verified Power BI
dashboard. The current production schema remains the transactional source;
the `vw_Pbi*` views provide reporting grains without copying or rewriting
production data.

## Model and relationships

```mermaid
erDiagram
    DimDate ||--o{ FactHourlyProduction : ProductionDate
    DimMachine ||--o{ FactHourlyProduction : MachineID
    DimShift ||--o{ FactHourlyProduction : ShiftNumber
    DimHour ||--o{ FactHourlyProduction : HourNumber
    DimComponent ||--o{ FactHourlyProduction : ComponentName
    DimDate ||--o{ FactShiftTarget : ProductionDate
    DimMachine ||--o{ FactShiftTarget : MachineID
    DimShift ||--o{ FactShiftTarget : ShiftNumber
    DimComponent ||--o{ FactShiftTarget : ComponentName
    DimDate ||--o{ FactRejection : ProductionDate
    DimMachine ||--o{ FactRejection : MachineID
    DimShift ||--o{ FactRejection : ShiftNumber
    DimHour ||--o{ FactRejection : HourNumber
    DimComponent ||--o{ FactRejection : ComponentName
    DimRejection ||--o{ FactRejection : RejectionCode
    DimDate ||--o{ FactBreakdown : ProductionDate
    DimMachine ||--o{ FactBreakdown : MachineID
    DimShift ||--o{ FactBreakdown : ShiftNumber
    DimHour ||--o{ FactBreakdown : HourNumber
    DimComponent ||--o{ FactBreakdown : ComponentName
    DimBreakdown ||--o{ FactBreakdown : BreakdownCode
```

Each relationship is one-to-many from a dimension to a fact, with single
direction filtering from the dimension. Natural keys are used in these views
to keep the integration additive. If a larger warehouse is introduced, replace
the natural keys with managed surrogate keys and decide how component or
machine name changes should be historized.

| Proposed Power BI table | SQL view/table | Grain |
| --- | --- | --- |
| DimDate | `dbo.DimDate` | One calendar date |
| DimMachine | `dbo.vw_PbiDimMachine` | One machine ID |
| DimShift | `dbo.vw_PbiDimShift` | One of the three shifts |
| DimHour | `dbo.vw_PbiDimHour` | One hour number, plus 0 for a shift-total fallback |
| DimComponent | `dbo.vw_PbiDimComponent` | One component name |
| DimRejection | `dbo.vw_PbiDimRejection` | One rejection code |
| DimBreakdown | `dbo.vw_PbiDimBreakdown` | One breakdown code |
| FactHourlyProduction | `dbo.vw_PbiFactHourlyProduction` | One included hourly row or shift-total fallback row |
| FactShiftTarget | `dbo.vw_PbiFactShiftTarget` | One approved shift |
| FactRejection | `dbo.vw_PbiFactRejection` | One rejection code on one production row |
| FactBreakdown | `dbo.vw_PbiFactBreakdown` | One breakdown code on one production row |

`FactShiftTarget` has a separate grain because the target is recorded per
shift. Joining it into hourly rows would multiply the target for shifts with
eight hourly records. The rejection and breakdown facts also stay separate so
multiple detail codes do not multiply shot totals.

## Install the SQL objects

In SSMS, select `ProductionAnalyticsDB` and run in this order:

1. `src/database/sql/tables.sql`
2. `src/database/sql/indexes.sql`
3. `src/database/sql/views.sql`
4. `powerbi/sql/dim_date.sql`
5. `powerbi/sql/views.sql`

The Power BI scripts use `CREATE OR ALTER VIEW/PROCEDURE` and require SQL
Server 2016 SP1 or later.

Then create a calendar range that covers your reports and planned horizon:

```sql
EXEC dbo.usp_RefreshDimDate
    @StartDate = '2020-01-01',
    @EndDate = '2035-12-31';
```

Re-running the procedure adds missing dates and leaves existing rows intact.
The date dimension labels weekdays and months using the SQL Server session
language; set the SSMS/database language to English if English labels are
needed. The weekday number is Monday=1 through Sunday=7.

## Connect from Power BI Desktop

1. Choose **Get data → SQL Server**.
2. Enter the SQL Server instance and `ProductionAnalyticsDB`.
3. Choose Import for an interactive dashboard with responsive slicers, or
   DirectQuery when source freshness and capacity requirements justify its
   additional query load and latency.
4. Select the `vw_Pbi*` views and `DimDate` table. Do not load raw production
   tables unless a report specifically needs them.
5. Rename the imported query tables to the logical names in the first column
   of the table above (for example, rename `vw_PbiFactHourlyProduction` to
   `FactHourlyProduction`). This matches the names used by `measures.dax`.
6. In Model view, create the one-to-many, single-direction relationships
   shown above. Relate `DimDate[CalendarDate]` to each fact's
   `[ProductionDate]`; relate `DimHour[HourNumber]` to each fact that has an
   hour number; and mark `DimDate` as the date table using
   `[CalendarDate]`.
7. Set date, whole-number, decimal, and percentage formats in the model.
   Format the percentage measures in `measures.dax` as Percentage; keep them
   as ratios rather than multiplying by 100.

The views contain approved records only. `Total Production` and
`Total Rejection` in the DAX file use hourly production measures. Rejection
detail quantity is available independently through `FactRejection` for
code-level analysis; it can differ when the source sheet's detail-code
breakdown is incomplete. `Total Downtime` uses hourly total breakdown minutes;
use `FactBreakdown` to analyze minutes by breakdown code.
`Target Achievement` compares shots with rows whose target unit is shot(s);
review `TargetUnit` when the source contains mixed units.

## Power Query and refresh

- Prefer the SQL reporting views as the source. They retain the approved-row
  and no-double-count logic in SQL Server.
- Keep the `Fact*` tables at their declared grains. Do not merge multiple
  rejection or breakdown rows into the hourly fact before summing shots.
- Keep filter steps foldable to SQL when possible. Confirm folding in Power
  Query before using incremental refresh on a large fact view.
- Import mode refreshes on demand in Desktop. For scheduled refresh in the
  Power BI service, configure an on-premises data gateway that can reach SQL
  Server and grant the gateway identity least-privilege read access to the
  reporting views and date table. A laptop's `localhost` is not reachable by
  the cloud service without a correctly configured gateway.
- DirectQuery sends queries to SQL Server when report visuals are used. Check
  query latency, indexes, concurrency, and gateway connectivity before
  choosing it.
- Use a date range that covers all source rows before enabling incremental
  refresh. Keep credentials in Power BI's data-source credential store, not
  in this repository or Power Query text.

`measures.dax` contains the requested production, quality, downtime, target,
period comparison, cumulative period, and machine-ranking measures. DAX has
not been executed in a Power BI model, and SQL scripts have not been run
against a live SQL Server in this development environment.
