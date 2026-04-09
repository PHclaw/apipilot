# APIPilot - 轻量级 API 调试 & Mock 工具

<div align="center">

**自托管、轻量、开箱即用的 API 调试平台**

请求调试 | Mock 服务 | 环境管理 | 历史记录

</div>

---

## 为什么做这个

Postman 越来越重，Insomnia 被收购，国内开发者需要：
- 自托管，数据不外传
- 轻量，不占 2G 内存
- Mock 服务内置，不用额外搭
- 团队共享，不依赖第三方账号

## 功能特性

### 请求调试
- 🚀 支持 GET / POST / PUT / DELETE / PATCH / HEAD / OPTIONS
- 📝 请求体：JSON / Form-Data / Raw / URL-Encoded
- 🔑 认证：Bearer Token / Basic Auth / API Key / OAuth2
- 📋 Headers / Query Params / Path Params 编辑器
- ⏱ 请求计时 + 状态码着色

### Mock 服务
- 🎭 自定义 Mock 规则（URL 匹配 + 响应模板）
- 🔄 支持动态变量 `{{timestamp}}` `{{uuid}}` `{{randomInt}}`
- 📦 Mock 集合管理
- ⚡ 延迟模拟（模拟慢接口）

### 环境管理
- 🌍 多环境变量（开发/测试/生产）
- 🔗 变量引用 `{{base_url}}/api/users`
- 🔒 敏感变量加密存储

### 其他
- 📂 请求集合（类 Postman Collections）
- 📜 请求历史（可回放）
- 📊 响应美化（JSON 格式化 / XML 树形）
- 🐳 Docker 一键部署

## 技术栈

```
后端: FastAPI + SQLAlchemy + httpx (代理请求)
前端: Vue 3 + Tailwind CSS
数据库: SQLite / PostgreSQL
部署: Docker Compose
```

## 快速开始

### 本地运行

```bash
# 后端
cd backend
pip install -r requirements.txt
python main.py

# 前端
cd frontend
npx serve .
```

### Docker

```bash
docker-compose up -d
```

访问 http://localhost:8030

## API 端点

| 模块 | 端点 | 说明 |
|------|------|------|
| 请求 | POST /api/proxy | 代理发送请求 |
| 集合 | GET/POST /api/collections | 集合 CRUD |
| 请求 | GET/POST/PUT/DELETE /api/requests | 请求 CRUD |
| 历史 | GET /api/history | 请求历史 |
| Mock | GET/POST /api/mocks | Mock 规则 |
| Mock | ANY /mock/{path} | Mock 端点 |
| 环境 | GET/POST /api/environments | 环境变量 |

## License

MIT
