# 最终架构设计：预计算权重 + 随机选择

## 核心思想

**启动时加载，运行时随机选择**

1. 启动时：从数据库加载所有模型→供应商映射，预计算权重分布
2. 运行时：随机函数直接选择，零数据库查询
3. 配置变更时：热更新内存中的权重分布

---

## 数据模型

### 1. 供应商表 (providers)

```sql
CREATE TABLE providers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    
    -- 各协议URL
    anthropic_base_url TEXT,    -- Anthropic协议地址
    openai_base_url TEXT,       -- OpenAI协议地址
    
    -- 状态
    is_enabled BOOLEAN DEFAULT TRUE,
    weight INTEGER DEFAULT 100,
    
    created_at INTEGER,
    updated_at INTEGER
);
```

### 2. 模型供应商映射表 (model_provider_mapping)

```sql
CREATE TABLE model_provider_mapping (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_name TEXT NOT NULL,           -- 平台模型名
    provider_id TEXT REFERENCES providers(id),
    
    -- 关键字段
    provider_model_name TEXT,           -- 供应商侧的模型名
    weight INTEGER,                     -- 该模型在此供应商的权重
    priority INTEGER DEFAULT 0,       -- 优先级（备用）
    
    -- URL覆盖（可选）
    anthropic_url TEXT,
    openai_url TEXT,
    
    is_enabled BOOLEAN DEFAULT TRUE,
    created_at INTEGER DEFAULT (strftime('%s', 'now'))
);

-- 索引
CREATE UNIQUE INDEX idx_model_provider ON model_provider_mapping(model_name, provider_id);
CREATE INDEX idx_model_enabled ON model_provider_mapping(model_name, is_enabled);
```

### 3. 示例数据

```sql
-- 供应商
INSERT INTO providers (id, name, anthropic_base_url, openai_base_url, weight) VALUES
('baidu-qianfan', '百度千帆', 'https://qianfan.baidubce.com/anthropic/coding', NULL, 100),
('aliyun', '阿里云', 'https://dashscope.aliyuncs.com/anthropic', NULL, 80);

-- 模型映射
INSERT INTO model_provider_mapping (model_name, provider_id, provider_model_name, weight) VALUES
('kimi-k2.5', 'baidu-qianfan', 'kimi-k2-5-api', 100),
('kimi-k2.5', 'aliyun', 'kimi-k2.5-v1', 80),
('glm-5', 'baidu-qianfan', 'glm-5.1', 100);
```

---

## 核心数据结构

### ModelPool - 内存中的模型池

