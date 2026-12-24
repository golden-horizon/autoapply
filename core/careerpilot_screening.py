"""One-time, locally confirmed applicant facts and strictly scoped ATS autofill."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

QUESTIONS = {
    "current_citizenships": (r"Which citizenship\(s\) do you currently hold\?\s*\(select all\)", True),
    "past_citizenships": (r"Which past citizenships have you held, if any\?\s*\(select all\)", True),
    "birth_country": (r"What is your country of birth\?", False),
    "au_work_rights": (r"Which of the following best describes your work rights in Australia\?|What are your work rights in Australia\?", False),
}
COUNTRY_ALIASES = (
    ("Australia", "Australian"),
    ("Iran", "Iran (Islamic Republic of)", "Iran, Islamic Republic of", "Islamic Republic of Iran", "Iranian"),
    ("United States", "United States of America", "USA", "US"),
    ("United Kingdom", "UK"),
)
BIRTH_COUNTRY_ALIASES = (
    ("Iran", "Iran (Islamic Republic of)", "Iran, Islamic Republic of", "Islamic Republic of Iran"),
    ("United States", "United States of America", "USA", "US"),
    ("United Kingdom", "UK"),
)
CITIZEN_RIGHTS = (
    "Australian citizen", "I am an Australian citizen", "Australian citizenship",
    "Australian citizen or permanent resident", "Australian citizen / permanent resident",
    "Australian citizen or Australian permanent resident",
    "I have unrestricted work rights in Australia", "Unrestricted work rights in Australia",
    "Full working rights in Australia", "Full work rights in Australia",
    "Australian citizen (unrestricted work rights)", "Australian citizen - unrestricted work rights",
    "I am an Australian citizen or permanent resident",
)
# Read only the control associated with the approved combo. No arbitrary form fields.
COMBO_STATE = """el => {
  const control = el.closest('[class*="-control"], [class*="__control"]');
  if (!control) return null;
  const remove = [...control.querySelectorAll('[aria-label^="Remove "]')].map(x => x.getAttribute('aria-label').slice(7).trim());
  if (remove.length) return remove;
  const selected = [...control.querySelectorAll('[class*="-singleValue"], [class*="__single-value"], [class*="__multi-value__label"], [class*="-MultiValueGeneric"]')].map(x => x.textContent.trim()).filter(Boolean);
  if (selected.length) return [...new Set(selected)];
  const placeholder = control.querySelector('[class*="-placeholder"],[class*="__placeholder"]');
  if (placeholder) return [];
  return null;
}"""


def norm(value):
    return " ".join(str(value).strip().casefold().split())


def labels_for(value, key):
    groups = COUNTRY_ALIASES if key in ("current_citizenships", "past_citizenships") else BIRTH_COUNTRY_ALIASES if key == "birth_country" else (CITIZEN_RIGHTS,)
    result = {norm(value)}
    for group in groups:
        # Only an explicitly confirmed citizenship answer can map to the
        # broader, logically true work-entitlement descriptions. Do not
        # map a PR or unrestricted visa holder to "Australian citizen".
        if (key != "au_work_rights" and norm(value) in {norm(v) for v in group}) or (key == "au_work_rights" and norm(value) in {"australian citizen", "i am an australian citizen", "australian citizenship"}):
            result.update(norm(v) for v in group)
    return result


def screening_path(config_path):
    path = Path(config_path)
    return path.with_name(path.stem + "-screening.json")


def valid_value(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 160 and not any(ord(c) < 32 for c in value)


def valid_record(data):
    if not isinstance(data, dict) or data.get("confirmed") is not True:
        return False
    for key, (_, multiple) in QUESTIONS.items():
        value = data.get(key)
        if value is None:
            continue
        if multiple:
            if not isinstance(value, list) or len(value) > 10 or not all(valid_value(v) for v in value):
                return False
            if key == "current_citizenships" and not value:
                return False
        elif not valid_value(value):
            return False
    return True


def load_screening(config_path):
    path = screening_path(config_path)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if valid_record(data) else {}
    except (OSError, ValueError, TypeError):
        return {}


def setup_screening(config_path):
    path = screening_path(config_path)
    old = load_screening(config_path)
    print("Confirm these facts once, locally. They will be used only on explicitly approved applications with matching question labels.")
    print("For each citizenship list, separate ALL countries with semicolons. Enter NONE only if you have no past citizenships. SKIP leaves a question unconfigured.")
    prompts = {
        "current_citizenships": "All current citizenships",
        "past_citizenships": "All former citizenships you no longer hold (NONE if none)",
        "birth_country": "Country of birth",
        "au_work_rights": "Australian work rights (e.g. Australian citizen; use your actual status)",
    }
    data = {"confirmed": True}
    for key, label in prompts.items():
        value = old.get(key)
        old_text = "; ".join(value) if isinstance(value,list) and value else "NONE" if value == [] else value or ""
        entered = input(label + (f" [{old_text}]" if old_text else "") + ": ").strip()
        if norm(entered) == "skip":
            data[key] = None
        elif not entered:
            data[key] = value
        elif QUESTIONS[key][1]:
            data[key] = [] if norm(entered) == "none" else list(dict.fromkeys(x.strip() for x in entered.split(";") if x.strip()))
        else:
            data[key] = entered
    if not valid_record(data):
        raise ValueError("Invalid answers. Current citizenships cannot be NONE; use SKIP if unknown.")
    print("Review your confirmed answers:")
    for key, label in prompts.items():
        print(f"  {label}: {data[key] if data[key] is not None else 'Not configured'}")
    if input("Type SAVE to store these facts privately on this computer: ").strip() != "SAVE":
        print("Cancelled; no screening answers saved.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        json.dump(data,f,ensure_ascii=False,indent=2)
    try:
        os.replace(tmp,path)
    finally:
        if tmp.exists():
            tmp.unlink()
    print("Screening profile saved locally. No employer data entered.")


def visible(locator):
    return [locator.nth(i) for i in range(locator.count()) if locator.nth(i).is_visible()]


def option_choice(options, desired, key):
    """Exact match first, then only explicitly approved equivalences."""
    exact = [o for o in options if norm(o["text"]) == norm(desired) and not o.get("disabled")]
    if len(exact) == 1:
        return exact[0]
    choices = [o for o in options if norm(o["text"]) in labels_for(desired,key) and not o.get("disabled")]
    return choices[0] if len(choices) == 1 else None


def same_values(selected, desired, key):
    return len(selected) == len(desired) and all(any(norm(a) in labels_for(b,key) for b in desired) for a in selected) and all(any(norm(a) in labels_for(b,key) for a in selected) for b in desired)


def native_select(loc, desired, key, multiple, guard):
    state = loc.evaluate("""el => ({multiple:el.multiple, options:[...el.options].map(o=>({text:o.text.trim(),value:o.value,selected:o.selected,disabled:o.disabled || !o.value}))})""")
    if state["multiple"] != multiple:
        return False
    options = state["options"]
    existing = [o["text"] for o in options if o["selected"] and o["value"]]
    if same_values(existing,desired,key):
        return True
    # Never clear a manually selected conflicting answer.
    if any(not any(norm(a) in labels_for(b,key) for b in desired) for a in existing):
        return False
    choices = [option_choice(options,v,key) for v in desired]
    if any(c is None for c in choices):
        return False
    values = [c["value"] for c in choices]
    if values:
        if not guard():
            return False
        loc.select_option(value=values if multiple else values[0],timeout=5000)
    selected = loc.evaluate("el => [...el.selectedOptions].filter(o=>o.value).map(o=>o.text.trim())")
    return same_values(selected,desired,key)


def choose_combo(page,loc,desired,key,guard):
    selected = loc.evaluate(COMBO_STATE)
    if selected is None or any(not any(norm(a) in labels_for(b,key) for b in desired) for a in selected):
        return False
    for expected in desired:
        if any(norm(a) in labels_for(expected,key) for a in selected):
            continue
        if not guard():
            return False
        loc.click(timeout=4000)
        # Wait briefly for the accessible menu and scope option lookup to it.
        # No global text click or loose substring match.
        menus = page.get_by_role("listbox")
        try:
            menus.first.wait_for(state="visible",timeout=3000)
        except Exception:
            return False
        current_id = loc.get_attribute("aria-controls") or loc.get_attribute("aria-owns")
        lists = visible(menus)
        if current_id:
            lists = [m for m in lists if m.get_attribute("id") == current_id]
        if len(lists) != 1:
            return False
        opts = lists[0].get_by_role("option")
        options = [{"text":o.inner_text().strip(),"disabled":o.get_attribute("aria-disabled")=="true","loc":o} for o in visible(opts)]
        choice = option_choice(options,expected,key)
        if not choice:
            # Search the currently scoped selector only if it is an editable
            # autocomplete, then repeat exact option matching.
            if loc.evaluate("el => el.tagName === 'INPUT'") and loc.is_editable():
                if not guard():
                    return False
                loc.fill(expected,timeout=3000)
                opts = lists[0].get_by_role("option")
                try:
                    opts.first.wait_for(state="visible",timeout=3000)
                except Exception:
                    return False
                options = [{"text":o.inner_text().strip(),"disabled":o.get_attribute("aria-disabled")=="true","loc":o} for o in visible(opts)]
                choice = option_choice(options,expected,key)
        if not choice:
            return False
        if not guard():
            return False
        choice["loc"].click(timeout=3000)
        selected = loc.evaluate(COMBO_STATE)
        if selected is None or not any(norm(a) in labels_for(expected,key) for a in selected):
            return False
    return same_values(selected,desired,key)


def fill_question(page, key, answer, guard=lambda: True):
    pattern, multiple = QUESTIONS[key]
    pattern = re.compile(r"^\s*(?:" + pattern + r")\s*\*?\s*$",re.I)
    fields = visible(page.get_by_label(pattern))
    if not fields:
        fields = visible(page.get_by_role("combobox",name=pattern))
    if len(fields)!=1:
        return "not found" if not fields else "review manually"
    loc = fields[0]
    if not loc.is_enabled():
        return "review manually"
    desired = answer if multiple else [answer]
    if not desired:
        # An explicitly empty former-citizenship list should stay blank;
        # do not invent a "none" option or clear previous user selections.
        tag = loc.evaluate("el => el.tagName")
        selected = loc.evaluate("el => [...el.selectedOptions].filter(o=>o.value).map(o=>o.text.trim())") if tag=="SELECT" else loc.evaluate(COMBO_STATE)
        return "confirmed blank" if selected == [] else "review manually"
    try:
        if loc.evaluate("el => el.tagName")=="SELECT":
            ok = native_select(loc,desired,key,multiple,guard)
        elif loc.get_attribute("role")=="combobox":
            ok = choose_combo(page,loc,desired,key,guard)
        else:
            ok = False
        return "filled" if ok else "review manually"
    except Exception:
        return "review manually"


def autofill_screening(page, config_path, route_is_current):
    data = load_screening(config_path)
    if not data:
        print("Screening: no confirmed local profile. Run --setup-screening once.")
        return
    for key in QUESTIONS:
        value = data.get(key)
        if value is None:
            continue
        if not route_is_current():
            raise ValueError("Application page changed; screening autofill stopped.")
        result = fill_question(page,key,value,route_is_current)
        if result != "not found":
            print(f"Screening {key.replace('_',' ')}: {result}")
