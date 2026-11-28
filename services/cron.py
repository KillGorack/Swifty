# services/cron.py
# Shared cron-style scheduling helper (not a service itself).

from datetime import datetime
from croniter import croniter


class CronJob:
    """Runs func(*args) whenever the cron expression comes due.

    If a run takes longer than the gap between slots, the missed
    slots are skipped and the next run is the next slot after it ends.
    """

    def __init__(self, expr, func, *args):
        if not croniter.is_valid(expr):
            raise ValueError(f"Invalid cron expression: {expr!r}")
        self.expr = expr
        self.func = func
        self.args = args
        self.next_run = self._next()

    def _next(self):
        return croniter(self.expr, datetime.now()).get_next(datetime)

    def run_if_due(self):
        if datetime.now() < self.next_run:
            return False
        try:
            self.func(*self.args)
        finally:
            self.next_run = self._next()
        return True


def run_pending(jobs):
    for job in jobs:
        job.run_if_due()
