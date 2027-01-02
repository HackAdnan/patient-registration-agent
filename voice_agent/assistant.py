"""The Vapi assistant definition: LLM, voice, transcriber, tools and turn-taking.

Field names follow https://docs.vapi.ai/api-reference/assistants/create.
"""

import re
from pathlib import Path

from app.models import SEX_VALUES
from app.validation import FIELDS

ASSISTANT_NAME = "Patient Registration Agent"
DEFAULT_LLM_MODEL = "gemini-3.1-flash-lite"
PROMPT_PATH = Path(__file__).with_name("system_prompt.md")

FIRST_MESSAGE = (
    "Hi, thanks for calling Riverside Family Clinic. This is Ava. I can get you registered as a "
    "patient, and it only takes a few minutes. Could I start with your first and last name?"
)

GOODBYES = {
    "en": "Thanks for calling, and take care. Goodbye!",
    "es": "Gracias por llamar, y cuídese mucho. ¡Adiós!",
}

FIELD_DESCRIPTIONS = {
    "first_name": "Patient's first name. Letters, hyphens and apostrophes only.",
    "last_name": "Patient's last name. Letters, hyphens and apostrophes only.",
    "date_of_birth": "Date of birth as MM/DD/YYYY with a four-digit year.",
    "sex": "As stated by the caller.",
    "phone_number": "Exactly the digits the caller said. If they said only 7, send 7. "
    "Never add an area code they did not say.",
    "email": "Email address in written form, like jane.doe@gmail.com.",
    "address_line_1": "Street number and street name.",
    "address_line_2": "Apartment, suite or unit, like Apt 4B.",
    "city": "City.",
    "state": "Two-letter U.S. state abbreviation.",
    "zip_code": "5-digit ZIP code, or ZIP+4 like 94107-1234.",
    "insurance_provider": "Name of the insurance company.",
    "insurance_member_id": "Insurance member or subscriber ID, letters and numbers.",
    "preferred_language": "Preferred language, in English, like Spanish.",
    "emergency_contact_name": "Emergency contact's full name.",
    "emergency_contact_phone": "Emergency contact's phone number, digits only.",
}


def load_system_prompt() -> str:
    """The prompt with its engineering comments removed."""
    source = PROMPT_PATH.read_text(encoding="utf-8")
    without_comments = re.sub(r"<!--.*?-->\n*", "", source, flags=re.DOTALL)
    return without_comments.strip()


def build_assistant(
    *, server_url: str, secret: str, llm_model: str, transcriber_language: str
) -> dict:
    server = {
        "url": f"{server_url}/vapi/webhook",
        "timeoutSeconds": 15,
        "headers": {"X-Vapi-Secret": secret},
    }
    return {
        "name": ASSISTANT_NAME,
        "firstMessage": FIRST_MESSAGE,
        "firstMessageMode": "assistant-speaks-first",
        "firstMessageInterruptionsEnabled": True,
        "model": {
            "provider": "google",
            "model": llm_model,
            "temperature": 0.4,
            "messages": [{"role": "system", "content": load_system_prompt()}],
            "tools": _build_tools(server),
        },
        "voice": {"provider": "vapi", "voiceId": "Clara", "version": "2", "language": "auto"},
        "transcriber": {
            "provider": "deepgram",
            "model": "nova-3",
            "language": transcriber_language,
            "smartFormat": True,
        },
        # People pause while reading out numbers and addresses, so wait longer
        # after a digit or an unfinished sentence than after a complete one.
        "startSpeakingPlan": {
            "waitSeconds": 0.4,
            "transcriptionEndpointingPlan": {
                "onPunctuationSeconds": 0.3,
                "onNoPunctuationSeconds": 1.2,
                "onNumberSeconds": 1.0,
            },
        },
        # Two words to interrupt, so "mm-hm" doesn't cut Ava off. Vapi always
        # treats words such as "no", "stop" and "actually" as an interruption.
        "stopSpeakingPlan": {"numWords": 2, "backoffSeconds": 1},
        "hooks": [
            {
                "on": "customer.speech.timeout",
                "name": "check_still_there",
                "options": {
                    "timeoutSeconds": 12,
                    "triggerMaxCount": 2,
                    "triggerResetMode": "onUserSpeech",
                },
                "do": [
                    {
                        "type": "say",
                        "prompt": (
                            "The caller has gone quiet. In one short sentence, in the language "
                            "of the conversation, check they're still there and gently repeat "
                            "what you last asked."
                        ),
                    }
                ],
            }
        ],
        "maxDurationSeconds": 900,
        "backgroundSound": "off",
        "serverMessages": ["tool-calls", "status-update", "end-of-call-report"],
        # Retry end-of-call reports: they carry the transcript and are sent only once.
        "server": {
            **server,
            "backoffPlan": {"type": "exponential", "maxRetries": 3, "baseDelaySeconds": 2},
        },
    }


