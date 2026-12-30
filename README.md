# 道路缺陷巡检智能分析系统 — 环境安装与配置指南

> 更新日期：2026-12-29
> 面向道路巡检图片/视频，采用 **YOLO 轻量化粗筛 + VLM 精细判断 + 巡检助手问答 + 规范 RAG + 人工复核**，输出缺陷类别、严重度、判定依据、证据图/证据视频与巡检报告。
> 技术栈：Flask 3 + Bootstrap 5.3.3 + SQLAlchemy 2 + MySQL 8.4 + Redis 7.4 + MinIO + ONNX Runtime（Ultralytics 导出/推理）+ OpenAI 兼容 VLM。
> **算法约束：粗筛推理仅接受 `.onnx` 模型，`.pt` 等格式会被接口拒绝。**

本 README 聚焦**环境安装、配置与「每个环节改哪里、配什么、跑什么命令」**；功能细节分散在 `report/` 下各专题文档（见第 5 章索引）。

---

## 1. 环境安装与配置（详细）

### 1.1 软硬件前提

| 项目 | 本机基线（实测） | 说明 |
|---|---|---|
| 操作系统 | Ubuntu 22.04.5 LTS，x86_64 | 依赖 Docker 与本机二进制 MinIO |
| CPU / 内存 | Intel Xeon W-2225 4核8线程 / 30 GiB | 无 GPU 或 CUDA 不可用时自动回退 CPU 推理 |
| GPU | NVIDIA GTX 1050 Ti（约 2 GB 显存） | 驱动 580.196.07；当前容器命名空间下 `torch.cuda.is_available()==False`，ONNX Runtime 以 CPU 运行 |
| Python | Conda `yolomaster`，Python 3.12.4 | 已装 Flask 3.1.2、SQLAlchemy 2.1.10、PyMySQL、redis、minio、PyTorch 2.6+cu124、Ultralytics 8.4.199、OpenCV 4.12、Pillow、psutil、python-dotenv |
| 中间件 | Docker `mysql:8.4`、`redis:7.4-alpine`、`mediamtx`；本机原生 `bin/minio` | 离线镜像包见 `~/mnt/data/graduate/graduate-infra-images-20261226.tar.gz` |

### 1.2 安装 Conda Python 环境

```bash
# 已有 yolomaster 环境时直接激活，不要重复创建或重复安装核心包
conda activate yolomaster
python -V
python -c "import torch, flask, cv2, ultralytics; print(torch.__version__, flask.__version__, cv2.__version__, ultralytics.__version__)"
python -m pip check
```

若需重建环境，仅安装缺失依赖（以 `report/本机环境说明.md` 第 3 章版本为准），不要升级/替换已验证的核心包组合。

### 1.3 安装系统工具

```bash
ffmpeg -version | head -n 1     # 抽帧 / 证据视频（FFmpeg 4.4.2）
pdftotext -v 2>&1 | head -n 2   # 规范 PDF 文本层提取（poppler-utils）
libreoffice --version           # PDF 报告生成；缺失时 PDF 导出报错，Excel/JSON 仍可用
docker info --format '{{.ServerVersion}}'
```

### 1.4 安装与启动中间件

```bash
cd /home/yf/mnt/data/graduate/graduate_project

# 离线镜像首次导入（如本机已加载可跳过）
gzip -t "$HOME/mnt/data/graduate/graduate-infra-images-20261226.tar.gz"
docker load -i "$HOME/mnt/data/graduate/graduate-infra-images-20261226.tar.gz"

# Docker 容器（MySQL / Redis / MediaMTX；数据卷保留，不删卷）
infra/start-infra.sh
# 本机原生 MinIO（非容器，数据目录 ${HOME}/mnt/data/graduate/minio-data）
infra/start-minio.sh

docker ps --filter 'name=graduate-video-'
curl -fsS http://127.0.0.1:9000/minio/health/ready && echo " MinIO OK"
bin/mc admin info local-minio
```

端口一览：

