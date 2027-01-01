"""Tag a message as code, translate, math or rewrite, so each kind gets the right
coaching added to the system prompt. Pure patterns — no network, no AI, instant — so
even the free or offline model gives a better-shaped answer. A message that fits none
is ordinary chat, and the persona handles it.

Precision matters more than reach here: a wrong tag pushes a plain chat into the wrong
shape, while a missed one just falls back to normal chat. So the patterns are tight,
and when two fit, the most specific wins (code first)."""
import re

# A real coding request: a pasted block, a clear code noun, a named language, or
# "write a script/program/…". Kept away from everyday words so chat isn't mis-tagged.
_CODE = re.compile(r"""
    ``` |
    \b(?: code | function | regexp? | debug | traceback | stack\s*trace | compiler?
        | refactor | syntax\s+error | algorithm | sql\s+query | one[-\s]?liner
        | command\s+line | shell\s+command )\b |
    \b(?: python | javascript | typescript | java(?:script)? | kotlin | swift | rust
        | golang | c\+\+ | c\# | php | ruby | bash | powershell | html | css | sql )\b |
    \b(?:write|give\s+me|make|create)\s+(?:a|an|me|some)?\s*
        (?:script|program|class|method|function|query|regex) \b |
    \b(?:fix|debug|optimi[sz]e|refactor)\b [^.?!]*\bcode\b
    """, re.I | re.X)

_TRANSLATE = re.compile(r"\btranslate\b|\bhow (?:do|would) (?:you|i) say\b|"
                        r"\bin (?:french|spanish|german|hindi|japanese|chinese|italian|"
                        r"portuguese|arabic|russian|korean)\b", re.I)

_MATH = re.compile(r"\b(?:calculate|compute|solve for|what'?s the (?:sum|product|value))\b|"
                   r"\b\d[\d,.]*\s*[+\-*/x×÷^]\s*\d", re.I)

_REWRITE = re.compile(r"\b(?:rewrite|reword|rephrase|paraphrase|proof[\s-]?read)\b|"
                      r"\bfix (?:the )?(?:grammar|spelling|wording)\b|"
                      r"\bmake (?:this|it) (?:shorter|longer|formal|polite|clearer|friendlier)\b", re.I)

# Order is the priority when more than one fits.
_KINDS = (("code", _CODE), ("translate", _TRANSLATE), ("math", _MATH), ("rewrite", _REWRITE))

GUIDANCE = {
    "code": "The user is asking about code. Give correct, runnable code inside a fenced "
            "``` block tagged with the language, then at most two short sentences on how it "
            "works or how to run it. No filler and no apologies.",
    "translate": "Translate faithfully. Reply with only the translation, unless the user "
                 "asked you to explain it.",
    "math": "Work through it step by step, then put the final answer on its own line.",
    "rewrite": "Rewrite the user's text the way they asked. Reply with only the rewritten "
               "version, nothing before or after it.",
}


def classify(text) -> str:
    """The kind of help this message wants, or '' for ordinary chat."""
    if not isinstance(text, str):
        return ""
    return next((kind for kind, pattern in _KINDS if pattern.search(text)), "")


def guidance(text) -> str:
    """The sentence(s) to add to the system prompt for this message, or ''."""
    return GUIDANCE.get(classify(text), "")
