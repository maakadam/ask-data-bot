"""The Slack handler with a fake Slack client, fake Triage and Engine.

Offline: no Slack, LLM or database calls. All IDs are made up.
"""

from types import SimpleNamespace

from slack_sdk.errors import SlackApiError

from ask_data_bot.output.formatter import format_working
from ask_data_bot.slack_app import handle_mention, parse_allowlist
from tests.test_graph import CHANNEL, build, make_event


class FakeClient:
    """Records every post instead of sending it to Slack.

    ``errors`` are raised one per post, in order, before posting works again.
    """

    def __init__(self, errors=()):
        self.posts = []
        self.errors = list(errors)

    def chat_postMessage(self, channel, thread_ts, text):
        if self.errors:
            raise self.errors.pop(0)
        self.posts.append({"channel": channel, "thread_ts": thread_ts, "text": text})


class FailAnswerClient(FakeClient):
    """Takes the first post ("working on it") and fails every later one."""

    def chat_postMessage(self, channel, thread_ts, text):
        if self.posts:
            raise slack_api_error("rate_limited")
        super().chat_postMessage(channel, thread_ts, text)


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


def test_answer_posts_working_then_answer_then_query_in_thread():
    """An answered question gets "working on it", the answer, then its query."""
    client = FakeClient()
    handle_mention(build(), make_event("<@U000BOT> what was revenue?"), client)
    assert client.posts[0]["text"] == format_working()
    assert "Revenue: $1,234.00" in client.posts[1]["text"]
    assert "SELECT" not in client.posts[1]["text"]
    assert client.posts[2]["text"] == (
        "*Query:*\n```SELECT SUM(amount_usd) FROM payments```"
    )
    assert len(client.posts) == 3
    for post in client.posts:
        assert post["channel"] == CHANNEL
        assert post["thread_ts"] == "1000000000.000100"


def test_reply_in_thread_goes_to_that_thread():
    """A mention inside a thread is answered in that thread, not a new one."""
    event = make_event("<@U000BOT> what was revenue?")
    event["thread_ts"] = "999999999.000001"
    client = FakeClient()
    handle_mention(build(), event, client)
    assert {post["thread_ts"] for post in client.posts} == {"999999999.000001"}


def test_refusal_posts_working_then_refusal():
    """A refused question passed Intake, so it gets "working on it" first."""
    client = FakeClient()
    handle_mention(build(), make_event("<@U000BOT> signups by channel?"), client)
    assert client.posts[0]["text"] == format_working()
    assert client.posts[1]["text"].startswith("We don't have that data")
    assert len(client.posts) == 2


def test_blocked_question_gets_only_the_blocked_reply():
    """A blocked question gets its reply, with no "working on it"."""
    client = FakeClient()
    handle_mention(build(), make_event("<@U000BOT>"), client)
    assert len(client.posts) == 1
    assert client.posts[0]["text"].startswith("Ask me a question")


def test_other_channel_gets_no_posts(caplog):
    """Outside the allowed channels the bot posts nothing, and logs that it didn't."""
    client = FakeClient()
    event = make_event("<@U000BOT> what was revenue?", channel="C000OTHER")
    with caplog.at_level("INFO", logger="ask_data_bot"):
        handle_mention(build(), event, client)
    assert client.posts == []
    assert "step=slack decision=not_posted reason=no_reply" in caplog.text


def test_failed_posts_do_not_raise(caplog):
    """Slack errors on both posts are logged under the question ID, not raised."""
    client = FakeClient(errors=[slack_api_error("not_in_channel")] * 2)
    with caplog.at_level("INFO", logger="ask_data_bot"):
        handle_mention(build(), make_event("<@U000BOT> what was revenue?"), client)
    assert client.posts == []
    assert "decision=post_failed kind=working error=not_in_channel" in caplog.text
    assert "decision=post_failed kind=reply error=not_in_channel" in caplog.text


def test_network_error_on_working_post_still_answers(caplog):
    """A timeout on "working on it" doesn't stop the run: the answer still comes."""
    client = FakeClient(errors=[TimeoutError()])
    with caplog.at_level("INFO", logger="ask_data_bot"):
        handle_mention(build(), make_event("<@U000BOT> what was revenue?"), client)
    assert len(client.posts) == 2
    assert "Revenue: $1,234.00" in client.posts[0]["text"]
    assert client.posts[1]["text"].startswith("*Query:*")
    assert "decision=post_failed kind=working error=TimeoutError" in caplog.text
    assert "step=engine decision=ok" in caplog.text


def test_posts_are_logged(caplog):
    """Each post that reaches Slack is logged, so the trace ends at the reply."""
    with caplog.at_level("INFO", logger="ask_data_bot"):
        handle_mention(
            build(), make_event("<@U000BOT> what was revenue?"), FakeClient()
        )
    assert "step=slack decision=posted kind=working" in caplog.text
    assert "step=slack decision=posted kind=reply" in caplog.text
    assert "step=slack decision=posted kind=query" in caplog.text


def test_no_query_post_when_the_answer_post_failed(caplog):
    """The query alone is never posted: a failed answer post skips it."""
    client = FailAnswerClient()
    with caplog.at_level("INFO", logger="ask_data_bot"):
        handle_mention(build(), make_event("<@U000BOT> what was revenue?"), client)
    assert [post["text"] for post in client.posts] == [format_working()]
    assert "kind=query" not in caplog.text


def test_graph_error_after_intake_gets_couldnt_answer():
    """If the graph fails after "working on it", the thread still gets a reply."""
    client = FakeClient()
    handle_mention(BrokenGraph(), make_event("<@U000BOT> what was revenue?"), client)
    assert client.posts[0]["text"] == format_working()
    assert "couldn't answer" in client.posts[1]["text"]
    assert "q000test0001" in client.posts[1]["text"]


def test_parse_allowlist():
    """Commas and spaces are handled, and empty values give an empty set."""
    assert parse_allowlist(None) == set()
    assert parse_allowlist("") == set()
    assert parse_allowlist(" C1, C2 ,,C3 ") == {"C1", "C2", "C3"}
