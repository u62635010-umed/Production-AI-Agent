# Existing Excel mapping inventory

This inventory records the Excel contract present before the backend upgrade.
The mapping is a row based table schema: one row per extracted hourly, shift
total, or report record. The `report_field_mapping` section in
`config/excel_mapping.yaml` maps extracted field paths to named columns in
`Production Data`; it does not define fixed worksheet cell coordinates.

## Workbook and worksheets

| Item | Existing behavior |
| --- | --- |
| Configured workbook | `Templates/production_sheet.xlsx` |
| Tracked clean template | `Templates/production_sheet.template.xlsx` |
| Original template worksheets | `Quality`, `production_summary` |
| Production history worksheet | `Production Data` |
| Analysis worksheet | `Production Summary` |
| Chart worksheet | `Charts` |
| Audit worksheet | `Production Audit` |
| History table | `ProductionDataTable`, headers in row 1, data from row 2, columns A:AO |

The clean tracked template contains only the two original worksheets. The app
adds its history, summary, chart, and audit worksheets when a confirmed record
is saved. The separate local working workbook is ignored by Git and is never
used as a test fixture.

## Production Data column contract

Column positions below are part of the existing mapping and must remain stable.

| Column | Header | Source / role |
| --- | --- | --- |
| A | Record ID | Generated record identifier |
| B | Duplicate Check Key | Generated date, machine, shift, and record identity |
| C | Record Status | Active or Superseded |
| D | Source Image SHA-256 | Uploaded image hash |
| E | Source Photo | Uploaded filename |
| F | Confirmed At (UTC) | Confirmation timestamp |
| G | Production Date | `production_date` |
| H | Machine ID | `machine_id` |
| I | Component Name | `component_name` |
| J | Number of Cavities | `number_of_cavities` |
| K | Target | `target` |
| L | Target Unit | `target_unit` |
| M | Operator Name | `operator_name` |
| N | Row Type | `records[].record_type` |
| O | Shift Number | `records[].shift_number` |
| P | Shift Time Range | Derived from the existing shift schedule |
| Q | Shift Heat No. | Matching shift `heat_number`, then report-level `heat_number` |
| R | Opt. Sign (Checked By) | Matching shift `operator_signature` |
| S | Shift I/C Sign (Verified By) | Matching shift `shift_ic_signature` |
| T | Shift Remarks | Matching shift `remarks` |
| U | Hour Row (1-8) | `records[].hour_number` |
| V | Production Period | `records[].period` |
| W | Shot Count | `records[].shot_counter` |
| X | Total Shot | `records[].total_shots` |
| Y | OK Shot | `records[].ok_shots` |
| Z | Rej. Shot | `records[].rejected_shots` |
| AA | Type of Rej. | `records[].type_of_rejection` |
| AB | Rejection Code | `records[].rejection_code` |
| AC | Rejection Reason | `records[].rejection_reason` |
| AD | Produced Parts | `records[].produced_parts` |
| AE | Rejection Details (JSON) | `records[].rejection_details` serialized as JSON |
| AF | Type of BD | `records[].type_of_breakdown` |
| AG | Breakdown Code | `records[].breakdown_code` |
| AH | Breakdown Reason | `records[].breakdown_reason` |
| AI | BD/no. of min | `records[].breakdown_minutes` |
| AJ | Hourly Remarks | `records[].remarks` |
| AK | Report Remarks | `remarks` |
| AL | Other Entries (JSON) | `other_entries` serialized as JSON |
| AM | Field Status (JSON) | Per-field observed, blank, unreadable, or review status |
| AN | Missing Fields (JSON) | Missing field paths serialized as JSON |
| AO | Demo Record | Boolean marker; demo records are not production data |

The mapping also preserves zero separately from missing values. Missing numeric
values can be stored as zero in the numeric column, with their missing status
retained in the status and missing-fields JSON columns.

## Other workbook behavior covered by regression checks

- Existing `Quality` and `production_summary` worksheets and their contents are
  retained when production data is saved.
- The production history table starts at `A1`, uses the exact 41 headers above,
  and expands by row as records are added.
- Confirmation updates `Production Summary`, `Charts`, and `Production Audit`.
- Duplicate image and active record checks remain part of the save workflow.
- Test output is written under pytest's temporary directory; the tracked
  template and local working workbook are not overwritten.

