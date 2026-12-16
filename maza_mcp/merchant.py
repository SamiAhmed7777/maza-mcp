"""MazaPay invoice client. The merchant credential only travels to the configured bridge."""
import json
import re
import time
from decimal import Decimal

from . import http
from .registry import schema, tool

ID = {"type": "string", "pattern": "^[A-Za-z0-9_-]{22}$", "maxLength": 22}
AMOUNT = {"type": "string", "pattern": "^[0-9]{1,12}([.][0-9]{1,2})?$", "maxLength": 15}
REFERENCE = {"type": "string", "pattern": "^[A-Za-z0-9_.:-]{1,100}$", "maxLength": 100}


def _request(server, invoice_id=None, body=None, timeout=8):
    from .tools import fail

    url = server.config.merchant_url.rstrip("/")
    mode = "mock" if server.simulated else "rpc"
    path = "/merchant/invoices"
    if invoice_id:
        path += "/" + invoice_id
    if body:
        body["chain_mode"] = mode
    headers = {"Authorization": "Bearer " + server.config.merchant_token, "Content-Type": "application/json"}
    try:
        ok, status, raw, _ = http.fetch(url + path, timeout, headers=headers,
                                        data=json.dumps(body).encode() if body else None, max_bytes=16384)
        if not ok:
            if status == 409:
                fail("invoice_conflict", "Check the reference, invoice terms and bridge mode before retrying.")
            if status in (400, 401, 403, 404):
                fail("invoice_refused", "MazaPay refused the invoice request (HTTP %s)." % status)
            raise ValueError()
        item = json.loads(raw)
        link = item["link_id"]
        amount = item["usd_amount"]
        if (item["chain_mode"] != mode or not re.fullmatch(ID["pattern"], link)
                or (invoice_id and link != invoice_id) or not re.fullmatch(AMOUNT["pattern"], amount)
                or Decimal(amount) <= 0 or (body and Decimal(body["usd_amount"]) != Decimal(amount))):
            raise ValueError()
        state, order = item["status"], item["order_status"]
        depth, required = item["confirmations"], item["confirmations_required"]
        if (state not in ("active", "paid", "expired", "deactivated")
                or order not in (None, "awaiting", "paid", "settled", "expired", "late_paid", "refunded")
                or type(depth) is not int or depth < 0 or type(required) is not int or required < 1
                or type(item["paid"]) is not bool):
            raise ValueError()
        paid = state == "paid" and order in ("paid", "settled") and depth >= required
        if paid != item["paid"]:
            raise ValueError()
        if paid:
            outcome = "paid"
        elif state != "active":
            outcome = "review" if order in ("paid", "settled", "late_paid") else state
        else:
            outcome = order or "open"
            if outcome in ("paid", "settled", "late_paid"):
                outcome = "review"
        return {"invoice_id": link, "payment_url": url + "/pay/" + link, "usd_amount": amount,
                "status": outcome, "paid": paid, "confirmations": depth,
                "confirmations_required": required, "chain_mode": mode}
    except (TypeError, KeyError, ValueError, OSError, AttributeError):
        fail("invoice_unavailable", "No verified MazaPay response. Recheck status or retry creation with "
             "the same idempotency key. Never assume payment.")


@tool("create_invoice", "merchant", "Create a hosted MAZA invoice",
      "Create a USD invoice payable in MAZA. Use a unique, stable reference per sale. Reuse it on retries. "
      "The note is public. Return payment_url to the caller. The buyer locks a quote at checkout.",
      schema({"usd_amount": AMOUNT, "idempotency_key": REFERENCE, "note": {"type": "string", "maxLength": 200}},
             ["usd_amount", "idempotency_key"]), read_only=False)
def create_invoice(server, args):
    from .tools import fail
    if Decimal(args["usd_amount"]) <= 0:
        fail("invalid_argument", "Invoice amount must be positive.")
    return _request(server, body={"usd_amount": args["usd_amount"], "memo": args.get("note", ""),
                                  "idempotency_key": args["idempotency_key"]})


@tool("get_invoice", "merchant", "Check a MAZA invoice",
      "Look up a MazaPay invoice. Only paid=true in non-simulated mode indicates confirmed payment.",
      schema({"invoice_id": ID}, ["invoice_id"]))
def get_invoice(server, args):
    return _request(server, args["invoice_id"])


@tool("wait_for_invoice", "merchant", "Wait for MAZA payment",
      "Poll until payment, a terminal state or timeout. Returns the last status. No background job remains.",
      schema({"invoice_id": ID, "seconds": {"type": "integer", "minimum": 1, "maximum": 30}}, ["invoice_id"]))
def wait_for_invoice(server, args):
    end = time.monotonic() + args.get("seconds", 15)
    while True:
        result = _request(server, args["invoice_id"], timeout=max(.1, min(8, end - time.monotonic())))
        if result["status"] not in ("open", "awaiting"):
            return dict(result, timed_out=False)
        remaining = end - time.monotonic()
        if remaining <= 1:
            time.sleep(max(0, remaining))
            return dict(result, timed_out=True)
        time.sleep(min(2, remaining - .5))


def summary(env):
    result = env["result"]
    return "%sUSD %s invoice %s. %s" % ("SIMULATED " if env["simulated"] else "",
                                        result["usd_amount"], result["status"], result["payment_url"])
