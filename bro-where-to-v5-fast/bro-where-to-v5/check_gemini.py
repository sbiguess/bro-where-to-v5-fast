"""Quick check that your Gemini key works. Run:  python check_gemini.py"""
import os

from dotenv import load_dotenv
from google import genai

load_dotenv(".env", override=True)

key = os.getenv("GEMINI_API_KEY", "").strip().strip("'\"").strip()
model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

print("Key found:      ", bool(key) and key != "YOUR_GEMINI_API_KEY")
print("Key length:     ", len(key), "(Gemini keys are normally 39)")
print("Starts with:    ", key[:4], "(normally AIza)")
print("Model:          ", model)

try:
    client = genai.Client(api_key=key)
    reply = client.models.generate_content(model=model, contents="Say hello in one short sentence.")
    print("SUCCESS:", reply.text)
except Exception as exc:
    print("FAILED:", type(exc).__name__, "-", str(exc)[:300])