```python
@dataclass
class ProviderEndpoint:
    """供应商端点信息"""
    provider_id: str
    provider_name: str
    provider_model: str      # 映射后的模型名
    anthropic_url: str
    openai_url: str
    weight: int


class ModelPoolEntry:
    """单个模型的供应商池"""
    
    def __init__(self, model_name: str):
        self.model_name = model_name
        self.endpoints: List[ProviderEndpoint] = []
        self.weight_ranges: List[Tuple[int, int]] = []  # [(0,100), (100,180)]
        self.total_weight = 0
    
    def add_endpoint(self, endpoint: ProviderEndpoint):
        """添加端点并计算权重范围"""
        start = self.total_weight
        end = start + endpoint.weight
        self.weight_ranges.append((start, end))
        self.total_weight = end
        self.endpoints.append(endpoint)
    
    def select_by_random(self) -> Optional[ProviderEndpoint]:
        """随机选择供应商（雨露均沾）"""
        if not self.endpoints:
            return None
        
        if len(self.endpoints) == 1:
            return self.endpoints[0]
        
        # 随机数落在哪个权重区间
        r = random.randint(0, self.total_weight - 1)
        
        for i, (start, end) in enumerate(self.weight_ranges):
            if start <= r < end:
                return self.endpoints[i]
        
        return self.endpoints[-1]


class ModelPool:
    """全局模型池"""
    
    def __init__(self):
        # model_name -> ModelPoolEntry
        self._pools: Dict[str, ModelPoolEntry] = {}
        self._lock = asyncio.Lock()
    
    async def load_from_db(self):
        """从数据库加载，启动时执行"""
        
        sql = """
        SELECT 
            mpm.model_name,
            mpm.provider_model_name,
            mpm.weight as model_weight,
            mpm.anthropic_url as url_override_anthropic,
            mpm.openai_url as url_override_openai,
            p.id as provider_id,
            p.name as provider_name,
            p.anthropic_base_url,
            p.openai_base_url,
            p.weight as provider_weight
        FROM model_provider_mapping mpm
        JOIN providers p ON mpm.provider_id = p.id
        WHERE mpm.is_enabled = TRUE
          AND p.is_enabled = TRUE
        ORDER BY mpm.model_name, mpm.weight DESC
        """
        
        rows = await db.fetch(sql)
        
        for row in rows:
            model_name = row["model_name"]
            
            if model_name not in self._pools:
                self._pools[model_name] = ModelPoolEntry(model_name)
            
            entry = self._pools[model_name]
            
            # 计算实际使用的URL（映射表覆盖优先）
            anthropic_url = row["url_override_anthropic"] or row["anthropic_base_url"]
            openai_url = row["url_override_openai"] or row["openai_base_url"]
            
            endpoint = ProviderEndpoint(
                provider_id=row["provider_id"],
                provider_name=row["provider_name"],
                provider_model=row["provider_model_name"] or model_name,
                anthropic_url=anthropic_url,
                openai_url=openai_url,
                weight=row["model_weight"] or row["provider_weight"] or 100
            )
            
            entry.add_endpoint(endpoint)
        
        logger.info("model_pool_loaded", models=len(self._pools))
    
    def get_pool(self, model_name: str) -> Optional[ModelPoolEntry]:
        """获取模型的供应商池"""
        return self._pools.get(model_name)
    
    def reload_model(self, model_name: str):
        """热更新单个模型的配置"""
        # 重新加载该模型的配置
        pass
    
    def get_stats(self) -> dict:
        """统计信息"""
        return {
            "total_models": len(self._pools),
            "models": {
                name: {
                    "endpoints": len(pool.endpoints),
                    "total_weight": pool.total_weight
                }
                for name, pool in self._pools.items()
            }
        }


# 全局单例
_model_pool: Optional[ModelPool] = None

def get_model_pool() -> ModelPool:
    global _model_pool
    if _model_pool is None:
        raise RuntimeError("ModelPool not initialized")
    return _model_pool

async def init_model_pool():
    global _model_pool
    _model_pool = ModelPool()
    await _model_pool.load_from_db()
```

---

## 请求处理流程

### 完整流程图

```
用户请求: POST /v1/messages
{
    "model": "kimi-k2.5",
    "messages": [...],
    "stream": true
}

    ↓

Step 1: 验证API Key

    ↓

Step 2: 从内存获取供应商池
    pool = model_pool.get_pool("kimi-k2.5")
    
    ModelPoolEntry:
    ├── endpoints:
    │   ├── [0] 百度千帆: weight=100, range=[0,100)
    │   └── [1] 阿里云: weight=80, range=[100,180)
    └── total_weight = 180

    ↓

Step 3: 随机选择（雨露均沾）
    r = random(0, 179)
    
    r=50 → 落在 [0,100) → 选中 百度千帆
    r=150 → 落在 [100,180) → 选中 阿里云
    
    选中: 百度千帆
        ├── provider_model: "kimi-k2-5-api"
        ├── anthropic_url: "https://qianfan.../anthropic/coding"
        └── weight: 100

    ↓

Step 4: 确定协议
    客户端: Anthropic协议
    供应商有 anthropic_url → 使用Anthropic协议，无需转换

    ↓

Step 5: 发送请求（替换模型名）
    POST https://qianfan.baidubce.com/anthropic/coding/v1/messages
    Body: {
        "model": "kimi-k2-5-api",  ← 使用映射后的模型名
        "messages": [...],
        "stream": true
    }

    ↓

Step 6: 返回结果
    上游返回Anthropic格式 → 直接透传给客户端
```

### 代码实现

