# =============================================================================
# NetSuite Requirement Gatekeeper — Main App
# =============================================================================
# Slack Bolt application that handles:
#   1. /netsuite-new-change slash command  → starts a new interview thread
#   2. Thread replies               → continues the interview via Claude
#
# Uses SQLite for state management and the Anthropic SDK for Claude calls.

import json
import logging
import os

from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from claude_client import (
    EscalateResponse,
    MessageResponse,
    SubmitTicketResponse,
    call_claude,
)
from config import (
    MAX_CONVERSATION_TURNS,
    STATUS_ESCALATED,
    STATUS_INTERVIEW,
    STATUS_PROCESSING,
    STATUS_READY,
    TRIAGE_CHANNEL_ID,
)
from database import InterviewState, create_state, get_state, init_db, update_state
from identity import UserIdentity, resolve_user_identity
from jira_client import create_jira_ticket

# ─── Setup ───────────────────────────────────────────────────────────────────

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

app = App(token=os.environ.get("SLACK_BOT_TOKEN"))

# Initialize SQLite on startup
init_db()


# =============================================================================
# Slash Command: /netsuite-new-change
# =============================================================================

@app.command("/netsuite-new-change")
def handle_slash_command(ack, command, client, say):
    """Start a new interview when a user runs /netsuite-new-change."""
    ack()

    channel_id = command["channel_id"]
    user_id = command["user_id"]
    text = command.get("text", "").strip()

    # Post a root message to anchor the thread
    root_msg = client.chat_postMessage(
        channel=channel_id,
        text="👋 Hi! I'm the NetSuite Gatekeeper. Let me get your Jira ticket started...",
    )

    if not root_msg.get("ok"):
        logger.error(f"Failed to post root message: {root_msg.get('error')}")
        return

    thread_ts = root_msg["ts"]

    # Resolve user identity
    identity = resolve_user_identity(user_id, client)

    # Create initial state
    state = InterviewState(
        thread_id=thread_ts,
        channel_id=channel_id,
        user_id=user_id,
        user_email=identity.email or "",
        user_jira_id=identity.jira_account_id or "",
        user_display_name=identity.display_name,
        status=STATUS_INTERVIEW,
    )
    create_state(state)

    # Build the first user message for Claude
    user_content = (
        f"Hi, I'd like to create a new NetSuite requirement ticket. "
    )
    if text:
        user_content += f" Here's what I need: {text}"

    history = [{"role": "user", "content": user_content}]

    # Call Claude for the first response
    _run_interview_turn(
        client=client,
        channel_id=channel_id,
        thread_ts=thread_ts,
        user_id=user_id,
        state=state,
        history=history,
    )


# =============================================================================
# Message Event: Thread Replies
# =============================================================================

@app.event("message")
def handle_message(event, client, say):
    """Handle replies in active interview threads."""
    # Only process threaded replies
    thread_ts = event.get("thread_ts")
    if not thread_ts:
        return

    # Ignore bot messages (prevent loops)
    if event.get("bot_id") or event.get("subtype"):
        return

    channel_id = event.get("channel", "")
    user_id = event.get("user", "")
    user_message = event.get("text", "")

    if not user_message.strip():
        return

    # Look up existing interview state
    state = get_state(thread_ts)
    if state is None:
        # Not an active interview thread — ignore
        return

    # Guard: already processing, done, or escalated
    if state.status == STATUS_PROCESSING:
        logger.info(f"Thread {thread_ts} is already PROCESSING. Skipping.")
        return

    if state.status == STATUS_READY:
        client.chat_postMessage(
            channel=channel_id,
            thread_ts=thread_ts,
            text=(
                "This interview has already been completed and a Jira ticket was created. "
                "Run `/netsuite-new-change` to start a new request."
            ),
        )
        return

    if state.status == STATUS_ESCALATED:
        client.chat_postMessage(
            channel=channel_id,
            thread_ts=thread_ts,
            text=(
                "This request has been escalated to the team. "
                "Run `/netsuite-new-change` to start a new request."
            ),
        )
        return

    # Build conversation history from stored state
    history = state.get_history()
    history.append({"role": "user", "content": user_message})

    # ─── Enforce conversation turn limit ─────────────────────────────
    # Count user messages in history (LLMs can't reliably count their own turns)
    user_turn_count = sum(1 for msg in history if msg["role"] == "user")

    if user_turn_count > MAX_CONVERSATION_TURNS:
        logger.info(
            f"Thread {thread_ts} exceeded {MAX_CONVERSATION_TURNS} user turns. "
            f"Forcing escalation."
        )
        _force_escalation(
            client=client,
            channel_id=channel_id,
            thread_ts=thread_ts,
            user_id=user_id,
            state=state,
            history=history,
            reason=(
                f"Conversation exceeded {MAX_CONVERSATION_TURNS} turns without "
                f"reaching a verified ticket. Auto-escalated."
            ),
        )
        return

    _run_interview_turn(
        client=client,
        channel_id=channel_id,
        thread_ts=thread_ts,
        user_id=user_id,
        state=state,
        history=history,
    )


# =============================================================================
# Core Interview Turn
# =============================================================================