| 服务 | 端口 | 说明 |
|---|---:|---|
| 前端 Flask | 8080 | 页面与统一 `/api/*` 入口 |
| 后端 Flask | 8081 | 真实业务 API 与 SSE |
| MySQL | 3306 | `graduate_video` 库，15 张业务表 |
| Redis | 6379 | 任务队列、Pub/Sub、去重锁、心跳 |
| MinIO API / Console | 9000 / 9001 | 对象存储与控制台，桶 `graduate-video` |
| MediaMTX | 8554 / 8888 / 8889 / 9997 | 可选 RTSP/HLS/WebRTC/API |

### 1.5 配置文件：位置、优先级与逐项说明

```bash
cd /home/yf/mnt/data/graduate/graduate_project
cp infra/.env.example infra/.env && chmod 600 infra/.env   # 中间件凭据
cp .env.example .env && chmod 600 .env                     # 应用、账号与算法配置
```

**加载优先级**：显式环境变量 > 根目录 `.env`（非空值） > `infra/.env`（中间件凭据）。`scripts/start-all.sh start` 会自动把 `.env.example` 中缺项补进根目录 `.env`（不覆盖已有值）。两个 `.env` 均被 `.gitignore` 排除，**严禁提交真实密码与密钥**。

**`infra/.env`（MySQL / Redis / MinIO 凭据，本机开发默认值）**：

| 变量 | 默认值 | 用途 |
|---|---|---|
| `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_DATABASE` | `127.0.0.1` / `3306` / `graduate_video` | 应用连接数据库 |
| `MYSQL_USER` / `MYSQL_PASSWORD` | `graduate_app` / `graduate_app_dev` | 业务 ORM 应用账号（`utf8mb4`） |
| `MYSQL_ROOT_PASSWORD` | `graduate_root_dev` | 仅容器初始化/管理用 |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_PASSWORD` / `REDIS_DB` | `127.0.0.1` / `6379` / `graduate_redis_dev` / `0` | 队列、Pub/Sub、去重锁；必须保留密码 |
| `MINIO_ENDPOINT` / `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | `127.0.0.1:9000` / `graduate_minio` / `graduate_minio_dev` | S3 API 与 Access Key |
| `MINIO_BUCKET` / `MINIO_SECURE` / `MINIO_DATA_DIR` | `graduate-video` / `false` / `${HOME}/mnt/data/graduate/minio-data` | 桶名、HTTP 连接、数据目录 |

> 注意：`infra/start-infra.sh` 中 MySQL/Redis 主机端口固定为 3306/6379；改 `.env` 端口不会自动改 Docker 映射。已初始化数据卷中的 MySQL 账号密码也不会随环境变量自动变化，需按 `report/数据库环境配置.md` 第 8 章用 SQL 更新。

**根目录 `.env`（应用、账号、算法）**：

