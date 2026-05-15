# Token 统计修复总结

## 问题
模型的 token 统计功能失效，所有请求的 input/output tokens 都显示为 0。

## 根本原因
在 `routes_openai.py` 和 `routes_anthropic.py` 中，虽然计算了 `token_usage` 和 `costs`，但在调用 `metrics.record()` 时没有传入这些字段。

## 修复内容

### 1. OpenAI 路由 (`routes_openai.py`)

#### `/v1/chat/completions` 端点
- 修复了主请求和 fallback 请求的 token 记录
- 添加了缓存 token 统计（cache_read_tokens, cache_creation_tokens）
- 添加了成本记录（input_cost_usd, output_cost_usd, cache_read_cost_usd, cache_creation_cost_usd, total_cost_usd）

#### `/v1/responses` 端点
- 同样修复了主请求和 fallback 请求的 token 和成本记录
- 添加了缓存 token 支持

### 2. Anthropic 路由 (`routes_anthropic.py`)

#### `/v1/messages` 端点
- 修复了同步请求的 token 记录
- 添加了缓存 token 统计（支持 Anthropic 的 cache_read_input_tokens 和 cache_creation_input_tokens 格式）
- 添加了成本记录

## 支持的 Token 类型

现在所有端点都支持以下 token 统计：

1. **input_tokens**: 输入 token 数
2. **output_tokens**: 输出 token 数
3. **cache_read_tokens**: 缓存命中 token 数（从缓存读取）
4. **cache_creation_tokens**: 缓存创建 token 数（写入缓存）

## 支持的成本类型

1. **input_cost_usd**: 输入成本
2. **output_cost_usd**: 输出成本
3. **cache_read_cost_usd**: 缓存读取成本
4. **cache_creation_cost_usd**: 缓存创建成本
5. **total_cost_usd**: 总成本

## 响应格式兼容性

代码现在支持从以下响应格式中提取 token 信息：

### OpenAI 格式
```json
{
  "usage": {
    "prompt_tokens": 100,
    "completion_tokens": 50,
    "prompt_cache_hit_tokens": 80,
    "prompt_cache_miss_tokens": 20
  }
}
```

### Anthropic 格式
```json
{
  "usage": {
    "input_tokens": 100,
    "output_tokens": 50,
    "cache_read_input_tokens": 80,
    "cache_creation_input_tokens": 20
  }
}
```

## 已知限制

**流式响应 (streaming)** 的 token 统计目前仍为 0，因为：
- 流式响应的 usage 信息通常在最后一个 chunk 中
- 需要额外的逻辑来解析和汇总流中的 usage 信息
- 这是一个较大的改动，建议后续单独实现

## 测试建议

重启服务后，可以通过以下方式验证修复：

1. 发送一个非流式请求
2. 检查数据库中的 `request_logs` 表
3. 验证 `input_tokens` 和 `output_tokens` 字段是否正确记录
4. 如果使用支持缓存的模型（如 Claude 3.5 Sonnet），验证缓存 token 是否被记录

## 数据库字段

确保 `request_logs` 表有以下字段：
- `input_tokens` (int)
- `output_tokens` (int)
- `cache_read_tokens` (int)
- `cache_creation_tokens` (int)
- `input_cost_usd` (str)
- `output_cost_usd` (str)
- `cache_read_cost_usd` (str)
- `cache_creation_cost_usd` (str)
- `total_cost_usd` (str)

这些字段在 `RequestLog` 模型中已定义。
