import os
import re
import json
import hashlib
import requests
from google import genai
from google.genai import types
from ics import Calendar, Event

BULLETIN_PAGE_URL = "https://stpiusvchapel.org"
OUTPUT_ICS_FILE = "bulletin.ics"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

def get_latest_pdf_url(page_url):
    headers = {"User-Agent": "Mozilla/5.0"}
    resp = requests.get(page_url, headers=headers, timeout=15)
    resp.raise_for_status()
    clean_html = resp.text.replace(r"\/", "/")
    match = re.search(r'https://stpiusvchapel\.org/wp-content/uploads/[^"\'\s>]+\.pdf', clean_html)
    if not match:
        raise ValueError("Could not find a PDF link on the bulletin page.")
    return match.group(0)

def extract_events_from_pdf(pdf_bytes):
    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = """
    Extract all scheduled events, special Masses, devotions, meetings, and announcements with dates from this 2-page church bulletin.
    Return ONLY a raw JSON array of objects (no markdown formatting) using this exact structure:
    [
      {
        "title": "Event Name",
        "start": "YYYY-MM-DDTHH:MM:SS-05:00",
        "end": "YYYY-MM-DDTHH:MM:SS-05:00",
        "location": "St. Pius V Chapel, 8 Pond Place, Oyster Bay Cove, NY 11771",
        "description": "Brief details from the bulletin"
      }
    ]
    Rules:
    - Use America/New_York offset (-05:00 for EST, -04:00 for EDT).
    - If an event has no end time listed, set the end time to 1 hour after the start time.
    - If an event is all-day (no specific time), use "YYYY-MM-DDT09:00:00-05:00" to "YYYY-MM-DDT10:00:00-05:00".
    """
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[
            types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
            prompt
        ]
    )
    raw_text = response.text.strip()
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\n|\n```$", "", raw_text)
    return json.loads(raw_text)

def build_ics(events_data, output_path):
    cal = Calendar()
    for item in events_data:
        event = Event()
        event.name = item["title"]
        event.begin = item["start"]
        event.end = item["end"]
        event.location = item.get("location", "8 Pond Place, Oyster Bay Cove, NY 11771")
        event.description = item.get("description", "")
        uid_seed = f"{item['title']}-{item['start'][:10]}"
        event.uid = hashlib.md5(uid_seed.encode()).hexdigest() + "@stpiusvchapel.org"
        cal.events.add(event)
    with open(output_path, "w", encoding="utf-8") as f:
        f.writelines(cal.serialize_iter())

if __name__ == "__main__":
    pdf_url = get_latest_pdf_url(BULLETIN_PAGE_URL)
    pdf_data = requests.get(pdf_url, timeout=20).content
    events = extract_events_from_pdf(pdf_data)
    build_ics(events, OUTPUT_ICS_FILE)