| 变量 | 默认 / 本机值 | 用途与生效方式 |
|---|---|---|
| `BACKEND_API_BASE_URL` | `http://127.0.0.1:8081` | 留空为前端演示模式（`meta.source="demo"`）；填写后全量 `/api/*` 转发后端（`meta.source="mysql"`）。改后重启前端 |
| `APP_SECRET_KEY` | 空则临时随机 | HMAC 会话令牌签名密钥；**生产必须设置随机强密钥**。改后重启后端，旧令牌失效 |
| `AUTH_TOKEN_TTL_SECONDS` | `86400` | 令牌有效期；重置密码递增 `token_version` 撤销旧登录态 |
| `INIT_ADMIN_PASSWORD` / `INIT_REVIEWER_PASSWORD` / `INIT_INSPECTOR_PASSWORD` | 统一 `admin123456` | 首次初始化内置账号密码；**仅对尚未创建的账号生效**，已存在账号需通过前端「用户与权限」或 `PUT /api/users/<id>/password` 修改 |
| `FLASK_HOST` / `FLASK_PORT` / `FLASK_DEBUG` | `0.0.0.0` / `8080` / `false` | 前端监听地址与端口、调试开关 |
| `BACKEND_HOST` / `BACKEND_PORT` | `127.0.0.1` / `8081` | 后端监听地址 |
| `API_TIMEOUT_SECONDS` / `PROBE_TIMEOUT_SECONDS` | `5` / `1` | 前端代理超时 / TCP 探测超时 |
| `MAX_UPLOAD_MB` / `MAX_VIDEO_SECONDS` / `EVIDENCE_VIDEO_SECONDS` | `200` / `600` / `10` | 单文件上限（MB）/ 视频时长上限（秒）/ 证据视频半窗长度（秒） |
| `YOLO_WEIGHTS_DIR` / `YOLO_IMGSZ` / `YOLO_INFER_BATCH_SIZE` | `storage/models` / `640` / `1` | 权重缓存目录 / **必须与 ONNX 导出 imgsz 一致** / 批量大小（低显存保持 1） |
| `YOLO_COARSE_THRESHOLD` / `YOLO_UNAVAILABLE_FAIL` | `0.35` / `true` | 默认粗筛阈值（实际以任务字段为准）/ 权重加载失败时任务失败或降级 |
| `CUDA_VISIBLE_DEVICES` | 未设置 | 设 `""` 可强制 CPU；执行提供程序由 Ultralytics 自动选择 |
| `VLM_API_BASE_URL` / `VLM_API_KEY` / `VLM_MODEL` | 本机 `https://dashscope.aliyuncs.com/compatible-mode/v1` / `qwen3-vl-plus` | 精细判断端点（OpenAI 兼容 `/chat/completions`，只填到 `/v1`）；留空自动降级为 YOLO 粗筛 |
| `VLM_TIMEOUT_SECONDS` / `VLM_QUEUE_DELAY_THRESHOLD` | `20` / `15` | VLM 超时 / 队列积压降级阈值 |
| `ASSISTANT_MODEL` | 空（同 `VLM_MODEL`） | 巡检助手问答模型；与 VLM 共用 Base URL 与 API Key，异常时回退模板回答 |

查看后端实际生效的配置（确认改对了文件）：

```bash
conda run -n yolomaster python -c "
from backend.config import config
print('imgsz=', config.yolo_imgsz, 'weights_dir=', config.weights_dir,
      'minio=', config.minio_endpoint, '/', config.minio_bucket,
      'vlm=', bool(config.vlm_api_base_url and config.vlm_api_key))
"
```

### 1.6 一键启动、分项启停与状态

```bash
cd /home/yf/mnt/data/graduate/graduate_project
conda activate yolomaster

scripts/start-all.sh start --no-follow          # 中间件 → 建表初始化 → 后端 API + Worker → 前端
scripts/start-all.sh status                     # 状态、Worker 心跳、GPU/CUDA 探测
scripts/start-all.sh start --force              # 启动前清理 8080/8081 残留旧进程
scripts/start-all.sh logs [web|api|worker]      # 重新连接终端实时日志
scripts/start-all.sh restart --no-follow        # 全量重启
scripts/start-all.sh restart-api --no-follow    # 仅重启后端 API（路由/鉴权/日志生效）
scripts/start-all.sh restart-worker --no-follow # 仅重启 Worker（YOLO/VLM 管线生效）
scripts/start-all.sh restart-web --no-follow    # 仅重启前端（页面模板/静态资源/代理生效）
scripts/start-all.sh stop                       # 停止应用（不删数据卷）
scripts/start-all.sh stop --infra               # 同时停止 MySQL/Redis/MediaMTX/MinIO（保留数据卷）
```

> **改完代码必须重启对应进程**：前端模板/JS/CSS → `restart-web`；后端路由/鉴权/序列化 → `restart-api`；`backend/pipeline.py` 或算法逻辑 → `restart-worker`；浏览器还需 **Ctrl+F5** 刷新静态缓存。脚本会自动计算 `backend/**/*.py`、前端 `app.py`/`config.py`/`demo_data.py`/`static/js`/`templates` 的指纹（`infra/*.hash`），下次 `start` 时若代码变化会自动重启对应组件。

