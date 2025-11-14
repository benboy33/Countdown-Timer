from datetime import datetime, timedelta
import random
import uuid

try:
    import pandas as pd
except ImportError:  # pragma: no cover - fallback if pandas is unavailable
    pd = None


random.seed(2025)

# In-memory "database"
db = {
    "sellers": {},        # uid -> {stripeAccountId, email, createdAt}
    "listings": {},       # listingId -> {...}
    "orders": {},         # orderId -> {...}
    "downloadTokens": {}, # tokenId -> {...}
    "payouts": {}         # payoutId -> {...}
}

emails_sent = []  # Simulated email log


def print_rows(title, rows, empty_message="No data"):
    """Pretty-print rows either with pandas or a simple text table."""

    def _plain_text_table(records):
        if not records:
            return empty_message

        columns = sorted({key for record in records for key in record.keys()})
        widths = {
            col: max(len(str(col)), *(len(str(record.get(col, ""))) for record in records))
            for col in columns
        }

        def format_row(record):
            return " | ".join(f"{str(record.get(col, '')):<{widths[col]}}" for col in columns)

        header = " | ".join(f"{col:<{widths[col]}}" for col in columns)
        separator = "-+-".join("-" * widths[col] for col in columns)
        body = "\n".join(format_row(record) for record in records)
        return f"{header}\n{separator}\n{body}"

    print(f"=== {title} ===")
    if not rows:
        print(empty_message)
        return

    if pd is not None:
        df = pd.DataFrame(rows)
        print(df.to_string(index=False))
    else:
        print(_plain_text_table(rows))


