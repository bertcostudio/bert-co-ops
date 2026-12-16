"""Minimal Shopify Admin GraphQL client using a Dev Dashboard app (client credentials grant).

Env: SHOPIFY_STORE (e.g. bertandconnies.myshopify.com), SHOPIFY_CLIENT_ID, SHOPIFY_CLIENT_SECRET.
Tokens last about 24 hours; a fresh one is fetched each run.
"""
from __future__ import annotations

import os

import requests

API_VERSION = os.environ.get("SHOPIFY_API_VERSION", "2026-10")
_token: str | None = None


def configured() -> bool:
    return all(os.environ.get(k) for k in ("SHOPIFY_STORE", "SHOPIFY_CLIENT_ID", "SHOPIFY_CLIENT_SECRET"))


def token() -> str:
    global _token
    if _token is None:
        r = requests.post(f"https://{os.environ['SHOPIFY_STORE']}/admin/oauth/access_token",
                          data={"grant_type": "client_credentials",
                                "client_id": os.environ["SHOPIFY_CLIENT_ID"],
                                "client_secret": os.environ["SHOPIFY_CLIENT_SECRET"]}, timeout=30)
        r.raise_for_status()
        _token = r.json()["access_token"]
    return _token


def gql(query: str, variables: dict | None = None) -> dict:
    r = requests.post(f"https://{os.environ['SHOPIFY_STORE']}/admin/api/{API_VERSION}/graphql.json",
                      headers={"X-Shopify-Access-Token": token()},
                      json={"query": query, "variables": variables or {}}, timeout=60)
    r.raise_for_status()
    body = r.json()
    if body.get("errors"):
        raise RuntimeError(f"Shopify errors: {body['errors']}")
    return body["data"]


ORDER_FIELDS = """
  id name email createdAt displayFinancialStatus displayFulfillmentStatus cancelledAt
  totalPriceSet { shopMoney { amount } }
  totalRefundedSet { shopMoney { amount } }
  fulfillments { createdAt status displayStatus trackingInfo { number url company } }
  transactions { id gateway kind status amountSet { shopMoney { amount } } }
"""


def orders_for_email(email: str, limit: int = 5) -> list[dict]:
    data = gql(f"""query($q: String!) {{ orders(first: {limit}, query: $q, sortKey: CREATED_AT, reverse: true)
                  {{ nodes {{ {ORDER_FIELDS} }} }} }}""", {"q": f"email:{email}"})
    return data["orders"]["nodes"]


def order_by_name(name: str) -> dict | None:
    data = gql(f"""query($q: String!) {{ orders(first: 1, query: $q) {{ nodes {{ {ORDER_FIELDS} }} }} }}""",
               {"q": f"name:{name}"})
    nodes = data["orders"]["nodes"]
    return nodes[0] if nodes else None


def refund(order: dict, amount: float, note: str) -> dict:
    """Refund `amount` against the order's successful sale or capture transaction and email the customer."""
    parents = [t for t in order["transactions"] if t["status"] == "SUCCESS" and t["kind"] in ("SALE", "CAPTURE")]
    if not parents:
        raise RuntimeError("no refundable transaction")
    p = parents[0]
    data = gql("""mutation($input: RefundInput!) { refundCreate(input: $input) {
                    refund { id } userErrors { field message } } }""",
               {"input": {"orderId": order["id"], "notify": True, "note": note,
                          "transactions": [{"orderId": order["id"], "gateway": p["gateway"], "kind": "REFUND",
                                            "amount": f"{amount:.2f}", "parentId": p["id"]}]}})
    errs = data["refundCreate"]["userErrors"]
    if errs:
        raise RuntimeError(f"refund failed: {errs}")
    return data["refundCreate"]["refund"]


def set_product_status(product_gid: str, status: str) -> None:
    """status: ACTIVE, DRAFT or ARCHIVED. DRAFT hides a product from the store and can be undone."""
    data = gql("""mutation($p: ProductUpdateInput!) { productUpdate(product: $p) {
                    product { id status } userErrors { field message } } }""",
               {"p": {"id": product_gid, "status": status}})
    errs = data["productUpdate"]["userErrors"]
    if errs:
        raise RuntimeError(f"productUpdate failed: {errs}")