def _build_tools(server: dict) -> list[dict]:
    field_schemas: dict = {
        name: {"type": "string", "description": FIELD_DESCRIPTIONS[name]} for name in FIELDS
    }
    field_schemas["sex"]["enum"] = list(SEX_VALUES)
    optional_fields = [name for name, field in FIELDS.items() if not field.required]

    def tool(name: str, description: str, properties: dict | None = None,
             required: list[str] | None = None, messages: list[dict] | None = None) -> dict:
        return {
            "type": "function",
            "server": server,
            "function": {
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": properties or {},
                    "required": required or [],
                },
            },
            "messages": messages or [
                # An empty message silences Vapi's default "hold on a sec" filler.
                {"type": "request-start", "content": ""},
                {
                    "type": "request-response-delayed",
                    "timingMilliseconds": 4000,
                    "content": "Just a moment, still working on that.",
                },
                # Spoken only if the server can't be reached at all. Errors inside
                # the server come back as normal results the model can explain.
                {
                    "type": "request-failed",
                    "content": "I'm sorry, I'm having some trouble with our system right now.",
                },
            ],
        }

    return [
        tool(
            "record_details",
            "Validate and store details the caller just gave or corrected. Call it as soon as "
            "they give any, with only the fields they mentioned.",
            {
                **field_schemas,
                "clear_fields": {
                    "type": "array",
                    "items": {"type": "string", "enum": optional_fields},
                    "description": "Optional details the caller wants removed.",
                },
            },
        ),
        tool(
            "begin_update",
            "Open the caller's existing record for changes. Use only after record_details "
            "reported an existing patient, the caller agreed to update it, and the caller has said "
            "their date of birth. Never guess the date: ask for it first.",
            {"date_of_birth": field_schemas["date_of_birth"]},
            ["date_of_birth"],
        ),
        tool(
            "resume_previous_call",
            "Restore details from the caller's earlier call that was cut off, after they agree.",
        ),
        tool(
            "review_details",
            "Get the full record to read back to the caller. Call it when everything is collected.",
        ),
        tool(
            "save_patient",
            "Save the registration. Call it only after the read-back, once the caller has clearly "
            "said everything is correct.",
            {
                "caller_confirmed": {
                    "type": "boolean",
                    "description": "True only if the caller explicitly confirmed the details.",
                }
            },
            ["caller_confirmed"],
        ),
        tool(
            "start_over",
            "Clear the details being collected and begin again, either because the caller asked "
            "to or to register another person. Records already saved are kept.",
        ),
        tool(
            "find_appointment_times",
            "Look up open appointment times for a caller who wants one. Use only after "
            "save_patient or begin_update has succeeded.",
            {
                "earliest_date": {
                    "type": "string",
                    "description": "First day that suits the caller, as MM/DD/YYYY. Work out "
                    "phrases like 'next Tuesday' from today's date. Leave out if no preference.",
                },
                "part_of_day": {"type": "string", "enum": ["morning", "afternoon"]},
            },
        ),
        tool(
            "book_appointment",
            "Book a time the caller has chosen, or move their appointment to it.",
            {
                "slot": {
                    "type": "string",
                    "description": "The slot value exactly as find_appointment_times returned it.",
                }
            },
            ["slot"],
        ),
        # Vapi cuts off a goodbye attached to endCall itself. Saying it in a separate,
        # blocking step means it finishes, and the model's next turn adds a short pause.
        tool(
            "say_goodbye",
            "Say goodbye when the caller has nothing else to ask or wants to stop. "
            "Call endCall straight after it.",
            messages=[
                {
                    "type": "request-start",
                    "blocking": True,
                    "contents": [
                        {"type": "text", "text": text, "language": language}
                        for language, text in GOODBYES.items()
                    ],
                }
            ],
        ),
        {"type": "endCall", "messages": [{"type": "request-start", "content": ""}]},
    ]
