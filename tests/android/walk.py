"""The Android app itself, on an emulator: every connection, from its screen to the brand's page and back, then the
screens an athlete uses (tabs, a session moved, events, the agreements).

What no bench shows (tests/browser/native runs the screens in a browser): the real WebView, which names only the site
as a message's sender (no connection answered on Android until 25 Dec 2026), and Chrome's sign-in sheet.
Needs tests.android.site running and an APK whose ORIGIN is that site. Run: python tests/android/walk.py app.apk
A step that fails is said, with its picture, and the next ones run all the same; the run fails at the end.
"""
import json
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import urlopen

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect as connect_ws

APP = "fr.paceforge.mobile"
OUT = Path("android-shots")
# the phone's own, read by measure(): another Android version, another screen
WIDE, HIGH, DENSITY = 1080, 2400, 420
TABS = 2110  # below: the app's own tabs
shots = 0


class MissingError(Exception):
    """What a step waited for never came."""


class UnreadError(MissingError):
    """Chrome's sheet shows its page (the picture has it), and uiautomator reads only the bar around it: the reader's
    defect, not the app's (run of 25 Dec 2026, 20:50 UTC)."""


def adb(*args: str, check: bool = True) -> str:
    return subprocess.run(["adb", *args], check=check, capture_output=True, text=True, errors="replace").stdout


def px(dp: int) -> int:
    return dp * DENSITY // 160


def swipe(start: float, end: float, ms: int) -> None:
    """Up or down the middle of the screen, from one share of its height to another."""
    x = str(WIDE // 2)
    adb("shell", "input", "swipe", x, str(int(HIGH * start)), x, str(int(HIGH * end)), str(ms))


def measure() -> None:
    """The screen, and where the app's tabs begin (three buttons or a gesture bar under them), once the app shows."""
    global WIDE, HIGH, DENSITY, TABS
    WIDE, HIGH = map(int, re.findall(r"(\d+)x(\d+)", adb("shell", "wm", "size"))[-1])
    DENSITY = int(re.findall(r"\d+", adb("shell", "wm", "density"))[-1])
    for _ in range(30):
        tops = [int(re.findall(r"\d+", node["bounds"])[1]) for words, node in nodes()
                if words.strip() == "Coaching" and middle(node)[1] > HIGH * 0.8]
        if tops:
            TABS = min(tops) - px(40)  # the label's top: its drawing is above
            print(f"écran {WIDE}x{HIGH}, onglets sous {TABS}", flush=True)
            return
        time.sleep(1)
    raise SystemExit("onglets de l’app introuvables")


def shot(name: str) -> None:
    global shots
    shots += 1
    with open(OUT / f"{shots:02d}-{name}.png", "wb") as f:
        subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=f, check=False)


def aside(seen: list[tuple[str, dict]]) -> None:
    """What the phone lays over the page, answered as a tester would: notifications yes, Chrome's own offer no."""
    ours = any(words.startswith("Allow PaceForge to send you notifications") for words, _ in seen)
    for words, node in seen:
        # « Wait »: another app of a slow emulator « isn't responding »
        if words in ("No thanks", "Wait") or (ours and words == "Allow"):
            adb("shell", "input", "tap", *map(str, middle(node)))
    # Chrome's offer to translate the page (« French | English »): while it shows, the page's own words are not in the
    # dump. Its « Close » is the last one
    said = [words for words, _ in seen]
    if "French" in said and "English" in said and "Close" in said:
        adb("shell", "input", "tap", *map(str, middle([node for words, node in seen if words == "Close"][-1])))


# What the page on screen says, and where, in its own pixels turned into the phone's: what can be touched first
PAGE = """(() => { const v = visualViewport, k = v.scale * devicePixelRatio;
  return document.visibilityState !== 'visible' ? null : { said: [...document.querySelectorAll('a,button,[role=button]'), ...document.querySelectorAll('h1,h2,p')].map(e => {
    const b = e.getBoundingClientRect();
    return [e.matches('a,button,[role=button]'), e.getAttribute('aria-label') || e.innerText.trim(), b.left - v.offsetLeft, b.top - v.offsetTop, b.right - v.offsetLeft, b.bottom - v.offsetTop, b.width * b.height]; })
    .filter(e => e[1] && e[6] && e[3] >= 0).map(e => [e[0], e[1], ...e.slice(2, 6).map(n => n * k)]) }; })()"""


