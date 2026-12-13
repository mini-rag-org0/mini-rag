import httpx
import logging

logger = logging.getLogger("uvicorn")

# One HTTP client shared by every message. Creating a client per message
# (and never closing it) leaked open connections and sockets.
_shared_client: httpx.AsyncClient = None


def get_shared_client() -> httpx.AsyncClient:
    global _shared_client
    if _shared_client is None or _shared_client.is_closed:
        _shared_client = httpx.AsyncClient(timeout=10.0)
    return _shared_client


async def close_shared_client():
    """Called on app shutdown."""
    global _shared_client
    if _shared_client is not None and not _shared_client.is_closed:
        await _shared_client.aclose()
    _shared_client = None

class WhatsAppService:
    def __init__(self, api_token: str, phone_number_id: str):
        self.api_token = api_token
        self.phone_number_id = phone_number_id
        self.base_url = f"https://graph.facebook.com/v19.0/{phone_number_id}/messages"
        self.headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json"
        }

    async def send_message(self, to_phone_number: str, text: str) -> bool:
        """
        Send a text message using WhatsApp Cloud API.
        """
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone_number,
            "type": "text",
            "text": {
                "preview_url": False,
                "body": text
            }
        }

        try:
            response = await get_shared_client().post(
                self.base_url,
                headers=self.headers,
                json=payload,
            )
                
            if response.status_code in (200, 201):
                logger.info(f"Sent WhatsApp message to ...{str(to_phone_number)[-4:]}")
                return True
            else:
                logger.error(f"Failed to send WhatsApp message. Status: {response.status_code}, Response: {response.text}")
                return False
        except Exception as e:
            logger.error(f"Exception occurred while sending WhatsApp message: {str(e)}")
            return False

