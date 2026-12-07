"""Refusals that carry a value, so the console can write the sentence in Arabic.

A refusal built from a value cannot be translated from a dictionary keyed on the English sentence:
"'{address}' is not an email address" is a different sentence for every address. A refusal of that
kind names itself instead. It carries a stable code and the values that filled it, and the API sends
both beside the English sentence it has always sent. The console writes the Arabic from the code, so
the sentence a person reads is built from a translation, not guessed from prose. A client that knows
only English keeps reading `error` and sees nothing new.

The code is a contract with `apps/console/src/refusals.json`, which is keyed on it. Renaming a code
means renaming its Arabic entry in the same commit: `tests/test_refusals.py` fails when a code the
API can send has no Arabic, when a template asks for a value the refusal does not carry, or when a
template is left with Latin prose in it.
"""


class Refusal(ValueError):
    """A ValueError that names itself, so the console never has to match on English prose."""

    def __init__(self, code, english, **values):
        super().__init__(english)
        self.code = code
        self.values = values

    def payload(self, **extra):
        """The three keys the API answers with: the sentence, its code, and its values."""
        return {"error": str(self), "error_code": self.code, "error_values": self.values, **extra}


def refused(code, english, **values):
    """The same three keys for a refusal written where it is answered instead of raised."""
    return {"error": english, "error_code": code, "error_values": values}


def error_body(exc, **extra):
    """What a caught ValueError answers. A plain ValueError keeps the answer it always had."""
    if isinstance(exc, Refusal):
        return exc.payload(**extra)
    return {"error": str(exc), **extra}
