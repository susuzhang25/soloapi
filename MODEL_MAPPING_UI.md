# 模型映射设置功能

## 功能概述

在添加/编辑供应商时，管理员可以自定义模型映射，将平台模型名称映射到供应商的实际模型名称。

## 前端修改

### 1. ProviderFormValues 接口 (provider-api.ts)

添加了 `model_mappings` 字段：
```typescript
export interface ModelMappingItem {
  platform_model: string
  provider_model: string
}

export interface ProviderFormValues {
  // ... existing fields ...
  model_mappings: ModelMappingItem[]
}
```

### 2. buildCreatePayload (provider-api.ts)

修改了 payload 构建逻辑：
- 优先使用用户自定义的模型映射
- 对于未设置映射的模型，自动生成映射（小写 -> 原始名称）
- 将映射信息发送到后端

### 3. ProviderManagementView.vue

添加了模型映射设置区域：

**UI 组件：**
- "添加映射" 按钮：添加新的映射条目
- 映射列表：每个映射包含两个输入框
  - Platform model: 平台使用的模型名称（小写）
  - Provider model: 供应商实际的模型名称
- 删除按钮：删除映射条目
- 自动映射预览：显示根据支持模型自动生成的映射

**方法：**
- `addModelMapping()`: 添加新的映射条目
- `removeModelMapping(index)`: 删除指定索引的映射
- `getProviderModelForPlatform()`: 获取平台模型对应的供应商模型

**计算属性：**
- `parsedSupportedModels`: 解析支持模型文本框中的模型列表

## 后端修改

### ProviderCreate 模型 (provider.py)

添加了 `model_mappings` 字段：
```python
class ProviderCreate(SQLModel):
    # ... existing fields ...
    model_mappings: Optional[dict[str, str]] = Field(default_factory=dict)
    # platform_model -> provider_model
```

### create_provider (routes_admin.py)

修改了映射创建逻辑：
1. 如果用户提供了自定义映射，优先使用
2. 对于未设置映射的模型，自动生成（小写 -> 原始名称）
3. 为所有映射创建 ModelMapping 记录

## 使用示例

### 场景 1：自定义映射

**支持模型：**
```
kimi-k2.5
kimi-k2
```

**自定义映射：**
- Platform: `kimi-k2.5` → Provider: `kimi-k2.5-latest`
- Platform: `kimi-k2` → Provider: `kimi-k2-turbo`

**结果：**
- 用户请求 `kimi-k2.5` → 映射到 `kimi-k2.5-latest`
- 用户请求 `kimi-k2` → 映射到 `kimi-k2-turbo`

### 场景 2：自动映射

**支持模型：**
```
gpt-4o
gpt-4o-mini
```

**无自定义映射**

**结果：**
- 自动生成映射：
  - `gpt-4o` → `gpt-4o`
  - `gpt-4o-mini` → `gpt-4o-mini`

### 场景 3：混合映射

**支持模型：**
```
kimi-k2.5
gpt-4o
claude-3-opus
```

**自定义映射：**
- Platform: `kimi-k2.5` → Provider: `kimi-k2.5-latest`

**结果：**
- `kimi-k2.5` → `kimi-k2.5-latest`（自定义）
- `gpt-4o` → `gpt-4o`（自动生成）
- `claude-3-opus` → `claude-3-opus`（自动生成）

## 界面截图

```
支持模型
[每行一个模型，或用逗号分隔。例如：gpt-4o, gpt-4o-mini]

模型映射
[添加映射]
设置平台模型名称到供应商模型名称的映射。如果不设置，将使用小写的模型名作为平台模型。

暂无自定义映射，将自动使用小写模型名

[自动生成的映射预览]
gpt-4o → gpt-4o
gpt-4o-mini → gpt-4o-mini
```

或设置映射后：

```
模型映射
[添加映射]
设置平台模型名称到供应商模型名称的映射。如果不设置，将使用小写的模型名作为平台模型。

[Platform model input] [Provider model input] [X]
kimi-k2.5          →   kimi-k2.5-latest

[自动生成的映射预览]
kimi-k2 → kimi-k2
```

## 注意事项

1. **映射优先级**：自定义映射 > 自动生成映射
2. **大小写**：platform_model 存储为小写，provider_model 保持原样
3. **默认值**：如果不设置映射，使用小写的模型名作为 platform_model
4. **唯一性**：同一供应商内 platform_model 不能重复
