# 生产部署

## 前置条件

- Docker Engine + Compose v2
- 域名 DNS 已指向服务器
- 防火墙开放 80/443
- 已准备 `fullchain.pem` 和 `privkey.pem`

## 配置

```bash
cp .env.production.example .env.production
```

修改数据库密码、`JWT_SECRET`、管理员密码和域名。`DASHSCOPE_API_KEY` 通过宿主机环境变量注入，不写入 Compose 文件：

```bash
export DASHSCOPE_API_KEY="..."
```

将证书放入：

```text
deploy/certs/fullchain.pem
deploy/certs/privkey.pem
```

仅本机 HTTP 调试时，把 `compose.yaml` 中 frontend 的 nginx 配置挂载改为：

```text
./deploy/nginx/http-only.conf:/etc/nginx/conf.d/default.conf:ro
```

## 启动

```bash
docker compose --env-file .env.production up -d --build
docker compose --env-file .env.production ps
curl -k https://your-domain/health
```

首次启动会自动执行 Alembic 迁移和幂等种子脚本。生产环境保持：

```env
SEED_DEMO_DATA=false
```

## 备份与恢复

```bash
chmod +x deploy/backup.sh deploy/restore.sh
./deploy/backup.sh ./backups
./deploy/restore.sh ./backups/mysql-xxxx.sql.gz ./backups/app-data-xxxx.tar.gz
```

备份包含 MySQL、知识库上传文件和 Chroma。恢复期间后端和前端会短暂停止。建议将备份同步到独立加密存储，并定期演练恢复。

## 上线检查

- 修改所有示例密码和 JWT 密钥
- 仅允许 HTTPS 对外访问
- 数据库不对公网暴露
- 为 `/health` 配置监控
- 每日执行备份并验证文件完整性
- 定期检查登记证失效、处置任务逾期和知识文档失败预警
