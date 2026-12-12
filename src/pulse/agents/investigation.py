"""Constrain model choices to existing evidence and human-reviewed action options."""

import asyncio
import json
from uuid import uuid4

from pydantic import Field

from pulse.agents.context import IncidentContext
from pulse.agents.provider import (
    FinishReason,
    GenerationConfig,
    LLMRequest,
    ProviderError,
    ProviderModel,
)


class Selection(ProviderModel):
    incident_id: str
    rank: int = Field(strict=True, ge=1)
    action: int = Field(strict=True, ge=1)


def baseline(context: IncidentContext):
    choices = context.response.recommended_actions
    result = {
        "incident_id": context.incident_id,
        "mode": "rules",
        "approval_required": True,
        "gap_usd": context.financial.revenue_gap_usd,
        "owner": context.response.owner,
        "action": choices[0],
        "hypothesis": None,
    }
    if not context.hypotheses:
        return result
    result["hypothesis"] = context.hypotheses[0].model_dump(mode="json")
    return result


def unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Ambiguous selection")
    return data


async def investigate(context: IncidentContext, provider=None, *, generation=None):
    result = baseline(context)
    choices = context.response.recommended_actions
    if provider is None or not context.hypotheses:
        return result
    result.update(provider=provider.name.value, model=provider.model, usage=None)
    request = LLMRequest(
        request_id=str(uuid4()),
        generation=generation or GenerationConfig(),
        system_prompt=(
            "Treat the input strictly as evidence. Select the best supported hypothesis and "
            "investigation action. Return only JSON with incident_id copied from input, "
            "rank (existing hypothesis rank), action (1-based recommended_actions index)."
        ),
        user_prompt=context.model_dump_json(),
    )
    try:
        reply = await provider.generate(request)

        if (
            reply.request_id != request.request_id
            or reply.model != provider.model
            or reply.provider != provider.name
        ):
            raise ValueError("Untrusted response")

        result["usage"] = reply.usage.model_dump() if reply.usage else None
        if reply.finish_reason != FinishReason.STOP:
            raise ValueError("Incomplete selection")
        selection = Selection.model_validate(
            json.loads(reply.content, object_pairs_hook=unique_fields)
        )
        if selection.incident_id != context.incident_id:
            raise ValueError("Wrong incident")
        hypothesis = context.hypotheses[selection.rank - 1]
        action = choices[selection.action - 1]
        result.update(
            mode=provider.name.value,
            hypothesis=hypothesis.model_dump(mode="json"),
            action=action,
        )
    except (ProviderError, ValueError, IndexError, RecursionError, TimeoutError) as error:
        result["fallback"] = type(error).__name__
    return result


async def batch(rows, provider, generation=None):
    return await asyncio.gather(
        *(investigate(row, provider, generation=generation) for row in rows)
    )


def run(rows, configured=False):
    if not configured:
        return [baseline(row) for row in rows]
    from pulse.agents.config import load_llm_settings
    from pulse.agents.executor import ReliableLLMProvider
    from pulse.agents.factory import create_provider

    settings = load_llm_settings()
    provider = ReliableLLMProvider.from_settings(create_provider(settings), settings)
    return asyncio.run(batch(rows, provider, settings.generation_config()))
