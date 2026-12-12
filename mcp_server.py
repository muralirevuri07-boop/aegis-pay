"""Aegis Pay MCP server.

Lets an AI client (Claude) *request* purchases from Aegis Pay and read status/audit.
Deliberately NO approve/reject tools: approval stays human-only in the Aegis Pay console.

Env:
  AEGIS_PAY_URL  base URL of the Aegis Pay app (default http://localhost:8000)
  MCP_SECRET     secret path segment; endpoint becomes /<MCP_SECRET>/mcp (set this when public)
  PORT           port to listen on (default 8001)
"""
import os
import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

BASE = os.getenv("AEGIS_PAY_URL", "http://localhost:8000").rstrip("/")
SECRET = os.getenv("MCP_SECRET", "").strip("/")
PATH = f"/{SECRET}/mcp" if SECRET else "/mcp"

mcp = FastMCP(
    "aegis-pay",
    instructions=(
        "Aegis Pay is a governed agentic-commerce app. Use request_purchase to ask for a purchase; "
        "its policy engine decides allow / needs_approval / deny. You cannot approve payments: "
        "tell the user to approve in the Aegis Pay console, then use get_purchase to check status."
    ),
    host="0.0.0.0",
    port=int(os.getenv("PORT", "8001")),
    streamable_http_path=PATH,
    stateless_http=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


async def _call(method: str, path: str, **kw):
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.request(method, f"{BASE}{path}", **kw)
    if r.status_code >= 400:
        return {"error": r.status_code, "detail": r.text[:400]}
    return r.json()


def _brief(p: dict) -> dict:
    keys = ("id", "request", "status", "verdict", "reasons", "total", "items",
            "agent_message", "approve_url", "order_id")
    return {k: p.get(k) for k in keys if k in p}


@mcp.tool()
async def request_purchase(message: str) -> dict:
    """Ask Aegis Pay's agent to buy something, e.g. 'Order a standing desk'.
    Returns the purchase with the policy verdict (allow / needs_approval / deny).
    needs_approval means a human must approve it in the Aegis Pay console."""
    res = await _call("POST", "/api/chat", json={"message": message})
    return res if "error" in res else _brief(res)


@mcp.tool()
async def get_purchase(purchase_id: int) -> dict:
    """Get the current status of one purchase by id."""
    res = await _call("GET", "/api/purchases")
    if isinstance(res, dict):
        return res
    for p in res:
        if p.get("id") == purchase_id:
            return _brief(p)
    return {"error": 404, "detail": f"purchase {purchase_id} not found"}


@mcp.tool()
async def list_purchases(limit: int = 10) -> dict:
    """List recent purchases (newest first as returned by the app)."""
    res = await _call("GET", "/api/purchases")
    if isinstance(res, dict):
        return res
    rows = [_brief(p) for p in res[: max(1, min(limit, 50))]]
    return {"count": len(rows), "purchases": rows}


@mcp.tool()
async def get_policy() -> dict:
    """Show the active spending policy: max order, approval threshold, daily budget, blocked categories."""
    res = await _call("GET", "/api/config")
    if "error" in res:
        return res
    return {"policy": res.get("policy"), "spent_today": res.get("spent_today"),
            "payments": res.get("payments")}


@mcp.tool()
async def get_audit(limit: int = 20) -> dict:
    """Read the audit log of agent and human decisions."""
    res = await _call("GET", "/api/audit")
    if isinstance(res, dict):
        return res
    rows = res[: max(1, min(limit, 100))]
    return {"count": len(rows), "events": rows}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
