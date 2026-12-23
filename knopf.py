"""knopf.py – Anbindung des VIEWE-Drehknopfs mit Display (ESP32-C3) an buzzer_zep.

Der Knopf hängt per USB als serielle Schnittstelle am Rechner (Firmware: Projekt buzzer_knopf).
Suchen, Verbinden, Lesen und Schreiben laufen in einem eigenen Thread; das Hauptprogramm holt sich nur
die Eingaben ab (iter_pending) und legt Ringfarbe und Anzeige bereit. So kann eine hängende
Schnittstelle nie die Oberfläche blockieren.

Allein aufgerufen (python knopf.py [COM5]) zeigt das Modul zum Testen alle Eingaben an.
"""
import queue
import re
import sys
import threading
import time

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None

ESP_VID, ESP_PID = 0x303A, 0x1001        # USB-Schnittstelle im ESP32-C3
ALIVE_S = 2.0                            # Anzeige spätestens so oft wiederholen (Lebenszeichen)
SCAN_S = 3.0
# Zeichen, die die Schriften im Knopf kennen; ✕✔←▶↩ zeichnet er am Textanfang als Symbol
_UNKNOWN = re.compile("[^\u0020-\u007e\u00a1-\u00ac\u00ae-\u00ff–—…„“”’•€−ẞ✕✔←▶↩]")


def clean(text):
    return " ".join(_UNKNOWN.sub(" ", str(text or "")).split())[:120]


class Turn:
    type = "knob_turn"

    def __init__(self, delta):
        self.delta = delta


class Press:
    type = "knob_press"


class Knob(threading.Thread):
    def __init__(self, port=None, log=print):
        super().__init__(daemon=True)
        self.port, self.log = port, log
        self.events = queue.Queue()
        self.connected = threading.Event()
        self.stopping = False
        self.name_used = None
        self.color, self.view, self.view_set = (0, 0, 0), None, 0.0
        self.rejected = {}               # Port -> wann zuletzt ohne passende Antwort
        self.last_error = None

    # ---------- Aufrufe aus dem Hauptprogramm
    def iter_pending(self):
        while True:
            try:
                yield self.events.get_nowait()
            except queue.Empty:
                return

    def set_color(self, r, g, b):
        self.color = (r, g, b)

    def show(self, mode, title="", text="", foot="", level="", seconds=0, pos=0, count=0):
        view = (mode, clean(title), clean(text), clean(foot), level, int(seconds), pos, count)
        self.view_set = time.monotonic() if view != self.view or seconds else self.view_set
        self.view = view

    def stop(self):
        self.stopping = True

    # ---------- Thread
    def candidates(self):
        if self.port:
            return [self.port]
        now = time.monotonic()
        found = [p.device for p in list_ports.comports() if (p.vid, p.pid) == (ESP_VID, ESP_PID)]
        # neu eingesteckt -> sofort prüfen; ein fremdes ESP-Board nur jede Minute
        self.rejected = {d: t for d, t in self.rejected.items() if d in found and now - t < 60}
        return [d for d in found if d not in self.rejected]

    def open(self, device):
        s = serial.Serial()
        s.port, s.baudrate, s.timeout, s.write_timeout = device, 115200, 0.02, 1.0
        # Reihenfolge wichtig: RTS an bei DTR aus startet den ESP32-C3 neu. macOS schaltet beim
        # Öffnen beide ein – darum erst RTS aus, dann DTR.
        s.dtr, s.rts = True, False
        s.open()
        try:
            s.dtr = False
        except OSError:                                  # Schnittstelle ohne Steuerleitungen
            pass
        return s

    def handshake(self, s):
        buf, end, ask = b"", time.monotonic() + 3, 0.0
        while time.monotonic() < end and not self.stopping:
            if time.monotonic() >= ask:
                s.write(b"\n?\n")
                ask = time.monotonic() + 0.5
            buf += s.read(256)
            if b"H buzzer_knopf 1" in buf:
                return True
        return False

    def run(self):
        if serial is None:
            return
        while not self.stopping:
            for device in self.candidates():
                s = None
                try:
                    s = self.open(device)
                    if self.handshake(s):
                        self.name_used, self.last_error = device, None
                        self.session(s)
                    else:
                        self.rejected[device] = time.monotonic()
                except (OSError, ValueError) as e:       # SerialException ist ein OSError
                    if str(e) != self.last_error and not self.connected.is_set():
                        self.last_error = str(e)
                        self.log(f"Drehknopf an {device} nicht erreichbar: {e}")
                finally:
                    self.connected.clear()
                    try:
                        s and s.close()
                    except Exception:
                        pass
            for _ in range(int(SCAN_S * 10)):
                if self.stopping:
                    return
                time.sleep(0.1)

    def session(self, s):
        for _ in self.iter_pending():                    # Altes verwerfen
            pass
        self.connected.set()
        buf, sent_color, sent_view, sent_at = b"", None, None, 0.0
        while not self.stopping:
            buf += s.read(max(1, s.in_waiting))
            *lines, buf = buf.split(b"\n")
            for line in lines:
                f = line.decode("ascii", "ignore").split()
                if f == ["N"]:                           # Knopf war getrennt -> alles neu schicken
                    sent_color = sent_view = None
                self.parse(f)
            color, view, now = self.color, self.view, time.monotonic()
            if color != sent_color:
                s.write("L {} {} {}\n".format(*color).encode())
                sent_color, sent_at = color, now
            if view and view != sent_view:
                out = list(view)
                if view[0] == "run":                 # seit dem Setzen vergangene Zeit dazurechnen
                    out[5] += int(now - self.view_set)
                s.write(("S\t" + "\t".join(map(str, out)) + "\n").encode("utf-8"))
                sent_view, sent_at = view, now
            if now - sent_at > ALIVE_S:
                s.write(b"?\n")
                sent_at = now

    def parse(self, f):
        try:
            if f[:1] == ["R"]:
                self.events.put(Turn(int(f[1])))
            elif f[:2] == ["P", "1"]:
                self.events.put(Press())
        except (IndexError, ValueError):
            pass


def main():
    if serial is None:
        sys.exit("pyserial fehlt:  pip install pyserial")
    k = Knob(sys.argv[1] if len(sys.argv) > 1 else None)
    k.start()
    print("Suche den Drehknopf … (Strg+C beendet, buzzer_zep muss beendet sein)")
    colors = [(0, 127, 0), (127, 90, 0), (0, 0, 127), (127, 0, 0)]
    pos = n = 0
    was = False
    try:
        while True:
            on = k.connected.is_set()
            if on != was:
                was = on
                print(f"Verbunden mit {k.name_used}" if on else "Getrennt")
            for m in k.iter_pending():
                if m.type == "knob_turn":
                    pos += m.delta
                    print(f"gedreht {m.delta:+d}  (Stand {pos})")
                else:
                    n += 1
                    print(f"gedrückt  ({n}×)")
            k.set_color(*colors[n % 4])
            k.show("info", "Testmodus", f"Drehung {pos}", f"{n}× gedrückt")
            time.sleep(0.02)
    except KeyboardInterrupt:
        k.stop()
        k.join(2)


if __name__ == "__main__":
    main()
