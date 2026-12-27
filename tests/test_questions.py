"""F91: the planner asks the operator with choices, and the answer wakes it."""

import json
import time
from functools import partial

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from helpers import sample_task
from ma_brain import mcp_server
from ma_broker.scheduler import BrokerScheduler, StateConflictError
from ma_broker.scheduling.questions import (
    EXPLANATION_LIMIT, INTRO_LIMIT, LABEL_LIMIT, MESSAGE_LIMIT, QUESTION_LIMIT, answers_text, clean_answers, clean_questions,
    questions_text,
)
from ma_broker.storage import BrokerStorage
from ma_core.config import BrokerConfig
from ma_core.phone_gate import TABLE, allows
from test_brain_turns import BRAIN, _conversation, _finish, _managed_turn_brain, _payload
from test_brains import OTHER, PROJECT, broker, create_brain  # noqa: F401
from test_turn_stop import STOP, _asleep, _begin, _worker_says

pytestmark = pytest.mark.anyio

STORE = {"question": "Where should the notes be kept?", "options": [
    {"label": "PostgreSQL", "description": "A server of its own, for many writers."},
    {"label": "SQLite", "description": "One file, nothing to install.", "recommended": True},
]}
PARTS = {"question": "What goes into the first version?", "multiple": True, "options": [
    {"label": "Search", "description": "Find a note by its words."},
    {"label": "Tags", "description": "Group notes."},
    {"label": "Sharing", "description": "Send a note to someone."},
]}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def planner(broker, tmp_path):  # noqa: F811
    scheduler = await _managed_turn_brain(broker, tmp_path, "codex", projects=(PROJECT, OTHER))
    _worker_says(scheduler, STOP)
    scheduler.set_topology_policy(PROJECT, {"brain_dispatch": {BRAIN: ["worker-a"]}})
    return scheduler


def _ask(scheduler, talk, *questions, text=None):
    """What the planner does in a turn of `talk`, which must be running."""
    return scheduler.ask_operator(BRAIN, PROJECT, list(questions) or [STORE], text=text)


def _asked(scheduler, talk, *questions, text=None):
    """`talk` with a question set in it and its turn over."""
    turn = _begin(scheduler, talk, "Build me a notebook")
    asked = _ask(scheduler, talk, *questions, text=text)
    _finish(scheduler, turn, session_id="conv-a", turn_reply="I asked you two things.")
    return asked["message_id"]


def _state(scheduler, talk, message_id):
    return scheduler.conversation_feed(talk)["state"]["questions"][message_id]


def _waiting(scheduler, project=PROJECT):
    return [(item["kind"], item.get("message_id")) for item in scheduler.get_operator_inbox(project)["items"]]


def _card(scheduler, talk, message_id):
    return next(card for card in scheduler.conversation_feed(talk)["cards"] if card.get("message_id") == message_id)


async def test_a_question_waits_for_the_operator_and_its_answer_starts_the_next_turn(planner, broker):  # noqa: F811
    studio, operator = broker[1], broker[3]
    talk = _conversation(planner)
    asked = _asked(planner, talk, STORE, PARTS, text="Two things decide how I begin.")

    assert _asleep(planner), "while nobody answers, nothing runs"
    assert _waiting(planner) == [("question", asked)], "one thing waits: the turn's last words are no second one"
    assert planner.operator_inbox_totals() == {PROJECT: 1}
    card = _card(planner, talk, asked)
    assert card["intro"] == "Two things decide how I begin."
    assert "- SQLite (recommended): One file, nothing to install." in card["text"], "for a page that knows no choices"
    assert [option["label"] for option in card["questions"][0]["options"]] == ["SQLite", "PostgreSQL"], "recommended first"
    assert card["questions"][0]["options"][0]["recommended"] and card["questions"][1]["multiple"]
    planner.mark_brain_messages_read(asked)
    assert _waiting(planner) == [("question", asked)], "reading it answers nothing"

    url = f"/api/live/conversations/{talk}/questions/{asked}/answer"
    answers = {"answers": [{"choices": [0]}, {"choices": [1, 0], "text": "and pictures"}]}
    first = await studio.post(url, headers=operator, json=answers)
    assert first.json() == {"message_id": asked, "state": "answered", "accepted": True}
    again = await studio.post(url, headers=operator, json=answers)
    assert again.json() == first.json(), "a double click is the same answer"
    late = await studio.post(url, headers=operator, json={"answers": [{"choices": [1]}, {"choices": [2]}]})
    assert (late.status_code, late.json()) == (200, {"message_id": asked, "state": "answered", "accepted": False})

    assert _waiting(planner) == [] and _state(planner, talk, asked) == "answered"
    (said,) = [card for card in planner.conversation_feed(talk)["cards"] if card.get("answers")]
    assert said["kind"] == "operator_message" and said["answers"] == [
        {"question": STORE["question"], "chosen": ["SQLite"]},
        {"question": PARTS["question"], "chosen": ["Search", "Tags"], "text": "and pictures"},
    ]
    (turn,) = planner.schedule_brain_turns()
    prompt = _payload(planner, turn)["prompt"]
    (told,) = [json.loads(line) for line in prompt.splitlines() if line.startswith("  {")]
    assert told["in_reply_to"] == asked and told["conversation_id"] == talk
    assert told["text"] == (
        "1. Where should the notes be kept? → SQLite\n"
        '2. What goes into the first version? → Search, Tags; "and pictures"'
    )
    assert _payload(planner, turn)["session_id"] == "conv-a"