def chrome_page(port: int = 9222) -> list[tuple[bool, str, list[float]]]:
    """[(can be touched, words, [left, top, right, bottom])] of the page in Chrome's sheet, asked to Chrome itself (DevTools). uiautomator
    turns accessibility on and off at each reading, and Chrome then often tells nothing of a page that is on screen
    (runs of 25 Dec 2026, 20:36, 21:02 and 21:34 UTC; mobile-next/mobilecli#415)."""
    with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as answer:
        pages = [p for p in json.load(answer) if p["type"] == "page"]
    for page in pages:
        with connect_ws(page["webSocketDebuggerUrl"], open_timeout=5, max_size=None) as ws:
            ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": PAGE, "returnByValue": True}}))
            while (said := json.loads(ws.recv(timeout=5))).get("id") != 1:
                pass
        seen = said.get("result", {}).get("result", {}).get("value")
        if seen:
            return [(can, words, box) for can, words, *box in seen["said"]]
    return []


def sheet_nodes(bar: dict) -> list[tuple[str, dict]]:
    """The page under the bar of Chrome's sheet, whose « Close tab » is in its middle (56 dp high)."""
    top = middle(bar)[1] + px(28)
    adb("forward", "tcp:9222", "localabstract:chrome_devtools_remote")
    try:
        return [(words, {"clickable": str(can).lower(),
                         "bounds": "[{:.0f},{:.0f}][{:.0f},{:.0f}]".format(x1, y1 + top, x2, y2 + top)})
                for can, words, (x1, y1, x2, y2) in chrome_page()]
    except (OSError, TimeoutError, WebSocketException, ValueError) as e:
        print(f"Chrome ne répond pas : {type(e).__name__} {e}", flush=True)
        return []


def nodes() -> list[tuple[str, dict]]:
    """[(what a node says, its attributes)] of the screen; none while it moves."""
    dump = adb("exec-out", "uiautomator", "dump", "/dev/tty", check=False)
    try:
        tree = ET.fromstring(dump[dump.index("<?xml"):dump.rindex(">") + 1])
    except (ValueError, ET.ParseError):
        return []
    seen = [(n.get("text") or n.get("content-desc") or "", dict(n.attrib)) for n in tree.iter("node")]
    bar = next((node for words, node in seen if words == "Close tab"), None)
    return seen + sheet_nodes(bar) if bar else seen


def middle(node: dict) -> tuple[int, int]:
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", node["bounds"]))
    return (x1 + x2) // 2, (y1 + y2) // 2


def find(wanted: str, seconds: int = 90, scroll: bool = False) -> dict:
    """The first node that says `wanted` (a regular expression), in view above the app's tabs; what can be touched
    before a title of the same words (« Inviter »)."""
    begun, deadline, turns = time.time(), time.time() + seconds, 0
    while time.time() < deadline:
        seen = nodes()
        said = [node for words, node in seen if re.fullmatch(wanted, words.strip())
                and px(38) < middle(node)[1] < TABS and node["bounds"] != "[0,0][0,0]"]
        if said:
            return next((node for node in said if node.get("clickable") == "true"), said[0])
        aside(seen)
        for words, _ in seen:
            if "prend trop de temps" in words:
                shot("trop-long")
                raise MissingError(f"L’app a renoncé en attendant « {wanted} » : {words}")
        if scroll and time.time() - begun > 10:  # loaded, so further down, then back up
            turns += 1
            swipe(*((0.62, 0.38) if turns % 24 < 9 else (0.38, 0.62)), 400)
        time.sleep(1)
    shot("introuvable")
    said = [words for words, _ in nodes() if words]
    # its close, its address, its lock, « Share », « More options » ; or the brand's page read wrongly, one link
    # said twice and the other not at all while the picture shows both (run of 25 Dec 2026, 22:01 UTC)
    unread = "Close tab" in said and (len(said) <= 6 or "Page de la marque" in said)
    raise (UnreadError if unread else MissingError)(f"« {wanted} » introuvable. À l’écran : {said[:40]}")


def tap(wanted: str, **how) -> None:
    find(wanted, **how)
    time.sleep(2)  # the page settles: fonts, a banner, the end of a scroll
    x, y = middle(find(wanted, **how))
    adb("shell", "input", "tap", str(x), str(y))


def there(wanted: str) -> bool:
    return any(re.fullmatch(wanted, words.strip()) for words, _ in nodes())


def back() -> None:
    adb("shell", "input", "keyevent", "BACK")
    time.sleep(2)


def link(where: str) -> None:
    adb("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", f"paceforge://{where}", APP)


