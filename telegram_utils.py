import html
import httpx
import asyncio

# Language flag mapping
LANG_FLAGS = {
    "en": "🇬🇧", "it": "🇮🇹", "jp": "🇯🇵", "fr": "🇫🇷",
    "de": "🇩🇪", "es": "🇪🇸", "pt": "🇵🇹", "kr": "🇰🇷",
    "zh-cn": "🇨🇳", "zh": "🇨🇳"
}

def _safe(val, fallback=""):
    """Returns val if truthy, else fallback. Prevents NoneType errors."""
    return val if val else fallback


class TelegramNotifier:
    """Telegram notification utility for CardTrader Sniper Bot."""

    def __init__(self):
        import os
        from dotenv import load_dotenv
        load_dotenv()
        
        self.token = os.getenv("TELEGRAM_BOT_TOKEN", "7658826419:AAH1vH66Fefqf14SqInAZ_buwgj_aHWjf-I")
        self.chat_id = os.getenv("TELEGRAM_CHAT_ID", "-1002663985995")
        self.base_url = f"https://api.telegram.org/bot{self.token}"

    async def send_message(self, text: str):
        """Send a simple text message."""
        url = f"{self.base_url}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML"
        }
        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(url, json=payload, timeout=15.0)
                if response.status_code != 200:
                    print(f"[Telegram] Send failed: {response.text}")
                return response.status_code == 200
            except Exception as e:
                print(f"[Telegram] Error sending message: {e}")
                return False

    async def send_card_alert(self, card_info: dict):
        """Send a professional card deal alert with photo, flags, and serial."""
        url = f"{self.base_url}/sendPhoto"

        # Safe extraction of all fields
        lang = _safe(card_info.get("language"), "??").lower()
        flag = LANG_FLAGS.get(lang, "❓")
        name = html.escape(_safe(card_info.get("name"), "Unknown"))
        serial = html.escape(_safe(card_info.get("card_number")))
        serial_str = f" [<code>{serial}</code>]" if serial else ""
        img_url = _safe(card_info.get("img_url"))
        link_url = _safe(card_info.get("url"), "#")

        caption = (
            f"🚨 <b>DEAL FOUND!</b>\n\n"
            f"🃏 <b>{name}</b>{serial_str}\n"
            f"🌐 {flag} <b>{lang.upper()}</b>\n\n"
            f"💰 <b>Best price: {card_info.get('p1', 0)}€</b>\n"
            f"📉 <b>Next price: {card_info.get('p2', 0)}€</b>\n"
            f"🔥 <b>Gap: {card_info.get('diff_abs', 0)}€ ({card_info.get('diff_pct', 0)}%)</b>\n\n"
            f'<a href="{link_url}">🔗 VIEW ON CARDTRADER</a>'
        )

        payload = {
            "chat_id": self.chat_id,
            "caption": caption,
            "parse_mode": "HTML"
        }

        # Only include photo if we have a valid URL
        if img_url:
            payload["photo"] = img_url
            send_url = f"{self.base_url}/sendPhoto"
        else:
            # Fallback to text if no image
            payload["text"] = caption
            del payload["caption"]
            send_url = f"{self.base_url}/sendMessage"

        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(send_url, json=payload, timeout=20.0)
                if response.status_code != 200:
                    print(f"[Telegram DBG] Rejected: {response.text}")
                    # Retry as plain text if photo failed
                    if "photo" in payload:
                        fallback = {
                            "chat_id": self.chat_id,
                            "text": caption,
                            "parse_mode": "HTML"
                        }
                        resp2 = await client.post(f"{self.base_url}/sendMessage", json=fallback, timeout=10.0)
                        return resp2.status_code == 200
                return response.status_code == 200
            except Exception as e:
                print(f"[Telegram] Error sending card alert: {e}")
                return False


# Global instance
notifier = TelegramNotifier()

if __name__ == "__main__":
    async def main():
        res = await notifier.send_message("🚀 <b>Test:</b> Sniper Bot is working!")
        print(f"Test result: {res}")

    asyncio.run(main())
