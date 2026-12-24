"""gunicorn's hooks (its options are in the `Procfile`; it reads this file by its name)."""


def worker_exit(server, worker):
    """The chat turns still writing what comes after their reply are waited for."""
    from app.utils.stopping import finish_turns
    left = finish_turns()
    if left:
        worker.log.warning("[stopping] %d chat turn(s) cut before they finished", left)
