#!/usr/bin/env python3
"""
buzzer_zep.py – timeBuzzer als Stempeluhr: Projekt/Vorgang am Drehrad wählen, Zeiten in eine CSV schreiben.

Ablauf:
  Drücken  -> Popup "Projekt wählen"   (Drehen = blättern, Drücken = bestätigen)
           -> Popup "Vorgang wählen"   (entfällt, wenn das Projekt nur einen Vorgang hat)
           -> Zeiterfassung läuft      (LED grün)
  Drücken  -> Popup fortsetzen / beenden und behalten / beenden und löschen
              (Datum, Von, Bis, Einsatzort und Bemerkung editierbar, gebuchte Zeit groß angezeigt)
           -> beenden und behalten = Zeile in buchungen.csv
  Doppelklick -> Übersicht (Monat / Heute) mit Stunden pro Projekt und Kreisgrafik;
                 Drehen = Ansicht umschalten, Drücken = schließen. Eine laufende Erfassung läuft weiter.
  Hand am Knopf (ohne Drücken, Annäherungssensor) -> bei laufender Erfassung Info-Popup
                 mit Projekt, Vorgang und Dauer; verschwindet, wenn die Hand weggeht.

Aufrufe:
  python buzzer_zep.py            Normalbetrieb
  python buzzer_zep.py --learn    Knopf anlernen (schreibt button in config.json)
  python buzzer_zep.py --listen   rohe MIDI-Events anzeigen (Debug)

Dateien im Skriptordner:
  config.json      Einstellungen
  projects.json    Projekte + Vorgänge für die Auswahl ("hidden": true = ausgeblendet)
  buchungen.csv    gesammelte Buchungen (Excel-tauglich, Trennzeichen ';')
  state.json       laufende Erfassung (übersteht Neustart/Absturz)
  last.json        zuletzt gewähltes Projekt/Vorgang und Ende der letzten Buchung
  budget.json      Plan-/Ist-Stunden je Vorgang aus ZEP (wird bei „An ZEP“ aktualisiert)

Voraussetzungen:  pip install mido python-rtmidi   (+ tkinter für die Popups)
Die originale timeBuzzer-App sollte beendet sein.
"""
import argparse
import csv
import json
import math
import re
import shutil
import os
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import mido

try:
    import knopf                      # VIEWE-Drehknopf mit Display (optional)
except ImportError:
    knopf = None

BASE = Path(__file__).resolve().parent
CONFIG_FILE = BASE / "config.json"
PROJECTS_FILE = BASE / "projects.json"
STATE_FILE = BASE / "state.json"
LAST_FILE = BASE / "last.json"         # zuletzt gewähltes Projekt/Vorgang (Vorauswahl)
BUDGET_FILE = BASE / "budget.json"     # Plan-/Ist-Stunden je Vorgang (aus ZEP, beim Abgleich)
BUDGET_LOW_H = 8                       # Restbudget „knapp“ (gelb): unter 10 % des Plans,
BUDGET_LOW_MAX_H = 40                  # mindestens aber unter 8 h, höchstens ab 40 h
CSV_FILE = BASE / "buchungen.csv"
BACKUP_DIR = BASE / "backup"          # tägliche Sicherungen von buchungen.csv
BACKUP_KEEP = 10                      # Anzahl Sicherungen (config "backup_keep", 0 = aus)
CSV_FIELDS = ["date", "from", "to", "duration_h", "project", "task", "note",
              "project_id", "project_task_id", "activity_id", "billable", "work_location",
              "zep", "zep_ref", "zep_del"]
# ZEP-Abgleich:
#   zep     = Zeitstempel der letzten Übertragung (leer = steht noch an)
#   zep_ref = wie die Buchung in ZEP steht: "JJJJ-MM-TT HH:MM-HH:MM" (zum Wiederfinden)
#   zep_del = "1": lokal gelöscht, in ZEP noch zu löschen (in den Ansichten ausgeblendet)
# Daraus ergibt sich je Zeile: neu (kein zep_ref) · geändert (zep_ref, kein zep) ·
# löschen (zep_del) · erledigt (zep)
ZEP_FIELDS = ("date", "from", "to", "project_id", "project_task_id", "activity_id", "billable",
              "work_location", "note")
# Einsatzort = ZEP-Feld "Arbeitsort" (Kürzel wie in ZEP)
LOCATIONS = [("remote", "Remote"), ("D", "DE – außer Haus")]
FAKT_OPTIONS = [(True, "fakturierbar"), (False, "nicht fakturierbar")]
FAKT_NAMES = dict(FAKT_OPTIONS)
LOCATION_NAMES = {"remote": "remote (erste Tätigkeitsstätte/remote)", "D": "D (Inland außer Haus)"}

MIDI_CHANNEL = 11                      # MIDI-Kanal 12 (mido zählt ab 0)
CC_WHEEL, CC_PROXIMITY = 80, 81        # Drehrad (absolut 0-127, läuft über) / Annäherung
CC_LED_FIRST = 70                      # CC 70-78: links/mitte/rechts je R,G,B (0-127)


# =========================================================================== Hilfen
def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def log(text):
    line = f"[{datetime.now():%H:%M:%S}] {text}"
    if sys.stdout is None:              # ohne Konsole (Windows: pythonw.exe) -> in Logdatei
        try:
            with (BASE / "buzzer.log").open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d} {line}\n")
        except OSError:
            pass
    else:
        print(line, flush=True)


def find_port(names, needle):
    return next((n for n in names if needle.lower() in n.lower()), None)


# =========================================================================== CSV
def read_csv():
    if not CSV_FILE.exists():
        return []
    with CSV_FILE.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f, delimiter=";"))


def backup_csv():
    """Einmal pro Tag vor dem ersten Schreiben: buchungen.csv nach backup/buchungen_JJJJ-MM-TT.csv
    kopieren (= Stand vom Ende des letzten Arbeitstags). Behalten werden die BACKUP_KEEP neuesten
    Sicherungen, also die letzten n Tage mit Änderungen. Ein Fehler hier blockiert nie das Buchen;
    da dann noch keine Datei von heute existiert, wird es beim nächsten Schreiben erneut versucht."""
    if BACKUP_KEEP <= 0 or not CSV_FILE.exists() or CSV_FILE.stat().st_size == 0:
        return
    target = BACKUP_DIR / f"buchungen_{datetime.now():%Y-%m-%d}.csv"
    if target.exists():
        return
    try:
        BACKUP_DIR.mkdir(exist_ok=True)
        tmp = target.with_suffix(".tmp")
        shutil.copy2(CSV_FILE, tmp)
        os.replace(tmp, target)              # nie eine halb geschriebene Sicherung
        log(f"⛁ Sicherung angelegt: backup/{target.name}")
        old = sorted(BACKUP_DIR.glob("buchungen_????-??-??.csv"))
        for f in old[:-BACKUP_KEEP]:
            f.unlink()
            log(f"⛁ Alte Sicherung gelöscht: backup/{f.name}")
    except OSError as err:
        log(f"⚠ Sicherung von buchungen.csv fehlgeschlagen: {err}")


def write_csv(rows):
    backup_csv()
    with CSV_FILE.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


DATE_FORMATS = ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%d/%m/%Y", "%d/%m/%y", "%m/%d/%y")
TIME_FORMATS = ("%H:%M:%S", "%H:%M")


