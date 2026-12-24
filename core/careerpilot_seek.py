"""Local Windows companion. No page inspection, browser automation or submission."""
from __future__ import annotations
import os
import re
from pathlib import Path
import subprocess
from core import careerpilot_tracker as tracker
from core.careerpilot_screening import load_screening

SALARIES = tuple(f"${n}k" for n in (30,35,40,45,50,55,60,65,70,80,90,100,110,120,130,140,150,170,200,250,300,350)) + ("$350k+",)
NOTICE = ("None, I'm ready to go now","1 week","2 weeks","3 weeks","4 weeks","5 weeks","6 or more weeks")
EXPERIENCE = ("No experience","Less than 1 year","1 year","2 years","3 years","4 years","5 years","More than 5 years")
UNSET = "Choose when applicable"

def fields(config, job):
    rights = load_screening(config).get("au_work_rights","")
    if rights.strip().casefold() in {"australian citizen","i am an australian citizen","australian citizenship"}:
        rights = "I'm an Australian citizen"
    # Never reuse an experience answer across different advertised titles.
    title = " ".join(job.title.casefold().split())
    options = [("Base salary (AUD)", "seek_salary", SALARIES),
               ("Notice period", "seek_notice", NOTICE),
               ("Experience in this exact role", "seek_exp:"+title, EXPERIENCE)]
    values=[]
    for label,key,choices in options:
        saved=tracker.setting(config,key)
        values.append((label,key,choices,saved if saved in choices else UNSET))
    return rights,values

def browser_command(config, job, env):
    if job.platform!="seek" or not re.fullmatch(r"https://www\.seek\.com\.au/job/[0-9]+",job.apply_url):
        raise ValueError("Expected a direct SEEK job link.")
    for suffix in ("Microsoft/Edge/Application/msedge.exe","Google/Chrome/Application/chrome.exe"):
        for key in ("ProgramFiles(x86)","ProgramFiles","LOCALAPPDATA"):
            if not env.get(key): continue
            exe=Path(env[key])/suffix
            if exe.is_file():
                folder=Path(config).resolve().parent/"browser-profiles"/("seek-"+exe.stem)
                folder.mkdir(parents=True,exist_ok=True)
                return [str(exe),"--user-data-dir="+str(folder),"--no-first-run","--no-default-browser-check","--new-window",job.apply_url]
    raise RuntimeError("Install Edge or Chrome. Shared browser fallback is disabled.")

def launch(config,job):
    if os.name!="nt": raise RuntimeError("This companion requires Windows.")
    return subprocess.Popen(browser_command(config,job,os.environ),shell=False)

def dialog_path(process, path):
    """Fill only the filename in a single native Open dialog for our own live PID.
    Never press Open, type global keys, read site data or target another browser.
    If Chromium reused an existing process the user can use Copy path instead.
    """
    if os.name!="nt" or process is None or process.poll() is not None:
        return False
    import ctypes as c
    from ctypes import wintypes as w
    u=c.WinDLL("user32",use_last_error=True)
    callback=c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    def api(name,ret,*args):
        f=getattr(u,name)
        f.restype=ret
        f.argtypes=args
        return f
    enum=api("EnumWindows",w.BOOL,callback,w.LPARAM)
    owner=api("GetWindowThreadProcessId",w.DWORD,w.HWND,c.POINTER(w.DWORD))
    visible=api("IsWindowVisible",w.BOOL,w.HWND)
    cls=api("GetClassNameW",c.c_int,w.HWND,w.LPWSTR,c.c_int)
    title=api("GetWindowTextW",c.c_int,w.HWND,w.LPWSTR,c.c_int)
    child=api("GetDlgItem",w.HWND,w.HWND,c.c_int)
    find=api("FindWindowExW",w.HWND,w.HWND,w.HWND,w.LPCWSTR,w.LPCWSTR)
    send=api("SendMessageTimeoutW",c.c_ssize_t,w.HWND,w.UINT,w.WPARAM,w.LPCWSTR,w.UINT,w.UINT,c.POINTER(c.c_size_t))
    def belongs(hwnd):
        pid=w.DWORD()
        owner(hwnd,c.byref(pid))
        return pid.value==process.pid and visible(hwnd)
    def name(hwnd,func=cls):
        buf=c.create_unicode_buffer(128)
        func(hwnd,buf,len(buf))
        return buf.value
    dialogs=[]
    @callback
    def visit(hwnd,_):
        if belongs(hwnd) and name(hwnd)=="#32770" and name(hwnd,title) in {"Open","Choose File to Upload","File Upload"}:
            dialogs.append(hwnd)
        return True
    if not enum(visit,0) or len(dialogs)!=1: return False
    dlg=dialogs[0]
    control=child(dlg,1148)
    if not control: return False
    if name(control)=="ComboBoxEx32":
        control=find(control,None,"ComboBox",None)
    if control and name(control)=="ComboBox":
        control=find(control,None,"Edit",None)
    if not control or name(control)!="Edit" or not belongs(control) or process.poll() is not None:
        return False
    result=c.c_size_t()
    return bool(send(control,0x000C,0,str(path.resolve()),2,1000,c.byref(result)) and result.value)

