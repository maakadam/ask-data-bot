"""The Slack handler with a fake Slack client, fake Triage and Engine.

Offline: no Slack, LLM or database calls. All IDs are made up.
"""

from types import SimpleNamespace

from slack_sdk.errors import SlackApiError

from ask_data_bot.output.blocks import to_blocks
from ask_data_bot.output.formatter import WORKING_ON_IT
from ask_data_bot.slack_app import handle_mention, parse_allowlist
from tests.test_graph import CHANNEL, build, make_event


class FakeClient:
    """Records every post and edit instead of sending them to Slack.

    ``errors`` are raised one per post, in order (``None``: that post works),
    before posting works again;
    ``update_errors`` and ``upload_errors`` the same for edits and uploads.
    """

    def __init__(self, errors=(), update_errors=(), upload_errors=()):
        self.posts = []
        self.updates = []
        self.uploads = []
        self.errors = list(errors)
        self.update_errors = list(update_errors)
        self.upload_errors = list(upload_errors)

    def chat_postMessage(self, channel, thread_ts, text, blocks=None):
        error = self.errors.pop(0) if self.errors else None
        if error:
            raise error
        self.posts.append(
            {"channel": channel, "thread_ts": thread_ts, "text": text, "blocks": blocks}
        )
        return {"ok": True, "ts": f"2000000000.00000{len(self.posts)}"}

    def chat_update(self, channel, ts, text, blocks):
        if self.update_errors:
            raise self.update_errors.pop(0)
        self.updates.append(
            {"channel": channel, "ts": ts, "text": text, "blocks": blocks}
        )
        return {"ok": True, "ts": ts}

    def files_upload_v2(self, **kwargs):
        if self.upload_errors:
            raise self.upload_errors.pop(0)
        self.uploads.append(kwargs)
        return {"ok": True}


class FailAnswerClient(FakeClient):
    """Takes the first post ("working on it") and fails every later post and edit."""

    def chat_postMessage(self, channel, thread_ts, text, blocks=None):
        if self.posts:
            raise slack_api_error("rate_limited")
        return super().chat_postMessage(channel, thread_ts, text, blocks)

    def chat_update(self, channel, ts, text, blocks):
        raise slack_api_error("rate_limited")


def slack_api_error(code):
    """Return a SlackApiError like the Slack client raises, with an error code."""
    return SlackApiError(
        "post failed", SimpleNamespace(data={"ok": False, "error": code})
    )


class BrokenGraph:
    """Lets Intake through, then fails like an unexpected bug would."""

    def stream(self, state, stream_mode):
        yield {
            "intake": {
                "question_id": "q000test0001",
                "channel_id": CHANNEL,
                "thread_ts": "1000000000.000100",
                "blocked_reason": None,
            }
        }
        raise RuntimeError("bug")


def ask(client, text="<@U000BOT> what was revenue?", graph=None):
    """Send one made-up mention through the handler with the fake client."""
    handle_mention(graph or build(), make_event(text), client)


def test_answer_edits_working_into_the_answer_then_uploads_the_query(caplog):
    """An answered question: "working on it" is edited into the answer, in blocks.

    Each Slack call is logged, so the trace ends at the reply.
    """
    client = FakeClient()
    with caplog.at_level("INFO", logger="ask_data_bot"):
        ask(client)
    for decision in (
        "posted kind=working",
        "updated kind=reply",
        "uploaded kind=query",
    ):
        assert f"step=slack decision={decision}" in caplog.text
    assert client.posts[0]["text"] == WORKING_ON_IT
    [update] = client.updates
    assert update["ts"] == "2000000000.000001"
    assert update["channel"] == CHANNEL
    assert "Revenue: $1,234.00" in update["text"]
    assert "SELECT" not in update["text"]
    assert update["blocks"] == to_blocks(update["text"])
    assert client.uploads == [
        {
            "channel": CHANNEL,
            "thread_ts": "1000000000.000100",
            "content": "SELECT SUM(amount_usd) FROM payments",
            "filename": "query.sql",
            "title": "Query",
            "snippet_type": "sql",
        }
    ]
    [post] = client.posts
    assert post["channel"] == CHANNEL
    assert post["thread_ts"] == "1000000000.000100"


def test_failed_upload_posts_the_query_as_text(caplog):
    """Without the files:write scope, the query still comes, as a text message."""
    client = FakeClient(upload_errors=[slack_api_error("missing_scope")])
    with caplog.at_level("INFO", logger="ask_data_bot"):
        ask(client)
    assert client.uploads == []
    assert client.posts[1]["text"] == (
        "*Query:*\n```SELECT SUM(amount_usd) FROM payments```"
    )
    assert "decision=upload_failed kind=query error=missing_scope" in caplog.text
    assert "decision=posted kind=query" in caplog.text


