# FinSight AI - How It Works

## 1. The big idea: Python is the calculator, the AI is the writer

Finance numbers must be right. So **every figure is calculated by ordinary Python functions** (`modules/`).
The Claude AI is only allowed to *ask for* those figures (through "tools") and then *explain* them in words.
If the data does not contain something (e.g. Net Profit with no tax data) the tools say so and the AI must say so too.

```
Excel file -> data_loader -> data_validation -> clean table (session)
                                   |
        financial_calculations / variance_analysis / forecasting   (the maths)
                                   |
           agent_tools (7 tools) <---- ai_agent <---- Claude API
                                   |
     dashboard, pages, chatbot, insights, PDF/Excel reports  (what you see)
```

## 2. Data flow

1. **Upload** (`views/upload_page.py`) reads the sheet with Pandas (`data_loader.py`).
2. **Validation** (`data_validation.py`) renames friendly headings (e.g. `SG&A Budget` -> `SGA_Budget`), checks required columns,
   converts months (`Jan 2026` -> a real date), finds empty cells, text in number columns, duplicate months, negatives and zeros.
   *Nothing is silently fixed*: errors block loading, warnings are shown.
3. The clean table is stored in Streamlit's **session state** (`utils/state.py`). Every page reads it from there.

## 3. Financial modules

**Formulas** (`financial_calculations.py`)

- Gross Profit = Revenue - Cost of Sales (COGS)
- Gross Margin % = Gross Profit / Revenue x 100
- EBITDA = Gross Profit - SG&A - R&D
- EBITDA Margin % = EBITDA / Revenue x 100
- Net Profit = EBITDA - Depreciation - Interest - Tax *(only if those columns exist; otherwise "cannot be calculated")*

Totals add up the months; **total margins are recalculated from totals** (not an average of monthly margins). Division by zero returns "N/A", never a crash.

**Variance** (`variance_analysis.py`)

- Variance = Actual - Budget; Variance % = (Actual - Budget) / |Budget| x 100 (N/A if Budget = 0).
- Revenue/profit: positive = Favourable. Expenses: positive = Unfavourable. Margins: higher = Favourable, shown in percentage points.
- The **EBITDA bridge** splits the EBITDA variance into revenue, cost of sales, SG&A and R&D effects; the pieces always add up exactly.

**Forecasting** (`forecasting.py`) forecasts only Revenue, COGS, SG&A and R&D, then *derives* Gross Profit, margins and EBITDA with the same formulas.

| Method | Idea |
|---|---|
| Driver-based | Revenue grows at its average monthly growth (capped at ±15%); costs stay at their historical % of revenue |
| Linear trend | Fit a straight line through each line item and extend it |
| Moving average | Average of the last (up to) 3 months, rolled forward |

Methods are listed in one dictionary (`FORECAST_METHODS`) - to add a method, write one function and add one entry.
Short history triggers warnings; every forecast carries a "not a guarantee" notice and a list of assumptions.

## 4. The AI agent

**Tools** (`agent_tools.py`) - plain Python methods returning JSON-friendly data:

| Tool | Gives |
|---|---|
| `get_financial_summary` | company, period, headline actual vs budget |
| `calculate_kpis` | all KPIs for all months or one month (Actual/Budget) |
| `perform_variance_analysis` | variance table, optional month/metric filter |
| `get_monthly_performance` | month-by-month table |
| `generate_forecast` | forecast + assumptions + warnings |
| `get_financial_trends` | MoM changes, direction, best/worst months |
| `generate_management_summary` | full fact pack + rule-based observations |

**The loop** (`ai_agent.py`), in plain words:

1. Your question + the tool list go to Claude.
2. Claude answers either with text *or* "please run tool X with these inputs".
3. We run the Python tool, send the real result back.
4. Repeat (max 6 rounds) until Claude writes the final answer.

A system prompt forbids invented numbers, requires saying "not available" when data is missing, and requires forecasts to be called estimates.
Bad inputs (e.g. a month not in the data) come back as `{"error": ...}` so the AI can explain them.

**Errors**: missing key, missing SDK, wrong key, rate limit, no internet, overload, empty answer, too many tool steps - each becomes a plain-English message,
and the app falls back to the built-in assistant (`chatbot.py`), which answers common questions with the **same tools** using keyword rules.

**Insights** (`ai_insights.py`): `build_management_facts` collects all numbers; either Claude writes the 8 required sections from that JSON,
or `generate_rule_based_insights` writes them with fixed rules. Rule-based text states *what* happened and phrases causes as questions to investigate.

## 5. Reports (`report_generator.py`)

- **PDF** (ReportLab): cover, simulated-data and forecast notices, KPI table, revenue/expense/margin/EBITDA sections with charts, variance table,
  forecast table (shaded rows marked "(F)"), assumptions, insights (labelled with their source) and risks/questions. Uses "Rs." because standard PDF fonts lack ₹.
- **Excel** (Pandas + OpenPyXL): Notes, KPI Summary, Monthly Analysis, Variance Analysis, Forecast (forecast rows shaded). Values are exported as numbers, not live formulas.

## 6. Screens

`app.py` sets up the page, draws the sidebar (`components/sidebar.py`) and calls the matching file in `views/`.
`components/charts.py` holds all Plotly charts with one colour code: grey dotted = budget, navy = actual, orange dashed = forecast.
When no data is loaded, every page except Upload shows a clear message with a button to the upload page.

## 7. Ideas for extending

- Add a forecasting method: one function + one line in `FORECAST_METHODS`.
- Add a KPI: add a `Metric` in `financial_calculations.py`, then it flows into variance tables and charts.
- Add an AI tool: add a method + schema in `agent_tools.py` and an entry in `run_tool`'s dictionary.
