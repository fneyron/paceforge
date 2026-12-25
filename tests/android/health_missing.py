"""Temporary: Health Connect's screen on a phone that has it (API 34) or not (API 30)."""
import sys
from tests.android import connect as c

c.OUT.mkdir(exist_ok=True)
c.adb("install", "-r", sys.argv[1])
c.adb("shell", "pm", "disable-user", "--user", "0", "com.google.android.apps.nexuslauncher", check=False)
c.adb("shell", "am", "start", "-W", "-n", f"{c.APP}/.MainActivity")
c.find("Réglages", seconds=180)
c.adb("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", "paceforge://health", c.APP)
c.tap("Connecter Health Connect")
try:
    if sys.argv[2] == "30":
        c.find("Health Connect n.est pas installé ou pas à jour sur ce téléphone.")
        c.find("Installer Health Connect")
        c.shot("sans-health-connect")
        c.tap("Installer Health Connect")
        c.time.sleep(6)
        c.shot("apres-installer")
        print(c.adb("shell", "dumpsys activity activities | grep -iE 'play.google|healthdata' | head", check=False))
    else:
        c.find(".*(Camille|autorise|accepte).*", seconds=60)
        c.shot("avec-health-connect")
        assert not any("pas installé" in w for w, _ in c.nodes())
finally:
    (c.OUT / "logcat.txt").write_text(c.adb("logcat", "-d", check=False))
print("ok", flush=True)
