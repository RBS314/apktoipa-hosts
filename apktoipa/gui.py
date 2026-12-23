"""Small Tk window around the converter."""
import os
import queue
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, ttk

from . import ConvertError
from .apk import Apk
from .build import convert
from .detect import detect
from .srcbuild import build_src, detect_src


class Window(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("APK to IPA")
        self.geometry("720x520")
        self.minsize(560, 420)
        self.events = queue.Queue()
        self.apk, self.out = tk.StringVar(), tk.StringVar()
        self.fmt, self.url = tk.StringVar(value="tipa"), tk.StringVar()
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="APK or source folder").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=self.apk).grid(row=0, column=1, sticky="ew", padx=8)
        pick_bar = ttk.Frame(f)
        pick_bar.grid(row=0, column=2)
        ttk.Button(pick_bar, text="APK...", command=self.pick, width=7).pack(side="left")
        ttk.Button(pick_bar, text="Folder...", command=self.pick_folder, width=8).pack(side="left", padx=(4, 0))
        ttk.Label(f, text="Save to folder").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=self.out).grid(row=1, column=1, sticky="ew", padx=8)
        ttk.Button(f, text="Browse...", command=self.pick_out).grid(row=1, column=2)
        ttk.Label(f, text="Website (optional)").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=self.url).grid(row=2, column=1, sticky="ew", padx=8)
        ttk.Label(f, text="Fill in only to turn the app into its website.").grid(row=3, column=1, sticky="w", padx=8)
        fm = ttk.Frame(f)
        fm.grid(row=4, column=0, columnspan=3, sticky="w", pady=10)
        for v, t in (("tipa", ".tipa (TrollStore)"), ("ipa", ".ipa (AppSync, Filza)"), ("both", "Both")):
            ttk.Radiobutton(fm, text=t, value=v, variable=self.fmt).pack(side="left", padx=(0, 14))
        bar = ttk.Frame(f)
        bar.grid(row=5, column=0, columnspan=3, sticky="ew")
        self.check_btn = ttk.Button(bar, text="Check", command=lambda: self.start(True))
        self.go_btn = ttk.Button(bar, text="Convert", command=lambda: self.start(False))
        self.check_btn.pack(side="left")
        self.go_btn.pack(side="left", padx=8)
        self.spin = ttk.Progressbar(bar, mode="indeterminate", length=160)
        self.log = tk.Text(f, height=12, wrap="word", state="disabled", font=("Segoe UI", 10))
        self.log.grid(row=6, column=0, columnspan=3, sticky="nsew", pady=(10, 0))
        self.log.tag_config("bad", foreground="#b3261e")
        self.log.tag_config("good", foreground="#1a7f37")
        f.rowconfigure(6, weight=1)
        self.after(100, self.pump)

    def pick(self):
        p = filedialog.askopenfilename(filetypes=[("Android apps", "*.apk *.apks *.apkm *.xapk"), ("All files", "*.*")])
        if p:
            self.apk.set(p)
            if not self.out.get():
                self.out.set(str(Path(p).parent))
            self.start(True)

    def pick_folder(self):
        p = filedialog.askdirectory(title="Choose a folder of web source")
        if p:
            self.apk.set(p)
            if not self.out.get():
                self.out.set(str(Path(p).parent))
            self.start(True)

    def pick_out(self):
        p = filedialog.askdirectory()
        if p:
            self.out.set(p)

    def say(self, text, tag=""):
        self.log.config(state="normal")
        self.log.insert("end", text + "\n", tag)
        self.log.see("end")
        self.log.config(state="disabled")

    def start(self, check):
        path = self.apk.get().strip().strip('"')
        if not (os.path.isfile(path) or os.path.isdir(path)):
            return self.say("Choose an APK file or a source folder first.", "bad")
        out = self.out.get().strip() or str(Path(path).parent)
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")
        for b in (self.check_btn, self.go_btn):
            b.config(state="disabled")
        self.spin.pack(side="left", padx=8)
        self.spin.start(12)
        args = (check, path, out, self.fmt.get(), self.url.get().strip() or None)
        threading.Thread(target=self.work, args=args, daemon=True).start()

    def work(self, check, path, out, fmt, url):
        put = lambda t, tag="": self.events.put((t, tag))
        is_dir = os.path.isdir(path)
        try:
            if check:
                if is_dir:
                    plan = detect_src(path, url)
                    put(f"{plan.data['label']} {plan.data.get('version', '')}".strip())
                    put("Can be built: " + plan.title, "good")
                else:
                    apk = Apk(path)
                    plan = detect(apk, url)
                    put(f"{apk.label} {apk.version}")
                    put(("Can be converted: " if plan.supported else "Can't be converted: ") + plan.title,
                        "good" if plan.supported else "bad")
                put(plan.detail)
                for w in plan.warnings:
                    put("Warning: " + w)
            else:
                os.makedirs(out, exist_ok=True)
                (build_src if is_dir else convert)(path, out, fmt, url, log=put)
                put("Done. Copy the file to your iPhone and open it with TrollStore.", "good")
        except ConvertError as e:
            put(str(e), "bad")
        except Exception:
            put("Unexpected error:\n" + traceback.format_exc(), "bad")
        self.events.put(None)

    def pump(self):
        while not self.events.empty():
            e = self.events.get()
            if e is None:
                self.spin.stop()
                self.spin.pack_forget()
                for b in (self.check_btn, self.go_btn):
                    b.config(state="normal")
            else:
                self.say(*e)
        self.after(100, self.pump)


def run():
    Window().mainloop()
    return 0
