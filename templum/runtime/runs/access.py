from templum.runtime.entities.access import Principal
from templum.runtime.entities.author import Author
from templum.runtime.runs.run import Run


class RunAccessPolicy:
    """Who may see and control runs through ``/runs``.

    Every check gets the run and its ``origin``: the author of the write that
    started the tree of runs it belongs to, a user or a trigger, never a run.
    By default a caller reaches only the runs that trace back to a write of
    their own: reads them, cancels and retries them; queue metrics are refused
    to everyone. A product subclasses it to let more through (an engineer who
    retries anyone's runs) and passes it to ``TemplumAPI(run_access=...)``.

    A run the caller may not read is answered as missing, and a list holds only
    the runs the caller may read; cancelling or retrying a readable run the
    policy refuses is ``AccessDenied``.
    """

    def can_read(self, principal: Principal, run: Run, origin: Author) -> bool:
        return origin.user_id == principal.user_id

    def can_cancel(self, principal: Principal, run: Run, origin: Author) -> bool:
        return self.can_read(principal, run, origin)

    def can_retry(self, principal: Principal, run: Run, origin: Author) -> bool:
        return self.can_read(principal, run, origin)

    def can_read_metrics(self, principal: Principal) -> bool:
        return False
