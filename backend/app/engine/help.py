"""Application help answers, written against features that actually exist.

Every topic here maps to a screen or endpoint in this repository. If a capability is not
built, the topic must say so rather than describing an imagined feature.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class HelpTopic:
    key: str
    patterns: tuple[str, ...]
    title: str
    facts: tuple[tuple[str, str], ...]
    steps: tuple[str, ...]
    steps_label: str = "How to do it"


HELP_TOPICS: tuple[HelpTopic, ...] = (
    HelpTopic(
        key="connect_postgres",
        patterns=(
            r"\b(connect|add|link|set ?up)\b[^?]*\b(postgres|postgresql|pg)\b",
            r"\b(postgres|postgresql)\b[^?]*\b(connect|connection|source)\b",
        ),
        title="Connecting a PostgreSQL database",
        facts=(
            ("Where", "Data sources → Connect a source → PostgreSQL"),
            ("Who can do it", "Owner or admin"),
            ("What is read", "Schema, tables and foreign keys only"),
            ("Default access", "Read-only queries; writes need an explicit opt-in"),
        ),
        steps=(
            "Open Data sources and choose Connect a source.",
            "Pick PostgreSQL and enter host, port, database, username and password.",
            "Choose the SSL mode. The default, require, encrypts the connection.",
            "Test the connection, then approve the tables and columns QueryWise may use.",
            "Refresh the schema after a migration so the catalog matches the database.",
        ),
    ),
    HelpTopic(
        key="import_file",
        patterns=(
            r"\b(import|upload|load)\b[^?]*\b(csv|excel|xlsx|spreadsheet|file|sheet)\b",
            r"\b(csv|excel|xlsx)\b[^?]*\b(import|upload)\b",
        ),
        title="Importing a CSV or XLSX file",
        facts=(
            ("Where", "Data sources → Import a file"),
            ("Limits", "10 MB per file, 200,000 rows, one sheet per import"),
            ("Who can do it", "Owner or admin"),
            ("What you get", "An isolated snapshot you can query, not a live link to the file"),
        ),
        steps=(
            "Open Data sources and choose Import a file.",
            "Select a CSV or XLSX file and pick the sheet when the workbook has several.",
            "Review the detected columns, types, missing values and duplicate rows.",
            "Confirm the import. QueryWise stores a private copy as a new data source.",
            "Approve the generated metric drafts if you want metric answers on the imported data.",
        ),
    ),
    HelpTopic(
        key="reports",
        patterns=(
            r"\b(create|save|add|build|make)\b[^?]*\b(report|saved question)\b",
            r"\b(report|reports)\b[^?]*\b(create|save|share)\b",
        ),
        title="Saving a question as a report",
        facts=(
            ("Where", "Any answer → Save this question to reports"),
            ("What is stored", "The question, the metric version and the owner"),
            ("Re-run behaviour", "Runs with current data, permissions and freshness"),
        ),
        steps=(
            "Ask the question and check the answer.",
            "Choose Save this question to reports under the answer.",
            "Open Reports to re-run it, or export the result as CSV.",
        ),
    ),
    HelpTopic(
        key="permissions",
        patterns=(
            r"\b(permission|permissions|role|roles|access)\b[^?]*\b(manage|change|work|set|grant)\b",
            r"\b(manage|change|set|grant)\b[^?]*\b(permission|permissions|role|roles|access)\b",
        ),
        title="Managing roles and access",
        facts=(
            ("Owner", "Everything, including team and write access"),
            ("Admin", "Sources, catalog and writes; cannot change team roles"),
            ("Analyst", "Queries, exports and data edits; no deletes"),
            ("Business user", "Read-only questions and answers"),
        ),
        steps=(
            "Open Team & access to see who is in the workspace and their role.",
            "Ask an owner to change a role; roles are enforced on every request by the API.",
            "Approve table and column scope in Data sources to widen or narrow what can be queried.",
        ),
    ),
    HelpTopic(
        key="clarification",
        patterns=(
            r"\bhow\b[^?]*\b(clarification|clarify|ambiguous)\b",
            r"\b(clarification|clarify)\b[^?]*\b(work|works|engine)\b",
        ),
        title="How clarification works",
        facts=(
            ("When it asks", "Only when two approved definitions would give different answers"),
            ("What it asks", "One question with the competing definitions as options"),
            ("What it never does", "Guess a definition, or run SQL before the answer is clear"),
        ),
        steps=(
            "Ask a question that could mean more than one approved measure.",
            "Read the clarifying question and pick the definition you meant.",
            "QueryWise re-validates the completed request, then runs it once.",
        ),
    ),
    HelpTopic(
        key="catalog",
        patterns=(
            r"\b(add|create|define|approve|edit|update)\b[^?]*\b(metric|metrics|definition|semantic)\b",
            r"\b(metric|metrics|catalog)\b[^?]*\b(add|create|define|approve|edit)\b",
        ),
        title="Defining an approved metric",
        facts=(
            ("Where", "Semantic catalog → New metric"),
            ("Who can do it", "Owner or admin"),
            ("Required", "Business name, formula, source table and unit"),
            ("After approval", "The metric can be asked about by name or synonym"),
        ),
        steps=(
            "Open the Semantic catalog and choose New metric.",
            "Give the metric a business name, description and synonyms.",
            "Enter the SQL expression and the source table, then validate it.",
            "Approve the metric. Draft metrics are never used to answer questions.",
        ),
    ),
    HelpTopic(
        key="exports",
        patterns=(
            r"\b(export|download)\b[^?]*\b(csv|file|result|results|data)\b",
            r"\b(csv|file)\b[^?]*\b(export|download)\b",
        ),
        title="Exporting results",
        facts=(
            ("Where", "Under any answer with rows → Export CSV"),
            ("Who can do it", "Anyone with the export permission"),
            ("Limit", "The current page of results, capped by the row limit"),
            ("Not available", "Excel and PDF export are not implemented"),
        ),
        steps=(
            "Run the question you want to export.",
            "Choose Export CSV under the result table.",
            "Open the file in your spreadsheet tool.",
        ),
    ),
    HelpTopic(
        key="editing_data",
        patterns=(
            r"\b(edit|change|update|delete|remove|create|add)\b[^?]*\b(record|records|row|rows|data)\b",
            r"\bhow\b[^?]*\b(edit|change|delete|add|create)\b[^?]*\b(customer|order|product)\b",
        ),
        title="Changing data through QueryWise",
        facts=(
            ("Where", "Explore → open a table → New record, Edit or Delete"),
            ("Requires", "Write access on the connection and the write permission on your role"),
            ("Always", "A preview and your explicit confirmation before anything is written"),
            ("Audit", "Every write stores the previous and new values"),
        ),
        steps=(
            "Open Explore and choose the table.",
            "Use New record, Edit or Delete. QueryWise shows exactly what will change.",
            "Confirm the change. The API re-validates permissions and the current row first.",
            "Check Actions for the recorded before and after values.",
        ),
    ),
)


def detect_help(text: str) -> HelpTopic | None:
    """Return the matching help topic. Only questions phrased as help requests qualify."""
    if not re.search(r"\b(how|where|what|which|can i|do i|does)\b", text):
        return None
    for topic in HELP_TOPICS:
        for pattern in topic.patterns:
            if re.search(pattern, text):
                return topic
    return None


def help_answer(topic: HelpTopic):
    from ..schemas import SystemFact, SystemInfoOut

    return SystemInfoOut(
        kind="help",
        title=topic.title,
        facts=[SystemFact(label=label, value=value) for label, value in topic.facts],
        items=list(topic.steps),
        items_label=topic.steps_label,
    )
