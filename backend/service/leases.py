"""Leases (4.2.2, C.7): a scheduled job's registration in the store, so that one run per job goes
at a time; an expired lease is taken over. A check is registered on its post instead (check.py).

The registration outlives its runs: it has no expiry, and for the chain jobs it keeps the
transaction in flight between runs (table 4.3). Claiming and releasing change only the lease."""

import uuid
from datetime import timedelta

from ..adapters.store import JobRegistration, Transaction
from ..adapters.store import holds as holds_lease
from ..times import stamp
from .base import UseCase


class Leases(UseCase):
    def claim(self, job: str, lease_s: float) -> tuple[str, str | None]:
        """Registers a run of `job` in a transaction of its own, unless one is running within its
        lease: then (its id, its id); otherwise (the new run's id, None).

        An expired lease is taken over (the instance that held it was recycled, 4.2.3). Whatever
        the registration holds besides the lease, the transaction in flight, is kept.
        """

        def txn(tx: Transaction) -> tuple[str, str | None]:
            now = stamp(self.now())
            registration = tx.get_job(job) or JobRegistration(job)
            if registration.run_id is not None and (registration.lease_until or "") > now:
                return registration.run_id, registration.run_id
            if registration.run_id is not None:
                self.metrics.event("lease_taken_over", kind="job")
            registration.run_id = f"run_{uuid.uuid4().hex[:12]}"
            registration.lease_until = stamp(self.now() + timedelta(seconds=lease_s))
            tx.put_job(registration)
            return registration.run_id, None

        return self.store.transaction(txn)

    def release(self, job: str, run_id: str) -> None:
        """Ends the run's lease, if it still holds it; the transaction in flight stays."""

        def txn(tx: Transaction) -> None:
            registration = tx.get_job(job)
            if registration is not None and registration.run_id == run_id:
                registration.run_id = registration.lease_until = None
                tx.put_job(registration)

        self.store.transaction(txn)

    def holds(self, tx: Transaction, job: str, run_id: str) -> JobRegistration:
        """The job's registration, read in the caller's transaction, while this run still holds
        the lease; otherwise LeaseLost (C.7: checked before each step)."""
        return holds_lease(tx, job, run_id, stamp(self.now()))