def parse_date(v):
    """Akzeptiert auch das, was Excel/Numbers beim Speichern daraus machen (30.11.26 usw.)."""
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(v.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unbekanntes Datum: {v!r}")


def parse_time(v):
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(v.strip(), fmt).time()
        except ValueError:
            pass
    raise ValueError(f"unbekannte Uhrzeit: {v!r}")


def normalize_row(row):
    """Datum/Uhrzeiten wieder ins Standardformat bringen (2026-11-30 / 09:15:00)."""
    try:
        row["date"] = parse_date(row["date"]).isoformat()
        row["from"] = parse_time(row["from"]).strftime("%H:%M:%S")
        row["to"] = parse_time(row["to"]).strftime("%H:%M:%S")
    except (KeyError, ValueError):
        pass        # unlesbare Zeile unverändert lassen statt sie zu verlieren
    return row


def append_csv(entries, sel):
    rows = [normalize_row(r) for r in read_csv()]
    for p in entries:
        hours = (datetime.strptime(p["to"], "%H:%M:%S")
                 - datetime.strptime(p["from"], "%H:%M:%S")).total_seconds() / 3600
        rows.append(dict(p, duration_h=f"{hours:.2f}".replace(".", ","),
                         project=sel.get("project", ""), task=sel.get("task", ""),
                         billable="ja" if p.get("billable", True) else "nein"))
        log(f"✎ CSV: {p['date']} {p['from'][:5]}–{p['to'][:5]}  {sel.get('project', '')[:40]} / "
            f"{sel.get('task', '')}  {p.get('note', '')}")
    write_csv(rows)


# =========================================================================== Zeitlogik
def floor_dt(dt, minutes):
    step = max(1, int(minutes)) * 60
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight + timedelta(seconds=int((dt - midnight).total_seconds() // step) * step)


def booking_slot(start, end, minutes, last_end=None):
    """Beginn auf das Raster abrunden, Dauer immer auf volle Rasterschritte AUFrunden
    (mindestens ein Schritt). Überschneidet sich der abgerundete Beginn mit der
    vorherigen Buchung, beginnt die neue Buchung direkt an deren Ende."""
    step = timedelta(minutes=max(1, int(minutes)))
    s = floor_dt(start, minutes)
    if last_end and s < last_end <= start + step:
        s = last_end
    n = max(1, -(-(end - start) // step))          # Aufrunden
    return s, s + n * step


def fakt_index(data):
    """Vorgangs-ID -> {Tätigkeit: Code} aus projects.json (Feld "fakt", beim Projektabgleich aus ZEP
    gelesen). Code wie in ZEP: Code % 2 = fakturierbar voreingestellt, Code >= 2 = fest vorgegeben."""
    return {str(t["id"]): t["fakt"] for p in (data or {}).get("projects", [])
            for t in p.get("tasks", []) if t.get("fakt")}


def is_billable(idx, tid, act, fallback=True):
    """Fakturierbarkeit einer Buchung wie ZEP sie voreinstellt. Ohne ZEP-Daten zum Vorgang gilt
    fallback (z. B. die Spalte billable aus der CSV); fehlt nur die Tätigkeit, wie ZEP: fakturierbar."""
    m = idx.get(str(tid))
    if not m:
        return fallback
    code = m.get(str(act))
    return True if code is None else bool(int(code) % 2)


def fakt_code(idx, tid, act):
    """ZEP-Code der Fakturierbarkeit (0–3) oder None, wenn unbekannt. Code >= 2 = fest vorgegeben."""
    m = idx.get(str(tid))
    if not m:
        return None
    code = m.get(str(act))
    return 1 if code is None else int(code)


def fakt_choice(idx, tid, act, fallback=True):
    """Für die Auswahl „Fakturierbarkeit“: (Vorbelegung, fest in ZEP?)."""
    code = fakt_code(idx, tid, act)
    if code is None:
        return fallback, False
    return bool(code % 2), code >= 2


def row_billable(idx, raw):
    """Fakturierbarkeit einer CSV-Zeile: fest in ZEP -> ZEP-Wert, sonst die für die Buchung gewählte
    Einstellung (Spalte billable), ohne Eintrag die ZEP-Voreinstellung."""
    csv_val = (raw.get("billable") or "").strip().lower()
    code = fakt_code(idx, raw.get("project_task_id"), raw.get("activity_id"))
    if code is not None and (code >= 2 or not csv_val):
        return bool(code % 2)
    return csv_val not in ("nein", "0", "false", "no")


def build_entries(start, end, cfg, note, sel, location=None, data=None):
    b = cfg["booking"]
    act = sel.get("activity_id") or b.get("activity_id") or ""
    default, fixed = fakt_choice(fakt_index(data), sel.get("task_id", ""), act, b.get("billable", True))
    billable = default if fixed or sel.get("billable") is None else bool(sel["billable"])
    entries, cur = [], start
    while cur < end:
        nxt = (cur + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        seg_end = min(end, nxt)
        p = {
            "date": cur.strftime("%Y-%m-%d"),
            "from": cur.strftime("%H:%M:%S"),
            "to": "23:59:59" if seg_end == nxt else seg_end.strftime("%H:%M:%S"),
            "project_id": sel.get("project_id", ""),
            "project_task_id": sel.get("task_id", ""),
            "activity_id": act,
            "billable": billable,
            "work_location": location or b.get("work_location", "remote"),
        }
        if note:
            p["note"] = note
        entries.append(p)
        cur = seg_end
    return entries


# =========================================================================== LED
class Led:
    def __init__(self, port=None):
        self.port = port

    def set(self, r, g, b):
        if not self.port:
            return
        if hasattr(self.port, "set_color"):      # Drehknopf mit Display: Ring am Displayrand
            return self.port.set_color(r, g, b)
        try:
            for seg in range(3):
                for i, v in enumerate((r, g, b)):
                    self.port.send(mido.Message("control_change", channel=MIDI_CHANNEL,
                                                control=CC_LED_FIRST + seg * 3 + i, value=v))
        except Exception:
            pass

    def flash(self, rgb, phases=9, after=(0, 0, 0)):
        """Bestätigungsblinken: abwechselnd an/aus, je 0,15 s (9 Phasen = 1,35 s)."""
        for i in range(phases):
            self.set(*(rgb if i % 2 == 0 else (0, 0, 0)))
            time.sleep(0.15)
        self.set(*after)


GREEN, YELLOW, BLUE, RED, ORANGE, OFF = (0, 127, 0), (127, 90, 0), (0, 0, 127), (127, 0, 0), (127, 50, 0), (0, 0, 0)


# =========================================================================== Popup
TIMEOUT = object()      # Callback-Wert bei Zeitüberschreitung (Esc/Schließen liefert None)


class Picker:
    """Einheitliches Popup: optionaler Info-Block, optionales Textfeld, Auswahlliste.
    Bedienung per Drehrad (move) und Knopf (confirm); Maus/Tastatur gehen auch:
    Pfeiltasten, Enter, Doppelklick, Esc."""

    FONT = ("Helvetica", 15)
    FONT_SMALL = ("Helvetica", 13)
    FONT_TITLE = ("Helvetica", 19, "bold")
    ACCENT = "#2e7d32"

    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.root = tk, ttk, root
        self.win = self.tree = self.entry = None
        self.items, self.callback, self.last_activity = [], None, 0.0
        self.entry_text = ""
        self.badge, self.row_level = None, {}
        self.bubble, self.cols = None, ()
        st = ttk.Style(root)
        st.theme_use("clam")
        st.configure("Picker.Treeview", font=self.FONT, rowheight=44, borderwidth=0,
                     background="#ffffff", fieldbackground="#ffffff", foreground="#1b1b1b")
        st.map("Picker.Treeview", background=[("selected", self.ACCENT)],
               foreground=[("selected", "#ffffff")])
        st.layout("Picker.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])

    def is_open(self):
        return self.win is not None

    def open(self, title, items, preselect, callback, info=None, entry=None, subtitle=None,
             on_toggle=None, fields=None, validate=None, on_fields=None, error_items=None, note_warn=None,
             geo_key=None, visual=None, badge=None, warn=None, bubble=None):
        """items: Liste (Spalten, Wert); Spalten = str oder (links, rechts).
        info: Liste (Bezeichnung, Text) für den Übersichtsblock.
        entry: Vorbelegung für ein Textfeld (None = kein Textfeld).
        Optional 3. Element je Eintrag: True/False = Checkbox an/aus (aus = ausgeblendet),
        on_toggle(wert, neuer_zustand) -> neue items-Liste (Checkbox per Maus umgeschaltet).
        fields: Liste (Schlüssel, Bezeichnung, Vorbelegung, Breite) für editierbare Felder;
        validate(werte) -> Fehlertext oder None (geprüft beim Bestätigen, außer Abbrechen/Esc);
        on_fields(werte) wird bei jeder Eingabe aufgerufen (z. B. um Texte zu aktualisieren).
        error_items: Optionen, die statt items angezeigt werden, solange die Eingabe ungültig ist
        (ihre Werte werden ohne Prüfung bestätigt).
        geo_key: unter diesem Namen Größe/Position merken (None = immer zentriert, Standardgröße).
        badge(wert) -> (text, stufe) oder None: rechte Spalte, z. B. Restbudget; stufe 'over' = rot,
        'low' = gelb (nicht in der markierten Zeile, damit sie lesbar bleibt).
        bubble(wert) -> True/False/None: Faktura-Bubble (grünes „€“ / graues „kein €“)."""
        tk = self.tk
        self.close()
        self.badge = badge
        self.bubble = bubble
        w = tk.Toplevel(self.root, bg="#f6f7f6")
        w.title("timeBuzzer")
        w.attributes("-topmost", True)
        pad = dict(padx=22)

        self.title_lbl = tk.Label(w, text=title, font=self.FONT_TITLE, bg="#f6f7f6", anchor="w")
        self.title_lbl.pack(fill="x", pady=(18, 2), **pad)
        if subtitle:
            tk.Label(w, text=subtitle, font=self.FONT_SMALL, fg="#5f6b5f", bg="#f6f7f6",
                     anchor="w", justify="left").pack(fill="x", pady=(0, 6), **pad)

        if warn:                                 # (Text, 'over'|'low'): roter bzw. gelber Hinweis
            text, lvl = warn
            bg, fg, bd = ("#ffebee", "#c62828", "#ef9a9a") if lvl == "over" else ("#fff8e1", "#8a5a00", "#ffca28")
            box = tk.Frame(w, bg=bg, highlightthickness=2, highlightbackground=bd)
            tk.Label(box, text=text, font=(self.FONT[0], 13, "bold"), fg=fg, bg=bg, anchor="w",
                     justify="left").pack(fill="x", padx=12, pady=6)
            box.pack(fill="x", pady=(6, 4), **pad)
        if info:
            info_box(w, info).pack(fill="x", pady=(8, 6), **pad)
        if visual:                               # z. B. gebuchte Zeit im Beenden-Popup
            visual(w).pack(fill="x", pady=(2, 6), **pad)

        self.fields, self.validate, self.on_fields, self.field_values = {}, validate, on_fields, {}
        self.choices, self.choice_btns = {}, {}
        self.normal_items, self.error_items = items, error_items
        self.error_mode, self.error_job = False, None
        if fields:
            box = tk.Frame(w, bg="#ffffff", highlightthickness=1, highlightbackground="#dfe3df")
            box.pack(fill="x", pady=(2, 6), **pad)
            self.choices, self.choice_btns = {}, {}
            text_fields = [f for f in fields if len(f) < 5]
            crow = None
            for f in fields:
                if len(f) < 5:
                    continue
                # Auswahl als Schaltflächen; mehrere Auswahlen nebeneinander in der zweiten Zeile
                key, label, default, _, options = f[:5]
                hint = f[5] if len(f) > 5 else ""
                if crow is None:
                    tk.Label(box, text=label, font=self.FONT_SMALL, fg="#5f6b5f", bg="#ffffff").grid(
                        row=1, column=0, sticky="w", padx=(14, 8), pady=(0, 10))
                    crow = tk.Frame(box, bg="#ffffff")
                    # eine leere Spalte rechts nimmt die Überbreite auf -> Von/Bis bleiben dicht beieinander
                    crow.grid(row=1, column=1, columnspan=2 * len(text_fields) + 1, sticky="w", pady=(0, 10))
                    box.columnconfigure(2 * len(text_fields), weight=1)
                else:
                    tk.Label(crow, text=label, font=self.FONT_SMALL, fg="#5f6b5f", bg="#ffffff").pack(
                        side="left", padx=(22, 8))
                bar = tk.Frame(crow, bg="#ffffff")
                bar.pack(side="left")
                if hint:
                    tk.Label(crow, text=hint, font=self.FONT_SMALL, fg="#8a948a", bg="#ffffff").pack(
                        side="left", padx=(2, 0))
                self.choices[key], self.choice_btns[key] = default, {}
                for val, text in options:
                    btn = tk.Label(bar, text=f"  {text}  ", font=self.FONT_SMALL, padx=10, pady=5,
                                   cursor="hand2")
                    btn.pack(side="left", padx=(0, 6))
                    btn.bind("<Button-1>", lambda ev, k=key, v=val: self.set_choice(k, v))
                    self.choice_btns[key][val] = btn
                self._style_choice(key)
            for c, (key, label, default, width) in enumerate(text_fields):
                tk.Label(box, text=label, font=self.FONT_SMALL, fg="#5f6b5f", bg="#ffffff").grid(
                    row=0, column=2 * c, sticky="w", padx=(14, 8), pady=10)
                e = tk.Entry(box, font=self.FONT, width=width, relief="flat", justify="center",
                             highlightthickness=1, highlightbackground="#cfd5cf",
                             highlightcolor=self.ACCENT)
                e.insert(0, default)
                e.grid(row=0, column=2 * c + 1, sticky="w", ipady=5, padx=(0, 10), pady=10)
                e.bind("<Return>", lambda ev: self.confirm())
                e.bind("<KeyRelease>", lambda ev: self._fields_changed())
                self.fields[key] = e
            self.field_error = tk.Label(box, text="", font=self.FONT_SMALL, fg="#c62828",
                                        bg="#ffffff", anchor="w")
            self.field_error.grid(row=2, column=0, columnspan=2 * len(fields), sticky="w",
                                  padx=14, pady=(0, 8))
            self.field_error.grid_remove()        # nur sichtbar, wenn es einen Fehler gibt

        self.entry = None
        if entry is not None:
            tk.Label(w, text="Bemerkung", font=self.FONT_SMALL, fg="#5f6b5f", bg="#f6f7f6",
                     anchor="w").pack(fill="x", pady=(8, 2), **pad)
            e = tk.Entry(w, font=self.FONT, relief="flat", highlightthickness=1,
                         highlightbackground="#cfd5cf", highlightcolor=self.ACCENT)
            e.insert(0, entry)
            e.pack(fill="x", ipady=7, pady=(0, 6), **pad)
            e.bind("<Return>", lambda ev: self.confirm())
            e.bind("<Key>", lambda ev: self.touch())
            self.entry = e
            if note_warn:                        # gelber Hinweis, solange die Bemerkung leer ist
                yb, yfg = "#fff8e1", "#8a5a00"
                warn = tk.Frame(w, bg=yb, highlightthickness=2, highlightbackground="#ffca28")
                tk.Label(warn, text="⚠  " + note_warn, font=(self.FONT[0], 13, "bold"), fg=yfg, bg=yb,
                         anchor="w").pack(fill="x", padx=12, pady=6)

                def upd(ev=None):
                    if not warn.winfo_exists():
                        return
                    if e.get().strip():
                        warn.pack_forget()
                    elif not warn.winfo_ismapped():
                        warn.pack(fill="x", pady=(0, 6), after=e, **pad)
                e.bind("<KeyRelease>", upd, add="+")
                e.bind("<<Paste>>", lambda ev: w.after(10, upd), add="+")
                upd()

        frame = tk.Frame(w, bg="#ffffff", highlightthickness=1, highlightbackground="#dfe3df")
        frame.pack(fill="both", expand=True, pady=(8, 4), **pad)
        self.win, self.frame, self.callback, self.on_toggle = w, frame, callback, on_toggle
        self.render(items, preselect)

        hint = "Drehen = auswählen   ·   Drücken = bestätigen   ·   Esc = abbrechen"
        if on_toggle:
            hint += "\nAuge anklicken = ausblenden   ·   durchgestrichenes Auge anklicken = wieder einblenden"
        tk.Label(w, text=hint, font=self.FONT_SMALL, fg="#8a948a", bg="#f6f7f6",
                 justify="center").pack(pady=(4, 16))
        w.bind("<Escape>", lambda ev: self.cancel())
        w.protocol("WM_DELETE_WINDOW", self.cancel)
        w.resizable(True, True)
        w.minsize(520, 240)
        w.update_idletasks()
        self.geo_key = geo_key
        if not (geo_key and restore_geometry(w, geo_key)):
            x = (w.winfo_screenwidth() - w.winfo_reqwidth()) // 2
            y = (w.winfo_screenheight() - w.winfo_reqheight()) // 3
            w.geometry(f"+{x}+{max(20, y)}")
        self.bring_to_front()
        self.reveal()
        w.after(50, self.reveal)               # nochmals, sobald das Fenster wirklich sichtbar ist
        (self.entry or self.tree).focus_set()
        if self.entry:
            w.after(200, lambda: self.entry and self.entry.focus_force())

    def render(self, items, preselect=0, keep_pos=None):
        """(Neu-)Aufbau der Liste: aktive Einträge oben, ausgeblendete grau unter einem Trennstrich."""
        ttk = self.ttk
        for child in self.frame.winfo_children():
            child.destroy()
        self.items = [it if len(it) == 3 else (it[0], it[1], None) for it in items]
        self.has_chk = any(chk is not None for _, _, chk in self.items)
        two_cols = any(isinstance(c, tuple) for c, _, _ in self.items)
        active = [i for i, it in enumerate(self.items) if it[2] is not False]
        hidden = [i for i, it in enumerate(self.items) if it[2] is False]
        order = active + ([None] + hidden if hidden else [])

        cols = (("a", "b") if two_cols else ("b",)) + (("f",) if self.bubble else ()) + \
            (("c",) if self.badge else ())
        self.cols = cols
        rows = min(10, max(2, len(order)))
        # Mit Augen-Symbol: Baumspalte #0 trägt das Bild (Datenspalten können keine Bilder)
        tree = ttk.Treeview(self.frame, columns=cols, show="tree" if self.has_chk else "",
                            selectmode="browse", style="Picker.Treeview", height=rows)
        if self.has_chk:
            self.load_eye_icons()
            tree.column("#0", width=52, minwidth=52, stretch=False, anchor="center")
        if two_cols:
            tree.column("a", width=185, minwidth=120, stretch=False, anchor="w")
        tree.column("b", width=720, minwidth=200 if self.badge else 300, stretch=True, anchor="w")
        if self.bubble:                          # schmale Spalte für die Faktura-Bubble
            tree.column("f", width=72, minwidth=72, stretch=False, anchor="center")
        if self.badge:                           # Spalte für die Budget-Kästchen (Breite nach Text)
            import tkinter.font as tkfont
            fnt = tkfont.Font(root=self.root, font=self.FONT_PILL)
            texts = [b[0] for b in (self.badge(v) for _, v, _ in self.items if isinstance(v, dict)) if b]
            bw = max([fnt.measure(t) for t in texts] + [fnt.measure("00 von 00 h")]) + 40
            tree.column("c", width=bw, minwidth=bw, stretch=False, anchor="e")
        tree.tag_configure("odd", background="#f4f7f4")
        tree.tag_configure("action", foreground="#5f6b5f")
        tree.tag_configure("off", foreground="#b3bab3")
        tree.tag_configure("sep", foreground="#9aa39a", background="#ffffff")

        self.order, self.row_item, self.row_level, self.row_fakt = [], {}, {}, {}
        for n, i in enumerate(order):
            iid = f"r{n}"
            if i is None:
                vals = (("",) if two_cols else ()) + ("──────────  ausgeblendet  ──────────",) + \
                       (("",) if self.bubble else ()) + (("",) if self.badge else ())
                tree.insert("", "end", iid=iid, values=vals, tags=["sep"])
                self.order.append(iid)
                continue
            c, v, chk = self.items[i]
            if two_cols:
                main = ("  " + c[0], c[1]) if isinstance(c, tuple) else ("", "  " + c)
            else:
                main = ("  " + c,)
            bdg = self.badge(v) if self.badge and isinstance(v, dict) else None
            if self.bubble:
                main += ("",)                    # Inhalt = Bubble darüber (siehe place_pills)
                fb = self.bubble(v) if isinstance(v, dict) else None
                if fb is not None:
                    self.row_fakt[iid] = fb
            if self.badge:
                main += ("",)                    # Inhalt = farbiges Kästchen darüber (siehe place_pills)
            icon = {True: self.eye_on, False: self.eye_off}.get(chk) if self.has_chk else None
            tags = ["odd"] if n % 2 else []
            if chk is False:
                tags.append("off")
            elif not isinstance(v, dict):
                tags.append("action")
            if bdg:
                self.row_level[iid] = (bdg[0], "off" if chk is False else bdg[1])
            if icon is not None:
                tree.insert("", "end", iid=iid, values=main, tags=tags, image=icon)
            else:
                tree.insert("", "end", iid=iid, values=main, tags=tags)
            self.order.append(iid)
            self.row_item[iid] = i

        vsb = ttk.Scrollbar(self.frame, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(self.frame, orient="horizontal", command=tree.xview)
        # Budget: kleine farbige Kästchen über der Spalte c (Treeview kann Zellen nicht einzeln färben)
        self.pills = {}
        for iid, (text, lvl) in self.row_level.items():
            bg, fg = self.PILL_COLORS[lvl]
            lab = self.tk.Label(tree, text=text, font=self.FONT_PILL, bg=bg, fg=fg, padx=8, pady=1)
            lab.bind("<Button-1>", lambda ev, iid=iid: self._pill_click(iid, False))
            lab.bind("<Double-1>", lambda ev, iid=iid: self._pill_click(iid, True))
            self.pills[iid] = lab
        self.fakt_pills = {}
        for iid, fb in self.row_fakt.items():
            lab = fakt_pill(tree, fb)
            lab.bind("<Button-1>", lambda ev, iid=iid: self._pill_click(iid, False))
            lab.bind("<Double-1>", lambda ev, iid=iid: self._pill_click(iid, True))
            self.fakt_pills[iid] = lab

        def ysc(*a):
            vsb.set(*a)
            self.place_pills()

        def xsc(*a):
            hsb.set(*a)
            self.place_pills()
        tree.configure(yscrollcommand=ysc, xscrollcommand=xsc)
        tree.grid(row=0, column=0, sticky="nsew")
        if len(order) > rows:
            vsb.grid(row=0, column=1, sticky="ns")
        longest = max(len(c if isinstance(c, str) else c[1]) for c, _, _ in self.items)
        if two_cols or longest > (45 if self.badge else 60):
            hsb.grid(row=1, column=0, sticky="ew")
        self.frame.rowconfigure(0, weight=1)
        self.frame.columnconfigure(0, weight=1)

        if self.badge or self.bubble:            # Textspalte = Restbreite, rechte Spalten bleiben sichtbar
            def fit(ev=None, tree=tree):
                w = tree.winfo_width()
                if w > 1:
                    used = sum(int(tree.column(c, "width")) for c in ("#0",) + cols if c != "b") \
                        if self.has_chk else sum(int(tree.column(c, "width")) for c in cols if c != "b")
                    tree.column("b", width=max(200, w - used - 4))
                tree.after_idle(self.place_pills)
            tree.bind("<Configure>", fit, add="+")
        tree.bind("<Button-1>", self.on_click)
        tree.bind("<Double-1>", self.on_double)
        tree.bind("<Return>", lambda ev: self.confirm())
        tree.bind("<Up>", lambda ev: (self.move(-1), "break")[1])
        tree.bind("<Down>", lambda ev: (self.move(1), "break")[1])
        for target in (tree, self.win):       # direkt am Baum (verhindert doppeltes Scrollen
            attach_scroll(target, lambda n: tree.yview_scroll(n, "units"),   # durch Tk-Standard)
                          lambda n: tree.xview_scroll(n, "units"), touch_px=22)   # + ganzes Fenster
        self.tree = tree
        if keep_pos is not None:
            self.select_pos(keep_pos)
        else:
            self.select(preselect)

    FONT_PILL = ("Helvetica", 12)
    PILL_COLORS = {"ok": ("#e8f5e9", "#2e7d32"), "low": ("#fff3c4", "#8a5a00"),
                   "over": ("#ffebee", "#c62828"), "off": ("#f0f2f0", "#b3bab3")}

    def place_pills(self):
        """Budget-Kästchen an die sichtbaren Zeilen der Spalte c setzen (nach Scrollen/Größe)."""
        tree = self.tree
        if tree is None or not tree.winfo_exists():
            return
        for iid, lab in getattr(self, "fakt_pills", {}).items():     # Faktura-Bubble mittig in Spalte f
            bb = tree.bbox(iid, "f")
            if not bb:
                lab.place_forget()
                continue
            x, y, w, h = bb
            lab.place(x=x + (w - lab.winfo_reqwidth()) // 2, y=y + (h - lab.winfo_reqheight()) // 2)
        for iid, lab in getattr(self, "pills", {}).items():
            bb = tree.bbox(iid, "c")
            if not bb:
                lab.place_forget()
                continue
            x, y, w, h = bb
            lab.place(x=x + w - lab.winfo_reqwidth() - 12, y=y + (h - lab.winfo_reqheight()) // 2)

    def _pill_click(self, iid, double):
        if self.selectable(iid):
            self._select_iid(iid)
            if double:
                self.confirm()
        return "break"

    def reveal(self):
        """Liste ganz oben beginnen lassen und nur so weit scrollen, dass die Auswahl gerade
        sichtbar wird. (Vor dem Anzeigen kennt die Liste ihre Höhe nicht und würde die Auswahl
        sonst an den oberen Rand scrollen.)"""
        if not self.tree:
            return
        self.tree.update_idletasks()
        self.tree.yview_moveto(0)
        sel = self.tree.selection()
        if sel:
            self.tree.see(sel[0])
        self.place_pills()

    # Auge (eingeblendet) / durchgestrichenes Auge (ausgeblendet), 28x18 PNG
    EYE_ON = "iVBORw0KGgoAAAANSUhEUgAAABwAAAASCAYAAABIB77kAAADDklEQVR4nL1VQWskRRT+XnVVjzPx4MXAnteDiiI6sAfB1GYynWQTh12EwZOQBf0HGg8i5Ry8uDnsXWEFTzIguySzSaYnDbUBDwujiKIe3LMQLx6SHqerp56H6dZxYXdAlryiLlXfq++979WrAuaYMUZoreU8nNZaGmPEPBw9jggAOp2OL9fW19efzVV+0XuvAEAI4aSTDw4ODv54nN88QtJaB9baHACaV5svCy/e8fAtQeL5MAz/9WIgyzJ49r8KiF0v/FeDO4MfAaDdbgfdbtdPUY8gNMaIMrLGeuPFQAWfKaU2QUA2zh4wOCGm7xk8njpThYlfJVAjrIQXwYBzrjdxk+3kIPn54TP/Q1hENImiaIGr/KEK1Mcud2Ni+pyYvuj3+j88Sn4AWN1cfYWJ32Xi95RUFefcJzSmnTiOz8qz/yEsF/Sqfi58Kvy6Wq2+NkpHt0QmPjo8PPx9Jjheaa1cDSjYAIAJT+4e7R7dKfcAYG1t7YIP/afVWvX6aDT6Lvsre9v27W8lB5UpLzWXXqg+Xf0WjGe899fj3fhLYHr7AMBam69srtwIK+H7zNOyEBGycbZz1Dv6YBYHAFEr2hJC3ALhz9Hp6PV7g3u/GGMEAaDmleZLsiIHDBbOubeSXnKstZbWWt9ut6nb7U6iN6MrMpR3XebyWSlVqGSe5RvxXrxfZMFaa2GtzRubjTeUUt8QyOfjvDnYH/wkABAEbjJzkJ6ll5Jeclyv11URqT85OaFCvmtglMWXxQQYfsKTawBQYL21Nq/X6yrpJcfpWXqJmQMI3ARAwhgDno65Tft/jcGCwTDGQHQ6HQ4QbAsSrrZQu7+8sbw0HA5dUROxuLjIABBQcBuEMqi8mABBBBTcBoACK7TWcjgcuuWN5aXaQu2+IOECBNudToeFMYb6vf4wPU0vA5ChCm3UirZmJdVay3gv3s/G2Y4KlZRKSqmkVKGS2Tjbiffifa21nJU0akVboQotAJmeppf7vf7QGEPn3xalzufa+KWd69M2Y+f3eD+cLfDkv6e59qQ/4L8BVa8mgRO1g94AAAAASUVORK5CYII="
    EYE_OFF = "iVBORw0KGgoAAAANSUhEUgAAABwAAAASCAYAAABIB77kAAAFVklEQVR4nIVVa2xTZRh+vnNO13Zb27Xb2i0TEoMJwkTQH8RgMq0xwQ3mGKNnG7sAwmz8IRJ/gJfoOcdEvMQY0B+mGRHYhbHTTlYHAxKTMyESQ4iCKEjiYgLu0q679L6uPefzByvZxu358yVf3vf9vud9nycv8BhQShlFUbjHxQmCwMyfXPb0nfbt9lzx6BbGPbRQtgAhRAOgAYA8KBfroV8xp87pACCHzUnroBuuqqqakCRJUxSFczqdmfYT7Y5CS+H39hJ7lfqfmgDQI8syy/O8Sh7AiIhDIis5pQwAyGfkNTqia8lomWqO5Z42W8yL4sPhMBjC/JtOpQ+4alze7h+6X8oz5nVaC63LxsfHD+WoOdLVq1cjkiRRAHQRQ0EQmHlGmc7+ztVGnfHL/Pz8TQAQCUeGU2qqfXJi8nfK0BTRiAYCDgQVLMuGwzR8rsff86Ypz+RRVVUNjAca6l+v711K6B7DLOWOjo683KLcA0aD8aNkIpkiIO3gcKTutbprDx0gAN+A75siR9HbM1Mzw7FIbFsOcm5Pp6cZd5M7lK1978HsRXtH+1NFRUW9xY7i54OB4FFK6Id1lXVj2VYTQqjcL2/KN+dvj0ajf9XX1B/slDtX5pnyjtnt9hcCgYB/dnp2j86s03Msd5uA3AiFQrVtrW3/3JuhQAVGIpLW3tO+ymFzXAJBwWxydhdfwx8DgKxCnU5nRvbLn5UtK3svGAj+kkwleYYya/RGfY/JZLJOTU19wlfzAgCcP38+L5wKN+v1+u8ISDgwFdjQ1th2U6ACQyilxNvvfSbXnPsTKJhoNLq1sbbxoqIo3NDQkFZeXk54nlflfvn10idK/cGJoFRXWSf29vfutVgth1OzqWQykaxvqG0YoJQyoihCkiQNALp8XRUFBQV9INASkcSrri2uPxlRFAlYHNJUjR0dHV3fWNt40ePx6JxOZyabOD/tl4PBYHNdZZ3oPe3tLltWdjiZSP4xOTW5sqG2YUBRFI4QomVzPB6Prnlb84XR0dH1mqqxYHFIFEXCiKJ41w6gjMFguE8MPM+riqJwfA3/bjgcvnDq7KlrpaWl28fGxk7UVtautVgsFbJf/trpdGZkWWaX5hsMBlBQBgBEUQQDgILBfpZl0zab7XKXr6vC7XanszahlDJOpzNz8tTJ6kJb4S1jrvHZkTsj77g2u5r6zvaJdru9CxRDC62lKArndrvTXb6uCpvNdpll2TQY7AdAiSAIjCRJ2vGe46usNuslCmpJpVJvWfSWro0bN8YBQB6QJZvN9nE0Gp1OJVONGtGuG/VG2e6wvzhyZ+RzvoZ/f6G4AED2yzsNRsNRUMxMT01v2NG446YgCMyDbHGKgq7OqJnl6Ug6ZbAajjgcjppgMPhrPBrf2cK33Or1935gMpnKY5HYCX4LfyZrGQDoO9tXSij51O6w75oITPwWCoXqF9liqfE93Z4iq86qzWFueb4531dgK1gRCoS+3Va9be+jjN93rm8tMthDQdtyc3P1iURCTEwlvmptbY3fZ/ylkH+U6/V6fTfLsmw0HnXHabzHmmM9qKqqBRQXQJGhDGWIRvQatOcYwrxitphXAEAsFjuTTCf3t2xpuZGd6UK1Zx8kgiCQdevWmefYOaGkpGTf9OT0nXgy3tK0telnr9/r0ul1X2hUe9JisSz6XCQcQUbN/M0x3ECapjv5Tfx1AJCpzLrg0rKtzoKbbyfD87za6++tLCsr2xccDw5OhiffaNveFphfOV4A3sHBweLYTGzRekojPcxv5icWqhQAeHK3hY+E54pH5zvt271wiS4s8igoisJRSh8b9z8vBrI0jsvnpwAAAABJRU5ErkJggg=="

    EYE_SEL = "iVBORw0KGgoAAAANSUhEUgAAABwAAAASCAYAAABIB77kAAABbUlEQVR4nMWVv04CQRDGvz0gFtQWlEQaTAgx1FDYEQtegaewNbGEkorGt7DENzB2UvEABBNaDMGfzSwOJ3Ik4rnJZu9mvvnmz+7sShkDSIDiEbgikGThwiFHkhRC+HCyc0kXkkomWkuahRAWh+yyIg0+I6ABDIApP4+pYRrOrgB8S2hHACQxMuBS0kDSjalnkp4kvUh6N9mZpCtJ15a5JD1Kug0hvKY505kVbC0D9xb5ChgBzSMq0zTsymzvgLLn3uesBjybwQNQcZhgaw8Y2+x5nX1XzBbjqu04jZsM1IGlAfuOoBj3FBju2b9hGmf/fdMvgfrWlx2SBjAHFkDbESQu+64RrFMToBuzwLUR0DbOufkIsc8mwBtQNWDJZ2jrGNg4J9H5Bhh7rOcAqsY9ARLfqJlN+4vxxW0lbbmSdmK0Jyhpx5W0tS2pKfM5NDEyW/++LRwwl8b/v6vNl468Lu90tlIOz9M+x5zwAf4ENlUclLyXIucAAAAASUVORK5CYII="   # weiß, für die markierte (grüne) Zeile

    def load_eye_icons(self):
        if not hasattr(self, "eye_on"):
            self.eye_on = self.tk.PhotoImage(data=self.EYE_ON, master=self.root)
            self.eye_off = self.tk.PhotoImage(data=self.EYE_OFF, master=self.root)
            self.eye_sel = self.tk.PhotoImage(data=self.EYE_SEL, master=self.root)

    def selectable(self, iid):
        return iid in self.row_item and self.items[self.row_item[iid]][2] is not False

    def on_click(self, ev):
        iid = self.tree.identify_row(ev.y)
        if iid not in self.row_item:
            return "break"
        i = self.row_item[iid]
        _, value, chk = self.items[i]
        if (self.has_chk and self.on_toggle and chk is not None
                and self.tree.identify_column(ev.x) == "#0"):
            pos = self.order.index(self.tree.selection()[0]) if self.tree.selection() else 0
            top = self.tree.yview()[0]                 # Scrollposition merken
            cur_value = self.items[self.current()][1]
            new_items = self.on_toggle(value, not chk)
            norm = [it if len(it) == 3 else (*it, None) for it in new_items]
            # eingeblendet -> genau diesen Eintrag markieren; ausgeblendet -> Auswahl behalten
            target = value if not chk else cur_value
            keep = next((n for n, it in enumerate(norm) if it[1] is target and it[2] is not False), None)
            self.render(new_items, keep if keep is not None else 0,
                        keep_pos=None if keep is not None else pos)
            self.tree.update_idletasks()
            self.tree.yview_moveto(top)                # Liste nicht an den Anfang springen lassen
            if self.tree.selection():
                self.tree.see(self.tree.selection()[0])
            return "break"
        if chk is False:
            return "break"
        self.select(i)
        return "break"

    def on_double(self, ev):
        iid = self.tree.identify_row(ev.y)
        if (self.selectable(iid) and self.tree.identify_column(ev.x) != "#0"
                or self.selectable(iid) and not self.has_chk):
            self.select(self.row_item[iid])
            self.confirm()
        return "break"

    def bring_to_front(self):
        bring_to_front(self.win)

    def touch(self):
        self.last_activity = time.monotonic()

    def current(self):
        sel = self.tree.selection()
        return self.row_item.get(sel[0], 0) if sel else 0

    def _select_iid(self, iid):
        if self.has_chk:                        # Auge in der markierten Zeile weiß, sonst grau
            for old in self.tree.selection():
                if self.items[self.row_item.get(old, 0)][2] is True:
                    self.tree.item(old, image=self.eye_on)
            if iid in self.row_item and self.items[self.row_item[iid]][2] is True:
                self.tree.item(iid, image=self.eye_sel)
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)
        self.touch()

    def select(self, idx):
        """idx = Index in items; fällt auf den ersten auswählbaren Eintrag zurück."""
        iid = next((k for k, v in self.row_item.items() if v == idx), None)
        if not self.selectable(iid):
            iid = next((k for k in self.order if self.selectable(k)), None)
        if iid:
            self._select_iid(iid)

    def select_pos(self, pos):
        """Nächstgelegenen auswählbaren Eintrag zur Anzeigeposition pos wählen."""
        cands = [n for n, k in enumerate(self.order) if self.selectable(k)]
        if cands:
            self._select_iid(self.order[min(cands, key=lambda n: abs(n - pos))])

    def move(self, delta):
        if not self.is_open():
            return
        sel = self.tree.selection()
        pos = self.order.index(sel[0]) if sel else 0
        step = 1 if delta > 0 else -1
        for _ in range(abs(delta)):
            nxt = pos + step
            while 0 <= nxt < len(self.order) and not self.selectable(self.order[nxt]):
                nxt += step
            if not (0 <= nxt < len(self.order)):
                break
            pos = nxt
        self._select_iid(self.order[pos])

    def values(self):
        vals = {k: e.get().strip() for k, e in self.fields.items()}
        vals.update(getattr(self, "choices", {}))
        return vals

    def set_choice(self, key, value):
        self.choices[key] = value
        self._style_choice(key)
        self._fields_changed()

    def _style_choice(self, key):
        for val, btn in self.choice_btns[key].items():
            on = val == self.choices[key]
            btn.configure(bg=self.ACCENT if on else "#e4e8e4", fg="#ffffff" if on else "#3b443b")

    def _fields_changed(self):
        self.touch()
        err = self.validate(self.values()) if self.validate else None
        self.show_field_error(err)
        if self.error_job is not None:
            self.root.after_cancel(self.error_job)
            self.error_job = None
        if err:
            # kurz warten, damit die Liste beim Tippen (z. B. "08:") nicht ständig umspringt
            if self.error_items and not self.error_mode:
                self.error_job = self.root.after(500, self._enter_error_mode)
            return
        if self.error_mode:                      # Eingabe wieder gültig -> normale Optionen
            self.error_mode = False
            self.render(self.normal_items, 0)
        if self.on_fields:
            self.on_fields(self.values())

    def _enter_error_mode(self):
        self.error_job = None
        if self.is_open() and not self.error_mode:
            self.error_mode = True
            self.render(self.error_items, 0)

    def show_field_error(self, err):
        self.field_error.configure(text=f"⚠  {err}" if err else "")
        if err:
            self.field_error.grid()
        else:
            self.field_error.grid_remove()

    def set_title(self, text):
        if self.is_open():
            self.title_lbl.configure(text=text)

    def set_item_text(self, idx, text):
        """Text eines Listeneintrags ändern, ohne Auswahl/Scrollposition anzutasten."""
        if not self.is_open() or self.error_mode:
            return
        c, v, chk = self.items[idx]
        self.items[idx] = (text, v, chk)
        iid = next(k for k, i in self.row_item.items() if i == idx)
        vals = list(self.tree.item(iid, "values"))
        vals[self.cols.index("b")] = "  " + text
        self.tree.item(iid, values=vals)

    def _finish(self, value):
        if self.error_job is not None:
            self.root.after_cancel(self.error_job)
            self.error_job = None
        # Felder prüfen – außer bei Abbrechen/Esc/Zeitüberschreitung und Fehler-Optionen
        skip = value is None or value is TIMEOUT or any(value == v for _, v, *_ in (self.error_items or []))
        if self.fields and self.validate and not skip:
            err = self.validate(self.values())
            if err:
                self.show_field_error(err)
                return
        self.field_values = self.values() if self.fields else {}
        cb = self.callback
        self.entry_text = self.entry.get().strip() if self.entry else ""
        self.close()
        self.root.update()                     # Fenster wirklich verschwinden lassen ...
        self.root.after(30, lambda: cb(value))  # ... bevor das nächste aufgeht

    def confirm(self):
        if self.is_open():
            self._finish(self.items[self.current()][1])

    def cancel(self):
        if self.is_open():
            self._finish(None)

    def timeout(self):
        if self.is_open():
            self._finish(TIMEOUT)

    def close(self):
        if self.win is not None:
            if getattr(self, "geo_key", None):
                save_geometry(self.win, self.geo_key)
            self.win.destroy()
        self.win = self.tree = self.entry = self.on_toggle = None

    def idle_for(self):
        return time.monotonic() - self.last_activity


FAKT_COLORS = {True: ("#e8f5e9", "#2e7d32"), False: ("#eceeec", "#8a948a")}


def fakt_pill(parent, billable, long=False, size=11):
    """Bubble für die Fakturierbarkeit: grünes „€“ = fakturierbar, graues „kein €“ = nicht
    fakturierbar (long: ausgeschrieben). billable None (unbekannt) -> None."""
    if billable is None:
        return None
    import tkinter as tk
    bg, fg = FAKT_COLORS[billable]
    if long:
        text, font = ("€  fakturierbar", ("Helvetica", size, "bold")) if billable else \
            ("nicht fakturierbar", ("Helvetica", size, "bold"))
    else:
        text, font = ("€" if billable else "kein €"), ("Helvetica", size, "bold")
    return tk.Label(parent, text=text, font=font, bg=bg, fg=fg, padx=7, pady=0)


def _sync_label_class():
    import tkinter as tk

    class SyncLabel(tk.Label):
        """Label, das seinen Hintergrund an den umgebenden Rahmen weitergibt (Tabellenzelle mit
        Bubble: Hover/Markierung färben so die ganze Zelle)."""
        def configure(self, cnf=None, **kw):
            if "bg" in kw:
                self.master.configure(bg=kw["bg"])
            return super().configure(cnf, **kw)
        config = configure
    return SyncLabel


def set_fakt_pill(lab, billable, long=False, size=11):
    """Vorhandene Bubble umstellen (None = ausblenden)."""
    if billable is None:
        lab.configure(text="", bg=lab.master.cget("bg"))
        return
    bg, fg = FAKT_COLORS[billable]
    if long:
        text = "€  fakturierbar" if billable else "nicht fakturierbar"
        font = ("Helvetica", size, "bold")
    else:
        text, font = ("€" if billable else "kein €"), ("Helvetica", size, "bold")
    lab.configure(text=text, font=font, bg=bg, fg=fg)


def info_box(parent, info):
    """Weißer Kasten mit Zeilen (Bezeichnung, Text) – gleicher Stil in allen Popups.
    Text darf ein Tupel (Text, fakturierbar) sein: dann mit Faktura-Bubble dahinter."""
    import tkinter as tk
    box = tk.Frame(parent, bg="#ffffff", highlightthickness=1, highlightbackground="#dfe3df")
    for r, (k, v) in enumerate(info):
        tk.Label(box, text=k, font=Picker.FONT_SMALL, fg="#5f6b5f", bg="#ffffff",
                 anchor="nw").grid(row=r, column=0, sticky="nw", padx=(14, 18), pady=6)
        billable = None
        if isinstance(v, tuple):
            v, billable = v
        cell = tk.Frame(box, bg="#ffffff")
        cell.grid(row=r, column=1, sticky="w", padx=(0, 14), pady=4)
        tk.Label(cell, text=v, font=Picker.FONT, bg="#ffffff", anchor="w", justify="left",
                 wraplength=640).pack(side="left")
        pill = fakt_pill(cell, billable, long=True)
        if pill:
            pill.pack(side="left", padx=(10, 0))
    return box


def fmt_h0(h):
    """Stunden für die Faktura-Spalten: 0 bleibt leer, damit die Tabelle ruhig wirkt."""
    return fmt_h(h) if abs(h) > 0.004 else "–"


def fmt_duration(td):
    secs = max(0, int(td.total_seconds()))
    h, m, sec = secs // 3600, secs % 3600 // 60, secs % 60
    return f"{h} Std. {m} Min." if h else f"{m} Min. {sec} Sek."


class TouchInfo:
    """Reines Info-Popup bei Annäherung/Berührung während einer laufenden Erfassung.
    Keine Auswahl, nimmt keinen Tastaturfokus; Dauer läuft sekündlich mit."""

    BG = "#f6f7f6"

    def __init__(self, root, app):
        self.root, self.app = root, app
        self.win = self.title = None
        self.job = self.close_job = None

    def is_open(self):
        return self.win is not None

    def open(self, auto_close_s=None):
        """auto_close_s: Popup nach so vielen Sekunden von selbst schließen (None = nie)."""
        import tkinter as tk
        st = load_json(STATE_FILE, {})
        if not st.get("start"):
            return
        if self.is_open():
            self.close()
        start, sel = datetime.fromisoformat(st["start"]), st.get("sel", {})
        w = tk.Toplevel(self.root, bg=self.BG)
        w.title("timeBuzzer")
        w.attributes("-topmost", True)
        w.resizable(False, False)
        self.title = tk.Label(w, font=Picker.FONT_TITLE, bg=self.BG, anchor="w")
        self.title.pack(fill="x", padx=22, pady=(18, 2))
        info_box(w, self.app.running_info(sel, start, st.get("note", ""), st.get("location"))).pack(
            fill="x", padx=22, pady=(8, 6))
        tk.Label(w, text="Drücken = beenden / fortsetzen   ·   Doppelklick = Übersicht",
                 font=Picker.FONT_SMALL, fg="#8a948a", bg=self.BG).pack(pady=(6, 16))
        self.win = w
        self.start = start
        self.tick()
        w.update_idletasks()
        x = (w.winfo_screenwidth() - w.winfo_reqwidth()) // 2
        y = (w.winfo_screenheight() - w.winfo_reqheight()) // 3
        w.geometry(f"+{x}+{max(20, y)}")
        w.lift()                                  # nach vorn, aber ohne Fokus zu stehlen
        if auto_close_s:
            self.close_job = self.root.after(int(auto_close_s * 1000), self.close)

    def tick(self):
        if not self.win:
            return
        self.title.configure(text=f"Erfassung läuft – {fmt_duration(datetime.now() - self.start)}")
        self.job = self.root.after(1000, self.tick)

    def close(self):
        for job in (self.job, self.close_job):
            if job is not None:
                self.root.after_cancel(job)
        self.job = self.close_job = None
        if self.win is not None:
            self.win.destroy()
        self.win = None


def time_block(parent, s, e):
    """Gebuchte (gerundete) Zeit groß und deutlich in einem eigenen Block (im Beenden-Popup).
    block.show(s, e) aktualisiert die Anzeige, z. B. nach Änderung von Von/Bis."""
    import tkinter as tk
    # Hellgrün mit dunkler Schrift, damit er sich vom grünen Auswahlbalken darunter abhebt
    bg, fg = "#e8f5e9", "#1b5e20"
    box = tk.Frame(parent, bg=bg, highlightthickness=2, highlightbackground="#a5d6a7")
    tk.Label(box, text="Gebuchte Zeit", font=Picker.FONT_SMALL, fg=fg, bg=bg,
             anchor="w").pack(fill="x", padx=14, pady=(8, 0))
    inner = tk.Frame(box, bg=bg)
    inner.pack(pady=(2, 14))
    span = tk.Label(inner, font=(Picker.FONT[0], 26, "bold"), fg=fg, bg=bg)
    span.pack(side="left", padx=(0, 26))
    dur = tk.Label(inner, font=(Picker.FONT[0], 26), fg=fg, bg=bg)
    dur.pack(side="left")

    def show(s, e):
        span.config(text=f"{s:%H:%M} – {'24:00' if e.time() == datetime.min.time() and e.date() > s.date() else f'{e:%H:%M}'}")
        dur.config(text=fmt_hours(e - s))
    box.show = show
    show(s, e)
    return box


class Tooltip:
    """Kleines Hinweisfenster neben dem Mauszeiger (für Canvas-Elemente)."""

    def __init__(self, widget):
        self.widget, self.win = widget, None
        widget.bind("<Destroy>", lambda ev: self.hide(), add="+")

    def show(self, ev, text):
        import tkinter as tk
        if self.win is None:
            self.win = tk.Toplevel(self.widget)
            self.win.overrideredirect(True)
            try:
                self.win.attributes("-topmost", True)
            except tk.TclError:
                pass
            self.lab = tk.Label(self.win, font=Picker.FONT_SMALL, bg="#fffde7", fg="#1b1b1b",
                                justify="left", anchor="w", padx=10, pady=6, wraplength=420,
                                highlightthickness=1, highlightbackground="#c9c29a")
            self.lab.pack()
        self.lab.configure(text=text)
        self.move(ev)

    def move(self, ev):
        if self.win is None:
            return
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        sw = self.widget.winfo_screenwidth()
        x = min(ev.x_root + 14, sw - w - 4)
        y = ev.y_root - h - 10                   # über dem Mauszeiger (die Zeitleiste liegt unten)
        if y < 0:
            y = ev.y_root + 18
        self.win.geometry(f"+{int(x)}+{int(y)}")

    def hide(self):
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None


def day_timeline(parent, bookings, color_for, running=None, bg="#f6f7f6", day=None, on_click=None):
    """Zeitstrahl eines Tages: jede Buchung als Block in Projektfarbe (mit Projektnummer),
    eine laufende Erfassung hellgrün bis jetzt. Passt sich der Fensterbreite an.
    Maus über einem Block: Tooltip (von–bis, Dauer, Bemerkung); Klick: on_click(buchung)."""
    import tkinter as tk
    blocks = []
    for bk in bookings:
        day0 = datetime.combine(bk["date"], datetime.min.time())
        f = day0 + timedelta(hours=int(bk["from"][:2]), minutes=int(bk["from"][3:5]))
        t = day0 + timedelta(hours=int(bk["to"][:2]), minutes=int(bk["to"][3:5]))
        blocks.append((f, t, color_for(bk["pid"]), split_name(bk["project"])[0] or bk["project"][:12], bk))
    today0 = datetime.combine(day or datetime.now().date(), datetime.min.time())
    times = [x for f, t, *_ in blocks for x in (f, t)]
    if running:
        times += [max(running, today0), datetime.now()]
    lo = min(times + [today0 + timedelta(hours=8)])
    hi = max(times + [today0 + timedelta(hours=17)])
    lo = lo.replace(minute=0, second=0, microsecond=0)
    hi = hi.replace(minute=0, second=0, microsecond=0) + (timedelta(hours=1) if hi.minute or hi.second else timedelta())
    cv = tk.Canvas(parent, height=78, bg=bg, highlightthickness=0)
    tip = Tooltip(cv)
    cv.selected = None                           # angeklickte Buchung (Rahmen)

    def tip_text(bk):
        note = (bk.get("note") or "").strip() or "– ohne Bemerkung –"
        return (f"{bk['from']} – {bk['to']}   ·   {fmt_h(bk['hours'])}\n"
                f"{split_name(bk['project'])[0]}  ·  {bk['task']}\n{note}")

    def draw(ev=None):
        cv.delete("all")
        W = max(300, cv.winfo_width())
        x0, x1 = 2, W - 2
        span = max(1.0, (hi - lo).total_seconds())
        X = lambda dt: x0 + (x1 - x0) * (dt - lo).total_seconds() / span
        top, bh, axis = 6, 38, 52
        cv.create_rectangle(x0, top, x1, top + bh, fill="#e9ece9", outline="")
        for n, (f, t, color, code, bk) in enumerate(blocks):
            a, b = X(f), X(t)
            tag = f"bk{n}"
            sel = cv.selected is bk
            cv.create_rectangle(a, top, b, top + bh, fill=color, tags=(tag, "block"),
                                outline="#1b1b1b" if sel else "#ffffff", width=3 if sel else 1)
            if b - a > 8 * len(code) + 10:
                cv.create_text((a + b) / 2, top + bh / 2, text=code, fill="#ffffff", tags=(tag, "block"),
                               font=(Picker.FONT[0], 11, "bold"))
            cv.tag_bind(tag, "<Enter>", lambda ev, bk=bk: (cv.configure(cursor="hand2"),
                                                          tip.show(ev, tip_text(bk))))
            cv.tag_bind(tag, "<Motion>", tip.move)
            cv.tag_bind(tag, "<Leave>", lambda ev: (cv.configure(cursor=""), tip.hide()))
            if on_click:
                cv.tag_bind(tag, "<Button-1>", lambda ev, bk=bk: click(bk))
        if running:
            a, b = X(max(running, lo)), X(datetime.now())
            cv.create_rectangle(a, top, max(b, a + 3), top + bh, fill="#c8e6c9",
                                outline=Picker.ACCENT, dash=(4, 3))
            if b - a > 60:
                cv.create_text((a + b) / 2, top + bh / 2, text="läuft", fill=Picker.ACCENT,
                               font=(Picker.FONT[0], 11, "bold"))
        cv.create_line(x0, axis, x1, axis, fill="#cfd5cf")
        hours = int((hi - lo).total_seconds() // 3600)
        step = 1 if hours <= 12 else 2
        t = lo
        while t <= hi:
            x = X(t)
            cv.create_line(x, axis, x, axis + 6, fill="#8a948a")
            anchor = "w" if t == lo else "e" if t == hi else "center"
            cv.create_text(x, axis + 16, text=f"{t:%H}:00", anchor=anchor, fill="#5f6b5f",
                           font=Picker.FONT_SMALL)
            t += timedelta(hours=step)
        now = datetime.now()
        if lo <= now <= hi:                              # Markierung „jetzt“
            cv.create_line(X(now), top - 4, X(now), top + bh + 4, fill="#c62828", width=2)

    def click(bk):
        cv.selected = bk
        tip.hide()
        draw()
        on_click(bk)
    cv.bind("<Configure>", draw)
    return cv


def month_bars(parent, month, bookings, billable, target=8.0, bg="#f6f7f6", on_click=None):
    """Monatsübersicht: je Tag ein gestapelter Balken – fakturierbar (grün) unten, nicht
    fakturierbar (gelb) darüber – mit Soll-Linie (8 h). Samstag/Sonntag ohne Buchungen grau in
    Soll-Höhe. Maus über einem Tag: Tooltip; Klick: on_click(datum) (zur Tagesansicht)."""
    import calendar
    import tkinter as tk
    GREEN, YELLOW, WEEKEND, TRACK = "#2e7d32", "#f4c430", "#d6dbd6", "#e9ece9"
    days = calendar.monthrange(month.year, month.month)[1]
    fak, non = [0.0] * (days + 1), [0.0] * (days + 1)
    for bk in bookings:
        if bk["op"] == "delete" or (bk["date"].year, bk["date"].month) != (month.year, month.month):
            continue
        (fak if billable(bk) else non)[bk["date"].day] += bk["hours"]
    top_h = max([target * 1.25] + [fak[d] + non[d] for d in range(1, days + 1)])
    top_h = math.ceil(top_h / 2) * 2                     # Achse auf gerade Stunden
    today = datetime.now().date()
    cv = tk.Canvas(parent, height=200, bg=bg, highlightthickness=0)
    tip = Tooltip(cv)

    def tip_text(d):
        dt = month.replace(day=d)
        f, n = fak[d], non[d]
        if f + n == 0:
            return f"{WEEKDAYS[dt.weekday()]} {dt:%d.%m.}:  keine Buchungen" + \
                ("  (Wochenende)" if dt.weekday() >= 5 else "")
        diff = f - target
        state = "Soll erreicht" + (f", +{fmt_h(diff)}" if diff > 0.004 else "") if diff >= -0.004 \
            else f"{fmt_h(-diff)} unter Soll"
        return (f"{WEEKDAYS[dt.weekday()]} {dt:%d.%m.}\nfakturierbar {fmt_h(f)}   ·   nicht fakturierbar "
                f"{fmt_h(n)}\ngesamt {fmt_h(f + n)}   ·   Faktura: {state}")

    def draw(ev=None):
        cv.delete("all")
        W = max(400, cv.winfo_width())
        left, right, top, bottom = 34, W - 8, 16, 200 - 28
        Y = lambda h: bottom - (bottom - top) * h / top_h
        for h in range(0, int(top_h) + 1, 2):            # Hilfslinien alle 2 h
            cv.create_line(left, Y(h), right, Y(h), fill="#e3e7e3")
            cv.create_text(left - 6, Y(h), text=f"{h}", anchor="e", fill="#8a948a", font=Picker.FONT_SMALL)
        slot = (right - left) / days
        bw = max(4, slot * 0.68)
        for d in range(1, days + 1):
            dt = month.replace(day=d)
            cx = left + slot * (d - 0.5)
            a, b = cx - bw / 2, cx + bw / 2
            tag = f"d{d}"
            f, n = fak[d], non[d]
            weekend = dt.weekday() >= 5
            if f + n == 0:
                fill = WEEKEND if weekend else (TRACK if dt <= today else "")
                if fill:
                    cv.create_rectangle(a, Y(target if weekend else 0.15), b, Y(0), fill=fill,
                                        outline="", tags=(tag,))
                else:                                    # Zukunft: nur dünner Umriss
                    cv.create_rectangle(a, Y(target), b, Y(0), outline="#e3e7e3", tags=(tag,))
            else:
                if f:
                    cv.create_rectangle(a, Y(f), b, Y(0), fill=GREEN, outline="", tags=(tag,))
                if n:
                    cv.create_rectangle(a, Y(f + n), b, Y(f), fill=YELLOW, outline="", tags=(tag,))
            cv.create_text(cx, bottom + 12, text=str(d), tags=(tag,),
                           fill="#b0b8b0" if weekend else "#1b1b1b" if dt == today else "#5f6b5f",
                           font=(Picker.FONT[0], 10, "bold" if dt == today else "normal"))
            # unsichtbare Fläche über die ganze Spalte für Tooltip/Klick
            cv.create_rectangle(cx - slot / 2, top, cx + slot / 2, bottom + 22, fill="", outline="",
                                tags=(tag,))
            cv.tag_bind(tag, "<Enter>", lambda ev, d=d: (cv.configure(cursor="hand2" if on_click else ""),
                                                         tip.show(ev, tip_text(d))))
            cv.tag_bind(tag, "<Motion>", tip.move)
            cv.tag_bind(tag, "<Leave>", lambda ev: (cv.configure(cursor=""), tip.hide()))
            if on_click:
                cv.tag_bind(tag, "<Button-1>", lambda ev, d=d: (tip.hide(), on_click(month.replace(day=d))))
        # Soll-Linie
        cv.create_line(left, Y(target), right, Y(target), fill="#c62828", width=2, dash=(6, 4))
        cv.create_text(right, Y(target) - 8, text=f"Soll {fmt_h(target)}", anchor="e", fill="#c62828",
                       font=(Picker.FONT[0], 10, "bold"))
    cv.bind("<Configure>", draw)
    return cv


def split_name(name):
    """'DE100283 (DE_FACTUR - ...)'  ->  ('DE100283', 'DE_FACTUR - ...')"""
    if " (" in name and name.endswith(")"):
        code, rest = name.split(" (", 1)
        return code, rest[:-1]
    return "", name


def fmt_hours(td):
    return f"{td.total_seconds() / 3600:.2f}".replace(".", ",") + " h"


WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember"]
PALETTE = ["#2e7d32", "#1565c0", "#ef6c00", "#6a1b9a", "#c62828", "#00838f", "#9e9d24",
           "#ad1457", "#4e342e", "#283593", "#558b2f", "#00695c", "#f9a825", "#5d4037",
           "#3949ab", "#d84315", "#7b1fa2", "#0277bd", "#827717", "#37474f"]


def fmt_h(hours):
    return f"{hours:.2f}".replace(".", ",") + " h"


def zep_op(r):
    """Anstehender ZEP-Auftrag einer CSV-Zeile: 'create' · 'update' · 'delete' · None."""
    if (r.get("zep_del") or "").strip():
        return "delete"
    if (r.get("zep") or "").strip():
        return None
    return "update" if (r.get("zep_ref") or "").strip() else "create"


def zep_ref_of(r):
    """ZEP-Stand einer Zeile; für vor dieser Version übertragene Zeilen = aktuelle Zeiten."""
    ref = (r.get("zep_ref") or "").strip()
    if ref or not (r.get("zep") or "").strip():
        return ref
    return f"{norm_date(r['date'])} {r['from'][:5]}-{r['to'][:5]}".replace("23:59", "24:00")


def norm_date(v):
    return parse_date(v).isoformat()


def load_bookings(include_deleted=False):
    """Alle Zeilen aus buchungen.csv als Dicts mit date (date), hours (float) usw.
    Lokal gelöschte, in ZEP noch zu löschende Zeilen nur mit include_deleted.
    Gibt (buchungen, anzahl_unlesbarer_zeilen) zurück."""
    out, bad = [], 0
    for idx, r in enumerate(read_csv()):
        if (r.get("zep_del") or "").strip() and not include_deleted:
            continue
        try:
            d = parse_date(r["date"])
            f = datetime.combine(d, parse_time(r["from"]))
            t = datetime.combine(d, parse_time(r["to"]))
            end_of_day = t.time() >= datetime.strptime("23:59", "%H:%M").time()
            if end_of_day:
                t = datetime.combine(d, datetime.min.time()) + timedelta(days=1)
            hours = max(0.0, (t - f).total_seconds() / 3600)
        except (KeyError, ValueError, AttributeError):
            bad += 1
            continue
        out.append({"date": d, "from": f"{f:%H:%M}", "to": "24:00" if end_of_day else f"{t:%H:%M}",
                    "hours": hours, "project": r.get("project", ""),
                    "pid": str(r.get("project_id") or r.get("project", "")),
                    "task": r.get("task", ""), "note": r.get("note", ""),
                    "zep": (r.get("zep") or "").strip(), "op": zep_op(r), "ref": zep_ref_of(r),
                    "idx": idx, "raw": dict(r)})       # Zeile in buchungen.csv (zum Löschen)
    return out, bad


def find_booking(rows, bk):
    """Index einer Buchung in rows – über Position UND Inhalt. Hat sich die Datei inzwischen
    geändert und die Zeile ist nicht mehr da, gibt es einen Fehler statt einer falschen Zeile."""
    i = bk["idx"]
    if 0 <= i < len(rows) and rows[i] == bk["raw"]:
        return i
    i = next((n for n, r in enumerate(rows) if r == bk["raw"]), None)
    if i is None:
        raise LookupError("Buchung nicht mehr in buchungen.csv gefunden")
    return i


def delete_booking(bk):
    """Buchung löschen. Steht sie schon in ZEP, bleibt sie als „in ZEP löschen“ vorgemerkt
    (ausgeblendet), bis der ZEP-Abgleich sie dort entfernt hat."""
    rows = read_csv()
    i = find_booking(rows, bk)
    ref = zep_ref_of(rows[i])
    if ref:
        rows[i]["zep_ref"], rows[i]["zep_del"], rows[i]["zep"] = ref, "1", ""
    else:
        del rows[i]
    write_csv(rows)


def restore_booking(bk):
    """Vorgemerkte Löschung zurücknehmen. Die Buchung gilt danach als „geändert“, damit ZEP
    sicher wieder zum lokalen Stand passt."""
    rows = read_csv()
    i = find_booking(rows, bk)
    rows[i]["zep_del"], rows[i]["zep"] = "", ""
    write_csv(rows)


def save_booking(row, bk=None):
    """Buchung speichern: bk gesetzt = diese Zeile ersetzen, sonst neue Zeile anhängen."""
    rows = read_csv()
    if bk is None:
        rows.append(row)
    else:
        i = find_booking(rows, bk)
        old = rows[i]
        ref = zep_ref_of(old)
        new = dict(old, **row)
        if ref:                                   # steht schon in ZEP -> als „geändert“ vormerken
            def norm(r):
                return tuple(str(r.get(k) or "").strip() for k in ZEP_FIELDS)
            new["zep_ref"] = ref
            if norm(new) != norm(old):
                new["zep"] = ""
        rows[i] = new
    write_csv(rows)


def hm_to_min(text, end=False):
    """'08:15' -> 495. Als Ende zählen '24:00' und '00:00' als Mitternacht (1440)."""
    t = text.strip()
    if end and t in ("24:00", "24:00:00", "24"):
        return 1440
    if re.fullmatch(r"\d{1,2}", t):                    # „9“ -> 09:00
        t += ":00"
    tm = parse_time(t)
    m = tm.hour * 60 + tm.minute
    return 1440 if end and m == 0 else m


def min_to_hm(m):
    return "24:00" if m >= 1440 else f"{m // 60:02d}:{m % 60:02d}"


def parse_hours(text):
    """Dauer: '1,25' / '1.25' / '1:15' / '1,25 h' -> Stunden als float."""
    t = text.strip().lower().replace(" ", "").rstrip("h")
    if ":" in t:
        h, m = t.split(":", 1)
        val = int(h or 0) + int(m or 0) / 60
    else:
        val = float(t.replace(",", "."))
    if not 0 < val <= 24:
        raise ValueError(text)
    return val


def virtual_screen(w):
    """Gesamtfläche aller Bildschirme (x0, y0, x1, y1). Windows: über die Systemmetriken,
    sonst Hauptbildschirm."""
    if sys.platform == "win32":
        try:
            import ctypes
            gm = ctypes.windll.user32.GetSystemMetrics
            x0, y0, cx, cy = gm(76), gm(77), gm(78), gm(79)
            if cx > 0 and cy > 0:
                return x0, y0, x0 + cx, y0 + cy
        except Exception:
            pass
    return 0, 0, w.winfo_screenwidth(), w.winfo_screenheight()


def _parse_geo(geo):
    m = re.fullmatch(r"(\d+)x(\d+)\+?(-?\d+)\+?(-?\d+)", geo or "")
    return tuple(int(v) for v in m.groups()) if m else None


def is_maximized(w):
    try:
        if w.state() == "zoomed":
            return True
    except Exception:
        pass
    for attr in ("-zoomed", "-fullscreen"):
        try:
            if int(w.attributes(attr)):
                return True
        except Exception:
            pass
    return False


def set_maximized(w, on):
    try:
        w.state("zoomed" if on else "normal")          # Windows, macOS
    except Exception:
        try:
            w.attributes("-zoomed", bool(on))          # Linux/X11
        except Exception:
            pass


def restore_geometry(w, key, default=None):
    """Gespeicherte Größe/Position (last.json: <key>_geometry/_maximized) anwenden.
    Liegt sie nicht mehr sichtbar auf einem Bildschirm, wird mit dieser Größe zentriert.
    Ohne gespeicherten Wert: default=(breite, höhe) zentriert, sonst nichts tun -> False."""
    last = load_json(LAST_FILE, {})
    g = _parse_geo(last.get(f"{key}_geometry"))
    if g is None and default is None:
        return False
    sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
    vx0, vy0, vx1, vy1 = virtual_screen(w)
    width, height, x, y = g if g else (*default, None, None)
    width, height = min(width, vx1 - vx0 - 20), min(height, vy1 - vy0 - 60)
    visible = (x is not None and x < vx1 - 100 and x + width > vx0 + 100
               and vy0 - 10 <= y < vy1 - 100)
    if not visible:
        width, height = min(width, sw - 40), min(height, sh - 80)
        x, y = max(10, (sw - width) // 2), max(20, (sh - height) // 5)
    w.geometry(f"{width}x{height}+{x}+{y}")
    if last.get(f"{key}_maximized"):
        set_maximized(w, True)
    return True


def save_geometry(w, key):
    """Größe/Position merken; im maximierten Zustand nur das Flag (Windows meldet dann -8/-8)."""
    try:
        last = load_json(LAST_FILE, {})
        maximized = is_maximized(w)
        last[f"{key}_maximized"] = maximized
        if not maximized:
            last[f"{key}_geometry"] = w.geometry()
        save_json(LAST_FILE, last)
    except Exception:
        pass


def bring_to_front(win):
    win.lift()
    win.focus_force()
    if sys.platform == "darwin":   # Python-Prozess nach vorn holen, damit Tippen ankommt
        subprocess.Popen(["osascript", "-e", 'tell application "System Events" to set frontmost '
                          f'of (first process whose unix id is {os.getpid()}) to true'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wheel_units(ev):
    """Mausrad-Ereignis in Scroll-Schritte umrechnen (positiv = nach unten)."""
    if getattr(ev, "num", None) == 4:
        return -1
    if getattr(ev, "num", None) == 5:
        return 1
    d = int(ev.delta)
    if abs(d) >= 120:                    # Windows / Tk 9: 120 pro Raste
        return -int(d / 120)
    return -d if d else 0                # macOS (Tk 8.6): kleine Werte pro Raste


def attach_scroll(widget, yscroll, xscroll=None, wheel_factor=1, touch_px=12):
    """Mausrad (auch Shift = waagerecht) und Trackpad (Tk 9: <TouchpadScroll>) an widget binden.
    yscroll/xscroll: Funktionen, die eine Anzahl Schritte scrollen. Bindung auf einem Toplevel
    gilt für alle Elemente darin."""
    import tkinter as tk
    acc = {"x": 0.0, "y": 0.0}

    def wheel(ev):
        n = wheel_units(ev) * wheel_factor
        if bool(getattr(ev, "state", 0) & 0x1) and xscroll:
            xscroll(n)
        else:
            yscroll(n)
        return "break"

    def touchpad(ev):                    # Pixel-Deltas: hohe 16 Bit = x, niedrige 16 Bit = y
        d = int(ev.delta)
        dy = d & 0xFFFF
        dy = dy - 0x10000 if dy & 0x8000 else dy
        dx = (d - dy) >> 16
        acc["y"] -= dy
        acc["x"] -= dx
        for key, fn in (("y", yscroll), ("x", xscroll)):
            steps = int(acc[key] / touch_px)
            if steps and fn:
                fn(steps)
                acc[key] -= steps * touch_px
        return "break"

    widget.bind("<MouseWheel>", wheel)
    widget.bind("<Shift-MouseWheel>", wheel)
    widget.bind("<Button-4>", wheel)
    widget.bind("<Button-5>", wheel)
    try:
        widget.bind("<TouchpadScroll>", touchpad)
    except tk.TclError:                  # Tk < 9 kennt dieses Ereignis nicht
        pass


class ScrollFrame:
    """Rahmen mit senkrechter Scrollleiste: Inhalt kommt in .inner (grid/pack wie gewohnt).
    Die Scrollleiste erscheint nur, wenn der Inhalt höher als der sichtbare Bereich ist."""

    def __init__(self, parent, bg="#ffffff", border="#dfe3df"):
        import tkinter as tk
        from tkinter import ttk
        self.outer = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=border)
        self.canvas = tk.Canvas(self.outer, bg=bg, highlightthickness=0, borderwidth=0,
                                yscrollincrement=20, xscrollincrement=20)
        self.vsb = ttk.Scrollbar(self.outer, orient="vertical", command=self.canvas.yview)
        self.hsb = ttk.Scrollbar(self.outer, orient="horizontal", command=self.canvas.xview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.item = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vsb.set, xscrollcommand=self.hsb.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.outer.rowconfigure(0, weight=1)
        self.outer.columnconfigure(0, weight=1)
        self.inner.bind("<Configure>", lambda e: self._update())
        self.canvas.bind("<Configure>", self._on_canvas)

    def _on_canvas(self, ev):
        self._update()

    def _update(self):
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        rw, rh = self.inner.winfo_reqwidth(), self.inner.winfo_reqheight()
        # Inhalt füllt die Breite; ist er breiter als das Fenster, wird waagerecht gescrollt
        self.canvas.itemconfigure(self.item, width=max(cw, rw))
        self.canvas.configure(scrollregion=(0, 0, max(cw, rw), rh))
        had_vsb = self.vsb.winfo_ismapped()
        if rh > ch > 1:
            self.vsb.grid(row=0, column=1, sticky="ns")
        else:
            self.vsb.grid_remove()
            self.canvas.yview_moveto(0)
        if had_vsb != (rh > ch > 1):
            # Scrollleiste kommt/geht -> Breite ändert sich; Tk passt den Inhalt sonst nicht
            # zuverlässig an (Inhalt ragte dann unter die Scrollleiste)
            self.canvas.after(30, self._refit)
        if rw > cw > 1:
            self.hsb.grid(row=1, column=0, sticky="ew")
        else:
            self.hsb.grid_remove()
            self.canvas.xview_moveto(0)

    def _refit(self):
        cw, rw = self.canvas.winfo_width(), self.inner.winfo_reqwidth()
        w = max(cw, rw)
        self.canvas.itemconfigure(self.item, width=w - 1)
        self.canvas.update_idletasks()
        self.canvas.itemconfigure(self.item, width=w)
        self.canvas.configure(scrollregion=(0, 0, w, self.inner.winfo_reqheight()))

    def yscroll(self, n):
        if self.vsb.winfo_ismapped():
            self.canvas.yview_scroll(n, "units")

    def xscroll(self, n):
        if self.hsb.winfo_ismapped():
            self.canvas.xview_scroll(n, "units")


# =========================================================================== ZEP-Übertrag
ZEP_URL = "https://www.zep-online.de/zepnatuvion/view/index.php"


def zep_profile_dir():
    """Eigenes Browserprofil für ZEP (Anmeldung bleibt erhalten) – bewusst nicht in OneDrive."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path.home() / ".local" / "share"
    return base / "buzzer_zep" / "zep-browser"


def parse_ref(ref):
    """'2026-12-01 10:00-11:30' -> (date, '10:00', '11:30')"""
    d, t = ref.split(" ", 1)
    von, bis = t.split("-", 1)
    return datetime.strptime(d, "%Y-%m-%d").date(), von, bis


def plan_zep(pending, all_bookings, arrange):
    """Übertragsplan aus den anstehenden Zeilen (load_bookings(include_deleted=True)).
    Reihenfolge je Tag: löschen, ändern, neu – so entstehen keine Überschneidungen.
    arrange = Überschneidungen vermeiden (Dauer bleibt): Eine neue Buchung behält ihre Uhrzeit,
    solange sie sich mit nichts überschneidet, was danach in ZEP steht (erledigte/geänderte Buchungen
    des Tages und schon eingeplante neue). Sonst rückt sie in die nächstgelegene passende Lücke –
    direkt vor oder hinter den Block, mit dem sie kollidiert (Start vor 06:00 -> 08:00). Ginge es
    dahinter über Mitternacht, kommt die Lücke davor zum Zug.
    Gibt (plan, fehler) zurück; plan-Einträge: op, bk, date, from, to (Minuten), ref und ggf.
    error – solche Einträge werden nicht übertragen (die übrigen schon)."""
    order = {"delete": 0, "update": 1, "create": 2}
    by_day = {}
    for bk in pending:
        d = parse_ref(bk["ref"])[0] if bk["op"] == "delete" else bk["date"]
        by_day.setdefault(d, []).append(bk)
    plan, errors = [], []
    for d, items in sorted(by_day.items()):
        items.sort(key=lambda x: (order[x["op"]], x["from"]))
        # belegte Zeiten nach dem Abgleich: erledigte und geänderte Buchungen des Tages
        busy = [(hm_to_min(x["from"]), hm_to_min(x["to"], end=True)) for x in all_bookings
                if x["date"] == d and x["op"] in (None, "update")]
        for bk in items:
            raw = bk["raw"]
            f, t = hm_to_min(bk["from"]), hm_to_min(bk["to"], end=True)
            if bk["op"] == "create" and arrange:
                dur = t - f
                f = f if f >= 360 else 480

                def slide(s, later):             # vor bzw. hinter kollidierende Blöcke rücken
                    moved = True
                    while moved and s >= 0:
                        moved = False
                        for b0, b1 in busy:
                            if b0 < s + dur and s < b1:
                                s, moved = (b1 if later else b0 - dur), True
                    return s
                after, before = slide(f, True), slide(f, False)
                ok_after, ok_before = after + dur <= 1440, before >= 360
                # nächstgelegene freie Lücke (bei Gleichstand später); dahinter über Mitternacht -> davor
                f = before if ok_before and (not ok_after or f - before < after - f) else after
                t = f + dur
                if t <= 1440:
                    busy.append((f, t))
            err = None
            if t > 1440:
                err = f"{d:%d.%m.} {bk['from']} – ohne Überschneidung ginge es über Mitternacht hinaus."
            elif bk["op"] != "delete" and (not raw.get("project_id") or not raw.get("project_task_id")):
                err = f"{d:%d.%m.} {bk['from']} – Projekt/Vorgang ohne ZEP-ID."
            if err:
                errors.append(err)
            plan.append({"op": bk["op"], "bk": bk, "date": d, "from": f, "to": t, "ref": bk["ref"], "error": err})
    return plan, errors


def zep_entry(item, cfg):
    """Auftrag für den Browser: op, Formularwerte und ggf. ref (bestehender ZEP-Eintrag)."""
    raw, d = item["bk"]["raw"], item["date"]
    e = {"op": item["op"], "date": d.isoformat(), "picker": f"{WEEKDAYS[d.weekday()]}, {d:%d.%m.%Y}",
         "von": min_to_hm(item["from"]), "bis": min_to_hm(item["to"]),
         "pid": str(raw.get("project_id")), "tid": str(raw.get("project_task_id")),
         "act": str(raw.get("activity_id") or cfg["booking"].get("activity_id", "10")),
         "loc": raw.get("work_location") or "remote", "note": (raw.get("note") or "").strip(),
         "fakt": (raw.get("billable") or "ja").strip().lower() not in ("nein", "0", "false", "no")}
    if item["ref"]:
        rd, rv, rb = parse_ref(item["ref"])
        e["ref"] = {"date": rd.isoformat(), "von": rv, "bis": rb}
    return e


# Füllt den ZEP-Dialog „Projektzeit erfassen/bearbeiten“ (Feldnamen unterscheiden sich:
# neu = von/bis/projektId…, bearbeiten = popupvon/popupbis/popup_projektId…)
ZEP_FILL_JS = """async (e) => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const F = () => document.forms.PopupProjektzeitFormMgr;
  const el = n => { const f = F(); return f[n] || f['popup' + n] || f['popup_' + n]; };
  const set = (x, v) => { x.value = v; ['input','change','blur'].forEach(t => x.dispatchEvent(new Event(t, {bubbles: true}))); };
  const waitFor = async c => { let t = 0; while (t < 8000 && !c()) { await sleep(150); t += 150; } await sleep(300); };
  if (F().datum.value !== e.date) {
    const inst = F().querySelector('.DatumAuswahlMgr[data-zep-instance]');
    const [y, m, d] = e.date.split('-').map(Number);
    if (inst && window.zepDatumAuswahl) {
      zepDatumAuswahl('[data-zep-instance="' + inst.getAttribute('data-zep-instance') + '"]').setDate(new Date(y, m - 1, d));
      await waitFor(() => F() && F().datum.value === e.date);
    }
    if (F().datum.value !== e.date) { F().datum.value = e.date; const p = document.getElementById('datum-datepicker-input'); if (p) p.value = e.picker; }
  }
  if (el('projektId').value !== e.pid) {
    if (![...el('projektId').options].some(o => o.value === e.pid)) return {error: 'Projekt ' + e.pid + ' ist in ZEP nicht auswählbar'};
    el('projektId').value = e.pid; zepFormElement(el('projektId')).refreshForm();
    await waitFor(() => F() && el('projektId').value === e.pid && [...el('vorgangId').options].some(o => o.value === e.tid));
  }
  if (el('vorgangId').value !== e.tid) {
    if (![...el('vorgangId').options].some(o => o.value === e.tid)) return {error: 'Vorgang ' + e.tid + ' ist in ZEP nicht auswählbar'};
    el('vorgangId').value = e.tid; zepFormElement(el('vorgangId')).refreshForm();
    try { vorgangChanged(); } catch (x) {}
    await waitFor(() => F() && el('vorgangId').value === e.tid);
  }
  if ([...el('taetigkeit').options].some(o => o.value === e.act)) set(el('taetigkeit'), e.act);
  if ([...el('ort').options].some(o => o.value === e.loc)) set(el('ort'), e.loc);
  // Fakturierbarkeit: nur setzen, wenn ZEP sie nicht fest vorgibt (Checkbox gesperrt)
  const fk = el('fakturierbar') || F().querySelector('input[type=checkbox][name*="fakturierbar"]');
  if (fk && !fk.disabled && typeof e.fakt === 'boolean' && fk.checked !== e.fakt) {
    fk.checked = e.fakt; fk.dispatchEvent(new Event('change', {bubbles: true}));
  }
  // Zeiten: ZEP rechnet von/bis/Dauer gegenseitig nach (z. B. bei bis 24:00). Darum mit Pausen
  // setzen, Dauer passend mitgeben und bei Abweichung in anderer Reihenfolge erneut versuchen.
  const mins = t => { const [h, m] = String(t).split(':').map(Number); return h * 60 + m; };
  const d = mins(e.bis) - mins(e.von);
  const dauer = d > 0 ? String(Math.floor(d / 60)).padStart(2, '0') + ':' + String(d % 60).padStart(2, '0') : null;
  const ok = () => el('von').value === e.von && el('bis').value === e.bis;
  for (let i = 0; i < 4 && !(i > 0 && ok()); i++) {
    const order = i % 2 ? ['bis', 'von'] : ['von', 'bis'];
    for (const k of order) { set(el(k), e[k]); await sleep(200); }
    if (dauer && el('dauer') && !ok()) { set(el('dauer'), dauer); await sleep(200); }
    if (!ok()) { set(el('von'), e.von); await sleep(200); set(el('bis'), e.bis); await sleep(200); }
  }
  set(el('bemerkung'), e.note);
  await sleep(300);
  return {datum: F().datum.value, von: el('von').value, bis: el('bis').value, pid: el('projektId').value,
          tid: el('vorgangId').value, note: el('bemerkung').value};
}"""

ZEP_READ_JS = """() => {
  const f = document.forms.PopupProjektzeitFormMgr; if (!f) return null;
  const el = n => f[n] || f['popup' + n] || f['popup_' + n];
  return {datum: f.datum.value, von: el('von').value, bis: el('bis').value,
          action: f.getAttribute('action') || ''};
}"""

ZEP_ERROR_JS = """() => {
  const f = document.forms.PopupProjektzeitFormMgr; const dlg = f && (f.closest('[role=dialog], .modal') || f);
  if (!dlg) return '';
  const t = [...dlg.querySelectorAll('.error, .alert, .invalid-feedback, .text-danger, [class*=error], [class*=fehler]')]
    .map(x => x.innerText.trim()).filter(Boolean);
  return [...new Set(t)].join(' | ').slice(0, 400);
}"""


# Liest im offenen Dialog „Projektzeit erfassen“ alle buchbaren Projekte und ihre untersten
# Vorgänge (mit Pfad) aus. Für noch unbekannte Vorgänge wird die in ZEP voreingestellte
# Tätigkeit gelesen. Ändert nichts – der Dialog wird danach mit Abbrechen geschlossen.
ZEP_STRUCT_JS = """async (known) => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const F = () => document.forms.PopupProjektzeitFormMgr;
  const el = n => { const f = F(); return f && (f[n] || f['popup' + n] || f['popup_' + n]); };
  const waitFor = async (c, ms = 8000) => { let t = 0; while (t < ms && !c()) { await sleep(100); t += 100; } await sleep(150); return c(); };
  const acts = {};
  for (const o of el('taetigkeit').options)
    if (o.value) acts[o.value] = o.text.trim().replace(/^\\S+\\s*\\(/, '').replace(/\\)$/, '');
  const projects = [];
  const plist = [...el('projektId').options].filter(o => o.value).map(o => ({id: o.value, name: o.text.trim()}));
  for (const p of plist) {
    if (el('projektId').value !== p.id) {
      const old = F();
      el('projektId').value = p.id; zepFormElement(el('projektId')).refreshForm();
      if (!await waitFor(() => F() && F() !== old && el('projektId').value === p.id))
        return {error: 'Vorgänge von ' + p.name + ' nicht geladen'};
    }
    const opts = [...el('vorgangId').options].filter(o => o.value);
    const name = {}; opts.forEach(o => name[o.value] = o.text.trim());
    // ZEP liefert im Formular je Vorgang und Tätigkeit die Fakturierbarkeit (Code 0–3)
    let fakt = {};
    try {
      const src = [...F().querySelectorAll('script')].map(x => x.textContent).join('\\n');
      const m = src.match(/fakturierbarkeitNachVorgangUndTaetigkeit\\s*=\\s*(\\{[\\s\\S]*?\\});/);
      if (m) fakt = JSON.parse(m[1]);
    } catch (x) {}
    const tasks = [];
    for (const o of opts) {
      if (!/treetable_leaf/.test(o.dataset.indentImages || '')) continue;     // nur unterste Ebene
      const parents = (o.dataset.parentIds || '').split(',').filter(x => x && x !== '_root').reverse();
      const t = {id: Number(o.value), name: o.text.trim(), path: parents.map(x => name[x] || x).join(' / ')};
      if (fakt[o.value]) t.fakt = fakt[o.value];
      if (!known.includes(t.id)) {
        const old = F();
        el('vorgangId').value = o.value; zepFormElement(el('vorgangId')).refreshForm();
        await waitFor(() => F() && F() !== old && el('vorgangId').value === o.value, 4000);
        t.act = el('taetigkeit').value;
      }
      tasks.push(t);
    }
    projects.push({id: Number(p.id), name: p.name, tasks});
  }
  return {activities: acts, projects};
}"""

# Liest je Projekt die Vorgangstabelle der Projektseite (Plan- und Ist-Stunden aller Mitarbeiter).
ZEP_BUDGET_JS = """async (pids) => {
  const out = {};
  for (const pid of pids) {
    try {
      const r = await fetch('index.php?menu=ProjektVerwaltungMgr&modelContentMenu=true&contentModelId=' + pid,
                            {credentials: 'include'});
      const doc = new DOMParser().parseFromString(await r.text(), 'text/html');
      const t = doc.querySelector('table[id^="htmltable_ProjektVorgaengeTableMgr"]');
      if (!t) { out[pid] = {error: 'keine Vorgangstabelle'}; continue; }
      const q = (row, c) => { const x = row.querySelector('.col-' + c); return x ? x.textContent.replace(/\\s+/g, ' ').trim() : ''; };
      out[pid] = [...t.querySelectorAll('tbody tr')].map(row => ({
        id: q(row, 'rowid'), kurz: q(row, 'tree'), bez: q(row, 'bezeichnung'),
        plan: q(row, 'planStunden'), ist: q(row, 'istStunden')}));
    } catch (e) { out[pid] = {error: String(e)}; }
  }
  return out;
}"""


def parse_num(text):
    """'1.234,50' -> 1234.5; leer/unlesbar -> None"""
    t = (text or "").replace("\xa0", "").replace(" ", "").replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def build_budget(pages, old=None):
    """Ergebnis von ZEP_BUDGET_JS -> Inhalt von budget.json: tasks[Vorgangs-ID] = {plan, ist, pid, name},
    projects[Projekt-ID] = {plan, ist} (Zeile „Gesamtprojekt“). Projekte, die diesmal nicht gelesen
    wurden (ausgeblendet/Fehler), behalten ihren alten Stand. Gibt (budget, nicht_lesbare_ids) zurück."""
    tasks, projects, failed, ok = {}, {}, [], set()
    for pid, rows in (pages or {}).items():
        if not isinstance(rows, list):
            failed.append(str(pid))
            continue
        ok.add(str(pid))
        for r in rows:
            tid = str(r.get("id") or "").strip()
            plan, ist = parse_num(r.get("plan")), parse_num(r.get("ist")) or 0.0
            if not tid and r.get("kurz") == "Gesamtprojekt":
                projects[str(pid)] = {"plan": plan, "ist": ist}
                continue
            if not tid.isdigit():
                continue
            name = r.get("kurz", "")
            if r.get("bez"):
                name += f" ({r['bez']})"
            tasks[tid] = {"plan": plan, "ist": ist, "pid": str(pid), "name": name}
    old = old or {}
    for tid, t in (old.get("tasks") or {}).items():
        if t.get("pid") not in ok and tid not in tasks:
            tasks[tid] = t
    for pid, p in (old.get("projects") or {}).items():
        if pid not in ok:
            projects[pid] = p
    return {"fetched": datetime.now().isoformat(timespec="seconds"), "tasks": tasks,
            "projects": projects}, failed


def merge_projects(data, zep, default_act="10"):
    """Projekte/Vorgänge aus ZEP (ZEP_STRUCT_JS) in projects.json übernehmen: Reihenfolge und Namen
    wie in ZEP, neue Einträge kommen dazu, nicht mehr buchbare fallen weg. Eigene Einstellungen
    (hidden, label, default_activity) bleiben erhalten. Doppelte Vorgangsnamen bekommen wie bisher
    ein Label „Name  ·  Pfad“. Ändert data und gibt die Änderungen als Texte zurück."""
    def auto_label(name, path):
        return f"{name}  ·  {path}"

    old = {p["id"]: p for p in data.get("projects", [])}
    changes, projects = [], []
    for zp in zep["projects"]:
        code = split_name(zp["name"])[0] or zp["name"]
        p = old.get(zp["id"])
        if p is None:
            p = {"id": zp["id"], "name": zp["name"], "tasks": []}
            changes.append(f"neues Projekt {code}")
        elif p["name"] != zp["name"]:
            changes.append(f"Projekt umbenannt: {code}")
            p["name"] = zp["name"]
        known = {t["id"]: t for t in p.get("tasks", [])}
        count = {}
        for zt in zp["tasks"]:
            count[zt["name"]] = count.get(zt["name"], 0) + 1
        tasks = []
        for zt in zp["tasks"]:
            path = zt.get("path") or ""
            auto = auto_label(zt["name"], path) if count[zt["name"]] > 1 and path else None
            t = known.get(zt["id"])
            if t is None:
                t = {"id": zt["id"], "name": zt["name"]}
                if path:
                    t["path"] = path
                t["default_activity"] = str(zt.get("act") or default_act)
                if auto:
                    t["label"] = auto
                changes.append(f"neuer Vorgang {code} / {auto or zt['name']}")
            else:
                was_auto = t.get("label") == auto_label(t["name"], t.get("path", ""))
                if (t["name"], t.get("path", "")) != (zt["name"], path):
                    changes.append(f"Vorgang geändert: {code} / {zt['name']}")
                    t["name"] = zt["name"]
                    if path:
                        t["path"] = path
                    else:
                        t.pop("path", None)
                if was_auto or (auto and not t.get("label")):
                    if auto:
                        t["label"] = auto
                    else:
                        t.pop("label", None)
            if zt.get("fakt"):
                t["fakt"] = {str(k): int(v) for k, v in zt["fakt"].items()}
            tasks.append(t)
        ids = {zt["id"] for zt in zp["tasks"]}
        changes += [f"Vorgang entfällt: {code} / {t.get('label') or t['name']}"
                    for tid, t in known.items() if tid not in ids]
        p["tasks"] = tasks
        projects.append(p)
    ids = {zp["id"] for zp in zep["projects"]}
    changes += [f"Projekt entfällt: {split_name(p['name'])[0] or p['name']}"
                for pid, p in old.items() if pid not in ids]
    data["projects"] = projects
    if zep.get("activities"):
        data["activities"] = zep["activities"]
    return changes


def backup_file(path, prefix):
    """Tägliche Sicherung einer Datei (z. B. projects.json) in backup/, die letzten BACKUP_KEEP."""
    if BACKUP_KEEP <= 0 or not path.exists():
        return
    target = BACKUP_DIR / f"{prefix}_{datetime.now():%Y-%m-%d}{path.suffix}"
    if target.exists():
        return
    try:
        BACKUP_DIR.mkdir(exist_ok=True)
        shutil.copy2(path, target)
        for f in sorted(BACKUP_DIR.glob(f"{prefix}_????-??-??{path.suffix}"))[:-BACKUP_KEEP]:
            f.unlink()
    except OSError as err:
        log(f"⚠ Sicherung von {path.name} fehlgeschlagen: {err}")


def ref_hours(ref):
    if not ref:
        return 0.0
    _, rv, rb = parse_ref(ref)
    return max(0, hm_to_min(rb, end=True) - hm_to_min(rv)) / 60


def task_budgets(extra=None):
    """Restbudget je Vorgang: Plan − Ist laut ZEP (Stand des letzten Abgleichs) − eigene, noch
    nicht übertragene Änderungen (neu: +Dauer, geändert: +Differenz, gelöscht: −Dauer in ZEP).
    Hat der Vorgang kein eigenes Budget oder ist das Gesamtprojekt knapper, zählt das Projektbudget
    (scope 'project'). Gibt ({Vorgangs-ID: {plan, rest, scope}}, Abrufzeitpunkt) zurück;
    Vorgänge ohne jedes Budget fehlen."""
    b = load_json(BUDGET_FILE, {})
    pend, pend_p = {}, {}
    for bk in load_bookings(include_deleted=True)[0]:
        tid = str(bk["raw"].get("project_task_id") or "")
        if not bk["op"] or not tid:
            continue
        h = -ref_hours(bk["ref"]) if bk["op"] == "delete" else \
            bk["hours"] - (ref_hours(bk["ref"]) if bk["op"] == "update" else 0)
        pend[tid] = pend.get(tid, 0.0) + h
        pid = str(bk["raw"].get("project_id") or "")
        pend_p[pid] = pend_p.get(pid, 0.0) + h
    tasks, projects = b.get("tasks") or {}, b.get("projects") or {}
    for tid, h in (extra or {}).items():
        pend[str(tid)] = pend.get(str(tid), 0.0) + h
        pid = (tasks.get(str(tid)) or {}).get("pid")
        if pid:
            pend_p[pid] = pend_p.get(pid, 0.0) + h
    out = {}
    for tid, t in tasks.items():
        cand = []
        if t.get("plan") is not None:
            cand.append({"plan": t["plan"], "rest": t["plan"] - t["ist"] - pend.get(tid, 0.0), "scope": "task"})
        p = projects.get(t.get("pid"))
        if p and p.get("plan") is not None:
            cand.append({"plan": p["plan"], "rest": p["plan"] - p["ist"] - pend_p.get(t["pid"], 0.0),
                         "scope": "project"})
        if cand:
            out[tid] = dict(min(cand, key=lambda c: c["rest"]),
                            own=next((c for c in cand if c["scope"] == "task"), None),
                            proj=next((c for c in cand if c["scope"] == "project"), None))
    fetched = datetime.fromisoformat(b["fetched"]) if b.get("fetched") else None
    return out, fetched


def project_budget(p, budgets):
    """Restbudget eines Projekts für die Projektauswahl: ein Vorgang -> dessen Budget; mehrere ->
    Summe der eingeblendeten Vorgänge mit eigenem Budget (sum=True), höchstens aber der Rest des
    Gesamtprojekts. Ein aufgebrauchter Einzelvorgang macht die Zeile mindestens gelb (warn=True)."""
    tasks = p.get("tasks", [])
    if len(tasks) > 1:
        tasks = [t for t in tasks if not t.get("hidden")] or tasks
    bs = [budgets[str(t["id"])] for t in tasks if str(t["id"]) in budgets]
    if not bs:
        return None
    if len(tasks) == 1:
        return dict(bs[0])
    own = [b["own"] for b in bs if b.get("own")]
    proj = next((b["proj"] for b in bs if b.get("proj")), None)
    res = None
    if own:
        res = {"plan": sum(b["plan"] for b in own), "rest": sum(b["rest"] for b in own), "scope": "task",
               "sum": len(own) > 1}
    if proj and (res is None or proj["rest"] < res["rest"]):
        res = dict(proj)
    res["warn"] = any(budget_level(b) == "over" for b in own)
    return res


def budget_level(b, rest=None):
    """'over' (aufgebraucht), 'low' (knapp) oder 'ok'. b = {plan, rest}; rest überschreibt b['rest']."""
    rest = b["rest"] if rest is None else rest
    low = max(BUDGET_LOW_H, min(0.1 * (b.get("plan") or 0), BUDGET_LOW_MAX_H))
    return "over" if rest <= 0.005 else "low" if rest < low else "ok"


def fmt_num(h):
    """1584.5 -> '1.584,5'; 1864 -> '1.864'; -0.75 -> '−0,75'"""
    t = f"{abs(h):,.2f}".rstrip("0").rstrip(".").replace(",", "_").replace(".", ",").replace("_", ".")
    return ("−" if h < -0.004 else "") + t


def fmt_short(b):
    """Kurzform für die Auswahllisten: 'xx von yy h'"""
    return f"{fmt_num(b['rest'])} von {fmt_num(b['plan'])} h"


def fmt_rest(b):
    """{rest, plan, scope} -> 'Rest 12,50 h von 80,00 h' bzw. '… (Projekt)'"""
    return (f"Rest {fmt_h(b['rest']).replace('-', '−')} von {fmt_h(b['plan'])}"
            + (" (Projekt)" if b.get("scope") == "project" else ""))


BUDGET_COLORS = {"over": "#c62828", "low": "#8a5a00", "ok": "#5f6b5f"}


class ZepWorker(threading.Thread):
    """Arbeitet die Aufträge (neu/ändern/löschen) über die ZEP-Weboberfläche in einem eigenen
    Browserfenster ab (Playwright). Meldet Fortschritt über eine Queue; die CSV ändert der Dialog.
    Danach (auch ohne Aufträge) werden Projektliste und Budgets nur lesend aus ZEP geholt."""

    def __init__(self, entries, cfg, q, stop, refresh=None):
        super().__init__(daemon=True)
        self.entries, self.cfg, self.q, self.stop = entries, cfg, q, stop
        self.refresh = refresh                   # {known: [Vorgangs-IDs], skip: [...], pids: [...]}
        self.allow_delete = None                 # Text der erwarteten Lösch-Rückfrage

    def run(self):
        try:
            from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
        except ImportError:
            self.q.put(("fatal", "Für den ZEP-Übertrag fehlt das Paket „playwright“.\n"
                                 f"Installieren mit:  {Path(sys.executable).name} -m pip install playwright"))
            return
        self.PWTimeout = PWTimeout
        channel = self.cfg.get("zep_browser") or ("msedge" if sys.platform == "win32" else "chrome")
        try:
            with sync_playwright() as pw:
                prof = zep_profile_dir()
                prof.mkdir(parents=True, exist_ok=True)
                ctx = pw.chromium.launch_persistent_context(
                    str(prof), channel=channel or None, headless=False, viewport=None,
                    args=["--start-maximized"])
                try:
                    self.work(ctx)
                finally:
                    ctx.close()
        except Exception as e:                   # Browser nicht startbar usw.
            self.q.put(("fatal", f"Browser konnte nicht gesteuert werden: {e}"))

    def work(self, ctx):
        page = self.page = ctx.pages[0] if ctx.pages else ctx.new_page()
        self.dialogs = []

        def on_dialog(d):                        # nur die erwartete Lösch-Rückfrage bestätigen
            self.dialogs.append(d.message)
            if self.allow_delete and "löschen" in d.message.lower():
                d.accept()
            else:
                d.dismiss()                      # z. B. „überschreiben?“: nie bestätigen
        page.on("dialog", on_dialog)
        self.q.put(("status", "ZEP wird geöffnet …"))
        page.goto(self.cfg.get("zep_url") or ZEP_URL)
        self.btn = page.get_by_role("button", name="Projektzeit erfassen")
        deadline, told = time.monotonic() + 300, False
        while True:                              # warten, bis ZEP da ist (ggf. Anmeldung)
            if self.stop.is_set():
                return self.q.put(("done", "abgebrochen"))
            try:
                self.btn.wait_for(state="visible", timeout=2000)
                break
            except self.PWTimeout:
                if "login" in page.url and not told:
                    self.q.put(("status", "Bitte im Browserfenster bei ZEP anmelden …"))
                    told = True
                if time.monotonic() > deadline:
                    return self.q.put(("fatal", "ZEP nicht erreichbar oder Anmeldung nicht abgeschlossen."))
        self.form = page.locator('form[name="PopupProjektzeitFormMgr"]')
        tech = 0                                 # technische Fehler in Folge (ZEP hängt?)
        for i, e in enumerate(self.entries):
            if self.stop.is_set():
                return self.q.put(("done", "gestoppt"))
            self.q.put(("busy", i))
            technical = False
            try:
                err = {"create": self.create, "update": self.update, "delete": self.delete}[e["op"]](e)
            except self.PWTimeout:
                err, technical = "ZEP hat nicht rechtzeitig reagiert.", True
            except Exception as ex:              # z. B. Skriptfehler im ZEP-Formular
                err, technical = f"Unerwarteter Fehler: {str(ex).splitlines()[0][:200]}", True
            if err:
                # Diese Buchung bleibt offen (z. B. Budget überschritten) – weiter mit der nächsten
                try:
                    self.cancel()
                except Exception:
                    pass
                self.q.put(("fail", i, err))
                tech = tech + 1 if technical else 0
                if tech >= 3:                    # ZEP reagiert gar nicht mehr -> nicht weiter probieren
                    self.refresh_data()
                    return self.q.put(("fatal", "Abgebrochen: ZEP hat dreimal in Folge nicht reagiert. "
                                                "Die übrigen Buchungen bleiben offen."))
                page.wait_for_timeout(700)
                continue
            tech = 0
            self.q.put(("ok", i))
            page.wait_for_timeout(700)
        self.refresh_data()
        self.q.put(("done", "fertig"))

    def refresh_data(self):
        """Projektliste (aus dem Dialog „Projektzeit erfassen“) und Budgets (Projektseiten) lesen.
        Rein lesend; Fehler hier brechen nichts ab, es fehlt dann nur die Aktualisierung."""
        if not self.refresh or self.stop.is_set():
            return
        page, struct, pages = self.page, None, None
        self.q.put(("status", "Projekte und Budgets werden aus ZEP gelesen …"))
        try:
            self.cancel()
            self.btn.click()
            self.form.wait_for(state="visible", timeout=15000)
            page.wait_for_timeout(500)
            struct = page.evaluate(ZEP_STRUCT_JS, list(self.refresh.get("known", [])))
            if struct.get("error"):
                log(f"⚠ Projektliste aus ZEP: {struct['error']}")
                struct = None
        except Exception as e:
            log(f"⚠ Projektliste aus ZEP nicht lesbar: {e}")
            struct = None
        finally:
            self.cancel()
        try:
            skip = set(self.refresh.get("skip", []))
            pids = [p["id"] for p in struct["projects"]] if struct else list(self.refresh.get("pids", []))
            pages = page.evaluate(ZEP_BUDGET_JS, [p for p in pids if p not in skip])
        except Exception as e:
            log(f"⚠ Budgets aus ZEP nicht lesbar: {e}")
        self.q.put(("data", struct, pages))

    # ---------- einzelne Aufträge
    def create(self, e):
        self.btn.click()
        self.form.wait_for(state="visible", timeout=15000)
        self.page.wait_for_timeout(500)
        return self.fill_and_save(e)

    def update(self, e):
        err = self.open_existing(e["ref"])
        return err or self.fill_and_save(e)

    def delete(self, e):
        """Eintrag öffnen, „Projektzeit löschen“, ZEP-Rückfrage prüfen und bestätigen.
        ZEP fragt mit eigenem Popup (.zep-confirmpopup, Knopf „Löschen“); ein normales
        Browser-Bestätigungsfenster wird zur Sicherheit ebenfalls behandelt."""
        ref = e["ref"]
        err = self.open_existing(ref)
        if err:
            return err
        link = self.page.locator("a", has_text="Projektzeit löschen")
        if not link.count():
            return "In ZEP gibt es für diesen Eintrag keinen Löschen-Link (evtl. gesperrt)."
        self.dialogs.clear()
        self.allow_delete = True
        popup = self.page.locator(".zep-confirmpopup").last
        try:
            link.first.click()
            confirm = popup.locator("input.confirm-button")
            try:
                confirm.wait_for(state="visible", timeout=6000)
            except self.PWTimeout:
                confirm = None                   # evtl. Browser-Rückfrage (schon beantwortet)
            if confirm is not None:
                msg = popup.inner_text().lower()
                if "lösch" not in msg or f"{ref['von']} - {ref['bis']}" not in msg:
                    self.click_quiet(popup.locator("input.cancel-button"))
                    return f"Unerwartete ZEP-Rückfrage – nicht bestätigt: {popup.inner_text()[:120]}"
                for _ in range(40):              # Knopf ist kurz deaktiviert
                    if confirm.is_enabled():
                        break
                    self.page.wait_for_timeout(100)
                confirm.click()
            elif not any("lösch" in m.lower() for m in self.dialogs):
                return "Die Lösch-Rückfrage von ZEP ist nicht erschienen – bitte in ZEP prüfen."
            self.form.wait_for(state="hidden", timeout=12000)
        except self.PWTimeout:
            return self.page.evaluate(ZEP_ERROR_JS) or "ZEP hat das Löschen nicht abgeschlossen."
        finally:
            self.allow_delete = None
        self.page.wait_for_timeout(1000)
        if self.find_event(ref):
            return "Der Eintrag steht nach dem Löschen noch in ZEP."
        return None

    @staticmethod
    def click_quiet(loc):
        try:
            loc.click(timeout=2000)
        except Exception:
            pass

    def fill_and_save(self, e):
        st = self.page.evaluate(ZEP_FILL_JS, e)
        bad = st.get("error") or next((k for k in ("von", "bis", "pid", "tid", "note")
                                       if str(st.get(k)) != str(e[k])), None)
        if not bad and st.get("datum") != e["date"]:
            bad = "datum"
        if bad:
            if st.get("error"):
                return st["error"]
            got = st.get({"datum": "datum"}.get(bad, bad))
            return (f"Formular ließ sich nicht korrekt füllen ({bad}: soll "
                    f"{e['date'] if bad == 'datum' else e[bad]}, ZEP zeigt {got}).")
        self.dialogs.clear()
        self.form.locator("#Speichern").click()
        try:
            self.form.wait_for(state="hidden", timeout=12000)
        except self.PWTimeout:
            return self.page.evaluate(ZEP_ERROR_JS) or "; ".join(self.dialogs) or \
                "ZEP hat den Eintrag nicht übernommen."
        if self.dialogs:
            return "; ".join(self.dialogs)
        return None

    # ---------- bestehenden Eintrag im Wochenkalender finden
    def goto_week(self, date):
        """Kalender auf die Woche mit 'date' (JJJJ-MM-TT) blättern."""
        page = self.page
        for _ in range(80):
            cols = page.eval_on_selector_all("td.fc-timegrid-col[data-date]",
                                             "els => els.map(e => e.getAttribute('data-date'))")
            if date in cols:
                return True
            if not cols:
                page.wait_for_timeout(500)
                continue
            btn = "#calendar-btn-prev" if date < min(cols) else "#calendar-btn-next"
            page.locator(btn).click()
            page.wait_for_function("(c) => !document.querySelector(`td.fc-timegrid-col[data-date='${c}']`)",
                                   arg=cols[0], timeout=10000)
            page.wait_for_timeout(400)
        return False

    def find_event(self, ref):
        sel = f"td.fc-timegrid-col[data-date='{ref['date']}'] a.fc-event"
        return self.page.locator(sel, has_text=f"{ref['von']} - {ref['bis']}").count()

    def open_existing(self, ref):
        if not self.goto_week(ref["date"]):
            return f"Woche mit dem {ref['date']} in ZEP nicht gefunden."
        sel = f"td.fc-timegrid-col[data-date='{ref['date']}'] a.fc-event"
        ev = self.page.locator(sel, has_text=f"{ref['von']} - {ref['bis']}")
        n = ev.count()
        if n == 0:
            return (f"Eintrag {ref['von']}–{ref['bis']} am {ref['date']} in ZEP nicht gefunden "
                    "(dort schon geändert oder gelöscht?).")
        if n > 1:
            return f"Mehrere Einträge {ref['von']}–{ref['bis']} am {ref['date']} in ZEP – nicht eindeutig."
        ev.first.click()
        self.form.wait_for(state="visible", timeout=15000)
        self.page.wait_for_timeout(500)
        st = self.page.evaluate(ZEP_READ_JS) or {}
        if (st.get("datum"), st.get("von"), st.get("bis")) != (ref["date"], ref["von"], ref["bis"]) \
                or "objectId=" not in st.get("action", ""):
            return "Falscher Eintrag geöffnet – abgebrochen, nichts geändert."
        return None

    def cancel(self):
        try:
            pop = self.page.locator(".zep-confirmpopup input.cancel-button")
            if pop.count() and pop.last.is_visible():
                pop.last.click(timeout=2000)
        except Exception:
            pass
        try:
            if self.form.is_visible():
                self.form.locator("#Abbrechen").click(timeout=3000)
        except Exception:
            pass


class ZepDialog:
    """„An ZEP übertragen“: Zeitraum wählen, Vorschau, übertragen oder nur markieren."""

    BG = "#f6f7f6"

    def __init__(self, overview):
        import tkinter as tk
        self.ov, self.app, self.root = overview, overview.app, overview.root
        self.running, self.worker, self.rows = False, None, {}
        self.refresh_only, self.data_note = False, ""
        self.q, self.stop_evt = queue.Queue(), threading.Event()
        today = datetime.now().date()
        pdates = [self.op_date(x) for x in load_bookings(include_deleted=True)[0] if x["op"]]
        d0 = min(pdates, default=today)
        d1 = max(pdates, default=today)

        w = tk.Toplevel(overview.win, bg=self.BG)
        self.win = w
        w.title("timeBuzzer – An ZEP übertragen")
        w.transient(overview.win)
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda ev: self.close())
        w.bind("<Key>", lambda ev: overview.touch(), add="+")
        pad = dict(padx=22)
        tk.Label(w, text="An ZEP übertragen", font=Picker.FONT_TITLE, bg=self.BG, anchor="w").pack(
            fill="x", pady=(18, 8), **pad)

        top = tk.Frame(w, bg="#ffffff", highlightthickness=1, highlightbackground="#dfe3df")
        top.pack(fill="x", **pad)

        def entry(label, value):
            tk.Label(top, text=label, font=Picker.FONT_SMALL, fg="#5f6b5f", bg="#ffffff").pack(
                side="left", padx=(14, 6), pady=12)
            e = tk.Entry(top, font=Picker.FONT, width=11, relief="flat", justify="center",
                         highlightthickness=1, highlightbackground="#cfd5cf",
                         highlightcolor=Picker.ACCENT)
            e.insert(0, value)
            e.pack(side="left", ipady=5, pady=12)
            e.bind("<KeyRelease>", lambda ev: self.refresh())
            return e
        self.e_from = entry("Von", f"{d0:%d.%m.%Y}")
        self.e_to = entry("Bis", f"{d1:%d.%m.%Y}")
        self.arrange = bool(self.app.cfg.get("zep_arrange", True))
        self.cb = tk.Label(top, font=Picker.FONT_SMALL, bg="#ffffff", cursor="hand2", padx=14)
        self.cb.pack(side="left", padx=(18, 0))
        self.cb.bind("<Button-1>", lambda ev: self.toggle_arrange())
        self.toggle_arrange(redraw=False)

        self.scroll = ScrollFrame(w)
        self.scroll.outer.pack(fill="both", expand=True, pady=(10, 0), **pad)
        attach_scroll(w, self.scroll.yscroll, self.scroll.xscroll, wheel_factor=3)

        self.msg = tk.Label(w, text="", font=Picker.FONT_SMALL, bg=self.BG, anchor="w",
                            justify="left", wraplength=820)
        self.msg.pack(fill="x", pady=(8, 0), **pad)
        bar = tk.Frame(w, bg=self.BG)
        bar.pack(fill="x", pady=(10, 18), **pad)

        def button(text, cmd, primary=False):
            b = tk.Label(bar, text=f"  {text}  ", font=Picker.FONT, padx=12, pady=7, cursor="hand2",
                         bg=Picker.ACCENT if primary else "#e4e8e4",
                         fg="#ffffff" if primary else "#3b443b")
            b.pack(side="right", padx=(10, 0))
            b.bind("<Button-1>", lambda ev: cmd())
            return b
        self.b_go = button("▶  Übertragen", self.start, primary=True)
        self.b_mark = button("Nur als übertragen markieren", self.mark_only)
        self.b_close = button("Schließen", self.close)
        # Projekte & Budgets mit aktualisieren: beim ersten Übertrag des Tages vorbelegt
        # (Merker = Abrufzeitpunkt in budget.json; schlug der Abruf fehl, bleibt es vorbelegt)
        fetched = load_json(BUDGET_FILE, {}).get("fetched", "")
        self.upd = not fetched.startswith(datetime.now().date().isoformat())
        self.cb_upd = tk.Label(bar, font=Picker.FONT_SMALL, bg=self.BG, cursor="hand2", anchor="w")
        self.cb_upd.pack(side="left")
        self.cb_upd.bind("<Button-1>", lambda ev: self.toggle_upd())
        self.toggle_upd(redraw=False)

        w.geometry("1080x640")
        restore_geometry(w, "zep_dialog")
        bring_to_front(w)
        try:
            w.grab_set()
        except Exception:
            pass
        self.refresh()

    # ---------- Vorschau
    def toggle_arrange(self, redraw=True):
        if redraw:
            if self.running:
                return
            self.arrange = not self.arrange
        self.cb.configure(text=("☑" if self.arrange else "☐") + "  Überschneidungen vermeiden (Dauer bleibt)",
                          fg="#1b1b1b")
        if redraw:
            self.refresh()

    def toggle_upd(self, redraw=True):
        """Checkbox „Projekte und Budgets aktualisieren“ (wirkt nur beim Übertragen; ohne offene
        Buchungen holt der Hauptknopf Projekte und Budgets ohnehin)."""
        if redraw:
            if self.running or self.refresh_only:
                return
            self.upd = not self.upd
        on = self.upd or self.refresh_only
        self.cb_upd.configure(text=("☑" if on else "☐") + "  Projekte und Budgets aktualisieren",
                              fg="#9aa39a" if self.refresh_only else "#1b1b1b",
                              cursor="arrow" if self.refresh_only else "hand2")

    @staticmethod
    def op_date(bk):
        return parse_ref(bk["ref"])[0] if bk["op"] == "delete" else bk["date"]

    def range(self):
        return parse_date(self.e_from.get()), parse_date(self.e_to.get())

    def compute(self):
        every = load_bookings(include_deleted=True)[0]
        visible = [x for x in every if x["op"] != "delete"]
        d0, d1 = self.range()
        pend = [x for x in every if x["op"] and d0 <= self.op_date(x) <= d1]
        return plan_zep(pend, visible, self.arrange)

    def refresh(self):
        import tkinter as tk
        if self.running:
            return
        self.ov.touch()
        inner = self.scroll.inner
        for c in inner.winfo_children():
            c.destroy()
        self.rows = {}
        try:
            d0, d1 = self.range()
            if d1 < d0:
                raise ValueError
            full, errors = self.compute()
            self.plan = [x for x in full if not x.get("error")]          # wird übertragen
            self.skipped = [x for x in full if x.get("error")]           # bleibt offen
        except ValueError:
            self.plan, self.skipped, errors = [], [], []
            self.say("⚠  Datum als TT.MM.JJJJ eingeben (Von ≤ Bis).", "#c62828")
            self.enable(False)
            return
        if not self.plan and not self.skipped:
            tk.Label(inner, text="In diesem Zeitraum steht nichts zum Übertragen an.", font=Picker.FONT,
                     fg="#8a948a", bg="#ffffff", padx=24, pady=24).pack()
            self.say("Projektliste und Restbudgets lassen sich trotzdem aus ZEP aktualisieren.", None)
            self.enable(True, refresh_only=True)
            return
        r, day, i = 0, None, -1
        for it in full:
            skip = bool(it.get("error"))
            if not skip:
                i += 1                           # Index in self.plan (für die Statusanzeige)
            if it["date"] != day:
                day = it["date"]
                hrs = sum((x["to"] - x["from"]) / 60 for x in self.plan
                          if x["date"] == day and x["op"] != "delete")
                tk.Label(inner, text=f"{WEEKDAYS[day.weekday()]} {day:%d.%m.%Y}", font=(Picker.FONT[0], 14, "bold"),
                         bg="#ffffff", anchor="w").grid(row=r, column=0, columnspan=5, sticky="w",
                                                        padx=12, pady=(10, 2))
                tk.Label(inner, text=fmt_h(hrs), font=(Picker.FONT[0], 14, "bold"), bg="#ffffff",
                         anchor="e").grid(row=r, column=5, sticky="e", padx=12, pady=(10, 2))
                r += 1
            bk, op = it["bk"], it["op"]
            moved = op == "create" and (min_to_hm(it["from"]), min_to_hm(it["to"])) != (bk["from"], bk["to"])
            badge = {"create": ("＋ neu", Picker.ACCENT), "update": ("✎ ändern", "#1565c0"),
                     "delete": ("✕ löschen", "#c62828")}[op]
            if skip:
                badge = ("⚠ bleibt offen", "#c62828")
            if op == "delete":
                _, rv, rb = parse_ref(it["ref"])
                when = f"{rv}–{rb}"
            else:
                when = f"{min_to_hm(it['from'])}–{min_to_hm(it['to'])}"
                if op == "update" and it["ref"]:
                    rd, rv, rb = parse_ref(it["ref"])
                    if (rd, rv, rb) != (it["date"], when[:5], when[-5:]):
                        when = f"{when}   (war {'' if rd == it['date'] else f'{rd:%d.%m.} '}{rv}–{rb})"
            hrs = "" if op == "delete" else fmt_h((it["to"] - it["from"]) / 60)
            vals = ["", badge[0], when, f"{split_name(bk['project'])[0]}  ·  {bk['task']}",
                    bk["note"] or ("" if op == "delete" else "⚠ ohne Bemerkung"), hrs]
            labs = []
            for c, v in enumerate(vals):
                fg = "#1b1b1b"
                if c == 1:
                    fg = badge[1]
                elif c == 4 and not bk["note"]:
                    fg = "#8a5a00"
                elif (op == "delete" or skip) and c > 1:
                    fg = "#9aa39a"
                lab = tk.Label(inner, text=v, font=Picker.FONT_SMALL, bg="#ffffff", anchor="w", fg=fg)
                lab.grid(row=r, column=c, sticky="w" if c < 5 else "e", padx=(12 if c == 0 else 6, 12), pady=2)
                labs.append(lab)
            if moved and not skip:
                labs[2].configure(fg="#1565c0")
            if skip:
                labs[2].configure(text=f"{bk['from']}–{bk['to']}")
            else:
                self.rows[i] = labs[0]
            r += 1
        inner.columnconfigure(4, weight=1)
        n = {k: sum(1 for x in self.plan if x["op"] == k) for k in ("create", "update", "delete")}
        parts = [f"{n['create']} neu" if n["create"] else "", f"{n['update']} geändert" if n["update"] else "",
                 f"{n['delete']} löschen" if n["delete"] else ""]
        days = len({x["date"] for x in self.plan})
        info = f"{', '.join(x for x in parts if x)} – an {days} Tag{'en' if days != 1 else ''}."
        if self.arrange and any(x["op"] == "create" and min_to_hm(x["from"]) != x["bk"]["from"]
                                for x in self.plan):
            info += "  Blau = Uhrzeit wird wegen einer Überschneidung verschoben."
        if errors and not self.plan:
            self.say("⚠  " + "  ".join(sorted(set(errors))), "#c62828")
            self.enable(False)
        elif errors:                             # Rest übertragen, Problemfälle bleiben offen
            self.say(f"{info}\n⚠  {len(self.skipped)} bleibt offen: " + "  ".join(sorted(set(errors))) +
                     "  Bitte in der Übersicht anpassen.", "#c62828")
            self.enable(True)
        else:
            self.say(info, "#5f6b5f")
            self.enable(True)

    def say(self, text, color):
        self.msg.configure(text=text, fg=color or "#5f6b5f")

    def enable(self, on, refresh_only=False):
        """refresh_only: nichts zu übertragen – der Hauptknopf holt nur Projekte und Budgets."""
        self.refresh_only = refresh_only
        self.b_go.configure(text="  ⟳  Projekte & Budgets aktualisieren  " if refresh_only
                            else "  ▶  Übertragen  ")
        for b, prim in ((self.b_go, True), (self.b_mark, False)):
            act = on and (prim or not refresh_only)
            b.configure(cursor="hand2" if act else "arrow",
                        bg=(Picker.ACCENT if prim else "#e4e8e4") if act else "#d5dbd5",
                        fg=("#ffffff" if prim else "#3b443b") if act else "#9aa39a")
        self.enabled = on
        if hasattr(self, "cb_upd"):
            self.toggle_upd(redraw=False)

    def refresh_params(self):
        """Was der Browser neben dem Übertrag aus ZEP lesen soll (siehe ZepWorker.refresh_data)."""
        ps = self.app.projects
        return {"known": [t["id"] for p in ps for t in p.get("tasks", [])],
                "skip": [p["id"] for p in ps if p.get("hidden")],
                "pids": [p["id"] for p in ps if not p.get("hidden")]}

    def apply_data(self, struct, pages):
        """Ergebnis aus ZEP übernehmen: projects.json abgleichen, budget.json schreiben.
        Gibt einen kurzen Text für die Statuszeile zurück."""
        notes = []
        if struct and struct.get("projects"):
            try:
                data = json.loads(json.dumps(self.app.data))
                changes = merge_projects(data, struct, str(self.app.cfg["booking"].get("activity_id", "10")))
                if data != self.app.data:
                    backup_file(PROJECTS_FILE, "projects")
                    save_json(PROJECTS_FILE, data)
                    self.app.data.clear()
                    self.app.data.update(data)
                    self.app.projects = self.app.data["projects"]
                for c in changes:
                    log(f"⟳ projects.json: {c}")
                if changes:
                    shown = "; ".join(changes[:3]) + (f" und {len(changes) - 3} weitere" if len(changes) > 3 else "")
                    notes.append(f"Projektliste: {shown}")
                else:
                    notes.append("Projektliste unverändert")
            except (OSError, KeyError, TypeError) as e:
                log(f"⚠ projects.json nicht aktualisiert: {e}")
                notes.append("Projektliste nicht aktualisiert")
        else:
            notes.append("Projektliste nicht gelesen")
        if pages:
            try:
                budget, failed = build_budget(pages, load_json(BUDGET_FILE, {}))
                save_json(BUDGET_FILE, budget)
                n = sum(1 for t in budget["tasks"].values() if t.get("plan") is not None)
                log(f"⟳ budget.json: {n} Vorgänge mit Budget"
                    + (f", nicht lesbar: {', '.join(failed)}" if failed else ""))
                notes.append(f"Budgets aktualisiert ({n} Vorgänge)"
                             + (f", {len(failed)} Projekt(e) nicht lesbar" if failed else ""))
            except OSError as e:
                log(f"⚠ budget.json nicht geschrieben: {e}")
                notes.append("Budgets nicht gespeichert")
        else:
            notes.append("Budgets nicht gelesen")
        return "  ·  ".join(notes)

    # ---------- Aktionen
    def mark_row(self, i, ok):
        lab = self.rows.get(i)
        if lab:
            lab.configure(text="✓" if ok else ("…" if ok is None else "✕"),
                          fg=Picker.ACCENT if ok else ("#5f6b5f" if ok is None else "#c62828"))

    def apply(self, it):
        """Erledigten Auftrag in der CSV nachziehen: gelöscht -> Zeile weg; sonst als übertragen
        markieren, ZEP-Stand merken und ggf. die angeordneten Uhrzeiten übernehmen."""
        rows = read_csv()
        i = find_booking(rows, it["bk"])
        if it["op"] == "delete":
            del rows[i]
        else:
            row = rows[i]
            row["from"] = f"{min_to_hm(it['from'])}:00"
            row["to"] = "23:59:59" if it["to"] >= 1440 else f"{min_to_hm(it['to'])}:00"
            row["duration_h"] = f"{(it['to'] - it['from']) / 60:.2f}".replace(".", ",")
            row["zep"] = datetime.now().isoformat(timespec="seconds")
            row["zep_ref"] = f"{it['date'].isoformat()} {min_to_hm(it['from'])}-{min_to_hm(it['to'])}"
            row["zep_del"] = ""
        write_csv(rows)

    def mark_only(self):
        from tkinter import messagebox
        if self.running or not self.enabled or self.refresh_only:
            return
        if not messagebox.askyesno(
                "Als übertragen markieren",
                f"{len(self.plan)} Aufträge als erledigt markieren, ohne ZEP anzufassen?\n\n"
                "Nur verwenden, wenn ZEP bereits so aussieht (neue/geänderte Buchungen stehen dort, "
                "zu löschende sind dort schon weg)."
                + ("\nDie Uhrzeiten werden wie angezeigt übernommen." if self.arrange else ""),
                icon="question", default="no", parent=self.win):
            return
        try:
            for it in self.plan:
                self.apply(it)
        except (OSError, LookupError) as e:
            messagebox.showerror("Nicht möglich", f"{e}\n\nIst buchungen.csv gerade in Excel geöffnet?",
                                 parent=self.win)
            return
        log(f"✓ {len(self.plan)} Buchungen als an ZEP übertragen markiert")
        self.refresh()
        self.ov.set_view(self.ov.view)

    def start(self):
        from tkinter import messagebox
        if self.running or not self.enabled:
            return
        if not self.refresh_only and not messagebox.askyesno(
                "An ZEP übertragen",
                f"{len(self.plan)} Aufträge jetzt in ZEP ausführen (neu buchen, ändern, löschen)?\n\n"
                "Dazu öffnet sich ein eigenes Browserfenster. Beim ersten Mal bitte dort bei ZEP "
                "anmelden. Das Fenster während des Übertrags nicht bedienen."
                + ("\n\nAnschließend werden Projektliste und Restbudgets aus ZEP aktualisiert." if self.upd else ""),
                icon="question", default="yes", parent=self.win):
            return
        self.running = True
        self.stop_evt.clear()
        self.done_n, self.data_note, self.failed = 0, "", []
        only = self.refresh_only
        self.enable(False, refresh_only=only)
        self.b_close.configure(text="  ■  Stoppen  ")
        self.entries = [] if only else [zep_entry(it, self.app.cfg) for it in self.plan]
        self.worker = ZepWorker(self.entries, self.app.cfg, self.q, self.stop_evt,
                                self.refresh_params() if only or self.upd else None)
        self.worker.start()
        log("⟳ ZEP: Projekte und Budgets werden aktualisiert" if only
            else f"⇪ ZEP-Übertrag gestartet: {len(self.entries)} Buchungen")
        self.root.after(200, self.poll)

    def poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                kind = m[0]
                if kind == "status":
                    self.say(m[1], "#1565c0")
                elif kind == "busy":
                    self.mark_row(m[1], None)
                    it = self.plan[m[1]]
                    verb = {"create": "Buche", "update": "Ändere", "delete": "Lösche"}[it["op"]]
                    self.say(f"{verb} {m[1] + 1}/{len(self.plan)}: {it['date']:%d.%m.} "
                             f"{min_to_hm(it['from'])}–{min_to_hm(it['to'])} …", "#1565c0")
                elif kind == "ok":
                    try:
                        self.apply(self.plan[m[1]])
                    except (OSError, LookupError) as e:
                        self.finish(f"⚠  In ZEP gebucht, aber buchungen.csv nicht aktualisierbar ({e}). "
                                    "Bitte die Datei schließen und diese Buchung danach als übertragen markieren.",
                                    "#c62828")
                        self.stop_evt.set()
                        return
                    self.done_n += 1
                    self.mark_row(m[1], True)
                elif kind == "fail":             # bleibt offen, der Übertrag läuft weiter
                    self.mark_row(m[1], False)
                    it = self.plan[m[1]]
                    self.failed.append(f"{it['date']:%d.%m.} {min_to_hm(it['from'])} "
                                       f"{split_name(it['bk']['project'])[0]}: {m[2]}")
                    log(f"⚠ ZEP: {self.failed[-1]} – bleibt offen")
                elif kind == "data":
                    self.say("Projekte und Budgets werden übernommen …", "#1565c0")
                    self.data_note = self.apply_data(m[1], m[2])
                elif kind == "fatal":
                    self.finish("⚠  " + m[1] + self.fail_text(), "#c62828")
                    return
                elif kind == "done":
                    word = "Fertig" if m[1] == "fertig" else "Gestoppt"
                    text = (f"✓  {word}." if self.refresh_only else
                            f"✓  {word}: {self.done_n} von {len(self.plan)} Aufträgen in ZEP erledigt.")
                    if self.failed:
                        text = text.replace("✓", "⚠", 1) + self.fail_text()
                    self.finish(text, "#c62828" if self.failed else
                                Picker.ACCENT if m[1] == "fertig" else "#8a5a00")
                    return
        except queue.Empty:
            pass
        self.ov.touch()
        self.root.after(200, self.poll)

    def fail_text(self):
        if not getattr(self, "failed", None):
            return ""
        more = f"  (+{len(self.failed) - 3} weitere, siehe buzzer.log)" if len(self.failed) > 3 else ""
        return (f"\n{len(self.failed)} nicht gebucht, bleiben offen: " + "  ·  ".join(self.failed[:3]) + more)

    def finish(self, text, color):
        self.running = False
        if not self.refresh_only:
            log(f"⇪ ZEP-Übertrag beendet: {self.done_n} von {len(self.plan)} übertragen")
        if self.data_note:
            text += "\n" + self.data_note
        if self.win is None:
            return
        self.b_close.configure(text="  Schließen  ")
        if self.ov.is_open():
            self.ov.set_view(self.ov.view)
        keep = text
        self.refresh()                       # zeigt die noch offenen Buchungen
        self.say(keep, color)

    def close(self):
        if self.running:                     # erst nach dem aktuellen Eintrag anhalten
            self.stop_evt.set()
            self.say("Wird nach dem aktuellen Eintrag gestoppt …", "#8a5a00")
            return
        if self.win is not None:
            save_geometry(self.win, "zep_dialog")
            try:
                self.win.grab_release()
            except Exception:
                pass
            self.win.destroy()
        self.win = None
        if self.ov.zepdlg is self:
            self.ov.zepdlg = None
        self.ov.touch()


class BookingEditor:
    """Dialog zum Bearbeiten (bk gesetzt) oder Hinzufügen einer Buchung – Maus/Tastatur.
    Von/Bis ändern -> Dauer rechnet mit; Dauer ändern -> Bis rechnet mit."""

    BG = "#f6f7f6"

    def __init__(self, overview, bk=None, day=None):
        import tkinter as tk
        from tkinter import ttk
        self.ov, self.app, self.bk = overview, overview.app, bk
        self.raw = bk["raw"] if bk else {}
        b = self.app.cfg["booking"]
        last = load_json(LAST_FILE, {})

        w = tk.Toplevel(overview.win, bg=self.BG)
        self.win = w
        title = "Buchung bearbeiten" if bk else "Buchung hinzufügen"
        w.title(f"timeBuzzer – {title}")
        w.transient(overview.win)
        w.attributes("-topmost", True)
        w.resizable(False, False)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda ev: self.close())
        w.bind("<Return>", lambda ev: self.save())
        w.bind("<Key>", lambda ev: overview.touch(), add="+")
        pad = dict(padx=22)
        tk.Label(w, text=title, font=Picker.FONT_TITLE, bg=self.BG, anchor="w").pack(
            fill="x", pady=(18, 8), **pad)

        box = tk.Frame(w, bg="#ffffff", highlightthickness=1, highlightbackground="#dfe3df")
        box.pack(fill="x", **pad)
        box.columnconfigure(1, weight=1)
        lab = lambda r, t: tk.Label(box, text=t, font=Picker.FONT_SMALL, fg="#5f6b5f", bg="#ffffff",
                                    anchor="w").grid(row=r, column=0, sticky="w", padx=(14, 12), pady=8)
        self.root_font = Picker.FONT
        w.option_add("*TCombobox*Listbox.font", Picker.FONT)
        st = ttk.Style(w)
        st.configure("Edit.TCombobox", padding=4, arrowsize=16)
        st.map("Edit.TCombobox", fieldbackground=[("readonly", "#ffffff")],
               selectbackground=[("readonly", "#ffffff")], selectforeground=[("readonly", "#1b1b1b")])

        # --- Projekt / Vorgang
        self.projects = self._project_choices()
        lab(0, "Projekt")
        self.cb_proj = ttk.Combobox(box, state="readonly", font=Picker.FONT, width=62, style="Edit.TCombobox",
                                    values=[t for t, _ in self.projects])
        self.cb_proj.grid(row=0, column=1, sticky="ew", padx=(0, 14), pady=(12, 6))
        lab(1, "Vorgang")
        trow = tk.Frame(box, bg="#ffffff")
        trow.grid(row=1, column=1, sticky="ew", padx=(0, 14), pady=6)
        self.cb_task = ttk.Combobox(trow, state="readonly", font=Picker.FONT, width=62, style="Edit.TCombobox")
        self.cb_task.pack(side="left", fill="x", expand=True)
        pid = str(self.raw.get("project_id") or last.get("project_id") or "")
        pi = next((i for i, (_, p) in enumerate(self.projects) if str(p["id"]) == pid), 0)
        self.cb_proj.current(pi)
        self._fill_tasks(str(self.raw.get("project_task_id") or last.get("task_id") or ""))
        self.cb_proj.bind("<<ComboboxSelected>>", lambda ev: (self._fill_tasks(None), self.validate()))
        self.cb_task.bind("<<ComboboxSelected>>", lambda ev: (self._upd_fakt(), self.validate()))
        self.cb_proj.bind("<<ComboboxSelected>>", lambda ev: self._upd_fakt(), add="+")

        # --- Datum / Von / Bis / Dauer
        lab(2, "Zeit")
        tf = tk.Frame(box, bg="#ffffff")
        tf.grid(row=2, column=1, sticky="w", pady=6)

        def entry(width, value, label=None):
            if label:
                tk.Label(tf, text=label, font=Picker.FONT_SMALL, fg="#5f6b5f", bg="#ffffff").pack(
                    side="left", padx=(14, 6))
            e = tk.Entry(tf, font=Picker.FONT, width=width, relief="flat", justify="center",
                         highlightthickness=1, highlightbackground="#cfd5cf",
                         highlightcolor=Picker.ACCENT)
            e.insert(0, value)
            e.pack(side="left", ipady=5)
            return e

        if bk:
            d0, f0, t0 = bk["date"], bk["from"], bk["to"]
        else:                                    # neue Buchung: nach der letzten des Tages
            d0 = day or datetime.now().date()
            ends = [x["to"] for x in load_bookings()[0] if x["date"] == d0]
            f0 = max(ends) if ends else "08:00"
            f0 = "23:00" if f0 >= "24:00" else f0
            t0 = min_to_hm(min(1440, hm_to_min(f0) + 60))
        self.e_date = entry(11, f"{d0:%d.%m.%Y}")
        self.e_from = entry(6, f0, "Von")
        self.e_to = entry(6, t0, "Bis")
        self.e_dur = entry(6, "", "Dauer")
        tk.Label(tf, text="h", font=Picker.FONT, bg="#ffffff").pack(side="left", padx=(6, 0))
        self._sync("dur")
        for e in (self.e_from, self.e_to):
            e.bind("<KeyRelease>", lambda ev: self._sync("dur"), add="+")
        self.e_dur.bind("<KeyRelease>", lambda ev: self._sync("to"), add="+")
        self.e_date.bind("<KeyRelease>", lambda ev: self.validate(), add="+")

        # --- Einsatzort
        lab(3, "Einsatzort")
        lf = tk.Frame(box, bg="#ffffff")
        lf.grid(row=3, column=1, sticky="w", pady=6)
        self.loc = self.raw.get("work_location") or b.get("work_location", "remote")
        self.loc_btns = {}
        for val, text in LOCATIONS:
            bt = tk.Label(lf, text=f"  {text}  ", font=Picker.FONT_SMALL, padx=10, pady=5,
                          cursor="hand2")
            bt.pack(side="left", padx=(0, 6))
            bt.bind("<Button-1>", lambda ev, v=val: self._set_loc(v))
            self.loc_btns[val] = bt
        self._set_loc(self.loc)
        # --- Fakturierbarkeit (rechts daneben, gleiche Darstellung; fest in ZEP = nur ein Wert)
        tk.Label(lf, text="Fakturierbarkeit", font=Picker.FONT_SMALL, fg="#5f6b5f", bg="#ffffff").pack(
            side="left", padx=(22, 8))
        self.fakt_btns = {}
        for val, text in FAKT_OPTIONS:
            bt = tk.Label(lf, text=f"  {text}  ", font=Picker.FONT_SMALL, padx=10, pady=5, cursor="hand2")
            bt.pack(side="left", padx=(0, 6))
            bt.bind("<Button-1>", lambda ev, v=val: self._set_fakt(v, user=True))
            self.fakt_btns[val] = bt
        self.fakt_hint = tk.Label(lf, text="", font=Picker.FONT_SMALL, fg="#8a948a", bg="#ffffff")
        self.fakt_hint.pack(side="left")
        self.fakt, self.fakt_fixed = True, False
        self._upd_fakt(initial=True)

        # --- Bemerkung
        lab(4, "Bemerkung")
        self.e_note = tk.Entry(box, font=Picker.FONT, relief="flat", highlightthickness=1,
                               highlightbackground="#cfd5cf", highlightcolor=Picker.ACCENT)
        self.e_note.insert(0, bk["note"] if bk else "")
        self.e_note.grid(row=4, column=1, sticky="ew", padx=(0, 14), pady=(6, 12), ipady=5)

        self.msg = tk.Label(w, text="", font=Picker.FONT_SMALL, bg=self.BG, anchor="w",
                            justify="left", wraplength=760)
        self.msg.pack(fill="x", pady=(8, 0), **pad)
        if bk and bk.get("ref"):
            tk.Label(w, text="✓  Steht bereits in ZEP – Änderungen werden beim nächsten "
                             "„An ZEP“ dort nachgezogen.", font=Picker.FONT_SMALL, fg="#1565c0",
                     bg="#e3f2fd", anchor="w", justify="left", wraplength=760, padx=10, pady=6).pack(
                fill="x", pady=(8, 0), **pad)

        bar = tk.Frame(w, bg=self.BG)
        bar.pack(fill="x", pady=(10, 18), **pad)
        self.btn_save = tk.Label(bar, text="  ✔  Speichern  ", font=Picker.FONT, padx=14, pady=7,
                                 bg=Picker.ACCENT, fg="#ffffff", cursor="hand2")
        self.btn_save.pack(side="right")
        self.btn_save.bind("<Button-1>", lambda ev: self.save())
        cancel = tk.Label(bar, text="  Abbrechen  ", font=Picker.FONT, padx=14, pady=7,
                          bg="#e4e8e4", fg="#3b443b", cursor="hand2")
        cancel.pack(side="right", padx=(0, 10))
        cancel.bind("<Button-1>", lambda ev: self.close())
        tk.Label(bar, text="Enter = speichern   ·   Esc = abbrechen", font=Picker.FONT_SMALL,
                 fg="#8a948a", bg=self.BG).pack(side="left")

        self.validate()
        w.update_idletasks()
        ow = overview.win
        x = ow.winfo_rootx() + max(0, (ow.winfo_width() - w.winfo_reqwidth()) // 2)
        y = ow.winfo_rooty() + max(0, (ow.winfo_height() - w.winfo_reqheight()) // 3)
        w.geometry(f"+{x}+{y}")
        bring_to_front(w)
        try:
            w.grab_set()                         # Übersicht dahinter ist solange gesperrt
        except Exception:
            pass
        (self.e_note if bk else self.e_from).focus_set()

    # ---------- Auswahllisten
    def _project_choices(self):
        """Eingeblendete Projekte; das Projekt der Buchung immer mit dabei (auch wenn
        ausgeblendet oder nicht mehr in projects.json)."""
        out = []
        cur = str(self.raw.get("project_id") or "")
        for p in self.app.projects:
            if not p.get("hidden") or str(p["id"]) == cur:
                code, desc = split_name(p.get("label") or p["name"])
                out.append((f"{code}  ·  {desc}" if code else desc, p))
        if cur and not any(str(p["id"]) == cur for _, p in out):
            name = self.raw.get("project", cur)
            out.insert(0, (name, {"id": cur, "name": name, "tasks": [
                {"id": self.raw.get("project_task_id", ""), "name": self.raw.get("task", "")}]}))
        return out

    def project(self):
        return self.projects[self.cb_proj.current()][1]

    def _fill_tasks(self, prefer_id):
        p = self.project()
        cur_p = str(self.raw.get("project_id") or "")
        cur_t = str(self.raw.get("project_task_id") or "")
        self.tasks = [t for t in p.get("tasks", [])
                      if not t.get("hidden") or (str(p["id"]) == cur_p and str(t["id"]) == cur_t)]
        if not self.tasks:
            self.tasks = list(p.get("tasks", []))
        self.cb_task.configure(values=[App.task_label(t) for t in self.tasks])
        i = next((n for n, t in enumerate(self.tasks) if str(t["id"]) == str(prefer_id)), 0)
        if self.tasks:
            self.cb_task.current(i)
        self._upd_fakt()

    def _upd_fakt(self, initial=False):
        """Vorbelegung/Sperre der Fakturierbarkeit passend zum gewählten Vorgang."""
        t = self.task()
        if not hasattr(self, "fakt_btns") or t is None:
            return
        b = self.app.cfg["booking"]
        idx = fakt_index(self.app.data)
        same = str(t["id"]) == str(self.raw.get("project_task_id"))
        act = (self.raw.get("activity_id") if same and self.raw.get("activity_id")
               else str(t.get("default_activity") or b.get("activity_id", "10")))
        default, self.fakt_fixed = fakt_choice(idx, t["id"], act, b.get("billable", True))
        if self.fakt_fixed:
            value = default
        elif same and self.raw:                 # bestehende Buchung: ihre Einstellung
            value = row_billable(idx, dict(self.raw, activity_id=act))
        elif initial or not getattr(self, "fakt_touched", False):
            value = default
        else:
            value = self.fakt
        self._set_fakt(value)

    def _set_fakt(self, val, user=False):
        if user:
            if self.fakt_fixed:
                return
            self.fakt_touched = True
        self.fakt = val
        for bt in self.fakt_btns.values():
            bt.pack_forget()
        for v, bt in self.fakt_btns.items():
            on = v == val
            if self.fakt_fixed and not on:      # fest in ZEP: nur der vorgegebene Wert
                continue
            bt.pack(side="left", padx=(0, 6), before=self.fakt_hint)
            bt.configure(bg=Picker.ACCENT if on else "#e4e8e4", fg="#ffffff" if on else "#3b443b",
                         cursor="arrow" if self.fakt_fixed else "hand2")
        self.fakt_hint.configure(text="fest in ZEP" if self.fakt_fixed else "")

    def task(self):
        i = self.cb_task.current()
        return self.tasks[i] if 0 <= i < len(self.tasks) else None

    def _set_loc(self, val):
        self.loc = val
        for v, bt in self.loc_btns.items():
            on = v == val
            bt.configure(bg=Picker.ACCENT if on else "#e4e8e4", fg="#ffffff" if on else "#3b443b")

    # ---------- Zeiten
    def _set(self, entry, text):
        if entry.get() != text:
            entry.delete(0, "end")
            entry.insert(0, text)

    def _sync(self, target):
        """target 'dur': Dauer aus Von/Bis; target 'to': Bis aus Von + Dauer."""
        self.ov.touch()
        try:
            f = hm_to_min(self.e_from.get())
            if target == "dur":
                t = hm_to_min(self.e_to.get(), end=True)
                if t > f:
                    self._set(self.e_dur, f"{(t - f) / 60:.2f}".replace(".", ","))
            else:
                t = f + round(parse_hours(self.e_dur.get()) * 60)
                if t <= 1440:
                    self._set(self.e_to, min_to_hm(t))
        except (ValueError, IndexError):
            pass
        self.validate()

    def collect(self):
        """Eingaben prüfen -> (fehler, hinweis, werte)."""
        try:
            d = parse_date(self.e_date.get())
        except ValueError:
            return "Datum als TT.MM.JJJJ eingeben.", None, None
        try:
            f = hm_to_min(self.e_from.get())
            t = hm_to_min(self.e_to.get(), end=True)
        except ValueError:
            return "Zeiten als HH:MM eingeben (z. B. 08:15).", None, None
        if t <= f:
            return "„Bis“ muss nach „Von“ liegen (Buchungen über Mitternacht bitte aufteilen).", None, None
        try:
            if abs(parse_hours(self.e_dur.get()) * 60 - (t - f)) > 1:
                return "Dauer passt nicht zu Von/Bis.", None, None
        except ValueError:
            return "Dauer als Stunden eingeben (z. B. 1,25 oder 1:15).", None, None
        if not self.task():
            return "Bitte einen Vorgang wählen.", None, None
        warn = None
        others = [x for x in load_bookings()[0] if x["date"] == d
                  and not (self.bk and x["raw"] == self.bk["raw"])]
        for x in others:
            xf, xt = hm_to_min(x["from"]), hm_to_min(x["to"], end=True)
            if f < xt and xf < t:
                warn = (f"Überschneidet sich mit {x['from']}–{x['to']} "
                        f"({split_name(x['project'])[0] or x['project']} · {x['task']}).")
                break
        return None, warn, {"date": d, "from": f, "to": t}

    def validate(self):
        if not hasattr(self, "msg"):             # Dialog wird noch aufgebaut
            return None
        err, warn, _ = self.collect()
        if err:
            self.msg.configure(text=f"⚠  {err}", fg="#c62828", bg=self.BG)
            self.btn_save.configure(bg="#a5b3a5", cursor="arrow")
        else:
            self.msg.configure(text=f"⚠  {warn}" if warn else "", fg="#8a5a00",
                               bg="#fff3c4" if warn else self.BG)
            self.btn_save.configure(bg=Picker.ACCENT, cursor="hand2")
        return err

    # ---------- Speichern
    def save(self):
        from tkinter import messagebox
        err, _, v = self.collect()
        if err:
            self.validate()
            return
        p, t = self.project(), self.task()
        b = self.app.cfg["booking"]
        same = (str(p["id"]) == str(self.raw.get("project_id"))
                and str(t["id"]) == str(self.raw.get("project_task_id")))
        act = (self.raw.get("activity_id") if same and self.raw.get("activity_id")
               else str(t.get("default_activity") or b.get("activity_id", "")))
        mins = v["to"] - v["from"]
        row = {"date": v["date"].isoformat(),
               "from": f"{min_to_hm(v['from'])}:00",
               "to": "23:59:59" if v["to"] >= 1440 else f"{min_to_hm(v['to'])}:00",
               "duration_h": f"{mins / 60:.2f}".replace(".", ","),
               "project": p.get("label") or p["name"],
               "task": t.get("label") or t["name"],
               "note": self.e_note.get().strip(),
               "project_id": p["id"], "project_task_id": t["id"], "activity_id": act,
               "billable": "ja" if self.fakt else "nein",
               "work_location": self.loc}
        try:
            save_booking(row, self.bk)
        except (OSError, LookupError) as e:
            messagebox.showerror("Speichern nicht möglich",
                                 f"{e}\n\nIst buchungen.csv gerade in Excel geöffnet?", parent=self.win)
            return
        log(f"✎ Buchung {'geändert' if self.bk else 'hinzugefügt'}: {row['date']} "
            f"{row['from'][:5]}–{min_to_hm(v['to'])}  {split_name(row['project'])[0]} / {row['task']}")
        self.close()
        self.ov.day = v["date"]
        self.ov.month = v["date"].replace(day=1)
        if self.ov.is_open():
            self.ov.set_view("day")

    def close(self):
        if self.win is not None:
            try:
                self.win.grab_release()
            except Exception:
                pass
            self.win.destroy()
        self.win = None
        if self.ov.editor is self:
            self.ov.editor = None
        self.ov.touch()


class Overview:
    """Übersicht Monat / Heute: Stunden pro Projekt + Kreisgrafik.
    Drehrad schaltet die Ansicht um, Knopf schließt."""

    VIEWS = ("day", "month")
    BG = "#f6f7f6"

    def __init__(self, root, app):
        self.root, self.app = root, app
        self.win = self.body = None
        self.view, self.last_activity = "day", 0.0
        self.editor = self.zepdlg = None

    def editing(self):
        """Ein Dialog (Bearbeiten oder ZEP-Übertrag) ist offen -> Knopf/Drehrad/Timeout ruhen."""
        return ((self.editor is not None and self.editor.win is not None)
                or (self.zepdlg is not None and self.zepdlg.win is not None))

    def open_zep(self):
        if self.editing():
            return
        self.touch()
        self.zepdlg = ZepDialog(self)

    def edit(self, bk=None):
        """Bearbeiten-Dialog öffnen (bk=None: neue Buchung am angezeigten Tag)."""
        if self.editing():
            return
        self.touch()
        self.editor = BookingEditor(self, bk, self.day)

    def is_open(self):
        return self.win is not None

    def touch(self):
        self.last_activity = time.monotonic()

    def idle_for(self):
        return time.monotonic() - self.last_activity

    def color_for(self, pid):
        ids = [str(p["id"]) for p in self.app.projects]
        idx = ids.index(pid) if pid in ids else (abs(hash(pid)) % len(PALETTE))
        return PALETTE[idx % len(PALETTE)]

    def open(self, view="day"):
        import tkinter as tk
        self.close()
        w = tk.Toplevel(self.root, bg=self.BG)
        w.title("timeBuzzer – Übersicht")
        w.attributes("-topmost", True)
        w.bind("<Escape>", lambda ev: self.close())
        w.protocol("WM_DELETE_WINDOW", self.close)
        self.win = w
        # Unterleiste zuerst unten verankern, damit sie beim Verkleinern sichtbar bleibt
        today = datetime.now().date()
        self.day, self.month = today, today.replace(day=1)      # beim Öffnen immer heute
        tk.Label(w, text="Drehen = Tag / Monat   ·   ◀ ▶ = blättern   ·   "
                         "Zeile anklicken = bearbeiten   ·   Drücken = schließen",
                 font=Picker.FONT_SMALL, fg="#8a948a", bg=self.BG).pack(side="bottom", pady=(2, 14))
        bar = tk.Frame(w, bg=self.BG)
        bar.pack(side="bottom", pady=(6, 4))
        self.pills = {}

        def arrow(text, delta):
            lab = tk.Label(bar, text=text, font=(Picker.FONT[0], 13), padx=14, pady=8,
                           bg="#e4e8e4", fg="#3b443b", cursor="hand2")
            lab.pack(side="left", padx=(4, 10) if delta < 0 else (10, 4))
            lab.bind("<Button-1>", lambda ev: self.shift(delta))
            return lab
        self.arrows = {-1: arrow("◀", -1)}
        for v in ("day", "month"):
            lab = tk.Label(bar, font=Picker.FONT, padx=14, pady=6, width=12, cursor="hand2")
            lab.pack(side="left", padx=4)
            lab.bind("<Button-1>", lambda ev, v=v: self.set_view(v))
            self.pills[v] = lab
        self.arrows[+1] = arrow("▶", +1)
        self.zep_btn = tk.Label(bar, font=Picker.FONT_SMALL, padx=12, pady=8, cursor="hand2",
                                bg="#e3f2fd", fg="#1565c0")
        self.zep_btn.pack(side="left", padx=(28, 4))
        self.zep_btn.bind("<Button-1>", lambda ev: self.open_zep())
        w.bind("<Left>", lambda ev: self.shift(-1))
        w.bind("<Right>", lambda ev: self.shift(+1))
        self.body = tk.Frame(w, bg=self.BG)
        self.body.pack(side="top", fill="both", expand=True, padx=22, pady=(16, 4))

        w.resizable(True, True)
        w.minsize(760, 460)
        restore_geometry(w, "overview", default=(1300, 820))
        self.set_view(view)
        bring_to_front(w)

    def data_range(self, allb=None):
        """Blätterbereich: erster bis letzter Tag mit Buchungen (heute immer eingeschlossen)."""
        today = datetime.now().date()
        dates = [b["date"] for b in (allb if allb is not None else load_bookings()[0])]
        return min(dates + [today]), max(dates + [today]), sorted(set(dates))

    def target(self, delta):
        """Ziel beim Blättern um delta – oder None, wenn außerhalb der erfassten Daten."""
        lo, hi, _ = self.data_range()
        if self.view == "day":
            new = self.day + timedelta(days=delta)
            return new if lo <= new <= hi else None
        m = self.month.year * 12 + self.month.month - 1 + delta
        new = self.month.replace(year=m // 12, month=m % 12 + 1)
        return new if lo.replace(day=1) <= new <= hi.replace(day=1) else None

    def shift(self, delta):
        """Mit ◀ / ▶ einen Tag bzw. Monat blättern – nur innerhalb der erfassten Daten."""
        new = self.target(delta)
        if new is None:
            return
        if self.view == "day":
            self.day, self.month = new, new.replace(day=1)   # Monat folgt dem Tag
        else:
            self.month = new
        self.set_view(self.view)

    def move(self, delta):
        i = self.VIEWS.index(self.view) + (1 if delta > 0 else -1)
        if 0 <= i < len(self.VIEWS):
            self.set_view(self.VIEWS[i])
        self.touch()

    def close(self):
        if self.zepdlg is not None and self.zepdlg.running:
            return                                      # Übertrag läuft – Übersicht bleibt offen
        if self.zepdlg is not None and self.zepdlg.win is not None:
            self.zepdlg.close()
        if self.editor is not None and self.editor.win is not None:
            self.editor.close()
        if self.win is not None:
            save_geometry(self.win, "overview")
            self.win.destroy()
        self.win = self.body = None

    # ---------- Darstellung
    def open_day(self, d):
        """Klick auf einen Tagesbalken: zur Tagesansicht dieses Tages."""
        self.day, self.month = d, d.replace(day=1)
        self.set_view("day")

    def set_view(self, view):
        import tkinter as tk
        self.view = view
        self.touch()
        today = datetime.now().date()
        allb, bad = load_bookings()
        lo, hi, dates = self.data_range(allb)
        if view == "day":
            if (self.day.year, self.day.month) != (self.month.year, self.month.month):
                # von einem anderen Monat kommend: letzter Tag dieses Monats mit Buchungen
                in_month = [x for x in dates if (x.year, x.month) == (self.month.year, self.month.month)]
                if in_month:
                    self.day = in_month[-1]
                elif self.month == today.replace(day=1):
                    self.day = today
                else:
                    nxt = (self.month + timedelta(days=32)).replace(day=1)
                    self.day = min(max(nxt - timedelta(days=1), lo), hi)
            self.month = self.day.replace(day=1)            # Monatsknopf folgt dem Tag
        labels = {"day": "Heute" if self.day == today else f"{self.day:%d.%m.}",
                  "month": "Dieser Monat" if self.month == today.replace(day=1)
                  else f"{self.month:%m/%Y}"}
        for v, lab in self.pills.items():
            on = v == view
            lab.configure(text=labels[v], bg=Picker.ACCENT if on else "#e4e8e4",
                          fg="#ffffff" if on else "#3b443b")
        for child in self.body.winfo_children():
            child.destroy()

        n_open = sum(1 for x in load_bookings(include_deleted=True)[0] if x["op"])
        self.zep_btn.configure(text=f"⇪  An ZEP  ({n_open} offen)" if n_open else "⇪  An ZEP  ✓")
        for delta, lab in self.arrows.items():          # Pfeile an den Grenzen ausgrauen
            ok = self.target(delta) is not None
            lab.configure(fg="#3b443b" if ok else "#c4cac4", cursor="hand2" if ok else "arrow")
        d, m = self.day, self.month
        if view == "month":
            rows = [b for b in allb if (b["date"].year, b["date"].month) == (m.year, m.month)]
            gone = []
            title = f"Übersicht {MONTHS[m.month - 1]} {m.year}"
            is_current = m == today.replace(day=1)
        else:
            rows = sorted((b for b in allb if b["date"] == d), key=lambda b: b["from"])
            gone = [b for b in load_bookings(include_deleted=True)[0]
                    if b["op"] == "delete" and parse_ref(b["ref"])[0] == d]
            title = f"{'Heute, ' if d == today else ''}{WEEKDAYS[d.weekday()]} {d:%d.%m.%Y}"
            is_current = d == today

        per = {}
        for b in rows:
            e = per.setdefault(b["pid"], {"project": b["project"], "hours": 0.0, "n": 0})
            e["hours"] += b["hours"]
            e["n"] += 1
        parts = sorted(per.items(), key=lambda kv: -kv[1]["hours"])
        total = sum(e["hours"] for _, e in parts)

        tk.Label(self.body, text=title, font=Picker.FONT_TITLE, bg=self.BG, anchor="w").pack(fill="x")
        sub = (f"Summe {fmt_h(total)}   ·   {len(rows)} Buchung{'en' if len(rows) != 1 else ''}"
               f"   ·   {len(parts)} Projekt{'e' if len(parts) != 1 else ''}")
        tk.Label(self.body, text=sub, font=Picker.FONT_SMALL, fg="#5f6b5f", bg=self.BG,
                 anchor="w").pack(fill="x", pady=(0, 4))
        if bad:
            tk.Label(self.body, text=f"⚠  {bad} Zeile{'n' if bad != 1 else ''} in buchungen.csv "
                                     f"nicht lesbar (Datum/Uhrzeit prüfen)",
                     font=Picker.FONT_SMALL, fg="#c62828", bg=self.BG, anchor="w").pack(fill="x")
        st = load_json(STATE_FILE, {}) if is_current else {}   # „Läuft“ nur bei heute/diesem Monat
        if st.get("start"):
            started = datetime.fromisoformat(st["start"])
            run = str(datetime.now() - started).split(".")[0][:-3]
            sel = st.get("sel", {})
            tk.Label(self.body, text=f"●  Läuft: {split_name(sel.get('project', ''))[0]} · "
                                     f"{sel.get('task', '')}  seit {started:%H:%M}  ({run} h, "
                                     f"noch nicht enthalten)",
                     font=Picker.FONT_SMALL, fg=Picker.ACCENT, bg=self.BG, anchor="w").pack(
                fill="x", pady=(0, 6))

        if view == "day" and (rows or st.get("start")):
            running = datetime.fromisoformat(st["start"]) if st.get("start") else None
            # unten verankern: Kreisgrafik und Tabelle stehen in Tages- und Monatsansicht gleich
            day_timeline(self.body, rows, self.color_for, running, bg=self.BG, day=d,
                         on_click=self.select_booking).pack(side="bottom", fill="x", pady=(12, 0))

        main = tk.Frame(self.body, bg=self.BG)
        main.pack(fill="both", expand=True, pady=(8, 0))
        left = tk.Frame(main, bg=self.BG)
        left.pack(side="left", anchor="n", padx=(0, 22))
        tk.Label(left, text="Projekte", font=("Helvetica", 13, "bold"), fg="#1b1b1b",
                 bg=self.BG).pack()
        canvas = tk.Canvas(left, width=260, height=260, bg=self.BG, highlightthickness=0)
        canvas.pack(pady=(4, 0))
        self.draw_pie(canvas, [(e["hours"], self.color_for(pid)) for pid, e in parts], total)
        # Faktura: fakturierbare Stunden gegen das Soll (Tag 8 h, Monat 160 h; config.json)
        idx = fakt_index(self.app.data)
        billed = sum(b["hours"] for b in rows if row_billable(idx, b["raw"]))
        cfg = self.app.cfg
        target = float(cfg.get("faktura_month_h", 160) if view == "month" else cfg.get("faktura_day_h", 8))
        fcv = tk.Canvas(left, width=260, height=330, bg=self.BG, highlightthickness=0)
        fcv.pack(pady=(26, 0))
        self.draw_fakt(fcv, billed, target, total - billed, unknown=not idx)

        rcol = tk.Frame(main, bg=self.BG)        # rechts: Tabelle (+ im Monat die Tagesbalken darunter)
        rcol.pack(side="left", fill="both", expand=True, anchor="n")
        if view == "month":                  # Tagesbalken: Faktura je Tag gegen das Tages-Soll
            fidx_m = fakt_index(self.app.data)
            box = tk.Frame(rcol, bg=self.BG)
            box.pack(side="bottom", fill="x", pady=(14, 0))
            head = tk.Frame(box, bg=self.BG)
            head.pack(fill="x")
            tk.Label(head, text="Faktura je Tag", font=("Helvetica", 13, "bold"), fg="#1b1b1b",
                     bg=self.BG).pack(side="left")
            for color, text in (("#2e7d32", "fakturierbar"), ("#f4c430", "nicht fakturierbar"),
                                ("#d6dbd6", "Wochenende")):
                tk.Frame(head, width=12, height=12, bg=color).pack(side="left", padx=(16, 5))
                tk.Label(head, text=text, font=Picker.FONT_SMALL, fg="#5f6b5f", bg=self.BG).pack(side="left")
            month_bars(box, m, rows, lambda bk: row_billable(fidx_m, bk["raw"]),
                       float(self.app.cfg.get("faktura_day_h", 8)), bg=self.BG,
                       on_click=self.open_day).pack(fill="x", pady=(4, 0))

        scroll = ScrollFrame(rcol)
        scroll.outer.pack(side="top", fill="both", expand=True, anchor="n")
        self.table_scroll, self.day_rows, self.sel_row = scroll, {}, None
        attach_scroll(self.win, scroll.yscroll, scroll.xscroll, wheel_factor=3)
        right = scroll.inner
        if not rows and not gone:
            tk.Label(right, text="Keine Buchungen in diesem Zeitraum.", font=Picker.FONT,
                     fg="#8a948a", bg="#ffffff", padx=24, pady=24).pack()
            if view == "day":
                self.add_button(right).pack(pady=(0, 20))
            return
        if view == "month":
            budgets = task_budgets()[0]
            extra = []                  # Restbudget der im Monat gebuchten Vorgänge je Projekt
            for pid, _ in parts:
                seen = {}
                for bk in rows:
                    tid = str(bk["raw"].get("project_task_id") or "")
                    if bk["pid"] == pid and tid in budgets and tid not in seen:
                        seen[tid] = bk["task"]
                extra.append([(name, budgets[tid]) for tid, name in seen.items()])
            fidx = fakt_index(self.app.data)
            fakt = {pid: sum(bk["hours"] for bk in rows if bk["pid"] == pid and row_billable(fidx, bk["raw"]))
                    for pid, _ in parts}
            fsum = sum(fakt.values())
            self.table(right, ["", "Projekt", "", "Fakt.", "Nicht fakt.", "Gesamt", "Anteil"],
                       [(self.color_for(pid), *split_name(e["project"]), fmt_h0(fakt[pid]),
                         fmt_h0(e["hours"] - fakt[pid]), fmt_h(e["hours"]),
                         f"{e['hours'] / total * 100:.0f} %" if total else "–") for pid, e in parts],
                       footer=("", "Summe", "", fmt_h(fsum), fmt_h(total - fsum), fmt_h(total), "100 %"),
                       extra=extra)
        else:
            groups = {}
            # Reihenfolge: erste Buchung des Tages zuerst; vorgemerkte Löschungen an ihrer
            # ZEP-Uhrzeit einsortiert (ausgegraut, zählen nicht mit)
            for bk in sorted(rows + gone, key=lambda b: parse_ref(b["ref"])[1]
                             if b["op"] == "delete" else b["from"]):
                groups.setdefault(bk["pid"], []).append(bk)
            self.day_table(right, groups, total, task_budgets())

    @staticmethod
    def mark_row(row, on):
        """Zeile in der Tabelle rot markieren (on) bzw. zurücksetzen."""
        row["marked"] = on
        row["sel"] = False
        for c in row["cells"]:
            bg0, fg0 = row["orig"][c]
            if on:
                c.configure(bg="#ffcdd2", fg="#c62828" if c is row["cells"][-1] else "#1b1b1b")
            else:
                c.configure(bg=bg0, fg=fg0)

    SEL_BG = "#c8e6c9"

    def select_booking(self, bk):
        """Klick auf einen Block der Zeitleiste: zugehörige Tabellenzeile markieren und zeigen."""
        self.touch()
        old, row = getattr(self, "sel_row", None), getattr(self, "day_rows", {}).get(id(bk))
        if old and old is not row and not old["marked"]:
            old["sel"] = False
            for c in old["cells"]:
                c.configure(bg=old["orig"][c][0])
        if not row or not row["cells"][0].winfo_exists():
            return
        row["sel"] = True
        self.sel_row = row
        for c in row["cells"]:
            if not (c is row["cells"][3] and row["orig"][c][0] == "#fff3c4"):   # Warnfeld bleibt gelb
                c.configure(bg=self.SEL_BG)
        # Zeile in den sichtbaren Bereich scrollen
        sf = self.table_scroll
        sf.inner.update_idletasks()
        y, h = row["cells"][1].winfo_y(), row["cells"][1].winfo_height()
        total, view = sf.inner.winfo_height(), sf.canvas.winfo_height()
        top = sf.canvas.canvasy(0)
        if total > view and (y < top or y + h > top + view):
            sf.canvas.yview_moveto(max(0, (y - view / 3) / total))

    def ask_delete(self, bk, row=None):
        """✕ in der Tagesansicht: Zeile markieren, nachfragen, dann aus buchungen.csv löschen."""
        from tkinter import messagebox
        self.touch()
        code = split_name(bk["project"])[0] or bk["project"]
        if row:
            self.mark_row(row, True)
            self.win.update_idletasks()
        ok = messagebox.askyesno("Buchung löschen",
                                 "Wollen Sie den markierten Eintrag wirklich löschen?"
                                 + ("\n\nEr steht bereits in ZEP und wird beim nächsten "
                                    "„An ZEP“ auch dort gelöscht." if bk.get("ref") else ""),
                                 icon="warning", default="no", parent=self.win)
        if not ok:
            if row and self.win is not None:
                self.mark_row(row, False)
            return
        try:
            delete_booking(bk)
        except (OSError, LookupError) as err:
            messagebox.showerror("Löschen nicht möglich",
                                 f"{err}\n\nIst buchungen.csv gerade in Excel geöffnet?",
                                 parent=self.win)
            return
        log(f"✕ Buchung gelöscht: {bk['date']} {bk['from']}–{bk['to']}  {code} / {bk['task']}")
        if self.win is not None:
            self.set_view(self.view)              # Ansicht mit gleichem Tag neu aufbauen

    def add_button(self, parent):
        import tkinter as tk
        bt = tk.Label(parent, text="  ＋  Buchung hinzufügen  ", font=Picker.FONT, padx=10, pady=6,
                      fg=Picker.ACCENT, bg="#e8f5e9", cursor="hand2")
        bt.bind("<Button-1>", lambda ev: self.edit(None))
        bt.bind("<Enter>", lambda ev: bt.configure(bg="#c8e6c9"))
        bt.bind("<Leave>", lambda ev: bt.configure(bg="#e8f5e9"))
        return bt

    def deleted_row(self, parent, r, bk, bg):
        """Lokal gelöschte Buchung, die in ZEP noch gelöscht werden muss: ausgegraut und
        durchgestrichen, mit ⇪-Symbol; ↺ nimmt die Löschung zurück."""
        import tkinter as tk
        grey, red = "#a8b0a8", "#c62828"
        strike = (Picker.FONT[0], Picker.FONT[1], "overstrike")
        _, rv, rb = parse_ref(bk["ref"])
        fb = row_billable(fakt_index(self.app.data), bk["raw"])
        h = fmt_h(bk["hours"])
        vals = ("", f"⇪ {rv}–{rb}", bk["task"], bk["note"] or "", h if fb else "", "" if fb else h, h)
        for c, val in enumerate(vals):
            lab = tk.Label(parent, text=val, font=strike if c >= 2 else Picker.FONT, bg=bg,
                           fg=grey, anchor="e" if c >= 4 else "w", justify="left")
            lab.grid(row=r, column=c, sticky="nsew", ipadx=8, ipady=5)
            if c == 1:
                lab.configure(fg=red)            # ⇪ = Löschung muss noch nach ZEP
            if c == 3:
                lab.configure(wraplength=360)
        undo = tk.Label(parent, text="↺", font=Picker.FONT, bg=bg, fg="#8a948a", cursor="hand2",
                        padx=8, anchor="center")
        undo.grid(row=r, column=7, sticky="nsew", ipady=5)
        undo.bind("<Enter>", lambda ev: undo.configure(fg=Picker.ACCENT))
        undo.bind("<Leave>", lambda ev: undo.configure(fg="#8a948a"))
        undo.bind("<Button-1>", lambda ev, bk=bk: self.restore(bk))
        return r + 1

    def restore(self, bk):
        from tkinter import messagebox
        self.touch()
        try:
            restore_booking(bk)
        except (OSError, LookupError) as err:
            messagebox.showerror("Nicht möglich", f"{err}\n\nIst buchungen.csv gerade in Excel geöffnet?",
                                 parent=self.win)
            return
        log(f"↺ Löschung zurückgenommen: {bk['date']} {bk['from']}–{bk['to']}  {bk['task']}")
        self.set_view(self.view)

    def day_table(self, parent, groups, total, budget_info=({}, None)):
        """Tagesansicht rechts: Projekt als Überschrift (mit Zwischensumme und Restbudget der
        Vorgänge des Tages), darunter die Buchungen."""
        import tkinter as tk
        SyncLabel = _sync_label_class()
        fidx = fakt_index(self.app.data)
        budgets, fetched = budget_info
        any_budget = False
        white, stripe, grey = "#ffffff", "#f4f7f4", "#5f6b5f"
        bold = (Picker.FONT[0], Picker.FONT[1], "bold")
        titles = ["", "Zeit", "Vorgang", "Bemerkung", "Fakt.", "Nicht fakt.", "Gesamt"]
        NUM, X = 4, 7                            # erste Stundenspalte, Spalte für ✕/↺
        notes, heads = [], []
        for c, h in enumerate(titles):
            tk.Label(parent, text=h, font=Picker.FONT_SMALL, fg=grey, bg=white,
                     anchor="e" if c >= NUM else "w").grid(
                row=0, column=c, sticky="ew", padx=(14 if c == 0 else 8, 8), pady=(10, 2))
        r = 1
        for pid, items in groups.items():
            code, desc = split_name(items[0]["project"])
            sub = sum(bk["hours"] for bk in items if bk["op"] != "delete")
            sub_f = sum(bk["hours"] for bk in items if bk["op"] != "delete" and row_billable(fidx, bk["raw"]))
            tk.Frame(parent, height=1, bg="#e3e7e3").grid(row=r, column=0, columnspan=X + 1, sticky="ew",
                                                         padx=10, pady=(8, 0))
            r += 1
            tk.Label(parent, text="■", font=("Helvetica", 17), fg=self.color_for(pid), bg=white).grid(
                row=r, column=0, sticky="nsew", ipadx=12)
            head = tk.Label(parent, text=f"{code}  ·  {desc}" if code else desc, font=bold, bg=white,
                            anchor="w", justify="left", wraplength=520)
            head.grid(row=r, column=1, columnspan=3, sticky="nsew", ipadx=8, ipady=6)
            heads.append(head)
            for c, val in ((NUM, fmt_h0(sub_f)), (NUM + 1, fmt_h0(sub - sub_f)), (NUM + 2, fmt_h(sub))):
                tk.Label(parent, text=val, font=bold if c == NUM + 2 else Picker.FONT, bg=white,
                         fg="#1b1b1b" if c == NUM + 2 else grey, anchor="e").grid(
                    row=r, column=c, sticky="nsew", ipadx=8, ipady=6)
            r += 1
            seen = []
            for bk in items:
                tid = str(bk["raw"].get("project_task_id") or "")
                if tid in budgets and tid not in [x[0] for x in seen]:
                    seen.append((tid, bk["task"]))
            if seen:
                any_budget = True
                line = tk.Frame(parent, bg=white)
                line.grid(row=r, column=1, columnspan=3, sticky="w", padx=8, pady=(0, 6))
                tk.Label(line, text="Restbudget", font=Picker.FONT_SMALL, fg=grey, bg=white).grid(
                    row=0, column=0, sticky="nw")
                for k, (tid, name) in enumerate(seen):      # mehrere Vorgänge untereinander
                    b = budgets[tid]
                    lvl = budget_level(b)
                    txt = f"{'⚠ ' if lvl == 'over' else ''}{name}:  {fmt_h(b['rest']).replace('-', '−')}" \
                          f"  von {fmt_h(b['plan'])}" + ("  (Projekt)" if b["scope"] == "project" else "")
                    tk.Label(line, text=txt, fg=BUDGET_COLORS[lvl], bg=white, anchor="w",
                             font=(Picker.FONT[0], 13, "bold" if lvl != "ok" else "normal")).grid(
                        row=k, column=1, sticky="w", padx=(14, 0))
                r += 1
            for n, bk in enumerate(items):
                bg = stripe if n % 2 == 0 else white
                if bk["op"] == "delete":
                    r = self.deleted_row(parent, r, bk, bg)
                    continue
                mark = {None: "✓ ", "update": "✎ "}.get(bk["op"], "")
                fb = row_billable(fidx, bk["raw"])
                vals = ("", f"{mark}{bk['from']}–{bk['to']}", bk["task"], bk["note"],
                        fmt_h(bk["hours"]) if fb else "", "" if fb else fmt_h(bk["hours"]), fmt_h(bk["hours"]))
                cells, extra = [], []
                for c, val in enumerate(vals):
                    if c == 2:      # Vorgang + Faktura-Bubble in einem Rahmen, der die Farbe mitnimmt
                        cell = tk.Frame(parent, bg=bg, cursor="hand2")
                        cell.grid(row=r, column=c, sticky="nsew")
                        lab = SyncLabel(cell, text=val, font=Picker.FONT, bg=bg, fg="#1b1b1b", anchor="w",
                                        justify="left", cursor="hand2")
                        lab.pack(side="left", fill="y", ipadx=8, ipady=5)
                        pill = fakt_pill(cell, row_billable(fidx, bk["raw"]), size=10)
                        if pill:
                            pill.pack(side="left", padx=(0, 8))
                            extra.append(pill)
                        extra.append(cell)
                        cells.append(lab)
                        continue
                    lab = tk.Label(parent, text=val, font=Picker.FONT, bg=bg,
                                   fg="#8a948a" if c in (NUM, NUM + 1) else "#1b1b1b",
                                   anchor="e" if c >= NUM else "w", justify="left",   # vertikal mittig
                                   cursor="hand2")
                    lab.grid(row=r, column=c, sticky="nsew", ipadx=8, ipady=5)
                    cells.append(lab)
                    if c == 1 and bk["op"] is None:
                        lab.configure(fg=Picker.ACCENT)      # ✓ = so in ZEP
                    elif c == 1 and bk["op"] == "update":
                        lab.configure(fg="#1565c0")          # ✎ = geändert, Abgleich steht an
                    if c == 3:      # Bemerkung: vollständig, Umbruch passend zur Fensterbreite
                        lab.configure(wraplength=360)
                        notes.append(lab)
                        if not str(val).strip():
                            lab.configure(text="⚠  Bemerkung fehlt", fg="#8a5a00", bg="#fff3c4")
                x = tk.Label(parent, text="✕", font=Picker.FONT, bg=bg, fg="#b0b8b0",
                             cursor="hand2", padx=8, anchor="center")
                x.grid(row=r, column=X, sticky="nsew", ipady=5)
                # ganze Zeile: Hover hervorheben, Klick = bearbeiten; ✕ markiert sie rot
                row = {"cells": cells + [x], "orig": {c: (c.cget("bg"), c.cget("fg"))
                                                      for c in cells + [x]}, "marked": False, "sel": False}
                self.day_rows[id(bk)] = row
                x.bind("<Enter>", lambda ev, row=row: row["marked"] or ev.widget.configure(fg="#c62828"))
                x.bind("<Leave>", lambda ev, row=row: row["marked"] or ev.widget.configure(fg="#b0b8b0"))
                x.bind("<Button-1>", lambda ev, bk=bk, row=row: self.ask_delete(bk, row))

                def hover(on, row=row):
                    if row["marked"] or row["sel"]:
                        return
                    for c in row["cells"][:-1]:
                        bg0 = row["orig"][c][0]
                        c.configure(bg="#e3efe3" if on and bg0 in (stripe, white) else bg0)
                for c in cells + extra:
                    c.bind("<Enter>", lambda ev, h=hover: h(True))
                    c.bind("<Leave>", lambda ev, h=hover: h(False))
                    c.bind("<Button-1>", lambda ev, bk=bk: self.edit(bk))
                r += 1
        tk.Frame(parent, height=1, bg="#cfd5cf").grid(row=r, column=0, columnspan=X + 1, sticky="ew",
                                                       padx=10, pady=(8, 0))
        tk.Label(parent, text="Summe", font=bold, bg=white, anchor="w").grid(
            row=r + 1, column=1, sticky="nsew", ipadx=8, ipady=8, pady=(0, 6))
        tot_f = sum(bk["hours"] for items in groups.values() for bk in items
                    if bk["op"] != "delete" and row_billable(fidx, bk["raw"]))
        for c, val in ((NUM, fmt_h(tot_f)), (NUM + 1, fmt_h(total - tot_f)), (NUM + 2, fmt_h(total))):
            tk.Label(parent, text=val, font=bold, bg=white, anchor="e").grid(
                row=r + 1, column=c, sticky="nsew", ipadx=8, ipady=8, pady=(0, 6))
        self.add_button(parent).grid(row=r + 2, column=1, columnspan=3, sticky="w",
                                     padx=8, pady=(2, 14))
        hints = []
        if any(bk["op"] == "delete" for items in groups.values() for bk in items):
            hints.append("⇪ durchgestrichen = in ZEP noch zu löschen   ·   ↺ = zurücknehmen")
        if any_budget and fetched:
            hints.append(f"Restbudget: ZEP-Stand {fetched:%d.%m. %H:%M} abzüglich offener Buchungen "
                         "(Aktualisierung über „An ZEP“)")
        for k, h in enumerate(hints):
            tk.Label(parent, text=h, font=Picker.FONT_SMALL, fg="#8a948a", bg=white, anchor="w",
                     justify="left", wraplength=480).grid(
                row=r + 3 + k, column=1, columnspan=3, sticky="w", padx=8,
                pady=(0, 12 if k == len(hints) - 1 else 2))
        tk.Frame(parent, width=10, bg=white).grid(row=0, column=X, sticky="ns")
        parent.columnconfigure(3, weight=1)

        def rewrap(ev=None):
            """Umbruchbreite an den sichtbaren Bereich anpassen (statt waagerecht zu scrollen)."""
            canvas = parent.master
            avail = canvas.winfo_width()
            if avail <= 1:
                return
            colw = lambda c: parent.grid_bbox(c, 0)[2]        # Breite der Spalte c
            fixed = sum(colw(c) for c in (0, 1, 2, 4, 5))
            note_w = max(140, avail - fixed - 30)
            head_w = max(200, avail - colw(0) - colw(4) - colw(5) - 40)
            for lab in notes:
                if int(lab.cget("wraplength")) != note_w:
                    lab.configure(wraplength=note_w)
            for lab in heads:
                if int(lab.cget("wraplength")) != head_w:
                    lab.configure(wraplength=head_w)
        parent.master.bind("<Configure>", rewrap, add="+")
        parent.after_idle(rewrap)

    def table(self, parent, headers, rows, footer, extra=None):
        """Monatstabelle; extra[i] = [(Vorgang, Budget), ...] -> Zeile „Restbudget“ unter Projekt i."""
        import tkinter as tk
        num_cols = {i for i, h in enumerate(headers) if h in ("Stunden", "Anteil", "Fakt.", "Nicht fakt.",
                                                              "Gesamt")}
        for c, h in enumerate(headers):
            tk.Label(parent, text=h, font=Picker.FONT_SMALL, fg="#5f6b5f", bg="#ffffff",
                     anchor="e" if c in num_cols else "w").grid(
                row=0, column=c, sticky="ew", padx=(14 if c == 0 else 8, 14 if c == len(headers) - 1 else 8),
                pady=(10, 4))
        r = 0
        for i, row in enumerate(rows):
            r += 1
            bg = "#f4f7f4" if i % 2 == 1 else "#ffffff"
            last = len(headers) - 1
            tk.Label(parent, text="■", font=("Helvetica", 17), fg=row[0], bg=bg).grid(
                row=r, column=0, sticky="nsew", ipadx=12)
            for c, val in enumerate(row[1:], start=1):
                tk.Label(parent, text=val, font=Picker.FONT, bg=bg, anchor="e" if c in num_cols else "w",
                         wraplength=460 if c in (2, 3, 4) else 0, justify="left").grid(
                    row=r, column=c, sticky="nsew", ipadx=8, ipady=7)
                if c == last:   # rechter Rand
                    tk.Frame(parent, width=10, bg=bg).grid(row=r, column=c + 1, sticky="ns")
            subs = (extra or [None] * len(rows))[i]
            if subs:                    # wie in der Tagesansicht, gleicher Hintergrund wie die Zeile
                r += 1
                line = tk.Frame(parent, bg=bg)
                line.grid(row=r, column=0, columnspan=len(headers) + 1, sticky="nsew")
                tk.Label(line, text="Restbudget", font=Picker.FONT_SMALL, fg="#5f6b5f", bg=bg).grid(
                    row=0, column=0, sticky="nw", padx=(52, 0), pady=(0, 6))
                for k, (name, b) in enumerate(subs):
                    lvl = budget_level(b)
                    txt = f"{'⚠ ' if lvl == 'over' else ''}{name}:  {fmt_h(b['rest']).replace('-', '−')}" \
                          f"  von {fmt_h(b['plan'])}" + ("  (Projekt)" if b["scope"] == "project" else "")
                    tk.Label(line, text=txt, fg=BUDGET_COLORS[lvl], bg=bg, anchor="w",
                             font=(Picker.FONT[0], 13, "bold" if lvl != "ok" else "normal")).grid(
                        row=k, column=1, sticky="w", padx=(14, 0), pady=(0, 6 if k == len(subs) - 1 else 0))
        r += 1
        tk.Frame(parent, height=1, bg="#cfd5cf").grid(row=r, column=0, columnspan=len(headers),
                                                       sticky="ew", padx=10, pady=(4, 0))
        for c, val in enumerate(footer):
            if c == 0:
                continue
            tk.Label(parent, text=val, font=(Picker.FONT[0], Picker.FONT[1], "bold"), bg="#ffffff",
                     anchor="e" if c in num_cols else "w").grid(
                row=r + 1, column=c, sticky="nsew", ipadx=8, ipady=8, pady=(0, 6))
        tk.Frame(parent, width=10, bg="#ffffff").grid(row=0, column=len(headers), sticky="ns")
        for c in range(len(headers)):
            parent.columnconfigure(c, weight=1 if c in (2, 3, 4) else 0)

    @staticmethod
    def draw_fakt(cv, billed, target, other, unknown=False, size=200):
        """Faktura-Ringe: Ein Ring fasst das Soll. Zuerst füllen die fakturierbaren Stunden (grün),
        danach die nicht fakturierbaren (gelb) – erst den äußeren Ring, was darüber hinausgeht
        (Überstunden) den inneren Ring. Beispiel Soll 8 h, 7,5 h fakt. + 1,5 h nicht fakt.:
        außen 7,5 h grün + 0,5 h gelb, innen 1 h gelb."""
        GREEN, YELLOW, ORANGE, TRACK = "#2e7d32", "#f4c430", "#e07b00", "#e4e8e4"
        w = 260
        c, top = w / 2, 26
        cy = top + size / 2
        sh = Shapes(cv, int(cv.cget("width")), int(cv.cget("height")), Overview.BG)

        def ring(r, width, segs):
            """segs = [(Anteil am Ring 0..1, Farbe), ...] im Uhrzeigersinn ab 12 Uhr"""
            box = (c - r, cy - r, c + r, cy + r)
            sh.oval(box, outline=TRACK, width=width)
            start = 90.0
            for frac, color in segs:
                if frac <= 0.0005:
                    continue
                if frac >= 0.9995:
                    sh.oval(box, outline=color, width=width)
                else:
                    sh.arc(box, start, -360 * frac, color, width)
                start -= 360 * frac

        t = max(target, 0.01)
        g_out = min(billed, t)                       # grün außen
        y_out = min(other, t - g_out)                # gelb außen (Rest bis zum Soll)
        g_in = min(billed - g_out, t)                # grün innen (Überstunden)
        y_in = min(other - y_out, t - g_in)          # gelb innen
        ro, wo = size / 2 - 11, 22
        ring(ro, wo, [(g_out / t, GREEN), (y_out / t, YELLOW)])
        over = billed + other - target
        if over > 0.001:
            ri, wi = ro - wo / 2 - 12, 12
            ring(ri, wi, [(g_in / t, GREEN), (y_in / t, YELLOW)])
        sh.flush()
        cv.create_text(c, 10, text="Faktura", font=("Helvetica", 13, "bold"), fill="#1b1b1b")
        # In der Mitte nur das Wichtigste (passt auch bei Windows-Schriftskalierung in den Ring),
        # Soll und Überstunden stehen unter dem Ring.
        pct = billed / t * 100
        cv.create_text(c, cy - 9, text=fmt_h(billed), font=("Helvetica", 16, "bold"), fill="#1b1b1b")
        cv.create_text(c, cy + 13, text=f"{pct:.0f} %", font=("Helvetica", 11, "bold"),
                       fill=GREEN if pct >= 99.95 else "#5f6b5f")
        y = top + size + 14
        cv.create_text(c, y, text=f"Soll {fmt_h(target)}", font=("Helvetica", 11), fill="#5f6b5f")
        y += 18
        # Überstunden-Zeile und Legende immer zeigen, damit nichts springt
        has_over = over > 0.001
        cv.create_text(c, y, text=f"+{fmt_h(max(over, 0))} Überstunden",
                       font=("Helvetica", 11, "bold" if has_over else "normal"),
                       fill=ORANGE if has_over else "#8a948a")
        y += 24
        for color, text in ((GREEN, f"fakturierbar {fmt_h(billed)}"),
                            (YELLOW, f"nicht fakturierbar {fmt_h(max(other, 0))}")):
            cv.create_rectangle(22, y - 5, 32, y + 5, fill=color, outline="")
            cv.create_text(40, y, text=text, anchor="w", font=("Helvetica", 11), fill="#3b443b")
            y += 18
        if unknown:
            cv.create_text(c, y, text="⚠ Fakturierbarkeit noch nicht aus ZEP geladen",
                           font=("Helvetica", 10), fill="#b26a00")

    @staticmethod
    def draw_pie(cv, parts, total, size=250):
        c, r = size / 2 + 5, size / 2
        box = (c - r, c - r, c + r, c + r)
        sh = Shapes(cv, int(cv.cget("width")), int(cv.cget("height")), Overview.BG)
        labels = []
        if total <= 0:
            sh.oval(box, fill="#e4e8e4")
        else:
            start = 90.0
            for hours, color in parts:
                ext = -360.0 * hours / total
                if abs(ext) >= 359.9:
                    sh.oval(box, fill=color)
                else:
                    sh.slice(box, start, ext, fill=color, outline="#ffffff", width=2)
                if hours / total >= 0.06:
                    mid = math.radians(start + ext / 2)
                    labels.append((c + r * 0.74 * math.cos(mid), c - r * 0.74 * math.sin(mid),
                                   f"{hours / total * 100:.0f} %"))
                start += ext
        hole = r * 0.48
        sh.oval((c - hole, c - hole, c + hole, c + hole), fill=Overview.BG)
        sh.flush()
        for x, y, text in labels:
            cv.create_text(x, y, text=text, fill="#ffffff", font=("Helvetica", 12, "bold"))
        cv.create_text(c, c - 9, text=fmt_h(total), font=("Helvetica", 18, "bold"), fill="#1b1b1b")
        cv.create_text(c, c + 16, text="gesamt", font=("Helvetica", 12), fill="#5f6b5f")


class Shapes:
    """Kreisflächen und Ringe für die Übersicht. macOS glättet den Tk-Canvas selbst; unter Windows
    (und Linux) zeichnet Tk ohne Kantenglättung. Dort werden die Formen mit Pillow in 4-facher
    Größe gemalt, weich verkleinert und als Bild unter die Texte gelegt. Ohne Pillow: wie bisher.
    Winkel wie bei Tk: Grad gegen den Uhrzeigersinn ab 3 Uhr, negatives extent = im Uhrzeigersinn."""
    SS = 4

    def __init__(self, cv, w, h, bg):
        self.cv, self.w, self.h, self.bg, self.ops = cv, w, h, bg, []

    def oval(self, box, fill="", outline="", width=1):
        self.ops.append(("oval", box, fill, outline, width, 0, 0))

    def arc(self, box, start, extent, outline, width):
        self.ops.append(("arc", box, "", outline, width, start, extent))

    def slice(self, box, start, extent, fill, outline="", width=1):
        self.ops.append(("slice", box, fill, outline, width, start, extent))

    @staticmethod
    def pillow():
        if sys.platform == "darwin":
            return None
        try:
            from PIL import Image, ImageDraw, ImageTk
            return Image, ImageDraw, ImageTk
        except ImportError:
            if not getattr(Shapes, "_warned", False):
                Shapes._warned = True
                log("ℹ Pillow fehlt – Kreisgrafiken ohne Kantenglättung (pip install pillow)")
            return None

    def flush(self):
        """Formen ausgeben – vor den Texten aufrufen, damit diese obenauf liegen."""
        pil = self.pillow()
        if pil is None:
            for kind, box, fill, outline, width, start, ext in self.ops:
                if kind == "oval":
                    self.cv.create_oval(*box, fill=fill, outline=outline, width=width)
                elif kind == "arc":
                    self.cv.create_arc(*box, start=start, extent=ext, style="arc", outline=outline,
                                       width=width)
                else:
                    self.cv.create_arc(*box, start=start, extent=ext, style="pieslice", fill=fill,
                                       outline=outline, width=width)
            return
        Image, ImageDraw, ImageTk = pil
        k = self.SS
        im = Image.new("RGB", (int(self.w * k), int(self.h * k)), self.bg)
        d = ImageDraw.Draw(im)
        for kind, box, fill, outline, width, start, ext in self.ops:
            # Tk zeichnet Linien mittig auf den Rand, Pillow nach innen -> Rahmen um width/2 weiten
            g = width / 2 if outline else 0
            b = [(box[0] - g) * k, (box[1] - g) * k, (box[2] + g) * k, (box[3] + g) * k]
            lw = max(1, round(width * k))
            # Tk-Winkel -> Pillow (im Uhrzeigersinn ab 3 Uhr)
            a0, a1 = -max(start, start + ext), -min(start, start + ext)
            if kind == "oval":
                d.ellipse(b, fill=fill or None, outline=outline or None, width=lw if outline else 0)
            elif kind == "arc":
                d.arc(b, a0, a1, fill=outline, width=lw)
            else:
                d.pieslice(b, a0, a1, fill=fill, outline=outline or None, width=lw if outline else 0)
        img = ImageTk.PhotoImage(im.resize((self.w, self.h), Image.LANCZOS), master=self.cv)
        self.cv.create_image(0, 0, image=img, anchor="nw")
        self.cv._shapes_img = img                 # Referenz halten, sonst verschwindet das Bild


class Overlay:
    """Kleine Einblendung (config "overlay": false = aus), Standard unten links über der Taskleiste.
    Ohne Hardware immer sichtbar, mit timeBuzzer nur während einer Erfassung, mit dem Drehknopf mit
    Display nie (der zeigt dasselbe). Zeigt Projekt, Vorgang und Laufzeit bzw. „Keine Erfassung“.
    Klick = wie ein Druck auf den Knopf (Doppelklick = Übersicht).
    Bei laufender Erfassung schiebt sie sich nach overlay_collapse_s (5 s) auf den grünen Balken mit
    Doppelpfeil zusammen; Maus darüber klappt sie auf, overlay_hover_close_s (1 s) danach wieder zu.
    Rechte Maustaste ziehen: verschieben (gemerkt in last.json), doppelt: Standardplatz. Nahe am
    Bildschirmrand rastet sie ein und klappt vom Rand weg auf: links -> nach rechts, rechts -> nach
    links, oben -> nach unten, unten -> nach oben; Balken und Pfeile drehen sich mit."""
    BG, LINE = "#ffffff", "#cfd5cf"
    SNAP = 28                                    # so nah am Rand (px) rastet sie ein

    def __init__(self, root, app):
        self.root, self.app = root, app
        self.win = self.job = None
        self.key = None
        self.collapsed, self.hover, self.running = False, False, None
        self.opened_at = time.monotonic()
        self.hover_opened, self.close_job = False, None
        self.drag, self.orient, self.color = None, None, Picker.ACCENT

    def is_open(self):
        return self.win is not None and self.win.winfo_exists()

    def show(self):
        if self.is_open():
            return
        import tkinter as tk
        w = self.win = tk.Toplevel(self.root)
        w.overrideredirect(True)                 # kein Rahmen, kein Taskleisten-Eintrag
        w.attributes("-topmost", True)
        try:
            w.attributes("-alpha", 0.94)
        except tk.TclError:
            pass
        w.configure(bg=self.LINE)
        box = self.box = tk.Frame(w, bg=self.BG)
        box.pack(padx=1, pady=1, fill="both", expand=True)
        self.stripe = tk.Frame(box, width=5, height=5, bg=Picker.ACCENT)
        body = self.body = tk.Frame(box, bg=self.BG)
        # Doppelpfeil als kleine Zeichnung: lässt sich in jede Richtung drehen, unabhängig von der Schrift
        self.arrow = tk.Canvas(box, width=24, height=20, bg=self.BG, highlightthickness=0)
        self.arrow.bind("<Configure>", lambda ev: self.draw_arrow())
        self.l1 = tk.Label(body, font=(Picker.FONT[0], 11, "bold"), bg=self.BG, fg="#1b1b1b", anchor="w")
        self.l1.grid(row=0, column=0, sticky="w")
        self.l2 = tk.Label(body, font=(Picker.FONT[0], 10), bg=self.BG, fg="#5f6b5f", anchor="w")
        self.l2.grid(row=1, column=0, sticky="w")
        self.lt = tk.Label(body, font=(Picker.FONT[0], 17, "bold"), bg=self.BG, fg=Picker.ACCENT, anchor="e")
        self.lt.grid(row=0, column=1, rowspan=2, sticky="e", padx=(16, 0))
        # rechte Maustaste: verschieben (Tk auf dem Mac meldet sie als Taste 2); doppelt = Standardplatz
        right = (2, 3) if sys.platform == "darwin" else (3,)
        for wid in (w, box, body, self.l1, self.l2, self.lt, self.stripe, self.arrow):
            wid.configure(cursor="hand2")
            wid.bind("<Button-1>", self.click)
            for n in right:
                wid.bind(f"<ButtonPress-{n}>", self.drag_start)
                wid.bind(f"<B{n}-Motion>", self.drag_move)
                wid.bind(f"<ButtonRelease-{n}>", self.drag_end)
                wid.bind(f"<Double-Button-{n}>", self.drag_reset)
        w.bind("<Enter>", self.enter)
        w.bind("<Leave>", self.leave)
        self.collapsed, self.running, self.orient = False, None, None
        self.opened_at = time.monotonic()
        self.hidden = False
        self.layout()
        self.tick()

    # ---------- Ausrichtung je nach Rand
    def edge(self):
        pos = self.saved_pos()
        return pos["edge"] if pos else "left"

    def layout(self):
        """Balken, Inhalt und Pfeil passend zum Rand anordnen (Balken liegt immer am Rand)."""
        e = self.edge()
        orient = "right" if e == "right" else "top" if e == "top" else "bottom" if e == "bottom" else "left"
        key = (orient, self.collapsed)
        if key == getattr(self, "layout_key", None):
            return
        self.layout_key, self.orient = key, orient
        for wid in (self.stripe, self.body, self.arrow):
            wid.pack_forget()
        side = orient
        vertical = orient in ("left", "right")
        self.stripe.pack(side=side, fill="y" if vertical else "x")
        if self.collapsed:
            self.arrow.configure(width=24 if vertical else 40, height=40 if vertical else 18)
            self.arrow.pack(side=side, fill="y" if vertical else "x", expand=True)
        else:
            pad = {"left": ((10, 12), 6), "right": ((12, 10), 6), "top": (12, (8, 6)), "bottom": (12, (6, 8))}
            self.body.pack(side=side, padx=pad[orient][0], pady=pad[orient][1])
        self.draw_arrow()

    def draw_arrow(self):
        """Doppelpfeil in Aufklapp-Richtung: weg vom Rand."""
        cv = self.arrow
        if not cv.winfo_exists():
            return
        cv.delete("all")
        W, H = max(cv.winfo_width(), int(cv.cget("width"))), max(cv.winfo_height(), int(cv.cget("height")))
        cx, cy, s = W / 2, H / 2, 4
        d = {"left": (1, 0), "right": (-1, 0), "top": (0, 1), "bottom": (0, -1)}[self.orient or "left"]
        for off in (-4, 4):                      # zwei Winkel nebeneinander bzw. übereinander
            if d[0]:
                x = cx + off * d[0]
                pts = (x - s * d[0], cy - s * 1.5, x + s * d[0], cy, x - s * d[0], cy + s * 1.5)
            else:
                y = cy + off * d[1]
                pts = (cx - s * 1.5, y - s * d[1], cx, y + s * d[1], cx + s * 1.5, y - s * d[1])
            cv.create_line(*pts, fill=self.color, width=2.5, capstyle="round", joinstyle="round")

    def refresh(self):
        """Sofort neu zeichnen (z. B. direkt nach dem Start einer Erfassung)."""
        if self.is_open():
            if self.job is not None:
                self.root.after_cancel(self.job)
            self.tick()

    def hide(self):
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        if self.is_open():
            self.win.destroy()
        self.win, self.key, self.layout_key = None, None, None

    # ---------- Bildschirmbereich
    def work_area(self, x, y):
        """Arbeitsbereich (ohne Taskleiste) des Bildschirms, auf dem der Punkt liegt."""
        return self.areas(x, y)[0]

    def areas(self, x, y):
        """(Arbeitsbereich ohne Taskleiste, ganzer Bildschirm) des Bildschirms am Punkt."""
        w = self.win
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                class MONITORINFO(ctypes.Structure):
                    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
                u = ctypes.windll.user32
                u.MonitorFromPoint.restype = ctypes.c_void_p
                u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
                u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
                mon = u.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)    # MONITOR_DEFAULTTONEAREST
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if mon and u.GetMonitorInfoW(mon, ctypes.byref(mi)):
                    r, m = mi.rcWork, mi.rcMonitor
                    return (r.left, r.top, r.right, r.bottom), (m.left, m.top, m.right, m.bottom)
            except Exception:
                pass
            sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
            return (0, 0, sw, sh - 48), (0, 0, sw, sh)
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        if sys.platform == "darwin":
            return (0, 25, sw, sh - 80), (0, 0, sw, sh)    # Menüleiste oben, Dock unten
        return (0, 0, sw, sh - 48), (0, 0, sw, sh)

    # ---------- Verschieben mit der rechten Maustaste (Position wird gemerkt)
    def drag_start(self, ev):
        self.drag = (ev.x_root - self.win.winfo_x(), ev.y_root - self.win.winfo_y())
        self.win.configure(cursor="fleur")

    def drag_move(self, ev):
        if not self.drag:
            return
        dx, dy = self.drag
        self.win.geometry(f"+{ev.x_root - dx}+{ev.y_root - dy}")

    def drag_end(self, ev):
        if not self.drag:
            return
        self.drag = None
        self.win.configure(cursor="hand2")
        w = self.win
        w.update_idletasks()
        x, y, ww, wh = w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height()
        work, mon = self.areas(x + ww / 2, y + wh / 2)
        # Je Rand zwei Stufen: Rand des freien Bereichs (über der Taskleiste) oder – wenn sie auf die
        # Taskleiste gezogen wurde – der echte Bildschirmrand (dann liegt sie über der Taskleiste).
        dist, line = {}, {}
        for i, e in enumerate(("left", "top", "right", "bottom")):
            sign = 1 if e in ("left", "top") else -1
            edge_pos = {"left": x, "top": y, "right": x + ww, "bottom": y + wh}[e]
            dw, dm = sign * (edge_pos - work[i]), sign * (edge_pos - mon[i])
            if mon[i] != work[i] and (dm <= self.SNAP or dw <= -10):   # auf die Taskleiste gezogen
                dist[e], line[e] = dm, mon[i]
            else:
                dist[e], line[e] = dw, work[i]
        L, T, R, B = line["left"], line["top"], line["right"], line["bottom"]
        near = {e: d for e, d in dist.items() if d <= self.SNAP}   # nah dran oder schon darüber hinaus
        edge = min(near, key=lambda e: near[e]) if near else "free"
        # Anker-Ecke: ax = linke (l) oder rechte (r) Kante, ay = obere (t) oder untere (b) Kante.
        # Rechts/oben bzw. in einer Ecke wird an der Randseite verankert, damit die Anzeige vom
        # Rand weg wächst (auch wenn der Text länger wird).
        hs = min((e for e in ("left", "right") if e in near), key=lambda e: near[e], default=None)
        vs = min((e for e in ("top", "bottom") if e in near), key=lambda e: near[e], default=None)
        pos = {"edge": edge}
        if hs == "right":
            pos.update(x=R, ax="r")
        elif hs == "left":
            pos.update(x=L, ax="l")
        else:
            pos.update(x=x, ax="l")
        if vs == "top":
            pos.update(y=T, ay="t")
        elif vs == "bottom":
            pos.update(y=B, ay="b")
        else:
            pos.update(y=y + wh, ay="b")
        try:
            last = load_json(LAST_FILE, {})
            last["overlay_pos"] = pos
            save_json(LAST_FILE, last)
        except Exception:
            pass
        if edge in ("top", "bottom") and self.collapsed:   # Breite statt Höhe festhalten
            self.fixed_w = ww
        self.key = None
        self.layout()
        self.place()

    def drag_reset(self, ev=None):
        """Doppelklick rechts: zurück an den Standardplatz unten links."""
        self.drag = None
        try:
            last = load_json(LAST_FILE, {})
            last.pop("overlay_pos", None)
            save_json(LAST_FILE, last)
        except Exception:
            pass
        self.key = None
        self.layout()
        self.place()

    def saved_pos(self):
        """Gemerkte Position {edge, x, y} – nur wenn sie noch auf einem Bildschirm liegt.
        Ältere Form [links, unten] gilt als freie Position."""
        pos = load_json(LAST_FILE, {}).get("overlay_pos")
        if isinstance(pos, list) and len(pos) == 2:
            pos = {"edge": "free", "x": pos[0], "y": pos[1]}
        if not (isinstance(pos, dict) and {"edge", "x", "y"} <= set(pos)):
            return None
        x0, y0, x1, y1 = virtual_screen(self.win)
        ok = x0 - 20 <= pos["x"] <= x1 + 20 and y0 - 20 <= pos["y"] <= y1 + 20
        return pos if ok else None

    # ---------- Klick, Maus darüber, Auf-/Zuklappen
    def click(self, ev=None):
        if self.collapsed:                       # zusammengeschoben: Klick klappt nur auf
            self.expand()
            return
        self.app.key_q.put("click")              # gleicher Weg wie die Taste (inkl. Doppeldruck)

    def enter(self, ev=None):                    # Maus darüber: aufklappen
        self.hover = True
        if self.close_job is not None:
            self.root.after_cancel(self.close_job)
            self.close_job = None
        if self.collapsed:
            self.hover_opened = True             # per Mouse-over geöffnet -> schnell wieder zu
        self.expand()

    def leave(self, ev=None):
        self.hover = False
        self.opened_at = time.monotonic()
        if self.hover_opened and self.close_job is None:
            delay = float(self.app.cfg.get("overlay_hover_close_s", 1))
            self.close_job = self.root.after(int(delay * 1000), self._hover_close)

    def _hover_close(self):
        self.close_job = None
        if not self.hover and self.running and self.is_open():
            self.hover_opened = False
            self.collapse()

    def collapse(self):
        if self.collapsed or not self.is_open():
            return
        # Ausdehnung entlang des Rands beibehalten (Höhe bzw. Breite der vollen Anzeige)
        self.fixed_h, self.fixed_w = self.win.winfo_height(), self.win.winfo_width()
        self.collapsed, self.hover_opened = True, False
        self.layout()
        self.place()

    def expand(self):
        self.opened_at = time.monotonic()
        if not self.collapsed or not self.is_open():
            return
        self.collapsed = False
        self.win.geometry("")                    # wieder natürliche Größe
        self.layout()
        self.place()

    @staticmethod
    def short(text, n):
        return text if len(text) <= n else text[:n - 1] + "…"

    def tick(self):
        self.job = None
        if not self.is_open():
            return
        st = load_json(STATE_FILE, {})
        hk = self.app.cfg.get("hotkey", "F10")
        running = bool(st.get("start"))
        knob = self.app.knob is not None and self.app.pin is self.app.knob
        if knob or (self.app.pin and not running):   # Drehknopf mit Display: nie; timeBuzzer: nur bei Erfassung
            if not self.hidden:
                self.win.withdraw()
                self.hidden = True
            self.running = running
            self.job = self.root.after(1000, self.tick)
            return
        if self.hidden:
            self.win.deiconify()
            self.hidden, self.key = False, None
        if not self.drag:                        # über der Taskleiste: Windows holt die sonst nach vorn
            self.win.attributes("-topmost", True)
            self.win.lift()
        if running != self.running:              # Zustand gewechselt -> erst einmal ausgeklappt zeigen
            self.running = running
            self.hover_opened = False
            self.expand()
        delay = float(self.app.cfg.get("overlay_collapse_s", 5))
        if running and delay > 0 and not self.collapsed and not self.hover \
                and time.monotonic() - self.opened_at >= delay:
            self.collapse()
        if st.get("start"):
            sel = st.get("sel", {})
            code, desc = split_name(sel.get("project", ""))
            self.l1.configure(text=self.short(f"{code} · {desc}" if code else desc or "–", 44))
            self.l2.configure(text=self.short(sel.get("task", "–"), 50))
            el = int((datetime.now() - datetime.fromisoformat(st["start"])).total_seconds())
            self.lt.configure(text=f"{el // 3600}:{el % 3600 // 60:02d}:{el % 60:02d}", fg=Picker.ACCENT)
            color = Picker.ACCENT
        else:
            self.l1.configure(text="Keine Erfassung")
            self.l2.configure(text=f"{hk} oder Klick = starten" if hk else "Klick = starten")
            self.lt.configure(text="", fg="#8a948a")
            color = "#b8c0b8"
        self.stripe.configure(bg=color)
        if color != self.color:
            self.color = color
            self.draw_arrow()
        self.layout()
        self.place()
        self.job = self.root.after(1000, self.tick)

    def place(self):
        """An die gemerkte Stelle (bzw. Standard unten links) – je nach Rand so verankert, dass die
        Anzeige vom Rand weg aufklappt."""
        w = self.win
        if self.drag:                            # während des Verschiebens nicht dazwischenfunken
            return
        w.update_idletasks()
        ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
        pos = self.saved_pos()
        edge = pos["edge"] if pos else "default"
        if self.collapsed:                       # entlang des Rands so lang wie die volle Anzeige
            if edge in ("top", "bottom"):
                ww = max(ww, getattr(self, "fixed_w", 0))
            else:
                wh = max(wh, getattr(self, "fixed_h", 0))
        if not pos:
            L, T, R, B = self.work_area(0, w.winfo_screenheight() - 10)
            x, y = L + 12, B - wh - 12
        else:
            ax = pos.get("ax", "r" if edge == "right" else "l")
            ay = pos.get("ay", "t" if edge == "top" else "b")
            x = pos["x"] - (ww if ax == "r" else 0)
            y = pos["y"] - (wh if ay == "b" else 0)
        key = (x, y, ww, wh, self.collapsed)
        if key != self.key:
            self.key = key
            size = f"{ww}x{wh}" if self.collapsed else ""
            w.geometry(f"{size}+{int(x)}+{int(y)}")


# =========================================================================== Taste
class HotKey(threading.Thread):
    """Globale Taste (config "hotkey", Standard F10) wirkt wie ein Druck auf den Drehknopf –
    zur Bedienung ohne Hardware. Auch mit Zusatztasten, z. B. "ctrl+alt+z".
    Windows: RegisterHotKey (ohne Zusatzpaket, eigener Thread mit Nachrichtenschleife).
    macOS: Carbon RegisterEventHotKey über ctypes – im Haupt-Thread, ohne Zusatzpaket und ohne
    Bedienungshilfen-Recht. (pynput stürzt auf aktuellem macOS ab, weil es das Tastaturlayout aus
    einem Nebenthread abfragt – deshalb dort nicht verwenden.)
    Linux: optional pynput. Der Druck landet in einer Queue, die App.poll im Tk-Thread abarbeitet."""
    MODS = {"ctrl": ("<ctrl>", 0x2), "control": ("<ctrl>", 0x2), "strg": ("<ctrl>", 0x2),
            "alt": ("<alt>", 0x1), "shift": ("<shift>", 0x4), "umschalt": ("<shift>", 0x4),
            "win": ("<cmd>", 0x8), "cmd": ("<cmd>", 0x8), "super": ("<cmd>", 0x8)}
    NAMED = {"pause": 0x13, "insert": 0x2D, "einfg": 0x2D, "home": 0x24, "pos1": 0x24, "end": 0x23,
             "ende": 0x23, "scrolllock": 0x91, "rollen": 0x91}

    # macOS: virtuelle Tastencodes (Lage auf der Tastatur, US-Belegung) und Carbon-Modifikatoren
    MAC_KEYS = {"f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
                "f9": 101, "f10": 109, "f11": 103, "f12": 111, "f13": 105, "f14": 107, "f15": 113,
                "f16": 106, "f17": 64, "f18": 79, "f19": 80, "f20": 90, "home": 115, "pos1": 115,
                "end": 119, "ende": 119, "insert": 114, "einfg": 114,
                "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
                "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
                "3": 20, "4": 21, "6": 22, "5": 23, "9": 25, "7": 26, "8": 28, "0": 29, "o": 31,
                "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40, "n": 45, "m": 46}
    MAC_MODS = {"ctrl": 0x1000, "control": 0x1000, "strg": 0x1000, "alt": 0x800, "shift": 0x200,
                "umschalt": 0x200, "win": 0x100, "cmd": 0x100, "super": 0x100}

    def __init__(self, spec, q):
        super().__init__(daemon=True)
        self.spec, self.q = spec, q
        self.active = False                      # Taste gerade belegt?
        self.want = None                         # gewünschter Zustand (None = noch offen)
        self.tid = None                          # Windows: Thread-ID für PostThreadMessage
        self.ready = threading.Event()
        self._mac_ref = None

    def set_active(self, on, reason=""):
        """Taste belegen/freigeben (z. B. freigeben, solange der timeBuzzer angeschlossen ist –
        dann ist F10 wieder für andere Programme frei). Aufruf aus dem Tk-Thread."""
        if on == self.want:
            return
        self.want = on
        try:
            if sys.platform == "darwin":         # Carbon will den Haupt-Thread, kein eigener Thread
                self.register_mac(*self.parse()) if on else self.unregister_mac()
            elif sys.platform == "win32":
                if not self.is_alive():
                    if on:
                        self.start()
                else:
                    import ctypes
                    self.ready.wait(2)
                    ctypes.windll.user32.PostThreadMessageW(self.tid, 0x8001 if on else 0x8002, 0, 0)
            elif not self.is_alive() and on:     # Linux/pynput: einmal starten, danach nur Schalter
                self.start()
            else:
                self.active = on
        except Exception as e:
            log(f"⚠ Taste „{self.spec}“ nicht aktiv: {e}")
            return
        if not on and reason:
            log(f"⌨ Taste {self.spec} frei ({reason})")

    def unregister_mac(self):
        if self._mac_ref is not None and self._mac_ref.value:
            import ctypes
            cb = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Carbon.framework/Carbon")
            cb.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
            cb.UnregisterEventHotKey(self._mac_ref)
            self._mac_ref = None
        self.active = False

    def register_mac(self, mods, key):
        import ctypes
        if key not in self.MAC_KEYS:
            raise ValueError(f"Taste „{key}“ unbekannt")
        cb = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Carbon.framework/Carbon")

        class EventTypeSpec(ctypes.Structure):
            _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]

        class EventHotKeyID(ctypes.Structure):
            _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]

        handler_t = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
        cb.GetApplicationEventTarget.restype = ctypes.c_void_p
        cb.InstallEventHandler.argtypes = [ctypes.c_void_p, handler_t, ctypes.c_uint32,
                                           ctypes.POINTER(EventTypeSpec), ctypes.c_void_p, ctypes.c_void_p]
        cb.InstallEventHandler.restype = ctypes.c_int32
        cb.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, EventHotKeyID, ctypes.c_void_p,
                                           ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        cb.RegisterEventHotKey.restype = ctypes.c_int32
        fourcc = lambda t: int.from_bytes(t.encode(), "big")

        def on_hotkey(_call, _event, _data):
            self.q.put("press")
            return 0
        target = cb.GetApplicationEventTarget()
        if getattr(self, "_mac_cb", None) is None:   # Handler nur einmal installieren
            self._mac_cb = handler_t(on_hotkey)  # Referenzen halten, sonst räumt Python sie weg
            self._mac_spec = EventTypeSpec(fourcc("keyb"), 5)      # kEventHotKeyPressed
            err = cb.InstallEventHandler(target, self._mac_cb, 1, ctypes.byref(self._mac_spec), None, None)
            if err:
                self._mac_cb = None
                raise OSError(f"InstallEventHandler Fehler {err}")
        flags = 0
        for m in mods:
            flags |= self.MAC_MODS[m]
        self._mac_ref = ctypes.c_void_p()
        err = cb.RegisterEventHotKey(self.MAC_KEYS[key], flags, EventHotKeyID(fourcc("tbzr"), 1), target, 0,
                                     ctypes.byref(self._mac_ref))
        if err:
            raise OSError("schon von einem anderen Programm belegt" if err == -9878
                          else f"RegisterEventHotKey Fehler {err}")
        self.active = True
        log(f"⌨ Taste {self.spec} aktiv (wirkt wie Knopfdruck)")

    def parse(self):
        """'ctrl+F10' -> ([Modifikatoren], Taste); Taste klein geschrieben"""
        parts = [x.strip().lower() for x in str(self.spec).split("+") if x.strip()]
        if not parts or any(x not in self.MODS for x in parts[:-1]):
            raise ValueError(f"Taste „{self.spec}“ nicht verstanden")
        return parts[:-1], parts[-1]

    def run(self):
        try:
            mods, key = self.parse()
            (self.run_windows if sys.platform == "win32" else self.run_pynput)(mods, key)
        except Exception as e:
            log(f"⚠ Taste „{self.spec}“ nicht aktiv: {e}")

    def run_windows(self, mods, key):
        import ctypes
        from ctypes import wintypes
        if key in self.NAMED:
            vk = self.NAMED[key]
        elif re.fullmatch(r"f([1-9]|1\d|2[0-4])", key):
            vk = 0x70 + int(key[1:]) - 1
        elif re.fullmatch(r"[a-z0-9]", key):
            vk = ord(key.upper())
        else:
            raise ValueError(f"Taste „{key}“ unbekannt")
        flags = 0x4000                           # MOD_NOREPEAT: Gedrückthalten zählt einmal
        for m in mods:
            flags |= self.MODS[m][1]
        user32 = ctypes.windll.user32
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)    # Nachrichtenschlange anlegen
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        self.ready.set()

        def register(on):
            if on and not self.active:
                if not user32.RegisterHotKey(None, 1, flags, vk):
                    log(f"⚠ Taste „{self.spec}“ nicht aktiv: schon von einem anderen Programm belegt")
                    return
                self.active = True
                log(f"⌨ Taste {self.spec} aktiv (wirkt wie Knopfdruck)")
            elif not on and self.active:
                user32.UnregisterHotKey(None, 1)
                self.active = False
        register(self.want)
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and self.active:          # WM_HOTKEY
                self.q.put("press")
            elif msg.message in (0x8001, 0x8002):              # an/aus aus dem Tk-Thread
                register(msg.message == 0x8001)

    def run_pynput(self, mods, key):
        try:
            from pynput import keyboard
        except ImportError:
            raise OSError("Paket pynput fehlt (pip install pynput)")
        k = f"<{key}>" if len(key) > 1 else key
        combo = "+".join([self.MODS[m][0] for m in mods] + [k])
        self.active = True
        log(f"⌨ Taste {self.spec} aktiv (wirkt wie Knopfdruck)")
        with keyboard.GlobalHotKeys({combo: lambda: self.active and self.q.put("press")}) as h:
            h.join()


# =========================================================================== App
def is_button(msg, button):
    if not button:                               # ohne Hardware: nur die Taste
        return False
    if button["type"] == "note_on":
        return msg.type == "note_on" and msg.note == button["number"] and msg.velocity > 0
    return (msg.type == "control_change" and msg.control == button["number"]
            and msg.value >= button.get("press_min", 64))


class App:
    def __init__(self, cfg):
        try:
            import tkinter as tk
            self.root = tk.Tk()
        except Exception as e:
            sys.exit(f"tkinter nicht verfügbar ({e}).\n"
                     "macOS/Homebrew:  brew install python-tk@3.X  (3.X = deine Python-Version)")
        self.root.withdraw()
        self.cfg = cfg
        global BACKUP_KEEP
        BACKUP_KEEP = int(cfg.get("backup_keep", BACKUP_KEEP))
        self.button = cfg.get("button")
        hotkey = cfg.get("hotkey", "F10")
        self.knob = None                         # VIEWE-Drehknopf mit Display (config "knob")
        if cfg.get("knob", True) and knopf and knopf.serial:
            self.knob = knopf.Knob(cfg.get("knob_port") or None, log)
        if not self.button and not hotkey and not self.knob:
            sys.exit("Kein Knopf konfiguriert – zuerst --learn ausführen oder \"hotkey\" setzen.")
        self.key_q = queue.Queue()
        self.hotkey = None
        if hotkey:      # Objekt behalten: am Mac hängt der Carbon-Rückruf daran (sonst Absturz)
            self.hotkey = HotKey(hotkey, self.key_q)   # belegt wird sie in update_hotkey()
        self.waiting_logged = False
        self.data = load_json(PROJECTS_FILE, {"projects": []})
        self.projects = self.data.setdefault("projects", [])
        self.picker = Picker(self.root)
        self.overview = Overview(self.root, self)
        self.touch = TouchInfo(self.root, self)
        self.overlay = Overlay(self.root, self)
        self.near, self.touch_hide_job = None, None
        self.pending_press = None
        self.blink_job = None
        self.pulse_job, self.pulse_phase = None, 0.0
        self.led = Led()
        self.pin = self.pout = self.port_name = None
        self.next_connect = self.last_check = self.last_press = 0.0
        self.wheel_last, self.wheel_acc, self.wheel_time = None, 0, 0.0
        self.view_at, self.view_key, self.view_info = 0.0, None, {}
        if not self.projects:
            sys.exit("projects.json fehlt oder enthält keine Projekte.")
        if self.knob:
            self.knob.start()

    # ---------- Verbindung: Drehknopf mit Display (hat Vorrang) oder timeBuzzer (MIDI)
    def connect(self):
        if self.knob and self.knob.connected.is_set():
            self.waiting_logged = False
            self.pin = self.knob
            return self.connected(f"Drehknopf an {self.knob.name_used}", self.knob)
        if time.monotonic() < self.next_connect:
            return
        self.next_connect = time.monotonic() + 3
        needle = self.cfg.get("midi_name", "timeBuzzer")
        name = find_port(mido.get_input_names(), needle)
        if not name:
            if not self.waiting_logged:          # nur einmal – ohne Hardware läuft es per Taste
                self.waiting_logged = True
                log("Warte auf timeBuzzer … (Bedienung per Taste möglich)")
            self.update_hotkey()
            return
        self.waiting_logged = False
        self.pin = mido.open_input(name)
        out = find_port(mido.get_output_names(), needle)
        self.connected(name, mido.open_output(out) if out else None)

    def connected(self, name, pout):
        self.update_hotkey()
        self.pout = pout
        self.port_name, self.led = name, Led(self.pout)
        self.view_key = None
        self.wheel_last, self.wheel_acc = None, 0
        log(f"Verbunden mit {name}")
        st = load_json(STATE_FILE, {})
        if st.get("start"):
            sel = st.get("sel", {})
            log(f"Laufende Erfassung seit {st['start']} wird fortgesetzt: {sel.get('task', '')}")
        self.led.set(*(GREEN if st.get("start") else OFF))

    def update_hotkey(self):
        """Taste nur ohne angeschlossenen timeBuzzer belegen (config "hotkey_with_hardware": true =
        immer). So ist z. B. F10 wieder frei, sobald der Knopf steckt.
        Ebenso die Einblendung unten links: nur ohne timeBuzzer (config "overlay")."""
        if self.cfg.get("overlay", True):        # sichtbar ohne timeBuzzer bzw. während einer Erfassung
            self.overlay.show()
        else:
            self.overlay.hide()
        if not self.hotkey:
            return
        if self.pin and not self.cfg.get("hotkey_with_hardware", False):
            self.hotkey.set_active(False, "timeBuzzer angeschlossen")
        else:
            self.hotkey.set_active(True)

    def disconnect(self):
        for p in (self.pin, self.pout):
            try:
                if p and p is not self.knob:     # der Drehknopf verbindet sich selbst neu
                    p.close()
            except Exception:
                pass
        self.pin = self.pout = None
        self.led = Led()
        self.update_hotkey()

    def poll(self):
        while not self.key_q.empty():            # globale Taste = Knopfdruck
            src = self.key_q.get_nowait()
            if src != "click" and not (self.hotkey and self.hotkey.active):
                continue
            now = time.monotonic()
            if now - self.last_press >= self.cfg.get("bounce_s", 0.08):
                self.last_press = now
                self.press()
                self.root.after(150, self.focus_popup)
        try:
            if not self.pin:
                self.connect()
            else:
                for msg in self.pin.iter_pending():
                    self.handle(msg)
                if self.pin is self.knob:
                    if not self.knob.connected.is_set():
                        raise OSError("Drehknopf getrennt")
                    self.update_view()
                elif time.monotonic() - self.last_check > 5:
                    self.last_check = time.monotonic()
                    if self.knob and self.knob.connected.is_set():
                        raise OSError("Wechsel zum Drehknopf")
                    if self.port_name not in mido.get_input_names():
                        raise OSError("Gerät getrennt")
            if self.pulse_job is None and self.cfg.get("idle_pulse", True) and self.is_idle():
                self.pulse_tick()
            if (self.overview.is_open() and not self.overview.editing()
                    and self.overview.idle_for() > self.cfg.get("overview_timeout_s", 60)):
                self.overview.close()
            if self.picker.is_open() and self.picker.idle_for() > self.cfg.get("picker_timeout_s", 30):
                log("Popup geschlossen (Zeitüberschreitung)")
                self.picker.timeout()
        except OSError as e:
            log(f"Verbindung zum Knopf beendet ({e})")
            self.disconnect()
        # in offenen Listen öfter nachsehen, damit schnelles Drehen Zeile für Zeile ankommt
        self.root.after(8 if self.picker.is_open() or self.overview.is_open() else 20, self.poll)

    def focus_popup(self):
        """Nach der Taste: offenes Popup nach vorn holen, damit Pfeiltasten/Enter/Esc sofort wirken."""
        try:
            if self.picker.is_open():
                self.picker.win.focus_force()
                (self.picker.entry or self.picker.tree).focus_set()
            elif self.overview.is_open():
                self.overview.win.focus_force()
        except Exception:
            pass

    def drain(self):
        if self.pin:
            for _ in self.pin.iter_pending():
                pass
        self.wheel_last = None

    # ---------- Anzeige auf dem Drehknopf
    def update_view(self):
        """Zustand an das Display melden. Auswahl und Zustandswechsel sofort, Zahlen (Restbudget,
        Tagessumme; lesen die CSV) nur bei Wechseln und einmal je Minute."""
        now = time.monotonic()
        if self.picker.is_open():
            p = self.picker
            i = p.current()
            text = p.items[i][0]
            title = p.title_lbl.cget("text").replace(" erfasst", "")
            badge = p.badge(p.items[i][1]) if p.badge and isinstance(p.items[i][1], dict) else None
            sel = [k for k in p.order if p.selectable(k)]
            cur = p.tree.selection()
            self.view_key = "list"
            if isinstance(text, tuple):          # Projekt: Nummer nach oben, Name groß
                if text[0] == "✕":               # „Abbrechen“: Symbol zum Text, Überschrift bleibt
                    text = " ".join(text)
                else:
                    title, text = knopf.clean(text[0]) or title, text[1]
            text = text.split("   [")[0]         # ohne Pfad
            return self.knob.show("list", title, text,
                                  badge[0] if badge else "", badge[1] if badge else "", 0,
                                  sel.index(cur[0]) if cur and cur[0] in sel else 0, len(sel))
        if self.overview.is_open():
            self.view_key = "info"
            return self.knob.show("info", "", "Übersicht am PC", "Drücken = zu")
        if now - self.view_at < 0.25 and self.view_key == "state":
            return
        self.view_at = now
        st = load_json(STATE_FILE, {})
        sel = st.get("sel", {})
        key = (st.get("start"), sel.get("task_id"), f"{datetime.now():%Y-%m-%d %H:%M}")
        if key != self.view_info.get("key") or self.view_key != "state":
            info = {"key": key, "foot": "", "level": ""}
            try:
                if st.get("start"):
                    b = task_budgets()[0].get(str(sel.get("task_id")))
                    if b:
                        h = (datetime.now() - datetime.fromisoformat(st["start"])).total_seconds() / 3600
                        b = dict(b, rest=round(b["rest"] - h, 1))      # laufende Zeit schon abgezogen
                        info.update(foot=f"Rest {fmt_num(b['rest'])} h", level=budget_level(b))
                else:
                    today = datetime.now().date()
                    info["foot"] = "Heute " + fmt_h(sum(b["hours"] for b in load_bookings()[0]
                                                        if b["date"] == today))
            except (OSError, ValueError, KeyError, TypeError) as e:
                log(f"Anzeige am Drehknopf unvollständig: {e}")
            self.view_info = info
        self.view_key = "state"
        info = self.view_info
        if st.get("start"):
            code, desc = split_name(sel.get("project", ""))
            start = datetime.fromisoformat(st["start"])
            # Startzeit statt laufender Sekunden vergleichen: der Knopf zählt selbst weiter
            view = ("run", code or desc, sel.get("task", ""), info["foot"], info["level"], st["start"], key[2])
            if view != getattr(self, "view_run", None) or self.knob.view is None or self.knob.view[0] != "run":
                self.view_run = view
                self.knob.show(*view[:5], max(0, (datetime.now() - start).total_seconds()))
        else:
            self.knob.show("idle", "Bereit", "Drücken zum Starten", info["foot"])

    def show_booked(self, sel, duration):
        """Während des Bestätigungsblinkens dieselbe Anzeige wie bei laufender Erfassung (das Blinken
        hält update_view an; ohne dies bliebe solange die Rückfrage stehen)."""
        if not self.knob or self.pin is not self.knob:
            return
        code, desc = split_name(sel.get("project", ""))
        self.view_run = None                     # scheitert das Buchen: Anzeige neu schicken
        self.knob.show("run", code or desc, sel.get("task", ""), self.view_info.get("foot", ""),
                       self.view_info.get("level", ""), max(0, duration.total_seconds()))

    # ---------- Eingaben
    def handle(self, msg):
        if msg.type == "knob_turn":
            self.turn(msg.delta, accel=False)    # 1 Raste = 1 Zeile, auch bei schnellem Drehen
        elif msg.type == "knob_press" or is_button(msg, self.button):
            now = time.monotonic()
            if now - self.last_press >= self.cfg.get("bounce_s", 0.08):   # nur Prellen filtern
                self.last_press = now
                self.press()
        elif msg.type == "control_change" and msg.control == CC_WHEEL:
            self.wheel(msg.value)
        elif msg.type == "control_change" and msg.control == CC_PROXIMITY:
            self.proximity(msg.value)

    def proximity(self, value):
        """CC 81: Hand am/nahe dem Knopf. Standard laut Protokolldoku: < 64 = Hand da.
        Der Wert wird etwa alle 1,5 s wiederholt – es zählen nur Zustandswechsel."""
        near = value < 64 if self.cfg.get("touch_active_low", True) else value >= 64
        if near == self.near:
            return
        self.near = near
        if not self.cfg.get("touch_popup", True):
            return
        if self.touch_hide_job is not None:
            self.root.after_cancel(self.touch_hide_job)
            self.touch_hide_job = None
        if near:
            if (load_json(STATE_FILE, {}).get("start") and not self.picker.is_open()
                    and not self.overview.is_open() and self.pending_press is None):
                self.touch.open()
        elif self.touch.is_open():
            delay = int(self.cfg.get("touch_hide_delay_s", 1.0) * 1000)
            self.touch_hide_job = self.root.after(delay, self.touch.close)

    def wheel(self, value):
        if self.wheel_last is None:
            self.wheel_last = value
            return
        d = (value - self.wheel_last + 64) % 128 - 64
        self.wheel_last = value
        self.turn(d)

    def turn(self, d, accel=True):
        """d Rasten gedreht (rechts positiv). accel: schnelles Drehen beschleunigt (timeBuzzer)."""
        target = (self.picker if self.picker.is_open()
                  else self.overview if self.overview.is_open() and not self.overview.editing()
                  else None)
        if target is None:
            return
        if self.cfg.get("wheel_invert"):
            d = -d
        # Beschleunigung: schnelles Drehen springt mehrere Einträge pro Raste
        now = time.monotonic()
        dt, self.wheel_time = now - self.wheel_time, now
        if accel and self.cfg.get("wheel_accel", True):
            if dt < 0.03:
                d *= 3
            elif dt < 0.07:
                d *= 2
        self.wheel_acc += d
        step = max(1, int(self.cfg.get("wheel_step", 1)))
        while abs(self.wheel_acc) >= step:
            s = 1 if self.wheel_acc > 0 else -1
            target.move(s)
            self.wheel_acc -= s * step

    def press(self):
        self.touch.close()                     # reines Info-Popup weicht jeder Bedienung
        # In offenen Fenstern wirkt der Druck sofort.
        if self.overview.editing():
            return                             # Bearbeiten läuft per Maus/Tastatur – nicht stören
        if self.overview.is_open():
            return self.overview.close()
        if self.picker.is_open():
            return self.picker.confirm()
        # Sonst: kurz warten, ob ein zweiter Druck folgt (Doppelklick = Übersicht).
        if self.pending_press is not None:
            self.root.after_cancel(self.pending_press)
            self.pending_press = None
            log("◎ Übersicht geöffnet")
            self.wheel_acc = 0
            return self.overview.open("day")
        window = int(self.cfg.get("double_press_s", 0.4) * 1000)
        self.pending_press = self.root.after(window, self.single_press)

    def single_press(self):
        self.pending_press = None
        if load_json(STATE_FILE, {}).get("start"):
            self.stop()
        else:
            self.pick_project()

    # ---------- Auswahl
    def save_projects(self):
        save_json(PROJECTS_FILE, self.data)

    @staticmethod
    def set_hidden(obj, active):
        if active:
            obj.pop("hidden", None)
        else:
            obj["hidden"] = True

    def project_items(self):
        return [(("✕", "Abbrechen"), None, None)] + [
            (split_name(p.get("label") or p["name"]), p, not p.get("hidden")) for p in self.projects]

    @staticmethod
    def task_label(t):
        """Anzeige in der Vorgangsliste: Name, dahinter der Pfad in [ ]."""
        if t.get("label"):
            return t["label"]
        return f"{t['name']}   [{t['path']}]" if t.get("path") else t["name"]

    def task_items(self, p):
        return [("←  zurück zur Projektauswahl", "back", None)] + [
            (self.task_label(t), t, not t.get("hidden")) for t in p.get("tasks", [])]

    def toggle_project(self, p, active):
        self.set_hidden(p, active)
        self.save_projects()
        log(f"{'☑ eingeblendet' if active else '☐ ausgeblendet'}: {p.get('label') or p['name']}")
        return self.project_items()

    def toggle_task(self, p, t, active):
        self.set_hidden(t, active)
        self.save_projects()
        log(f"{'☑ eingeblendet' if active else '☐ ausgeblendet'}: {t.get('label') or t['name']}")
        return self.task_items(p)

    def pick_project(self, preselect_id=None):
        last = load_json(LAST_FILE, {})
        pid = preselect_id or last.get("project_id")
        items = self.project_items()
        first = next((i for i, (_, p, on) in enumerate(items) if p and on), 0)   # erstes eingeblendetes
        pre = next((i for i, (_, p, on) in enumerate(items) if p and on and p["id"] == pid), first)
        self.wheel_acc = 0
        self.led.set(*YELLOW)
        budgets, _ = task_budgets()

        def badge(p):                            # Restbudget des Projekts (bei mehreren Vorgängen: Summe)
            b = project_budget(p, budgets)
            if not b:
                return None
            lvl = budget_level(b)
            if lvl == "ok" and b.get("warn"):
                lvl = "low"                      # ein einzelner Vorgang ist schon aufgebraucht
            return fmt_short(b), lvl
        def bubble(p):                           # Faktura: nur wenn alle Vorgänge gleich sind
            vals = {self.billable_of(t["id"]) for t in p.get("tasks", []) if not t.get("hidden")}
            return vals.pop() if len(vals) == 1 else None
        self.picker.open("Projekt wählen", items, pre, self.chose_project, geo_key="picker_project",
                         on_toggle=self.toggle_project,
                         badge=badge if any(badge(p) for p in self.projects) else None,
                         bubble=bubble if fakt_index(self.data) else None)

    def chose_project(self, p):
        if not isinstance(p, dict):
            self.led.set(*OFF)
            return
        tasks = p.get("tasks", [])
        if len(tasks) == 1:
            return self.start(self.selection(p, tasks[0]))
        last = load_json(LAST_FILE, {})
        items = self.task_items(p)
        first = next((i for i, (_, t, on) in enumerate(items) if isinstance(t, dict) and on), 0)
        pre = next((i for i, (_, t, on) in enumerate(items)          # sonst erster eingeblendeter Vorgang
                    if isinstance(t, dict) and on and t["id"] == last.get("task_id")), first)
        code, desc = split_name(p.get("label") or p["name"])
        self.wheel_acc = 0
        self.led.set(*YELLOW)                    # das Ruhe-Pulsieren kann kurz dazwischengekommen sein
        budgets, fetched = task_budgets()

        def badge(t):                            # Restbudget rechts neben dem Vorgang
            b = budgets.get(str(t.get("id")))
            return (fmt_short(b), budget_level(b)) if b else None
        if fetched and any(str(t["id"]) in budgets for t in tasks):
            desc += f"\nRestbudget laut ZEP vom {fetched:%d.%m. %H:%M}, abzüglich noch nicht übertragener Buchungen"
        self.picker.open("Vorgang wählen", items, pre, lambda t: self.chose_task(p, t), geo_key="picker_task",
                         subtitle=f"{code}  ·  {desc}" if code else desc,
                         on_toggle=lambda t, on: self.toggle_task(p, t, on),
                         badge=badge if any(str(t["id"]) in budgets for t in tasks) else None,
                         bubble=(lambda t: self.billable_of(t["id"])) if fakt_index(self.data) else None,
                         warn=self.budget_warning([t for t in tasks if not t.get("hidden")], budgets))

    def budget_warning(self, tasks, budgets):
        """Hinweis für knappe/aufgebrauchte Budgets der (eingeblendeten) Vorgänge -> (Text, Stufe)."""
        lines, worst = [], None
        proj_done = False
        for t in tasks:
            b = budgets.get(str(t["id"]))
            lvl = budget_level(b) if b else "ok"
            if lvl == "ok":
                continue
            if b["scope"] == "project":          # Projektbudget nur einmal nennen
                if proj_done:
                    continue
                proj_done, name = True, "Gesamtprojekt"
            else:
                name = t.get("label") or t["name"]
            state = "aufgebraucht" if lvl == "over" else "fast aufgebraucht"
            lines.append(f"{name}: Budget {state} – {fmt_rest(b).replace(' (Projekt)', '')}")
            worst = "over" if lvl == "over" or worst == "over" else "low"
        if not lines:
            return None
        tail = ("ZEP lehnt Buchungen evtl. ab (Überbuchung verhindert)." if worst == "over"
                else "Bald Budget-Erhöhung anfragen.")
        return "⚠  " + "\n⚠  ".join(lines) + "\n" + tail, worst

    def chose_task(self, p, t):
        if t is None or t is TIMEOUT:
            self.led.set(*OFF)
        elif t == "back":
            self.pick_project(preselect_id=p["id"])
        else:
            self.start(self.selection(p, t))

    def selection(self, p, t):
        return {"project_id": p["id"], "project": p.get("label") or p["name"],
                "task_id": t["id"], "task": t.get("label") or t["name"], "task_path": t.get("path", ""),
                "activity_id": str(t.get("default_activity") or self.cfg["booking"].get("activity_id", ""))}

    # ---------- Start / Stopp
    def start(self, sel):
        save_json(STATE_FILE, {"start": datetime.now().isoformat(timespec="seconds"), "sel": sel})
        if sel:
            last = load_json(LAST_FILE, {})
            last.update(project_id=sel["project_id"], task_id=sel["task_id"])
            save_json(LAST_FILE, last)
        self.led.set(*GREEN)
        log(f"▶ Gestartet: {sel.get('project', '')[:50]} / {sel.get('task', '')}")
        self.overlay.refresh()                   # Einblendung unten links sofort zeigen

    def stop(self):
        """Knopfdruck bei laufender Erfassung: immer erst fragen (fortsetzen / behalten / löschen).
        Datum, Beginn und Ende sind editierbar – z. B. zum Nacherfassen."""
        st = load_json(STATE_FILE, {})
        start, end, sel = datetime.fromisoformat(st["start"]), datetime.now(), st.get("sel", {})
        note0 = st.get("note", "")
        loc0 = st.get("location") or self.cfg["booking"].get("work_location", "remote")
        fakt0, fakt_fixed = fakt_choice(fakt_index(self.data), sel.get("task_id"),
                                        sel.get("activity_id") or self.cfg["booking"].get("activity_id", "10"),
                                        self.cfg["booking"].get("billable", True))
        if sel.get("billable") is not None and not fakt_fixed:
            fakt0 = bool(sel["billable"])
        # state.json bleibt bestehen, bis wirklich gebucht oder bewusst gelöscht wurde –
        # so geht bei Absturz, Zeitüberschreitung oder Schreibfehler nichts verloren.
        defaults = {"date": f"{start:%d.%m.%Y}", "from": f"{start:%H:%M}", "to": f"{end:%H:%M}"}

        def parse(vals):
            """Feldwerte -> (beginn, ende). Unveränderte Felder behalten die Sekunden."""
            d = parse_date(vals["date"])
            s_t, e_t = parse_time(vals["from"]), parse_time(vals["to"])
            s_dt = start if (vals["date"], vals["from"]) == (defaults["date"], defaults["from"]) \
                else datetime.combine(d, s_t)
            e_dt = datetime.combine(d, e_t)
            if (vals["to"], vals["date"]) == (defaults["to"], defaults["date"]):
                e_dt = end
            elif e_dt <= s_dt:                   # z. B. 22:00 – 01:00 -> Ende am Folgetag
                e_dt += timedelta(days=1)
            return s_dt, e_dt

        def dur_text(s_dt, e_dt):                # Dauer passend zu den angezeigten Minuten
            mins = (e_dt.replace(second=0, microsecond=0) - s_dt.replace(second=0, microsecond=0))
            return f"{mins.total_seconds() / 3600:.2f}".replace(".", ",")

        def validate(vals):
            try:
                s_dt, e_dt = parse(vals)
            except ValueError:
                return "Datum als TT.MM.JJJJ, Zeiten als HH:MM eingeben"
            if vals.get("dur", "") != dur_text(s_dt, e_dt):
                try:
                    parse_hours(vals.get("dur", ""))
                except ValueError:
                    return "Dauer als Stunden eingeben (z. B. 1,25 oder 1:15)"
            if s_dt > datetime.now():
                return "Beginn liegt in der Zukunft"
            if e_dt - s_dt > timedelta(hours=24):
                return "Erfassung länger als 24 Stunden"
            return None

        def slot(s_dt, e_dt):                    # so wird gebucht (auf volle 15 Minuten gerundet)
            last = load_json(LAST_FILE, {})
            last_end = datetime.fromisoformat(last["last_end"]) if last.get("last_end") else None
            return booking_slot(s_dt, e_dt, self.cfg["booking"].get("round_minutes", 15), last_end)

        block = {}
        tid = str(sel.get("task_id") or "")
        budgets = task_budgets()[0]

        def show_budget(s_dt, e_dt):
            """Restbudget des Vorgangs nach dieser Buchung; rot, wenn es nicht mehr reicht."""
            lab = block.get("budget")
            if lab is None or not lab.winfo_exists():
                return
            b = budgets.get(tid)
            if not b:
                return lab.pack_forget()
            h = (e_dt - s_dt).total_seconds() / 3600
            after = b["rest"] - h
            if after < -0.005:
                lab.configure(text=f"⚠  Restbudget reicht nicht: {fmt_rest(b)}, diese Buchung "
                                   f"{fmt_h(h)} – ZEP lehnt sie evtl. ab", fg="#c62828", bg="#ffebee",
                              highlightbackground="#ef9a9a")
            else:
                lvl = budget_level(b, after)
                scope = "Projekt" if b["scope"] == "project" else "Vorgang"
                lab.configure(text=f"Restbudget {scope}: {fmt_h(b['rest'])}  →  nach dieser Buchung "
                                   f"{fmt_h(after)}", fg=BUDGET_COLORS[lvl],
                              bg="#fff8e1" if lvl != "ok" else "#f6f7f6",
                              highlightbackground="#ffca28" if lvl != "ok" else "#f6f7f6")
            if not lab.winfo_ismapped():
                lab.pack(fill="x", pady=(6, 0))

        def visual(parent):
            import tkinter as tk
            box = tk.Frame(parent, bg="#f6f7f6")
            block["w"] = time_block(box, *slot(start, end))
            block["w"].pack(fill="x")
            block["budget"] = tk.Label(box, font=(Picker.FONT[0], 13, "bold"), anchor="w", padx=12, pady=6,
                                       highlightthickness=2)
            show_budget(*slot(start, end))
            return box

        def refresh(vals):                       # bei jeder Eingabe: Titel + gebuchte Zeit
            s_dt, e_dt = parse(vals)
            self.picker.set_title(f"{fmt_duration(e_dt - s_dt)} erfasst")
            if block.get("w") is not None and block["w"].winfo_exists():
                block["w"].show(*slot(s_dt, e_dt))
                show_budget(*slot(s_dt, e_dt))

        def done(choice):
            note = self.picker.entry_text           # Bemerkung bleibt in jedem Fall erhalten
            loc = (self.picker.field_values or {}).get("loc", loc0)
            fakt = (self.picker.field_values or {}).get("fakt", fakt0)
            sel_b = dict(sel, billable=bool(fakt))     # gewählte Fakturierbarkeit reist mit der Auswahl
            vals = self.picker.field_values or defaults
            try:
                s_dt, e_dt = parse(vals) if not validate(vals) else (start, end)
            except ValueError:
                s_dt, e_dt = start, end
            if choice == "discard":              # Zeitänderung verwerfen -> ursprüngliche Zeiten
                self.resume(start, sel_b, note, loc)
            elif choice in (True, False):
                self.finish(s_dt, e_dt, sel_b, choice, note, loc)
            else:                                # Fortsetzen, Esc, Zeitüberschreitung
                self.resume(s_dt, sel_b, note, loc)

        log(f"■ Gestoppt nach {fmt_duration(end - start)} – Rückfrage: fortsetzen, behalten oder löschen?")
        self.blink(GREEN)
        items = [("▶  Aktuelle Erfassung fortsetzen", "resume"),
                 ("✔  Beenden und buchen", True),
                 ("✕  Beenden und löschen  –  nichts buchen", False)]
        self.wheel_acc = 0
        self.picker.open(f"{fmt_duration(end - start)} erfasst", items, 0, done, geo_key="picker_stop",
                         info=[r if r[0] != "Vorgang" else (r[0], r[1][0])      # Bubble steht unten
                               for r in self.running_info(sel, start)[:2]],
                         fields=[("date", "Datum", defaults["date"], 11),
                                 ("from", "Von", defaults["from"], 6),
                                 ("to", "Bis", defaults["to"], 6),
                                 ("dur", "Dauer (h)", dur_text(start, end), 6),
                                 ("loc", "Einsatzort", loc0, None, LOCATIONS),
                                 ("fakt", "Fakturierbarkeit", fakt0, None,
                                  [(fakt0, FAKT_NAMES[fakt0])] if fakt_fixed else FAKT_OPTIONS,
                                  "fest in ZEP" if fakt_fixed else "")],
                         validate=validate, on_fields=refresh, visual=visual,
                         error_items=[("↩  Änderung verwerfen und fortsetzen", "discard")],
                         entry=note0 or self.cfg["booking"].get("default_note", ""),
                         note_warn="Noch keine Bemerkung erfasst")

        def sync(target):
            """Wie im Fenster „Buchung bearbeiten“: Datum/Von/Bis ändern -> Dauer rechnet mit;
            Dauer ändern -> Bis rechnet mit."""
            p = self.picker
            if not p.is_open() or "dur" not in p.fields:
                return
            vals = p.values()
            try:
                if target == "dur":
                    text = dur_text(*parse(vals))
                else:
                    text = min_to_hm((hm_to_min(vals["from"]) + round(parse_hours(vals["dur"]) * 60)) % 1440)
            except (ValueError, IndexError):
                return
            if vals[target] != text:
                p.fields[target].delete(0, "end")
                p.fields[target].insert(0, text)
                p._fields_changed()
        for key in ("date", "from", "to"):
            self.picker.fields[key].bind("<KeyRelease>", lambda ev: sync("dur"), add="+")
        self.picker.fields["dur"].bind("<KeyRelease>", lambda ev: sync("to"), add="+")

    def billable_of(self, tid, act=None):
        """Fakturierbarkeit eines Vorgangs laut ZEP (True/False, None = noch unbekannt)."""
        if not act:
            t = next((t for p in self.data.get("projects", []) for t in p.get("tasks", [])
                      if str(t["id"]) == str(tid)), {})
            act = t.get("default_activity") or self.cfg["booking"].get("activity_id", "10")
        return is_billable(fakt_index(self.data), tid, act, None)

    def running_info(self, sel, start, note="", location=None):
        """Übersichtsblock: worauf gerade erfasst wird."""
        code, desc = split_name(sel.get("project", ""))
        task = sel.get("task", "–")
        if sel.get("task_path"):
            task += f"   [{sel['task_path']}]"
        rows = [("Projekt", f"{code}  ·  {desc}" if code else desc or "–"),
                ("Vorgang", (task, sel["billable"] if sel.get("billable") is not None
                             else self.billable_of(sel.get("task_id"), sel.get("activity_id")))),
                ("Erfasst seit", f"{start:%H:%M:%S} Uhr")]
        if location:
            rows.append(("Einsatzort", LOCATION_NAMES.get(location, location)))
        if note:
            rows.append(("Bemerkung", note))
        return rows

    # ---------- Ruhe-Anzeige: Ring pulsiert gelb, solange keine Erfassung läuft
    def is_idle(self):
        return (self.pin is not None and not STATE_FILE.exists() and not self.picker.is_open()
                and not self.overview.is_open() and self.blink_job is None
                and self.pending_press is None)

    def pulse_tick(self):
        """Sanftes Pulsieren (Sinus). Prüft bei jedem Schritt selbst, ob noch Ruhezustand ist,
        damit es keine andere LED-Anzeige überschreibt."""
        self.pulse_job = None
        if not self.cfg.get("idle_pulse", True) or not self.is_idle():
            self.pulse_phase = 0.0
            return
        step_s = 0.1
        self.pulse_phase = (self.pulse_phase + step_s / max(0.5, self.cfg.get("idle_pulse_s", 2.5))) % 1.0
        low = min(1.0, max(0.0, float(self.cfg.get("idle_min", 0.35))))   # dunkelster Punkt
        k = low + (1 - low) * (0.5 - 0.5 * math.cos(2 * math.pi * self.pulse_phase))
        r, g, b = self.cfg.get("idle_color", [127, 90, 0])
        self.led.set(round(r * k), round(g * k), round(b * k))
        self.pulse_job = self.root.after(int(step_s * 1000), self.pulse_tick)

    # ---------- LED-Blinken (läuft im Tk-Takt, blockiert nichts)
    def blink(self, rgb, interval_ms=None):
        self.stop_blink()
        interval = int(interval_ms or self.cfg.get("blink_ms", 400))
        state = {"on": False}

        def tick():
            state["on"] = not state["on"]
            self.led.set(*(rgb if state["on"] else OFF))
            self.blink_job = self.root.after(interval, tick)
        tick()

    def stop_blink(self):
        if self.blink_job is not None:
            self.root.after_cancel(self.blink_job)
            self.blink_job = None

    def resume(self, start, sel, note="", location=None):
        self.stop_blink()
        state = {"start": start.isoformat(timespec="seconds"), "sel": sel}
        if note:
            state["note"] = note
        if location:
            state["location"] = location
        save_json(STATE_FILE, state)
        self.led.set(*GREEN)
        log(f"▶ Erfassung läuft weiter seit {start:%H:%M:%S}")
        self.drain()

    def finish(self, start, end, sel, keep, note=None, location=None):
        self.stop_blink()
        self.led.set(*OFF)
        if not keep:
            return self.discard()
        self.show_booked(sel, end - start)
        b = self.cfg["booking"]
        last = load_json(LAST_FILE, {})
        last_end = datetime.fromisoformat(last["last_end"]) if last.get("last_end") else None
        s, e = booking_slot(start, end, b.get("round_minutes", 15), last_end)
        note = (note if note is not None else b.get("default_note", "")).strip()
        self.book(s, e, sel, note, location, start)

    def discard(self):
        STATE_FILE.unlink(missing_ok=True)
        log("✕ Erfassung verworfen – nichts gebucht")
        self.led.flash(RED)
        self.drain()

    def book(self, s, e, sel, note, location=None, start=None):
        log(f"■ Buchung: {s:%H:%M}–{e:%H:%M} ({fmt_hours(e - s)})")
        entries = build_entries(s, e, self.cfg, note, sel, location, self.data)
        try:
            append_csv(entries, sel)
        except OSError as err:                  # z. B. buchungen.csv in Excel geöffnet
            log(f"✘ Buchung konnte nicht gespeichert werden: {err}")
            self.resume(start or s, sel, note, location)
            self.led.flash(RED, after=GREEN)
            try:
                from tkinter import messagebox
                messagebox.showerror(
                    "timeBuzzer – Buchung nicht gespeichert",
                    "Die Buchung konnte nicht in buchungen.csv geschrieben werden.\n"
                    "Ist die Datei gerade in Excel geöffnet?\n\n"
                    f"{err}\n\nDie Erfassung läuft weiter – nichts ist verloren. "
                    "Datei schließen und erneut beenden.", parent=self.root)
            except Exception:
                pass
            return
        STATE_FILE.unlink(missing_ok=True)      # erst jetzt: Buchung ist sicher gespeichert
        self.led.flash(BLUE)
        last = load_json(LAST_FILE, {})
        last.update(last_end=e.isoformat(timespec="seconds"))
        save_json(LAST_FILE, last)
        self.drain()

    def run(self):
        self.root.after(100, self.poll)
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
        log("Beendet. (Eine laufende Erfassung bleibt in state.json erhalten.)")


# =========================================================================== Hilfsmodi
def open_in(cfg):
    name = find_port(mido.get_input_names(), cfg.get("midi_name", "timeBuzzer"))
    if not name:
        sys.exit(f"Kein timeBuzzer gefunden. MIDI-Eingänge: {mido.get_input_names()}")
    return mido.open_input(name)


def listen(cfg):
    with open_in(cfg) as pin:
        print("Rohdaten mit Zeitstempel (Strg+C beendet). CC 80 = Drehrad, CC 81 = Annäherung:")
        t0 = last = time.monotonic()
        for msg in pin:
            now = time.monotonic()
            print(f"{now - t0:8.3f} s  (+{now - last:6.3f})  {msg}", flush=True)
            last = now


def learn(cfg):
    with open_in(cfg) as pin:
        print("Bitte jetzt den Knopf drücken …")
        for msg in pin:
            if msg.type == "note_on" and msg.velocity > 0:
                cfg["button"] = {"type": "note_on", "number": msg.note}
            elif (msg.type == "control_change" and msg.control not in (CC_WHEEL, CC_PROXIMITY)
                  and msg.value > 0):
                cfg["button"] = {"type": "control_change", "number": msg.control, "press_min": 64}
            else:
                continue
            save_json(CONFIG_FILE, cfg)
            print(f"Gelernt: {cfg['button']}  -> in config.json gespeichert")
            return


def main():
    ap = argparse.ArgumentParser(description="timeBuzzer -> CSV-Zeiterfassung")
    ap.add_argument("--learn", action="store_true", help="Knopf anlernen")
    ap.add_argument("--listen", action="store_true", help="rohe MIDI-Events anzeigen")
    args = ap.parse_args()

    cfg = load_json(CONFIG_FILE, None)
    if cfg is None:
        sys.exit("config.json fehlt – config.example.json kopieren und anpassen.")
    if args.listen:
        return listen(cfg)
    if args.learn:
        return learn(cfg)
    App(cfg).run()


if __name__ == "__main__":
    main()
