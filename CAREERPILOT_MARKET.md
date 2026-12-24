# CareerPilot AU: wider-market discovery

This phase adds read-only import of job alerts from Gmail, not automated
scraping, portal login or submission. You choose whether to enable it.
The existing public employer board scanner and application ledger remain intact.

## Windows setup (once)

From your existing repo and virtual environment:

```powershell
git pull --ff-only
.\.venv\Scripts\python.exe scripts\careerpilot_market.py --setup
```

Type ENABLE to allow the agent to reuse the Gmail app password previously saved
for its email notification feature in Windows Credential Manager. No password
is copied into Git or a config file. The app password has broad account access;
the importer limits its search to matching messages in Inbox, reads using
BODY.PEEK in read-only mode, ignores attachments and never opens links.
If Gmail email alerts have not been configured, use the existing
careerpilot_prepare.py --setup-alerts option first.

## Scan

```powershell
.\.venv\Scripts\python.exe scripts\careerpilot_scan.py --config "$HOME\.autoapply\careerpilot-test.json" --limit 30 --audit --include-review --include-market
```

Alternatively, to scan only Gmail alerts:

```powershell
.\.venv\Scripts\python.exe scripts\careerpilot_market.py --days 14 --limit 30
```

The default inbox search checks the last 14 days and reads at most 50 messages.
The standalone scanner allows up to 30 days and 100 messages. It reports
unreadable/oversized messages, messages outside the limit, and alerts without
recognised listing links. These counts do not establish complete market coverage.
Candidates are possible leads, not confirmed matches. They may be closed,
incomplete, or unsuitable. No email candidate is automatically applied to.

## Sources

- SEEK: canonical listing links and recognised plain-text recommendation cards.
- Indeed and LinkedIn: canonical listing links in saved-search email alerts.
- APS Jobs and I Work for NSW: recognised vacancy links in alert emails.
- Defence, universities, AI safety fellowships: enable any available official
  notifications and label those messages CareerPilot-Jobs in Gmail. Recognised
  direct employer ATS and SPAR project links can be imported; other URLs remain
  unrecognised and should be checked in the original email. This is not yet
  independent search of these websites.
- To expand coverage, create/enable job alerts on the relevant official sites,
  keep alerts in your Inbox or label relevant job alerts CareerPilot-Jobs.
  The currently recognised sender domains and subject patterns are in the code.
  The label is optional, but useful for sources whose alerts are not recognised
  by the sender/subject query. This version only reads Inbox, not archived mail.

To disable future reads:

```powershell
.\.venv\Scripts\python.exe scripts\careerpilot_market.py --disable
```

Revoke the app password at Google if you want to withdraw its underlying access
(this will also stop CareerPilot's existing email notifications until reconfigured).