### 1.7 初始化业务表与内置账号

```bash
python scripts/init-db.py       # 幂等创建 15 张表 + 6 个缺陷类别 + 三级账号 + 占位模型 + 默认配置
```

内置账号（登录页支持身份选择与自助注册 `POST /api/register`）：

| 用户名 | 初始密码 | 角色 / 显示名 | 菜单与数据权限 |
|---|---|---|---|
| `admin` | `admin123456` | 管理员 / 系统管理员 | 全部菜单；全部项目 / 路段 / 任务 |
| `reviewer` | `admin123456` | 复核员 / 复核员-李工 | 仪表板、缺陷记录与复核、结果预览、运行监控；`G320、S103 路段` |
| `inspector` | `admin123456` | 巡检员 / 巡检员-王工 | 仪表板、检测数据、检测任务、缺陷记录、报告导出、巡检助手；`G320 项目` |

修改密码/权限：登录前端 →「用户与权限」页，或 `PUT /api/users/<id>/password`、`PUT /api/users/<id>`；`token_version` 递增后旧登录态自动失效。

### 1.8 连通性与算法自检

```bash
set -a; source infra/.env; set +a
conda run -n yolomaster python -c '
import os, pymysql, redis
from minio import Minio
c = pymysql.connect(host=os.getenv("MYSQL_HOST"), port=int(os.getenv("MYSQL_PORT")),
                    user=os.getenv("MYSQL_USER"), password=os.getenv("MYSQL_PASSWORD"),
                    database=os.getenv("MYSQL_DATABASE"), connect_timeout=5)
print("MySQL:", c.get_server_info()); c.close()
r = redis.Redis(host=os.getenv("REDIS_HOST"), port=int(os.getenv("REDIS_PORT")),
                password=os.getenv("REDIS_PASSWORD"), socket_connect_timeout=5, decode_responses=True)
print("Redis:", r.ping())
m = Minio(os.getenv("MINIO_ENDPOINT"), access_key=os.getenv("MINIO_ROOT_USER"),
          secret_key=os.getenv("MINIO_ROOT_PASSWORD"), secure=False)
print("MinIO:", [b.name for b in m.list_buckets()])
'

set -a; source .env; set +a
curl -sS "$VLM_API_BASE_URL/chat/completions" \
  -H "Authorization: Bearer $VLM_API_KEY" -H "Content-Type: application/json" \
  -d "{\"model\":\"$VLM_MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"回复 OK\"}],\"max_tokens\":16}"

curl -sS -c /tmp/rdi.cookie -X POST http://127.0.0.1:8080/api/login \
  -H 'Content-Type: application/json' -d '{"username":"admin","password":"admin123456"}'
curl -sS -b /tmp/rdi.cookie http://127.0.0.1:8080/api/health
```

`/api/health` 实时展示 MySQL/Redis/MinIO/FFmpeg/GPU/CPU/内存、队列长度、Worker 心跳、启用模型版本与 VLM 降级状态。

### 1.9 日志位置与排障

| 文件 | 内容 |
|---|---|
| `logs/yolo.log` / `logs/vlm.log` / `logs/task.log` / `logs/assistant.log` | 四域精细日志（10MB 滚动保留 5 份），记录算法是否运行、调用状态、耗时、bbox、token 与 `engine=llm\|template` |
| `logs/api-trace.log` | 前端代理与后端 API 逐条请求/响应行（方法、路径、状态码、耗时、用户） |
| `logs/backend-api.log` / `logs/backend-worker.log` / `logs/frontend.log` | 各进程 stdout/stderr 与未处理异常堆栈 |
| `logs/infra-start.log` | 基础设施启动记录 |

```bash
# 实时跟踪（默认同时跟踪 api-trace + worker + task + yolo + vlm + assistant）
scripts/start-all.sh logs
scripts/start-all.sh logs vlm          # 仅跟踪 VLM 精细判断
scripts/start-all.sh logs yolo         # 仅跟踪 YOLO 粗筛
scripts/start-all.sh logs assistant    # 仅跟踪巡检助手问答
scripts/start-all.sh logs algo         # 四域日志（yolo/vlm/task/assistant）
scripts/start-all.sh logs worker       # worker 主日志 + 四域日志
grep 'POST /api/login' logs/api-trace.log | tail -10
```

