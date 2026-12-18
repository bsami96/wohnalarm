"""Python 3.10+ | Yerel ilan HTML'i, ağ erişimi sadece --send ile Telegram'a.
python ilan_takip.py --test
python ilan_takip.py ilanlar.html
python ilan_takip.py ilanlar.html --init
python ilan_takip.py ilanlar.html --send
--init mevcut eşleşmeleri sessizce kaydeder. Sonraki dosyalarda --send kullanın.
--send için TELEGRAM_BOT_TOKEN ve TELEGRAM_CHAT_ID tanımlı değilse etkileşimli eşleştirme yapılır.
Aynı kalıcı veritabanını kullanın. HTML ve veritabanını repoya eklemeyin.
"""
import argparse
import json
import os
import re
import sqlite3
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

BASE = "https://www.stwdo.de/freie-zimmer/"


class Cards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards = {}
        self.current = self.field = None
        self.blocked = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id") == "housing-offers-access-form":
            self.blocked = True
        if tag == "a":
            match = re.fullmatch(r"(?:https://www\.stwdo\.de)?/freie-zimmer/([0-9]+)/?(?:[?#].*)?",
                                 a.get("href") or "")
            self.current = match[1] if match else None
            self.parts = {"p": [], "h4": [], "span": []}
            self.field = None
        elif self.current and tag in self.parts and not self.field:
            self.field = tag

    def handle_data(self, data):
        if self.field:
            self.parts[self.field].append(data)

    def handle_endtag(self, tag):
        if tag == self.field:
            self.field = None
        if tag == "a" and self.current:
            address, title, labels = (" ".join(" ".join(v).split()) for v in self.parts.values())
            if title:
                self.cards[self.current] = (address, title, labels.split("Mehr Informationen")[0].strip())
            self.current = self.field = None


def parse(html):
    parser = Cards()
    parser.feed(html)
    parser.close()
    if parser.blocked or not parser.cards:
        raise ValueError("İlan listesi doğrulanamadı. Kayıt değişmedi.")
    return parser.cards


def matches(card):
    address, title, _ = card
    if re.search(r"\b(?:Hagen|Iserlohn)\b", address + " " + title, re.I):
        return False
    return bool(re.search(r"\bEinzel[\s\-‑–­]*(?:apartment|appartement)s?\b", title, re.I))


from urllib.error import HTTPError


def telegram(method, data):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not re.fullmatch(r"[0-9]+:[\w-]+", token):
        raise ValueError("Bot token biçimini kontrol edin.")
    try:
        req = Request(f"https://api.telegram.org/bot{token}/{method}",
                      data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=20) as response:
            result = json.load(response)
            if result.get("ok") is not True:
                raise ValueError
            return result["result"]
    except HTTPError as exc:
        if exc.code in (401, 404):
            raise ValueError("Telegram token'ı kabul etmedi. BotFather'dan tam token'ı kopyala.") from None
        if exc.code == 409:
            raise RuntimeError("Telegram bağlantı çakışması. Webhook veya başka bir bot işlemi etkin olabilir.") from None
        raise RuntimeError(f"Telegram hatası (HTTP {exc.code}).") from None
    except Exception:
        raise RuntimeError("Telegram yanıtı doğrulanamadı. Bağlantıyı ve bot bilgilerini kontrol edin.") from None


