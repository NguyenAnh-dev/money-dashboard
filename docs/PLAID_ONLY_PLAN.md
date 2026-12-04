# Plan: Plaid-only, part 2 — remove the bank-CSV path outside `adapters/`

## Context
Part 1 (done) deleted `adapters/csv_source.py`. Plaid is now the only real source, and `fake.py` stays as the offline fixture. As a result `main.py` and `subscriptions.py` no longer load, and 15 test files fail to load: every one of them imports `import_csv.py`, which imports the deleted adapter. This pass removes the CSV import path everywhere else, gets the app and tests running again, and keeps the one general helper worth keeping.

Owner decisions and facts:
- Keep `fake.py`.
- No database file exists on this machine. There is no `money.db` and no other `*.db`/`*.sqlite*` outside `venv/`, and `.env` does not set `DB_PATH`. So there is no old CSV data to protect, and CSV support is **removed completely** rather than kept read-only.

## Code worth keeping, and where it goes
| Code (current home) | Keep? | New home | Why |
|---|---|---|---|
| `safe()` + `_UNSAFE` (`import_csv.py`) | **Yes, needed now** | new `core/text.py` | Escapes control characters before terminal output. Used by `main.py`, `subscriptions.py` and tests. Nothing CSV-specific about it, it has no dependencies, and `core/` is where shared helpers already live (`core/money.py`). |
| Stored-cents range guard `_SQLITE_MIN/_MAX` (deleted `csv_source.py`) | Optional, **not now** | `core/money.py` if ever wanted | Plaid amounts can't realistically reach 9.2e16 dollars. |
| `validate`, `build_source`, `parse`, `preview`, `commit`, `import_csv`, `main` (`import_csv.py`) | No | — | CSV import flow only. Git history keeps them. |
| `sync._report`, `sync.sync_source` | Yes (unchanged) | `sync.py` | Already general; Plaid sync uses them. |

## Changes

### 1. Get the app running again
- Create `core/text.py` holding `safe` and `_UNSAFE`, moved verbatim.
- `main.py:12` and `subscriptions.py:10`: import `safe` from `core.text`.

### 2. Remove the CSV entry points
- Delete `import_csv.py` and `fixtures/bank_export.csv`.
- `data_source.py`: remove the `csv` branch (lines 96-101), and remove `csv` from the module docstring, the `active_source_name` docstring, the `_for_user` docstring and the error message's valid list.
- `.env.example`: remove the `CSV_PATH` lines; the `DATA_SOURCE` comment lists `"fake"` and `"plaid"`.
- `.gitignore`: keep `*.csv` (it stops someone committing a real statement by accident) and drop the `!/fixtures/bank_export.csv` exception.

### 3. Remove CSV from the data model
- `core/models.py`: **delete `Provider.CSV`**. Reword the docstrings that list "a bank CSV" as a source (lines 8, 66, 110, 231).
- `core/migrations.py:11`: `USER_SCOPED_PROVIDERS = (Provider.FAKE.value, Provider.CSV.value)` → `(Provider.FAKE.value, "csv")`. Migrations are a fixed record of how older database files get upgraded, so they keep the literal `'csv'` instead of depending on an enum that no longer exists. Line 481 (`WHERE provider = 'csv'`) stays as it is for the same reason.
- `core/store.py` CHECK constraints `provider IN ('fake', 'plaid', 'csv')` (lines 157, 212, 265): **leave as they are**. They only *allow* `'csv'`, and with the adapter and enum gone nothing can write it. Removing it means a new schema-14 migration that rebuilds three tables, which carries real risk for no visible change. Revisit if the owner wants the schema itself clean.
- Comment-only rewording in `core/money.py:44`, `core/store.py:64-67, 200, 236`, `insights.py:85` so they don't point at a deleted file. Existing text only, no new comments.
- Consequence to know: a database from somewhere else that still holds `'csv'` rows would fail to load, because `Provider('csv')` raises. None exists here.

### 4. Dashboard text that tells users to import CSV
- `main.py:175-179` (no recurring charges yet): replace the `import_csv.py` hint with `python sync.py`.
- `main.py:226-234` `show_no_data`: drop the CSV option and keep `python sync.py`, mentioning `DATA_SOURCE=plaid` plus `scripts/get_plaid_token.py` for first-time Plaid setup.
- `main.py:212` renewal status "import updated history" → "sync for newer history". Column "Latest import" → "Latest data". It shows the latest transaction date per account (`insights.latest_import_dates`), which works the same for Plaid.
- These are deliberate text changes. If `tests/check_baseline.py` baselines contain them, regenerate only those and show the diff in the handoff.

