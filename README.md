# 🤖 Automated Inventory Data Sync Bot

> A production-grade Python 3 bot that simulates a real-world WMS (Warehouse Management System) integration — extracting, processing, and batch-syncing inventory data to a Google Sheets dashboard.

---

## 📦 Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.10+ |
| Data Processing | `pandas` |
| Sheets API Client | `gspread` |
| Google Auth | `google-auth` (Service Account) |
| Config Management | `python-dotenv` |

---

## 🏗️ Architecture

```
CSV (WMS Export)
      │
      ▼
┌─────────────────────────┐
│   InventorySyncBot      │
│  ─────────────────────  │
│  Step 1: extract_data() │  ← Load CSV into pandas DataFrame
│  Step 2: clean_data()   │  ← Algo 3: Handle missing Bin_Location
│  Step 3: detect_low_stock() │ ← Algo 1: Flag NEEDS REPLENISHMENT
│  Step 4: sort_by_zone() │  ← Algo 2: Sort by Warehouse_Zone
│  Step 5: add_sync_timestamp() │ ← Enrich with audit metadata
│  Step 6: push_to_sheets() │ ← BATCH UPDATE — single API call
└─────────────────────────┘
      │
      ▼
Google Sheets (WMS_Dashboard)
├── INVENTORY_REPORT   ← Full processed report
└── SYNC_STATS         ← Run summary (counts, last sync time)
```

---

## 📋 Business Logic Algorithms

### Algorithm 1 — Low Stock Detection
```
if Current_Stock == 0            → CRITICAL — ZERO STOCK
if Current_Stock < Min_Threshold → NEEDS REPLENISHMENT
else                             → OK
```

### Algorithm 2 — Zone Sorting
Rows are sorted by `Warehouse_Zone` → `Bin_Location` → `SKU_ID` so pickers can walk zones in order.

### Algorithm 3 — Data Cleaning
- Empty `Bin_Location` → replaced with `UNASSIGNED`
- Whitespace stripped from all string fields
- Fully duplicate rows dropped

---

## ☁️ Google Cloud Setup (One-Time)

### Step 1: Create a Google Cloud Project
1. Go to https://console.cloud.google.com
2. Click **"New Project"** → name it (e.g. `wms-inventory-bot`)

### Step 2: Enable APIs
In the project, go to **APIs & Services → Library** and enable:
- Google Sheets API
- Google Drive API

### Step 3: Create a Service Account
1. Go to **APIs & Services → Credentials**
2. Click **"Create Credentials" → "Service Account"**
3. Give it a name (e.g. `inventory-bot-sa`), Role: **Editor**

### Step 4: Download the JSON Key
1. Click on your new Service Account → **Keys tab**
2. **Add Key → Create New Key → JSON**
3. Save the file as `service_account.json` in the project root

### Step 5: Share the Google Sheet
1. Create a new Google Spreadsheet named exactly: **`WMS_Dashboard`**
2. Click **Share** and add the Service Account email (found under `"client_email"` in the JSON)
3. Give it **Editor** access

---

## ⚙️ Installation

```bash
git clone https://github.com/your-username/inventory-sync-bot.git
cd inventory-sync-bot

python -m venv venv
venv\Scripts\activate

pip install -r requirements.txt
```

---

## 🚀 Run the Bot

```bash
python inventory_sync_bot.py
```

---

## 📁 Project Structure

```
inventory-sync-bot/
├── inventory_sync_bot.py     ← Main bot (OOP, all business logic)
├── mock_inventory_data.csv   ← 25-row WMS mock data with edge cases
├── requirements.txt
├── .env                      ← Config (gitignored)
├── service_account.json      ← Google credentials (gitignored)
└── README.md
```

---

## 🔐 .gitignore (Important)

```
service_account.json
.env
*.log
venv/
__pycache__/
```
