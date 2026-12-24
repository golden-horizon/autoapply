from unittest.mock import patch
from core.careerpilot_screening import (
    setup_screening, load_screening, option_choice, same_values, labels_for, valid_record,
    fill_question,
)
from pathlib import Path


def test_verified_screening_saved_locally(tmp_path):
    config = tmp_path / "config.json"
    config.write_text("unchanged")
    with patch("builtins.input", side_effect=["Australia; Iran", "NONE", "Iran", "Australian citizen", "SAVE"]):
        setup_screening(config)
    data = load_screening(config)
    assert data["current_citizenships"] == ["Australia", "Iran"]
    assert data["past_citizenships"] == []
    assert data["birth_country"] == "Iran"
    assert data["au_work_rights"] == "Australian citizen"
    assert config.read_text() == "unchanged"
    with patch("builtins.input", side_effect=["Australia", "NONE", "Australia", "Australian citizen", "cancel"]):
        setup_screening(config)
    assert load_screening(config) == data


def test_exact_alias_matches_and_ambiguous_options_fail():
    assert option_choice([{"text":"Iran, Islamic Republic of"}],"Iran","birth_country")["text"] == "Iran, Islamic Republic of"
    assert option_choice([{"text":"Australia or New Zealand"}],"Australia","current_citizenships") is None
    assert option_choice([{"text":"Australian citizen"},{"text":"Australian citizen or permanent resident"}],"Australian citizen","au_work_rights")["text"] == "Australian citizen"
    assert option_choice([{"text":"Full work rights in Australia"}],"Australian citizen","au_work_rights")["text"] == "Full work rights in Australia"
    assert option_choice([{"text":"Australian citizen"}],"Permanent resident","au_work_rights") is None
    assert not same_values(["Australia"],["Australia","Iran"],"current_citizenships")
    assert not same_values(["Australia","Iran","Canada"],["Australia","Iran"],"current_citizenships")
    assert not valid_record({"confirmed":True,"current_citizenships":[]})


def test_native_and_custom_fields_in_local_browser():
    # This fixture exercises local HTML only, never a live application.
    from playwright.sync_api import sync_playwright
    from unittest import SkipTest
    override = Path(__import__("os").environ.get("CAREERPILOT_TEST_CHROMIUM", ""))
    with sync_playwright() as pw:
        executable = override if override.is_file() else Path(pw.chromium.executable_path)
        if not executable.is_file():
            raise SkipTest("No installed Playwright Chromium binary")
        browser = pw.chromium.launch(headless=True, executable_path=str(executable),args=["--no-sandbox"])
        try:
            page = browser.new_page()
            page.set_content("""
<label for="current">Which citizenship(s) do you currently hold? (select all) *</label>
<select id="current" multiple><option>Australia</option><option>Iran</option><option>Canada</option></select>
<label for="past">Which past citizenships have you held, if any? (select all)</label>
<select id="past" multiple><option>Australia</option><option>Iran</option></select>
<label for="birth">What is your country of birth? *</label>
<select id="birth"><option value="">Select...</option><option>Iran, Islamic Republic of</option><option>Australia</option></select>
<label for="rights">Which of the following best describes your work rights in Australia? *</label>
<select id="rights"><option value="">Select...</option><option>Australian citizen</option><option>Visa holder</option></select>
<label for="other">Do you hold a security clearance?</label><select id="other"><option value="">Select...</option><option>Yes</option></select>
""")
            assert fill_question(page,"current_citizenships",["Australia","Iran"])=="filled"
            assert page.locator("#current").evaluate("el=>[...el.selectedOptions].map(o=>o.text)") == ["Australia","Iran"]
            assert fill_question(page,"past_citizenships",[])=="confirmed blank"
            assert fill_question(page,"birth_country","Iran")=="filled"
            assert fill_question(page,"au_work_rights","Australian citizen")=="filled"
            assert page.locator("#other").input_value()==""
            assert fill_question(page,"birth_country","Australia")=="review manually"
            assert "Iran" in page.locator("#birth").input_value()
            page.set_content("""
<label for="combo">Which citizenship(s) do you currently hold? (select all) *</label>
<div class="test-control">
<span class="test-placeholder">Select...</span>
<input id="combo" role="combobox" aria-expanded="false" aria-controls="options">
</div>
<div role="listbox" id="options" hidden>
<div role="option">Australia</div><div role="option">Iran</div><div role="option">Canada</div>
</div>
<script>
const combo = document.querySelector('#combo'), menu = document.querySelector('#options');
combo.onclick = () => {menu.hidden=false;combo.setAttribute('aria-expanded','true')};
for(const o of menu.children) o.onclick=() => {
 const chip=document.createElement('span');chip.setAttribute('aria-label','Remove '+o.textContent);chip.textContent=o.textContent;
 combo.before(chip); o.hidden=true; menu.hidden=true; combo.setAttribute('aria-expanded','false');
};
</script>
""")
            assert fill_question(page,"current_citizenships",["Australia","Iran"])=="filled"
            assert page.locator('[aria-label="Remove Australia"]').count()==1
            assert page.locator('[aria-label="Remove Iran"]').count()==1
            assert page.locator('[aria-label="Remove Canada"]').count()==0
        finally:
            browser.close()


