"""The assistant definition has to stay in step with the server."""

from app.validation import FIELDS
from app.voice.tools import HANDLERS
from voice_agent.assistant import build_assistant, load_system_prompt


def function_tools():
    assistant = build_assistant(server_url="https://example.com", secret="s",
                                llm_model="m", transcriber_language="multi")
    return {tool["function"]["name"]: tool["function"]
            for tool in assistant["model"]["tools"] if tool["type"] == "function"}


def test_every_tool_has_a_handler_and_every_handler_a_tool():
    assert function_tools().keys() == HANDLERS.keys()


def test_record_details_offers_every_patient_field():
    properties = function_tools()["record_details"]["parameters"]["properties"]
    assert properties.keys() == FIELDS.keys() | {"clear_fields"}


def test_prompt_mentions_every_tool_and_hides_engineering_comments():
    prompt = load_system_prompt()
    assert "<!--" not in prompt and prompt.startswith("# Who you are")
    assert all(name in prompt for name in HANDLERS.keys() - {"resume_previous_call"})
