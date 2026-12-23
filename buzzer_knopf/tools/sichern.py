"""Zwei Zusatzaufgaben für die PlatformIO-Seitenleiste (Project Tasks > knopf > Custom):
  Original sichern        kompletten Flash (4 MB) nach original_firmware.bin lesen
  Original zurückspielen  original_firmware.bin wieder aufspielen
"""
import os

Import("env")  # noqa: F821  (stellt PlatformIO bereit)

DATEI = os.path.join(env.subst("$PROJECT_DIR"), "original_firmware.bin")  # noqa: F821
GROESSE = 4 * 1024 * 1024


def esptool(env, *args):
    env.AutodetectUploadPort()
    tool = os.path.join(env.PioPlatform().get_package_dir("tool-esptoolpy"), "esptool.py")
    return env.Execute(env.VerboseAction(
        " ".join(['"$PYTHONEXE"', f'"{tool}"', "--chip", "esp32c3", "--port", '"$UPLOAD_PORT"',
                  "--baud", "460800", *args]), "esptool " + args[0]))


def sichern(target, source, env):
    if os.path.exists(DATEI):
        print(f"Abbruch: {DATEI} gibt es schon. Diese Sicherung wird nicht überschrieben.")
        return 1
    teil = DATEI + ".teil"
    if esptool(env, "read_flash", "0", hex(GROESSE), f'"{teil}"'):
        return 1
    if os.path.getsize(teil) != GROESSE:
        print("Abbruch: Sicherung ist unvollständig, bitte wiederholen.")
        return 1
    os.replace(teil, DATEI)
    print(f"Gesichert: {DATEI}")
    return 0


def zurueck(target, source, env):
    if not os.path.exists(DATEI) or os.path.getsize(DATEI) != GROESSE:
        print(f"Abbruch: keine vollständige Sicherung gefunden ({DATEI}).")
        return 1
    return esptool(env, "write_flash", "--flash_mode", "keep", "--flash_size", "keep", "0", f'"{DATEI}"')


env.AddCustomTarget("sichern", None, sichern, title="Original sichern",  # noqa: F821
                    description="Flash komplett auslesen")
env.AddCustomTarget("zurueck", None, zurueck, title="Original zurückspielen",  # noqa: F821
                    description="Gesicherten Flash aufspielen")
