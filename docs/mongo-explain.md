# Execution plan of the report search, before and after the partial index

Run it again (it creates its own database, `maintenance_plan`, and never touches the demo data):

```bash
docker compose exec -T app python -m scripts.explain_mongo > docs/mongo-explain.txt
```

`mongo-explain.txt` is the real output, on 20,000 reports of which 350 have a measurement out of
tolerance. The query is the one of the Reports page with "Out of tolerance only" ticked, first page.

| | Without the index | With the index |
|---|---|---|
| Steps | `COLLSCAN`, then `SORT` | `IXSCAN`, `FETCH`, then `SORT` |
| Index keys read | 0 | 350 |
| Documents examined | 20,000 | 350 |
| Reports returned | 21 | 21 |
| Time given by MongoDB | 15 ms | 0 ms (less than 1 ms) |

## Explanation

`out_of_tolerance_by_date` is on `measurements.out_of_tolerance`, then `performed_at`. The first
field is nested: it is inside each measurement of the list.

It is a **partial** index: it contains only the reports with a measurement out of tolerance, the
only ones this search needs. So it stays small (24,576 bytes here), and saving a normal report
does not add anything to it.

## Limits

- `SORT` remains. The page sorts by `performed_at`, then by `_id` so that the pages stay stable
  when two dates are equal, and `_id` is not in the index. MongoDB therefore reads the 350 reports
  and sorts them in memory, instead of stopping after 21.
- The index is used only when "Out of tolerance only" is ticked. The other searches do not use it.
