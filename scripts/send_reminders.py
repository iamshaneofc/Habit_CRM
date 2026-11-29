"""
Sends all due habit reminder emails. Run it every 5-15 minutes from any scheduler:

    python scripts/send_reminders.py

(cron, Render cron job, GitHub Actions - see .github/workflows/reminders.yml - or any uptime
service calling POST /api/internal/send-reminders with the X-Cron-Secret header.)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database  # noqa: E402
import reminders  # noqa: E402
from observability import setup_logging  # noqa: E402

if __name__ == "__main__":
    setup_logging()
    database.check_and_stabilize_db()
    print(json.dumps(reminders.send_due_reminders()))
