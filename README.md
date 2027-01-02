# Voice AI Patient Registration

Call a U.S. phone number, talk to Ava, and get registered as a patient. She collects your details in conversation, reads them back, and saves them once you confirm. Records are available through a REST API and a small staff dashboard.

| | |
|---|---|
| **Phone number** | **+1 (720) 743-3166** |
| **API base URL** | https://patient-registration-agent-adnan.vercel.app |
| **Dashboard** | https://patient-registration-agent-adnan.vercel.app/dashboard |
| **Credentials** | None needed for the API or the dashboard |

This is a technical assessment, not a healthcare product. Please use made-up patient details.

## Try it

1. Call the number and register. Outside the U.S., or on a poor line, use **Talk to Ava in your browser** on the dashboard instead: it is the same agent without the phone network. Interrupt, correct a spelling, give a future birth date, or ask to start over.
2. Open the dashboard, or run `curl "https://patient-registration-agent-adnan.vercel.app/patients?last_name=Davis"`.
3. Call again and give the same phone number. Ava recognizes the record and offers to update it.
4. Say yes when Ava offers a first appointment, and ask for something like "next Wednesday afternoon". Returning patients can move theirs with just their date of birth.
5. Open the call on the dashboard to see its quality review.
6. Hang up halfway through a registration, then call back from the same phone and give the same name. Ava offers to pick up where you left off.

## Architecture

![System architecture: a caller reaches Vapi, which uses Gemini for the conversation and calls a Flask service that validates and stores everything in Postgres](docs/architecture.png)

**The LLM holds the conversation and the server holds the facts.** As soon as the caller gives a detail, the model passes it to `record_details`, which validates it with the same code the REST API uses and stores it against the call. This has four useful effects:

- An invalid value comes back with the reason, so Ava re-asks for that field only.
- The read-back and the final save use stored values, not what the model remembers.
- If the call drops, nothing collected so far is lost.
- The rules that matter are enforced in code. `save_patient` is refused until every required field is present and a read-back has been requested.

| Path | Responsibility |
|---|---|
| `voice_agent/system_prompt.md` | The system prompt, with comments explaining its choices |
| `voice_agent/assistant.py` | LLM, voice, transcriber, turn-taking and tool definitions |
| `app/voice/webhook.py` | Vapi's message format and authentication |
| `app/voice/tools.py` | What each tool does, and what to tell the model next |
| `app/voice/speech.py` | Formatting stored values to be read aloud |
| `app/services/calls.py` | The state of a registration in progress |
| `app/services/appointments.py` | Open times, booking and moving a first appointment |
| `app/services/review.py` | The quality review of a finished call |
| `app/services/patients.py` | Patient create, read, update, soft delete and search |
| `app/validation.py` | Field rules, shared by the API and the voice agent |
| `app/models.py` | Tables and database constraints |
| `app/encryption.py` | Column types that encrypt sensitive values |
| `app/api/` | REST endpoints, response envelope and error handlers |
| `app/dashboard/` | Read-only web UI. Pages refresh themselves during calls |
| `scripts/` | Database setup, pushing the assistant to Vapi, and testing by text |

### One registration, step by step

```mermaid
sequenceDiagram
    participant C as Caller
    participant V as Vapi and Gemini
    participant F as Flask webhook
    participant D as Postgres
    V->>F: call started
    F->>D: create the call row
    V->>C: Hi, this is Ava. Your first and last name?
    C->>V: Emily Davis. Born April 10th, 2050.
    V->>F: record_details(name, date_of_birth)
    F->>D: store the name in the draft
    F-->>V: date is in the future, ask for it again
    V->>C: I heard 2050, which hasn't happened yet...
    Note over C,D: Repeats until nothing is missing. The phone number is checked for an existing patient.
    V->>F: review_details
    F-->>V: read-back built from the stored draft
    V->>C: Reads everything back. Is that correct?
    C->>V: Yes
    V->>F: save_patient(caller_confirmed)
    F->>D: insert or update the patient
    F-->>V: saved, or a clear failure to explain
    V->>C: You're all set, Emily.
    V->>F: end-of-call report with the transcript
    F->>D: store the transcript, encrypted
```

