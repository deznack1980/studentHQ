from __future__ import annotations

import logging
import pandas as pd
from openpyxl.styles import Font, PatternFill


def _format_sheet(ws) -> None:
    ws.freeze_panes = "A2"

    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, len(val))
        ws.column_dimensions[col_letter].width = min(max_len + 2, 28)

    for cell in ws[1]:
        cell.font = Font(bold=True)

    tier_col = None
    for idx, cell in enumerate(ws[1], start=1):
        if cell.value == "Tier":
            tier_col = idx
            break

    if tier_col is not None:
        for row in range(2, ws.max_row + 1):
            cell = ws.cell(row=row, column=tier_col)
            if cell.value == "BET":
                cell.fill = PatternFill("solid", fgColor="C6EFCE")
            elif cell.value == "WATCH":
                cell.fill = PatternFill("solid", fgColor="FFEB9C")


def save_excel_report(output_file: str, signal_df: pd.DataFrame, diagnostics_df: pd.DataFrame | None) -> None:
    signal_export = signal_df.copy()

    if signal_export.empty:
        signal_export = pd.DataFrame(columns=[
            "Sport", "Game", "Market", "Selection", "Point", "Odds",
            "Implied %", "Model %", "Edge %", "Book", "Start Time",
            "Snapshot Time", "Tier", "Rank", "Prev Odds", "Open Odds",
            "Move From Prev", "Move From Open", "CLV Odds", "CLV Edge %",
            "Result", "PnL Units",
        ])
        logging.info("No WATCH or BET signals found. Writing empty report.")

    with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
        signal_export.to_excel(writer, sheet_name="signals", index=False)
        _format_sheet(writer.sheets["signals"])

        if diagnostics_df is not None:
            diagnostics_df.to_excel(writer, sheet_name="diagnostics", index=False)
            _format_sheet(writer.sheets["diagnostics"])

    logging.info("Saved %s rows to %s", len(signal_df), output_file)