```python
# routes_anthropic.py

@router.post("/v1/messages")
async def create_message(request: Request):
    # 1. 解析请求
    body = await request.json()
    model_name = body["model"]
    is_stream = body.get("stream", False)
    
    # 2. 验证
    await verify_api_key(request)
    await check_rate_limit(request)
    
    # 3. 从内存获取供应商池（O(1)）
    pool = get_model_pool().get_pool(model_name)
    if not pool:
        raise HTTPException(404, f"Model not found: {model_name}")
    
    # 4. 随机选择供应商
    endpoint = pool.select_by_random()
    if not endpoint:
        raise HTTPException(503, f"No available provider for model: {model_name}")
    
    # 5. 确定协议和URL
    url_info = get_endpoint_url(endpoint, "anthropic")
    if not url_info:
        raise HTTPException(503, f"Provider {endpoint.provider_name} doesn't support anthropic")
    
    url, endpoint_protocol = url_info
    
    # 6. 准备请求体（关键：替换模型名）
    request_body = body.copy()
    request_body["model"] = endpoint.provider_model  # 使用映射后的模型名
    
    # 7. 发送请求
    if is_stream:
        stream = await execute_stream(url, endpoint, request_body)
        return StreamingResponse(stream, media_type="text/event-stream")
    else:
        response = await execute_sync(url, endpoint, request_body)
        return response


def get_endpoint_url(endpoint: ProviderEndpoint, client_protocol: str) -> Optional[Tuple[str, str]]:
    """获取端点URL和协议"""
    
    # 优先同协议
    if client_protocol == "anthropic" and endpoint.anthropic_url:
        return (f"{endpoint.anthropic_url}/v1/messages", "anthropic")
    
    if client_protocol == "openai" and endpoint.openai_url:
        return (f"{endpoint.openai_url}/v1/chat/completions", "openai")
    
    # 协议转换（如果需要）
    if client_protocol == "anthropic" and endpoint.openai_url:
        return (f"{endpoint.openai_url}/v1/chat/completions", "openai")
    
    if client_protocol == "openai" and endpoint.anthropic_url:
        return (f"{endpoint.anthropic_url}/v1/messages", "anthropic")
    
    return None


async def execute_stream(
    url: str,
    endpoint: ProviderEndpoint,
    body: dict
) -> AsyncGenerator[str, None]:
    """执行流式请求"""
    
    headers = build_headers(endpoint)
    
    async with httpx.AsyncClient() as client:
        async with client.stream("POST", url, headers=headers, json=body) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if line:
                    yield line
```

---

## 权重分布可视化

```
模型: kimi-k2.5
总权重: 180

供应商选择概率:
┌─────────────────────────────────────────┐
│ 百度千帆 (weight=100)                   │
│ ████████████████████████████████████  │ 55.6%
│                                         │
│ 阿里云 (weight=80)                      │
│ ████████████████████████████            │ 44.4%
└─────────────────────────────────────────┘

随机数范围: [0, 180)
- [0, 100) → 百度千帆
- [100, 180) → 阿里云
```

---

## 配置热更新

```python
# admin_routes.py

@router.post("/admin/model-mappings")
async def create_model_mapping(data: ModelMappingCreate):
    """添加模型映射后热更新"""
    
    # 1. 保存到数据库
    await db.execute("""
        INSERT INTO model_provider_mapping (...)
        VALUES (...)
    """)
    
    # 2. 热更新内存中的ModelPool
    pool = get_model_pool()
    await pool.reload_model(data.model_name)
    
    return {"status": "success"}


@router.put("/admin/providers/{provider_id}")
async def update_provider(provider_id: str, data: ProviderUpdate):
    """更新供应商后热更新所有相关模型"""
    
    # 1. 保存到数据库
    await db.update_provider(provider_id, data)
    
    # 2. 查找受影响的模型
    affected_models = await db.fetch("""
        SELECT DISTINCT model_name 
        FROM model_provider_mapping 
        WHERE provider_id = ?
    """, provider_id)
    
    # 3. 热更新这些模型的池
    pool = get_model_pool()
    for row in affected_models:
        await pool.reload_model(row["model_name"])
    
    return {"status": "success", "affected_models": len(affected_models)}
```

---

## 启动流程

```python
# main.py

@app.on_event("startup")
async def startup():
    # 1. 初始化数据库连接
    await init_db()
    
    # 2. 初始化ModelPool（关键！启动时加载所有配置）
    await init_model_pool()
    
    # 3. 启动后台任务（健康检查等）
    asyncio.create_task(health_check_loop())


@app.on_event("shutdown")
async def shutdown():
    await dispose_db()
```

---

## 对比总结

| 方案 | 每次请求数据库查询 | 权重计算时机 | 选择算法 | 复杂度 |
|------|-------------------|-------------|---------|--------|
| 原方案 | 是 | 运行时 | 实时排序 | 高 |
| 请求池方案 | 否（预热） | 预热时 | 缓存排序 | 高 |
| **当前方案** | **否（启动加载）** | **启动时** | **随机O(1)** | **低** |

### 优势

1. **零数据库查询**: 运行时全部内存操作
2. **O(1)选择**: 随机数直接定位，无需遍历
3. **雨露均沾**: 权重决定概率，长期看分配均匀
4. **简单易维护**: 无复杂生命周期管理
5. **热更新**: 配置变更实时生效

### 关键设计

```
启动时: 数据库 → 内存池 → 预计算权重范围
运行时: 随机数 → 区间定位 → 直接选择 → 发送请求
```
