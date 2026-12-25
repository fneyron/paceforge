"""The Android app itself, on an emulator: a connection goes from its screen to the brand's page and back.

What no bench shows (tests/browser/native runs the screens in a browser): the real WebView, which names only the site
as a message's sender (no connection answered on Android until 25 Dec 2026), and Chrome's sign-in sheet.
Needs tests.android.site running and an APK whose ORIGIN is that site. Run: python tests/android/connect.py app.apk
"""
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

APP = "fr.paceforge.mobile"
OUT = Path("android-shots")
shots = 0


def adb(*args: str, check: bool = True) -> str:
    return subprocess.run(["adb", *args], check=check, capture_output=True, text=True, errors="replace").stdout


def shot(name: str) -> None:
    global shots
    shots += 1
    with open(OUT / f"{shots:02d}-{name}.png", "wb") as f:
        subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=f, check=False)


def nodes() -> list[tuple[str, dict]]:
    """[(what a node says, its attributes)] of the screen; none while it moves."""
    dump = adb("exec-out", "uiautomator", "dump", "/dev/tty", check=False)
    try:
        tree = ET.fromstring(dump[dump.index("<?xml"):dump.rindex(">") + 1])
    except (ValueError, ET.ParseError):
        return []
    return [(n.get("text") or n.get("content-desc") or "", dict(n.attrib)) for n in tree.iter("node")]


def middle(node: dict) -> tuple[int, int]:
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", node["bounds"]))
    return (x1 + x2) // 2, (y1 + y2) // 2


def find(wanted: str, seconds: int = 90, scroll: bool = False) -> dict:
    """The first node that says `wanted` (a regular expression), in view above the app's tabs."""
    begun, deadline, woken = time.time(), time.time() + seconds, False
    while time.time() < deadline:
        seen = nodes()
        for words, node in seen:
            if re.fullmatch(wanted, words.strip()) and 100 < middle(node)[1] < 2150 and node["bounds"] != "[0,0][0,0]":
                return node
        for words, node in seen:
            # Chrome's own offer (notifications), or another app of a slow emulator « isn't responding »: over the page
            if words in ("No thanks", "Wait", "Don’t allow"):
                adb("shell", "input", "tap", *map(str, middle(node)))
        # Chrome's offer to translate the page (« French | English »): while it shows, the page's own words are not
        # in the dump, « AUTORISER » on screen is not found (25 Dec 2026). Its « Close » is the last one
        said = [words for words, _ in seen]
        if "French" in said and "English" in said:
            closes = [node for words, node in seen if words == "Close"]
            if closes:
                adb("shell", "input", "tap", *map(str, middle(closes[-1])))
            if "prend trop de temps" in words:
                shot("trop-long")
                raise SystemExit(f"L’app a renoncé en attendant « {wanted} » : {words}")
        # Chrome's sheet drawn, its page absent from the dump though on screen (25 Dec 2026, 20:36 UTC): a touch on the
        # empty bottom of the page makes Chrome tell its content
        if "Close tab" in said and not woken and time.time() - begun > 20:
            woken = True
            print(f"Fenêtre de Chrome sans contenu lu, en attendant « {wanted} » : un toucher en bas", flush=True)
            adb("shell", "input", "tap", "540", "2050")
        if scroll and time.time() - begun > 15:  # loaded, so further down
            adb("shell", "input", "swipe", "500", "1500", "500", "900", "400")
        time.sleep(1)
    shot("introuvable")
    raise SystemExit(f"« {wanted} » introuvable. À l’écran : {[w for w, _ in nodes() if w][:40]}")


def wait(seconds: int) -> list[tuple[str, dict]]:
    """The screen once it says « Prénom », else as it is after `seconds`."""
    deadline = time.time() + seconds
    while True:
        seen = nodes()
        if any(words == "Prénom" for words, _ in seen) or time.time() > deadline:
            return seen
        time.sleep(1)