---

## 2. 功能概览（简版）

```text
图片/压缩包/视频/RTSP 上传 → EXIF/GPS + MinIO + MySQL
  → 巡检任务（模型、阈值、ROI 框选、抽帧、RAG、证据视频）→ Redis 队列 → Worker
  → YOLO 粗筛（ROI 过滤、轨迹聚合）→ VLM 精细判断（紧致 bbox + 规范 RAG，失败降级）
  → MySQL 缺陷落库 + MinIO 证据图/视频 → 人工复核/误报回流 → 报告/评估/审计
```

- 14 个业务页面 + 登录/注册页；三级角色（`admin` / `reviewer` / `inspector`），按角色与项目/路段/任务数据范围过滤。
- 巡检助手为复用 VLM API Key 的真实问答模型，注入真实业务统计；异常时回退模板。
- 功能详细说明与页面交互见 `report/` 下对应专题文档，本 README 不再展开。

---

## 3. 各环节配置与改动速查（改哪里 / 配什么 / 跑什么）

| 环节 / 功能 | 主要修改文件（代码 / 模板） | 配置文件与关键项 | 调用命令或 API | 详细文档 |
|---|---|---|---|---|
| 环境安装与中间件 | `infra/start-infra.sh`、`infra/start-minio.sh`、`scripts/start-all.sh` | `infra/.env`、根目录 `.env` | `infra/start-infra.sh`、`infra/start-minio.sh`、`scripts/start-all.sh start --no-follow` | 本文第 1 章、`report/数据库环境配置.md` |
| 账号、身份与注册 | `backend/routes/auth.py`、`backend/app.py`、`app.py`、`templates/login.html`、`layouts/topbar.html`、`static/js/shell.js` | `.env` 的 `INIT_*_PASSWORD`、`APP_SECRET_KEY` | `python scripts/init-db.py`、`POST /api/login`、`POST /api/register`、`POST /api/logout` | `report/后端架构说明.md` 5.8、`report/前端架构说明.md` 5.8 |
| 检测数据上传/解析 | `backend/routes/datasets.py`、`backend/pipeline.py:parse_dataset()`、`static/js/pages/data-management.js` | `.env` 的 `MAX_UPLOAD_MB`、`MAX_VIDEO_SECONDS` | `POST /api/datasets`、`scripts/start-all.sh restart-api` | `report/后端架构说明.md` 5.2 |
| YOLO ONNX 模型与类别 | `backend/pipeline.py:_yolo_predictor()`、`backend/routes/models.py`、`static/js/pages/models.js` | `.env` 的 `YOLO_WEIGHTS_DIR`、`YOLO_IMGSZ`、`YOLO_INFER_BATCH_SIZE`、`YOLO_UNAVAILABLE_FAIL`；`categories` 表 | `POST /api/models` → `/upload` 或 `/bind` → `/activate`；`scripts/start-all.sh restart-worker` | `report/算法接口说明.md` 第 2 章、`report/比较通用性的解决建议.md` 附录 |
| 巡检任务与 ROI | `backend/routes/tasks.py`、`backend/pipeline.py:run_task()`、`static/js/pages/tasks.js` | 任务表单（阈值、ROI `[[x1,y1],[x2,y2]]`、抽帧、RAG、证据视频） | `POST /api/tasks`、`POST /api/tasks/<id>/action`、`GET /api/stream/tasks/<id>` | `report/后端架构说明.md` 5.4、`report/前端架构说明.md` 5.4 |
| VLM 精细判断与提示词 | `backend/pipeline.py:_vlm_judge()`、`backend/routes/models.py`、`static/js/pages/models.js` | `.env` 的 `VLM_API_BASE_URL/VLM_API_KEY/VLM_MODEL/VLM_TIMEOUT_SECONDS/VLM_QUEUE_DELAY_THRESHOLD`；`vlm_prompt` 存 `system_settings` | `PUT /api/vlm-prompt`；`scripts/start-all.sh restart-api` + `restart-worker` | `report/算法接口说明.md` 第 3 章 |
| 巡检助手问答 | `backend/assistant.py`、`backend/routes/assistant.py`、`static/js/pages/assistant.js` | `.env` 的 `ASSISTANT_MODEL`（共用 `VLM_API_BASE_URL`/`VLM_API_KEY`） | `GET /api/stream/assistant?q=&mode=query\|draft`；`scripts/start-all.sh restart-api` | `report/算法接口说明.md` 3.5、`report/后端架构说明.md` 5.6 |
| 缺陷复核与证据 | `backend/routes/defects.py`、`backend/pipeline.py:_format_defect()`、`static/js/pages/defects.js` | `.env` 的 `EVIDENCE_VIDEO_SECONDS` | `PUT /api/defects/<id>`、`POST /api/defects/batch`、`GET /api/defects` | `report/后端架构说明.md` 5.5、`report/前端说明文档.md` 第 10 章 |
| 结果预览与双路叠加 | `backend/routes/defects.py:preview()`、`templates/pages/preview.html`、`static/js/pages/preview.js` | 按当前图片 `data_id` 与任务 ROI 自动同步 | `GET /api/preview?data_id=&task_id=` | `report/前端说明文档.md` 第 10 章 |
| 规范与 RAG | `backend/routes/standards.py`、`backend/rag.py`、`backend/routes/stream.py`、`static/js/pages/standards.js` | 任务 `rag_enabled`；规则库 `rules` 表 | `POST /api/standards`、`GET /api/stream/standards/<id>`、`POST /api/standards/<id>/bind` | `report/后端架构说明.md` 5.11 |
| 巡检报告与导出 | `backend/routes/reports.py`、`backend/reports.py`、`static/js/pages/reports.js`、`static/js/ui.js:downloadFile()` | `.env` 的 `MAX_UPLOAD_MB`；LibreOffice 用于 PDF | `POST /api/reports`、`GET /api/reports/export?format=csv\|xlsx\|json` | `report/后端架构说明.md` 5.13 |
| 模型与数据集评估 | `backend/routes/evaluation.py`、`static/js/pages/evaluation.js` | 基于复核确认/误报回流样本 | `GET /api/evaluation`、`POST /api/evaluation/run` | `report/后端架构说明.md` 5.14 |
| 审计与配置热重载 | `backend/security.py:audit()`、`backend/routes/system.py`、`static/js/pages/operations.js` | `system_settings` 表（`runtime_settings`、`reload_history`） | `GET /api/audit`、`GET/PUT /api/settings`、`POST /api/settings/reload` | `report/后端架构说明.md` 4.1/6.4 |
| 精细化日志 | `backend/algolog.py`、`backend/pipeline.py`、`backend/assistant.py`、`backend/routes/assistant.py` | `logs/*.log`（10MB 滚动保留 5 份，`.gitignore` 排除） | `tail -f logs/yolo.log logs/vlm.log logs/task.log logs/assistant.log` | `report/日志说明文档.md` |

