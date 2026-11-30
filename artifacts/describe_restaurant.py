
import base64
import mimetypes
import requests

# --- APIFREE CONFIG ---
API_KEY = "sk-pxTFs5f8sRRiizCC0ybM1e8A4Zzff"
IMAGE_PATH = "restaurant.png"
MODEL = "qwen/qwen3.5-397b-a17b"  # or "qwen/qwen3.5-397b-a17b" / "moonshotai/kimi-k2.5"


def encode_image(image_path: str) -> str:
    mime_type, _ = mimetypes.guess_type(image_path)
    if not mime_type:
        mime_type = "image/jpeg"
    with open(image_path, "rb") as f:
        encoded = base64.b64encode(f.read()).decode("utf-8")
    return f"data:{mime_type};base64,{encoded}"


def create_telegram_message(image_path: str) -> str:
    url = "https://api.apifree.ai/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {API_KEY}",
    }

    prompt = (
        "Write a SHORT Telegram status message (max 6-8 lines, under 700 characters) "
        "summarizing ONLY the main details of this restaurant CCTV image.\n"
        "Rules:\n"
        "- Boxes labeled 'WAITER ...' are staff; 'P##' boxes are guests.\n"
        "- Georgian table labels say 'მაგიდა' (= Table).\n"
        "- Only report what is clearly visible; do not guess hidden/blurry details.\n"
        "- Use plain text with emojis (no Markdown symbols like ** or #).\n\n"
        "Format like this:\n"
        "🕒 Time: <timestamp from image>\n"
        "🍽️ Active Tables: <list each labeled table with guest count & timer>\n"
        "🤵 Staff: <waiter ID & brief action/location, or 'None visible'>\n"
        "📌 Status: <1 short sentence summarizing the room>"
    )

    payload = {
        "model": MODEL,
        "max_tokens": 350,
        "temperature": 0.1,
        "stream": False,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": encode_image(image_path)}},
                ],
            }
        ],
    }

    r = requests.post(url, headers=headers, json=payload, timeout=90)
    data = r.json()
    if "choices" not in data:
        raise RuntimeError(f"API Error: {data}")
    return data["choices"][0]["message"]["content"].strip()


if __name__ == "__main__":
    message = create_telegram_message(IMAGE_PATH)
    print(message)