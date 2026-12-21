"""Prompt-contract tests for the tutor prompt review fixes.

Guards two Medium findings from the PR #135 advisory review:

1. The graph tutor's grounding rule must defer to the General-knowledge rule
   instead of forbidding any claim the context does not support.
2. The Socratic "STRUCTURED RESPONSE FORMAT" must apply to guiding turns, so an
   explicit explanation request or an answer reveal is not forced into the
   question format. The format itself must be kept.
"""

import pytest


def _normalized(text: str) -> str:
    return " ".join(text.split())


def _graph_direct_prompt() -> str:
    from src.graph.nodes import tutor as graph_tutor

    return graph_tutor.SYSTEM_PROMPT


def _socratic_prompts() -> dict[str, str]:
    from src.agents import tutor_agent
    from src.agents.tutor import prompts as synthesis_prompts
    from src.agents.tutor.models import TeachingStrategy
    from src.graph.nodes import tutor as graph_tutor

    return {
        "graph": graph_tutor.SOCRATIC_SYSTEM_PROMPT,
        "agent": tutor_agent.SOCRATIC_SYSTEM_PROMPT,
        "synthesis": synthesis_prompts.get_system_prompt(TeachingStrategy.SOCRATIC),
    }


def test_graph_grounding_rule_defers_to_general_knowledge_rule():
    prompt = _normalized(_graph_direct_prompt())

    assert "Prefer grounding every claim in the provided context" in prompt
    assert "where the context is silent" in prompt.lower()
    # The old absolute rule told the model not to answer at all when the
    # curriculum context was silent, contradicting rule 8.
    assert "If no supporting context exists for a claim, do NOT make it." not in prompt
    # Rule 8 (general-knowledge fallback) must stay intact.
    assert 'answer from general science knowledge marked "General knowledge:"' in prompt


@pytest.mark.parametrize("path", ["graph", "agent", "synthesis"])
def test_socratic_format_is_scoped_to_guiding_turns(path):
    prompt = _normalized(_socratic_prompts()[path])

    assert "When you are guiding the student" in prompt
    # The old unconditional lead-in is gone, so an explanation request or an
    # answer reveal is not forced into the question format.
    assert "When a student asks a science question, follow this structure" not in prompt
    assert "When a student asks a science question, your response MUST" not in prompt
    # The format is qualified, not removed.
    for step in ("ACKNOWLEDGE", "GUIDE", "INVITE"):
        assert step in prompt
