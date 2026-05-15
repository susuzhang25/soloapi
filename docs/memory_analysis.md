# 内存占用分析

## 数据量估算

### 实际场景

假设一个中等规模的平台：

```
模型数量: 50个
每个模型的供应商数: 平均3个
总映射关系: 50 × 3 = 150条
```

### 内存占用计算

```python
@dataclass
class ProviderEndpoint:
    provider_id: str        # 36字节 (UUID)
    provider_name: str      # 约20字节 (如"百度千帆")
    provider_model: str     # 约30字节 (如"kimi-k2-5-api")
    anthropic_url: str      # 约60字节
    openai_url: str         # 约60字节
    weight: int             # 4字节
    # 总计: ~210字节/端点


class ModelPoolEntry:
    model_name: str         # 约20字节
    endpoints: List[ProviderEndpoint]  # 3个 × 210 = 630字节
    weight_ranges: List    # 3个 × 8 = 24字节
    total_weight: int       # 4字节
    # 总计: ~678字节/模型
```

### 总内存占用

```
50个模型 × 678字节 = 33,900字节 ≈ 34KB

加上Python对象开销 (约3-5倍):
34KB × 4 = 136KB

实际占用: 约 200KB - 1MB
```

**结论: 内存占用极小！**

---

## 对比其他缓存方案

| 方案 | 内存占用 | 性能 | 复杂度 |
|------|---------|------|--------|
| **启动加载** | ~1MB | O(1) | 低 |
| Redis缓存 | ~1MB + 网络开销 | O(1) + 网络延迟 | 中 |
| 每次查数据库 | 0 | 慢 (5-10ms) | 低 |
| 请求池预热 | ~10-100MB | O(1) | 高 |

---

## 大规模场景

即使是大型平台：

```
模型数量: 1000个
每个模型的供应商数: 平均5个
总映射关系: 5000条

内存占用: 5000 × 210字节 = 1.05MB
加上开销: ~5MB

仍然很小！
```

---

## 优化方案（按需加载）

如果确实担心内存，可以改为**按需加载 + LRU缓存**：

```python
from functools import lru_cache
from cachetools import TTLCache

class LazyModelPool:
    """按需加载的模型池"""
    
    def __init__(self, max_size=100, ttl=300):
        # 最多缓存100个模型，5分钟过期
        self._cache = TTLCache(maxsize=max_size, ttl=ttl)
        self._lock = asyncio.Lock()
    
    async def get_pool(self, model_name: str) -> ModelPoolEntry:
        """获取模型池（按需加载）"""
        
        # 1. 检查缓存
        if model_name in self._cache:
            return self._cache[model_name]
        
        # 2. 缓存未命中，从数据库加载
        async with self._lock:
            # 双重检查
            if model_name in self._cache:
                return self._cache[model_name]
            
            # 查询数据库
            endpoints = await self._load_from_db(model_name)
            
            # 构建池
            pool = ModelPoolEntry(model_name)
            for ep in endpoints:
                pool.add_endpoint(ep)
            
            # 放入缓存
            self._cache[model_name] = pool
            
            logger.info("model_pool_loaded_on_demand", model=model_name)
            return pool
    
    async def _load_from_db(self, model_name: str) -> List[ProviderEndpoint]:
        """从数据库加载单个模型的配置"""
        sql = """
        SELECT ...
        FROM model_provider_mapping
        WHERE model_name = ? AND is_enabled = TRUE
        """
        rows = await db.fetch(sql, model_name)
        return [ProviderEndpoint(**row) for row in rows]


# 使用
model_pool = LazyModelPool(max_size=100)  # 只缓存热门的100个模型

@router.post("/v1/messages")
async def create_message(request):
    model_name = request.json()["model"]
    
    # 按需加载，自动缓存
    pool = await model_pool.get_pool(model_name)
    endpoint = pool.select_by_random()
    ...
```

### 按需加载的优势

```
场景: 1000个模型，但每天只有100个被请求

启动加载方案:
- 启动时加载1000个 → 占用5MB
- 但只用到100个 → 浪费90%

按需加载方案:
- 只加载被请求的100个 → 占用500KB
- 节省90%内存

自动淘汰:
- 5分钟不用的模型自动从缓存移除
- 下次请求时重新加载
```

---

## 推荐方案

### 方案1: 全量加载（推荐中小规模）

```python
# 启动时加载所有
# 适合: 模型数 < 200
# 内存: < 1MB
# 性能: 最优

async def startup():
    await model_pool.load_from_db()  # 加载全部
```

### 方案2: 按需加载（推荐大规模）

```python
# 按需加载，LRU缓存
# 适合: 模型数 > 200，或内存敏感
# 内存: 可控（根据max_size）
# 性能: 几乎一样（只有首次加载有延迟）

model_pool = LazyModelPool(max_size=100, ttl=300)
```

### 方案3: 混合模式（推荐）

```python
class HybridModelPool:
    """混合模式: 热门模型常驻内存，冷门按需加载"""
    
    def __init__(self):
        # 常驻内存的热门模型（启动时加载）
        self._hot_pools: Dict[str, ModelPoolEntry] = {}
        
        # 冷门模型的LRU缓存
        self._cold_cache = TTLCache(maxsize=100, ttl=300)
        
        # 热门模型列表（可配置）
        self._hot_models = {"gpt-4o", "kimi-k2.5", "glm-5"}
    
    async def startup(self):
        """启动时只加载热门模型"""
        for model in self._hot_models:
            pool = await self._load_from_db(model)
            self._hot_pools[model] = pool
    
    async def get_pool(self, model_name: str) -> ModelPoolEntry:
        """获取模型池"""
        # 1. 先查热门
        if model_name in self._hot_pools:
            return self._hot_pools[model_name]
        
        # 2. 再查缓存
        if model_name in self._cold_cache:
            return self._cold_cache[model_name]
        
        # 3. 按需加载
        pool = await self._load_from_db(model_name)
        self._cold_cache[model_name] = pool
        return pool
```

---

## 实际建议

```
场景1: 模型数 < 100
→ 直接全量加载，内存<500KB，最简单

场景2: 模型数 100-500
→ 全量加载或按需加载都可以
→ 内存<2MB，可接受

场景3: 模型数 > 500
→ 推荐按需加载
→ 或混合模式（热门常驻+冷门按需）

场景4: 极端内存敏感
→ 按需加载 + 小缓存(max_size=50)
→ 每次请求可能查数据库，但内存最小
```

**我的建议**: 
- 先用全量加载，实现最简单
- 如果确实内存紧张，再改为按需加载
- 200个模型以内，内存占用<1MB，完全可接受
