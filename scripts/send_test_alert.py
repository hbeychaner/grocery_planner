"""Send a test email with the alert settings from .env.

    .venv/bin/python -m scripts.send_test_alert
"""

from app.services.alerts import send_email

if __name__ == "__main__":
    send_email("Grocery Planner: test alert", "Alerts work. You will only hear from this address when a job fails or recovers.")
    print("Sent.")