---

## 4. 验证命令与常见问题

```bash
cd /home/yf/mnt/data/graduate/graduate_project
conda activate yolomaster

python scripts/init-db.py           # 幂等建表与初始化
python tests/backend_smoke_test.py  # 真实 MySQL/Redis/MinIO 全链路
python tests/smoke_test.py          # 前端演示态（BACKEND_API_BASE_URL 留空）
npm run check:js                     # 18 个业务 JS 语法检查
```

| 现象 | 排查方向 |
|---|---|
| 前端仍显示「演示模式」、`meta.source="demo"` | 根目录 `.env` 中 `BACKEND_API_BASE_URL` 未设置或为空；修改后重启前端 |
| 登录报「用户名不存在 / 密码错误 / 身份不一致」 | 使用 `admin` / `reviewer` / `inspector` + `admin123456`，并核对登录页所选身份；已改密码用「用户与权限」页或 `PUT /api/users/<id>/password` 重置；口令与身份问题见 `report/日志说明文档.md` |
| 登录报 502「后端服务不可达」 | 对齐 `BACKEND_API_BASE_URL` 与实际后端端口，执行 `scripts/start-all.sh restart-api --no-follow` |
| 上传模型报「仅支持 ONNX 模型文件」 | 系统只允许 `.onnx`；训练侧导出步骤见 `report/比较通用性的解决建议.md` 附录 |
| 删除模型报「请先停用该模型再删除」 | 先 `POST /api/models/<id>/deactivate` 停用启用中的模型 |
| 任务失败提示 `InvalidProtobuf ... is not a loadable ONNX model` | 启用了占位/损坏的 `.onnx`；改用真实 `rdd2022.onnx` 后对失败任务点「重试」（重试已跳过重复缺陷） |
| 缺陷全部标记「未精细判断」 | `VLM_API_BASE_URL`/`VLM_API_KEY` 为空、模型不支持 `image_url`、调用超时或队列超过 `VLM_QUEUE_DELAY_THRESHOLD`；查 `logs/vlm.log` |
| 预测类别全部落到同一类 | 权重 `names` 与 `categories.code/name` 不一致；调整类别字典或 `backend/pipeline.py:_map_class()` |
| PDF 报告生成失败 | 系统缺少 `libreoffice`；可安装或改用 Excel/JSON 导出 |
| 任务卡在「等待调度」 | `scripts/start-all.sh status` 看 Worker 心跳，查 `logs/backend-worker.log` 与 `logs/task.log` |
| 网页「运行监控」检测不到 CUDA | 当前进程命名空间无法访问 NVIDIA 驱动或 CUDA 版本不匹配；CPU 回退不影响 ONNX 推理，仅速度较慢 |
| 显存不足 | 在导出与 `.env` 中同步降低 `YOLO_IMGSZ`、降低 `YOLO_INFER_BATCH_SIZE`，设 `CUDA_VISIBLE_DEVICES=""` 强制 CPU；VLM 改用云端/独立节点 |
| 上传/查询 30 秒超时 | 多为数据库连接池耗尽；`backend/db.py` 已通过请求上下文自动关闭只读会话并调整池参数，重启后端 API 生效 |

