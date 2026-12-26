"""Nachrichten ueber deinen eigenen Telegram-Bot (Bot-Token + Chat-ID in den Einstellungen). Laeuft im Hintergrund."""
import json, threading, urllib.parse, urllib.request

API = "https://api.telegram.org/bot{}/{}"


def _call(token, method, data=None, timeout=15):
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(API.format(token.strip(), method), data=body, headers={"User-Agent": "robrun-overlay/0.1"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8"))


def senden(cfg, text, fertig=None, log=None):
    """Nicht blockierend. fertig(ok, fehlertext) wird im Hintergrund-Thread aufgerufen (optional)."""
    token, chat = (cfg.get("telegram_token") or "").strip(), str(cfg.get("telegram_chat") or "").strip()
    if not token or not chat:
        if fertig: fertig(False, "Bot-Token oder Chat-ID fehlt")
        return

    def run():
        try:
            r = _call(token, "sendMessage", {"chat_id": chat, "text": text, "disable_web_page_preview": "true"})
            ok = bool(r.get("ok")); err = "" if ok else r.get("description", "unbekannter Fehler")
        except Exception as e:
            ok, err = False, str(e)
        if log: log("Telegram " + ("gesendet: " + text.splitlines()[0] if ok else "FEHLER: " + err))
        if fertig: fertig(ok, err)
    threading.Thread(target=run, daemon=True).start()


def chat_finden(token):
    """Letzte Chat-ID aus den Nachrichten an den Bot (vorher dem Bot eine Nachricht schreiben). -> (chat_id, name) oder (None, fehler)."""
    try:
        r = _call(token, "getUpdates", {"limit": 20, "timeout": 0})
        for u in reversed(r.get("result", [])):
            m = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
            c = m.get("chat")
            if c: return str(c["id"]), c.get("title") or c.get("first_name") or c.get("username") or ""
        return None, "Keine Nachricht gefunden – schreib deinem Bot zuerst irgendwas (z. B. /start)."
    except Exception as e:
        return None, str(e)
