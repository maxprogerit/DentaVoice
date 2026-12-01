"""Builds the Vapi assistant from the agent definition (pure function, no network).

Field names verified against Vapi's OpenAPI spec (https://api.vapi.ai/api-json, 2026-11-26):
CreateAssistantDTO, OpenAIModel, DeepgramTranscriber, ElevenLabsVoice, CallHookCustomerSpeechTimeout,
MonitorPlan, Server. Notes:
- model: provider "openai" + "gpt-6-luna" + reasoningEffort "none" follows Vapi's documented
  OpenAI assistant examples (docs.vapi.ai, 2026-12-01). The OpenAIModel enum itself was not
  re-checked against the OpenAPI spec after the move from Anthropic: if sync rejects the model,
  check https://api.vapi.ai/api-json for the current OpenAIModel.model values.
- One assistant serves every clinic. Clinic-specific text arrives per call through
  assistantOverrides.variableValues (LiquidJS): {{first_message}}, {{clinic_context}}, {{dv_token}}.
- There is no top-level silence timeout in the current API; a customer.speech.timeout hook says
  goodbye and runs endCall.
- Webhook auth: a Bearer credential created in the Vapi dashboard, referenced by credentialId.
"""

from typing import Any

from app.agent.definition import AgentDefinition

SERVER_MESSAGES = [
    "tool-calls",
    "status-update",
    "end-of-call-report",
    'transcript[transcriptType="final"]',
]


def _server(url: str, credential_id: str) -> dict[str, Any]:
    server: dict[str, Any] = {"url": url, "timeoutSeconds": 10}
    if credential_id:
        server["credentialId"] = credential_id
    return server


def build_tools(
    definition: AgentDefinition, server_url: str, credential_id: str
) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": schema["name"],
                "description": schema["description"],
                "parameters": schema["parameters"],
            },
            "server": _server(server_url, credential_id),
            # Speak nothing while fast tools run; the agent talks after the result.
            "messages": [{"type": "request-start", "content": ""}],
        }
        for schema in definition.tool_schemas
    ]


def build_assistant(
    definition: AgentDefinition, *, env: str, api_base_url: str, credential_id: str
) -> dict[str, Any]:
    webhook = f"{api_base_url.rstrip('/')}/vapi/webhook"
    m = definition.models
    return {
        "name": f"dentavoice-{env}",
        "firstMessage": "{{first_message}}",
        "firstMessageMode": "assistant-speaks-first",
        "model": {
            "provider": "openai",
            "model": m.production,
            # Same text the simulator uses; {{ clinic_context }} is filled per call.
            "messages": [{"role": "system", "content": definition.system_prompt}],
            "tools": build_tools(definition, webhook, credential_id),
            "maxTokens": m.max_tokens,
            "reasoningEffort": m.effort,
        },
        "transcriber": definition.voice["transcriber"],
        "voice": definition.voice["voice"],
        "maxDurationSeconds": definition.limits.max_duration_seconds,
        "hooks": [
            {
                "on": "customer.speech.timeout",
                "options": {
                    "timeoutSeconds": definition.limits.silence_timeout_seconds,
                    "triggerMaxCount": 1,
                    "triggerResetMode": "onUserSpeech",
                },
                "do": [
                    {
                        "type": "say",
                        "prompt": "The caller has been silent. Say a one-sentence goodbye in the language of the conversation.",
                    },
                    {"type": "tool", "tool": {"type": "endCall"}},
                ],
            }
        ],
        "serverMessages": SERVER_MESSAGES,
        "server": _server(webhook, credential_id),
        "monitorPlan": {"controlEnabled": True},
        "compliancePlan": {"hipaaEnabled": env == "prod"},
        "metadata": {"agent_version": definition.version, "env": env},
    }
