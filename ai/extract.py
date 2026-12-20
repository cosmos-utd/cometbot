import json
import re
from datetime import date
from functools import lru_cache

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from settings import config

VALID_TYPES = {"assignment", "quiz", "test", "exam", "final", "other"}

PROMPT = """You are a syllabus deadline parser. Today's date is {today}. From the syllabus text below, extract every assignment, quiz, test, exam, and final that has a concrete due date. If a date has no year, use the year that places it in the term the syllabus describes (or the current/upcoming term relative to today). Return ONLY a JSON array with no other text. Each element must be exactly: {{"title": "...", "type": "assignment|quiz|test|exam|final|other", "date": "YYYY-MM-DD"}}. If a due date is missing or unclear, skip it. If nothing is found, return [].

SYLLABUS:
{syllabus}"""


class ExtractionError(Exception):
    pass


@lru_cache(maxsize=1)
def _client():
    return boto3.client("bedrock-runtime", region_name=config.REGION)


def call_model(syllabus: str, today: date) -> list[dict]:
    try:
        response = _client().converse(
            modelId=config.MODEL_ID,
            messages=[{"role": "user", "content": [{"text": PROMPT.format(today=today.isoformat(), syllabus=syllabus)}]}],
            inferenceConfig={"maxTokens": 3000, "temperature": 0.0},
        )
    except ClientError as exc:
        error = exc.response.get("Error", {})
        detail = f"Bedrock returned {error.get('Code', 'error')}"
        if error.get("Message"):
            detail += f": {error['Message']}"
        raise ExtractionError(detail) from exc
    except (BotoCoreError, ValueError) as exc:
        raise ExtractionError("could not reach Bedrock") from exc

    if response.get("stopReason") == "max_tokens":
        raise ExtractionError("the syllabus has too many deadlines to extract in one pass")

    blocks = response.get("output", {}).get("message", {}).get("content", [])
    return parse_output("".join(block.get("text", "") for block in blocks))


def parse_output(text: str) -> list[dict]:
    clean = re.sub(r"\s*```$", "", re.sub(r"^```(?:json)?\s*", "", text.strip()))
    try:
        data = json.loads(clean)
    except json.JSONDecodeError:
        match = re.search(r"\[.*\]", clean, re.DOTALL)
        if not match:
            raise ExtractionError("the model's reply wasn't a JSON list of deadlines")
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise ExtractionError("the model's reply wasn't a JSON list of deadlines") from exc
    if not isinstance(data, list):
        raise ExtractionError("the model's reply wasn't a JSON list of deadlines")
    return [
        {"title": str(entry.get("title") or ""), "type": str(entry.get("type") or ""),
         "date": str(entry.get("date") or "").strip()}
        for entry in data if isinstance(entry, dict)
    ]


def normalize(deadlines: list[dict]) -> list[dict]:
    items = []
    seen = set()
    for d in deadlines:
        title = d["title"].strip()
        raw_date = d["date"]
        if not title or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
            continue
        try:
            date.fromisoformat(raw_date)
        except ValueError:
            continue
        key = (title.lower(), raw_date)
        if key in seen:
            continue
        seen.add(key)
        kind = d["type"].strip().lower()
        items.append({"title": title, "type": kind if kind in VALID_TYPES else "other", "date": raw_date})
    return items


def extract_deadlines(syllabus: str, today: date) -> list[dict]:
    return normalize(call_model(syllabus, today))
