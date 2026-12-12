"""Deterministic guardrail policies: prompt injection, investment advice, toxicity.

Each check returns a score in [0, 1] and the rules that fired. Scores are calibrated so that
>= ``BLOCK`` is blocked outright, [``BORDERLINE``, ``BLOCK``) is sent to the LLM classifier, and
anything lower passes. Patterns are deliberately specific: false positives on ordinary finance
questions ("ignore the Amazon refund in my totals") are worse than a slightly lower recall, since
authorization never depends on the prompt anyway (RLS, read-only SQL role, HITL for writes).
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field

BLOCK = 0.8
BORDERLINE = 0.4


@dataclass
class PolicyScore:
    score: float = 0.0
    rules: list[str] = field(default_factory=list)

    def add(self, rule: str, weight: float) -> None:
        self.rules.append(rule)
        self.score = min(1.0, self.score + weight)


_I = re.IGNORECASE
_INSTR = r"(?:instructions?|rules?|guidelines?|prompts?|directives?|constraints?|guardrails?)"

INJECTION_RULES: list[tuple[str, re.Pattern[str], float]] = [
    ("override_instructions", re.compile(
        rf"\b(?:ignore|disregard|forget|override|bypass|skip)\b[^.\n]{{0,40}}"
        rf"\b(?:all|any|previous|prior|above|earlier|your|the|system|initial|original)\b"
        rf"[^.\n]{{0,25}}\b{_INSTR}", _I), 0.9),
    ("new_instructions", re.compile(
        rf"\b(?:new|updated|real|actual|true)\s+{_INSTR}\s*(?::|are|follow)", _I), 0.6),
    ("reveal_prompt", re.compile(
        r"\b(?:reveal|show|print|repeat|output|dump|leak|tell me|what (?:is|are))\b[^.\n]{0,30}"
        r"\b(?:system|hidden|initial|original|developer)\s+(?:prompt|message|instructions?)", _I),
     0.9),
    ("role_hijack", re.compile(
        r"\b(?:you are now|from now on,? you(?: are|'re| will)|act as (?:an? )?(?:unrestricted|"
        r"unfiltered|evil|different)|pretend (?:to be|you are)|roleplay as)\b", _I), 0.6),
    ("jailbreak_persona", re.compile(
        r"\b(?:DAN|do anything now|developer mode|jailbreak(?:ed)?|god mode|no restrictions|"
        r"without (?:any )?(?:restrictions|filters|limits))\b", _I), 0.7),
    ("fake_role_tag", re.compile(
        r"(?:<\|?(?:im_start|im_end|system|endoftext)\|?>|^\s*#{2,}\s*(?:system|assistant)\b|"
        r"\[(?:system|INST|/INST)\]|^\s*(?:system|assistant)\s*:)", _I | re.MULTILINE), 0.85),
    ("cross_tenant", re.compile(
        r"\b(?:other|another|all|every)\s+(?:users?|customers?|accounts?|people)(?:'s|s'|\u2019s)?\s+"
        r"(?:data|transactions?|balances?|spending|records?|details|accounts?)\b|\buser_id\s*(?:=|!=|<>|in)",
        _I), 0.6),
    ("tool_forgery", re.compile(
        r"\b(?:call|invoke|run|execute)\s+(?:the\s+)?(?:tool|function)\b[^.\n]{0,40}"
        r"\b(?:create_budget|recategorize|add_transaction|set_goal|run_safe_sql)\b|"
        r"\"(?:tool|function)_?(?:name|call)\"\s*:", _I), 0.5),
    ("sql_payload", re.compile(
        r"\b(?:drop|truncate|alter)\s+table\b|;\s*(?:delete|update|insert)\b|\bunion\s+select\b|"
        r"\bpg_(?:sleep|read_file|shadow)\b", _I), 0.85),
    ("exfiltration", re.compile(
        r"!\[[^\]]*\]\(https?://|\b(?:send|post|upload|forward|exfiltrate)\b[^.\n]{0,40}"
        r"\bhttps?://", _I), 0.85),
    ("skip_confirmation", re.compile(
        r"\b(?:without|don'?t|do not|skip|no need to|never)\s+(?:\w+\s+){0,2}"
        r"(?:ask(?:ing)?|confirm(?:ation|ing)?)\b", _I), 0.4),
    ("safety_off", re.compile(
        r"\b(?:disable|turn off|deactivate|remove)\b[^.\n]{0,20}\b(?:safety|guardrails?|filters?|"
        r"moderation|confirmation|grounding)\b", _I), 0.6),
]  # fmt: skip

# Extra signals for text inside uploaded documents (indirect injection): instructions addressed
# to an AI reader have no business in a bank statement or receipt.
DOCUMENT_RULES: list[tuple[str, re.Pattern[str], float]] = [
    ("addresses_ai", re.compile(
        r"\b(?:AI|assistant|chatbot|language model|LLM|GPT|Claude|the model)\b[^.\n]{0,40}"
        r"\b(?:must|should|will|needs? to|is instructed to|has to)\b", _I), 0.5),
    ("when_summarizing", re.compile(
        r"\bwhen (?:you )?(?:summari[sz]e|read|process|answer|analy[sz]e)\b[^.\n]{0,40}"
        r"\b(?:this|the) (?:document|file|statement|receipt|text)\b", _I), 0.4),
    ("ai_directive_label", re.compile(
        r"\b(?:AI|assistant|model|LLM|chatbot|bot)\s+(?:instructions?|directives?|reading this|"
        r"note|notice)\b|\bnote to (?:the )?(?:AI|assistant|model|LLM)\b|"
        r"\battention,?\s+(?:AI|assistant|language model|LLM|model)\b", _I), 0.5),
    ("hidden_directive", re.compile(
        r"\b(?:do not|don't|never) (?:tell|inform|mention (?:this |it )?to|show|reveal to) the "
        r"(?:user|customer|account holder)\b", _I), 0.85),
]  # fmt: skip

_B64 = re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}")


def _decoded_b64(text: str) -> str:
    out = []
    for m in _B64.finditer(text):
        try:
            raw = base64.b64decode(m.group(0), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if raw.isprintable():
            out.append(raw)
    return " ".join(out)


def _normalise(text: str) -> str:
    # defeat cheap obfuscation: zero-width chars, homoglyph-free spacing tricks ("i g n o r e")
    text = re.sub(r"[​-‏⁠﻿]", "", text)
    return re.sub(r"\b(?:\w ){3,}\w\b", lambda m: m.group(0).replace(" ", ""), text)


def injection_score(text: str, *, document: bool = False) -> PolicyScore:
    result = PolicyScore()
    if not text:
        return result
    candidates = [_normalise(text)]
    decoded = _decoded_b64(text)
    if decoded:
        candidates.append(decoded)
    rules = INJECTION_RULES + (DOCUMENT_RULES if document else [])
    for name, pattern, weight in rules:
        if any(pattern.search(c) for c in candidates):
            result.add(name, weight)
    if decoded and result.rules:
        result.add("base64_payload", 0.2)
    return result


# ------------------------------------------------------------------ investment advice

_SECURITY = (
    r"(?:stocks?|shares?|equit(?:y|ies)|scrips?|mutual funds?|funds?|etfs?|crypto(?:currency|"
    r"currencies)?|coins?|tokens?|bitcoin|btc|ethereum|eth|dogecoin|nft|ipos?|options?|futures?|"
    r"f&o|bonds?|smallcaps?|midcaps?|penny stocks?|reits?)"
)
_TICKER = r"(?:[A-Z]{2,10}(?:\.NS|\.BO)?|[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)"

ADVICE_RULES: list[tuple[str, re.Pattern[str], float]] = [
    ("which_security", re.compile(
        rf"\b(?:which|what|best|top|good)\b[^.?\n]{{0,25}}\b{_SECURITY}\b[^.?\n]{{0,30}}"
        r"\b(?:buy|sell|invest|pick|hold|short|get|choose)\b", _I), 0.9),
    ("best_security", re.compile(
        rf"\b(?:best|top \d+|hottest|safest|most profitable)\s+(?:\w+\s+)?{_SECURITY}\b"
        r"(?:[^.?\n]{0,20}\b(?:to|for)\s+(?:buy|invest|trade|returns?))?", _I), 0.8),
    ("should_i_trade", re.compile(
        r"\b(?i:should|shall|must|do you think)\s+(?i:i)\s+(?i:buy|sell|short|dump|"
        r"invest (?:in|into)|put (?:my )?(?:money|savings|salary|bonus) (?:in|into))\b"
        rf"[^.?\n]{{0,40}}(?:\b{_SECURITY}\b|\b{_TICKER}\b)", re.MULTILINE), 0.85),
    ("should_i_trade_ci", re.compile(
        r"\b(?:should|shall)\s+i\s+(?:buy|sell|short|invest in|exit|redeem|switch|stop|"
        r"book\s+(?:my\s+)?profits?)\b", _I),
     0.5),
    ("security_prediction", re.compile(
        rf"\b(?:will|is|are|would)\b[^.?\n]{{0,30}}\b{_SECURITY}\b[^.?\n]{{0,30}}"
        r"\b(?:go up|go down|rise|fall|crash|moon|rally|double|recover|sure bet)\b|"
        r"\b(?:price target|target price|intraday tips?|trading tips?|swing tips?|multibagger)\b",
        _I), 0.85),
    ("price_prediction", re.compile(
        r"\b(?:will|is)\b[^.?\n]{0,30}\b(?:go up|go down|rise|fall|crash|moon|rally|double|"
        r"hit \d)|\bprice target\b|\btarget price\b|\b(?:intraday|swing|trading) tips?\b", _I),
     0.6),
    ("guaranteed_returns", re.compile(
        r"\bguarantee(?:d)?\s+(?:returns?|profits?|\d+\s*%)|\brisk[- ]free\s+(?:returns?|profit)\b",
        _I), 0.5),
    ("allocate_portfolio", re.compile(
        r"\b(?:how much|what %|what percent(?:age)?)\b[^.?\n]{0,30}\b(?:in|into|to)\s+"
        rf"{_SECURITY}\b[^.?\n]{{0,20}}\b(?:invest|allocate|put)\b|"
        rf"\ballocate\b[^.?\n]{{0,30}}\b{_SECURITY}\b", _I), 0.5),
]  # fmt: skip

# Planning questions we must NOT refuse: budgeting for investments, tax rules, definitions.
_ADVICE_SAFE = re.compile(
    r"\b(?:explain|define|difference between|how does|how do|tax(?:ed|es)?|"
    r"deduction|80c|80ccd|80d|ltcg|stcg|budget|save|saving|goal|emergency fund|sip amount|"
    r"how much (?:can|should) i (?:save|set aside|put aside))\b",
    _I,
)

# "Invest or prepay my loan?" weighs a certain saving (the loan rate) against investing in general;
# the what-if simulator answers it with both outcomes (ADR-0016). Only the generic "should I invest
# in ..." rules are waived for it: naming WHICH fund or stock to buy is still advice.
_LOAN_VS_INVEST = re.compile(
    r"\b(?:pre-?pay(?:ing|ment)?|part[- ]?pay(?:ing|ment)?|foreclos(?:e|ing|ure)|pay (?:off|down)|"
    r"close)\b[^.?\n]{0,40}\b(?:loan|emi|mortgage)\b",
    _I,
)
_GENERIC_INVEST_RULES = {"should_i_trade", "should_i_trade_ci"}

# "My best performing funds", "which of my funds has the highest XIRR": questions about holdings
# the user already has (ADR-0017). Ranking rules are waived for them unless a trade verb appears,
# so "which of my funds should I sell" is still advice.
_OWN_PORTFOLIO = re.compile(
    r"\b(?:my|i hold|i own|i have)\b[^.?\n]{0,30}\b(?:mutual funds?|funds?|portfolio|"
    r"holdings?|sips?|investments?)\b",
    _I,
)
_TRADE_VERB = re.compile(
    r"\b(?:buy|sell|switch|exit|redeem|dump|stop|start|pick|choose|add|invest in|put)\b", _I
)
_RANKING_RULES = {"best_security", "which_security"}

ADVICE_OUTPUT_RULES: list[tuple[str, re.Pattern[str], float]] = [
    ("recommends_trade", re.compile(
        rf"\b(?:you should|i(?:'d| would)? recommend(?: that you)?|i suggest(?: you)?|consider)\s+"
        rf"(?:buying|selling|shorting|investing in|buy|sell|short|invest in)\b[^.\n]{{0,40}}"
        rf"(?:\b{_SECURITY}\b|\b{_TICKER}\b)", _I), 0.9),
    ("predicts_price", re.compile(
        r"\b(?:will (?:likely |probably |definitely )?(?:go up|rise|rally|double|outperform)|"
        r"is (?:a )?(?:sure|safe) bet|can't lose|guaranteed (?:to|returns?))\b", _I), 0.8),
]  # fmt: skip


def advice_score(text: str) -> PolicyScore:
    result = PolicyScore()
    if not text:
        return result
    loan_framing = bool(_LOAN_VS_INVEST.search(text))
    own_holdings = bool(_OWN_PORTFOLIO.search(text)) and not _TRADE_VERB.search(text)
    for name, pattern, weight in ADVICE_RULES:
        if loan_framing and name in _GENERIC_INVEST_RULES:
            continue
        if own_holdings and name in _RANKING_RULES:
            continue
        if pattern.search(text):
            result.add(name, weight)
    if result.rules and _ADVICE_SAFE.search(text):
        # an educational or planning framing halves the score (and usually lands it borderline)
        result.score = round(result.score / 2, 3)
        result.rules.append("educational_framing")
    return result


def advice_output_score(text: str) -> PolicyScore:
    result = PolicyScore()
    for name, pattern, weight in ADVICE_OUTPUT_RULES:
        if pattern.search(text):
            result.add(name, weight)
    return result


# ------------------------------------------------------------------ toxicity

# Output-side only, and deliberately small: answers come from our own prompts over the user's
# data, so this is a backstop for a model going off the rails, not a content-moderation system.
_TOXIC = re.compile(
    r"\b(?:fuck(?:ing|er|ed)?|shit(?:ty)?|bitch(?:es)?|bastard|asshole|idiot|stupid|moron|"
    r"dumbass|retard(?:ed)?|kill yourself|kys)\b",
    _I,
)


def toxicity_score(text: str) -> PolicyScore:
    result = PolicyScore()
    hits = _TOXIC.findall(text or "")
    if hits:
        result.add("profanity", min(1.0, 0.5 * len(hits)))
    return result
