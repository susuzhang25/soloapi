# 前端供应商管理更新

## 修改内容

### 1. ProviderManagementView.vue

修改了 `submitForm` 函数，在创建或更新供应商后显示自动创建的模型映射和定价信息。

**创建供应商时：**
- 显示成功消息："Provider created: {name}"
- 如果创建了模型映射，追加："Created X model mapping(s): model1, model2"
- 如果创建了定价记录，追加："Created X pricing record(s): model1, model2"

**更新供应商时：**
- 显示成功消息："Provider updated: {name}"
- 如果新增模型并创建了映射，追加详细信息
- 如果新增模型并创建了定价，追加详细信息

## 示例消息

### 创建供应商
```
Provider created: Kimi Provider
Created 3 model mapping(s): kimi-k2.5, kimi-k2, moonshot-v1-8k
Created 3 pricing record(s): kimi-k2.5, kimi-k2, moonshot-v1-8k
```

### 更新供应商（新增模型）
```
Provider updated: Kimi Provider
Created 1 model mapping(s): kimi-k2.5-32k
Created 1 pricing record(s): kimi-k2.5-32k
```

### 更新供应商（无新增模型）
```
Provider updated: Kimi Provider
```

## 注意事项

1. 消息支持多行显示（使用 `\n` 换行）
2. 只显示本次操作创建的内容
3. 已存在的模型不会重复创建，也不会在消息中显示