def test_native_control_selects_all_confirmed_values_and_preserves_conflicts():
    from unittest.mock import MagicMock
    from core.careerpilot_screening import native_select
    loc = MagicMock()
    state = {"multiple":True,"options":[
        {"text":"Australia","value":"au","selected":False,"disabled":False},
        {"text":"Iran","value":"ir","selected":False,"disabled":False},
        {"text":"Canada","value":"ca","selected":False,"disabled":False},
    ]}
    loc.evaluate.side_effect=[state,["Australia","Iran"]]
    assert native_select(loc,["Australia","Iran"],"current_citizenships",True,lambda:True)
    loc.select_option.assert_called_once_with(value=["au","ir"],timeout=5000)
    loc.reset_mock()
    state["options"][2]["selected"]=True
    loc.evaluate.side_effect=[state]
    assert not native_select(loc,["Australia","Iran"],"current_citizenships",True,lambda:True)
    loc.select_option.assert_not_called()


def test_custom_combo_selects_exact_scoped_options():
    from unittest.mock import MagicMock
    from core.careerpilot_screening import choose_combo
    page,loc,menu,options=MagicMock(),MagicMock(),MagicMock(),MagicMock()
    loc.evaluate.side_effect=[[],["Australia"],["Australia","Iran"]]
    loc.get_attribute.side_effect=lambda k:"menu" if k=="aria-controls" else None
    page.get_by_role.return_value=menu
    menu.count.return_value=1; menu.nth.return_value=menu
    menu.is_visible.return_value=True; menu.get_attribute.return_value="menu"
    menu.get_by_role.return_value=options
    options.count.return_value=3
    choices=[MagicMock() for _ in range(3)]
    for choice,name in zip(choices,["Australia","Iran","Canada"]):
        choice.is_visible.return_value=True
        choice.inner_text.return_value=name
        choice.get_attribute.return_value="false"
    options.nth.side_effect=lambda i:choices[i]
    assert choose_combo(page,loc,["Australia","Iran"],"current_citizenships",lambda:True)
    choices[0].click.assert_called_once()
    choices[1].click.assert_called_once()
    choices[2].click.assert_not_called()


def test_guard_blocks_selection():
    from unittest.mock import MagicMock
    from core.careerpilot_screening import native_select
    loc=MagicMock()
    loc.evaluate.return_value={"multiple":False,"options":[{"text":"Australia","value":"au","selected":False,"disabled":False}]}
    assert not native_select(loc,["Australia"],"birth_country",False,lambda:False)
    loc.select_option.assert_not_called()
