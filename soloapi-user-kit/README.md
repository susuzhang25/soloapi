# soloapi-user-kit

**可复用的用户账户 + 消费计量模块**，从 SoloAPI 项目提取。

下一个项目直接把 `backend/` 和 `frontend/` 里的文件复制进去，按下面的接入步骤改几行就能用。

---

## 包含什么

### 后端（FastAPI + SQLModel + SQLite/PostgreSQL）

| 文件 | 功能 |
|---|---|
| `backend/schema.sql` | 独立建表 SQL，可直接执行 |
| `backend/models/user.py` | `User` + `Transaction` ORM 模型 |
| `backend/models/api_key.py` | `ApiKey` ORM 模型 |
| `backend/models/request_log.py` | `RequestLog` + `RequestLogCreate` + `TokenUsage` |
| `backend/models/usage_record.py` | `UsageDailyRollup` |
| `backend/core/security.py` | `hash_password` / `verify_password`（SHA-256，可升级 bcrypt） |
| `backend/core/session.py` | 内存 Session（TTL 1h，自动清理） |
| `backend/services/user_service.py` | 用户 CRUD + 余额增减 + 交易记录 |
| `backend/services/api_key_service.py` | Key 生成 / 验证（60s 缓存）/ 吊销 |
| `backend/services/metrics_service.py` | 异步队列写 request_logs（上限 10000） |
| `backend/services/cost_service.py` | 按 model_pricing 计算费用（5min 缓存） |
| `backend/services/rollup_service.py` | 每小时聚合 usage_daily_rollups |
| `backend/api/routes_auth.py` | `/auth/setup-status` `/auth/login` `/auth/register-admin` `/auth/logout` |
| `backend/api/routes_user.py` | `/api/user/me` `/api/user/me/password` `/api/user/dashboard` `/api/user/api-keys` `/api/user/request-logs` |

### 前端（Vue 3 + TypeScript + Tailwind）

| 文件 | 功能 |
|---|---|
| `frontend/lib/user-api.ts` | 所有用户相关 API 调用（类型完整） |
| `frontend/views/AccountView.vue` | 个人档案 + 改密码（admin/user 共用） |
| `frontend/views/UserKeyManagementView.vue` | 我的 API Key 管理 |
| `frontend/views/UserRequestLogView.vue` | 我的请求记录 + 消费统计 |
| `frontend/views/UserModelListView.vue` | 可用模型列表（只读） |
| `frontend/layouts/UserLayout.vue` | 用户侧边栏布局 |
| `frontend/i18n-fragment.ts` | 中英文案片段（合并到项目 i18n） |

---

## 数据库表关系

```
users (id, username, password_hash, role, balance, ...)
  │
  ├── api_keys (id, user_id, key_hash, daily_limit_usd, ...)
  │
  └── request_logs (id, user_id, api_key_id, model, tokens, cost_usd, ...)
           │
           └── usage_daily_rollups (date, hour, model, request_count, ...)

transactions (id, user_id, type, amount, balance_before, balance_after, ...)
```

---

## 接入步骤

### 1. 复制文件

```bash
# 后端
cp -r soloapi-user-kit/backend/models/*.py  your-project/app/models/
cp -r soloapi-user-kit/backend/services/*.py your-project/app/services/
cp -r soloapi-user-kit/backend/api/*.py      your-project/app/api/
cp -r soloapi-user-kit/backend/core/*.py     your-project/app/core/

# 前端
cp -r soloapi-user-kit/frontend/lib/user-api.ts  your-project/src/lib/
cp -r soloapi-user-kit/frontend/views/*.vue       your-project/src/views/
cp    soloapi-user-kit/frontend/layouts/UserLayout.vue your-project/src/layouts/
```

### 2. 注册路由（FastAPI）

```python
# app/main.py
from app.api.routes_auth import router as auth_router
from app.api.routes_user import router as user_router

app.include_router(auth_router)
app.include_router(user_router)
```

