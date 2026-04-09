"""
APIPilot - API 调试 & Mock 工具后端
FastAPI + httpx 代理 + SQLite
"""
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RawResponse
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum
from sqlalchemy import create_engine, Column, Integer, String, DateTime, Text, JSON, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship, Session
import httpx
import json
import re
import uuid
import time
import random
import base64

# 配置
DATABASE_URL = "sqlite:///./apipilot.db"
TIMEOUT = 30.0

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ============ 数据模型 ============

class Collection(Base):
    """请求集合"""
    __tablename__ = "collections"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    description = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    requests = relationship("SavedRequest", back_populates="collection")

class SavedRequest(Base):
    """保存的请求"""
    __tablename__ = "saved_requests"
    id = Column(Integer, primary_key=True)
    collection_id = Column(Integer, ForeignKey("collections.id"), nullable=True)
    name = Column(String(100), nullable=False)
    method = Column(String(10), nullable=False)
    url = Column(String(500), nullable=False)
    headers = Column(JSON, default=dict)
    params = Column(JSON, default=dict)
    body_type = Column(String(20), default="none")  # none/json/form/raw
    body = Column(Text)
    auth_type = Column(String(20), default="none")  # none/bearer/basic/apikey
    auth_config = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)

    collection = relationship("Collection", back_populates="requests")

class RequestHistory(Base):
    """请求历史"""
    __tablename__ = "request_history"
    id = Column(Integer, primary_key=True)
    method = Column(String(10))
    url = Column(String(500))
    status_code = Column(Integer)
    duration_ms = Column(Integer)
    response_size = Column(Integer)
    request_body = Column(Text)
    request_headers = Column(JSON)
    response_body = Column(Text)
    response_headers = Column(JSON)
    timestamp = Column(DateTime, default=datetime.utcnow)

class MockRule(Base):
    """Mock 规则"""
    __tablename__ = "mock_rules"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    method = Column(String(10), default="GET")
    path_pattern = Column(String(200), nullable=False)  # URL 路径匹配
    match_type = Column(String(20), default="exact")  # exact/regex/contains
    response_status = Column(Integer, default=200)
    response_body = Column(Text)
    response_headers = Column(JSON, default=dict)
    delay_ms = Column(Integer, default=0)  # 延迟
    is_active = Column(Integer, default=1)
    hit_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

class Environment(Base):
    """环境"""
    __tablename__ = "environments"
    id = Column(Integer, primary_key=True)
    name = Column(String(50), nullable=False)  # dev/test/prod
    variables = Column(JSON, default=dict)
    is_active = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

Base.metadata.create_all(bind=engine)

# ============ Pydantic 模型 ============

class CollectionCreate(BaseModel):
    name: str
    description: Optional[str] = None

class CollectionResponse(BaseModel):
    id: int
    name: str
    description: Optional[str]
    requests_count: int = 0

    class Config:
        from_attributes = True

class RequestCreate(BaseModel):
    collection_id: Optional[int] = None
    name: str
    method: str
    url: str
    headers: Optional[Dict[str, str]] = {}
    params: Optional[Dict[str, str]] = {}
    body_type: Optional[str] = "none"
    body: Optional[str] = None
    auth_type: Optional[str] = "none"
    auth_config: Optional[Dict[str, str]] = {}

class RequestSend(BaseModel):
    method: str
    url: str
    headers: Optional[Dict[str, str]] = {}
    params: Optional[Dict[str, str]] = {}
    body_type: Optional[str] = "none"
    body: Optional[str] = None
    auth_type: Optional[str] = "none"
    auth_config: Optional[Dict[str, str]] = {}
    timeout: Optional[float] = 30.0

class MockRuleCreate(BaseModel):
    name: str
    method: Optional[str] = "GET"
    path_pattern: str
    match_type: Optional[str] = "exact"
    response_status: Optional[int] = 200
    response_body: Optional[str] = "{}"
    response_headers: Optional[Dict[str, str]] = {}
    delay_ms: Optional[int] = 0

class MockRuleUpdate(BaseModel):
    name: Optional[str] = None
    is_active: Optional[int] = None
    response_body: Optional[str] = None
    delay_ms: Optional[int] = None

