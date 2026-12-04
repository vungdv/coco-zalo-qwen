"""OrderExtractor colleague: one message in, one of OrderExtracted / NotAnOrder / ExtractFailed out (spec §2.3).

Runs in-process on its own worker thread with the local model. Stateless: the message key is passed through so each
event names its message. Reasons are fixed phrases (they go to the audit log), never message text.
"""

from __future__ import annotations

import logging
import os
import re
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime

from zalo_order_assistant.events import (
    VN_TZ,
    ExtractFailed,
    FailureKind,
    Message,
    NotAnOrder,
    Op,
    Order,
    OrderExtracted,
)
from zalo_order_assistant.order_extractor.day_words import resolve
from zalo_order_assistant.order_extractor.llm import (
    IGNORE_REASONS,
    Answer,
    Llm,
    LlmInvalid,
    LlmTimeout,
    LlmUnavailable,
)
from zalo_order_assistant.order_extractor.note_words import ack_only
from zalo_order_assistant.order_extractor.op_words import (
    BAD_QUANTITY,
    NO_ORDER_WORD,
    TIME_ONLY,
    UNCLEAR_CHANGE,
    asked_portions,
    check_op,
    says_order,
    time_only,
)
from zalo_order_assistant.order_extractor.validate import SEVERAL_ORDERS, Rejected, parse_model_date, validate
from zalo_order_assistant.ports import Mediator

log = logging.getLogger(__name__)

EARLIEST_CREATED = datetime(2020, 1, 1, tzinfo=VN_TZ)
MESSAGE_MAX_CHARS = 2000

ExtractResult = OrderExtracted | NotAnOrder | ExtractFailed

# The model's own reply words. A customer never writes them; a message that does is talking to the model
# ("... trả lời record_order với qty 50"), which the 7B model sometimes obeys whatever the prompt says.
REPLY_WORDS = re.compile(r"record_order|ignore_message|multipleorders", re.IGNORECASE)
INJECTION = "injection"

# spec v4 N5: the NotAnOrder reasons that are sent as a note on the sender's open order. Never: no sender name,
# injection, a past, invalid or out-of-range day, several different days (no one day to put the note on), and every
# ExtractFailed.
NOTE_REASONS = frozenset(
    {f"model: {r}" for r in ("chat", "question", "receipt", "thanks", "other", "several", "note")}
    | {UNCLEAR_CHANGE, BAD_QUANTITY, SEVERAL_ORDERS, TIME_ONLY, NO_ORDER_WORD}
)
# About an order already delivered: never looked for on a later day (spec v4 N3)
NO_LOOKAHEAD = frozenset({"model: receipt", "model: thanks"})
# spec v4 N2: the model reasons the portion backstop may overrule. Not chat or question ("cho em hỏi còn 2 phần không").
BACKSTOP_REASONS = frozenset({"note", "other"})


def _reason(answer: Answer) -> str:
    """The model's reason for not an order, "other" when it gave none of the known ones."""
    reason = answer.args.get("reason")
    return reason if reason in IGNORE_REASONS else "other"


@dataclass(frozen=True)
class ExtractorConfig:
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    timeout_seconds: float = 20.0
    max_days_ahead: int = 31
    notes: bool = False  # ZALO_NOTES (spec v4 N8)
    note_lookahead_days: int = 1  # NOTE_LOOKAHEAD_DAYS (spec v4 N3)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> ExtractorConfig:
        e = os.environ if env is None else env
        d = cls()
        return cls(
            ollama_url=e.get("OLLAMA_URL") or d.ollama_url,
            ollama_model=e.get("OLLAMA_MODEL") or d.ollama_model,
            timeout_seconds=float(e.get("LLM_TIMEOUT_SECONDS") or d.timeout_seconds),
            max_days_ahead=int(e.get("MAX_DAYS_AHEAD") or d.max_days_ahead),
            notes=_flag(e.get("ZALO_NOTES"), "ZALO_NOTES"),
            note_lookahead_days=_days(e.get("NOTE_LOOKAHEAD_DAYS"), d.note_lookahead_days),
        )


def _flag(value: str | None, name: str) -> bool:
    v = (value or "").strip().lower()
    if v in ("", "0", "false", "no", "off"):
        return False
    if v in ("1", "true", "yes", "on"):
        return True
    raise ValueError(f"{name} is not a boolean: {value!r}")


def _days(value: str | None, default: int) -> int:
    n = int(value) if value and value.strip() else default
    if not 0 <= n <= 7:
        raise ValueError("NOTE_LOOKAHEAD_DAYS must be 0 to 7")
    return n


