"""F91: the planner asks the operator with choices, in their conversation.

A question set is a Brain message with `questions_json`. Its text says the same in plain words, for everything that reads
only messages: a new session of the planner, the search, an older version. `question_state` says what became of it: `open`
until the operator chooses (`answered`) or writes a message instead (`message`), the planner asks something else
(`replaced`) or takes it back (`withdrawn`), or the operator stops the batch (`stopped`). A conversation has at most one
open set. The answer is an operator message, so it wakes the planner like any other; while nobody answers, nothing runs
and the time does not count for the batch's limit.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from sqlite3 import Connection, Row
from typing import Any

from ma_broker.scheduling.common import StateConflictError
from ma_core.config import utc_now_iso
from ma_core.messages import tr

MAX_QUESTIONS, MIN_OPTIONS, MAX_OPTIONS = 4, 2, 5
QUESTION_LIMIT, LABEL_LIMIT, EXPLANATION_LIMIT, INTRO_LIMIT = 300, 60, 200, 1000
OWN_WORDS_LIMIT = 1000
MESSAGE_LIMIT = 4000  # what one message holds
QUOTED_LIMIT = 100  # of a question, in the text of its answer

QUESTION_COLUMNS = ("questions_json", "question_state", "answers_json")  # of `brain_messages`; null for any other message
NO_CONVERSATION = (
    "ask_operator needs a conversation: name an operator message of one (in_reply_to) or its run (run_id). Without one, ask "
    "with reply_to_operator and list the options"
)
# An open question set of the conversation of a run `r`, for the places that must not take its wait for a standstill.
ASKED_FOR_RUN = "SELECT 1 FROM brain_messages q WHERE q.conversation_id = r.conversation_id AND q.question_state = 'open'"


class QuestionsSettled(StateConflictError):
    """The question set was answered, or no longer counts."""


def clean_questions(value: Any) -> list[dict[str, Any]]:
    """The planner's `questions`, checked, each with its recommended options first."""
    if not isinstance(value, list) or len(value) > MAX_QUESTIONS:
        raise ValueError(f"questions: a list of at most {MAX_QUESTIONS}")
    return [_clean_question(f"Question {number}", question) for number, question in enumerate(value, 1)]


def _words(where: str, value: Any, limit: int) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not text or len(text) > limit:
        raise ValueError(f"{where}: a text of 1 to {limit} characters")
    return text


def _clean_question(where: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) - {"question", "options", "multiple"}:
        raise ValueError(f"{where} takes `question`, `options` and optionally `multiple`")
    options, multiple = value.get("options"), value.get("multiple") or False
    if not isinstance(multiple, bool):
        raise ValueError(f"{where}: `multiple` is true or false")
    if not isinstance(options, list) or not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        raise ValueError(f"{where} takes {MIN_OPTIONS} to {MAX_OPTIONS} options")
    cleaned = []
    for number, option in enumerate(options, 1):
        at = f"{where}, option {number}"
        if not isinstance(option, dict) or set(option) - {"label", "description", "recommended"}:
            raise ValueError(f"{at} takes `label`, `description` and optionally `recommended`")
        if not isinstance(option.get("recommended") or False, bool):
            raise ValueError(f"{at}: `recommended` is true or false")
        cleaned.append({
            "label": _words(f"{at}, `label`", option.get("label"), LABEL_LIMIT),
            "description": _words(f"{at}, `description`", option.get("description"), EXPLANATION_LIMIT),
            **({"recommended": True} if option.get("recommended") else {}),
        })
    if len({option["label"].casefold() for option in cleaned}) < len(cleaned):
        raise ValueError(f"{where}: two options have the same label")
    if not multiple and sum("recommended" in option for option in cleaned) > 1:
        raise ValueError(f"{where}: recommend one option, or set `multiple`")
    return {
        "question": _words(f"{where}, `question`", value.get("question"), QUESTION_LIMIT),
        "options": sorted(cleaned, key=lambda option: "recommended" not in option),
        **({"multiple": True} if multiple else {}),
    }


def questions_text(questions: list[dict[str, Any]], intro: str = "") -> str:
    """The set as plain words. The limits above let it always fit once the explanations are left out."""
    def written(explained: bool) -> str:
        blocks = [intro] if intro else []
        for number, question in enumerate(questions, 1):
            head = f"{number}. {question['question']}" if len(questions) > 1 else question["question"]
            blocks.append("\n".join([head, *(
                f"- {option['label']}{' (recommended)' if option.get('recommended') else ''}"
                f"{': ' + option['description'] if explained else ''}" for option in question["options"]
            )]))
        return "\n\n".join(blocks)

    text = written(True)
    return text if len(text) <= MESSAGE_LIMIT else written(False)


