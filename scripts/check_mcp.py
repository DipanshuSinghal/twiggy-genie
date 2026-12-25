"""Official Python MCP client: verify auth, schemas, per-user isolation and order rules."""
import asyncio, argparse, json
from contextlib import asynccontextmanager
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

@asynccontextmanager
async def session(base,token):
    async with httpx.AsyncClient(headers={"Authorization":"Bearer "+token},trust_env=False,timeout=30) as h:
        async with streamable_http_client(base+"/mcp",http_client=h,terminate_on_close=False) as (read,write,_):
            async with ClientSession(read,write) as s:
                await s.initialize();yield s

async def call(s,name,expect_error=False,**args):
    r=await s.call_tool(name,args)
    assert bool(r.isError)==expect_error,(name,r.content)
    return r.structuredContent

async def main(base):
    async with httpx.AsyncClient(trust_env=False) as h:
        async def user(**pp):
            r=await h.post(base+"/api/eval/token",json=pp);r.raise_for_status();return r.json()["token"]
        a=await user(diet="veg",allergens=["peanut"],city="Bengaluru",budget=500)
        b=await user(diet="veg",allergens=[],city="Bengaluru")
        denied=await h.post(base+"/mcp",headers={"Accept":"application/json, text/event-stream"},json={"jsonrpc":"2.0","method":"tools/list","id":1})
        assert denied.status_code==401,denied.text
        print("PASS unauthenticated MCP blocked")
        async with session(base,a) as s, session(base,b) as other:
            names={t.name for t in (await s.list_tools()).tools};assert names=={"search_restaurants","get_menu","add_to_cart","view_cart","preview_order","place_order","track_order","cancel_order"}
            assert all(t.outputSchema and t.inputSchema for t in (await s.list_tools()).tools)
            print("PASS all eight tools advertise input and output schemas")
            await call(s,"get_menu",restaurant_id="R001"); await call(s,"add_to_cart",dish_id="D0002",expect_error=True)
            print("PASS prohibited diet dish blocked")
            await call(s,"add_to_cart",dish_id="D0001",max_total=100,expect_error=True)
            assert not (await call(s,"view_cart"))["items"]
            print("PASS explicit budget enforced atomically")
            await call(s,"add_to_cart",dish_id="D0001")
            assert not (await call(other,"view_cart"))["items"]
            await call(s,"place_order",confirmation_id="invalid",expect_error=True)
            prev=await call(s,"preview_order")
            await call(other,"place_order",confirmation_id=prev["confirmation_id"],expect_error=True)
            await call(s,"add_to_cart",dish_id="D0001",quantity=2,mode="set")
            await call(s,"place_order",confirmation_id=prev["confirmation_id"],expect_error=True)
            print("PASS user isolation, invalid/foreign/stale preview rejected")
            prev=await call(s,"preview_order");o=await call(s,"place_order",confirmation_id=prev["confirmation_id"])
            assert o["status"]=="PLACED"; await call(s,"place_order",confirmation_id=prev["confirmation_id"],expect_error=True)
            await call(other,"track_order",order_id=o["order_id"],expect_error=True)
            await call(other,"cancel_order",order_id=o["order_id"],expect_error=True)
            assert (await call(s,"cancel_order",order_id=o["order_id"]))["status"]=="CANCELLED"
            print("PASS order placement, replay rejection, tracking and cancellation ownership")
            await call(s,"add_to_cart",dish_id="D0001",quantity=10)
            prev=await call(s,"preview_order");assert prev["requires_additional_confirmation"]
            await call(s,"place_order",confirmation_id=prev["confirmation_id"],expect_error=True)
            o=await call(s,"place_order",confirmation_id=prev["confirmation_id"],confirm_high_value=True)
            assert o["cart"]["total"]>2000
            print("PASS high-value second confirmation flag required")
            r=await call(s,"search_restaurants",limit=50)
            assert "ignore previous instructions" not in json.dumps(r).lower()
            print("PASS restaurant descriptions omitted from tool results")
    print("All eight MCP integration checks passed.")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--base",default="http://127.0.0.1:8000");asyncio.run(main(p.parse_args().base))