def tap(wanted: str, **how) -> None:
    find(wanted, **how)
    time.sleep(2)  # the page settles: fonts, a banner, the end of a scroll
    x, y = middle(find(wanted, **how))
    adb("shell", "input", "tap", str(x), str(y))


def connect(name: str, consent: bool) -> None:
    adb("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", "paceforge://devices", APP)
    tap(rf"{name}\b.*", scroll=True)  # its row of Réglages, which unfolds
    find(f"Connecter {name}")
    shot(f"{name}-ecran")
    tap(f"Connecter {name}")
    if consent:
        find("J.accepte", scroll=True)  # the one card of every agreement (partials/_ask.html): one tap, no box
        shot(f"{name}-accord")
        tap("J.accepte", scroll=True)
    else:
        tap(f"Continuer avec {name}", scroll=True)
    find("AUTORISER")
    shot(f"{name}-marque")
    tap("AUTORISER")
    find("Connecté")
    shot(f"{name}-connecte")
    print(f"{name} : connecté", flush=True)


def without_password() -> None:
    """Réglages › « Sans mot de passe » opens the system's sheet and comes back; so does the sign-in page's button, whose
    code the app's page finishes the sign-in with (docs/connexion-sans-mot-de-passe.md)."""
    adb("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", "paceforge://devices", APP)
    tap(r"Sans mot de passe\b.*", scroll=True)
    tap("Activer", scroll=True)
    find("Se connecter sans mot de passe")
    shot("sans-mot-de-passe-fenetre")
    tap("Annuler")
    tap("Se déconnecter", scroll=True)
    tap("Se connecter|Connexion", scroll=True)
    find("Continuer avec ton empreinte", scroll=True)
    shot("sans-mot-de-passe-connexion")
    tap("Continuer avec ton empreinte", scroll=True)
    tap("ENTRER")
    find("Réglages")
    shot("sans-mot-de-passe-entre")
    print("Sans mot de passe : entré", flush=True)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    adb("install", "-r", sys.argv[1])
    # the home screen, slow on a runner, stops answering and comes back over the app: not needed here
    adb("shell", "pm", "disable-user", "--user", "0", "com.google.android.apps.nexuslauncher", check=False)
    # the app's own question about notifications, which comes when it likes and swallows a touch: answered « no » beforehand
    adb("shell", "pm", "set-permission-flags", APP, "android.permission.POST_NOTIFICATIONS", "user-set", "user-fixed", check=False)
    # Chrome's welcome screens are not the athlete's sign-in
    flags = "chrome --disable-fre --no-first-run --no-default-browser-check --disable-features=Translate"
    adb("shell", f"echo '{flags}' > /data/local/tmp/chrome-command-line")
    adb("shell", "am", "set-debug-app", "--persistent", "com.android.chrome")
    adb("shell", "pm", "grant", "com.android.chrome", "android.permission.POST_NOTIFICATIONS", check=False)
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
    find("Réglages", seconds=180)
    shot("ouverture")
    tap("Réglages")  # the photo, or the initial, at the top of the tab
    # in the seconds after the app opens, a first touch has opened nothing (run of 25 Dec 2026, 19:18 UTC: cause not
    # found, in the app itself and older than the photo): said in the log, then touched again as a person would
    if not any(words == "Prénom" for words, _ in wait(25)):
        shot("reglages-premier-toucher-perdu")
        print("Réglages : le premier toucher n’a rien ouvert, second toucher", flush=True)
        tap("Réglages")
    find("Prénom")
    shot("reglages")
    connect("Strava", consent=False)
    connect("Polar", consent=True)
    without_password()


if __name__ == "__main__":
    try:
        main()
    finally:  # what the phone says, the app's crashes first
        print(adb("logcat", "-b", "crash", "-d", check=False)[:4000], flush=True)
        (OUT / "logcat.txt").write_text(adb("logcat", "-d", check=False))