def tab(name: str) -> None:
    """One of the app's own tabs, at the foot of the screen."""
    for _ in range(30):
        seen = nodes()
        aside(seen)
        for words, node in seen:
            if words.strip() == name and middle(node)[1] >= TABS:
                adb("shell", "input", "tap", *map(str, middle(node)))
                return
        time.sleep(1)
    raise MissingError(f"onglet « {name} »")


def write(field: str, words: str) -> None:
    tap(field, scroll=True)
    adb("shell", "input", "text", words.replace(" ", "%s"))
    time.sleep(1)
    adb("shell", "input", "keyevent", "111")  # Escape: the keyboard away, the page stays
    time.sleep(1)


# ── the connections ──

def unfold(name: str, inside: str) -> None:
    """A row of Réglages opened (the page may have kept it open), then what it holds touched, above the next row."""
    link("devices")
    time.sleep(3)
    for _ in range(20):
        find(rf"{name}\b.* (Non c|C)onnecté", scroll=True)
        seen = [(w.strip(), middle(n)[1], n) for w, n in nodes()]
        rows = sorted((y, w) for w, y, _ in seen if re.fullmatch(r".* (Non c|C)onnecté|Profil", w))
        at = next((y for y, w in rows if w.startswith(name)), None)
        if at is None:
            continue
        below = next((y for y, _ in rows if y > at), TABS)
        held = next((n for w, y, n in seen if re.fullmatch(inside, w) and at < y < min(below, TABS)), None)
        if held:
            shot(f"{name}-ecran")
            adb("shell", "input", "tap", *map(str, middle(held)))
            return
        if at > TABS - px(150):  # what it holds would open under the tabs: higher first
            swipe(0.62, 0.38, 500)
        elif below - at < px(84):  # the next row right under it: folded
            tap(rf"{name}\b.* (Non c|C)onnecté")
        else:
            swipe(0.62, 0.48, 500)
        time.sleep(2)
    shot("introuvable")
    raise MissingError(f"« {inside} » sous « {name} »")


def sheet(name: str, consent: bool = False) -> None:
    """From Réglages to the brand's own page, in Chrome's sheet."""
    unfold(name, f"Connecter {name}")
    if consent:
        find("J.accepte", scroll=True)  # the one card of every agreement (partials/_ask.html): one tap, no box
        shot(f"{name}-accord")
        tap("J.accepte", scroll=True)
    else:
        tap(f"Continuer avec {name}", scroll=True)
    find("AUTORISER")
    shot(f"{name}-marque")


def connect(name: str, consent: bool = False) -> None:
    sheet(name, consent)
    tap("AUTORISER")
    find("Connecté")
    shot(f"{name}-connecte")


def refused() -> None:
    """The athlete says no on the brand's page, then disconnects a linked brand."""
    sheet("Strava")
    tap("REFUSER")
    find("Connexion annulée.")
    shot("Strava-refus")


def closed() -> None:
    """The sheet closed with the phone's back key: the connection's screen again, ready for another try."""
    sheet("Strava")
    for _ in range(4):
        back()
        if there("Connecter Strava"):
            break
    find("Connecter Strava")
    shot("Strava-fermee")


def settings() -> None:
    """The photo, or the initial, at the top of the tab, in the seconds after the app opens."""
    tap("Réglages")
    find("Prénom", scroll=True)
    shot("reglages")


def disconnected() -> None:
    unfold("Wahoo", "Déconnecter")
    find("Déconnecter Wahoo \\?.*")
    shot("Wahoo-deconnecter")
    tap("Déconnecter|DÉCONNECTER|OK")  # the app's own question, or Android's
    find("Wahoo Non connecté", scroll=True)
    shot("Wahoo-deconnecte")
    link("devices")  # Réglages again: its loader stayed over it for ever (25 Dec 2026)
    time.sleep(3)
    find("Prénom", scroll=True)
    shot("reglages-apres-deconnexion")


def health_connect() -> None:
    """Android's own health store: the account confirmed, Android's permission screens, the reading (nothing in it)."""
    unfold("Health Connect", "Connecter Health Connect")
    if int(adb("shell", "getprop", "ro.build.version.sdk")) < 34 and \
            "healthdata" not in adb("shell", "pm", "list", "packages", "com.google.android.apps.healthdata"):
        # before Android 14 it is an app of its own, absent here: said, with the way to install it
        find("Health Connect n.est pas installé.*")
        find("Installer Health Connect")
        shot("Health-Connect-absent")
        return
    tap("Continuer avec ce compte", scroll=True)
    end = time.time() + 150
    while time.time() < end and not there("Synchroniser"):
        can = {words: node for words, node in nodes() if node.get("enabled") == "true"}
        # « Allow » first, once « Allow all » turned it on: touched again, « Allow all » takes everything back
        now = next((w for w in ("Get started", "Always allow", "Allow", "Allow all") if w in can), None)
        if now:
            adb("shell", "input", "tap", *map(str, middle(can[now])))
            time.sleep(2)
            shot("Health-Connect-android")
        time.sleep(2)
    find("Synchroniser")
    time.sleep(10)
    shot("Health-Connect-connecte")
    find("Connecté|À actualiser")


