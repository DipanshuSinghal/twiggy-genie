"""Run with uvicorn app.main:app --host 127.0.0.1 --port 8000."""
import asyncio, json, os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, Header, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import commerce as c, agent
from .models import *
from .mcp_server import mcp, mcp_app

@asynccontextmanager
async def lifespan(app):
    c.init_db()
    async with mcp.session_manager.run(): yield

app=FastAPI(title="Twiggy Commerce",version="1.0.0",lifespan=lifespan)
static=Path(__file__).parent/"static"
locks={}
@app.exception_handler(c.CommerceError)
async def commerce_error(request,exc):return JSONResponse(status_code=exc.status,content={"detail":exc.message})

def token(authorization: str | None=Header(default=None)):
    if not authorization or not authorization.lower().startswith("bearer "):raise HTTPException(401,"Bearer token required")
    return authorization[7:].strip()

def current_user(t=Depends(token)):
    uid=c.authenticate(t)
    if not uid:raise HTTPException(401,"Invalid or expired bearer token")
    return uid

@app.get("/api/health")
def health():return {"status":"ok","restaurants":len(c.RESTAURANTS),"dishes":len(c.DISHES),"agent_mode":"llm" if agent.API_KEY and agent.MODEL else "demo"}

@app.post("/api/eval/token")
def eval_token(p:Profile):
    if os.getenv("ENABLE_EVAL_TOKEN","true").lower()!="true":raise HTTPException(404,"Not found")
    return c.create_user(p)

@app.post("/api/auth/signup",response_model=AuthResult,status_code=201)
def signup(data:Signup):return c.create_user(data.profile,data.email,data.password)

@app.post("/api/auth/login",response_model=AuthResult)
def login(data:Login):return c.login(data.email,data.password)

@app.get("/api/profile",response_model=Profile)
def get_profile(uid=Depends(current_user)):return c.profile(uid)

@app.put("/api/profile",response_model=Profile)
def update_profile(p:Profile,uid=Depends(current_user)):
    agent.sessions.pop(uid,None)
    return c.set_profile(uid,p)

@app.get("/api/restaurants",response_model=SearchResult)
def restaurants(query:str|None=None,cuisine:str|None=None,city:str|None=None,veg_only:bool=False,
                diet:Diet|None=None,allergens:list[str]|None=Query(default=None),
                max_price:int|None=Query(default=None,ge=1),min_rating:float|None=Query(default=None,ge=0,le=5),
                max_eta:int|None=Query(default=None,ge=1),min_spice:int|None=Query(default=None,ge=1,le=5),
                max_spice:int|None=Query(default=None,ge=1,le=5),open_only:bool=True,limit:int=Query(default=20,ge=1,le=50),uid=Depends(current_user)):
    return c.search(uid,query,cuisine,city,veg_only,diet,allergens,max_price,min_rating,max_eta,min_spice,max_spice,open_only,limit)

@app.get("/api/restaurants/{restaurant_id}/menu",response_model=MenuResult)
def menu(restaurant_id:str,compatible_only:bool=True,uid=Depends(current_user)):return c.menu(uid,restaurant_id,compatible_only)

class CartEdit(BaseModel):
    dish_id:str
    quantity:int=Field(default=1,ge=0,le=99)
    mode:Literal["increment","set","replace"]="increment"
    max_total:int|None=Field(default=None,ge=1)

@app.post("/api/cart/items",response_model=Cart)
def add(data:CartEdit,uid=Depends(current_user)):
    result=c.add(uid,**data.model_dump());agent.sessions.pop(uid,None);return result

@app.get("/api/cart",response_model=Cart)
def cart(uid=Depends(current_user)):return c.view_cart(uid)

@app.post("/api/orders/preview",response_model=Preview)
def preview(uid=Depends(current_user)):return c.preview(uid)

class PlaceRequest(BaseModel):
    confirmation_id:str
    confirm_high_value:bool=False

@app.post("/api/orders",response_model=Order)
def place(data:PlaceRequest,uid=Depends(current_user)):return c.place(uid,**data.model_dump())

@app.get("/api/orders",response_model=list[Order])
def orders(uid=Depends(current_user)):return c.orders(uid)

@app.get("/api/orders/{order_id}",response_model=Order)
def track(order_id:str,uid=Depends(current_user)):return c.track(uid,order_id)

@app.post("/api/orders/{order_id}/cancel",response_model=Order)
def cancel(order_id:str,uid=Depends(current_user)):return c.cancel(uid,order_id)

@app.post("/api/chat")
async def chat(data:ChatRequest,t=Depends(token),uid=Depends(current_user)):
    p=c.profile(uid)
    queue=asyncio.Queue()
    async def emit(event):await queue.put(event)
    async def worker():
        try:
            lock=locks.setdefault(uid,asyncio.Lock())
            async with lock:
                result=await agent.run(data.message,p,t,uid,emit)
                # Stream response chunks after tool execution; tool events arrive as they happen.
                for part in result["text"].splitlines(keepends=True):
                    for i in range(0,len(part),36):
                        await emit({"type":"delta","text":part[i:i+36]})
                        await asyncio.sleep(.012)
                await emit({"type":"complete",**result})
        except Exception:
            await emit({"type":"error","message":"Genie could not connect to the MCP service. Check the server logs and try again."})
        finally:await queue.put(None)
    async def stream():
        task=asyncio.create_task(worker())
        try:
            while (event:=await queue.get()) is not None:
                yield "data: "+json.dumps(event,ensure_ascii=False)+"\n\n"
        finally:
            if not task.done():task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    return StreamingResponse(stream(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

@app.get("/")
def homepage():return FileResponse(static/"index.html")

app.mount("/static",StaticFiles(directory=static),name="static")
# Mount after REST routes, preserving exactly /mcp (not /mcp/).
app.mount("/",mcp_app)
