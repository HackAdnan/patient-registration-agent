"""Talk to Ava by text, without Vapi or any call credit.

    python -m scripts.chat               # type your side of the conversation
    python -m scripts.chat < lines.txt   # play one line per turn

Uses the real prompt, tools and Gemini model, and runs the real webhook
in-process. Records go to the database in DATABASE_URL (local SQLite by default).
"""

import json
import os
import re
import sys
import time
import uuid
from datetime import datetime

import requests
from dotenv import load_dotenv

from app import create_app
from app.database import create_tables
from voice_agent.assistant import DEFAULT_LLM_MODEL, FIRST_MESSAGE, build_assistant

API = "https://generativelanguage.googleapis.com/v1beta/models"
# The free tier allows 15 requests a minute.
SECONDS_BETWEEN_REQUESTS = 4.5
MAX_ATTEMPTS = 6
SECRET = "local-chat"


class Conversation:
    def __init__(self, api_key: str, model: str, caller_number: str):
        self.app = create_app({"VAPI_WEBHOOK_SECRET": SECRET, "LOG_LEVEL": "ERROR"})
        create_tables(self.app)
        self.webhook = self.app.test_client()
        self.call_id = f"chat-{uuid.uuid4()}"
        self.caller_number = caller_number
        self.url = f"{API}/{model}:generateContent"
        self.headers = {"x-goog-api-key": api_key}
        self.last_request = 0.0
        self.ended = False

        config = build_assistant(server_url="", secret=SECRET, llm_model=model,
                                 transcriber_language="multi")["model"]
        self.request = {
            "systemInstruction": {
                "parts": [{"text": fill_placeholders(config["messages"][0]["content"], caller_number)}]
            },
            "tools": [{"functionDeclarations": [declare(tool) for tool in config["tools"]]}],
            "generationConfig": {"temperature": config["temperature"]},
        }
        self.contents = [
            {"role": "user", "parts": [{"text": "(The call connects.)"}]},
            {"role": "model", "parts": [{"text": FIRST_MESSAGE}]},
        ]

    def say(self, text: str) -> None:
        """Send one caller turn and print everything up to Ava's reply."""
        self.contents.append({"role": "user", "parts": [{"text": text}]})
        while not self.ended:
            parts = self._generate()
            calls = [part["functionCall"] for part in parts if "functionCall" in part]
            reply = "".join(part.get("text", "") for part in parts if not part.get("thought"))
            if reply.strip():
                print(f"Ava: {reply.strip()}")
            if not calls:
                return
            self.contents.append({"role": "user", "parts": self._run_tools(calls)})

    def _generate(self) -> list[dict]:
        for _ in range(MAX_ATTEMPTS):
            time.sleep(max(0.0, self.last_request + SECONDS_BETWEEN_REQUESTS - time.time()))
            self.last_request = time.time()
            response = requests.post(self.url, headers=self.headers, timeout=60,
                                     json={**self.request, "contents": self.contents})
            if response.status_code not in (429, 503):  # rate limited, or model overloaded
                break
        if not response.ok:
            sys.exit(f"Gemini returned {response.status_code}: {response.text}")
        content = response.json()["candidates"][0]["content"]
        # Kept exactly as received: Gemini 3 expects its thought signatures back.
        self.contents.append(content)
        return content.get("parts", [])

    def _run_tools(self, calls: list[dict]) -> list[dict]:
        for call in calls:
            print(f"     [{call['name']} {json.dumps(call.get('args', {}))}]")
        self.ended = any(call["name"] == "endCall" for call in calls)
        response = self.webhook.post(
            "/vapi/webhook",
            headers={"X-Vapi-Secret": SECRET},
            json={"message": {
                "type": "tool-calls",
                "call": {"id": self.call_id},
                "customer": {"number": self.caller_number},
                "toolCallList": [
                    {"id": str(index),
                     "function": {"name": call["name"], "arguments": call.get("args", {})}}
                    for index, call in enumerate(calls) if call["name"] != "endCall"
                ],
            }},
        )
        results = {item["toolCallId"]: item["result"] for item in response.get_json()["results"]}
        return [
            {"functionResponse": {
                "name": call["name"],
                "response": {"result": results.get(str(index), "Success.")},
                **({"id": call["id"]} if "id" in call else {}),
            }}
            for index, call in enumerate(calls)
        ]


def declare(tool: dict) -> dict:
    if tool["type"] == "endCall":
        return {"name": "endCall", "description": "End the phone call."}
    function = dict(tool["function"])
    if not function["parameters"]["properties"]:
        del function["parameters"]  # Gemini rejects an object with no properties
    return function


def fill_placeholders(prompt: str, caller_number: str) -> str:
    """Stand in for the values Vapi fills in when a call starts."""
    today = f"{datetime.now():%A, %B %d, %Y}"
    prompt = re.sub(r'\{\{"now".*?\}\}', today, prompt)
    return re.sub(r'\{\{customer\.number \| default: "(.*?)"\}\}',
                  lambda match: caller_number or match.group(1), prompt)


def main() -> None:
    load_dotenv()
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        sys.exit("GEMINI_API_KEY is not set. Add it to .env (see .env.example).")
    conversation = Conversation(
        api_key,
        os.environ.get("LLM_MODEL", "").strip() or DEFAULT_LLM_MODEL,
        os.environ.get("CALLER_NUMBER", "").strip(),
    )
    print(f"Ava: {FIRST_MESSAGE}")
    scripted = not sys.stdin.isatty()
    for line in sys.stdin:
        if not line.strip():
            continue
        if scripted:
            print(f"You: {line.strip()}")
        conversation.say(line.strip())
        if conversation.ended:
            print("(Ava ended the call.)")
            return


if __name__ == "__main__":
    main()