class EnvironmentCreate(BaseModel):
    name: str
    variables: Optional[Dict[str, str]] = {}
    is_active: Optional[bool] = False

# ============ FastAPI 应用 ============

app = FastAPI(title="APIPilot", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def resolve_variables(text: str, variables: Dict[str, str]) -> str:
    """解析变量 {{var_name}}"""
    if not text:
        return text
    for key, value in variables.items():
        text = text.replace(f"{{{{{key}}}}}", str(value))
    return text

def generate_mock_value(expr: str) -> str:
    """生成 Mock 变量值"""
    if expr == "timestamp":
        return str(int(time.time()))
    if expr == "uuid":
        return str(uuid.uuid4())
    if expr == "randomInt":
        return str(random.randint(1, 10000))
    if expr == "date":
        return datetime.now().strftime("%Y-%m-%d")
    if expr == "datetime":
        return datetime.now().isoformat()
    if expr.startswith("randomInt:"):
        try:
            parts = expr.split(":")
            return str(random.randint(int(parts[1]), int(parts[2])))
        except:
            return "0"
    return f"{{{{{expr}}}}}"

def process_mock_body(body: str) -> str:
    """处理 Mock 响应体中的变量"""
    if not body:
        return body
    
    # 替换 {{expression}} 格式
    pattern = r'\{\{([^}]+)\}\}'
    
    def replacer(match):
        expr = match.group(1).strip()
        # 检查是否是字符串引用
        if expr.startswith('"') and expr.endswith('"'):
            return expr[1:-1]
        if expr.startswith("'") and expr.endswith("'"):
            return expr[1:-1]
        return generate_mock_value(expr)
    
    result = re.sub(pattern, replacer, body)
    
    # 处理 JSON 中的 {{}} 残留
    # 尝试解析为 JSON，不行就返回原字符串
    try:
        return json.dumps(json.loads(result), ensure_ascii=False, indent=2)
    except:
        return result

# ============ 核心代理功能 ============

async def build_headers(headers: Dict, auth_type: str, auth_config: Dict, resolved_url: str):
    """构建请求头"""
    result = dict(headers) if headers else {}
    
    if auth_type == "bearer":
        token = auth_config.get("token", "")
        result["Authorization"] = f"Bearer {token}"
    elif auth_type == "basic":
        username = auth_config.get("username", "")
        password = auth_config.get("password", "")
        credentials = base64.b64encode(f"{username}:{password}".encode()).decode()
        result["Authorization"] = f"Basic {credentials}"
    elif auth_type == "apikey":
        key_name = auth_config.get("keyName", "X-API-Key")
        key_value = auth_config.get("keyValue", "")
        result[key_name] = key_value
    
    # 默认 headers
    if "User-Agent" not in result:
        result["User-Agent"] = "APIPilot/1.0"
    
    return result

async def send_request(method: str, url: str, headers: Dict, params: Dict, body_type: str, body: str, timeout: float, auth_type: str, auth_config: Dict, db: Session, variables: Dict):
    """发送 HTTP 请求"""
    resolved_url = resolve_variables(url, variables)
    resolved_headers = {k: resolve_variables(v, variables) for k, v in (headers or {}).items()}
    resolved_params = {k: resolve_variables(v, variables) for k, v in (params or {}).items()}
    resolved_body = resolve_variables(body, variables) if body else None
    
    final_headers = await build_headers(resolved_headers, auth_type, auth_config, resolved_url)
    
    start_time = time.time()
    
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout)) as client:
        if method == "GET":
            r = await client.get(resolved_url, headers=final_headers, params=resolved_params)
        elif method == "POST":
            if body_type == "json":
                try:
                    json_body = json.loads(resolved_body) if resolved_body else {}
                    r = await client.post(resolved_url, headers=final_headers, params=resolved_params, json=json_body)
                except:
                    r = await client.post(resolved_url, headers=final_headers, params=resolved_params, content=resolved_body)
            elif body_type == "form":
                r = await client.post(resolved_url, headers=final_headers, params=resolved_params, data=resolved_body)
            else:
                r = await client.post(resolved_url, headers=final_headers, params=resolved_params, content=resolved_body)
        elif method == "PUT":
            r = await client.put(resolved_url, headers=final_headers, params=resolved_params, content=resolved_body)
        elif method == "DELETE":
            r = await client.delete(resolved_url, headers=final_headers, params=resolved_params)
        elif method == "PATCH":
            r = await client.patch(resolved_url, headers=final_headers, params=resolved_params, content=resolved_body)
        elif method == "HEAD":
            r = await client.head(resolved_url, headers=final_headers, params=resolved_params)
        elif method == "OPTIONS":
            r = await client.options(resolved_url, headers=final_headers, params=resolved_params)
        else:
            r = await client.request(method, resolved_url, headers=final_headers, params=resolved_params, content=resolved_body)
    
    duration_ms = int((time.time() - start_time) * 1000)
    
    # 记录历史
    history = RequestHistory(
        method=method,
        url=resolved_url,
        status_code=r.status_code,
        duration_ms=duration_ms,
        response_size=len(r.content),
        request_body=resolved_body,
        request_headers=resolved_headers,
        response_body=r.text[:50000],  # 限制大小
        response_headers=dict(r.headers),
    )
    db.add(history)
    db.commit()
    
    return {
        "status_code": r.status_code,
        "headers": dict(r.headers),
        "body": r.text,
        "body_size": len(r.content),
        "duration_ms": duration_ms,
        "history_id": history.id,
    }

