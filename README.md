# Maintenance Intervention Management

This application follows the maintenance work of several sites, from the request to the end.

- A user creates an **intervention** for a piece of equipment. It is assigned, started, then closed with a report or cancelled with a reason.
- **Parts** are reserved for an intervention. They are consumed when it is closed, and released when it is cancelled. The stock can never become negative.
- Every change keeps its **author, date and reason**.
- An equipment catalog (JSON) and intervention requests (XML) can be **imported**. Importing the same file twice creates no duplicate.
- **Reports** are stored in MongoDB. Everything else is in PostgreSQL. If the application stops in the middle of a closure, the closure can be resumed without doing anything twice.

**Contents:** [Installation](#1-installation) · [Databases](#2-initialize-and-reset-the-databases) · [Scenarios](#3-the-five-scenarios) · [Tests](#4-run-the-tests) · [Architecture](#5-architecture) · [Closure](#6-closure-and-interruption) · [Locks](#7-lock-order) · [Queries and indexes](#8-queries-and-indexes) · [Imports](#9-imports) · [Rules](#10-business-rules) · [Known limits](#11-known-limits)

---

## 1. Installation

Choose one of the two ways. Both give the same result.

### On your computer

You need:

- [Git](https://git-scm.com/downloads);
- [Docker Desktop](https://www.docker.com/products/docker-desktop/), or Docker Engine with Docker Compose 2. Docker must be running;
- about 3 GB of free disk space, and port 8000 free.

Python, PostgreSQL and MongoDB are **not** needed: Docker brings them.

**Step 1.** Get the project. The repository is private: use a GitHub account that has access to it.

```bash
git clone https://github.com/Jockdar/maintenance-interventions.git
cd maintenance-interventions
```

Now go to [Start the application](#start-the-application).

### In GitHub Codespaces

Nothing is installed on your computer.

**Step 1.** On the GitHub page of the repository, click **Code**, then the **Codespaces** tab, then **Create codespace on main**. An editor opens in the browser. Type the next commands in its **Terminal**. The project is already there, and so is Docker.

### Start the application

Run every command of this README in the folder of the project.

**Step 2.** Create the settings file:

```bash
cp .env.example .env
```

**Step 3.** Open `.env` in an editor. Replace `change_me` with a password of your choice. Use only letters and digits. Leave the other lines as they are.

**Step 4.** Start everything. The first time, Docker downloads the images, which takes a few minutes.

```bash
docker compose up --build -d
```

**Step 5.** Open the application:

- on your computer: <http://localhost:8000>;
- in Codespaces: open the **Ports** tab, next to the terminal, and click the globe icon on the line of port **8000**.

You see the list of interventions. If the page does not open, wait ten seconds and try again.

**Step 6.** Check the databases: add `/health` to the address. Both must be "available".

**Step 7.** Load the demo data needed by the scenarios. Type `yes` when the script asks.

```bash
docker compose run --rm app python scripts/reset_demo.py
```

### Everyday commands

| To | Command |
|---|---|
| Stop, and keep the data | `docker compose stop` |
| Start again | `docker compose up -d` |
| Start after a change in the code | `docker compose up --build -d` |
| See the messages of the application | `docker compose logs app` |

### Settings

They are in `.env`. This file is never committed.

| Setting | Meaning |
|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD` | PostgreSQL account. Used only when the database is created: to change it later, do a [full reset](#start-again-from-empty-databases) |
| `POSTGRES_DB`, `MONGO_DB` | Demo databases, used by the application |
| `POSTGRES_TEST_DB`, `MONGO_TEST_DB` | Test databases. Their names must end with `_test` |
| `DEMO_MODE` | `true` allows the demo reset and the simulated interruption of scenario S5 |

After a change in `.env`, run `docker compose up -d`.

---

## 2. Initialize and reset the databases

### Initialization

It is automatic, at the first start:

| Database | What runs | When |
|---|---|---|
| PostgreSQL | `sql/001_schema.sql` (tables, constraints, indexes), then `sql/002_seed.sql` (sites, equipment, technicians, parts, stock, four closed interventions) | Once, when its volume is empty |
| MongoDB | `scripts/init_mongo.py`: the indexes, then the four sample reports of `samples/mongo/` | At each start of the application. Doing it again changes nothing |

### Reset the demo

One command puts both databases back to the starting data of the scenarios:

```bash
docker compose run --rm app python scripts/reset_demo.py
```

- It **erases all the data** of the demo databases, so it asks you to type `yes`.
- It refuses to run if `DEMO_MODE` is `false`.
- It loads `001_schema.sql`, `002_seed.sql`, `003_demo.sql` and the sample reports.
- If a database is not available, the script says so and PostgreSQL keeps its data.

### Start again from empty databases

This deletes the two databases completely, with the test databases:

```bash
docker compose down -v
docker compose up --build -d
```

---

## 3. The five scenarios

They show the hardest situations: a missing part, two users at the same time, a repeated action, a bad import and a sudden stop. They are named S1 to S5, here and in the scripts and tests.

### Before you start

1. `.env` must contain `DEMO_MODE=true`. It is already the value of `.env.example`. If you change it, run `docker compose up -d`.
2. The application must be started: `docker compose up -d`.
3. Reset the demo, and type `yes`:

   ```bash
   docker compose run --rm app python scripts/reset_demo.py
   ```

The script prints the address of each intervention. You can also find them by their title in the list. Do the scenarios in this order, and reset again to do them a second time.

| Starting stock at Fes plant | Physical | Reserved | Available |
|---|---|---|---|
| Bearing 6204 (`BRG-6204`) | 1 | 0 | 1 |
| V-belt A50 (`BELT-A50`) | 8 | 0 | 8 |
| Oil filter 10 micron (`FILTER-10`) | 12 | 2 | 10 |
| Mechanical seal 40 mm (`SEAL-40`) | 5 | 1 | 4 |

To see the stock: click **Stock** in the menu, then choose **Fes plant**.

### S1. One part is not available

**Start:** "Vibration on the main pump" is assigned. It needs 2 belts and 3 bearings, but only 1 bearing is available.

1. Click **Interventions**, then **Vibration on the main pump**.
2. In **Parts**, choose **V-belt A50** and type the quantity `2`.
3. Click **Add another part**. Choose **Bearing 6204** and type `3`.
4. Click **Reserve parts**.

**Expected:** `Reservation refused. Bearing 6204 (BRG-6204): 3 requested, 1 available. No parts were reserved.` On the **Stock** page, nothing changed. The belts were not reserved either: it is all or nothing.

**Test:** `tests/test_scenarios.py::test_s1_one_part_unavailable`

### S2. Two sessions want the last part

**Start:** "Conveyor roller blocked" and "Compressor overheating" are assigned, at the same site. Each needs 1 bearing, and only 1 is left.

1. Open **Conveyor roller blocked** in a first browser window.
2. Open **Compressor overheating** in a second window.
3. In both windows, choose **Bearing 6204** and type `1`. Do not click yet.
4. Click **Reserve parts** in the first window, then at once in the second one.

**Expected:** one window says `Parts reserved.` The other says `Bearing 6204 (BRG-6204): 1 requested, 0 available. No parts were reserved.` On the **Stock** page, the bearing has 1 physical, 1 reserved, 0 available.

A person cannot click at exactly the same time. This command does it with two real database sessions, and shows them waiting for the lock. It uses the test database, so the demo data does not change:

```bash
docker compose exec app python scripts/demo_concurrency.py --pause
```

Press Enter to go to the next step. The last step says `The last bearing was reserved once, and never twice.`

**Tests:** `tests/test_scenarios.py::test_s2_last_part_two_sessions` and `tests/test_stock.py::test_last_part_both_sessions_really_wait`

### S3. The same intervention is cancelled twice

**Start:** "Compressor filter change" is assigned and holds 2 oil filters.

1. Open **Compressor filter change** in two browser tabs.
2. In the first tab, in **Cancel this intervention**, type the reason `Not needed`. Click **Cancel intervention**.
3. Go to the second tab. Do not reload it. Type a reason, then click **Cancel intervention**.

**Expected:** the first tab says `Intervention cancelled.` The second says `Already cancelled. Nothing was changed`. The history has only one "Cancelled" line. On the **Stock** page, the filter has 12 physical, 0 reserved, 12 available: the 2 filters were released once. Click **Movements** on its line to see one "Release".

**Tests:** `tests/test_scenarios.py::test_s3_double_cancellation` and `tests/test_stock.py::test_double_cancellation_simultaneous`

### S4. Imports and replay

**Start:** nothing was imported yet. The files are in the folder `samples/imports/` of the project. In Codespaces, first download the two files: right-click a file in the editor, then **Download**.

1. Click **Imports**. Choose `equipment_valid.json`, then click **Import file**.
   **Expected:** 2 inserted, 1 skipped.
2. Go back to **Imports** and import the same file again.
   **Expected:** 0 inserted, 3 skipped.
3. Import `requests_unknown_equipment.xml`.
   **Expected:** 2 inserted, 1 rejected with the reason `Unknown equipment PUMP-99 at site CAS.` One bad request does not stop the others.
4. Click **Interventions**, then **Abnormal noise**. Choose a technician, then click **Assign technician**.
5. Import `requests_unknown_equipment.xml` again.
   **Expected:** 0 inserted, 2 skipped, 1 rejected.
6. Click **Interventions**.
   **Expected:** "Abnormal noise" is there only once, and it is still "Assigned". The replay did not change it. ("Abnormal noise on conveyor" is another intervention, of the demo data.)

**Test:** `tests/test_scenarios.py::test_s4_imports`

### S5. The application stops during a closure

**Start:** "Oil leak at the pump seal" is in progress and holds 1 seal. `DEMO_MODE` must be `true`.

1. Look at the state before. This script only reads:

   ```bash
   docker compose exec app python scripts/show_closure.py 40000000-0000-4000-8000-000000000005
   ```

   **Expected:** `Status: in_progress`, `Closure operation: none`, 0 report. The seal has 5 physical, 1 reserved.
2. Open **Oil leak at the pump seal**, then click **Close with a report**.
3. Choose **Repair**. Choose a date, then type a summary, one symptom, a diagnosis, and one action with its duration in minutes.
4. Tick **Simulate interruption after saving the report**, then click **Close intervention**.
   **Expected:** the browser shows an error page, because the application really stopped. Check it:

   ```bash
   docker compose ps -a app
   ```

   The status is `Exited (1)`.
5. Start the application again. Wait a few seconds, then look at the state:

   ```bash
   docker compose start app
   docker compose exec app python scripts/show_closure.py 40000000-0000-4000-8000-000000000005
   ```

   **Expected:** `Status: in_progress`, `Closure operation: pending`, 1 report, 0 consumption movement. The seal is still 5 physical, 1 reserved.
6. The browser is still on the error page. Open the address of the application again, as in step 5 of the installation. Open **Oil leak at the pump seal** in **two** tabs. Both show "Closure pending".
7. In the first tab, click **Resume closure**.
   **Expected:** `Closure resumed and completed.`
8. In the second tab, without reloading it, click **Resume closure**.
   **Expected:** `Already closed`. Nothing is done twice.
9. Run `show_closure.py` once more, with the command of step 1.
   **Expected:** `Status: closed`, `Closure operation: completed`, 1 report, 1 consumption movement, 1 closure event. The seal has 4 physical, 0 reserved.

**Tests:** `tests/test_scenarios.py::test_s5_interruption` and `tests/test_recovery.py`

---

## 4. Run the tests

```bash
docker compose run --rm --build app pytest
```

They take a few minutes. They use real PostgreSQL and MongoDB databases, separate from the demo (`maintenance_test`), so the demo data does not change. The tests call the services directly to check the rules, and the pages to check the screens.

To run one file: `docker compose run --rm app pytest tests/test_scenarios.py`

---

## 5. Architecture

```mermaid
flowchart TD
    B["Web pages<br>Jinja2, HTMX, Bootstrap"] --> R
    F["Import files<br>JSON, XML"] --> R
    R["Input layer: app/routes, app/schemas<br>reads the forms and files, checks their format"] --> S
    S["Services: app/services<br>business rules and transactions"] --> Q["SQL repositories<br>app/repositories/sql_*.py"]
    S --> M["Report repository<br>app/repositories/reports.py"]
    Q --> P[("PostgreSQL")]
    M --> D[("MongoDB")]
```

- A **route** never contains a business rule. It calls a service and displays the answer.
- A **service** opens and commits the PostgreSQL transaction. A refused operation raises a `BusinessError`: the transaction is cancelled, and the page shows the message.
- A **repository** contains only SQL or MongoDB commands. It never commits.

| Folder | Content |
|---|---|
| `app/` | The application |
| `sql/` | Schema, demo data, queries, execution plan |
| `contracts/` | JSON Schema and XSD of the imports |
| `samples/` | Import files and sample MongoDB reports |
| `scripts/` | MongoDB initialization, demo reset, demos, execution plans |
| `docs/` | [State transitions](docs/state-transitions.md), [MongoDB plan](docs/mongo-explain.md) |
| `tests/` | Automated tests |

### Relational schema

The main columns only. Everything is in [`sql/001_schema.sql`](sql/001_schema.sql).

```mermaid
erDiagram
    site ||--o{ equipment : has
    site ||--o{ stock : stores
    part ||--o{ stock : "is stored as"
    equipment ||--o{ intervention : needs
    technician |o--o{ intervention : "is assigned to"
    intervention ||--|{ status_event : "has history"
    intervention ||--o{ reservation : holds
    reservation ||--|{ reservation_line : contains
    stock ||--o{ reservation_line : "is reserved by"
    stock ||--o{ stock_movement : "changes with"
    reservation |o--o{ stock_movement : causes
    intervention ||--o| closure_operation : "is closed by"
    app_user ||--o{ status_event : writes
    app_user ||--o{ reservation : makes
    app_user ||--o{ stock_movement : records
    app_user ||--o{ closure_operation : starts
    app_user ||--o{ import_run : launches
    import_run ||--o{ import_line : contains

    site {
        bigint id PK
        text code UK
        text name
    }
    equipment {
        bigint id PK
        bigint site_id FK "unique with code"
        text code
        text name
        text category
    }
    technician {
        bigint id PK
        text employee_code UK
        text full_name
        boolean is_active
    }
    part {
        bigint id PK
        text reference UK
        text name
    }
    stock {
        bigint site_id PK, FK
        bigint part_id PK, FK
        integer physical_qty
        integer reserved_qty "never more than physical"
    }
    intervention {
        uuid id PK
        uuid creation_key UK
        text external_ref UK "XML imports"
        bigint equipment_id FK
        bigint technician_id FK
        text title
        text priority
        text status
        timestamptz created_at
    }
    status_event {
        bigint id PK
        uuid intervention_id FK
        text from_status
        text to_status
        bigint author_id FK
        text reason
        timestamptz created_at
    }
    reservation {
        uuid id PK
        uuid intervention_id FK
        text status "active, consumed, released"
        bigint author_id FK
    }
    reservation_line {
        uuid reservation_id PK, FK
        bigint site_id FK
        bigint part_id PK, FK
        integer quantity
    }
    stock_movement {
        bigint id PK
        uuid operation_key "applied only once"
        bigint site_id FK
        bigint part_id FK
        text kind
        integer physical_delta
        integer reserved_delta
        uuid reservation_id FK
        bigint author_id FK
    }
    closure_operation {
        uuid id PK "also the _id of the report"
        uuid intervention_id FK, UK
        text status "pending, completed"
        jsonb report_payload "copy, while pending"
        bigint author_id FK
    }
    app_user {
        bigint id PK
        text username UK
        text full_name
    }
    import_run {
        bigint id PK
        text kind
        text filename
        boolean accepted
        bigint author_id FK
    }
    import_line {
        bigint import_run_id PK, FK
        integer position PK
        text record_key
        text outcome
        text reason
    }
```

### Why PostgreSQL and MongoDB

**PostgreSQL** holds the sites, parts, stock, interventions and history. These data are linked to each other. They need foreign keys, constraints, joins, transactions and row locks. The stock must be right even when two users act at the same time.

**MongoDB** holds the reports. An inspection has a checklist and measurements. A repair has symptoms, a diagnosis and actions. Each report is one document, saved once, read as a whole, and searched inside its lists.

**The cost of using both:**

- No transaction can cover the two databases. The closure needs three steps and a way to resume: see [Closure and interruption](#6-closure-and-interruption).
- There are two systems to install, start, reset and back up.
- PostgreSQL cannot check that a report exists. The link is the ID of the closure operation, used as the `_id` of the report.
- The Reports page reads MongoDB first, then PostgreSQL for the state of the closures and the names.

---

## 6. Closure and interruption

### Order of writes

| Step | Database | What happens |
|---|---|---|
| 0 | none | The report is checked. If it is not valid, nothing is written |
| 1 | PostgreSQL | One transaction records the closure operation as `pending`, with a copy of the report |
| 2 | MongoDB | The report is saved. Its `_id` is the ID of the operation, so saving it again never creates a second one |
| 3 | PostgreSQL | One transaction consumes the parts, closes the intervention, adds the event to the history, erases the copy and marks the operation `completed` |

The stock and the status change only at step 3. So a problem before step 3 leaves them as they were.

### If the application stops

| It stops | State found | "Resume closure" does |
|---|---|---|
| Before the end of step 1 | No operation | Nothing to resume: the user sends the form again |
| Between 1 and 2 | Pending, no report | Saves the report from the copy, then step 3 |
| Between 2 and 3 | Pending, report present | The report is already there and does not change, then step 3 |
| After step 3 | Completed | Nothing: "Already closed" |

If MongoDB is not available at step 2, the closure also stays pending, and the page says so.

### How a pending operation is recognized

- **In PostgreSQL:** the row of `closure_operation` has `status = 'pending'`, and `report_payload` still holds the copy of the report.
- **On the pages:** a yellow "Closure pending" badge in the lists of interventions and reports, and a "Resume closure" button on the page of the intervention.

"Closure pending" is not a status. The intervention stays `in_progress`. It cannot be cancelled, and no part can be reserved, until the closure is resumed.

Two users can click "Resume closure" at the same time. The second one waits for the lock, then finds the operation `completed`.

---

## 7. Lock order

Every operation locks the rows in the same order:

1. the intervention;
2. its closure operation, if there is one;
3. the stock rows, sorted by site then by part.

With the same order everywhere, two operations never wait for each other in a circle, so there is no deadlock. An import takes one more lock first, so that imports run one at a time.

**Result of the two-session test** (`scripts/demo_concurrency.py`):

```text
3. PostgreSQL shows two different sessions waiting for the lock
   session pid 39220: active, waiting for Lock (transactionid)
   session pid 39221: active, waiting for Lock (tuple)
4. The observer lets go: one session gets the row, the other waits for its commit
   Session A: SUCCESS, the bearing is reserved
   Session B: REFUSED, Reservation refused. Bearing 6204 (BRG-6204): 1 requested, 0 available. No parts were reserved.
```

The constraint `stock_available_not_negative` is the last safety net. The lock is still needed: it lets the service read the right quantity and give a clear message.

---

## 8. Queries and indexes

Q1 to Q7 are the seven main queries. Each one is a file in `sql/queries/`, and the file name begins with its number. The application reads these files, and all the values are parameters.

| Query | File | What it gives | Technique | Page |
|---|---|---|---|---|
| Q1 | `q1_interventions.sql` | Interventions with several filters | Filters, joins, pages | Interventions |
| Q2 | `q2_intervention.sql` | One intervention with its equipment, site, technician and closure | Joins | Intervention |
| Q3 | `q3_site_stock.sql` | Stock of a site, with the number of interventions holding each part | Join, `GROUP BY` | Stock |
| Q4 | `q4_top_equipment.sql` | Equipment with the most interventions in a period | CTE, join, aggregation | Reference data, Equipment |
| Q5 | `q5_history.sql` | Time spent in each status | Window function `LEAD` | Intervention, History |
| Q6 | `q6_part_movements.sql` | Stock after each movement of a part | Window function `SUM ... OVER` | Stock, Movements |
| Q7 | `q7_status_counts.sql` | Number of interventions in each status | Join, `GROUP BY` | Interventions, tabs |

### PostgreSQL index

`intervention_status_created_idx` on `intervention (status, created_at DESC, id DESC)` serves Q1, filtered on one status, newest first. Measured on 50,000 interventions, of which 272 are open:

| | Without the index | With the index |
|---|---|---|
| Access to `intervention` | Whole table read | Only the 21 rows needed, already sorted |
| Pages read in `intervention` | 1,785 | 7 |
| Time, 5 runs | 17.8 to 32.7 ms | 3.7 to 7.8 ms |

It costs 2.4 MB, and a little work at each creation and change of status. Details and full plans: [`sql/explain/`](sql/explain/README.md).

### MongoDB index

`out_of_tolerance_by_date` on `measurements.out_of_tolerance` and `performed_at` serves the report search with "Out of tolerance only". It is a partial index: it holds only the reports with a bad measurement. Measured on 20,000 reports, of which 350 are out of tolerance:

| | Without the index | With the index |
|---|---|---|
| Access | `COLLSCAN` | `IXSCAN` |
| Documents examined | 20,000 | 350 |
| Time | 15 ms | less than 1 ms |

Details and full plans: [`docs/mongo-explain.md`](docs/mongo-explain.md).

Two other indexes: `one_report_per_intervention` (unique) refuses a second report, and `report_text` is used by the word search.

---

## 9. Imports

| | Equipment catalog | Intervention requests |
|---|---|---|
| Format | JSON | XML |
| Contract | [`contracts/equipment.schema.json`](contracts/equipment.schema.json) | [`contracts/requests.xsd`](contracts/requests.xsd) |
| A record is recognized by | Its site code and equipment code | Its external reference |
| New record | Inserted | Inserted, with the status "open" |
| Same record, same content | Skipped | Skipped |
| Same record, other content | Updated | Skipped, and the differences are not applied |
| Unknown site | Rejected | Rejected |
| Unknown equipment | Inserted: it is a new one | Rejected |

- **The file is checked first.** If it does not respect its contract, it is refused as a whole, and the page shows where the errors are.
- **Then each record is processed alone.** One rejected record does not stop the others.
- **The same key twice in a file:** the first one is processed, the next ones are rejected.
- **Replay:** importing the same file again creates no duplicate. A request that was already imported is never modified, so its status and history are safe.
- Each import is saved, with the result and the reason of every record. The maximum size is 5 MB.

`samples/imports/` contains valid and invalid files to try.

---

## 10. Business rules

**Life of an intervention**

- The normal path is open, assigned, in progress, closed. No step can be skipped.
- It can be cancelled from open, assigned or in progress. Closed and cancelled are final.
- Closing needs a valid report. Cancelling needs a reason typed by the user. Assigning needs an active technician.

All the transitions are in [`docs/state-transitions.md`](docs/state-transitions.md).

**Stock**

- Available = physical - reserved. It is never negative.
- Parts can be reserved only when the intervention is assigned or in progress, and only from the site of its equipment.
- A reservation of several parts succeeds completely or changes nothing. The same part on two lines is added up first.
- An adjustment cannot bring the physical stock below the reserved quantity.

**Reliability**

- A refused operation changes nothing.
- While a closure is pending, cancelling, reserving and sending another report are refused.
- Doing a completed operation again has no effect, and the page says it, for example "Already cancelled". This is how a repeat is recognized:

| Operation | Recognized by |
|---|---|
| Create, reserve, receive, adjust | A unique ID put in the form when it is displayed. A double click sends the same ID twice |
| Assign, start, cancel | The current status of the intervention |
| Close | Its closure operation. If it is completed, the page says "Already closed". If it is pending, the page offers "Resume closure" |
| Create reference data | Its code, which is unique |
| Import | The site code and equipment code, or the external reference |

---

## 11. Known limits

- **No login.** The author is chosen in "Current user", at the top of the page.
- **No partial consumption.** Closing consumes all the parts reserved for the intervention.
- **No reassignment.** The technician cannot be changed after the assignment.
- Reference data cannot be deleted. A technician can be made inactive.
- A closed or cancelled intervention cannot be opened again.
- The report search finds whole words, not parts of words. It follows the English word endings, so `change` does not find the French word `changé`.
- After a stop of the application, nobody resumes the closure automatically: a user must click "Resume closure".
