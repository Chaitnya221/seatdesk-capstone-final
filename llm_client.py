import os
from pydantic import ValidationError
from mock_llm import mock_parse_trip_request
from schemas import TripQuery
from google import genai
from google.genai import types

def extract_trip_query(text: str) -> TripQuery:
    mode = os.getenv("LLM_MODE", "mock").lower()
    if mode == "mock":
        raw = mock_parse_trip_request(text)
    else:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not set")
        
        

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=text,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=TripQuery,
                system_instruction=(
                    "Extract origin, destination, max_fare_inr, and bus_type "
                    "('AC Sleeper', 'AC Seater', or 'Non-AC Seater') from the trip request."
                ),
            ),
        )
        raw = resp.text or ""

    if not raw or not raw.strip():
        raise ValueError("Empty model response")

    try:
        return TripQuery.model_validate_json(raw)
    except ValidationError as exc:
        raise ValueError(f"Invalid model JSON: {exc}") from exc