def _run_interview_turn(
    client,
    channel_id: str,
    thread_ts: str,
    user_id: str,
    state: InterviewState,
    history: list[dict],
) -> None:
    """
    Execute one turn of the interview loop:
      1. Set PROCESSING lock
      2. Call Claude with full history
      3. Route the response (message / submit / escalate)
      4. Update state
    """
    # Lock
    update_state(thread_ts, status=STATUS_PROCESSING)

    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            client.chat_postMessage(
                channel=channel_id,
                thread_ts=thread_ts,
                text="⚠️ Configuration error: ANTHROPIC_API_KEY is not set.",
            )
            update_state(thread_ts, status=STATUS_INTERVIEW)
            return

        result = call_claude(history, api_key)

        # ─── Route: Text Message ─────────────────────────────────────────
        if isinstance(result, MessageResponse):
            history.append({"role": "assistant", "content": result.text})

            client.chat_postMessage(
                channel=channel_id,
                thread_ts=thread_ts,
                text=result.text,
            )

            update_state(
                thread_ts,
                status=STATUS_INTERVIEW,
                message_history=json.dumps(history),
            )

        # ─── Route: Submit Ticket ────────────────────────────────────────
        elif isinstance(result, SubmitTicketResponse):
            client.chat_postMessage(
                channel=channel_id,
                thread_ts=thread_ts,
                text="✅ Creating your Jira ticket...",
            )

            identity = UserIdentity(
                slack_user_id=user_id,
                email=state.user_email or None,
                display_name=state.user_display_name or "Unknown User",
                jira_account_id=state.user_jira_id or None,
            )

            jira_result = create_jira_ticket(result, identity)

            if jira_result.success:
                client.chat_postMessage(
                    channel=channel_id,
                    thread_ts=thread_ts,
                    text=(
                        f"🎉 Jira ticket created successfully!\n"
                        f"*{jira_result.issue_key}*: {jira_result.issue_url}\n\n"
                        f"The ticket has been populated with:\n"
                        f"• Description\n• Value to the Business\n"
                        f"• Acceptance Criteria (Given/When/Then)\n• Enablement Plan"
                    ),
                )
                update_state(
                    thread_ts,
                    status=STATUS_READY,
                    message_history=json.dumps(history),
                    pillars_json=json.dumps({
                        "title": result.title,
                        "description": result.description,
                        "value_to_business": result.value_to_business,
                        "acceptance_criteria": result.acceptance_criteria,
                        "enablement_plan": result.enablement_plan,
                    }),
                )
            else:
                client.chat_postMessage(
                    channel=channel_id,
                    thread_ts=thread_ts,
                    text=(
                        f"⚠️ Your ticket was verified but Jira creation failed: "
                        f"{jira_result.error}\n"
                        f"Your data has been saved. Please contact your admin."
                    ),
                )
                # Save history even on Jira failure so user's messages aren't lost
                update_state(
                    thread_ts,
                    status=STATUS_INTERVIEW,
                    message_history=json.dumps(history),
                )

        # ─── Route: Escalate ─────────────────────────────────────────────
        elif isinstance(result, EscalateResponse):
            _post_escalation(
                client=client,
                channel_id=channel_id,
                thread_ts=thread_ts,
                user_id=user_id,
                display_name=state.user_display_name,
                reason=result.reason,
                partial_data=result.partial_data,
            )

    except Exception as e:
        logger.exception(f"Error in interview turn for thread {thread_ts}")
        client.chat_postMessage(
            channel=channel_id,
            thread_ts=thread_ts,
            text="Something went wrong on my end. Could you repeat your last message?",
        )
        # Save history even on error so the user's last message isn't lost
        update_state(
            thread_ts,
            status=STATUS_INTERVIEW,
            message_history=json.dumps(history),
        )


# =============================================================================
# Escalation Helpers
# =============================================================================

def _force_escalation(
    client,
    channel_id: str,
    thread_ts: str,
    user_id: str,
    state: InterviewState,
    history: list[dict],
    reason: str,
) -> None:
    """Force-escalate when the app-level turn limit is exceeded."""
    # Try to extract whatever partial data we can from the last history
    partial_data = state.get_pillars()

    client.chat_postMessage(
        channel=channel_id,
        thread_ts=thread_ts,
        text=(
            "This one seems complex — let me escalate to a BA who can "
            "hop on a quick call with you."
        ),
    )

    _post_escalation(
        client=client,
        channel_id=channel_id,
        thread_ts=thread_ts,
        user_id=user_id,
        display_name=state.user_display_name,
        reason=reason,
        partial_data=partial_data,
    )

    # Save the full history before closing out
    update_state(
        thread_ts,
        status=STATUS_ESCALATED,
        message_history=json.dumps(history),
        pillars_json=json.dumps(partial_data),
    )


def _post_escalation(
    client,
    channel_id: str,
    thread_ts: str,
    user_id: str,
    display_name: str,
    reason: str,
    partial_data: dict,
) -> None:
    """Post escalation messages to triage channel and user thread."""
    # Post to triage channel
    client.chat_postMessage(
        channel=TRIAGE_CHANNEL_ID,
        text=(
            f"🔔 *Escalation from NetSuite Gatekeeper*\n\n"
            f"*Requester:* <@{user_id}> ({display_name})\n"
            f"*Reason:* {reason}\n\n"
            f"Thread: <#{channel_id}>"
        ),
    )

    # Notify user in thread (only if not already notified by _force_escalation)
    # Check: if this is called from _run_interview_turn (Claude-initiated escalate),
    # we still need to post the user-facing message
    client.chat_postMessage(
        channel=channel_id,
        thread_ts=thread_ts,
        text=(
            "I've connected you with the team for additional help. "
            "A business analyst will follow up with you shortly."
        ),
    )

    update_state(
        thread_ts,
        status=STATUS_ESCALATED,
        pillars_json=json.dumps(partial_data or {}),
    )


# =============================================================================
# Entry Point
# =============================================================================

if __name__ == "__main__":
    app_token = os.environ.get("SLACK_APP_TOKEN")
    if not app_token:
        raise ValueError(
            "SLACK_APP_TOKEN not set. "
            "Generate an app-level token with connections:write scope."
        )

    logger.info("⚡ NetSuite Gatekeeper bot starting (Socket Mode)...")
    handler = SocketModeHandler(app, app_token)
    handler.start()