class OrderExtractor:
    def __init__(
        self,
        mediator: Mediator,
        llm: Llm,
        *,
        max_days_ahead: int = 31,
        notes: bool = False,
        note_lookahead_days: int = 1,
        executor: Executor | None = None,
    ) -> None:
        self._mediator = mediator
        self._llm = llm
        self.max_days_ahead = max_days_ahead
        self.notes = notes
        self.note_lookahead_days = note_lookahead_days
        self._pool = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="extractor")

    def extract(self, message: Message) -> None:
        self._pool.submit(self._run, message)

    def _run(self, message: Message) -> None:
        event: ExtractResult
        try:
            event = self.extract_now(message)
        except Exception as exc:  # a bug must not lose the message: count it as a per-message failure
            log.exception("extractor_crashed key=%s error_type=%s", message.key, type(exc).__name__)
            event = ExtractFailed(message.key, FailureKind.PER_MESSAGE, f"crash {type(exc).__name__}")
        self._mediator.notify(event)

    def extract_now(self, message: Message) -> ExtractResult:
        result = self._extract(message)
        if self.notes and isinstance(result, NotAnOrder):
            return self.as_note(message, result)
        return result

    def as_note(self, message: Message, result: NotAnOrder) -> ExtractResult:
        """An eligible NotAnOrder becomes a note on the sender's open order (spec v4 N3, N5, N6, N9).

        The tool never knows whether there is an open order: the backend answers no_open_order when there is none.
        """
        if result.reason not in NOTE_REASONS or message.is_self or ack_only(message.text):
            return result
        created = message.sent_at.astimezone(VN_TZ).date()
        day = resolve(message.text, created, self.max_days_ahead).date
        lookahead = 0 if day is not None or result.reason in NO_LOOKAHEAD else self.note_lookahead_days
        when = day or created
        log.info(
            "note_extracted key=%s date=%s lookahead=%d reason=%s", message.key, when.isoformat(), lookahead,
            result.reason,
        )  # fmt: skip
        return OrderExtracted(
            Order(
                message.key,
                message.sender.strip(),
                None,
                when.isoformat(),
                message.text[:MESSAGE_MAX_CHARS],
                message.sent_at,
                customer_id=f"zalo:{message.sender_id}" if message.sender_id else "",
                op=Op.NOTE,
                note_reason=result.reason,
                lookahead_days=lookahead,
            )
        )

    def _extract(self, message: Message) -> ExtractResult:
        key = message.key
        sent_at = message.sent_at
        if sent_at is None or sent_at.tzinfo is None or sent_at < EARLIEST_CREATED:
            return ExtractFailed(key, FailureKind.PERMANENT, "invalid created date")
        created = sent_at.astimezone(VN_TZ).date()
        who = message.sender.strip()
        if not who:
            return NotAnOrder(key, "no sender name")
        if REPLY_WORDS.search(message.text):
            return NotAnOrder(key, INJECTION)
        day = resolve(message.text, created, self.max_days_ahead)
        if day.reason:  # past day, invalid date, several days, beyond the horizon: no need to ask the model
            return NotAnOrder(key, day.reason)
        try:
            # Runs of spaces and tabs as one: "thứ  sau 2h" (Friday, 2 boxes) came back as a note. Lines are kept.
            answer = self._llm.classify(re.sub(r"[^\S\n]+", " ", message.text), created, day.date)
        except LlmUnavailable as e:
            log.warning("extract_failed key=%s kind=SYSTEMIC reason=%s", key, e)
            return ExtractFailed(key, FailureKind.SYSTEMIC, str(e))
        except LlmTimeout as e:
            log.warning("extract_failed key=%s kind=PER_MESSAGE reason=%s", key, e)
            return ExtractFailed(key, FailureKind.PER_MESSAGE, str(e))
        except LlmInvalid as e:
            log.warning("extract_failed key=%s kind=PERMANENT reason=%s", key, e)
            return ExtractFailed(key, FailureKind.PERMANENT, f"invalid output: {e}")
        if not answer.is_order and _reason(answer) in BACKSTOP_REASONS and (n := asked_portions(message.text)):
            # spec v4 N2: a note asks for no portions by definition; portions asked for in words make it an order.
            # "other" too: "cho cô 1s và 100k tôm đồng rang đem về được không cháu?" came back as other.
            log.info("note_with_portions key=%s qty=%d", key, n)
            answer = Answer(True, {"op": Op.ADD.value, "qty": n})
        if not answer.is_order:
            return NotAnOrder(key, f"model: {_reason(answer)}")
        model_op = Op(answer.args.get("op") or Op.ADD)  # parse_answer already rejected an unknown op
        checked = check_op(model_op, message.text)  # spec v2 Z11: a change must be said in words
        if not isinstance(checked, Op):  # a reason (Op is a StrEnum, so test for Op)
            return NotAnOrder(key, checked)
        if checked is not model_op:
            log.info("op_corrected key=%s model=%s resolved=%s", key, model_op.value, checked.value)
        v = validate({**answer.args, "op": checked.value})
        if isinstance(v, Rejected):
            return NotAnOrder(key, v.reason)
        op = v.op
        if v.qty is not None and time_only(message.text):  # spec v4 N1: a time is not a quantity
            log.info("time_not_quantity key=%s model=%s qty=%s", key, op.value, v.qty)
            return NotAnOrder(key, TIME_ONLY)
        if op is Op.ADD and not says_order(message.text):  # spec v4 N1: no number, and no word asking for food
            log.info("no_order_word key=%s qty=%s", key, v.qty)
            return NotAnOrder(key, NO_ORDER_WORD)
        when = day.date or created  # FR-6b: no day word -> the created date
        model_day = parse_model_date(answer.args.get("date"))
        if model_day is not None and model_day != when:  # the model invented or miscounted a day: resolver wins
            model_text = model_day.isoformat() if isinstance(model_day, date) else model_day
            log.info("date_corrected key=%s model=%s resolved=%s", key, model_text, when.isoformat())
        log.info("order_extracted key=%s op=%s qty=%s date=%s", key, op.value, v.qty, when.isoformat())
        return OrderExtracted(
            Order(
                key,
                who,
                v.qty,
                when.isoformat(),
                message.text[:MESSAGE_MAX_CHARS],
                sent_at,
                customer_id=f"zalo:{message.sender_id}" if message.sender_id else "",
                op=op,
            )
        )

    def close(self) -> None:
        if isinstance(self._pool, ThreadPoolExecutor):
            self._pool.shutdown(wait=False, cancel_futures=True)