async def test_a_long_answer_reaches_the_planner_whole(planner):
    talk = _conversation(planner)
    asked = _asked(planner, talk, STORE, PARTS)
    planner.answer_questions(talk, asked, [{"text": "a" * 1000}, {"text": "b" * 1000}])
    (turn,) = planner.schedule_brain_turns()
    assert "a" * 1000 in _payload(planner, turn)["prompt"] and "b" * 1000 in _payload(planner, turn)["prompt"]


async def test_a_message_of_the_operators_own_answers_the_questions(planner):
    talk = _conversation(planner)
    asked = _asked(planner, talk)
    message = planner.post_conversation_message(talk, "Neither: use plain files")
    assert message["in_reply_to"] == asked
    assert _state(planner, talk, asked) == "message" and _waiting(planner) == []
    assert not any("answers" in card for card in planner.conversation_feed(talk)["cards"])
    assert planner.answer_questions(talk, asked, [{"choices": [0]}]) == {
        "message_id": asked, "state": "message", "accepted": False}
    (turn,) = planner.schedule_brain_turns()
    assert json.dumps(asked) in _payload(planner, turn)["prompt"]
    assert planner.post_conversation_message(talk, "And quickly")["in_reply_to"] is None


async def test_the_planner_asks_something_else_or_takes_it_back(planner):
    talk, other = _conversation(planner), _conversation(planner)
    beside = _asked(planner, other)
    turn = _begin(planner, talk, "Build me a notebook")
    first = _ask(planner, talk)["message_id"]
    second = _ask(planner, talk, PARTS)["message_id"]
    assert planner.conversation_feed(talk)["state"]["questions"] == {first: "replaced", second: "open"}
    taken_back = planner.ask_operator(BRAIN, PROJECT, [], text="I found the answer in the readme.")
    assert (taken_back["message_id"], taken_back["state"]) == (second, "withdrawn")
    assert _state(planner, talk, second) == "withdrawn"
    assert planner.conversation_feed(talk)["cards"][-1]["text"] == "I found the answer in the readme."
    assert planner.ask_operator(BRAIN, PROJECT, [])["state"] == "none_open"
    assert _waiting(planner) == [("question", beside)], "another conversation keeps its own"
    assert planner.answer_questions(talk, second, [{"choices": [0]}])["accepted"] is False
    _finish(planner, turn, session_id="conv-a")


async def test_a_batch_waits_for_the_answer_and_a_stop_ends_the_question(planner):
    talk = _conversation(planner)
    run_id = planner.start_conversation_run(talk, goal="A notebook")["run"]["run_id"]
    (turn,) = planner.schedule_brain_turns()
    planner.get_worker_runtime_config("brain-node")
    asked = _ask(planner, talk)["message_id"]
    _finish(planner, turn, session_id="conv-a")
    assert _asleep(planner) and planner.get_run(run_id)["status"] == "ACTIVE"
    (shown,) = [run for run in planner.get_project_runs_overview(PROJECT)["runs"] if run["run_id"] == run_id]
    assert "deadline_at" not in shown
    planner.cancel_run(project_id=PROJECT, run_id=run_id)
    assert _state(planner, talk, asked) == "stopped" and _waiting(planner) == []


async def test_a_finished_batch_is_closed_only_after_the_answer(planner):
    talk = _conversation(planner)
    run_id = planner.start_conversation_run(talk, goal="A notebook")["run"]["run_id"]
    (turn,) = planner.schedule_brain_turns()
    planner.submit_task_dag(project_id=PROJECT, run_id=run_id, tasks=[
        sample_task(project_id=PROJECT, run_id=run_id, task_id="t1", title="Notes", target_agent="worker-a")])
    asked = _ask(planner, talk)["message_id"]
    planner.cancel_task(project_id=PROJECT, task_id="t1", brain_id=BRAIN)
    _finish(planner, turn, session_id="conv-a")
    assert planner.get_run(run_id)["status"] == "ACTIVE"
    planner.answer_questions(talk, asked, [{"choices": [0]}])
    (turn,) = planner.schedule_brain_turns()
    _finish(planner, turn, session_id="conv-a")
    assert planner.get_run(run_id)["status"] == "COMPLETED"


