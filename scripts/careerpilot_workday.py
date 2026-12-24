"""Build a private Edge / Chrome extension for the existing Workday tab."""
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config.settings import AppConfig

STATES = dict(NSW="New South Wales", VIC="Victoria", QLD="Queensland",
              WA="Western Australia", TAS="Tasmania", SA="South Australia",
              ACT="Australian Capital Territory", NT="Northern Territory")


def install(profile, dest):
    if profile.country.lower().strip() not in ("au", "australia"):
        raise ValueError("This helper supports Australian profiles only.")
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    private = dest / "profile.json"
    old = json.loads(private.read_text(encoding="utf-8")) if private.exists() else {}
    if old.get("email") != profile.email:
        old = {}

    def ask(label, key, default=""):
        val = old.get(key, default)
        answer = input(f"{label} [{val}] (Enter keeps, - clears): ").strip()
        return "" if answer == "-" else answer or val

    data = dict(first=profile.first_name, last=profile.last_name, email=profile.email,
                phone=profile.phone_full,
                state=STATES.get(profile.state.upper(), profile.state),
                street=ask("Address line 1", "street", profile.address_line1),
                suburb=ask("Suburb / locality", "suburb", profile.city),
                postcode=ask("Postcode", "postcode", profile.zip_code),
                title=ask("Salutation (optional)", "title"))
    if not profile.email.strip() or not profile.phone_full.startswith("+61"):
        raise ValueError("Check your email and +61 phone in --setup-profile.")
    print("Stores contact details in a local plaintext file outside Git. Keep this folder private.")
    print(dest)
    if input("Type SAVE to install: ").strip() != "SAVE":
        return
    private.write_text(json.dumps(data), encoding="utf-8")
    for name in ("manifest.json", "popup.html", "popup.js", "fill.js"):
        shutil.copyfile(ROOT / "workday" / name, dest / name)
    print("In your Workday browser profile open edge://extensions or chrome://extensions.")
    print("Enable Developer mode, Load unpacked, select the folder above. Reload if updating.")
    print("On My Information open CareerPilot Workday, check account and employer, then fill.")
    if sys.platform == "win32":
        os.startfile(str(dest))


if __name__ == "__main__":
    home = Path.home() / ".autoapply"
    try:
        cfg = AppConfig.model_validate_json((home / "careerpilot-test.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        sys.exit("Check your local CareerPilot profile.")
    if cfg.bot.apply_mode != "review" or cfg.bot.allow_live_direct_submit:
        sys.exit("Use review mode.")
    install(cfg.profile, home / "workday-helper")
