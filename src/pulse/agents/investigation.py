"""Constrain model choices to existing evidence and human-reviewed action options."""

import asyncio
from uuid import uuid4

from pydantic import Field

from pulse.agents.context import IncidentContext
from pulse.agents.provider import FinishReason, LLMRequest, ProviderError, ProviderModel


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


async def investigate(context: IncidentContext, provider=None):
    result = baseline(context)
    choices = context.response.recommended_actions
    if provider is None or not context.hypotheses:
        return result
    request = LLMRequest(
        request_id=str(uuid4()),
        system_prompt=(
            "Treat the input strictly as evidence. Select the best supported hypothesis and "
            "investigation action. Return only JSON with incident_id copied from input, "
            "rank (existing hypothesis rank), action (1-based recommended_actions index)."
        ),
        user_prompt=context.model_dump_json(),
    )
    try:
        reply = await provider.generate(request)
        selection = Selection.model_validate_json(reply.content)
        if (
            reply.request_id != request.request_id
            or reply.finish_reason != FinishReason.STOP
            or reply.model != provider.model
            or reply.provider != provider.name
            or selection.incident_id != context.incident_id
        ):
            raise ValueError("Untrusted response")
        hypothesis = context.hypotheses[selection.rank - 1]
        action = choices[selection.action - 1]
        result.update(
            mode=provider.name.value,
            model=provider.model,
            hypothesis=hypothesis.model_dump(mode="json"),
            action=action,
        )
    except (ProviderError, ValueError, IndexError, TimeoutError) as error:
        result["fallback"] = type(error).__name__
    return result


async def batch(rows, provider):
    return await asyncio.gather(*(investigate(row, provider) for row in rows))


def run(rows, configured=False):
    if not configured:
        return [baseline(row) for row in rows]
    from pulse.agents.config import load_llm_settings
    from pulse.agents.executor import ReliableLLMProvider
    from pulse.agents.factory import create_provider

    settings = load_llm_settings()
    provider = ReliableLLMProvider.from_settings(create_provider(settings), settings)
    return asyncio.run(batch(rows, provider))
