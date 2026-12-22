# State transitions of an intervention

```mermaid
stateDiagram-v2
    [*] --> open: create
    open --> assigned: assign
    assigned --> in_progress: start
    in_progress --> closed: close
    open --> cancelled: cancel
    assigned --> cancelled: cancel
    in_progress --> cancelled: cancel
    closed --> [*]
    cancelled --> [*]
```

| From | To | Action | Condition | Effect on parts |
|---|---|---|---|---|
| (none) | `open` | Create | The equipment exists | None |
| `open` | `assigned` | Assign | The technician is active | None |
| `assigned` | `in_progress` | Start | None | None |
| `in_progress` | `closed` | Close | The report is valid and saved in MongoDB | Active reservations are consumed |
| `open` | `cancelled` | Cancel | The user typed a reason | None: nothing can be reserved in `open` |
| `assigned` | `cancelled` | Cancel | The user typed a reason | Active reservations are released |
| `in_progress` | `cancelled` | Cancel | The user typed a reason and no closure is pending | Active reservations are released |

**Any other transition is refused.** `closed` and `cancelled` are final, and no step can be skipped.

**Every transition** writes one row in `status_event` with its author, date and reason, in the same transaction as the status change. For every change except cancelling, a default reason is proposed and can be edited.

**Repeating a completed action** changes nothing and is answered with "already done".

**"Closure pending" is not a status.** While a closure is pending, the intervention stays `in_progress` and the only possible action is "Resume closure".

## Where the rules are enforced

1. The services check every rule and give a clear message.
2. PostgreSQL is the safety net: `allowed_transition` refuses a transition missing from the table above, `one_event_per_status` refuses the same event twice, and `one_final_event_per_intervention` refuses an intervention both closed and cancelled.
