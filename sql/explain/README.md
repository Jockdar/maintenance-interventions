# Execution plan of Q1, before and after the index

Run it again (it creates its own database, `maintenance_plan`, and never touches the demo data):

```bash
docker compose exec -T app python -m scripts.explain_postgres > sql/explain/q1_plans.txt
```

- `generate.sql`: 50,000 interventions, 95.9 % closed and only 272 open.
- `q1_plans.txt`: the real output, with both plans.
- The query is Q1 as the Interventions page sends it: tab "Open", first page, newest first.

| | Without the index | With the index |
|---|---|---|
| How the open interventions are found | `Parallel Seq Scan`: the whole table | `Index Scan`: only the 21 rows needed |
| Pages of 8 kB read in `intervention` | 1,785 | 7, index included |
| Sort step | yes | none |
| Pages read by the whole query | 2,628 | 784 |
| Execution time, 5 runs | 17.8 to 32.7 ms | 3.7 to 7.8 ms |

## Explanation

`intervention_status_created_idx` is on `(status, created_at DESC, id DESC)`.

1. `status` comes first, so PostgreSQL goes directly to the open interventions.
2. Among them, the index is already in the order of the page (`created_at DESC, id DESC`),
   so there is nothing to sort. PostgreSQL reads 21 rows and stops.

## Limits

- The gain is a few milliseconds here, because the whole table is in memory.
- What remains is mostly not about this index: 738 of the 784 pages, and about 6 ms of the last
  run, come from `Seq Scan on closure_operation`, which looks for the pending closures.
- The index has a cost: 2.4 MB for a table of 14 MB, and PostgreSQL must update it at each
  creation and at each change of status.
