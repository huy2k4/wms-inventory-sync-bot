"""
================================================================================
  Automated Inventory Data Sync Bot — Core Engine (Refactored for Streamlit)
  Version : 2.0.0
================================================================================
"""

import io
import os
import logging
from datetime import datetime, timezone
from typing import Optional, Callable

import pandas as pd
import gspread
from google.oauth2.service_account import Credentials

# ─── Constants ────────────────────────────────────────────────────────────────
GOOGLE_API_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

RAW_COLUMNS = [
    "SKU_ID", "Product_Name", "Warehouse_Zone",
    "Bin_Location", "Current_Stock", "Minimum_Threshold", "Last_Updated",
]

OUTPUT_COLUMNS = [
    "SKU_ID", "Product_Name", "Warehouse_Zone", "Bin_Location",
    "Current_Stock", "Minimum_Threshold", "Restock_Status", "Last_Updated", "Sync_Time",
]

STATUS_OK            = "OK"
STATUS_REPLENISHMENT = "NEEDS REPLENISHMENT"
STATUS_CRITICAL      = "CRITICAL — ZERO STOCK"
BIN_UNASSIGNED       = "UNASSIGNED"

INVENTORY_TAB        = "INVENTORY_REPORT"
STATS_TAB            = "SYNC_STATS"