# ============ Mock 匹配 ============

async def match_mock_rules(path: str, method: str, db: Session) -> Optional[MockRule]:
    """匹配 Mock 规则"""
    rules = db.query(MockRule).filter(
        MockRule.is_active == 1,
        MockRule.method.in_([method, "ANY"])
    ).all()
    
    for rule in rules:
        match = False
        pattern = rule.path_pattern
        
        if rule.match_type == "exact":
            match = path == pattern or path == "/" + pattern
        elif rule.match_type == "contains":
            match = pattern in path
        elif rule.match_type == "regex":
            try:
                match = re.search(pattern, path) is not None
            except:
                match = False
        elif rule.match_type == "prefix":
            match = path.startswith(pattern) or path.startswith("/" + pattern)
        
        if match:
            # 更新命中次数
            rule.hit_count += 1
            db.commit()
            return rule
    
    return None

# ============ Mock 路由（匹配规则后返回）============

@app.api_route("/mock/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
async def mock_handler(path: str, request: Request, db: Session = Depends(get_db)):
    """Mock 路由 - 匹配规则后返回响应"""
    full_path = f"/{path}"
    method = request.method
    
    rule = await match_mock_rules(full_path, method, db)
    
    if not rule:
        raise HTTPException(status_code=404, detail={
            "error": "No mock rule matched",
            "path": full_path,
            "method": method,
            "tip": "Create a mock rule in /api/mocks"
        })
    
    # 延迟
    if rule.delay_ms > 0:
        import asyncio
        await asyncio.sleep(rule.delay_ms / 1000)
    
    # 处理响应体
    response_body = process_mock_body(rule.response_body)
    headers = rule.response_headers or {}
    headers["Content-Type"] = headers.get("Content-Type", "application/json")
    headers["X-Mock-Rule"] = str(rule.id)
    headers["X-Mock-Name"] = rule.name
    
    return JSONResponse(
        content=json.loads(response_body) if response_body.startswith("{") or response_body.startswith("[") else {"data": response_body},
        status_code=rule.response_status,
        headers=headers
    )

# ============ API 端点 ============

@app.get("/")
async def root():
    return {
        "name": "APIPilot",
        "version": "1.0.0",
        "docs": "/docs",
        "mock_endpoint": "/mock/{path}"
    }

# --- 代理请求 ---

@app.post("/api/proxy")
async def proxy_request(data: RequestSend, db: Session = Depends(get_db)):
    """代理发送 HTTP 请求"""
    # 获取激活环境
    env = db.query(Environment).filter(Environment.is_active == 1).first()
    variables = env.variables if env else {}
    
    result = await send_request(
        method=data.method,
        url=data.url,
        headers=data.headers,
        params=data.params,
        body_type=data.body_type or "none",
        body=data.body,
        timeout=data.timeout or 30.0,
        auth_type=data.auth_type or "none",
        auth_config=data.auth_config or {},
        db=db,
        variables=variables,
    )
    return result

# --- 集合 ---

@app.get("/api/collections", response_model=List[CollectionResponse])
async def list_collections(db: Session = Depends(get_db)):
    collections = db.query(Collection).all()
    result = []
    for c in collections:
        result.append({
            "id": c.id,
            "name": c.name,
            "description": c.description,
            "requests_count": len(c.requests)
        })
    return result

@app.post("/api/collections", response_model=CollectionResponse)
async def create_collection(data: CollectionCreate, db: Session = Depends(get_db)):
    collection = Collection(**data.model_dump())
    db.add(collection)
    db.commit()
    db.refresh(collection)
    return {**collection.__dict__, "requests_count": 0}

@app.delete("/api/collections/{id}")
async def delete_collection(id: int, db: Session = Depends(get_db)):
    collection = db.query(Collection).filter(Collection.id == id).first()
    if not collection:
        raise HTTPException(404, "Collection not found")
    db.delete(collection)
    db.commit()
    return {"message": "Deleted"}

# --- 保存的请求 ---

@app.get("/api/requests")
async def list_requests(collection_id: Optional[int] = None, db: Session = Depends(get_db)):
    query = db.query(SavedRequest)
    if collection_id:
        query = query.filter(SavedRequest.collection_id == collection_id)
    return query.all()

@app.post("/api/requests")
async def save_request(data: RequestCreate, db: Session = Depends(get_db)):
    req = SavedRequest(**data.model_dump())
    db.add(req)
    db.commit()
    db.refresh(req)
    return req

@app.delete("/api/requests/{id}")
async def delete_request(id: int, db: Session = Depends(get_db)):
    req = db.query(SavedRequest).filter(SavedRequest.id == id).first()
    if req:
        db.delete(req)
        db.commit()
    return {"message": "Deleted"}

# --- 历史记录 ---

@app.get("/api/history")
async def get_history(limit: int = 50, db: Session = Depends(get_db)):
    history = db.query(RequestHistory).order_by(RequestHistory.timestamp.desc()).limit(limit).all()
    return [{
        "id": h.id,
        "method": h.method,
        "url": h.url,
        "status_code": h.status_code,
        "duration_ms": h.duration_ms,
        "response_size": h.response_size,
        "timestamp": h.timestamp.isoformat()
    } for h in history]

@app.get("/api/history/{id}")
async def get_history_detail(id: int, db: Session = Depends(get_db)):
    h = db.query(RequestHistory).filter(RequestHistory.id == id).first()
    if not h:
        raise HTTPException(404, "History not found")
    return {
        "id": h.id,
        "method": h.method,
        "url": h.url,
        "status_code": h.status_code,
        "duration_ms": h.duration_ms,
        "response_size": h.response_size,
        "request_body": h.request_body,
        "request_headers": h.request_headers,
        "response_body": h.response_body,
        "response_headers": h.response_headers,
        "timestamp": h.timestamp.isoformat()
    }

# --- Mock 规则 ---

@app.get("/api/mocks", response_model=List[MockRule])
async def list_mock_rules(db: Session = Depends(get_db)):
    return db.query(MockRule).order_by(MockRule.created_at.desc()).all()

@app.post("/api/mocks", response_model=MockRule)
async def create_mock_rule(data: MockRuleCreate, db: Session = Depends(get_db)):
    rule = MockRule(**data.model_dump())
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule

@app.put("/api/mocks/{id}")
async def update_mock_rule(id: int, data: MockRuleUpdate, db: Session = Depends(get_db)):
    rule = db.query(MockRule).filter(MockRule.id == id).first()
    if not rule:
        raise HTTPException(404, "Mock rule not found")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(rule, key, value)
    db.commit()
    return rule

@app.delete("/api/mocks/{id}")
async def delete_mock_rule(id: int, db: Session = Depends(get_db)):
    rule = db.query(MockRule).filter(MockRule.id == id).first()
    if rule:
        db.delete(rule)
        db.commit()
    return {"message": "Deleted"}

# --- 环境 ---

@app.get("/api/environments")
async def list_environments(db: Session = Depends(get_db)):
    return db.query(Environment).all()

@app.post("/api/environments")
async def create_environment(data: EnvironmentCreate, db: Session = Depends(get_db)):
    if data.is_active:
        # 取消其他激活状态
        db.query(Environment).update({Environment.is_active: 0})
    env = Environment(**data.model_dump())
    db.add(env)
    db.commit()
    db.refresh(env)
    return env

@app.put("/api/environments/{id}")
async def update_environment(id: int, data: EnvironmentCreate, db: Session = Depends(get_db)):
    env = db.query(Environment).filter(Environment.id == id).first()
    if not env:
        raise HTTPException(404, "Environment not found")
    if data.is_active:
        db.query(Environment).filter(Environment.id != id).update({Environment.is_active: 0})
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(env, key, value)
    db.commit()
    return env

@app.delete("/api/environments/{id}")
async def delete_environment(id: int, db: Session = Depends(get_db)):
    env = db.query(Environment).filter(Environment.id == id).first()
    if env:
        db.delete(env)
        db.commit()
    return {"message": "Deleted"}

# --- 统计 ---

@app.get("/api/stats")
async def get_stats(db: Session = Depends(get_db)):
    return {
        "total_requests": db.query(RequestHistory).count(),
        "total_collections": db.query(Collection).count(),
        "total_mock_rules": db.query(MockRule).count(),
        "active_mock_rules": db.query(MockRule).filter(MockRule.is_active == 1).count(),
        "environments": db.query(Environment).count(),
    }

# --- 种子数据 ---

@app.post("/api/seed")
async def seed_test_data(db: Session = Depends(get_db)):
    """填充示例数据"""
    import asyncio
    
    # 环境
    if not db.query(Environment).first():
        dev_env = Environment(name="Development", variables={"base_url": "http://localhost:3000", "api_key": "dev-key-123"}, is_active=1)
        prod_env = Environment(name="Production", variables={"base_url": "https://api.example.com", "api_key": "prod-key-456"})
        db.add_all([dev_env, prod_env])
    
    # 集合
    if not db.query(Collection).first():
        coll = Collection(name="User API", description="用户管理相关接口")
        db.add(coll)
        db.commit()
        db.refresh(coll)
        
        # 示例请求
        requests = [
            SavedRequest(collection_id=coll.id, name="获取用户列表", method="GET", url="{{base_url}}/users", params={"page": "1", "limit": "10"}),
            SavedRequest(collection_id=coll.id, name="获取单个用户", method="GET", url="{{base_url}}/users/{{userId}}"),
            SavedRequest(collection_id=coll.id, name="创建用户", method="POST", url="{{base_url}}/users", body_type="json", body='{"name":"张三","email":"zhang@example.com"}'),
            SavedRequest(collection_id=coll.id, name="更新用户", method="PUT", url="{{base_url}}/users/{{userId}}", body_type="json", body='{"name":"李四"}'),
            SavedRequest(collection_id=coll.id, name="删除用户", method="DELETE", url="{{base_url}}/users/{{userId}}'),
        ]
        for r in requests:
            db.add(r)
    
    # Mock 规则
    if not db.query(MockRule).first():
        mocks = [
            MockRule(name="Mock - 用户列表", method="GET", path_pattern="/api/users", response_status=200,
                     response_body='{"users":[{"id":1,"name":"张三","email":"zhang@example.com"},{"id":2,"name":"李四","email":"li@example.com"}],"total":2}'),
            MockRule(name="Mock - 单个用户", method="GET", path_pattern="/api/users/{id}", match_type="regex",
                     response_status=200, response_body='{"id":{{randomInt:1,100}},"name":"{{name}}","email":"user@example.com","createdAt":"{{datetime}}"}'),
            MockRule(name="Mock - 延迟响应", method="GET", path_pattern="/api/slow", response_status=200,
                     response_body='{"message":"Delayed response","timestamp":"{{timestamp}}"}', delay_ms=2000),
            MockRule(name="Mock - 错误响应", method="POST", path_pattern="/api/users", match_type="prefix",
                     response_status=400, response_body='{"error":"Bad Request","message":"Invalid input","code":"INVALID_INPUT"}'),
        ]
        for m in mocks:
            db.add(m)
    
    db.commit()
    return {"message": "Test data seeded"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8030)
