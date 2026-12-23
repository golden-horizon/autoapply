"""Private local application ledger and optional Windows/Gmail alerts."""
from __future__ import annotations
import re
import sqlite3
import smtplib
import ssl
import sys
import warnings
from contextlib import contextmanager
from datetime import datetime, timezone
from email.message import EmailMessage
from getpass import getpass, GetPassWarning
from pathlib import Path

SERVICE = "CareerPilot AU alerts"
GMAIL = re.compile(r"[A-Za-z0-9._+%-]+@(?:gmail\.com|googlemail\.com)\Z", re.I)
STATES = {"new", "incomplete", "submitted", "skipped", "failed"}

@contextmanager
def db(config_path):
    p = Path(config_path).expanduser().resolve()
    conn = sqlite3.connect(p.with_name(p.stem + "-tracker.sqlite3"), timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS applications (
                key TEXT PRIMARY KEY, company TEXT NOT NULL, title TEXT NOT NULL,
                url TEXT NOT NULL, status TEXT NOT NULL, updated TEXT NOT NULL,
                desktop INTEGER DEFAULT 0, email INTEGER DEFAULT 0)""")
            conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            yield conn
    finally:
        conn.close()

def key(job):
    return f"{job.platform}:{job.external_id}"

def status(config_path, job):
    with db(config_path) as c:
        row = c.execute("SELECT status FROM applications WHERE key=?", (key(job),)).fetchone()
        return row["status"] if row else None

def record(config_path, job, state):
    if state not in STATES:
        raise ValueError("Invalid application state.")
    with db(config_path) as c:
        c.execute("BEGIN IMMEDIATE")
        previous = c.execute("SELECT * FROM applications WHERE key=?", (key(job),)).fetchone()
        # Don't overwrite confirmed submitted history or an existing status with discovery.
        if previous and (previous["status"] == "submitted" or state == "new"):
            return dict(previous)
        same = previous and previous["status"] == state
        c.execute("INSERT OR REPLACE INTO applications VALUES (?,?,?,?,?,?,?,?)",
                  (key(job),job.company.strip(),job.title.strip(),job.apply_url,state,
                   datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   previous["desktop"] if same else 0,previous["email"] if same else 0))
        return dict(c.execute("SELECT * FROM applications WHERE key=?", (key(job),)).fetchone())

def records(config_path):
    with db(config_path) as c:
        return [dict(r) for r in c.execute("SELECT company,title,url,status,updated FROM applications ORDER BY updated DESC")]

def setting(config_path, name, value=None):
    with db(config_path) as c:
        if value is not None:
            c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",(name,value))
        row = c.execute("SELECT value FROM settings WHERE key=?",(name,)).fetchone()
        return row["value"] if row else None

def flag(config_path, job, channel):
    if channel not in {"desktop","email"}:
        raise ValueError("Invalid alert channel")
    with db(config_path) as c:
        c.execute(f"UPDATE applications SET {channel}=1 WHERE key=? AND status='incomplete'",(key(job),))

def desktop():
    if sys.platform != "win32":
        raise RuntimeError("Windows required.")
    from winotify import Notification
    # Fixed text avoids inserting untrusted employer data into PowerShell.
    Notification(app_id="CareerPilot AU",title="Application needs your attention",
                 msg="An application is incomplete. Check the CareerPilot application tracker.").show()

def vault():
    if sys.platform != "win32":
        raise RuntimeError("Windows Credential Manager required.")
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()

def send_self(address, password, body):
    if not GMAIL.fullmatch(address):
        raise ValueError("Use a personal Gmail account.")
    mail = EmailMessage()
    mail["From"] = address
    mail["To"] = address
    mail["Subject"] = "CareerPilot AU - application alert"
    mail.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com",465,context=ssl.create_default_context(),timeout=15) as smtp:
        smtp.login(address,password)
        if smtp.send_message(mail,from_addr=address,to_addrs=[address]):
            raise RuntimeError("Gmail refused the message.")

def email(config_path,body):
    address = setting(config_path,"email_sender")
    if not address:
        return False
    password = vault().get_password(SERVICE,address)
    if not password:
        raise RuntimeError("Email credential missing.")
    send_self(address,password,body)
    return True

def setup(config_path,default_email):
    print("Enable Gmail alerts to your own inbox. Use a separate app password, not your normal password.")
    print("Create an app password at https://myaccount.google.com/apppasswords with 2-Step Verification enabled.")
    store = vault()  # fail closed before asking for a secret
    default = default_email if GMAIL.fullmatch(default_email or "") else ""
    address = (input(f"Gmail address [{default}]: ").strip() or default).lower()
    if not GMAIL.fullmatch(address):
        raise ValueError("Personal Gmail address required.")
    if input("Type SETUP to send a test email and enable alerts: ").strip() != "SETUP":
        print("Cancelled.")
        return
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        password = getpass("Gmail app password (hidden): ").replace(" ","")
    if not re.fullmatch(r"[A-Za-z0-9]{16}",password):
        raise ValueError("Expected a 16-character app password.")
    send_self(address,password,"CareerPilot test email. Incomplete application alerts will be sent to this inbox.")
    store.set_password(SERVICE,address,password)
    setting(config_path,"email_sender",address)
    print("Gmail accepted the test message. Credential stored in Windows Credential Manager. Check your inbox.")

def notify(config_path,job):
    row = record(config_path,job,"incomplete")
    if row["status"] != "incomplete":
        return
    if not row["desktop"]:
        try:
            desktop()
            flag(config_path,job,"desktop")
            print("Windows notification requested.")
        except Exception:
            print("Windows notification unavailable; application saved in tracker.")
    if not row["email"]:
        try:
            body = (f"Application awaiting your review.\n\nCompany: {row['company']}\n"
                    f"Role: {row['title']}\nApplication URL: {row['url']}\n\n"
                    "Complete the remaining questions and check the application before submitting.")
            if email(config_path,body):
                flag(config_path,job,"email")
                print("Gmail accepted the alert email.")
            else:
                print("Email alerts not configured. Run --setup-alerts.")
        except Exception:
            print("Email alert failed; application saved in tracker.")

def test(config_path):
    try:
        desktop()
        print("Windows test notification requested. Check your notification centre.")
    except Exception:
        print("Windows test failed; check winotify and Windows notification settings.")
    try:
        if email(config_path,"CareerPilot test alert. No application was submitted."):
            print("Gmail accepted the test email; check your inbox.")
        else:
            print("Email not configured; run --setup-alerts.")
    except Exception:
        print("Email test failed; check app password and network.")