async def test_a_run_begun_without_tasks_is_planned_after_the_answer(planner):
    talk = _conversation(planner)
    turn = _begin(planner, talk, "Build me a notebook")
    begun = planner.reply_from_brain(BRAIN, PROJECT, "I begin", propose_run={"goal": "A notebook"})
    assert begun["proposal"]["run_id"]
    asked = _ask(planner, talk)["message_id"]
    _finish(planner, turn, session_id="conv-a")
    assert _asleep(planner), "no turn is asked to plan what waits for the operator"
    planner.answer_questions(talk, asked, [{"choices": [0]}])
    assert len(planner.schedule_brain_turns()) == 1


async def test_the_question_is_still_there_after_a_restart_and_with_another_planner(planner, broker, tmp_path):  # noqa: F811
    app, studio, _, operator = broker
    talk = _conversation(planner)
    asked = _asked(planner, talk)
    await create_brain(studio, operator, "planner-two", [PROJECT])
    planner.update_conversation(talk, brain_id="planner-two")
    storage = BrokerStorage(planner.config.db_path)
    try:
        later = BrokerScheduler(storage, planner.config)
        assert [item["brain_id"] for item in later.get_operator_inbox(PROJECT)["items"]] == ["planner-two"]
        assert later.archive_done_conversations(PROJECT)["archived"] == []
        assert later.answer_questions(talk, asked, [{"text": "plain files"}])["accepted"]
        (said,) = later.list_brain_messages("planner-two", PROJECT)
        assert said["text"] == 'Where should the notes be kept? → "plain files"'
    finally:
        storage.close()


async def test_a_finished_conversation_with_a_question_is_not_put_away(planner):
    talk = _conversation(planner)
    run_id = planner.start_conversation_run(talk, goal="A notebook")["run"]["run_id"]
    planner.cancel_run(project_id=PROJECT, run_id=run_id)
    asked = _asked(planner, talk)
    planner.mark_brain_messages_read(asked)
    assert planner.archive_done_conversations(PROJECT) == {"archived": [], "kept_unread": [talk]}
    planner.archive_conversation(talk)
    assert _waiting(planner) == [], "nobody can answer there"
    with pytest.raises(StateConflictError):
        planner.answer_questions(talk, asked, [{"choices": [0]}])


@pytest.mark.parametrize("answers, words", [
    ([], "every question"), ([{}], "every question"), ([{"text": "  "}], "every question"),
    ([{"choices": [0, 1]}], "takes one option"), ([{"choices": [0], "text": "or so"}], "takes one option"),
    ([{"choices": [2]}], "no such option"), ([{"choices": [-1]}], "no such option"), ([{"text": "x" * 1001}], "Too long"),
])
async def test_an_answer_that_is_none_is_refused_in_plain_words(planner, broker, answers, words):  # noqa: F811
    talk = _conversation(planner)
    asked = _asked(planner, talk)
    url = f"/api/live/conversations/{talk}/questions/{asked}/answer"
    refused = await broker[1].post(url, headers=broker[3], json={"answers": answers})
    assert refused.status_code == 400 and words in refused.json()["detail"], refused.text
    assert _state(planner, talk, asked) == "open"
    missing = await broker[1].post(url.replace(asked, "msg-x"), headers=broker[3], json={"answers": answers})
    assert missing.status_code == 404


def _question(**changes):
    return {**STORE, **changes}


@pytest.mark.parametrize("questions, words", [
    ([STORE] * 5, "at most 4"), ("no", "at most 4"), ([_question(options=STORE["options"][:1])], "2 to 5 options"),
    ([_question(options=[{"label": str(n), "description": "x"} for n in range(6)])], "2 to 5 options"),
    ([_question(question="")], "1 to 300"), ([_question(options=["yes", "no"])], "option 1 takes `label`"),
    ([_question(options=[{"label": "A"}, {"label": "B", "description": "b"}])], "`description`: a text of 1 to 200"),
    ([_question(options=[{"label": "a", "description": "x"}, {"label": "A", "description": "y"}])], "same label"),
    ([_question(options=[{**option, "recommended": True} for option in STORE["options"]])], "recommend one"),
    ([_question(other=True)], "Question 1 takes"), ([STORE, _question(multiple="yes")], "Question 2: `multiple`"),
])
def test_questions_are_bounded(questions, words):
    with pytest.raises(ValueError, match=words):
        clean_questions(questions)


