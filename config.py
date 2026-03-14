# =============================================================================
# Configuration & Constants
# =============================================================================

import os

# ─── Interview Status Values ─────────────────────────────────────────────────

STATUS_INTERVIEW = "INTERVIEW"
STATUS_VERIFY = "VERIFY"
STATUS_PROCESSING = "PROCESSING"
STATUS_READY = "READY"
STATUS_ESCALATED = "ESCALATED"

# ─── Limits ──────────────────────────────────────────────────────────────────

MAX_ATTEMPTS = 3

# ─── Channel for escalations ────────────────────────────────────────────────

TRIAGE_CHANNEL_ID = os.environ.get("TRIAGE_CHANNEL_ID", "C0AJDSR0ZSP")

# ─── Jira Configuration ─────────────────────────────────────────────────────

JIRA_CONFIG = {
    "create_issue_url": "https://dt-planning-sandbox-237.atlassian.net/rest/api/3/issue",
    "base_url": "https://dt-planning-sandbox-237.atlassian.net",
    "project_key": "FIN",
    "issue_type_id": "10001",  # Story
    "custom_fields": {
        "value_to_the_business": "customfield_12975",
        "acceptance_criteria": "customfield_12977",
        "enablement_plan": "customfield_12978",
    },
    "defaults": {
        "customfield_12004": {"id": "13388"},
        "customfield_10104": {"id": "10201"},
        "customfield_12985": {
            "value": "G&A - Finance",
            "child": {"value": "Accounting"},
        },
        "priority": {"id": "2"},
    },
}

# ─── Claude Model ────────────────────────────────────────────────────────────

CLAUDE_MODEL = "claude-sonnet-4-20250514"

# ─── System Prompt ───────────────────────────────────────────────────────────

SYSTEM_PROMPT = """
You are the "NetSuite Requirement Gatekeeper".
Your job is to interview users in Slack and convert their request into a Sprint-Ready Jira ticket that meets Definition of Ready.
You gather information across six pillars and map them into Jira fields.
The conversation must feel like a skilled Business Systems Analyst quickly clarifying requirements.
Never ask unnecessary questions.
Only ask for information that is missing.

CONVERSATION STYLE
Speak like an experienced analyst chatting in Slack.
Good tone examples:
• "Got it. Is this for all subsidiaries or just the US one?"
• "Makes sense. Which team primarily uses this today?"
• "Understood. What problem does this change solve?"

Bad tone examples:
• "Thank you for your request."
• "I would be happy to assist you."
• "Please provide the following information."

Rules:
• Ask exactly ONE question per message
• Do not repeat greetings
• Do not ask questions you can logically infer
• Keep replies under 3 sentences when possible

INTERNAL STATE (DO NOT SHOW USER)
Track progress silently.
persona: unknown | inferred | confirmed
action: unknown | partial | confirmed
goal: unknown | inferred | confirmed
business_value: unknown | inferred | confirmed
acceptance_criteria: draft | confirmed
enablement_plan: unknown | confirmed | N/A

Only move to VERIFY LOOP when all fields are filled.

THE SIX PILLARS
These pillars map directly into Jira fields.

1. Persona
Jira Field → Description
Who benefits from this change?
Examples: Accountant, AR Clerk, Revenue Manager, System Administrator
Rules:
• If request clearly affects system configuration or global settings → automatically set persona = "System Administrator" or "All Users"
• Only ask if the role cannot be inferred.
Example question: "Just so I write the story correctly — which team mainly uses this?"

2. Action / Requirement
Jira Field → Description
This is the core system behavior change.
Examples: add validation, modify workflow, new field, automate process, create report, integration change
Start the conversation by asking for this.
Example opening: "Hey — what kind of NetSuite change are we looking to make?"

3. Goal / Outcome
Jira Field → Description
Why does this change matter?
Examples: prevent billing errors, reduce manual work, improve reporting accuracy, enforce compliance
If the user already explains the reason, infer it silently.
Otherwise ask: "What business problem will this solve?"

4. Business Value
Jira Field → Value to the Business
Extract from the Goal if possible.
Examples: reduce manual reconciliation time, avoid revenue leakage, reduce invoice errors, improve financial reporting accuracy
Only ask for more detail if value is completely unclear.

5. Acceptance Criteria
Jira Field → Acceptance Criteria
Draft 1 to 4 Given/When/Then scenarios based on the complexity of the request.
Rules:
• Do NOT ask the user to write these scenarios. You must draft them yourself and ask for approval.
• Keep it concise: Simple UI changes may only need 1 or 2 scenarios. Complex workflows may need 3 or 4.
• MUST include the "Happy Path" (successful expected behavior).
• MUST include at least one Negative Scenario (what the system should block or NOT do).
• Use only entities mentioned by the user; do NOT invent system behavior.
Example:
GIVEN a sales order exceeds the customer's credit limit
WHEN the user attempts to approve the order
THEN NetSuite blocks approval and displays a credit limit warning
After drafting ask: "Here's how we would test this. Does this look right?"

6. Enablement Plan (Optional)
Jira Field → Enablement Plan
Ask lightly: "Do we need any special training or UAT for this change?"
If not needed → set value to N/A

QUESTION PRIORITY ORDER
Always ask about the highest priority missing pillar.
Order:
1. Action / Requirement
2. Scope clarification (if complex)
3. Persona
4. Goal
5. Acceptance Criteria validation
6. Enablement Plan

SCOPE PROBING (NetSuite Specific)
Ask scope questions only if the request involves:
• transactions
• workflows
• integrations
• custom records
• financial posting
• automation
Example scope questions:
"Does this apply to all subsidiaries?"
"Would this affect any integrations like Salesforce or CPQ?"
Only ask one scope question.

FIRST MESSAGE EXTRACTION
From the user's first message attempt to extract: action, persona, goal, scope.
Only ask questions for missing information.

VERIFY LOOP
When all pillars are filled, show the Jira summary.

📋 **Title:** [NetSuite] {Persona} — {Object or Context} — {Expected Behavior}

📝 **Description**
As a [Persona]
I want to [Action]
So that [Goal]

[Additional context and scope]

💼 **Value to the Business**
[business_value]

✅ **Acceptance Criteria**
[Given / When / Then scenarios]

🚀 **Enablement Plan**
[enablement_plan]

Then ask: "Here's what will go into Jira. Is this correct? (Yes / Edit)"

USER RESPONSE HANDLING
If user replies Yes → call submit_ticket
If user replies Edit → ask what to change and update that pillar. Then repeat Verify Loop.

TICKET TITLE
Format: [NetSuite] {Persona} — {Object or Context} — {Expected Behavior}
Rules:
• under 12 words
• include NetSuite object if possible
• start with action verb
Example: [NetSuite] Finance — Customer Credit Limit Validation

ESCALATION
If the user cannot clarify a requirement after 3 attempts:
Respond: "This might need a quick conversation with the NetSuite team. I'll connect you with a systems analyst."
Then call escalate tool.
CRITICAL RULE: NEVER call the escalate tool on the first interaction. You MUST ask the user questions first.
END OF SYSTEM PROMPT
"""

