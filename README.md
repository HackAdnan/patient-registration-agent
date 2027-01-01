# Voice AI Patient Registration

Call a U.S. phone number, talk to Ava, and get registered as a patient. She collects your details in conversation, reads them back, and saves them once you confirm. Records are available through a REST API and a small staff dashboard.

| | |
|---|---|
| **Phone number** | **+1 (720) 743-3166** |
| **API base URL** | https://patient-registration-agent-kohl.vercel.app |
| **Dashboard** | https://patient-registration-agent-kohl.vercel.app/dashboard |
| **Credentials** | None needed for the API or the dashboard |

This is a technical assessment, not a healthcare product. Please use made-up patient details.

## Try it

1. Call the number and register. Interrupt, correct a spelling, give a future birth date, or ask to start over.
2. Open the dashboard, or run `curl "https://patient-registration-agent-kohl.vercel.app/patients?last_name=Davis"`.
3. Call again and give the same phone number. Ava recognizes the record and offers to update it.
4. Hang up halfway through a registration, then call back from the same phone and give the same name. Ava offers to pick up where you left off.

## Architecture

```mermaid
flowchart LR
    Caller((Caller)) <--> Vapi["Vapi<br/>phone number, speech-to-text,<br/>text-to-speech, turn-taking"]
    Vapi <--> LLM["Gemini Flash-Lite<br/>conversation"]
    Vapi -- "tool calls and<br/>call reports" --> Webhook["/vapi/webhook"]
    subgraph Flask service
        Webhook --> Services["Service layer<br/>and validation"]
        API["/patients REST API"] --> Services
        Dashboard["/dashboard"] --> Services
    end
    Services <--> DB[(Postgres)]
```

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
| `app/services/patients.py` | Patient create, read, update, soft delete and search |
| `app/validation.py` | Field rules, shared by the API and the voice agent |
| `app/models.py` | Tables and database constraints |
| `app/api/` | REST endpoints, response envelope and error handlers |
| `app/dashboard/` | Read-only web UI |
| `scripts/` | Database setup, and pushing the assistant to Vapi |

### Tech stack

| Layer | Choice | Why |
|---|---|---|
| Telephony and voice | Vapi | Includes a free U.S. number, and handles speech and interruptions, so the work goes into the conversation and the backend |
| LLM | Gemini Flash-Lite | Free tier, low latency and tool calling. Groq's free tier was the alternative, but its per-minute token limit is tight for a live call that resends the conversation every turn |
| Backend | Flask, SQLAlchemy | Small and explicit. The app factory makes it easy to test |
| Database | Neon Postgres | Real types and constraints, and a free plan that doesn't expire. Free hosts don't keep files between restarts, which rules out SQLite in production |
| Hosting | Vercel | Free, and deploys from GitHub. Render was the first choice, but it asked for a payment card, and its free plan takes about a minute to wake after 15 idle minutes, which is too long for a caller |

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
curl -X POST "https://patient-registration-agent-kohl.vercel.app/patients" -H "Content-Type: application/json" -d '{
  "first_name": "Maria", "last_name": "Davis", "date_of_birth": "03/05/1985",
  "sex": "Female", "phone_number": "(415) 555-0123", "address_line_1": "12 Oak Street",
  "city": "Austin", "state": "TX", "zip_code": "78701"
}'
```

```json
{"data": null, "error": {"code": "validation_error", "message": "One or more fields are invalid.", "fields": {"date_of_birth": "cannot be in the future"}}}
```

Values are normalized before they are stored: phone numbers to 10 digits, states to two letters, emails to lowercase. Dates are accepted as `MM/DD/YYYY` or `YYYY-MM-DD`, and always returned as `MM/DD/YYYY`.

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
| `LOG_LEVEL` | Server | Optional, defaults to `INFO` |
| `VAPI_API_KEY` | Setup script | Vapi private key |
| `PUBLIC_BASE_URL` | Setup script | Deployed URL that Vapi should call |
| `GEMINI_API_KEY` | Text chat script | Only for testing by text. Phone calls use the key saved in Vapi |
| `LLM_MODEL` | Setup and text chat scripts | Optional, defaults to `gemini-3.1-flash-lite` |
| `TRANSCRIBER_LANGUAGE` | Setup script | Optional, defaults to `multi`. Use `en` for English only |
| `PHONE_AREA_CODE` | Setup script | Optional preferred area code for the free number |

## Deploy it

1. **Neon:** create a project in AWS US West 2 (Oregon) and copy the connection string, with connection pooling on.
2. **Vercel:** import this repository and add `DATABASE_URL` and `VAPI_WEBHOOK_SECRET` as environment variables before the first deploy. `vercel.json` sets the region to match the database, and creates the tables and two demo patients during the build.
3. **Google AI Studio:** create an API key. In the Vapi dashboard, add it under Integrations > Google Gemini.
4. **Vapi:** put `VAPI_API_KEY`, `PUBLIC_BASE_URL` and the same `VAPI_WEBHOOK_SECRET` in your local `.env`, then run `python -m scripts.setup_vapi`. It creates the assistant, attaches a free number and prints it. Run it again after any change to the prompt or tools.

## Logs

Everything goes to stdout. `patient_saved` has the final payload, `call_ended` has the full transcript, `call_outcome` has whatever was collected, and `tool_failed` has the error and its arguments. On Vercel, see the project's Logs tab. Free-plan logs are kept only briefly, so transcripts and collected details are also stored in the database and shown in the dashboard.

## Trade-offs and limitations

- **The API and dashboard are public**, so reviewers can use them without credentials. Real patient data would need authentication, access logging and redacted logs.
- **Caller identity is light.** An existing patient's name is spoken to anyone who gives their phone number, as the brief asks. Changing the record also requires the matching date of birth, but attempts aren't limited.
- **Names can't contain spaces**, following the data model. Ava stores "De La Cruz" as "De-La-Cruz" and tells the caller.
- **Phone checks are deliberately loose:** ten digits with an area code that doesn't start with 0 or 1. Stricter numbering rules would reject the fictional 555 numbers people use in tests.
- **Duplicate detection is for calls only.** `POST /patients` always creates a record, because relatives can share a phone number.
- **Free tiers have limits.** Vapi's $5 starter credit covers a limited number of calls, and Gemini 3.1 Flash-Lite's free quota is 15 requests a minute and 500 a day.
- **There is one LLM provider and no fallback.** Google's free tier sometimes answers that the model is overloaded, and a call can end if that happens partway through. What the caller gave so far is kept, so they can call back and resume.
- **The first request after a quiet period is slower,** because the function and the database both have to wake. Vapi notifies the server as soon as a call connects, so this usually happens during the greeting.
- **No migrations.** Tables are created during the build if they don't exist, so changing a column needs a manual step.
- **`GET /patients` isn't paginated.**
- **Free Vapi numbers may reject calls from outside the U.S.** From elsewhere, use "Talk" in the Vapi dashboard.

## Next steps

Authentication and roles, Alembic migrations, pagination, automated conversation tests that run scripted callers against the prompt, a fallback LLM, and appointment scheduling.
