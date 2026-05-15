# 供应商模型映射自动创建

## 功能概述

当添加或更新供应商时，系统会自动：
1. 为每个支持的模型创建模型映射（Model Mapping）
2. 如果定价列表中不存在该模型（小写），则自动添加默认定价（Model Pricing）

## 修改内容

### 1. 创建供应商 (`POST /admin/providers`)

**自动创建逻辑：**
- 遍历 `supported_models` 列表中的每个模型
- 对每个模型：
  - 标准化模型名称（转换为小写）作为 `platform_model`
  - 保留原始名称作为 `provider_model`
  - 检查是否已存在模型映射，不存在则创建
  - 检查是否已存在定价记录（按小写 model_id），不存在则创建默认定价

**默认定价设置：**
- `model_id`: 小写模型名（如 "kimi-k2.5"）
- `display_name`: 原始模型名（如 "kimi-k2.5"）
- `input_cost_per_million`: "0"
- `output_cost_per_million`: "0"
- `cache_read_cost_per_million`: "0"
- `cache_creation_cost_per_million`: "0"
- `supports_streaming`: True
- `supports_vision`: False
- `supports_function_calling`: False
- `supports_json_mode`: False

**返回信息：**
```json
{
  "id": "provider_id",
  "message": "Provider created",
  "created_mappings": ["kimi-k2.5", "gpt-4o"],
  "created_pricings": ["kimi-k2.5"]
}
```

### 2. 更新供应商 (`PUT /admin/providers/{provider_id}`)

**自动创建逻辑：**
- 检测新增的模型（比较更新前后的 `supported_models`）
- 只为新添加的模型创建映射和定价
- 已有的模型不受影响

**返回信息：**
```json
{
  "message": "Provider updated",
  "created_mappings": ["new-model"],
  "created_pricings": ["new-model"]
}
```

## 使用示例

### 创建供应商

```bash
curl -X POST http://localhost:8000/admin/providers \
  -H "Authorization: Bearer ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Kimi Provider",
    "provider_type": "openai_compatible",
    "base_url": "https://api.moonshot.cn/v1",
    "api_key": "sk-xxx",
    "supported_models": ["kimi-k2.5", "kimi-k2", "moonshot-v1-8k"],
    "default_model": "kimi-k2.5"
  }'
```

**自动创建：**
- 3 个模型映射（kimi-k2.5, kimi-k2, moonshot-v1-8k）
- 3 个定价记录（如果不存在）

### 更新供应商

```bash
curl -X PUT http://localhost:8000/admin/providers/{provider_id} \
  -H "Authorization: Bearer ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "supported_models": ["kimi-k2.5", "kimi-k2", "moonshot-v1-8k", "kimi-k2.5-32k"]
  }'
```

**自动创建：**
- 只为新增的 "kimi-k2.5-32k" 创建映射和定价

## 注意事项

1. **模型名称标准化**
   - Platform model: 小写（如 "kimi-k2.5"）
   - Provider model: 原始名称（如 "kimi-k2.5"）
   - Model ID (定价): 小写（如 "kimi-k2.5"）

2. **避免重复创建**
   - 创建前会检查是否已存在
   - 更新时只处理新增的模型

3. **默认定价**
   - 新创建的定价默认价格为 0
   - 需要在管理界面手动设置实际价格

4. **模型能力**
   - 默认不支持 vision、function calling、json mode
   - 需要在管理界面手动开启
