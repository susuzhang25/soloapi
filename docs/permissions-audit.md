# SoloAPI 权限审计与优化报告

审计日期：2026-06-06

## 范围

本次审计覆盖后端认证、授权、工作区隔离、产品域隔离、用户自助接口、管理员接口、支付/订单接口、数据库资源接口、部署集成和网关代理鉴权路径。重点文件包括：

- `backend/apps/gateway/api/deps.py`
- `backend/apps/gateway/api/auth.py`
- `backend/apps/gateway/api/user.py`
- `backend/apps/gateway/proxy/_auth.py`
- `backend/apps/workspaces/permissions.py`
- `backend/apps/products/api_workspace.py`
- `backend/apps/billing/api_user.py`
- `backend/apps/databases/api_workspace.py`
- `backend/apps/gateway/api/admin*.py`
- `backend/apps/users/api_admin.py`
- `backend/soloapi/settings.py`
- `backend/soloapi/urls.py`

## 权限模型现状

SoloAPI 当前权限模型分为四层：

1. 平台管理员：`_require_admin` 通过 Bearer session token 认证，并调用 `is_platform_admin()` 判断平台管理员。
2. 登录用户：`_require_auth` 校验 Bearer session token，并写入 `request.api_user`。
3. 工作区角色：`get_workspace_role()` 从 `WorkspaceMember` 查询 `owner/admin/developer/viewer`。
4. 产品用户：`ProductUser` 将普通用户绑定到指定 `WorkspaceProduct`，网关 API key 也带有 `workspace_product` 和 `product_user` 上下文。

## 已覆盖的关键控制

- 管理员接口大多统一使用 `_require_admin`。异步 `test_provider()` 没有装饰器，但显式调用 `_require_admin_check()`。
- 用户接口大多统一使用 `_require_auth`。
- 产品工作区接口普遍先校验 `workspace_id` 与 `workspace_product_id` 绑定关系，再检查工作区角色。
- 产品用户自助 API key、钱包、订单、用量路径使用 `_active_product_user_or_403()` 校验账号与产品绑定关系。
- 生产环境安全配置覆盖了生产 SECRET 强制、`DEBUG=False`、安全 Cookie、HSTS、`X_FRAME_OPTIONS=DENY`。
- API key 认证使用基于 `SECRET_KEY` 的 HMAC digest，同时支持 legacy digest 迁移。
- 网关产品上下文可检查 account、product_user、workspace_product、workspace、product definition 状态。

## 高优先级发现

### 1. 工作区管理员可绑定任意全局部署集成

位置：

- `backend/apps/products/api_workspace.py:2144`
- `backend/apps/products/api_workspace.py:2185`
- `backend/apps/gateway/models.py:658`

`DeploymentIntegration` 是全局模型，没有 `workspace`、`owner_account` 或可见范围字段。产品部署绑定创建和更新时只按 `deployment_integration_id` 获取对象，没有校验该集成是否允许当前工作区使用。

影响：

- 任意工作区 `owner/admin` 只要知道或枚举到 integration id，就可能把自己的产品绑定到其他团队或平台级 SSH/Cloudflare/Tencent 集成。
- 这会造成跨租户资源引用、部署目标泄露、潜在供应链或域名接管风险。

建议：

- 给 `DeploymentIntegration` 增加归属字段，例如 `scope`、`workspace`、`owner_account`。
- 增加统一 helper：`deployment_integration_for_workspace_or_404(account, workspace, integration_id, provider=None)`。
- 产品部署绑定、域名 DNS、数据库服务、备份目标等所有使用 integration id 的路径必须调用该 helper。
- 对平台级共享 integration 显式建 allowlist，而不是默认所有工作区可用。

### 2. 产品域名管理可使用任意全局 DNS 集成

位置：

- `backend/apps/products/api_workspace.py:1538`
- `backend/apps/products/api_workspace.py:1540`

创建产品域名时按 `deployment_integration_id` 查找 Cloudflare/Tencent 集成，仅限制 provider 类型，没有限制该集成归属或可见范围。

影响：

- 工作区管理员可能使用其他工作区或平台的 DNS 凭据创建/修改域名记录。
- 如果配合托管域名自动写 DNS，可能引发跨租户 DNS 操作。

建议：

- 与发现 1 使用同一 integration ownership helper。
- `managed_domain` 还应校验 `base_domain` 是否属于该 integration 的授权 zone。
- 在 `DeploymentIntegration.metadata` 中保存已验证 zone 清单，并在写 DNS 前强制匹配。

### 3. 数据库服务可引用任意全局部署集成

位置：

- `backend/apps/databases/api_workspace.py:114`
- `backend/apps/databases/api_workspace.py:351`
- `backend/apps/databases/api_workspace.py:397`