# ── the screens ──

def tabs() -> None:
    for name, seen in (("Santé", "Santé · .*"), ("Courses", ".*Trail des Crêtes.*"), ("Coaching", "Coaching")):
        tab(name)
        find(seen)
        time.sleep(4)
        shot(f"onglet-{name}")


DAY = r"(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche) \d+ \w+"


def day(plan: str) -> str:
    """The first day of the calendar that says `plan`, by its date."""
    link("coaching")
    find("Mois")
    for _ in range(12):
        for words, node in nodes():
            m = re.fullmatch(rf"({DAY}), {plan}", words.strip())
            if m and px(38) < middle(node)[1] < TABS:
                return m[1]
        swipe(0.62, 0.46, 500)
        time.sleep(2)
    raise MissingError(f"un jour « {plan} »")


def moved_by_hand() -> None:
    """A session held, dragged to a free day, then « Annuler »."""
    was, free = day("footing prévue.*"), day("repos")
    time.sleep(2)
    a, b = middle(find(f"{was}, .*")), middle(find(f"{free}, .*"))
    adb("shell", "input", "draganddrop", *map(str, (*a, *b)), "1500")
    undo = find("Annuler", seconds=20)  # there 7 s: touched at once
    adb("shell", "input", "tap", *map(str, middle(undo)))
    find(f"{free}, repos", seconds=30)
    shot("seance-annulee")


def moved_by_button() -> None:
    """« Reporter » or « Déplacer » of an open session, then a day touched."""
    was = day("sortie longue prévue.*")
    tap(f"{was}, .*")
    tap("Déplacer|Reporter", scroll=True)
    find("Choisis un jour.*|Où placer.*")
    shot("seance-ou")
    to = next(re.fullmatch(rf"Déplacer au ({DAY}), repos", w.strip()) for w, _ in nodes()
              if re.fullmatch(rf"Déplacer au ({DAY}), repos", w.strip()))[1]
    tap(f"Déplacer au {to}, repos")
    find(f"{to}, sortie longue prévue.*", seconds=30)
    shot("seance-deplacee")


def invited() -> None:
    """The coach's invitation answered: one block in the calendar, under the event's name."""
    link("coaching")
    tap(r"1 invitation à répondre.*|Mes événements")
    tap(r".*Pouet.*")
    find("Tu viens \\?")
    shot("invitation")
    tap("Je viens")
    find("Ta réponse")
    shot("invitation-acceptee")
    link("coaching")
    tap("Semaine suivante")
    find(rf"{DAY}, Pouet prévue.*", scroll=True)
    time.sleep(3)
    shot("evenement-un-seul-bloc")
    names = [w for w, node in nodes() if re.fullmatch(rf"{DAY}, .*Pouet.*", w.strip())]
    if len(names) != 1 or names[0].count("Pouet") != 1:
        raise MissingError(f"un seul bloc « Pouet » : {names}")


def event_made() -> None:
    """An event made on the phone (Android's own date picker), its link shared, someone invited."""
    link("coaching")
    tap("Ajouter")
    tap("Mes événements.*")
    tap("Nouvel événement")
    write("Nom.*|Ex. Sortie longue du samedi", "Sortie Android")
    tap("Jour.*", scroll=True)
    time.sleep(3)
    shot("evenement-date")
    tap("SET|Set|OK|DÉFINIR|Définir")
    write("Lieu de rendez-vous.*|Ex. Parking du lac, Annecy", "Parking")
    shot("evenement-rempli")
    tap("Créer l.événement", scroll=True)
    tap("Envoyer le lien", scroll=True)
    time.sleep(5)
    shot("evenement-partage")
    find(r"(?s).*Tu viens.*invitation/.*|.*invitation/.*", seconds=30)
    back()
    tap("Florent", scroll=True)
    tap("Inviter", scroll=True)
    find("Invitation envoyée.*", scroll=True)
    shot("evenement-invite")