def pair():
    import secrets
    if not os.environ.get("TELEGRAM_BOT_TOKEN"):
        os.environ["TELEGRAM_BOT_TOKEN"] = input("Bot token (ekranda görünür): ").strip()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise ValueError("Token boş. Tekrar çalıştırıp token'ı yapıştır ve Enter'a bas.")
    print(f"Token alındı ({len(token)} karakter). Telegram kontrol ediliyor...")
    bot = telegram("getMe", {})
    if not bot.get("is_bot") or not bot.get("username"):
        raise ValueError("Bot doğrulanamadı.")
    print("Doğrulanan bot: https://t.me/" + bot["username"])
    code = secrets.token_hex(5)
    print("Kendi botuna özel mesaj olarak yalnızca şu kodu gönder:", code)
    input("Gönderdikten sonra burada Enter'a bas. ")
    for update in reversed(telegram("getUpdates", {"timeout": 4})):
        msg = update.get("message", {})
        chat = msg.get("chat", {})
        if (msg.get("text") or "").strip() == code and chat.get("type") == "private":
            os.environ["TELEGRAM_CHAT_ID"] = str(chat["id"])
            print("Chat ID:", chat["id"])
            return
    raise ValueError("Kod bulunamadı. Doğru bota yazdığını kontrol edip yeniden dene.")


def send(message):
    if not all(os.environ.get(k) for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")):
        pair()
    telegram("sendMessage", {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": message})
    print("Telegram mesajı gönderildi.")


def report(path, db, notify=send):
    """Report one saved snapshot without marking listings as seen."""
    try:
        cards = parse(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        notify("⚠️ Wohnalarm | Kayıtlı HTML okunamadı veya ilan kartları bulunamadı. İlan sayısı doğrulanamadı.")
        raise
    ids = {i for i, card in cards.items() if matches(card)}
    new = "bilinmiyor (geçmiş yok)" if ids else "0"
    if db.exists():
        try:
            con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                seen = {str(row[0]) for row in con.execute("SELECT id FROM seen")}
                new = str(len(ids - seen))
            finally:
                con.close()
        except sqlite3.Error:
            notify("⚠️ Wohnalarm | İlan geçmişi okunamadı. Yeni ilan sayısı doğrulanamadı.")
            raise
    message = ("🟢 Wohnalarm | Kayıtlı HTML kontrol edildi\n"
               f"İncelenen ilan: {len(cards)}\nUygun ilan: {len(ids)}\n"
               f"Yeni uygun ilan: {new}\nGeçmiş değiştirilmedi.")
    print(message.lstrip("🟢 "))
    notify(message)


def process(html, db, mode="preview", notify=send):
    cards = parse(html)
    selected = {i: c for i, c in cards.items() if matches(c)}
    print(f"{len(cards)} ilan, {len(selected)} eşleşme")
    if mode == "send" and not db.exists():
        raise ValueError("Önce --init ile ilk listeyi kaydedin.")
    con = sqlite3.connect(db if mode != "preview" or db.exists() else ":memory:")
    try:
        con.execute("CREATE TABLE IF NOT EXISTS seen(id TEXT PRIMARY KEY)")
        for i, card in selected.items():
            with con:
                con.execute("BEGIN IMMEDIATE")
                if con.execute("SELECT 1 FROM seen WHERE id=?", (i,)).fetchone():
                    continue
                message = "\n".join([*card, BASE + i])
                if mode == "preview":
                    print(message)
                    continue
                if mode == "send":
                    notify(message)
                con.execute("INSERT INTO seen VALUES (?)", (i,))
    finally:
        con.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("html", type=Path, nargs="?")
    cli.add_argument("--db", type=Path, default=Path("ilanlar.sqlite3"))
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--init", action="store_true")
    group.add_argument("--send", action="store_true")
    group.add_argument("--test", action="store_true")
    group.add_argument("--report", action="store_true", help="Kayıtlı HTML özetini Telegram'a gönder")
    args = cli.parse_args()
    try:
        if args.test:
            pair()
            send("Wohnalarm | Test başarılı. Telegram bağlantısı çalışıyor.")
            cli.exit()
        if not args.html:
            cli.error("HTML dosyası seçin veya --test kullanın.")
        if args.report:
            report(args.html, args.db)
            cli.exit()
        process(args.html.read_text(encoding="utf-8"), args.db,
                "init" if args.init else "send" if args.send else "preview")
    except (EOFError, OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
        cli.error(str(exc))