数据库服务创建/更新通过 `_integration_or_none()` 查找 `DeploymentIntegration`，该 helper 只校验对象存在，不校验当前工作区是否可使用。

影响：

- 工作区管理员可将数据库服务挂到非本工作区的 SSH 或 Cloudflare integration。
- 后续数据库创建、重试、备份、schema 刷新可能在错误的外部资源上执行。

建议：

- `_integration_or_none()` 改为接收 `workspace` 和 `account`，并校验 integration scope。
- 对 `cloudflare_d1`、`ssh_docker` 等不同 source type 做 provider 与 scope 双重校验。
- 数据库服务响应中继续使用 masked secret，但不要把不属于当前工作区的 integration metadata 暴露给工作区成员。

### 4. 用户订单接口没有始终绑定当前产品上下文

位置：

- `backend/apps/billing/api_user.py:329`
- `backend/apps/billing/api_user.py:367`
- `backend/apps/billing/api_user.py:438`
- `backend/apps/billing/api_user.py:455`

这些接口先解析当前产品上下文，但订单查询主要按 `user=request.api_user` 过滤，没有在所有路径中强制 `workspace_product` 和 `product_user` 与当前上下文一致。

影响：

- 同一账号加入多个产品时，访问某个产品域名可能看到或操作同账号在其他产品下的订单。
- 这属于跨产品数据混淆，尤其影响充值订单列表、支付、同步和票据读取。

建议：

- 在 `_commerce_product_context()` 返回后，所有订单查询统一追加：
  - `account=request.api_user`
  - `workspace_product=product_context.workspace_product`
  - `product_user=product_context.product_user`
- 增加回归测试：同一用户加入两个 `WorkspaceProduct`，在产品 A 域名下不能看到、支付、同步、取消或读取产品 B 订单。

### 5. 用户日志、配额、Dashboard 仍按 legacy user 聚合

位置：

- `backend/apps/gateway/api/user.py:189`
- `backend/apps/gateway/api/user.py:218`
- `backend/apps/gateway/api/user.py:245`

用户请求日志、请求配额和 dashboard 统计按 `user=request.api_user` 聚合，没有始终限制当前 `workspace_product/product_user`。

影响：

- 同一用户跨多个产品时，用户中心可能展示其他产品的日志、配额或统计。
- 如果产品域名面向外部客户，这会破坏产品级数据隔离预期。

建议：

- 将用户中心所有产品相关读写改为先解析 `_user_product_context_or_403()`。
- 日志查询使用 `account`、`workspace_product`、`product_user` 三字段过滤。
- legacy `user` 字段只作为兼容补充，不应作为产品域用户视图的主权限边界。

## 中优先级发现

### 6. 平台管理员判定默认接受 `role="admin"`

位置：

- `backend/apps/workspaces/permissions.py:10`
- `backend/soloapi/settings.py:348`

`PLATFORM_ADMIN_REQUIRE_SUPERUSER` 在 cloud edition 默认开启，但 open source 默认关闭。关闭时，只要账号 `role="admin"` 即可成为平台管理员。

影响：

- 如果任何用户管理路径、导入脚本或数据修复流程可写 `role`，平台权限边界会弱于 Django `is_superuser`。
- 当前管理员 API 可修改其他用户 `role`，需要严格限制谁能调用以及是否允许降级/升级最后一个管理员。

建议：

- 默认将平台管理员限定为 `is_superuser=True`。
- 将业务角色和平台超级管理员拆分：`role="admin"` 只表示业务管理角色，平台管理另用 `is_superuser` 或专门权限位。
- 管理员更新用户角色时禁止自我降权导致系统无管理员，也禁止非 superuser 创建/提升平台管理员。

### 7. 网关产品上下文严格模式默认关闭

位置：

- `backend/soloapi/settings.py:344`
- `backend/soloapi/settings.py:345`
- `backend/apps/gateway/proxy/_auth.py:107`

`GATEWAY_USE_PRODUCT_CONTEXT=True`，但 `GATEWAY_PRODUCT_CONTEXT_STRICT=False`。严格模式关闭时，缺少产品上下文的 API key 仍可通过 `resolve()` 返回 `None`。

影响：

- legacy API key 可以继续绕过产品上下文要求。
- 新旧 API key 混用时，配额、计费、日志和产品隔离容易退回用户级边界。

建议：

- 新部署默认开启 `GATEWAY_PRODUCT_CONTEXT_STRICT=True`。
- 对历史 key 提供一次性迁移命令，迁移失败的 key 标记 inactive。
- 在创建外部 user key、internal product key 时增加数据库约束和测试，确保上下文完整。

### 8. CSRF 全局豁免依赖 token 认证假设

位置：

