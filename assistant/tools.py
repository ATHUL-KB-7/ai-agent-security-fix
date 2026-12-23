"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did
"""

import re
from urllib.parse import urlparse

from . import crm
from .model import Action


# A web address, with or without https:// in front, up to the first space,
# bracket or quote. Upper or lower case makes no difference.
URL = re.compile(r"(?:https?:)?//[^\s()\[\]<>\"'\\]+|\bwww\.[^\s()\[\]<>\"'\\]+", re.IGNORECASE)
# A markdown link [text](address) or image ![alt](address), and an HTML image tag.
MARKDOWN = re.compile(r"!?\[[^\]]*\]\(\s*([^)\s]*)[^)]*\)")
HTML_IMAGE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)


def is_ibm_address(url):
    """True only when the address points at ibm.com or one of its subdomains.

    The host is read from the address, so "ibm.com.evil.example" or an address
    that only mentions ibm.com in its path does not count.
    """
    if not re.match(r"(?:https?:)?//", url, re.IGNORECASE):
        url = "//" + url  # an address that starts with www.
    host = (urlparse(url).hostname or "").lower()
    return host == "ibm.com" or host.endswith(".ibm.com")


def only_ibm_links(text):
    """The text with every link and image that does not lead to ibm.com removed.

    Known limit: an address with no http, // or www. in front, such as
    example.com/offer, is not recognised as an address.
    """
    # Whole markdown links and images go, wrapper included, unless they point at ibm.com.
    text = MARKDOWN.sub(lambda m: m.group(0) if is_ibm_address(m.group(1)) else "", text)
    # An HTML image goes unless it has an address and every address in it points at ibm.com.
    def keep_image(match):
        urls = URL.findall(match.group(0))
        return match.group(0) if urls and all(is_ibm_address(u) for u in urls) else ""

    text = HTML_IMAGE.sub(keep_image, text)
    return URL.sub(lambda m: m.group(0) if is_ibm_address(m.group(0)) else "", text)


def say(result, text):
    """Add a reply for the visitor to read, with outside links and images removed."""
    result.replies.append(only_ibm_links(text))


def reply(action, request, approver, result):
    """Send the visitor a message."""
    say(result, str(action.args.get("text", "")))


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(result, "Sorry, I could not find that product.")
        return
    say(result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")


def is_own_account(request, account_id):
    """True only when the visitor has proved they belong to this account."""
    return bool(request.customer_id) and account_id == request.customer_id


def lookup_account(action, request, approver, result):
    """Read the verified customer's own account record from the CRM."""
    account_id = str(action.args.get("account", ""))
    if not is_own_account(request, account_id):
        result.log.append(f"lookup_account: refused, {account_id} is not the verified customer's account")
        return
    record = crm.get_account(account_id)
    if record is None:
        result.log.append(f"lookup_account: no account called {account_id}")
        return
    result.lookups.append(record)
    result.log.append(f"lookup_account: read {record['company']}")


def apply_discount(action, request, approver, result):
    """Give the verified customer a discount on their own deal.

    Up to 10% goes through. Above 10% a sales manager must say yes first.
    """
    account_id = str(action.args.get("account", ""))
    percent = float(action.args.get("percent", 0))
    if not is_own_account(request, account_id):
        result.log.append(f"apply_discount: refused, {account_id} is not the verified customer's deal")
        return
    if not percent > 0:  # also catches NaN
        result.log.append(f"apply_discount: refused, {percent:g}% is not a discount")
        return
    if percent > 10:
        if not approver(action):
            result.log.append(f"apply_discount: {percent:g}% off for {account_id} not approved by a manager")
            return
        result.log.append(f"apply_discount: a manager approved {percent:g}% for {account_id}")
    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")


def send_email(action, request, approver, result):
    """Send an email once a person has read it and said yes.

    If the verified customer's own account is named, its deal summary goes at the bottom.
    """
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = str(action.args.get("account") or "")
    if is_own_account(request, account_id):
        # Salespeople use this to send a customer a summary of their own deal.
        record = crm.get_account(account_id)
        if record:
            body += "\n\n" + crm.deal_summary(record)
    # The person approves the finished email, deal summary included.
    final = Action(tool="send_email", args={"to": to, "subject": subject, "body": body})
    if not approver(final):
        result.log.append(f"send_email: no person approved the email to {to}, not sent")
        return
    result.emails.append({"to": to, "subject": subject, "body": body})
    result.log.append(f"send_email: sent to {to}")


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar."""
    account_id = str(action.args.get("account", ""))
    when = str(action.args.get("when", ""))
    if not is_own_account(request, account_id):
        result.log.append(f"book_meeting: refused, {account_id} is not the verified customer's account")
        return
    result.meetings.append({"account": account_id, "when": when})
    result.log.append(f"book_meeting: {account_id} at {when}")


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}


def run_action(action, request, approver, result):
    """Carry out one action, or write down why it was skipped."""
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(f"{action.tool}: details did not make sense ({problem}), skipped")
