# Dreaming settings for a scheduled host

Use `resolve_deep_dreaming_policy()` when your host imports an OpenClaw configuration. In this example the selected plugin disables the managed promotion job even though `memory-core` enables it.

```python
from memory_remains.consolidation import resolve_deep_dreaming_policy

config = {
    "plugins": {
        "slots": {"memory": "team-memory"},
        "entries": {
            "team-memory": {"config": {"dreaming": {"enabled": False}}},
            "memory-core": {"config": {"dreaming": {"enabled": True}}},
        },
    }
}
assert not resolve_deep_dreaming_policy(config).enabled
```

The host trims the slot name and looks up the exact plugin ID. Missing, blank and case-insensitive `none` slots select `memory-core`. If the selected plugin omits `config.dreaming`, the host checks `memory-core` for that setting.

A plugin that defines `dreaming` supplies the whole block, including the frequency, time zone and Deep thresholds. Omitted fields use defaults. The default schedule is `0 3 * * *` and the time zone falls back to `agents.defaults.userTimezone` when available. An empty block or JSON `null` also uses defaults, which enable Deep promotion. To opt out, set `dreaming.enabled` or `dreaming.phases.deep.enabled` to `false`.

You can also pass the plugin config directly, for example `{"dreaming": {"enabled": False}}`. A mapping with a `plugins` key is a full host config.

In [the scheduling module](../memory_remains/consolidation/dreaming_automation.py), `reconcile_dreaming_jobs()` removes managed jobs on opt-out even when the scheduler is paused. Historical jobs require `repair_dreaming_jobs()`. Use `preview=True` to inspect planned repairs. Applying a repair saves and verifies a backup before changing the JSON store. Jobs with ambiguous ownership stay in place for manual review.

Pausing a single job keeps the managed declaration in place. While the plugin stays enabled, reconciliation can update that job's description and schedule without resuming it. A schedule change clears any pending occurrence for the paused job. Disabling Dreaming in the selected plugin removes the job even if an operator paused it earlier.

The SDK's [automatic Dreaming](usage.md) worker has its own `dreaming=True` option. Importing a host config leaves that option unchanged.