---

## 5. 文档索引

| 文档 | 内容 |
|---|---|
| [`report/本机环境说明.md`](./report/本机环境说明.md) | 本机硬件、端口、Python 包与实测状态 |
| [`report/数据库环境配置.md`](./report/数据库环境配置.md) | MySQL / Redis / MinIO 参数、持久化、备份与恢复 |
| [`report/后端架构说明.md`](./report/后端架构说明.md) | 真实后端结构、15 张表 ORM、API 契约与扩展指南 |
| [`report/前端架构说明.md`](./report/前端架构说明.md) | 前端结构、页面脚本分布与交互同步 |
| [`report/前端说明文档.md`](./report/前端说明文档.md) | UI 规范、组件与 2026-12-29 交互补充 |
| [`report/算法接口说明.md`](./report/算法接口说明.md) | ONNX / VLM 请求响应格式、替换清单与问答模型 |
| [`report/比较通用性的解决建议.md`](./report/比较通用性的解决建议.md) | 自定义 Ultralytics 导出 ONNX、系统内注册启用步骤（附录） |
| [`report/日志说明文档.md`](./report/日志说明文档.md) | 四域精细化日志内容、作用与排查手册 |
| [`report/技术文档.md`](./report/技术文档.md) / [`report/新需求文档.md`](./report/新需求文档.md) | 系统技术对接与业务需求/验收 |
| [`report/技术功能文档.md`](./report/技术功能文档.md) / [`巡检功能和界面分析.doc`](./巡检功能和界面分析.doc) | 按界面说明整理的功能/界面/技术栈/实现方式摘要，附 `面试技术提问.md` Q1~Q15 参考答案 |