def chat() -> None:
    """« Discuter de mon plan »: its agreement, then a question answered."""
    link("coaching")
    tap("Discuter")
    find("J.accepte", scroll=True)
    shot("discussion-accord")
    tap("J.accepte", scroll=True)
    tap(".*chargée.*")
    find("(?s).*elle dépasse ta moyenne.*")  # no scroll: a slide down closes the chat
    shot("discussion-reponse")


def without_password() -> None:
    """Réglages › « Sans mot de passe » opens the system's sheet and comes back; so does the sign-in page's button, whose
    code the app's page finishes the sign-in with (docs/connexion-sans-mot-de-passe.md)."""
    link("devices")
    time.sleep(3)
    tap(r"Sans mot de passe\b.*", scroll=True)
    tap("Activer la connexion sans mot de passe", scroll=True)  # Notifications has its own « Activer »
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


STEPS = [
    ("Réglages dès l’ouverture", settings), ("Strava, fenêtre fermée", closed),
    ("Strava refusé", refused), ("Strava", lambda: connect("Strava")),
    ("COROS et l’accord santé", lambda: connect("COROS", consent=True)),
    *((name, lambda name=name: connect(name)) for name in (
        "Garmin Connect", "Wahoo", "Polar", "Oura", "WHOOP", "Withings")),
    ("Wahoo déconnecté", disconnected), ("Health Connect", health_connect),
    ("Onglets", tabs), ("Séance glissée puis remise", moved_by_hand),
    ("Séance déplacée par le bouton", moved_by_button),
    ("Invitation acceptée, un seul bloc", invited), ("Événement créé, partagé, invité", event_made),
    ("Accord de la discussion", chat), ("Sans mot de passe", without_password)]
# The site's own pages, as read through the phone's WebView. Android 11's emulator image keeps the WebView of 2020 (83),
# which a real phone replaced long ago through the Play Store, and its screen reader says these pages another way:
# there the app's own steps run (connections, Health Connect absent), these are said « non essayé » (25 Dec 2026)
PAGES = {"Onglets", "Séance glissée puis remise", "Séance déplacée par le bouton",
         "Invitation acceptée, un seul bloc", "Événement créé, partagé, invité", "Sans mot de passe"}


def webview() -> int:
    """The major version of the phone's WebView; 0 when the phone does not say."""
    said = adb("shell", "dumpsys", "webviewupdate", check=False)
    m = re.search(r"Current WebView package[^\n]*?(\d+)\.\d+\.\d+", said)
    return int(m[1]) if m else 0


def opened() -> None:
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
    find("Réglages", seconds=180)


def again() -> None:
    """The app from its start. Chrome too: a sheet left open came back in place of the next brand's."""
    adb("shell", "am", "force-stop", APP)
    adb("shell", "am", "force-stop", "com.android.chrome")
    opened()


def main() -> int:
    OUT.mkdir(exist_ok=True)
    adb("install", "-r", sys.argv[1])
    # the home screen, slow on a runner, stops answering and comes back over the app: not needed here
    adb("shell", "pm", "disable-user", "--user", "0", "com.google.android.apps.nexuslauncher", check=False)
    # Chrome's welcome screens are not the athlete's sign-in
    flags = "chrome --disable-fre --no-first-run --no-default-browser-check --disable-features=Translate"
    adb("shell", f"echo '{flags}' > /data/local/tmp/chrome-command-line")
    adb("shell", "am", "set-debug-app", "--persistent", "com.android.chrome")
    adb("shell", "pm", "grant", "com.android.chrome", "android.permission.POST_NOTIFICATIONS", check=False)
    opened()
    measure()
    shot("ouverture")
    failed, old = 0, 0 < webview() < 100
    for name, step in STEPS:
        if old and name in PAGES:
            print(f"non essayé  {name} : WebView {webview()} de l’image, qu’aucun téléphone n’a plus", flush=True)
            continue
        try:
            try:
                step()
            except UnreadError as why:  # once more, from the app's opening
                print(f"page de Chrome non lue, étape reprise : {name} : {why}", flush=True)
                again()
                step()
            print(f"ok     {name}", flush=True)
        except MissingError as why:
            failed += 1
            print(f"ÉCHEC  {name} : {why}", flush=True)
            again()
    return failed


if __name__ == "__main__":
    try:
        failures = main()
    finally:  # what the phone says, the app's crashes first
        print(adb("logcat", "-b", "crash", "-d", check=False)[:4000], flush=True)
        (OUT / "logcat.txt").write_text(adb("logcat", "-d", check=False))
    sys.exit(1 if failures else 0)
