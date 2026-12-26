import html
import logging
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid

from app.config import settings

logger = logging.getLogger(__name__)


def send_email(to: str, subject: str, html_body: str, text: str | None = None,
               headers: dict[str, str] | None = None) -> bool:
    """Send an email via SMTP. Returns True on success. `text`: the same for a mailbox that shows no HTML (and for the
    spam filters, which mistrust a mail without it)."""
    if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        logger.warning("SMTP not configured, email not sent: %s", subject)  # never the address
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = settings.SMTP_FROM
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=False)
        msg["Message-ID"] = make_msgid(domain="paceforge.fr")
        for name, value in (headers or {}).items():
            msg[name] = value
        if text:
            msg.attach(MIMEText(text, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
            # the server's certificate and name checked against the system's CAs: without a context, starttls()
            # encrypts towards whoever answers, and the login and the reset links would go to them
            server.starttls(context=ssl.create_default_context())
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.sendmail(settings.SMTP_FROM, to, msg.as_string())

        logger.info("Email sent: %s", subject)
        return True
    except Exception as e:  # its type only: a refused recipient's error message holds the address
        logger.warning("Failed to send email: %s (%s)", subject, type(e).__name__)
        return False


def _send(to: str, subject: str, title: str, words: str, button: str, url: str, small: str = "",
          off_url: str | None = None) -> bool:
    """Every mail of PaceForge: a title, a few words, one button, a small line. `off_url`: one of the notifications
    (services/notifications), with its way out, in the mail and for the mailbox's own « Se désabonner » (RFC 8058)."""
    def e(value: str) -> str:
        return html.escape(value, quote=True)

    foot, plain = "", ""
    if small:
        foot = f'<p style="margin: 24px 0 0; color: #6b7280; font-size: 12px; line-height: 1.6;">{e(small)}</p>'
        plain = f"\n\n{small}"
    if off_url:
        choices = f"{settings.BASE_URL.rstrip('/')}/settings#notifications"
        foot += (f'<p style="margin: 24px 0 0; color: #6b7280; font-size: 12px; line-height: 1.6;">'
                 f'<a href="{e(choices)}" style="color: #6b7280;">Régler mes notifications</a> · '
                 f'<a href="{e(off_url)}" style="color: #6b7280;">Ne plus recevoir ces mails</a></p>')
        plain += f"\n\nRégler mes notifications : {choices}\nNe plus recevoir ces mails : {off_url}"
    page = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{e(title)}</title></head>
<body style="margin: 0; background: #ffffff;">
    <div style="font-family: Inter, system-ui, -apple-system, 'Segoe UI', sans-serif; max-width: 480px; margin: 0 auto; padding: 32px 24px;">
        <p style="margin: 0 0 24px; font-size: 14px; font-weight: 700; color: #0B5F6E;">PaceForge</p>
        <h1 style="margin: 0; font-size: 20px; line-height: 1.3; font-weight: 700; color: #111111;">{e(title)}</h1>
        <p style="margin: 12px 0 0; color: #4b5563; font-size: 15px; line-height: 1.6;">{e(words)}</p>
        <a href="{e(url)}" style="display: inline-block; margin-top: 20px; padding: 12px 24px; background: #111111; color: #ffffff; border-radius: 999px; text-decoration: none; font-size: 15px; font-weight: 600;">{e(button)}</a>
        {foot}
    </div>
</body></html>"""
    # passed only when there is one: most mails have none
    more = {"headers": {"List-Unsubscribe": f"<{off_url}>",
                        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}} if off_url else {}
    return send_email(to, " ".join(subject.split()), page, text=f"{title}\n\n{words}\n\n{button} : {url}{plain}\n", **more)


def send_verification_email(to: str, token: str) -> bool:
    url = f"{settings.BASE_URL}/auth/verify-email?token={token}"
    return _send(to, "Confirme ton compte PaceForge", "Bienvenue sur PaceForge",
                 "Confirme ton adresse e-mail pour activer ton compte.", "Confirmer mon e-mail", url,
                 f"Le lien est valable 24 h. Ou copie-le : {url}")


def send_password_reset_email(to: str, token: str) -> bool:
    return _send(to, "Réinitialise ton mot de passe PaceForge", "Nouveau mot de passe",
                 "Tu as demandé à changer ton mot de passe. Le lien expire dans 1 heure.", "Choisir mon mot de passe",
                 f"{settings.BASE_URL}/auth/reset-password?token={token}",
                 "Si tu n’as rien demandé, ignore ce mail : ton mot de passe ne change pas.")


def send_password_changed_email(to: str) -> bool:
    """After a reset: whoever did it, the mailbox's owner knows."""
    return _send(to, "Ton mot de passe PaceForge a changé", "Mot de passe changé",
                 "Le mot de passe de ton compte vient d’être changé, et tes autres appareils sont déconnectés.",
                 "Ce n’est pas moi", f"{settings.BASE_URL}/auth/forgot-password",
                 "Si c’est bien toi, tu n’as rien à faire.")


def send_passkey_added_email(to: str, where: str) -> bool:
    """A new way into the account: its owner knows, whoever added it."""
    return _send(to, "Connexion sans mot de passe activée sur PaceForge", "Connexion sans mot de passe activée",
                 f"Ton compte s’ouvre maintenant aussi avec une clé d’accès ({where}).",
                 "Ce n’est pas moi", f"{settings.BASE_URL}/auth/forgot-password",
                 "Si c’est bien toi, tu n’as rien à faire. Sinon, change ton mot de passe : les clés d’accès seront retirées.")


def send_identity_added_email(to: str, name: str) -> bool:
    return _send(to, f"Ton compte PaceForge s’ouvre avec {name}", f"Connexion avec {name}",
                 f"Ton compte s’ouvre maintenant aussi avec ton compte {name}, qui a la même adresse.",
                 "Ce n’est pas moi", "mailto:contact@paceforge.fr", "Si c’est bien toi, tu n’as rien à faire.")


def send_login_alert_email(to: str) -> bool:
    """The account's login cap was just reached (app.services.auth.ACCOUNT_LIMITS): its owner is told, once per
    window of the cap."""
    return _send(to, "Tentatives de connexion à ton compte PaceForge", "Tentatives de connexion",
                 "Plusieurs tentatives de connexion à ton compte ont échoué. Pendant une heure, seuls les appareils où "
                 "tu t’es déjà connecté peuvent s’y connecter. Si ce n’est pas toi, change ton mot de passe.",
                 "Changer mon mot de passe", f"{settings.BASE_URL}/auth/forgot-password")


def send_notification_email(to: str, title: str, words: str, url: str, off_url: str) -> bool:
    """A notification that also goes by mail (services/notifications)."""
    return _send(to, title, title, words, "Ouvrir PaceForge", url, off_url=off_url)
