# =============================================================================
# Prompt Builder — Directive + Full Playbook + Domain Probes
# =============================================================================
# Assembles the system prompt per turn by combining:
#   1. PHASE DIRECTIVE   — short focus instruction for this turn (prepended)
#   2. FULL PROMPT       — complete playbook, always loaded (reference)
#   3. DOMAIN PROBES     — keyword-triggered context (appended)
#
# Claude always sees the full process so it can structure early questions
# to set up later phases. The directive at the top anchors attention on
# what to do THIS turn.
#
# Phase 0 bridge: keyword matching for domain probes is temporary and
# will be replaced by the RAG-based Context Retriever in Phase 1.

import logging
from typing import Optional

from config import DOMAIN_PROBES, FULL_PROMPT, PHASE_DIRECTIVES

logger = logging.getLogger(__name__)


# =============================================================================
# Phase Detection
# =============================================================================
# Simple heuristic based on conversation signals. Does not need to be precise —
# phases overlap intentionally. The verify phase is detected by content markers;
# gathering vs drafting is detected by turn count and AC presence.
#
# In Phase 1, this gets replaced by the Missing-Field Planner.

# Markers that indicate the verify loop has been presented
_VERIFY_MARKERS = ["📋", "Is this correct?", "Yes / Edit", "(Yes / Edit)"]

# Markers that indicate acceptance criteria have been drafted
_AC_MARKERS = ["GIVEN", "WHEN", "THEN", "Given", "When", "Then"]

# Minimum user turns before transitioning to drafting phase
_DRAFTING_THRESHOLD = 4


def detect_phase(history: list[dict]) -> str:
    """
    Determine the current conversation phase from message history.

    Returns:
        "gathering" | "drafting" | "verify"
    """
    if not history:
        return "gathering"

    # Find the last assistant message
    last_assistant = ""
    for msg in reversed(history):
        if msg["role"] == "assistant":
            last_assistant = msg.get("content", "")
            break

    # Find the last user message
    last_user = ""
    for msg in reversed(history):
        if msg["role"] == "user":
            last_user = msg.get("content", "")
            break

    # ─── Verify Phase ────────────────────────────────────────────────
    # If the last assistant message contains the summary template
    if any(marker in last_assistant for marker in _VERIFY_MARKERS):
        return "verify"

    # If the user is responding to a verify (yes/edit), check prior messages
    user_lower = last_user.lower().strip()
    if user_lower in ("yes", "y", "yep", "looks good", "correct", "edit", "change"):
        for msg in reversed(history):
            if msg["role"] == "assistant" and msg.get("content", "") != last_assistant:
                if any(marker in msg["content"] for marker in _VERIFY_MARKERS):
                    return "verify"
                break

    # ─── Drafting Phase ──────────────────────────────────────────────
    user_turn_count = sum(1 for m in history if m["role"] == "user")

    # Check if AC has already been presented in any assistant message
    for msg in history:
        if msg["role"] == "assistant":
            content = msg.get("content", "")
            ac_marker_count = sum(1 for m in _AC_MARKERS if m in content)
            if ac_marker_count >= 2:
                return "drafting"

    if user_turn_count >= _DRAFTING_THRESHOLD:
        return "drafting"

    # ─── Gathering Phase ─────────────────────────────────────────────
    return "gathering"


# =============================================================================
# Domain Probe Matching
# =============================================================================
# Scans the full conversation text for keywords and returns matching probes.
# This is a Phase 0 bridge — replaced by RAG retrieval in Phase 1.
#
# DISABLED by default. The keyword-based probes can conflict with conversation
# context (e.g. re-asking questions the user already answered). Enable for
# testing or when RAG retrieval is ready to replace keyword matching.

ENABLE_DOMAIN_PROBES = False

# Maximum number of domain probes to inject per turn
_MAX_PROBES = 2


def match_domain_probes(history: list[dict]) -> list[str]:
    """
    Scan conversation history for domain keywords and return matching probes.

    Returns:
        List of prompt strings for matched domain probes (max _MAX_PROBES).
        Returns empty list if ENABLE_DOMAIN_PROBES is False.
    """
    if not ENABLE_DOMAIN_PROBES:
        return []

    if not history:
        return []

    # Build searchable text from all messages
    full_text = " ".join(
        msg.get("content", "") for msg in history
    ).lower()

    matched: list[tuple[str, str]] = []

    for probe_id, probe in DOMAIN_PROBES.items():
        if any(keyword in full_text for keyword in probe["keywords"]):
            matched.append((probe_id, probe["prompt"]))

    if not matched:
        return []

    # Cap at _MAX_PROBES to prevent prompt bloat
    if len(matched) > _MAX_PROBES:
        logger.info(
            f"Matched {len(matched)} domain probes, capping at {_MAX_PROBES}: "
            f"{[m[0] for m in matched]}"
        )
        matched = matched[:_MAX_PROBES]

    return [prompt for _, prompt in matched]


# =============================================================================
# Prompt Assembly
# =============================================================================

def assemble_prompt(history: list[dict]) -> str:
    """
    Assemble the full system prompt for the current turn.

    Structure:
      1. Phase directive (short, at the top — anchors Claude's focus)
      2. Full playbook (complete reference — always loaded)
      3. Domain probes (appended if keywords matched)

    Args:
        history: Full conversation history

    Returns:
        Assembled system prompt string
    """
    parts = []

    # 1. Phase directive (prepended — first thing Claude reads)
    phase = detect_phase(history)
    directive = PHASE_DIRECTIVES.get(phase, "")
    if directive:
        parts.append(directive.strip())

    # 2. Full playbook (always loaded)
    parts.append(FULL_PROMPT.strip())

    # 3. Domain probes (appended if matched)
    probes = match_domain_probes(history)
    if probes:
        probe_names = [
            pid for pid, probe in DOMAIN_PROBES.items()
            if probe["prompt"] in probes
        ]
        logger.info(f"Prompt assembly: phase={phase}, domain_probes={probe_names}")
        for probe_text in probes:
            parts.append(probe_text.strip())
    else:
        logger.info(f"Prompt assembly: phase={phase}, domain_probes=[]")

    return "\n\n".join(parts)