### Key decisions

| Decision | Why | What it costs |
|---|---|---|
| One agent with nine tools, not several agents | Registration is a single task. Handing over between agents adds delay and ways to lose context | One longer prompt to maintain |
| The draft is stored on the server, not in the LLM's memory | Accurate read-backs, resumable calls, and rules the model can't skip | An extra round trip, about a second, whenever details are recorded |
| Every tool result says what to do next | A small, free model follows an instruction in the latest result more reliably than a branch in a long prompt | Some conversation logic lives in `tools.py` as well as the prompt |
| The voice agent calls the service layer directly, not its own REST API over HTTP | Same rules and code path, without a second network hop during a call | The two entry points are tested separately |
| Tool failures return HTTP 200 with an error the agent can explain | Vapi ignores other status codes, which would leave the caller in silence | Failures have to be found in the logs, not by status code |

### Tech stack

| Layer | Choice | Why |
|---|---|---|
| Telephony and voice | Vapi | Includes a free U.S. number, and handles speech and interruptions, so the work goes into the conversation and the backend |
| LLM | Gemini Flash-Lite | Free tier, low latency and tool calling. Groq's free tier was the alternative, but its per-minute token limit is tight for a live call that resends the conversation every turn |
| Backend | Flask, SQLAlchemy | Small and explicit. The app factory makes it easy to test |
| Database | Neon Postgres | Real types and constraints, and a free plan that doesn't expire. Free hosts don't keep files between restarts, which rules out SQLite in production |
| Hosting | Vercel | Free, and deploys from GitHub. Render was the first choice, but it asked for a payment card, and its free plan takes about a minute to wake after 15 idle minutes, which is too long for a caller |

### Dashboard

