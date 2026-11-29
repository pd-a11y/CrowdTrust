"""Leases (4.2.2): the registration of a running scheduled job in the store, so that one run per
job goes at a time; an expired lease is taken over. A check is registered on its post instead
(check.py)."""

import uuid
from datetime import timedelta

from ..adapters.store import Transaction
from ..times import stamp
from .base import UseCase


class Leases(UseCase):
    def claim(self, key: str, lease_s: float) -> tuple[str, str | None]:
        """Registers a run under `key` in a transaction of its own; see `lease`."""
        return self.store.transaction(lambda tx: self.lease(tx, key, lease_s))

    def lease(self, tx: Transaction, key: str, lease_s: float) -> tuple[str, str | None]:
        """Registers a run under `key` in the store, unless one is running within its lease: then
        (its id, its id).

        An expired lease is taken over (the instance that held it was recycled, 4.2.3). The
        registration lands in the caller's transaction, so a second caller always finds what the
        first wrote.
        """
        now = self.now()
        running = tx.get_registration(key)
        if running is not None and running["expires_at"] > stamp(now):
            return running["run_id"], running["run_id"]
        if running is not None:
            self.metrics.event("lease_taken_over", kind=key.split(":")[0])
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        tx.put_registration(
            key,
            {"key": key, "run_id": run_id, "expires_at": stamp(now + timedelta(seconds=lease_s))},
        )
        return run_id, None

    def release(self, key: str, run_id: str) -> None:
        def txn(tx: Transaction):
            running = tx.get_registration(key)
            if running is not None and running["run_id"] == run_id:
                tx.delete_registration(key)

        self.store.transaction(txn)