def panel(config,profile,job,files):
    import tkinter as tk
    from tkinter import ttk,messagebox
    cv,txt,pdf=files
    rights,settings=fields(config,job)
    root=tk.Tk()
    root.title("CareerPilot | SEEK")
    root.attributes("-topmost",True)
    root.resizable(True,True)
    box=ttk.Frame(root,padding=14)
    box.pack(fill="both",expand=True)
    box.columnconfigure(0,weight=1)
    box.columnconfigure(1,weight=1)
    status=tk.StringVar(value="Review your documents and verify your SEEK account.")
    verified=tk.BooleanVar(value=False)
    process=None
    started=False
    def label(line,text):
        ttk.Label(box,text=text,wraplength=410,justify="left").grid(row=line,column=0,columnspan=2,sticky="w",pady=3)
    def button(line,col,text,fn,wide=False):
        b=ttk.Button(box,text=text,command=fn)
        b.grid(row=line,column=col,columnspan=2 if wide else 1,sticky="ew",padx=2,pady=3)
        return b
    def copy(value):
        if not value or value==UNSET: return
        root.clipboard_clear()
        root.clipboard_append(str(value))
        status.set("Copied. Clipboard history may retain the value.")
    def open_site():
        nonlocal process,started
        verified.set(False)
        try:
            process=launch(config,job)
        except (OSError,RuntimeError,ValueError) as exc:
            messagebox.showerror("Could not open separate browser",str(exc),parent=root)
            return
        started=True
        tracker.record(config,job,"incomplete")
        status.set("Sign in to SEEK and verify your name before using either PDF.")
    def document(path):
        if not verified.get() or not started:
            status.set("Open the separate profile and verify your account first.")
            return
        try: filled=dialog_path(process,path)
        except (OSError,AttributeError,ValueError): filled=False
        if filled:
            status.set("Filename filled. Check the document and click Open yourself.")
        else:
            copy(str(path.resolve()))
            status.set("Path copied. Paste in File name with Ctrl+V, then check and click Open.")
    def finish(state):
        if state=="submitted":
            if not messagebox.askyesno("Confirm receipt","Has SEEK or the employer confirmed receipt for this role?",parent=root):
                return
            tracker.record(config,job,state)
        elif state=="skipped":
            tracker.record(config,job,state)
        elif started or state=="later":
            tracker.notify(config,job)
        root.destroy()
    label(0,job.company+"  |  "+job.title)
    label(1,job.location+"  •  SEEK "+job.external_id)
    button(2,0,"Preview CV",lambda:os.startfile(str(cv)))
    button(2,1,"Preview letter",lambda:os.startfile(str(pdf)))
    button(3,0,"Open SEEK in separate profile",open_site,True)
    ttk.Checkbutton(box,text="I checked the SEEK account and job",variable=verified).grid(row=4,column=0,columnspan=2,sticky="w")
    label(5,"In SEEK, choose Upload first. With the file picker open, click the matching button here.")
    button(6,0,"Fill CV path",lambda:document(cv))
    button(6,1,"Fill letter path",lambda:document(pdf))
    button(7,0,"Copy letter text",lambda:copy(txt.read_text(encoding="utf-8")) if verified.get() and started else status.set("Verify your account first."))
    button(7,1,"Open folder",lambda:os.startfile(str(cv.parent)))
    label(8,"Work rights: "+(rights or "Not configured"))
    prefs=[]
    for i,(title,key,choices,initial) in enumerate(settings):
        ttk.Label(box,text=title).grid(row=9+i,column=0,sticky="w")
        var=tk.StringVar(value=initial)
        ttk.Combobox(box,textvariable=var,values=(UNSET,)+choices,state="readonly",width=27).grid(row=9+i,column=1,sticky="ew",pady=2)
        prefs.append((key,var,choices))
    def save():
        for key,var,choices in prefs:
            tracker.setting(config,key,var.get() if var.get() in choices else "")
        status.set("Saved locally. Select the matching options yourself on SEEK.")
    button(12,0,"Save answers locally",save,True)
    label(13,"Salary and notice are reusable. Experience applies only to this job title. Check each question before selecting.")
    button(14,0,"Finish later / alert me",lambda:finish("later"))
    button(14,1,"Skip this job",lambda:finish("skipped"))
    button(15,0,"Record confirmed submission",lambda:finish("submitted"),True)
    ttk.Label(box,textvariable=status,wraplength=410,foreground="#15436b").grid(row=16,column=0,columnspan=2,sticky="w",pady=4)
    root.protocol("WM_DELETE_WINDOW",lambda:finish("close"))
    try:
        root.mainloop()
    except (KeyboardInterrupt,EOFError):
        if started: tracker.notify(config,job)
        raise
