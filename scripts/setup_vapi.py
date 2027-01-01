"""Create or update the Vapi assistant and attach it to a free U.S. phone number.

    python -m scripts.setup_vapi            # create or update
    python -m scripts.setup_vapi --dry-run  # print the assistant config only

Safe to run repeatedly. Run it again after changing the prompt or the tools.
"""

import argparse
import json
import os
import sys

import requests
from dotenv import load_dotenv

from voice_agent.assistant import ASSISTANT_NAME, DEFAULT_LLM_MODEL, build_assistant

API = "https://api.vapi.ai"
PHONE_NAME = "Patient Registration Line"
# Tried in order, because free numbers run out in some area codes.
FALLBACK_AREA_CODES = ("415", "212", "312", "512", "305", "206", "720", "480", "615", "919")


class VapiError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"Vapi returned {status}: {body}")
        self.body = body


class Vapi:
    def __init__(self, api_key: str):
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {api_key}"

    def call(self, method: str, path: str, body: dict | None = None):
        response = self.session.request(method, API + path, json=body, timeout=30)
        if not response.ok:
            raise VapiError(response.status_code, response.text)
        return response.json()


def upsert_assistant(vapi: Vapi, config: dict) -> str:
    existing = next((a for a in vapi.call("GET", "/assistant") if a.get("name") == ASSISTANT_NAME), None)
    if existing:
        vapi.call("PATCH", f"/assistant/{existing['id']}", config)
        print(f"Updated assistant {existing['id']}")
        return existing["id"]
    created = vapi.call("POST", "/assistant", config)
    print(f"Created assistant {created['id']}")
    return created["id"]


def attach_phone_number(vapi: Vapi, assistant_id: str, area_code: str) -> dict:
    """Reuse this project's number if it exists. Other numbers on the account are left alone."""
    for number in vapi.call("GET", "/phone-number"):
        if number.get("name") == PHONE_NAME:
            return vapi.call("PATCH", f"/phone-number/{number['id']}",
                             {"provider": number["provider"], "assistantId": assistant_id})

    for code in dict.fromkeys([area_code, *FALLBACK_AREA_CODES]):
        if not code:
            continue
        try:
            return vapi.call("POST", "/phone-number", {
                "provider": "vapi",
                "name": PHONE_NAME,
                "numberDesiredAreaCode": code,
                "assistantId": assistant_id,
            })
        except VapiError as exc:
            if "AVAILAB" not in exc.body.upper():  # "unavailable" or "not available"
                raise
            print(f"No free numbers in area code {code}, trying another.")
    sys.exit("No free number was available. Create one in the Vapi dashboard, name it "
             f"'{PHONE_NAME}', and run this again.")


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"{name} is not set. Add it to .env (see .env.example).")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print the config and exit")
    arguments = parser.parse_args()

    load_dotenv()
    config = build_assistant(
        server_url="https://example.com" if arguments.dry_run
        else require_env("PUBLIC_BASE_URL").rstrip("/"),
        secret="<secret>" if arguments.dry_run else require_env("VAPI_WEBHOOK_SECRET"),
        llm_model=os.environ.get("LLM_MODEL", "").strip() or DEFAULT_LLM_MODEL,
        transcriber_language=os.environ.get("TRANSCRIBER_LANGUAGE", "").strip() or "multi",
    )
    if arguments.dry_run:
        print(json.dumps(config, indent=2))
        return

    vapi = Vapi(require_env("VAPI_API_KEY"))
    try:
        assistant_id = upsert_assistant(vapi, config)
        phone = attach_phone_number(vapi, assistant_id, os.environ.get("PHONE_AREA_CODE", "").strip())
    except VapiError as exc:
        sys.exit(str(exc))
    number = phone.get("number") or "(still activating: run this again in a minute)"
    print(f"Phone number: {number}  status: {phone.get('status')}")


if __name__ == "__main__":
    main()
