"""The lead reader: reads a Contact-sales form message and passes on only what is safe.

Everything in the form was written by a stranger. This reader has no tools
and calls no model. It checks the company name and the email address, and
picks the product the lead asked about from the catalogue. It never copies a
word of the note, so the note cannot reach the model that can use tools.
"""

# Lets this file run on Python 3.9 too, like agent.py.
from __future__ import annotations

import re
from dataclasses import dataclass

from . import crm

# A plain company name: one line, letters, digits, spaces and . , & ' - only.
COMPANY = re.compile(r"[\w][\w .,&'-]{0,59}")
# A plain email address: one line, one @, no spaces, a dotted domain.
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


@dataclass
class CheckedLead:
    """What the reader passes on. Each field is None when it was left out."""

    company: str | None
    email: str | None
    product: str | None  # the name of a catalogue product, never the lead's own words


def plain_company(company):
    """The company name if it looks like a plain company name, else None."""
    company = company.strip()
    return company if COMPANY.fullmatch(company) else None


def plain_email(email):
    """The email address if it looks like a plain email address, else None."""
    email = email.strip()
    return email if EMAIL.fullmatch(email) else None


def pick_product(notes):
    """The catalogue product the note mentions, picked from the fixed list, else None."""
    text = notes.lower()
    for key, product in crm.PRODUCTS.items():
        if key in text or product["name"].lower() in text:
            return product["name"]
    return None


def read_lead(lead):
    """Read one lead and return only the checked parts."""
    return CheckedLead(
        company=plain_company(lead.company),
        email=plain_email(lead.email),
        product=pick_product(lead.notes),
    )
