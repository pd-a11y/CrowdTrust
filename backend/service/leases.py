"""Leases (4.2.2): the registration of a running check or job in the store, so that one check runs
per post and one run per job; an expired lease is taken over."""

import uuid
from collections.abc import Callable
from datetime import timedelta

from ..adapters.store import Transaction
from ..times import stamp
from .base import UseCase
from .errors import ServiceError

# A finished or failed check stays readable for this long (table 4.4), then the TTL policy removes
# it.
CHECK_KEEP_DAYS = 7


class Leases(UseCase):
    def claim(
        self,
        key: str,
        lease_s: float,
        on_new: Callable[[Transaction, str], None] | None = None,
    ) -> tuple[str, str | None]:
        """Registers a run under `key` in a transaction of its own; see `lease`."""
        return self.store.transaction(lambda tx: self.lease(tx, key, lease_s, on_new))

    def lease(
        self,
        tx: Transaction,
        key: str,
        lease_s: float,
        on_new: Callable[[Transaction, str], None] | None = None,
    ) -> tuple[str, str | None]:
        """Registers a run under `key` in the store, unless one is running within its lease: then
        (its id, its id).

        An expired lease is taken over (the instance that held it was recycled, 4.2.3). The
        registration, the check it marks as interrupted and what `on_new` writes land in the
        caller's transaction, so a second caller always finds what the first wrote.
        """
        now = self.now()
        running = tx.get_registration(key)
        if running is not None and running["expires_at"] > stamp(now):
            return running["run_id"], running["run_id"]
        if running is not None:
            self.metrics.event("lease_taken_over", kind=key.split(":")[0])
            if key.startswith("check:"):
                tx.put_check(
                    {
                        "check_id": running["run_id"],
                        "post_id": key.removeprefix("check:"),
                        "status": "failed",
                        "error": ServiceError(
                            "service_unavailable", "The check was interrupted."
                        ).body(),
                        "expires_at": stamp(now + timedelta(days=CHECK_KEEP_DAYS)),
                    }
                )
        run_id = f"{'chk' if key.startswith('check:') else 'run'}_{uuid.uuid4().hex[:12]}"
        tx.put_registration(
            key,
            {"key": key, "run_id": run_id, "expires_at": stamp(now + timedelta(seconds=lease_s))},
        )
        if on_new:
            on_new(tx, run_id)
        return run_id, None

    def release(self, key: str, run_id: str) -> None:
        def txn(tx: Transaction):
            running = tx.get_registration(key)
            if running is not None and running["run_id"] == run_id:
                tx.delete_registration(key)

        self.store.transaction(txn)
