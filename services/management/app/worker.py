"""Background worker: removes expired approvals every 30 seconds. Run: python -m app.worker"""
import time

from . import (
    ad_watch,
    afterhours,
    alerts,
    attendance,
    audit,
    baseline,
    burst,
    create_app,
    digest,
    management,
    report,
    snoop,
    veeam,
    verify,
)
from .services import expire_grants, save_setting

app = create_app()
while True:
    try:
        with app.app_context():
            if app.config["ENABLE_DIRECTORY_WRITES"]:
                expire_grants()
            if app.config["SERVICE_ROLE"] in ("all", "console"):
                # Offline alerts ride this loop: the same 90-second silence the console shows.
                try:
                    alerts.check_once()
                except Exception as exc:  # a mail problem must not stop the worker heartbeat
                    print("alert check error:", exc, flush=True)
                try:
                    burst.check_once()
                except Exception as exc:  # a slow query must not stop the worker heartbeat
                    print("burst check error:", exc, flush=True)
                try:
                    afterhours.check_once()
                except Exception as exc:  # a slow query must not stop the worker heartbeat
                    print("after-hours check error:", exc, flush=True)
                try:
                    baseline.check_once()
                except Exception as exc:  # a slow query must not stop the worker heartbeat
                    print("baseline check error:", exc, flush=True)
                try:
                    management.check_once()
                except Exception as exc:  # a mail problem must not stop the worker heartbeat
                    print("management summary error:", exc, flush=True)
                try:
                    veeam.poll_once()
                    veeam.check_once()
                except Exception as exc:  # an unreachable Veeam server must not stop the heartbeat
                    print("veeam poll error:", exc, flush=True)
                try:
                    verify.check_once()
                except Exception as exc:  # a missing copy must not stop the worker heartbeat
                    print("restore verification error:", exc, flush=True)
                try:
                    attendance.import_once()
                except Exception as exc:  # an unreachable export folder must not stop the heartbeat
                    print("attendance import error:", exc, flush=True)
                try:
                    snoop.check_once()
                except Exception as exc:  # a slow query must not stop the worker heartbeat
                    print("cross-folder check error:", exc, flush=True)
                try:
                    ad_watch.check_once()
                except Exception as exc:  # a directory problem must not stop the worker heartbeat
                    print("directory connection check error:", exc, flush=True)
                try:
                    digest.check_once()
                except Exception as exc:  # a mail problem must not stop the worker heartbeat
                    print("morning digest error:", exc, flush=True)
                try:
                    report.check_once()
                except Exception as exc:  # a mail problem must not stop the worker heartbeat
                    print("weekly report error:", exc, flush=True)
            save_setting("_worker_heartbeat", audit.now())
    except Exception as exc:  # never die: log and try again
        print("worker error:", exc, flush=True)
    time.sleep(30)