# ──────────────────────────────────────────────────────────────────────────────
class InventorySyncBot:
    """
    Core WMS sync engine. Accepts input from CSV path OR uploaded file bytes.
    All log messages are emitted via a callback so Streamlit can stream them live.

    Parameters
    ----------
    sheet_name      : Target Google Spreadsheet name.
    credentials     : dict (service account JSON) OR path string to JSON file.
    log_callback    : Optional callable(level, message) for streaming logs to UI.
    csv_path        : Path to CSV file (used if no df_input provided).
    """

    def __init__(
        self,
        sheet_name: str,
        credentials,
        log_callback: Optional[Callable] = None,
        csv_path: Optional[str] = None,
    ) -> None:
        self.sheet_name     = sheet_name
        self.credentials    = credentials
        self.csv_path       = csv_path
        self._log_callback  = log_callback
        self.gc             = None
        self.spreadsheet    = None
        self.df: Optional[pd.DataFrame] = None
        self.results        = {}

        # Internal logger (always writes to Python logging)
        self._logger = logging.getLogger(self.__class__.__name__)

    # ─── Logging helper ───────────────────────────────────────────────────────

    def _log(self, level: str, msg: str) -> None:
        """Emit log to both Python logging and the UI callback."""
        getattr(self._logger, level.lower(), self._logger.info)(msg)
        if self._log_callback:
            self._log_callback(level.upper(), msg)

    # ─── Step 0: Connect ──────────────────────────────────────────────────────

    def _connect_sheets(self) -> None:
        self._log("INFO", f"Connecting to Google Sheets → '{self.sheet_name}'...")
        try:
            if isinstance(self.credentials, dict):
                creds = Credentials.from_service_account_info(
                    self.credentials, scopes=GOOGLE_API_SCOPES
                )
            else:
                creds = Credentials.from_service_account_file(
                    self.credentials, scopes=GOOGLE_API_SCOPES
                )
            self.gc          = gspread.authorize(creds)
            self.spreadsheet = self.gc.open(self.sheet_name)
            self._log("INFO", f"✅ Connected to spreadsheet: '{self.sheet_name}'")
            self._ensure_worksheet(INVENTORY_TAB, rows=1000, cols=12)
            self._ensure_worksheet(STATS_TAB,     rows=10,   cols=5)
        except gspread.exceptions.SpreadsheetNotFound:
            raise RuntimeError(
                f"Spreadsheet '{self.sheet_name}' not found. "
                "Make sure the Service Account has Editor access."
            )

    def _ensure_worksheet(self, title: str, rows: int, cols: int) -> gspread.Worksheet:
        try:
            ws = self.spreadsheet.worksheet(title)
        except gspread.exceptions.WorksheetNotFound:
            ws = self.spreadsheet.add_worksheet(title=title, rows=rows, cols=cols)
            self._log("INFO", f"  Created worksheet tab: '{title}'")
        return ws

    # ─── Step 1: Extract ──────────────────────────────────────────────────────

    def extract_data(self, file_bytes: Optional[bytes] = None) -> None:
        """Load from uploaded file bytes OR from csv_path."""
        self._log("INFO", "STEP 1 — EXTRACT: Loading inventory data...")
        try:
            if file_bytes is not None:
                self.df = pd.read_csv(io.BytesIO(file_bytes), dtype=str)
                self._log("INFO", f"  Source: uploaded file ({len(self.df)} rows)")
            elif self.csv_path:
                self.df = pd.read_csv(self.csv_path, dtype=str)
                self._log("INFO", f"  Source: {self.csv_path} ({len(self.df)} rows)")
            else:
                raise ValueError("No data source provided. Upload a CSV or set csv_path.")

            missing = set(RAW_COLUMNS) - set(self.df.columns)
            if missing:
                raise ValueError(f"CSV missing required columns: {missing}")

            self.df["Current_Stock"]     = pd.to_numeric(self.df["Current_Stock"],     errors="coerce").fillna(0).astype(int)
            self.df["Minimum_Threshold"] = pd.to_numeric(self.df["Minimum_Threshold"], errors="coerce").fillna(0).astype(int)
            self._log("INFO", f"  ✅ {len(self.df)} records extracted & schema validated.")
        except Exception as exc:
            self._log("ERROR", f"  Extraction failed: {exc}")
            raise

    # ─── Step 2: Clean ────────────────────────────────────────────────────────

    def clean_data(self) -> None:
        self._log("INFO", "STEP 2 — CLEAN: Applying data-cleaning rules...")
        before = len(self.df)

        str_cols = self.df.select_dtypes(include="str").columns
        self.df[str_cols] = self.df[str_cols].apply(lambda c: c.str.strip())

        empty_bin = self.df["Bin_Location"].isna() | (self.df["Bin_Location"] == "")
        unassigned_count = int(empty_bin.sum())
        self.df.loc[empty_bin, "Bin_Location"] = BIN_UNASSIGNED
        self._log("INFO", f"  {unassigned_count} empty Bin_Location(s) → '{BIN_UNASSIGNED}'")

        self.df.drop_duplicates(inplace=True)
        dropped = before - len(self.df)
        if dropped:
            self._log("WARNING", f"  Dropped {dropped} duplicate row(s).")

        self._log("INFO", f"  ✅ Cleaning complete — {len(self.df)} records remain.")

    # ─── Step 3: Low Stock Detection ──────────────────────────────────────────

    def detect_low_stock(self) -> None:
        self._log("INFO", "STEP 3 — ANALYZE: Running Low Stock Detection...")

        def classify(row: pd.Series) -> str:
            if row["Current_Stock"] == 0:
                return STATUS_CRITICAL
            if row["Current_Stock"] < row["Minimum_Threshold"]:
                return STATUS_REPLENISHMENT
            return STATUS_OK

        self.df["Restock_Status"] = self.df.apply(classify, axis=1)

        ok       = int((self.df["Restock_Status"] == STATUS_OK).sum())
        replen   = int((self.df["Restock_Status"] == STATUS_REPLENISHMENT).sum())
        critical = int((self.df["Restock_Status"] == STATUS_CRITICAL).sum())

        self._log("INFO", f"  ✅ OK                  : {ok} SKUs")
        self._log("INFO", f"  ⚠️  NEEDS REPLENISHMENT : {replen} SKUs")
        self._log("INFO", f"  🔴 CRITICAL (zero)     : {critical} SKUs")

        self.results.update({
            "total": len(self.df),
            "ok": ok,
            "replenishment": replen,
            "critical": critical,
        })

    # ─── Step 4: Sort ─────────────────────────────────────────────────────────

    def sort_by_zone(self) -> None:
        self._log("INFO", "STEP 4 — SORT: Sorting by Warehouse_Zone + Bin_Location...")
        self.df.sort_values(
            by=["Warehouse_Zone", "Bin_Location", "SKU_ID"],
            ascending=True, inplace=True,
        )
        self.df.reset_index(drop=True, inplace=True)
        self._log("INFO", "  ✅ Sorted by zone walk order.")

    # ─── Step 5: Enrich ───────────────────────────────────────────────────────

    def add_sync_timestamp(self) -> None:
        self._log("INFO", "STEP 5 — ENRICH: Adding Sync_Time column...")
        sync_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        self.df["Sync_Time"] = sync_time
        self.results["sync_time"] = sync_time
        self._log("INFO", f"  ✅ Sync_Time: {sync_time}")

    # ─── Step 6: Batch Push ───────────────────────────────────────────────────

    def push_to_sheets(self) -> None:
        self._log("INFO", f"STEP 6 — SYNC: Batch pushing {len(self.df)} records to Google Sheets...")
        try:
            ws = self.spreadsheet.worksheet(INVENTORY_TAB)
            ws.clear()

            output_df = self.df[OUTPUT_COLUMNS].astype(str)
            payload   = [OUTPUT_COLUMNS] + output_df.values.tolist()

            end_col = chr(ord("A") + len(OUTPUT_COLUMNS) - 1)
            ws.update(values=payload, range_name=f"A1:{end_col}{len(payload)}")
            self._log("INFO", f"  ✅ {len(self.df)} records synced → {INVENTORY_TAB}!A1:{end_col}{len(payload)}")

            # Header formatting
            try:
                ws.format(f"A1:{end_col}1", {
                    "textFormat": {"bold": True},
                    "backgroundColor": {"red": 0.12, "green": 0.12, "blue": 0.12},
                })
            except Exception:
                pass

            # Update SYNC_STATS tab
            ws_stats = self.spreadsheet.worksheet(STATS_TAB)
            ws_stats.clear()
            ws_stats.update(values=[
                ["Metric",                       "Value"],
                ["Last Sync Time (UTC)",          self.results.get("sync_time", "")],
                ["Total SKUs Processed",          str(self.results.get("total", 0))],
                ["Status: OK",                   str(self.results.get("ok", 0))],
                ["Status: NEEDS REPLENISHMENT",  str(self.results.get("replenishment", 0))],
                ["Status: CRITICAL (Zero Stock)",str(self.results.get("critical", 0))],
            ], range_name="A1:B6")
            self._log("INFO", f"  ✅ SYNC_STATS tab updated.")

        except gspread.exceptions.APIError as e:
            self._log("ERROR", f"  Google API Error: {e}")
            raise

    # ─── Public Orchestrator ──────────────────────────────────────────────────

    def run(self, file_bytes: Optional[bytes] = None) -> dict:
        """
        Run the full pipeline. Returns a results dict.
        Pass file_bytes (from Streamlit uploader) to override csv_path.
        """
        start = datetime.now(timezone.utc)
        self._log("INFO", "=" * 60)
        self._log("INFO", "  Automated Inventory Data Sync Bot — START")
        self._log("INFO", "=" * 60)

        self._connect_sheets()
        self.extract_data(file_bytes=file_bytes)
        self.clean_data()
        self.detect_low_stock()
        self.sort_by_zone()
        self.add_sync_timestamp()
        self.push_to_sheets()

        elapsed = round((datetime.now(timezone.utc) - start).total_seconds(), 2)
        self.results["elapsed"] = elapsed
        self.results["sheet_name"] = self.sheet_name

        self._log("INFO", "=" * 60)
        self._log("INFO", f"  ✅ Done in {elapsed}s — {self.results['total']} records synced.")
        self._log("INFO", "=" * 60)

        return self.results