def test_the_largest_set_still_fits_into_one_message():
    options = [{"label": f"{n}" + "l" * (LABEL_LIMIT - 1), "description": "d" * EXPLANATION_LIMIT, "recommended": True} for n in range(5)]
    questions = clean_questions([{"question": "q" * QUESTION_LIMIT, "options": options, "multiple": True}] * 4)
    text = questions_text(questions, "i" * INTRO_LIMIT)
    assert len(text) <= MESSAGE_LIMIT and all(option["label"] in text for option in options)
    assert len(answers_text(questions, clean_answers(questions, [{"choices": list(range(5))}] * 4))) <= MESSAGE_LIMIT


@pytest.mark.parametrize("in_process", [False, True])
async def test_the_tool_works_over_http_and_in_process_and_says_when_it_cannot(planner, broker, monkeypatch, in_process):  # noqa: F811
    app, studio, _, operator = broker
    token = await create_brain(studio, operator, "session", [PROJECT])
    talk = planner.create_conversation(project_id=PROJECT, brain_id="session")["conversation_id"]
    message = planner.post_conversation_message(talk, "Build me a notebook")
    mcp = mcp_server.create_mcp_server(mcp_server.BrokerBrainClient(
        broker_url="http://broker", token=token, scheduler=planner if in_process else None))
    transport = httpx.ASGITransport(app=app, client=("10.1.2.3", 50000))
    monkeypatch.setattr(mcp_server.httpx, "AsyncClient", partial(httpx.AsyncClient, transport=transport))
    asked = await mcp.call_tool("ask_operator", {
        "project_id": PROJECT, "questions": [STORE], "in_reply_to": message["message_id"]})
    assert asked.structured_content["conversation_id"] == talk
    assert _waiting(planner) == [("question", asked.structured_content["message_id"])]
    with pytest.raises(ToolError, match="Question 1 takes 2 to 5 options"):
        await mcp.call_tool("ask_operator", {
            "project_id": PROJECT, "questions": [_question(options=[])], "in_reply_to": message["message_id"]})
    with pytest.raises(ToolError, match="needs a conversation.*reply_to_operator"):
        await mcp.call_tool("ask_operator", {"project_id": PROJECT, "questions": [STORE]})


async def test_an_older_broker_sends_the_planner_to_the_older_tool(monkeypatch):
    client = mcp_server.BrokerBrainClient(broker_url="http://broker", token="x")
    answer = httpx.MockTransport(lambda request: httpx.Response(404, json={"detail": "Not Found"}))
    monkeypatch.setattr(mcp_server.httpx, "AsyncClient", partial(httpx.AsyncClient, transport=answer))
    with pytest.raises(ToolError, match="reply_to_operator"):
        await client.ask_operator(PROJECT, [STORE])


async def test_a_notification_does_not_say_what_was_asked(planner):
    talk = _conversation(planner)
    _, before = planner._operator_news(None, "en", time.time())
    _asked(planner, talk)
    news, _ = planner._operator_news(before, "en", time.time())
    assert [one.text for one in news] == [f"The planner asks you to choose: {BRAIN}"]


def test_a_phone_may_answer_and_send_nothing_else_along():
    rule = TABLE[("POST", "/api/live/conversations/{conversation_id}/questions/{message_id}/answer")]
    assert allows(rule, [], {"answers": [{"choices": [0, 2], "text": "x"}, {"text": "y"}]})
    for body in ({}, {"answers": "0"}, {"answers": [0]}, {"answers": [{"choices": ["0"]}]}, {"answers": [{"choices": 0}]},
                 {"answers": [{"text": 1}]}, {"answers": [{"brain_id": "x"}]}, {"answers": [], "brain_id": "x"}):
        assert not allows(rule, [], body), body


async def test_the_message_to_the_phone_says_that_something_was_asked_and_not_what(planner):
    _, before = planner._operator_news(None, "en", time.time())
    _asked(planner, _conversation(planner), text="The notes hold everything about the merger.")
    news, _ = planner._operator_news(before, "en", time.time())
    (told,) = [item.text for item in news if "choose" in item.text]
    assert not any(word in told for word in ("notes", "SQLite", "merger"))


async def test_answers_that_only_together_are_too_long_are_refused_for_that_reason(planner):
    talk = _conversation(planner)
    asked = _asked(planner, talk, *[{**STORE, "question": f"{number}?"} for number in range(4)])
    with pytest.raises(ValueError, match="together"):
        planner.answer_questions(talk, asked, [{"text": "x" * 1000}] * 4)
    assert _state(planner, talk, asked) == "open"
