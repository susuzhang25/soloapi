"""Users app - 用户管理模块

导入说明：
- User 模型目前定义在 gateway.models 中（历史遗留问题）
- 请使用 from apps.users.models import User 导入
- 不要直接从 gateway.models 导入

注意：不要在 __init__.py 中导入模型，会导致循环导入问题
"""

default_app_config = 'apps.users.apps.UsersConfig'

__all__ = []
