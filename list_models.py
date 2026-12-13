# list_models.py: lists Gemini models available to your API key so you can pick BIG_MODEL.
import os
from dotenv import load_dotenv
from google import genai

# Load GEMINI_API_KEY from .env without printing or committing secrets.
load_dotenv()
api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    raise ValueError("GEMINI_API_KEY is missing in .env")

client = genai.Client(api_key=api_key)

print("Available models supporting generateContent:")
for model in client.models.list():
    actions = model.supported_actions or []
    if "generateContent" in actions:
        print(f"- {model.name} ({model.display_name})")
