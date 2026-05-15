# 流式响应 Token 统计修复

## 修改概述

为流式响应（streaming）添加了完整的 token 统计功能，包括：
- input_tokens
- output_tokens
- cache_read_tokens
- cache_creation_tokens

以及对应的成本统计。

## 主要修改

### 1. `execute_stream` 函数 (`routes_openai.py`)

**修改前：**
```python
async def execute_stream(...) -> AsyncGenerator[str, None]:
    # 只返回字符串行
    yield line
```

**修改后：**
```python
async def execute_stream(...) -> AsyncGenerator[tuple[str, dict | None], None]:
    # 返回 (line, usage) 元组
    yield line, usage
```

**功能：**
- 解析流中的 usage 信息
- 支持 OpenAI 格式（`data: {..."usage": {...}}`）
- 支持 Anthropic 格式（`message_delta` 和 `message_stop` 事件）
- 在流结束时返回 usage 信息

### 2. `/v1/chat/completions` 流式处理

**修改：**
- 在 `wrapped_stream()` 中收集 usage 信息
- 在 `finally` 块中解析 token usage
- 计算成本并记录到 metrics

**代码示例：**
```python
async for line, usage in stream:
    if usage:
        usage_info = usage
    if line:
        yield line
finally:
    # 提取 token usage
    token_usage = TokenUsage(
        input_tokens=usage_info.get("prompt_tokens", ...),
        output_tokens=usage_info.get("completion_tokens", ...),
        ...
    )
    # 计算成本
    costs = await get_cost_service().calculate(...)
    # 记录 metrics
    metrics.record(RequestLogCreate(
        input_tokens=token_usage.input_tokens,
        output_tokens=token_usage.output_tokens,
        ...
    ))
```

### 3. `/v1/responses` 流式处理

**同样修改：**
- 修改方式与 `/v1/chat/completions` 相同
- 在流结束时收集 usage 并记录

## 支持的 Usage 格式

### OpenAI 格式

流中的最后一个 chunk 包含：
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

通过 `message_delta` 或 `message_stop` 事件：
```json
{
  "type": "message_delta",
  "delta": {...},
  "usage": {
    "input_tokens": 100,
    "output_tokens": 50,
    "cache_read_input_tokens": 80,
    "cache_creation_input_tokens": 20
  }
}
```

## 注意事项

1. **流式响应的 usage 依赖上游返回**：
   - 如果上游服务不在流中返回 usage 信息，token 统计将为 0
   - 大部分 OpenAI 兼容服务都会在最后一个 chunk 中返回 usage

2. **成本计算**：
   - 使用 `cost_service.calculate()` 计算成本
   - 支持缓存 token 的成本计算

3. **错误处理**：
   - 如果流中发生错误，会记录错误状态（502）
   - usage 信息可能不完整

## 测试建议

重启服务后，发送流式请求测试：

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_KEY" \
  -d '{
    "model": "kimi-k2.5",
    "messages": [{"role": "user", "content": "Hello"}],
    "stream": true
  }'
```

然后检查数据库中的 `request_logs` 表，验证：
- `is_streaming` = 1（True）
- `input_tokens` 和 `output_tokens` 有值
- 成本字段已记录