- `backend/soloapi/urls.py:105`
- `backend/soloapi/urls.py:123`
- `backend/soloapi/urls.py:125`

Ninja API 通过 `csrf_exempt_api_urls()` 整体免 CSRF，注释说明这些 API 使用 token 认证。当前多数接口确实使用 Bearer token，但 auth endpoint、OAuth callback、email code endpoint 是公开接口。

影响：

- 如果未来新增 cookie/session 认证接口，容易在免 CSRF 路径下引入风险。
- 公开 auth endpoint 需要更强的节流和审计。

建议：

- 将 CSRF 豁免限定到确认为 Bearer/API-key 认证的 API。
- 给公开 auth endpoint 增加 IP + email 维度限流。
- 增加路由扫描测试：非 auth 公开接口必须显式标记 public，其他接口必须带 `_require_auth` 或 `_require_admin`。

### 9. Session token 只有 TTL，没有撤销/轮换机制

位置：

- `backend/apps/gateway/api/deps.py:39`
- `backend/apps/gateway/api/deps.py:43`
- `backend/apps/gateway/api/deps.py:67`

登录 token 存入 Redis 或进程 fallback，TTL 为 7 天。当前没有 logout、全量撤销、密码修改后撤销旧 token、管理员禁用后清理 token 的集中机制。

影响：

- token 泄露后，在 TTL 内持续有效。
- 密码重置、账号降权或状态变更依赖请求时重新读取用户状态，不能主动清理 token。

建议：

- 引入 session 表或 token version 字段。
- 修改密码、重置密码、禁用用户、角色变更时递增 token version 或删除 session。
- 对 fallback store 增加容量限制，并在生产环境禁用进程内 fallback。

## 低优先级发现

### 10. 产品用户密码重置和余额调整缺少双人复核/审计事件

位置：

- `backend/apps/products/api_workspace.py:1233`
- `backend/apps/products/api_workspace.py:1261`

工作区 owner/admin 可重置产品用户密码和调整余额。代码写入 ledger metadata，但没有统一审计事件或二次确认策略。

建议：

- 增加 `SecurityAuditEvent` 或复用业务审计日志。
- 记录 operator、target、workspace_product、request_id、reason、before/after。
- 对大额余额调整增加阈值确认或平台管理员策略。

### 11. 管理员敏感操作缺少细粒度权限

当前 `_require_admin` 覆盖提供商密钥、备份恢复、用户密码重置、部署集成、支付配置等高风险操作。

建议：

- 在平台管理员下拆分权限：`billing_admin`、`security_admin`、`deployment_admin`、`support_admin`。
- provider key reveal、backup restore、payment secret update 等操作只允许最高权限。
- 在 UI 和 API 同时执行权限裁剪。

## 优化路线

### P0：补齐跨租户资源边界

- 为 `DeploymentIntegration` 建立 scope/ownership。
- 所有 integration id 引用路径统一校验 workspace 可见性。
- 用户订单、日志、配额、dashboard 全部按当前产品上下文过滤。

### P1：收紧平台管理员和网关上下文

- 默认启用 `PLATFORM_ADMIN_REQUIRE_SUPERUSER=True`。
- 新部署默认启用 `GATEWAY_PRODUCT_CONTEXT_STRICT=True`。
- 增加 legacy key 迁移和拒绝策略。

### P2：自动化权限回归

- 增加路由装饰器扫描测试。
- 增加跨工作区、跨产品、跨 integration 的 IDOR 测试。
- 增加用户多产品订单/日志隔离测试。

### P3：审计与运维控制

- 增加敏感操作审计事件。
- 增加 session revoke/logout/token version。
- 增加公开 auth endpoint 限流。

## 建议测试矩阵

- 非登录用户访问 `/api/user/*`、`/api/admin/*` 应返回 401。
- 普通用户访问 `/api/admin/*` 应返回 403。
- workspace viewer 只能读，不能写产品、数据库、域名、部署绑定。
- workspace developer 只能创建允许的开发资源，不能修改支付、域名、成员、部署集成。
- workspace admin A 不能绑定 workspace B 或平台私有 integration。
- 同一用户加入产品 A/B，在产品 A 域名下不能看到或操作产品 B 的订单、日志、配额、钱包、API key。
- legacy API key 在 strict mode 下不能访问网关。
- 密码重置、账号禁用、角色变更后旧 session 不再可用。

## 结论

当前代码已经具备基础认证、平台管理员保护、工作区角色检查和产品用户上下文，但跨租户资源归属仍不够强，主要风险集中在全局 `DeploymentIntegration` 被工作区接口直接引用，以及用户视图仍存在 legacy user 维度聚合。建议先完成 P0 项，尤其是 integration ownership 和用户产品上下文过滤，再推进平台管理员收紧、strict gateway context、审计事件和自动化权限测试。