### 5. Tests
**New shared seeding helper `tests/plaid_seed.py`.** It replaces "write a CSV, run `import_csv`", which is how most subscription tests load data today.
- `StaticPlaidSource(item_id, account_raw, txn_raws)` implements the adapter contract (`fetch_accounts`, `fetch_transactions`, `connection`). It builds Plaid-shaped dicts and translates them with the real `plaid_source.to_account` / `to_transaction`. The tests therefore exercise the Plaid conversion path, with no network and no credentials.
- `transaction_id` is minted with `adapters.fingerprint.ContentIdMinter` over (date, description, amount, account). Seeding the same rows twice gives the same ids, which keeps the "re-import adds nothing" tests meaningful.
- `seed(account, rows, description="NETFLIX.COM")` runs `sync.sync_source(conn, user_id, source)` against `DB_PATH`. Amounts are positive cents for charges (Plaid's sign convention).
- The merchant comes out the same as before: with `merchant_name` null, `plaid_source.merchant_of` uses `normalize_merchant(name)`, the same function the CSV path used.

Per file:
- Delete `tests/test_csv_source.py` and `tests/test_import_csv.py`. Move the `safe` tests from `test_import_csv.py` into a new `tests/test_text.py`.
- `test_price_increases.py`: replace `stmt()`/`load()` with `plaid_seed.seed`. Its `import_csv.main([...])` CLI steps (lines 253-266) become seed calls. `test_price_acknowledge`, `test_price_cutoff_and_legacy`, `test_price_order_and_moves` and `test_price_reconcile` import helpers from it, so they follow automatically; fix any direct CSV use in them.
- `test_renewals.py`, `test_subscriptions.py` (including the `cli("import_csv.py", ...)` at 287), `test_merchant_rekey.py`, `test_readable_render.py`, `test_recurring_accounts.py`: same swap to `plaid_seed`. Tests that asserted CSV-only facts (balance unknown, "Uncategorized") get updated to what Plaid produces, or dropped when they only tested CSV.
- `test_conformance.py`: remove `CsvSource` from `ALL_SOURCES` and remove the CSV-only tests. Its `Provider.CSV` uses (lines 697, 790) switch to `Provider.FAKE`.
- `test_render.py:155`, `test_users.py:395`: `Provider.CSV` → `Provider.FAKE` or `Provider.PLAID`; they only needed a second provider.
- `test_readme.py`: rewrite to follow the new README quickstart (below).
- Fix CSV-only comments: `test_money.py`, `check_baseline.py:76`, `tests/baseline/README.md`.

### 6. Docs
- `README.md`: new intro (a subscription tracker fed by Plaid; offline demo using the built-in fixture). Remove "CSV conventions". New offline quickstart that `test_readme.py` can run: `DATA_SOURCE=fake python sync.py` → `subscriptions.py list` → track Netflix (the fixture already has Netflix going from $15.49 to $17.99 in July) → warnings → acknowledge → `main.py`. A separate "Connect a bank (Plaid sandbox)" section covers `get_plaid_token.py` + `DATA_SOURCE=plaid`. That section is not run by tests, because CLAUDE.md keeps Plaid credentials out of tests.
- Delete `docs/CSV_IMPORT.md`. Update mentions in `docs/PRICE_INCREASES.md`, `docs/DASHBOARD_READABILITY.md`, `docs/USERS.md`.
- `docs/PLAN.md`: record the owner decision (Plaid-only, CSV removed completely, `'csv'` left only in schema CHECKs and migration history) and mark CSV-import tasks as retired. This is a material plan change that the owner has explicitly made.

## Verification
- `python -c "import main, subscriptions, data_source, sync"` works.
- `DATA_SOURCE=csv` now fails loudly in `data_source.get_source`, and the error lists only fake/plaid.
- Grep the repo (excluding `venv/` and `docs/archive/`) for `import_csv|csv_source|CsvSource|bank_export|CSV_PATH|Provider\.CSV`: no matches.
- Full `python -m pytest` passes. `python tests/check_baseline.py` passes, with any regenerated baseline limited to the deliberate text changes in step 4 and its diff shown.
- `test_migrations.py` still passes: older database versions still upgrade with the literal `'csv'` in `USER_SCOPED_PROVIDERS`.
- Manual run against a disposable DB: `DATA_SOURCE=fake python sync.py` then `python main.py` renders the dashboard.
- No git write commands; the owner commits.
