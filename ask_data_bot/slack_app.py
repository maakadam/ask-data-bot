"""Slack side of the bot: Bolt app, mention handler and the channel allowlist.

Bolt acks each event before the handler runs, so a slow answer never makes
Slack resend the mention.
"""

import logging

from slack_bolt import App
from slack_sdk.errors import SlackApiError

from ask_data_bot.log import log_step
from ask_data_bot.output.formatter import format_couldnt_answer, format_working

logger = logging.getLogger("ask_data_bot")


def parse_allowlist(value: str | None) -> set[str]:
    """Turn a comma-separated env var into a set of Slack IDs.

    Parameters
    ----------
    value : str or None
        For example ``"C123, C456"``. Empty or ``None`` gives an empty set.

    Returns
    -------
    set of str
        The IDs, without spaces or empty entries.
    """
    if not value:
        return set()
    return {item.strip() for item in value.split(",") if item.strip()}


def post_in_thread(
    client, question_id: str, channel: str, thread_ts: str, text: str, kind: str
) -> bool:
    """Post a reply in the thread and log it. A failed post never raises.

    Parameters
    ----------
    client : slack_sdk.WebClient
        The Slack client Bolt passes to the handler.
    question_id : str
        The question ID used in the log.
    channel : str
        The channel the question was asked in.
    thread_ts : str
        The thread to reply in.
    text : str
        The reply.
    kind : str
        What is posted, for the log: ``"working"``, ``"reply"`` or
        ``"query"``.

    Returns
    -------
    bool
        True if Slack took the post.
    """
    try:
        client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=text)
    except Exception as error:  # Network errors too: posting must not stop the run.
        reason = type(error).__name__
        # Slack's own error code (for example not_in_channel) says more, if present.
        if isinstance(error, SlackApiError) and isinstance(error.response.data, dict):
            reason = error.response.data.get("error", reason)
        log_step(question_id, "slack", "post_failed", kind=kind, error=reason)
        return False
    log_step(question_id, "slack", "posted", kind=kind)
    return True


def handle_mention(graph, event: dict, client) -> None:
    """Run one mention through the graph and post the replies in its thread.

    The graph is streamed one step at a time, so "working on it…" is posted
    only after Intake lets the question through. Outside the allowed channels
    the graph's reply is ``None`` and nothing is posted. An answer's query
    follows as a second message, only if the answer was posted.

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
    reply = None
    query_reply = None
    try:
        for update in graph.stream({"event": event}, stream_mode="updates"):
            for step, values in update.items():
                values = values or {}
                if step == "intake":
                    intake = values
                    if not values.get("blocked_reason"):
                        post_in_thread(
                            client,
                            intake["question_id"],
                            intake["channel_id"],
                            intake["thread_ts"],
                            format_working(),
                            "working",
                        )
                if "reply" in values:
                    reply = values["reply"]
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
        posted = post_in_thread(
            client,
            intake["question_id"],
            intake["channel_id"],
            intake["thread_ts"],
            reply,
            "reply",
        )
        # The query alone, under no answer, would make no sense.
        if posted and query_reply:
            post_in_thread(
                client,
                intake["question_id"],
                intake["channel_id"],
                intake["thread_ts"],
                query_reply,
                "query",
            )
    else:
        # Say so in the log, so a deliberate silence doesn't look like a hang.
        log_step(intake["question_id"], "slack", "not_posted", reason="no_reply")


def make_app(graph, bot_token: str) -> App:
    """Build the Bolt app that sends every mention through the graph.

    Parameters
    ----------
    graph : langgraph.graph.state.CompiledStateGraph
        The graph from ``make_graph``.
    bot_token : str
        The bot token (``xoxb-``), from an env var.

    Returns
    -------
    slack_bolt.App
        The app, to be started with a Socket Mode handler.
    """
    app = App(token=bot_token)

    @app.event("app_mention")
    def on_mention(event, client):
        handle_mention(graph, event, client)

    return app