def test_reply_in_thread_goes_to_that_thread():
    """A mention inside a thread is answered in that thread, not a new one."""
    event = make_event("<@U000BOT> what was revenue?")
    event["thread_ts"] = "999999999.000001"
    client = FakeClient()
    handle_mention(build(), event, client)
    assert {post["thread_ts"] for post in client.posts} == {"999999999.000001"}


def test_refusal_edits_working_into_the_refusal():
    """A refused question passed Intake, so "working on it" becomes the refusal."""
    client = FakeClient()
    ask(client, "<@U000BOT> signups by channel?")
    assert [post["text"] for post in client.posts] == [WORKING_ON_IT]
    [update] = client.updates
    assert update["text"].startswith("We don't have that data")
    assert client.uploads == []


def test_blocked_question_gets_only_the_blocked_reply():
    """A blocked question gets its reply as a new post, with no "working on it"."""
    client = FakeClient()
    ask(client, "<@U000BOT>")
    assert client.updates == []
    [post] = client.posts
    assert post["text"].startswith("Ask me a question")
    assert post["blocks"] == to_blocks(post["text"])


def test_other_channel_gets_no_posts(caplog):
    """Outside the allowed channels the bot posts nothing, and logs that it didn't."""
    client = FakeClient()
    event = make_event("<@U000BOT> what was revenue?", channel="C000OTHER")
    with caplog.at_level("INFO", logger="ask_data_bot"):
        handle_mention(build(), event, client)
    assert client.posts == []
    assert client.updates == []
    assert "step=slack decision=not_posted reason=no_reply" in caplog.text


def test_failed_posts_do_not_raise(caplog):
    """Slack errors on every post are logged under the question ID, not raised."""
    client = FakeClient(errors=[slack_api_error("not_in_channel")] * 3)
    with caplog.at_level("INFO", logger="ask_data_bot"):
        ask(client)
    assert client.posts == []
    assert client.updates == []
    assert "decision=post_failed kind=working error=not_in_channel" in caplog.text
    assert "decision=post_failed kind=reply error=not_in_channel" in caplog.text


def test_network_error_on_working_post_still_answers(caplog):
    """A timeout on "working on it" doesn't stop the run: the answer is a new post."""
    client = FakeClient(errors=[TimeoutError()])
    with caplog.at_level("INFO", logger="ask_data_bot"):
        ask(client)
    assert client.updates == []
    [post] = client.posts
    assert "Revenue: $1,234.00" in post["text"]
    assert post["blocks"] == to_blocks(post["text"])
    assert len(client.uploads) == 1
    assert "decision=post_failed kind=working error=TimeoutError" in caplog.text
    assert "step=engine decision=ok" in caplog.text


def test_failed_edit_falls_back_to_a_new_post(caplog):
    """If the edit fails, the answer is posted, so the thread doesn't stop at "working"."""
    client = FakeClient(update_errors=[slack_api_error("message_not_found")])
    with caplog.at_level("INFO", logger="ask_data_bot"):
        ask(client)
    assert client.updates == []
    assert client.posts[0]["text"] == WORKING_ON_IT
    assert "Revenue: $1,234.00" in client.posts[1]["text"]
    assert len(client.posts) == 2
    assert len(client.uploads) == 1
    assert "decision=update_failed kind=reply error=message_not_found" in caplog.text
    assert "decision=posted kind=reply" in caplog.text


def test_refused_blocks_fall_back_to_the_text_alone(caplog):
    """If Slack refuses the blocks, the reply still comes, as plain text."""
    client = FakeClient(
        update_errors=[slack_api_error("invalid_blocks")],
        errors=[None, slack_api_error("invalid_blocks")],
    )
    with caplog.at_level("INFO", logger="ask_data_bot"):
        ask(client)
    assert client.posts[0]["text"] == WORKING_ON_IT
    assert "Revenue: $1,234.00" in client.posts[1]["text"]
    assert client.posts[1]["blocks"] is None
    assert len(client.uploads) == 1
    assert "decision=post_failed kind=reply error=invalid_blocks" in caplog.text


def test_no_query_when_the_answer_failed(caplog):
    """The query alone is never posted: a failed edit and post skip it."""
    client = FailAnswerClient()
    with caplog.at_level("INFO", logger="ask_data_bot"):
        ask(client)
    assert [post["text"] for post in client.posts] == [WORKING_ON_IT]
    assert client.uploads == []
    assert "kind=query" not in caplog.text


def test_graph_error_after_intake_gets_couldnt_answer():
    """If the graph fails after "working on it", it becomes the couldn't-answer reply."""
    client = FakeClient()
    ask(client, graph=BrokenGraph())
    assert [post["text"] for post in client.posts] == [WORKING_ON_IT]
    [update] = client.updates
    assert "couldn't answer" in update["text"]
    assert "q000test0001" in update["text"]
    assert client.uploads == []


def test_parse_allowlist():
    """Commas and spaces are handled, and empty values give an empty set."""
    assert parse_allowlist(None) == set()
    assert parse_allowlist("") == set()
    assert parse_allowlist(" C1, C2 ,,C3 ") == {"C1", "C2", "C3"}
