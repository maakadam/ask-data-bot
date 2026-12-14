"""Slack side of the bot: Bolt app, mention handler and the channel allowlist.

Bolt acks each event before the handler runs, so a slow answer never makes
Slack resend the mention.
"""

import logging

from slack_bolt import App
from slack_sdk.errors import SlackApiError

from ask_data_bot.log import log_step
from ask_data_bot.output.blocks import to_blocks
from ask_data_bot.output.formatter import WORKING_ON_IT, format_couldnt_answer

logger = logging.getLogger("ask_data_bot")

# The query's snippet in the thread: Slack shows the title above it.
QUERY_FILENAME = "query.sql"
QUERY_TITLE = "Query"


def parse_allowlist(value: str | None) -> set[str]:
    """Turn a comma-separated env var (``"C123, C456"``) into a set of Slack IDs."""
    if not value:
        return set()
    return {item.strip() for item in value.split(",") if item.strip()}


def slack_error(error: Exception) -> str:
    """Name a failed Slack call: Slack's own error code if it gave one, else the type."""
    # Slack's error code (for example not_in_channel) says more than the type.
    if isinstance(error, SlackApiError) and isinstance(error.response.data, dict):
        return error.response.data.get("error", type(error).__name__)
    return type(error).__name__


def post_in_thread(
    client,
    question_id: str,
    channel: str,
    thread_ts: str,
    text: str,
    kind: str,
    blocks: list[dict] | None = None,
) -> str | None:
    """Post in the thread and log it; return the message's ``ts``, ``None`` if it failed.

    Never raises.
    """
    try:
        response = client.chat_postMessage(
            channel=channel, thread_ts=thread_ts, text=text, blocks=blocks
        )
    except Exception as error:  # Network errors too: posting must not stop the run.
        log_step(
            question_id, "slack", "post_failed", kind=kind, error=slack_error(error)
        )
        return None
    log_step(question_id, "slack", "posted", kind=kind)
    return response.get("ts", "")


def send_reply(
    client,
    question_id: str,
    channel: str,
    thread_ts: str,
    working_ts: str | None,
    text: str,
) -> bool:
    """Edit "Working on it…" into the reply, or post it; return whether Slack took it.

    The reply goes out in section blocks, with ``text`` as the fallback Slack
    shows in notifications. Without a "Working on it…" message, or if the
    edit fails, the reply is a new post, and if that fails too, a post of the
    text alone, so the thread never stops at "Working on it…". Never raises.
    """
    blocks = to_blocks(text)
    if working_ts:
        try:
            client.chat_update(channel=channel, ts=working_ts, text=text, blocks=blocks)
        except Exception as error:  # Fall back to a new post.
            log_step(
                question_id,
                "slack",
                "update_failed",
                kind="reply",
                error=slack_error(error),
            )
        else:
            log_step(question_id, "slack", "updated", kind="reply")
            return True
    posted = post_in_thread(
        client, question_id, channel, thread_ts, text, "reply", blocks
    )
    if posted is None:
        # Slack may have refused the blocks themselves: try the text alone.
        posted = post_in_thread(client, question_id, channel, thread_ts, text, "reply")
    return posted is not None


def send_query(
    client,
    question_id: str,
    channel: str,
    thread_ts: str,
    query: str,
    query_reply: str,
) -> None:
    """Upload the query to the thread as an SQL snippet; never raises.

    Slack shows a snippet folded and highlighted. If the upload fails (for
    example, the app lacks the ``files:write`` scope), ``query_reply``, the
    query as a text message, is posted instead.
    """
    try:
        client.files_upload_v2(
            channel=channel,
            thread_ts=thread_ts,
            content=query,
            filename=QUERY_FILENAME,
            title=QUERY_TITLE,
            snippet_type="sql",
        )
    except Exception as error:  # Fall back to the text message.
        log_step(
            question_id,
            "slack",
            "upload_failed",
            kind="query",
            error=slack_error(error),
        )
        post_in_thread(client, question_id, channel, thread_ts, query_reply, "query")
        return
    log_step(question_id, "slack", "uploaded", kind="query")


def handle_mention(graph, event: dict, client) -> None:
    """Run one mention through the graph and post the replies in its thread.

    The graph is streamed one step at a time, so "working on it…" is posted
    only after Intake lets the question through, and later edited into the
    reply. Outside the allowed channels the graph's reply is ``None`` and
    nothing is posted. An answer's query follows as an SQL snippet, only if
    the answer went out.

    Parameters
    ----------
    graph : langgraph.graph.state.CompiledStateGraph
        The graph from ``make_graph``.
    event : dict
        A Slack ``app_mention`` event.
    client : slack_sdk.WebClient
        The Slack client Bolt passes to the handler.
    """
    intake = {}
    working_ts = None
    reply = None
    query = ""
    query_reply = None
    try:
        for update in graph.stream({"event": event}, stream_mode="updates"):
            for step, values in update.items():
                values = values or {}
                if step == "intake":
                    intake = values
                    if not values.get("blocked_reason"):
                        working_ts = post_in_thread(
                            client,
                            intake["question_id"],
                            intake["channel_id"],
                            intake["thread_ts"],
                            WORKING_ON_IT,
                            "working",
                        )
                if "reply" in values:
                    reply = values["reply"]
                if "query" in values:
                    query = values["query"]
                if "query_reply" in values:
                    query_reply = values["query_reply"]
    except Exception as error:  # The graph has its own safety nets; this is the last.
        if not intake or intake.get("blocked_reason"):
            logger.error("graph failed before intake: %s", type(error).__name__)
            return
        log_step(intake["question_id"], "slack", "error", error=type(error).__name__)
        reply = format_couldnt_answer(intake["question_id"])
        query_reply = None
    if reply:
        sent = send_reply(
            client,
            intake["question_id"],
            intake["channel_id"],
            intake["thread_ts"],
            working_ts,
            reply,
        )
        # The query alone, under no answer, would make no sense.
        # Output sets query_reply only for an answer with a query.
        if sent and query_reply:
            send_query(
                client,
                intake["question_id"],
                intake["channel_id"],
                intake["thread_ts"],
                query.strip(),
                query_reply,
            )
    else:
        # Say so in the log, so a deliberate silence doesn't look like a hang.
        log_step(intake["question_id"], "slack", "not_posted", reason="no_reply")


def make_app(graph, bot_token: str) -> App:
    """Build the Bolt app that sends every mention through the graph."""
    app = App(token=bot_token)

    @app.event("app_mention")
    def on_mention(event, client):
        handle_mention(graph, event, client)

    return app