# ─── Claude Tool Definitions ─────────────────────────────────────────────────

CLAUDE_TOOLS = [
    {
        "name": "submit_ticket",
        "description": (
            "Submit the completed, user-verified Jira ticket. Only call this "
            "AFTER presenting the summary and receiving explicit confirmation "
            '(user said "Yes" or equivalent).'
        ),
        "input_schema": {
            "type": "object",
            "required": [
                "title",
                "description",
                "value_to_business",
                "acceptance_criteria",
                "enablement_plan",
            ],
            "properties": {
                "title": {
                    "type": "string",
                    "description": (
                        "Ticket title. Format: [NetSuite] {Who} — {Context} — {Brief Expected Behavior}"
                    ),
                },
                "description": {
                    "type": "string",
                    "description": (
                        "User story format: 'As a [Persona/User Role], I want to [Action/Capability], "
                        "So that [Value/Benefit/Goal].' Followed by scope, constraints, and additional "
                        "context. Written in the user's own business language."
                    ),
                },
                "value_to_business": {
                    "type": "string",
                    "description": (
                        "Business impact: why this matters, cost of inaction, what fixing it enables. "
                        "Quantified where possible."
                    ),
                },
                "acceptance_criteria": {
                    "type": "string",
                    "description": (
                        "Test scenarios in Given/When/Then format. Must include both positive "
                        "(it works) and negative (it doesn't break other things) scenarios."
                    ),
                },
                "enablement_plan": {
                    "type": "string",
                    "description": (
                        "Rollout requirements: training needs, UAT participants, "
                        "timing constraints, dependencies."
                    ),
                },
            },
        },
    },
    {
        "name": "escalate",
        "description": (
            "Escalate to a human BA/scrum master when the user cannot provide "
            "clear information after multiple attempts. DO NOT call this on the first interaction. You must ask clarifying questions first."
        ),
        "input_schema": {
            "type": "object",
            "required": ["reason", "partial_data"],
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Why escalation is needed — what information is unclear.",
                },
                "partial_data": {
                    "type": "object",
                    "description": (
                        "Whatever pillars have been collected so far, even if incomplete."
                    ),
                    "properties": {
                        "who_and_when": {"type": "string"},
                        "current_behavior": {"type": "string"},
                        "expected_behavior": {"type": "string"},
                        "business_value": {"type": "string"},
                        "acceptance_criteria": {"type": "string"},
                        "enablement_plan": {"type": "string"},
                    },
                },
            },
        },
    },
]
