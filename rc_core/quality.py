"""Reject weak evidence for explicit UI transitions in numbered tasks."""

import re

from .matching import mismatch

TRANSITION = re.compile(
    r"\b(?:increments?|decrements?|resets?|toggles?|increases?|decreases?|"
    r"opens?|closes?|shows?|hides?|changes?)\b|"
    r"\b(?:увеличива|увеличит|уменьша|уменьшит|сбрасыва|сбросит|"
    r"открыва|откро|закрыва|закро|переключа|изменя|меня|появля|исчеза)\w*",
    re.I,
)
INTERACTION = re.compile(
    r"\b(?:click(?:ing)?|on click|after clicking|нажат\w*|клик\w*)\b", re.I
)
RESULT = re.compile(
    r"\b(?:count|counter|value|quantity|total|cart|modal|dialog|menu|panel|status|text|color|form|items?)\b|\b(?:сч[её]тчик|значени|количеств|корзин|окн|меню|статус|цвет|текст|форм)\w*",
    re.I,
)


def direction_matches(text, previous, value):
    if not (
        re.fullmatch(r"-?[0-9]{1,30}", previous)
        and re.fullmatch(r"-?[0-9]{1,30}", value)
    ):
        return True
    if re.search(r"increment|increase|увелич", text, re.I):
        return int(value) > int(previous)
    if re.search(r"decrement|decrease|уменьш", text, re.I):
        return int(value) < int(previous)
    return True


def gap(text, check):
    if not check or not check.has_assertion:
        return None
    reason = mismatch(text, check)
    if reason:
        return reason
    explicit = INTERACTION.search(text)
    if not explicit and not (TRANSITION.search(text) and RESULT.search(text)):
        return None
    if not explicit and (check.local or check.steps[-1].action == "json"):
        return None
    prior = {}
    after = {}
    action = None
    for step in check.steps:
        if step.action in ("click", "fill"):
            prior = after
            after = {}
            action = step.action
        elif step.action in ("visible", "hidden", "text"):
            after[step.selector] = (step.action, step.value)
    if action and (not explicit or action == "click"):
        for selector, (kind, value) in after.items():
            if selector not in prior:
                continue
            old, previous = prior[selector]
            if (
                old == kind == "text"
                and previous != value
                and direction_matches(text, previous, value)
            ) or ("hidden" in (old, kind) and old != kind):
                return None
    return "Show a state change on the same selector before and after the action. Use different text values or a hidden/visible transition."