Server-rendered pages with a small amount of plain JavaScript and no build step. Open a call while it's in progress to watch the details appear as the caller gives them. Finished calls get a **quality review**: why the patient called, how long it took, and whether Ava collected every required detail, read it back, saved it, told the caller and said goodbye. Each check is a fact read from the stored call, not an AI's opinion, so the same call always gets the same result. The globe marks the states patients live in. Three third-party files are bundled in `app/dashboard/static/vendor`: the [cobe](https://github.com/shuding/cobe) globe (MIT), Vapi's [web SDK](https://github.com/VapiAI/client-sdk-web) (MIT, loaded only when a browser call starts) and the [Outfit](https://fonts.google.com/specimen/Outfit) typeface (OFL). Animation is switched off for visitors who ask their device for reduced motion.

## REST API

Every response has the shape `{ "data": ..., "error": null }`. On failure `data` is null and `error` contains a `code`, a `message` and, for validation errors, `fields`.

| Method | Path | Notes |
|---|---|---|
| GET | `/patients` | Optional `last_name` (ignores case), `date_of_birth`, `phone_number`. Exact matches, combined with AND |
| GET | `/patients/:id` | |
| POST | `/patients` | Returns 201 and the new record |
| PUT | `/patients/:id` | Partial updates allowed |
| DELETE | `/patients/:id` | Sets `deleted_at`. The record then returns 404 |
| GET | `/health` | Liveness only, does not query the database |

Status codes: **400** malformed JSON, ID or filter · **404** not found or deleted · **422** a field failed validation · **500** unexpected error, with details logged and never returned.

```bash
curl -X POST "https://patient-registration-agent-adnan.vercel.app/patients" -H "Content-Type: application/json" -d '{
  "first_name": "Maria", "last_name": "Davis", "date_of_birth": "03/05/1985",
  "sex": "Female", "phone_number": "(415) 555-0123", "address_line_1": "12 Oak Street",
  "city": "Austin", "state": "TX", "zip_code": "78701"
}'
```

```json
{"data": null, "error": {"code": "validation_error", "message": "One or more fields are invalid.", "fields": {"date_of_birth": "cannot be in the future"}}}
```

Values are normalized before they are stored: phone numbers to 10 digits, states to two letters, emails to lowercase. Dates are accepted as `MM/DD/YYYY` or `YYYY-MM-DD`, and always returned as `MM/DD/YYYY`.

## Privacy and security

| Measure | Detail |
|---|---|
| Encryption in the app | Call transcripts, in-progress call details, street addresses and insurance member IDs are encrypted before they reach the database, using AES with an HMAC-SHA256 integrity check ([Fernet](https://cryptography.io/en/latest/fernet/)). The key lives only in the host's environment |
| Encryption in transit | HTTPS for the API, the dashboard and the webhook, and TLS to the database |
| Webhook | Requires a shared secret, compared in constant time, and rejects everything if none is configured |
| Identity check | A caller must give the matching date of birth before an existing record can be changed. Until then, only their name is mentioned |
| Input and output | Server-side validation, parameterized queries, and escaped output |
| Recordings | Not linked or shown, because the dashboard is public |

Encryption is used rather than a hash such as SHA-256 on its own because staff need to read the data back, and a hash can't be reversed. Names, dates of birth, phone numbers and emails stay unencrypted because the API and the dashboard search on them.

**This is not HIPAA compliant**, and the brief doesn't ask for it. That would also need sign-in and access control, an audit trail, business associate agreements with every vendor, and logs without patient details. The brief asks for the collected data to be logged, so it is.

## When things go wrong

| Situation | What happens |
|---|---|
| Invalid birth date, short phone number, unknown state | The value isn't stored. Ava explains the problem and re-asks for that field. Valid details from the same sentence are kept |
| Caller corrects something | The new value replaces the old one and only that change is confirmed |
| Caller wants to start over | Ava checks, clears everything stored for the call and begins again |
| Call drops | Details and transcript are kept and the call is marked incomplete. The caller can resume a new registration within 24 hours from the same number, after giving the same name. A dropped update starts again with the birth date check, because its draft holds the existing record |
| Database write fails | The transaction rolls back. Ava says nothing was saved and offers to retry |
| Our server is unreachable | Vapi speaks a fallback apology instead of leaving silence |
| Caller goes quiet | After 12 seconds Ava checks they're still there |
| Save is triggered twice | The same record is updated, not duplicated |
| Caller registers a second person | They get their own record, and the first is left alone |
| End-of-call report fails to arrive | Vapi retries it up to three times, and processing it twice is harmless |

## Run it locally

Requires Python 3.13. Without `DATABASE_URL` it uses a local SQLite file.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
python -m scripts.init_db --seed
python wsgi.py                   # http://localhost:5000
pytest
```

The tests cover validation, the API, and the voice flow by sending the webhook the same messages Vapi does. To run them on Postgres as well, as CI does, set `TEST_DATABASE_URL` to a **throwaway** database, because its tables are dropped.

### Test the conversation without phone calls

`python -m scripts.chat` lets you talk to Ava by text. It sends the same prompt and tools to the same Gemini model, and runs the webhook code in-process against your local database. It uses no Vapi credit, so it's the quickest way to check a prompt change. It needs `GEMINI_API_KEY` in `.env`.

### Environment variables

| Variable | Used by | Purpose |
|---|---|---|
| `DATABASE_URL` | Server | Postgres connection string |
| `VAPI_WEBHOOK_SECRET` | Server and setup script | Shared secret sent with every webhook. If it's missing, all webhooks are rejected |
| `VAPI_PUBLIC_KEY` | Server | Optional. A Vapi *public* key, which turns on the browser call button. Restrict it in Vapi to your site and assistant |
| `VAPI_ASSISTANT_ID` | Server | Optional. The assistant that button calls |
| `PHONE_NUMBER` | Server | Optional. The number shown on the dashboard, as ten digits |
| `DATA_ENCRYPTION_KEY` | Server | Encrypts sensitive fields. Without it they are stored as plain text, with a warning in the log. Losing it makes them unreadable |
| `LOG_LEVEL` | Server | Optional, defaults to `INFO` |
| `VAPI_API_KEY` | Setup script | Vapi private key |
| `PUBLIC_BASE_URL` | Setup script | Deployed URL that Vapi should call |
| `GEMINI_API_KEY` | Text chat script | Only for testing by text. Phone calls use the key saved in Vapi |
| `LLM_MODEL` | Setup and text chat scripts | Optional, defaults to `gemini-3.1-flash-lite` |
| `TRANSCRIBER_LANGUAGE` | Setup script | Optional, defaults to `multi`. Use `en` for English only |
| `PHONE_AREA_CODE` | Setup script | Optional preferred area code for the free number |

## Deploy it

1. **Neon:** create a project in AWS US West 2 (Oregon) and copy the connection string, with connection pooling on.
2. **Vercel:** import this repository and add `DATABASE_URL`, `VAPI_WEBHOOK_SECRET` and `DATA_ENCRYPTION_KEY` as environment variables before the first deploy. `vercel.json` sets the region to match the database, and creates the tables and two demo patients during the build.
3. **Google AI Studio:** create an API key. In the Vapi dashboard, add it under Integrations > Google Gemini.
4. **Vapi:** put `VAPI_API_KEY`, `PUBLIC_BASE_URL` and the same `VAPI_WEBHOOK_SECRET` in your local `.env`, then run `python -m scripts.setup_vapi`. It creates the assistant, attaches a free number and prints it. Run it again after any change to the prompt or tools.

## Logs

Everything goes to stdout. `patient_saved` has the final payload, `call_ended` has the full transcript, `call_outcome` has whatever was collected, and `tool_failed` has the error and its arguments. On Vercel, see the project's Logs tab. Free-plan logs are kept only briefly, so transcripts and collected details are also stored in the database and shown in the dashboard.

## Trade-offs and limitations

- **The API and dashboard are public**, so reviewers can use them without credentials. Real patient data would need much more: see [Privacy and security](#privacy-and-security).
- **Caller identity is light.** An existing patient's name is spoken to anyone who gives their phone number, as the brief asks. Changing the record also requires the matching date of birth, but attempts aren't limited.
- **Names can't contain spaces**, following the data model. Ava stores "De La Cruz" as "De-La-Cruz" and tells the caller.
- **Phone checks are deliberately loose:** ten digits with an area code that doesn't start with 0 or 1. Stricter numbering rules would reject the fictional 555 numbers people use in tests.
- **Duplicate detection is for calls only.** `POST /patients` always creates a record, because relatives can share a phone number.
- **Free tiers have limits.** Vapi's $5 starter credit covers a limited number of calls, and Gemini 3.1 Flash-Lite's free quota is 15 requests a minute and 500 a day.
- **There is one LLM provider and no fallback.** Google's free tier sometimes answers that the model is overloaded, and a call can end if that happens partway through. What the caller gave so far is kept, so they can call back and resume.
- **The first request after a quiet period is slower,** because the function and the database both have to wake. Vapi notifies the server as soon as a call connects, so this usually happens during the greeting.
- **The clinic's calendar is simulated:** five visit times each weekday, up to 60 days ahead. Bookings are real rows, and a unique constraint stops two callers getting the same time.
- **No migrations.** Tables are created during the build if they don't exist, so changing a column needs a manual step.
- **`GET /patients` isn't paginated.**
- **International phone calls can sound bad.** In testing, a call from abroad connected but almost no audio got through, while browser calls were clear. Callers outside the U.S. should use the browser button.

## Next steps

Authentication and roles, Alembic migrations, pagination, automated conversation tests that run scripted callers against the prompt, a fallback LLM, and a real calendar behind the appointments.
