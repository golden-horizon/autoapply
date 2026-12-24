from types import SimpleNamespace as NS
from unittest.mock import patch,MagicMock
from core import careerpilot_seek as seek
from core import careerpilot_tracker as tracker
from pathlib import Path

def role():
    return NS(title="IT Service Desk Advisor",company="Example",location="Sydney",platform="seek",
              external_id="123",apply_url="https://www.seek.com.au/job/123")

def test_browser_is_separate_and_only_seek(tmp_path):
    exe=tmp_path/"Microsoft/Edge/Application/msedge.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    env={"ProgramFiles":str(tmp_path)}
    job=role()
    cmd=seek.browser_command(tmp_path/"config.json",job,env)
    assert cmd[0]==str(exe) and cmd[-1]==job.apply_url
    assert cmd[1]=="--user-data-dir="+str(tmp_path/"browser-profiles"/"seek-msedge")
    for bad in ["https://www.seek.com.au.evil.example/job/123","https://www.seek.com.au/job/123?redirect=example","file:///test"]:
        job.apply_url=bad
        try: seek.browser_command(tmp_path/"config.json",job,env)
        except ValueError: continue
        raise AssertionError("unexpected link accepted")
    try: seek.browser_command(tmp_path/"config.json",role(),{})
    except RuntimeError: return
    raise AssertionError("Shared browser fallback")

def test_approved_fields_only(tmp_path):
    p=tmp_path/"test.json"
    job=role()
    rights,rows=seek.fields(p,job)
    assert not rights and all(x[3]==seek.UNSET for x in rows)
    tracker.setting(p,rows[0][1],"$90k")
    tracker.setting(p,rows[1][1],"incorrect")
    tracker.setting(p,rows[2][1],"1 year")
    with patch.object(seek,"load_screening",return_value={"au_work_rights":"Australian citizen"}):
        rights,rows=seek.fields(p,job)
    assert rights=="I'm an Australian citizen"
    assert [r[3] for r in rows]==["$90k",seek.UNSET,"1 year"]
    job.title="Cyber Security Analyst"
    assert seek.fields(p,job)[1][2][3]==seek.UNSET

def test_closed_browser_never_targets_another_window(tmp_path):
    assert not seek.dialog_path(NS(poll=lambda:0),tmp_path/"resume.pdf")

def test_panel_confirm_and_alert_flow(tmp_path):
    from tkinter import ttk,messagebox
    import tkinter as tk
    buttons={}
    variables=[]
    def var(value=None):
        v=MagicMock()
        v.get.return_value=value
        v.set.side_effect=lambda x:setattr(v.get,"return_value",x)
        variables.append(v)
        return v
    def button(parent,text,command):
        buttons[text]=command
        return MagicMock()
    root=MagicMock()
    cfg=tmp_path/"test.json"
    files=[tmp_path/x for x in ("cv.pdf","letter.txt","letter.pdf")]
    job=role()
    def actions():
        buttons["Open SEEK in separate profile"]()
        assert tracker.status(cfg,job)=="incomplete"
        buttons["Fill CV path"]()
        fill.assert_not_called()
        variables[1].set(True)
        buttons["Fill CV path"]()
        fill.assert_called_once_with(launch.return_value,files[0])
        buttons["Record confirmed submission"]()
        assert tracker.status(cfg,job)=="incomplete"
        root.protocol.call_args.args[1]()
        notify.assert_called_once_with(cfg,job)
    root.mainloop.side_effect=actions
    with patch.object(tk,"Tk",return_value=root),patch.object(tk,"BooleanVar",var),patch.object(tk,"StringVar",var),patch.object(ttk,"Frame"),patch.object(ttk,"Button",button),patch.object(ttk,"Checkbutton"),patch.object(ttk,"Label"),patch.object(ttk,"Combobox"),patch.object(messagebox,"askyesno",return_value=False),patch.object(seek,"launch") as launch,patch.object(seek,"dialog_path",return_value=True) as fill,patch.object(tracker,"notify") as notify:
        seek.panel(cfg,NS(),job,files)
