# Docker 部署指南

## 快速开始

### 使用 Docker Compose（推荐）

```bash
# 克隆仓库
git clone https://github.com/jiugecode/jiugeapi.git
cd jiugeapi

# 启动服务
docker-compose up -d

# 查看日志
docker-compose logs -f

# 停止服务
docker-compose down
```

### 纯 Docker 运行

```bash
# 拉取镜像
docker pull ghcr.io/jiugecode/jiugeapi-gateway:latest

# 运行容器
docker run -d \
  --name jiugeapi-gateway \
  -p 8000:8000 \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/logs:/app/logs \
  -e APP_ENV=production \
  ghcr.io/jiugecode/jiugeapi-gateway:latest
```

## 配置说明

### 环境变量

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `APP_ENV` | `production` | 运行环境 |
| `DB_PATH` | `/app/data/api_gateway.db` | 数据库路径 |
| `LOG_LEVEL` | `info` | 日志级别 |

### 数据卷

| 路径 | 说明 |
|------|------|
| `/app/data` | SQLite 数据库文件 |
| `/app/logs` | 应用日志文件 |

### 端口

| 端口 | 说明 |
|------|------|
| `8000` | API 服务端口 |

## 部署步骤

### 1. 准备服务器

```bash
# 安装 Docker
curl -fsSL https://get.docker.com | sh

# 安装 Docker Compose
sudo curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
sudo chmod +x /usr/local/bin/docker-compose
```

### 2. 创建工作目录

```bash
mkdir -p ~/jiugeapi
cd ~/jiugeapi

# 下载 docker-compose.yml
wget https://raw.githubusercontent.com/jiugecode/jiugeapi/main/docker-compose.yml

# 创建数据目录
mkdir -p data logs
```

### 3. 启动服务

```bash
docker-compose up -d
```

### 4. 验证部署

```bash
# 检查容器状态
docker-compose ps

# 测试健康检查
curl http://localhost:8000/health

# 查看日志
docker-compose logs -f --tail 100
```

## 更新升级

```bash
# 拉取最新镜像
docker-compose pull

# 重启服务
docker-compose up -d

# 查看更新日志
docker-compose logs -f --tail 50
```

## 故障排查

### 容器无法启动

```bash
# 查看详细日志
docker-compose logs --no-color

# 检查端口冲突
netstat -tlnp | grep 8000

# 检查权限
docker-compose exec jiugeapi-gateway ls -la /app/data
```

### 数据库问题

```bash
# 进入容器检查数据库
docker-compose exec jiugeapi-gateway sqlite3 /app/data/api_gateway.db ".tables"

# 备份数据库
docker-compose exec jiugeapi-gateway sqlite3 /app/data/api_gateway.db ".backup /app/data/backup.db"
```

### 性能问题

```bash
# 查看资源使用
docker stats jiugeapi-gateway

# 重启容器
docker-compose restart
```

## 高级配置

### 使用 Nginx 反向代理

```nginx
server {
    listen 80;
    server_name api.yourdomain.com;

    location / {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

### 使用 HTTPS

```bash
# 使用 certbot
sudo certbot --nginx -d api.yourdomain.com
```

### 监控和告警

```yaml
# docker-compose.yml 扩展
services:
  prometheus:
    image: prom/prometheus:latest
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml
    ports:
      - "9090:9090"
  
  grafana:
    image: grafana/grafana:latest
    ports:
      - "3000:3000"
    volumes:
      - grafana_data:/var/lib/grafana
```

## 安全建议

1. **更改默认端口**：修改 docker-compose.yml 中的端口映射
2. **启用防火墙**：限制 8000 端口的访问
3. **定期备份**：设置自动备份脚本
4. **更新镜像**：定期执行 `docker-compose pull` 更新

## 许可证

MIT License