def now_str():
    """Return the current timestamp as a formatted string."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ------------ Core helpers ------------


def create_seller(uid, email, onboarded=True):
    """Create a seller and optionally assign a Stripe Connect account."""
    acct = f"acct_{uuid.uuid4().hex[:12]}" if onboarded else None
    db["sellers"][uid] = {
        "stripeAccountId": acct,
        "email": email,
        "createdAt": now_str(),
    }
    return acct


def create_listing(title, price, owner_uid, downloadPath=None):
    """Create a listing for a seller, optionally with a digital download path."""
    listingId = f"L{len(db['listings']) + 1}"
    seller = db["sellers"].get(owner_uid, {})
    listing = {
        "listingId": listingId,
        "title": title,
        "price": float(price),
        "owner": owner_uid,
        "downloadPath": downloadPath,
        "sellerStripeAccountId": seller.get("stripeAccountId"),
        "createdAt": now_str(),
    }
    db["listings"][listingId] = listing
    return listingId


def create_checkout_session(listingId, buyer_uid):
    """Simulate a Stripe Checkout session for a listing and buyer."""
    sessionId = f"cs_{uuid.uuid4().hex[:14]}"
    listing = db["listings"][listingId]
    session = {
        "id": sessionId,
        "amount_total": int(listing["price"] * 100),
        "currency": "gbp",
        "metadata": {
            "listingId": listingId,
            "uid": buyer_uid,
        },
        "customer_details": {
            "email": f"{buyer_uid}@example.com",
        },
    }
    return session


def webhook_checkout_session_completed(session):
    """Simulate the Stripe checkout.session.completed webhook handler."""
    listingId = session["metadata"]["listingId"]
    uid = session["metadata"]["uid"]

    # 1) Create order
    orderId = f"O{len(db['orders']) + 1}"
    amount = session["amount_total"] / 100.0
    order = {
        "orderId": orderId,
        "listingId": listingId,
        "buyer": uid,
        "amount": amount,
        "currency": session["currency"],
        "status": "paid",
        "sessionId": session["id"],
        "createdAt": now_str(),
    }
    db["orders"][orderId] = order

    listing = db["listings"][listingId]

    # 2) Digital delivery: create one-time token if downloadPath exists
    if listing.get("downloadPath"):
        tokenId = f"T{len(db['downloadTokens']) + 1}"
        signed_url = (
            f"https://storage.example.com/{listingId}_{tokenId}.pdf?sig={uuid.uuid4().hex}"
        )
        token = {
            "tokenId": tokenId,
            "orderId": orderId,
            "listingId": listingId,
            "buyer": uid,
            "signedUrl": signed_url,
            "used": False,
            "expiresAt": (datetime.now() + timedelta(hours=24)).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
        }
        db["downloadTokens"][tokenId] = token

        # Simulated email with download link
        emails_sent.append(
            {
                "to": session["customer_details"]["email"],
                "subject": "Your purchase — download link",
                "body": f"Download your file: https://your-frontend.example.com/download/{tokenId}",
                "sentAt": now_str(),
            }
        )

    # 3) Payout to seller (Stripe Connect-style)
    seller_uid = listing["owner"]
    seller = db["sellers"][seller_uid]
    platform_fee_rate = 0.10  # 10% platform fee
    seller_amount = round(amount * (1 - platform_fee_rate), 2)

    payoutId = f"P{len(db['payouts']) + 1}"
    if seller.get("stripeAccountId"):
        status = "transferred"
        dest = seller["stripeAccountId"]
    else:
        status = "hold"
        dest = None

    payout = {
        "payoutId": payoutId,
        "seller": seller_uid,
        "amount": seller_amount,
        "currency": order["currency"],
        "status": status,
        "transferTo": dest,
        "orderId": orderId,
        "createdAt": now_str(),
    }
    db["payouts"][payoutId] = payout

    return orderId


def access_download(tokenId, buyer_uid):
    """Simulate frontend /download/:tokenId route."""
    token = db["downloadTokens"].get(tokenId)
    if not token:
        return {"ok": False, "error": "invalid token"}
    if token["buyer"] != buyer_uid:
        return {"ok": False, "error": "token belongs to another user"}
    if token["used"]:
        return {"ok": False, "error": "token already used"}
    exp = datetime.strptime(token["expiresAt"], "%Y-%m-%d %H:%M:%S")
    if datetime.now() > exp:
        return {"ok": False, "error": "token expired"}

    token["used"] = True
    token["usedAt"] = now_str()
    return {"ok": True, "signedUrl": token["signedUrl"], "usedAt": token["usedAt"]}


# ------------ Scenario ------------

# 1) Sellers
# Alice: onboarded with Stripe Connect
create_seller("seller_alice", "alice@sellers.com", onboarded=True)
# Ben: not onboarded yet (no Connect account)
create_seller("seller_ben", "ben@sellers.com", onboarded=False)

# 2) Listings
# Alice sells a digital notes pack with download
l1 = create_listing(
    title="GCSE Maths Notes Pack",
    price=12.0,
    owner_uid="seller_alice",
    downloadPath="gs://bucket/gcse_notes.pdf",
)

# Ben sells a service (no instant download)
l2 = create_listing(
    title="TikTok Short Video Edit",
    price=25.0,
    owner_uid="seller_ben",
    downloadPath=None,
)

# 3) Buyers purchase
# Cara buys Alice's notes (digital product)
session1 = create_checkout_session(l1, buyer_uid="buyer_cara")
order1_id = webhook_checkout_session_completed(session1)

# Dan buys Ben's edit service
session2 = create_checkout_session(l2, buyer_uid="buyer_dan")
order2_id = webhook_checkout_session_completed(session2)

# 4) Ben later completes onboarding (gets Connect account), and we update held payouts
# (In a real system this would be a separate flow; here we just simulate an update)
new_acct_for_ben = f"acct_{uuid.uuid4().hex[:12]}"
db["sellers"]["seller_ben"]["stripeAccountId"] = new_acct_for_ben

for payout in db["payouts"].values():
    if payout["seller"] == "seller_ben" and payout["status"] == "hold":
        payout["status"] = "transferred"
        payout["transferTo"] = new_acct_for_ben
        payout["transferredAt"] = now_str()

# 5) Cara clicks her download link
tokens_for_order1 = [t for t in db["downloadTokens"].values() if t["orderId"] == order1_id]
download_result = None
if tokens_for_order1:
    token = tokens_for_order1[0]
    download_result = access_download(token["tokenId"], buyer_uid="buyer_cara")

# ------------ Display results ------------

seller_rows = [{"uid": uid, **data} for uid, data in db["sellers"].items()]
listing_rows = list(db["listings"].values())
order_rows = list(db["orders"].values())
token_rows = list(db["downloadTokens"].values())
payout_rows = list(db["payouts"].values())
email_rows = emails_sent

print_rows("SELLERS (with Stripe Connect status)", seller_rows)
print()
print_rows("LISTINGS", listing_rows)
print()
print_rows("ORDERS (created by webhook)", order_rows)
print()
print_rows(
    "DOWNLOAD TOKENS (one-time)",
    token_rows,
    empty_message="No tokens created",
)
print()
print_rows("PAYOUTS (platform -> sellers)", payout_rows)
print()
print_rows("EMAILS SENT (simulated)", email_rows, empty_message="No emails sent")

print("\n=== DOWNLOAD ACCESS RESULT FOR CARA ===")
print(download_result)
