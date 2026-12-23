# CareerPilot AU — AutoApply extension (phase 1)

Prepared 23 December 2026 for the Australian job search. This is a patch for
the MIT-licensed upstream repository
[AbhishekMandapmalvi/AutoApply](https://github.com/AbhishekMandapmalvi/AutoApply).
Keep the upstream licence and attribution. The patch was derived from the
upstream `master` files read at preparation time, not from a full local clone.

## What it adds

- Discover published employer jobs via Greenhouse, Lever and Ashby public
  read-only job-board endpoints. Seven verified employer-board identifiers
  seed the configurable list. No login or job-board scraping is required for
  the discovery command.
- Filter Sydney and Australia-compatible remote work, obvious senior titles,
  recruitment roles, explicitly unpaid roles, stated current security clearance
  requirements, explicit advanced-degree requirements and clear experience
  thresholds. The default preset uses a conservative two-year cap on explicit
  required experience and a 70/100 heuristic relevance score.
- Import earlier submissions from a private CSV with `company,title` columns.
  Exact normalized matches are excluded; differences in employer/job naming
  can still require manual reconciliation.
- Select one of four approved existing PDF CV categories on disk:
  AI safety, cybersecurity, software/cloud or IT support. No invented résumé
  contents, no new company-specific CV filenames and no cloud AI document
  generation in the Australian preset.
- Start with review mode; limit five applications per day and disable the
  scheduler until the setup is verified. Disable live ATS submission in the
  initial preset. The upstream browser still needs security review before use.
- Remove upstream automation-concealment flags. Require explicit form validation
  and a confirmation signal in the local-existing-CV application workflow;
  if no confirmation is observed after an attempted submission, do not assume
  success or retry automatically.

## Install from the CareerPilot AU branch

Use your private workstation, with Python and Git. The extension is already
committed on the `careerpilot-au` branch of this fork. No separate patch step
is required:

```bash
git clone --branch careerpilot-au https://github.com/golden-horizon/autoapply.git
cd autoapply
```

Follow the upstream setup instructions after reviewing the code and dependency
installation scripts. Complete onboarding locally. The existing application
config is `~/.autoapply/config.json`. Do not commit that file, browser session
data, private CVs, references, history exports, logs or API keys.

Then preview the AU configuration. Supply only the existing PDFs that you
have checked (additional categories can be added later).

```bash
python scripts/setup_careerpilot_au.py \
  --ai-safety "/private/path/AI_Safety.pdf" \
  --cybersecurity "/private/path/Cybersecurity.pdf" \
  --software-cloud "/private/path/Software_Cloud.pdf" \
  --it-support "/private/path/IT_Support.pdf" \
  --history-csv "/private/path/previous_applications.csv"
```

Omit any option without an approved file. Run the same command with
`--write` after checking the preview. It writes a private one-time backup and
changes the local config, not your Git repository.

Run discovery without a browser or AI API:

```bash
python scripts/careerpilot_scan.py --limit 20
```

Only published roles from the configured employer boards are queried.
Jobs with uncertain location or unsupported ATS links are conservatively
excluded. Review the JSON results against the official job description.
Extend `direct_boards` locally with independently verified board tokens.

## Tests and limitations

Seven new tests were run successfully using Python directly (pytest was not
installed in the preparation environment). Changed Python files compiled
successfully. The patch was checked against the exact upstream file snapshots.

No real employer application was submitted. No credentials or personal CVs
were included. Live API access and complete desktop/browser integration were
not verified in the preparation environment. Full upstream tests were not run.
The existing AutoApply UI may need additional changes to preserve the new
settings when editing through the UI. Use the CLI for phase 1 discovery.

Before enabling live submissions, test the reconstructed app on local/mock
forms and obtain any required website permissions. Review consent fields,
question answers and employer-specific form flows. Do not enable automated
activity on a service that disallows it. Do not configure portal passwords or
API keys until the credential-storage and local API design has been audited.
The default is deliberately review/discovery only, not an unattended application
bot. SEEK, custom company career pages, Workday discovery, and complete previous
application history import are future integration work.

Public API references:
- https://docs.greenhouse.io/job-board
- https://github.com/lever/postings-api
- https://developers.ashbyhq.com/docs/public-job-posting-api