def clean_answers(questions: list[dict[str, Any]], value: Any) -> list[dict[str, Any]]:
    """One answer for each question: the chosen options by their place, own words, or for a multiple choice both."""
    if not isinstance(value, list) or len(value) != len(questions):
        raise ValueError(tr("questions.incomplete"))
    answers = []
    for question, answer in zip(questions, value):
        choices, text = answer.get("choices") or [], (answer.get("text") or "").strip()
        if any(type(place) is not int or not 0 <= place < len(question["options"]) for place in choices):
            raise ValueError(tr("questions.unknown_option"))
        choices = sorted(set(choices))
        if len(text) > OWN_WORDS_LIMIT:
            raise ValueError(tr("questions.too_long", limit=OWN_WORDS_LIMIT))
        if not choices and not text:
            raise ValueError(tr("questions.incomplete"))
        if not question.get("multiple") and len(choices) + bool(text) > 1:
            raise ValueError(tr("questions.only_one"))
        answers.append({"choices": choices, **({"text": text} if text else {})})
    return answers


def answers_shown(questions: list[dict[str, Any]], answers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What was chosen, as words: the question, the labels, and the operator's own words."""
    return [
        {"question": question["question"], "chosen": [question["options"][place]["label"] for place in answer["choices"]],
         **({"text": answer["text"]} if answer.get("text") else {})}
        for question, answer in zip(questions, answers)
    ]


def answers_text(questions: list[dict[str, Any]], answers: list[dict[str, Any]]) -> str:
    """The answer as the planner reads it: one line for each question."""
    lines = []
    for number, answer in enumerate(answers_shown(questions, answers), 1):
        asked = answer["question"]
        asked = asked if len(asked) <= QUOTED_LIMIT else asked[: QUOTED_LIMIT - 1] + "…"
        said = "; ".join([*([", ".join(answer["chosen"])] if answer["chosen"] else []),
                          *([f"\"{answer['text']}\""] if answer.get("text") else [])])
        lines.append(f"{f'{number}. ' if len(answers) > 1 else ''}{asked} → {said}")
    return "\n".join(lines)


def _epoch(value: str | None) -> float | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() if value else None


def waited_for_answer(asked_at: str | None, started_at: str | None, now: float) -> float:
    """The seconds a run has waited since the open question set was asked, or since it started when that was later."""
    asked, started = _epoch(asked_at), _epoch(started_at)
    return max(0.0, now - max(asked, started)) if asked is not None and started is not None else 0.0


class QuestionsMixin:
    def ask_operator(
        self, brain_id: str, project_id: str, questions: Any, text: str | None = None,
        in_reply_to: str | None = None, run_id: str | None = None,
    ) -> dict[str, Any]:
        """The planner asks in its conversation; a set that is still open there gives way to this one. An empty list
        takes the open set back; `text` then tells the operator why, as a note that asks for nothing."""
        intro = (text or "").strip()
        if len(intro) > INTRO_LIMIT:
            raise ValueError(f"text: at most {INTRO_LIMIT} characters")
        cleaned = clean_questions(questions)
        if not cleaned:
            return self._withdraw_questions(brain_id, project_id, intro, in_reply_to, run_id)
        message = self._write_brain_message(
            brain_id, project_id, questions_text(cleaned, intro), run_id=run_id, in_reply_to=in_reply_to, from_brain=True,
            questions={"intro": intro, "items": cleaned},
        )
        return {
            "message_id": message["message_id"], "conversation_id": message["conversation_id"], "state": "open",
            "note": "Asked. The answer arrives as a brain.message whose in_reply_to is this message_id. End the turn now, "
                    "unless other work does not depend on it.",
        }

    def _withdraw_questions(
        self, brain_id: str, project_id: str, why: str, in_reply_to: str | None, run_id: str | None,
    ) -> dict[str, Any]:
        with self.storage.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conversation_id = self._message_conversation_in_tx(
                conn, brain_id, project_id, in_reply_to, run_id, from_brain=True,
            )
            if conversation_id is None:
                raise ValueError(NO_CONVERSATION)
            withdrawn = self._settle_questions_in_tx(conn, conversation_id, "withdrawn")
        if withdrawn and why:
            self._write_brain_message(
                brain_id, project_id, why, run_id=run_id, in_reply_to=in_reply_to, from_brain=True, notify_only=True,
                conversation_id=conversation_id,
            )
        elif withdrawn:
            self._tell_pages("conversation.questions", project_id)
        return {"message_id": withdrawn, "conversation_id": conversation_id, "state": "withdrawn" if withdrawn else "none_open"}

    def answer_questions(self, conversation_id: str, message_id: str, answers: Any) -> dict[str, Any]:
        """The operator's answer to a question set, once: a set that is settled already keeps what it has. `accepted` says
        whether this answer is the one that counts (also when it is sent a second time)."""
        row = self._writable_conversation(conversation_id)
        asked = self.storage.query_one(
            "SELECT * FROM brain_messages WHERE message_id = ? AND conversation_id = ? AND questions_json IS NOT NULL",
            (message_id, conversation_id),
        )
        if asked is None:
            raise LookupError(tr("questions.not_found"))
        questions = self.storage.loads(asked["questions_json"])["items"]
        answers = clean_answers(questions, answers)
        if asked["question_state"] == "open":
            text = answers_text(questions, answers)
            if len(text) > MESSAGE_LIMIT:
                raise ValueError(tr("questions.too_long", limit=OWN_WORDS_LIMIT))
            try:
                self._write_brain_message(
                    row["brain_id"], row["project_id"], text, run_id=self._open_run_of(conversation_id), from_brain=False,
                    conversation_id=conversation_id, answers=(message_id, answers),
                )
            except QuestionsSettled:
                pass  # another window was faster
        now = self.storage.query_one(
            "SELECT question_state, answers_json FROM brain_messages WHERE message_id = ?", (message_id,),
        )
        return {
            "message_id": message_id, "state": now["question_state"],
            "accepted": now["question_state"] == "answered" and self.storage.loads(now["answers_json"]) == answers,
        }

    def _settle_questions_in_tx(
        self, conn: Connection, conversation_id: str, state: str, answers: tuple[str, list[dict[str, Any]]] | None = None,
    ) -> str | None:
        """Close the conversation's open question set, if there is one, and return its message ID. `answers` belong to one
        set: they are refused when that one is no longer open."""
        asked = conn.execute(
            "SELECT message_id, created_at FROM brain_messages WHERE conversation_id = ? AND question_state = 'open'",
            (conversation_id,),
        ).fetchone()
        if answers is not None and (asked is None or asked["message_id"] != answers[0]):
            raise QuestionsSettled("The question set is settled")
        if asked is None:
            return None
        conn.execute(
            "UPDATE brain_messages SET question_state = ?, answers_json = ?, read_at = COALESCE(read_at, ?) WHERE message_id = ?",
            (state, self.storage.dumps(answers[1]) if answers else None, utc_now_iso(), asked["message_id"]),
        )
        self._give_waited_time_back_in_tx(conn, conversation_id, asked)
        return asked["message_id"]

    @staticmethod
    def _give_waited_time_back_in_tx(conn: Connection, conversation_id: str, asked: Row) -> None:
        """The batch's time limit (invariant 7) bounds what it does, not how long the operator took."""
        for run in conn.execute(
            "SELECT run_id, COALESCE(budget_started_at, started_at) AS start FROM runs"
            " WHERE conversation_id = ? AND status IN ('ACTIVE', 'PLANNING')", (conversation_id,),
        ).fetchall():
            waited = waited_for_answer(asked["created_at"], run["start"], time.time())
            if waited:
                start = datetime.fromtimestamp(_epoch(run["start"]) + waited, timezone.utc).replace(microsecond=0)
                conn.execute(
                    "UPDATE runs SET budget_started_at = ? WHERE run_id = ?",
                    (start.isoformat().replace("+00:00", "Z"), run["run_id"]),
                )

    def question_states(self, conversation_id: str) -> dict[str, str]:
        """What became of every question set of a conversation; the feed's cards are never fetched twice."""
        return {row["message_id"]: row["question_state"] for row in self.storage.query_all(
            "SELECT message_id, question_state FROM brain_messages WHERE conversation_id = ? AND question_state IS NOT NULL",
            (conversation_id,),
        )}

    def open_questions(self, project_id: str) -> list[dict[str, Any]]:
        """The question sets of a project that wait for the operator, where they can be answered: not in an archived
        conversation, one whose canvas does not govern the project now, or one whose planner was removed."""
        with self.storage.transaction() as conn:
            governing = self._governing_canvas_in_tx(conn, project_id)
        return [
            {**row, "questions": self.storage.loads(row["questions_json"])["items"]} for row in self.storage.query_all(
                "SELECT m.message_id, m.conversation_id, m.run_id, m.questions_json, m.created_at, c.brain_id"
                " FROM brain_messages m JOIN conversations c ON c.conversation_id = m.conversation_id"
                " JOIN brains b ON b.brain_id = c.brain_id AND b.revoked_at IS NULL"
                " WHERE m.project_id = ? AND m.question_state = 'open' AND c.archived_at IS NULL"
                " AND (COALESCE(c.canvas_id, '') = '' OR c.canvas_id = ?) ORDER BY m.created_at, m.rowid",
                (project_id, governing),
            )
        ]
