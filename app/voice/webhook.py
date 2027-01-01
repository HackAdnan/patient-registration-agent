"""Vapi server webhook: authentication and translation to and from Vapi's format.

What the tools actually do is in tools.py.
"""

import hmac
import json
import logging

from flask import Blueprint, abort, current_app, jsonify, request

from ..database import session_scope
from ..services import calls
from .tools import HANDLERS, SAVE_FAILED, SAVED_TOO_SOON

bp = Blueprint("voice", __name__, url_prefix="/vapi")
logger = logging.getLogger(__name__)

TOOL_FAILED = {
    "ok": False,
    "next": (
        "A technical problem on our side stopped that from being recorded. Apologize briefly and "
        "try the same tool once more. If it fails again, tell the caller nothing has been saved, "
        "ask them to call back a little later, and end the call."
    ),
}


@bp.before_request
def require_secret():
    """Fails closed: with no secret configured, every request is rejected."""
    expected = current_app.config["VAPI_WEBHOOK_SECRET"]
    provided = request.headers.get("X-Vapi-Secret", "")
    if not expected or not hmac.compare_digest(provided.encode(), expected.encode()):
        abort(401, description="Invalid or missing X-Vapi-Secret header.")


@bp.post("/webhook")
def webhook():
    body = request.get_json(silent=True)
    message = body.get("message") if isinstance(body, dict) else None
    if not isinstance(message, dict):
        abort(400, description="Expected a Vapi server message.")

    call_id = (message.get("call") or {}).get("id")
    if not call_id:
        abort(400, description="Message has no call id.")
    caller_number = _caller_number(message)

    message_type = message.get("type")
    if message_type == "tool-calls":
        return jsonify({"results": _run_tools(call_id, caller_number, message)})
    if message_type == "status-update":
        _handle_status_update(call_id, caller_number, message)
    elif message_type == "end-of-call-report":
        _handle_end_of_call(call_id, caller_number, message)
    return jsonify({})


def _run_tools(call_id: str, caller_number: str | None, message: dict) -> list[dict]:
    tool_calls = message.get("toolCallList") or []
    names = [(tool_call.get("function") or {}).get("name") for tool_call in tool_calls]
    results = []
    for name, tool_call in zip(names, tool_calls):
        if name == "save_patient" and "review_details" in names:
            # Requested together, so the caller can't have heard the read-back yet.
            results.append(_format_result(tool_call, name, SAVED_TOO_SOON))
        else:
            results.append(_run_tool(call_id, caller_number, tool_call))
    return results


def _run_tool(call_id: str, caller_number: str | None, tool_call: dict) -> dict:
    """Run one tool in its own transaction.

    Vapi ignores non-200 responses, which would leave the caller in silence, so
    every failure becomes a result the agent can talk about.
    """
    function = tool_call.get("function") or {}
    name = function.get("name")
    try:
        handler = HANDLERS[name]
        arguments = _parse_arguments(function.get("arguments"))
        with session_scope() as session:
            call = calls.get_or_create_call(session, call_id, caller_number)
            result = handler(session, call, arguments)
            draft = call.draft
        logger.info("tool call=%s name=%s ok=%s", call_id, name, result["ok"])
        if name == "save_patient" and result["ok"]:
            logger.info("patient_saved call=%s payload=%s", call_id, json.dumps(draft))
    except Exception:
        logger.exception("tool_failed call=%s name=%s arguments=%s",
                         call_id, name, function.get("arguments"))
        result = SAVE_FAILED if name == "save_patient" else TOOL_FAILED
    return _format_result(tool_call, name, result)


def _format_result(tool_call: dict, name: str | None, result: dict) -> dict:
    # Vapi requires the result to be a single-line string.
    return {"name": name, "toolCallId": tool_call.get("id"), "result": json.dumps(result)}


def _handle_status_update(call_id: str, caller_number: str | None, message: dict) -> None:
    """Create the call row as soon as the call connects, so even a hang-up is on record."""
    if message.get("status") != "in-progress":
        return
    logger.info("call_started call=%s", call_id)
    with session_scope() as session:
        calls.get_or_create_call(session, call_id, caller_number)


def _handle_end_of_call(call_id: str, caller_number: str | None, message: dict) -> None:
    artifact = message.get("artifact") or {}
    transcript = artifact.get("transcript")
    # Log before touching the database, so the conversation survives a database outage.
    logger.info("call_ended call=%s reason=%s transcript=%s",
                call_id, message.get("endedReason"), json.dumps(transcript))
    with session_scope() as session:
        call = calls.finish_call(
            session,
            call_id,
            caller_number=caller_number,
            ended_reason=message.get("endedReason"),
            transcript=transcript,
            recording_url=_recording_url(artifact),
        )
        logger.info("call_outcome call=%s status=%s collected=%s",
                    call_id, call.status, json.dumps(call.draft))


def _parse_arguments(arguments) -> dict:
    """Vapi's guide shows an object and its API schema says a JSON string; accept both."""
    if isinstance(arguments, str):
        arguments = json.loads(arguments or "{}")
    return arguments if isinstance(arguments, dict) else {}


def _caller_number(message: dict) -> str | None:
    for source in (message, message.get("call") or {}):
        number = (source.get("customer") or {}).get("number")
        if number:
            return number
    return None


def _recording_url(artifact: dict) -> str | None:
    mono = (artifact.get("recording") or {}).get("mono") or {}
    url = mono.get("combinedUrl") or artifact.get("recordingUrl")
    return url if isinstance(url, str) and url.startswith("https://") else None
