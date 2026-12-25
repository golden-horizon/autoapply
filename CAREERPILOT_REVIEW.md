# CareerPilot review tools

Run these PowerShell commands from your existing autoapply checkout. If you have local edits, save them before switching branches. Your approved CVs and existing tracker stay on your computer.

```powershell
git fetch origin
git switch careerpilot-review-tools
$py = ".\.venv\Scripts\python.exe"
$cfg = "$HOME\.autoapply\careerpilot-test.json"
& $py -m pip install "pymupdf>=1.24.2" pypdf
& $py scripts\careerpilot_scan.py --config $cfg --limit 20 --audit
```

## Read the shortlist

Direct listings still pass through the existing location, seniority, recruiter and qualification filters. The original score determines eligibility. Priority adjusts it by up to eight points using a fixed vocabulary of technical terms shared with the approved CV. Check manually lists terms from the ad that the PDF did not show. These may be optional or use different wording. An unreadable CV gives no adjustment. Email leads stay separate.

A submitted listing ID stays excluded. A different ID with the same normalised employer and title is a possible repeat and ranks last. Compare vacancy IDs before using DISTINCT. SEEK and Indeed packet creation stops on this match. Review distinct vacancies manually.

## Review a CV and prepare a form

```powershell
$url = Read-Host "Paste a direct employer URL from the scan"
& $py scripts\careerpilot_prepare.py --config $cfg --tailor $url
```

This local draft uses the public job description. It reorders existing skill paragraphs on page one of supported two-page CVs and verifies word counts. It keeps the original when the order is unchanged. Check wording and spacing. Drafts contain personal information and stay in cv-drafts beside the config. Delete old drafts when no longer needed.

```powershell
& $py scripts\careerpilot_prepare.py --config $cfg --url $url --review-cv
```

This generates a fresh draft. Review the exact PDF shown before typing APPROVE. Omit --review-cv to use your original. Greenhouse and Lever require PREPARE before filling or uploading. This can send data to the employer. Check the contact fields, screening answers and attached files. Use --setup-profile separately if you want to add a postcode. Submit yourself and record SUBMITTED only after confirmation. Ashby stays manual.

## Record outcomes offline

```powershell
& $py scripts\careerpilot_prepare.py --config $cfg --list-applications
$listing = Read-Host "Paste the exact URL from a submitted row"
& $py scripts\careerpilot_prepare.py --config $cfg --outcome interview --listing $listing
& $py scripts\careerpilot_prepare.py --config $cfg --report
```

Only enter events that happened. Other outcomes are rejected, offer, withdrawn and no-response. For a rejection use --outcome rejected and optionally --reason experience, qualification, location, clearance, skills, other or unknown. Leave unknown unless the employer provided a reason.

The latest event determines current outcome. Earlier interviews remain counted once per submission. The rate includes all locally confirmed submissions, even those awaiting replies. Missing past records are not imported. Suggestions flag repeated patterns for review. They never infer a reason from silence or automatically change eligibility.