### 3. 初始化服务（lifespan）

```python
from app.services.user_service import init_user_service
from app.services.api_key_service import init_api_key_service
from app.services.metrics_service import init_metrics_service
from app.services.cost_service import init_cost_service
from app.services.rollup_service import run_rollup_loop
from app.core.session import init_session_service

@asynccontextmanager
async def lifespan(app):
    init_user_service()
    init_api_key_service()
    session_svc = init_session_service()
    await init_metrics_service()
    await init_cost_service()

    tasks = [
        asyncio.create_task(session_svc.run_cleanup_loop()),
        asyncio.create_task(run_rollup_loop()),
    ]
    yield
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    from app.services.metrics_service import get_metrics_service
    await get_metrics_service().stop()
```

### 4. 建表

```python
# 在 create_all_tables() 里确保 import 了这些模型
from app.models import user, api_key, request_log, usage_record
```

或者直接执行 `backend/schema.sql`。

### 5. 前端路由

```typescript
// router/index.ts
import UserLayout from '@/layouts/UserLayout.vue'
import AccountView from '@/views/AccountView.vue'
import UserKeyManagementView from '@/views/UserKeyManagementView.vue'
import UserRequestLogView from '@/views/UserRequestLogView.vue'

{
  path: '/user',
  component: UserLayout,
  children: [
    { path: 'keys',    component: UserKeyManagementView },
    { path: 'logs',    component: UserRequestLogView },
    { path: 'account', component: AccountView },
  ],
}
```

### 6. 合并 i18n

把 `frontend/i18n-fragment.ts` 里的 `login`、`user`、`account` 字段合并到你的 `i18n.ts`。

---

## 关键设计决策

### 双轨认证

- **网关 API Key**（`sk-solo-xxx`）：用于 AI 请求，通过 `Authorization: Bearer` 或 `x-api-key` 传递，`ApiKeyService.verify()` 校验，60s 内存缓存。
- **Session Token**（UUID）：用于管理界面，登录后返回，存 localStorage，每次请求带 `Authorization: Bearer <session_id>`，`SessionService` 校验，TTL 1h。

两者通过 `user_id` 关联，`Principal` 对象同时携带 `key_id` 和 `user_id`。

### 余额体系

- `users.balance` 存 Decimal 字符串，避免浮点精度问题。
- 每次变动写 `transactions` 表，`balance_before` / `balance_after` 双记，方便对账。
- `UserService.add_balance()` / `deduct_balance()` 在同一事务里更新余额和写流水。

### 消费计量

```
请求完成
  → MetricsService.record(RequestLogCreate)  # 放入异步队列，不阻塞响应
  → 每秒批量 flush 到 request_logs
  → 每小时 rollup_hour() 聚合到 usage_daily_rollups
  → CostService.calculate() 按 model_pricing 表计算费用
```

### 密码安全

当前 SHA-256，升级路径在 `core/security.py` 注释里。如果新项目要求更高安全性，直接换 bcrypt：

```python
# core/security.py
import bcrypt

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def verify_password(plain: str, stored: str) -> bool:
    return bcrypt.checkpw(plain.encode(), stored.encode())
```

---

## 依赖

### 后端
```
fastapi>=0.100
sqlmodel>=0.0.18
sqlalchemy[asyncio]>=2.0
aiosqlite>=0.19   # SQLite；换 PostgreSQL 用 asyncpg
pydantic>=2
structlog>=23
```

### 前端
```
vue>=3.4
vue-router>=4
axios>=1.6
@vueuse/core>=10
vue-i18n>=9
```

---

## 不包含什么（需要自己接）

- `model_pricing` 表的数据（定价需要你自己填）
- 管理员用户管理界面（`UserManagementView`，在 SoloAPI 的 admin 路由里）
- 邮件验证 / OAuth / 第三方登录
- 余额自动扣减（需要在你的业务逻辑里调 `UserService.deduct_balance()`）
