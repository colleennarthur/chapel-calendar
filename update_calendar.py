import os
import re
import json
import hashlib
from datetime import timedelta
import requests
from google import genai
from google.genai import types
from ics import Calendar, Event

BULLETIN_PAGE_URL = "https://stpiusvchapel.org" + "/bulletin/"
OUTPUT_ICS_FILE = "bulletin.ics"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

def get_bulletin_media(page_url):
    headers = {"User-Agent": "Mozilla/5.0"}
    resp = requests.get(page_url, headers=headers, timeout=15)
    resp.raise_for_status()
    clean_html = resp.text.replace(r"\/", "/")

    # 1. Check for a PDF link first
    pdf_match = re.search(r'https://stpiusvchapel\.org/wp-content/uploads/[^"\'\s>]+\.pdf', clean_html)
    if pdf_match:
        pdf_bytes = requests.get(pdf_match.group(0), headers=headers, timeout=20).content
        return [types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")]

    # 2. Otherwise grab the bulletin images posted inside the page content
    content_area = clean_html.split("Chapel Bulletin", 1)[-1].split("Contact Info", 1)[0]
    img_urls = re.findall(r'https://stpiusvchapel\.org/wp-content/uploads/[^"\'\s>]+\.(?:jpg|jpeg|png)', content_area, re.IGNORECASE)
    
    # Remove duplicate URLs while keeping page order
    unique_imgs = list(dict.fromkeys(img_urls))
    if not unique_imgs:
        raise ValueError("Could not find any PDF or bulletin images on the page.")

    parts = []
    for url in unique_imgs:
        mime = "image/png" if url.lower().endswith(".png") else "image/jpeg"
        img_bytes = requests.get(url, headers=headers, timeout=20).content
        parts.append(types.Part.from_bytes(data=img_bytes, mime_type=mime))
    return parts

def extract_events(media_parts):
    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = """
    Extract all scheduled events, Masses, devotions, meetings, liturgical days, saints of the day, feast days, Ember days, fast/abstinence days, and announcements with dates from this church bulletin.
    Return ONLY a raw JSON array of objects using this exact structure:
    [
      {
        "title": "Event Name",
        "all_day": false,
        "start": "YYYY-MM-DDTHH:MM:SS-05:00",
        "end": "YYYY-MM-DDTHH:MM:SS-05:00",
        "location": "St. Pius V Chapel, 8 Pond Place, Oyster Bay Cove, NY 11771",
        "description": "Brief details from the bulletin"
      }
    ]
    Rules:
    - Set "all_day": true for Ember days, days of fast or abstinence, liturgical days, feast days, holy days (e.g., Christmas), saints of the day, and any announcement without a specific time.
    - When "all_day" is true, set "start" and "end" to "YYYY-MM-DD" (same date for single-day observances).
    - When "all_day" is false (timed events such as Masses, confessions, devotions, meetings), use America/New_York offset (-05:00 for EST, -04:00 for EDT).
    - Ensure the end time is always strictly after the start time for timed events.
    - If a timed event has no end time listed, set the end time to 1 hour after the start time.
    """
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=media_parts + [prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json"
        )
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
        is_all_day = item.get("all_day", False) or ("T" not in item["start"])
        
        if is_all_day:
            event.begin = item["start"][:10]
            event.make_all_day()
        else:
            event.begin = item["start"]
            try:
                event.end = item["end"]
                if event.end <= event.begin:
                    event.end = event.begin + timedelta(hours=1)
            except Exception:
                event.end = event.begin + timedelta(hours=1)
                
        event.location = item.get("location", "8 Pond Place, Oyster Bay Cove, NY 11771")
        event.description = item.get("description", "")
        
        # Include full start timestamp and location so same-day Masses never share a UID
        uid_seed = f"{item['title']}-{event.location}-{item['start']}"
        event.uid = hashlib.md5(uid_seed.encode()).hexdigest() + "@stpiusvchapel.org"
        cal.events.add(event)
        
    with open(output_path, "w", encoding="utf-8") as f:
        f.writelines(cal.serialize_iter())

if __name__ == "__main__":
    media = get_bulletin_media(BULLETIN_PAGE_URL)
    events = extract_events(media)
    build_ics(events, OUTPUT_ICS_FILE)
