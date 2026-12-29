## 0. 环境配置办法（置顶速查）

> 依据 [`report/本机环境说明.md`](./report/本机环境说明.md)、[`report/数据库环境配置.md`](./report/数据库环境配置.md)、[`report/后端架构说明.md`](./report/后端架构说明.md)、[`report/前端架构说明.md`](./report/前端架构说明.md) 与当前代码同步，2026-12-29 更新。完整步骤见第 2~5 章。

**① Python 环境**：复用 Conda `yolomaster`（Python 3.12.4，已含 Flask 3.1.2、SQLAlchemy 2.1.10、PyMySQL、redis、minio、PyTorch 2.6+cu124、Ultralytics 8.4.199、OpenCV 4.12、Pillow、psutil、python-dotenv），不要重复安装核心包；系统工具需 FFmpeg 4.4.2、`pdftotext`、LibreOffice（PDF 报告）。

**② 中间件配置文件**：

```bash
cd /home/yf/mnt/data/graduate/graduate_project
cp infra/.env.example infra/.env && chmod 600 infra/.env   # MySQL / Redis / MinIO 本机凭据
cp .env.example .env && chmod 600 .env                     # 应用、账号与算法配置
```

加载优先级：**显式环境变量 > 根目录 `.env`（非空值） > `infra/.env`**；两个文件均被 `.gitignore` 排除，严禁提交真实口令。`infra/.env` 关键项：`MYSQL_HOST/PORT/DATABASE/USER/PASSWORD`、`REDIS_HOST/PORT/PASSWORD`、`MINIO_ENDPOINT/ROOT_USER/ROOT_PASSWORD/BUCKET/DATA_DIR`。根目录 `.env` 关键项：`BACKEND_API_BASE_URL=http://127.0.0.1:8081`（留空为演示模式）、`APP_SECRET_KEY`、`INIT_*_PASSWORD`（统一 `admin123456`）、`VLM_API_BASE_URL/VLM_API_KEY/VLM_MODEL`、`ASSISTANT_MODEL`（可选，留空同 `VLM_MODEL`）、`YOLO_IMGSZ=640`。

**③ 一键启动与检查**：

```bash
conda activate yolomaster
scripts/start-all.sh start --no-follow     # 中间件 → 建表初始化 → 后端 API(8081)+Worker → 前端(8080)
scripts/start-all.sh status                # 服务状态、Worker 心跳、GPU/CUDA 探测
scripts/start-all.sh restart-api --no-follow   # 仅重启后端（新增 API/鉴权/日志生效）
scripts/start-all.sh restart-worker --no-follow # 仅重启 Worker（YOLO/VLM 管线生效）
python scripts/init-db.py                  # 幂等建表与字典/三级账号初始化
```

前端访问 `http://127.0.0.1:8080`，默认账号 `admin` / `reviewer` / `inspector`，初始密码均为 `admin123456`（登录页支持身份选择与新用户注册，注册与 VLM 共用同一 API Key）。端口：前端 8080、后端 8081、MySQL 3306、Redis 6379、MinIO API/Console 9000/9001、MediaMTX 8554/8888/8889/9997。

**④ 连通性与算法自检**：

```bash
set -a; source infra/.env; set +a
conda run -n yolomaster python -c 'import os,pymysql,redis; from minio import Minio; c=pymysql.connect(host=os.getenv("MYSQL_HOST"),port=int(os.getenv("MYSQL_PORT")),user=os.getenv("MYSQL_USER"),password=os.getenv("MYSQL_PASSWORD"),database=os.getenv("MYSQL_DATABASE"),connect_timeout=5); print("MySQL:",c.get_server_info()); c.close(); r=redis.Redis(host=os.getenv("REDIS_HOST"),port=int(os.getenv("REDIS_PORT")),password=os.getenv("REDIS_PASSWORD"),socket_connect_timeout=5,decode_responses=True); print("Redis:",r.ping()); m=Minio(os.getenv("MINIO_ENDPOINT"),access_key=os.getenv("MINIO_ROOT_USER"),secret_key=os.getenv("MINIO_ROOT_PASSWORD"),secure=False); print("MinIO:",[b.name for b in m.list_buckets()])'
set -a; source .env; set +a
curl -sS "$VLM_API_BASE_URL/chat/completions" -H "Authorization: Bearer $VLM_API_KEY" -H "Content-Type: application/json" -d "{\"model\":\"$VLM_MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"回复 OK\"}],\"max_tokens\":16}"
```

YOLO 推理**仅接受 `.onnx`**（推荐 `opset=17`、`imgsz=640` 与 `YOLO_IMGSZ` 一致），上传 `.pt` 返回 400；VLM 与巡检助手共用 `VLM_API_BASE_URL` / `VLM_API_KEY`，默认模型 `qwen3-vl-plus`（对话型视觉模型），可设 `ASSISTANT_MODEL` 单独覆盖。

**⑤ 运行日志**：`logs/yolo.log`、`logs/vlm.log`、`logs/task.log`、`logs/assistant.log` 按域记录 YOLO/VLM/任务/问答实际运行与状态（10MB 滚动保留 5 份，详见 [`report/日志说明文档.md`](./report/日志说明文档.md)）；`logs/api-trace.log`、`logs/backend-api.log`、`logs/backend-worker.log`、`logs/frontend.log` 记录请求与进程异常。

---

# 道路缺陷巡检智能分析系统

> 更新日期：2026-12-27
> 面向道路巡检图片/视频，采用 **YOLO 轻量化粗筛 + VLM 精细判断 + 规范 RAG + 人工复核**，输出缺陷类别、严重度、判定依据、证据图/证据视频与巡检报告。
> 技术栈：Flask 3 + Bootstrap 5.3.3 + SQLAlchemy 2 + MySQL 8.4 + Redis 7.4 + MinIO + ONNX Runtime（Ultralytics 导出/推理）+ OpenAI 兼容 VLM。
> **算法约束：粗筛推理仅接受 `.onnx` 模型，`.pt` 等格式会被接口拒绝。**

---

## 1. 项目介绍

### 1.1 业务链路

```text
图片 / 压缩包 / 视频 / RTSP 上传
  ↓  EXIF/GPS 解析、MinIO 存储、MySQL 元数据
巡检检测任务（模型、阈值、ROI、抽帧、RAG、证据视频开关）
  ↓  Redis 队列 → Worker
YOLO 粗筛（ROI 过滤、跨帧去重、轨迹聚合）
  ↓
VLM 精细判断（裁剪/全帧 + 规范 RAG 规则注入；不可用时降级保留 YOLO 结果）
  ↓  类别 / 严重度 / 判定依据 / 置信度 / 几何量化 / 参数快照
MySQL 缺陷落库 + MinIO 裁剪图/叠加图/证据视频（FFmpeg 前后约 10s MP4）
  ↓
人工复核（确认/修正/误报/备注）→ 样本回流 → 审计日志
  ↓
巡检报告（PDF/Excel/JSON/CSV）与模型版本评估、灰度切换
```

### 1.2 角色与核心功能

| 角色 | 职责 |
|---|---|
| 巡检员 | 上传检测数据、创建/启停任务、查看缺陷与预览、导出报告、使用巡检助手 |
| 复核员 | 缺陷复核确认/修正、误报标记、样本回流 |
| 管理员 | 用户与权限、缺陷类别、YOLO 模型版本与权重、VLM 提示词、评定规范、系统配置与热重载、审计日志 |

系统包含 14 个业务页面（仪表板、运行监控、检测数据、检测任务、结果预览、缺陷复核、报告导出、类别与模型、规范与 RAG、模型评估、巡检助手、用户权限、审计日志、系统配置）+ 登录页，全部 REST/SSE 接口在 `backend/routes/`。

### 1.3 目录结构

```text
graduate_project/
├── app.py                    # 前端 Flask 入口：页面路由 + 演示 API + 真实后端全量代理
├── config.py                 # 前端配置（读取 infra/.env 与 .env）
├── demo_data.py              # 演示数据，同时是前后端字段契约参考
├── backend/                  # 真实后端服务（独立 Flask 应用 + Worker）
│   ├── app.py / worker.py    # 应用工厂 / Redis 队列消费者
│   ├── orm.py / db.py        # 15 张业务表 ORM 与会话管理
│   ├── pipeline.py           # 解析、YOLO、VLM、证据、单次持久化（算法接口所在）
│   ├── rag.py / reports.py / assistant.py
│   ├── security.py / cache.py / storage.py / serializers.py
│   └── routes/               # 12 个 REST/SSE 蓝图
├── templates/ / static/      # Jinja 模板、本地化 Bootstrap 5.3.3、原生 JS/SVG
├── infra/                    # MySQL/Redis/MediaMTX/MinIO 启动脚本与 .env.example
├── scripts/                  # init-db.py、start-all.sh、start-backend.sh、JS 检查与 vendor 同步
├── tests/                    # smoke_test.py（演示态）、backend_smoke_test.py（真实链路）
└── report/                   # 需求、环境、前后端架构、算法接口与技术文档
```

### 1.4 两种运行模式

| `BACKEND_API_BASE_URL` | 模式 | 数据来源 | 说明 |
|---|---|---|---|
| 留空 | 演示模式 | `demo_data.DEMO` 内存数据，`meta.source="demo"` | 无需后端即可独立预览；登录不做凭据校验 |
| `http://127.0.0.1:8081` | 真实模式 | MySQL + MinIO，`meta.source="mysql"` | `app.py` 将全部 `/api/*`（含上传、SSE、Cookie）转发后端 |

切换只需修改根目录 `.env`，前端页面与 JS 无需改动。

---

## 2. 环境准备

- **Python 环境**：Conda `yolomaster`（Python 3.12.4，已装 Flask 3.1.2、SQLAlchemy 2.1.10、PyMySQL、redis、minio、PyTorch 2.6+cu124、Ultralytics 8.4.199、OpenCV、Pillow、psutil、python-dotenv 等）；不要重复安装已有核心包。
- **基础服务**：Docker（MySQL 8.4、Redis 7.4、MediaMTX）+ 本机原生 MinIO 二进制 `bin/minio`（`infra/start-minio.sh` 启动）。
- **系统工具**：FFmpeg 4.4.2（抽帧/证据视频）、`pdftotext`（规范 PDF 文本层）、LibreOffice（PDF 报告生成，缺失时 PDF 导出会报明确错误，Excel/JSON 仍可用）。
- **端口一览**：

| 服务 | 端口 | 说明 |
|---|---:|---|
| 前端 Flask | 8080 | 页面与统一 `/api/*` 入口 |
| 后端 Flask | 8081 | 真实业务 API 与 SSE |
| MySQL | 3306 | `graduate_video` 库，15 张业务表 |
| Redis | 6379 | 任务队列、Pub/Sub、去重锁、心跳 |
| MinIO API / Console | 9000 / 9001 | 对象存储与控制台，桶 `graduate-video` |
| MediaMTX | 8554 / 8888 / 8889 / 9997 | 可选 RTSP/HLS/WebRTC/API |

---

## 3. 数据库与中间件：启动与配置

### 3.1 配置文件

```bash
cd /home/yf/mnt/data/graduate/graduate_project
cp infra/.env.example infra/.env && chmod 600 infra/.env   # MySQL / Redis / MinIO 凭据
cp .env.example .env && chmod 600 .env                     # 应用与算法配置
```

配置加载优先级：**显式环境变量 > 根目录 `.env`（非空值） > `infra/.env`（中间件凭据）**。执行 `scripts/start-all.sh start` 时会自动把 `.env.example` 中的应用/算法配置项补齐到根目录 `.env`（不覆盖已有值）；中间件账号密码只保留在 `infra/.env`。两个文件均被 `.gitignore` 排除，严禁提交真实密码与密钥。

`infra/.env` 关键项（本机开发默认值见 `infra/.env.example`）：

| 变量 | 用途 |
|---|---|
| `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_DATABASE` | 默认 `127.0.0.1:3306` / `graduate_video` |
| `MYSQL_USER` / `MYSQL_PASSWORD` / `MYSQL_ROOT_PASSWORD` | 应用账号 `graduate_app` 与初始化 root 口令 |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_PASSWORD` | 默认 `127.0.0.1:6379`，必须保留密码认证 |
| `MINIO_ENDPOINT` / `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` / `MINIO_BUCKET` | 默认 `127.0.0.1:9000` / `graduate-video` |
| `MINIO_DATA_DIR` / `MINIO_BIND_ADDRESS` | MinIO 数据目录与绑定地址（默认回环地址） |

### 3.2 启动基础服务

```bash
infra/start-infra.sh
```

该脚本会**删除并重建** `graduate-video-mysql`、`graduate-video-redis`、`graduate-video-mediamtx` 容器（数据卷保留），再启动本机 `bin/minio`。单独重启 MinIO 用 `infra/start-minio.sh`。

### 3.3 初始化业务表与账号

```bash
conda activate yolomaster
python scripts/init-db.py
```

幂等创建 15 张业务表（`users`、`datasets`、`categories`、`models`、`tasks`、`defects`、`standards`、`rules`、`evaluations`、`reports`、`audit_logs`、`chat_sessions`、`chat_messages`、`feedback_samples`、`system_settings`），并写入 6 个缺陷类别、三级账号、占位模型与默认配置。

初始密码从根目录 `.env` 的 `INIT_ADMIN_PASSWORD`、`INIT_REVIEWER_PASSWORD`、`INIT_INSPECTOR_PASSWORD` 读取（已统一预置为 `admin123456`）；留空时随机生成并只在首次运行时打印一次。默认账号名：`admin`、`reviewer`、`inspector`，详见 3.5 节。

### 3.4 连通性验证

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
```

### 3.5 统一初始账号与密码（仅本机开发）

**先记这一组即可登录系统**：账号 `admin`，密码 `admin123456`（管理员，全部菜单与全部项目/路段/任务权限）。

系统内置三个角色，**首次初始化统一使用同一初始密码 `admin123456`**（来自根目录 `.env` 与 `.env.example` 中的 `INIT_*_PASSWORD`；数据库仅存 PBKDF2-SHA256 加盐哈希，不存明文）：

| 用户名 | 初始密码 | 角色 / 显示名 | 菜单与数据权限 |
|---|---|---|---|
| `admin` | `admin123456` | 管理员 / 系统管理员 | 全部菜单；全部项目 / 路段 / 任务 |
| `reviewer` | `admin123456` | 复核员 / 复核员-李工 | 仪表板、缺陷记录与复核、结果预览、运行监控；`G320、S103 路段` |
| `inspector` | `admin123456` | 巡检员 / 巡检员-王工 | 仪表板、检测数据、检测任务、缺陷记录、报告导出、巡检助手；`G320 项目` |

中间件默认凭据（来自 `infra/.env.example`，与系统账号分开管理）：

| 组件 | 账号 | 密码 | 地址与说明 |
|---|---|---|---|
| MySQL root（仅管理/初始化） | `root` | `graduate_root_dev` | `127.0.0.1:3306`，由 `MYSQL_ROOT_PASSWORD` 设置 |
| MySQL 应用账号 | `graduate_app` | `graduate_app_dev` | `127.0.0.1:3306/graduate_video`，`utf8mb4`，业务 ORM 使用此账号 |
| Redis | 无用户名 | `graduate_redis_dev` | `127.0.0.1:6379`，`REDIS_PASSWORD`，数据库 `0` |
| MinIO 管理员 / S3 Access Key | `graduate_minio` | `graduate_minio_dev` | API `http://127.0.0.1:9000`，Console `http://127.0.0.1:9001`，桶 `graduate-video` |

#### 在哪里修改

| 要改什么 | 修改位置 | 生效方式 |
|---|---|---|
| **系统统一初始密码**（新建账号时使用） | 根目录 `.env` 中的 `INIT_ADMIN_PASSWORD`、`INIT_REVIEWER_PASSWORD`、`INIT_INSPECTOR_PASSWORD`（模板 `.env.example` 已统一设为 `admin123456`） | 改后重新执行 `python scripts/init-db.py`；**仅对尚未创建的账号生效**，已存在账号不会被覆盖；若这些变量留空，首次初始化会随机生成并只打印一次 |
| **已创建系统用户的密码 / 菜单 / 数据权限** | 登录前端 →「用户与权限」页；或接口 `PUT /api/users/<id>/password`、`PUT /api/users/<id>` | 立即生效；重置密码会递增 `token_version`，旧登录态自动失效 |
| 内置账号的角色 / 菜单 / 数据范围默认值 | `scripts/init-db.py` 的 `USERS` 列表 | 仅影响首次初始化的新账号 |
| MySQL / Redis / MinIO 账号与密码 | `infra/.env`（模板 `infra/.env.example`） | 修改后重启对应容器（`infra/start-infra.sh`）；注意 **MySQL 已初始化数据卷中的账号密码不会随环境变量自动变化**，需按 `report/数据库环境配置.md` 第 8 章用 SQL 更新现有账号 |
| 会话令牌签名密钥 | 根目录 `.env` 的 `APP_SECRET_KEY` | 重启后端后生效，旧令牌失效需重新登录 |
| YOLO / VLM 算法参数 | 根目录 `.env`（见第 5 章） | 重启后端 / Worker |

> 安全提示：以上统一初始密码与中间件默认口令仅供本机隔离开发，严禁提交到 Git 或用于生产；部署到共享或生产环境前必须全部替换为随机强密码并启用 TLS。`.env` 与 `infra/.env` 已被 `.gitignore` 排除。

---

## 4. 后端服务：启动与配置

### 4.1 启动

```bash
scripts/start-backend.sh start     # 启动后端 API (8081) 与 Redis 队列 Worker
scripts/start-backend.sh status    # 查看运行状态与 PID
scripts/start-backend.sh stop      # 停止 API 与 Worker
```

日志分别位于 `logs/backend-api.log`、`logs/backend-worker.log`；PID 位于 `infra/backend-api.pid`、`infra/backend-worker.pid`。也可分开运行：`python -m backend.app` 与 `python -m backend.worker`。精细化算法与业务日志按域分写在 `logs/yolo.log`、`logs/vlm.log`、`logs/task.log`、`logs/assistant.log`（说明见 `report/日志说明文档.md`）；请求追踪在 `logs/api-trace.log`。

### 4.2 后端配置项（根目录 `.env`）

| 变量 | 默认 | 说明 |
|---|---:|---|
| `BACKEND_HOST` / `BACKEND_PORT` | `127.0.0.1` / `8081` | 后端监听地址，供前端代理访问 |
| `APP_SECRET_KEY` | 空则临时随机 | HMAC 会话令牌签名密钥；**生产必须设置随机强密钥**，重启后不失效 |
| `AUTH_TOKEN_TTL_SECONDS` | `86400` | 令牌有效期（秒）；重置密码会递增 `token_version` 撤销旧登录态 |
| `MAX_UPLOAD_MB` | `200` | 单文件上传上限（图片/视频/`.onnx`/PDF） |
| `MAX_VIDEO_SECONDS` | `600` | 视频时长上限；超限标记解析失败并保留原因 |
| `EVIDENCE_VIDEO_SECONDS` | `10` | 缺陷触发前后证据视频半窗长度（秒） |
| `API_TIMEOUT_SECONDS` / `PROBE_TIMEOUT_SECONDS` | `5` / `1` | 前端代理超时与健康探测 TCP 超时 |

认证方式：登录页可选择身份（管理员/复核员/巡检员）并自助注册新账号（`POST /api/register`，注册时可选角色，成功后自动登录）；登录成功后后端通过 `Set-Cookie: rdi_auth_token=<HMAC 令牌>` 下发 HttpOnly Cookie；前端代理透传 Cookie，浏览器访问 8080 即可完成鉴权。除 `/api/login`、`/api/register`、`/api/health` 外全部接口需登录，`/api/users`、`/api/audit`、`/api/settings` 仅管理员可访问。顶栏与侧栏均随当前登录身份实时显示。

### 4.3 健康检查

```bash
curl -sS -c /tmp/rdi.cookie -X POST http://127.0.0.1:8081/api/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"admin123456"}'
curl -sS -b /tmp/rdi.cookie http://127.0.0.1:8081/api/health
```

`/api/health` 实时探测 MySQL、Redis、MinIO、FFmpeg、GPU/CUDA、CPU/内存，并展示 Redis 队列长度、Worker 心跳、启用模型版本与 VLM 降级状态。

---

## 5. 算法服务：启动与配置

算法接口位于 `backend/pipeline.py` 的 `_yolo_predictor()` 与 `_vlm_judge()`，完整请求/响应格式、格式转换与替换清单见 **`report/算法接口说明.md`**。

### 5.1 算法注册：ONNX 模型从导出到部署的详细步骤

> **只允许 `.onnx` 推理**：`POST /api/models`、`POST /api/models/<id>/upload`、`POST /api/models/<id>/activate` 与 Worker 加载均强制校验 `.onnx` 后缀；上传 `.pt` 会返回 400。推理由 Ultralytics + ONNX Runtime 执行，无需在 Worker 中安装自定义网络模块。

#### 步骤 0：把训练模型导出为 ONNX 并核对类别

在拥有训练环境（含自定义 Ultralytics 模块）的机器上运行：

```python
from ultralytics import YOLO

model = YOLO("/home/yf/mnt/data/graduate/my-yolo-master/run2/train-ours-RDD2022China/weights/best.pt")                     # 或自定义结构 + 训练权重的 .pt
model.model.names = {0: "D00", 1: "D10", 2: "D20", 3: "D40"}
model.export(format="onnx", imgsz=640, opset=17, simplify=False)
```

- 推荐 `opset=17`、`imgsz=640`（与 `.env` 中 `YOLO_IMGSZ` 保持一致）；不要使用 `simplify=True` 以免自动安装 `onnxslim` 与本机 PyTorch 依赖冲突。
- 导出后自检 `names` 与类别顺序：`YOLO("best.onnx").names` 必须包含你的缺陷类别名，且与数据库 `categories` 的 `name` 或 `code` 对应（默认：裂缝 `crack`、坑槽 `pothole`、车辙 `rutting`、沉陷 `subsidence`、井盖破损 `manhole`、标线缺失 `marking`）；否则后端 `_map_class()` 无法正确映射。
- 单帧自检：`YOLO("best.onnx").predict(cv2.imread("sample.jpg"), imgsz=640, verbose=False)` 能正常输出 `boxes`。
- **自定义 Ultralytics 模块的处理**：导出后 ONNX 已固化网络结构，部署端不再需要自定义 Python 类；导出失败（不支持的算子、动态 shape、`names` 丢失等）见 [`report/比较通用性的解决建议.md`](./report/比较通用性的解决建议.md)。

#### 步骤 1：区分「数据库登记」与「本地文件上传」

页面上看起来都是「模型」，实际是**两个完全不同的动作**，请按顺序做：

| 顺序 | 页面按钮 / 操作 | 数据去哪 | 对应 API | 说明 |
|---|---|---|---|---|
| 1 | 「+ 新建模型版本」→ 填写名称、版本、ONNX 文件名 → 保存 | **只写 MySQL**（`models` 表元数据） | `POST /api/models` | **不上传任何文件**，仅登记一条版本记录；保存后列表里出现的数字 ID（如 `1`）就是 `<模型ID>` |
| 2 | 在该行点击「上传 / 选择 ONNX」 | **二选一**：① 从**本地磁盘**上传 `.onnx` 到 MinIO；② 若 MinIO/数据库已有 `.onnx` 对象，**直接在下拉框选择绑定**，无需重复上传 | ① `POST /api/models/<id>/upload`<br>② `GET /api/models/objects` + `POST /api/models/<id>/bind` | 两种方式都会把 `models.object_key` 回写 MySQL；Worker 首次推理时从 MinIO 下载到 `YOLO_WEIGHTS_DIR` 本地缓存 |
| 3 | 「灰度切换 / 启用」 | 更新 MySQL `models.enabled`，经 Redis 广播热重载 | `POST /api/models/<id>/activate` | 使该版本成为唯一启用模型 |
| 4 | 「停用」 | 将 `models.enabled` 置为 `False` | `POST /api/models/<id>/deactivate` | 启用中的模型不可删除，需先停用再删除或切换其它版本 |

后端在 MinIO 中只读取一个固定位置的对象：

```text
桶：graduate-video
对象：models/<模型ID>/<登记文件名>.onnx
```

- `<模型ID>`：第 1 步登记后列表中的数字 ID（例如 `1`），或 `POST /api/models` 返回的 `item.id`。
- `<登记文件名>.onnx`：第 1 步表单中填写的 `file` 字段（例如 `road_defect_v2.3.1.onnx`），需与第 2 步上传的本地文件名一致。

| 第 1 步表单字段（MySQL） | 第 2 步上传后（MinIO 对象路径，示例 ID=1） | 回写数据库字段 | Worker 本地缓存 |
|---|---|---|---|
| `file=road_defect_v2.3.1.onnx` | `graduate-video/models/1/road_defect_v2.3.1.onnx` | `models.object_key` | `YOLO_WEIGHTS_DIR/road_defect_v2.3.1.onnx` |

> **如果保存或上传时仍提示「必须为 .pt 文件」/「仅支持上传 YOLO .pt 权重文件」**：说明运行的进程还是**旧代码**，按下面顺序排查：
> 1. 前端演示模式：确认根目录 `.env` 中有 `BACKEND_API_BASE_URL=http://127.0.0.1:8081`，重启前端（`scripts/start-all.sh restart` 或 `python app.py`），页面右上角应为「数据直连」且响应 `meta.source="mysql"`。
> 2. 后端旧进程占用 8081：修改代码后未重启后端，或端口仍被旧后端进程占用。执行 `scripts/start-backend.sh stop`，若仍提示端口占用则 `fuser -k -n tcp 8081`，再 `scripts/start-backend.sh start`；然后用 `curl -sS -b /tmp/rdi.cookie http://127.0.0.1:8081/api/version` 验证返回 `"inference": "onnx_only"`。

**方式 A（推荐，完全不用手工操作 MinIO）**：通过页面完成上述 1→2→3 三步。

1. 确认系统已启动：`scripts/start-all.sh start`，浏览器打开 `http://127.0.0.1:8080`，用 `admin / admin123456` 登录，确认右上角为「数据直连」。
2. 「+ 新建模型版本」：填写名称 `RoadDefect-YOLO`、版本 `v2.3.1`、ONNX 文件名 `road_defect_v2.3.1.onnx` → 保存。**此时仅写入 MySQL，MinIO 里还没有文件**，记下新行的数字 ID（假设是 `1`）。
3. 在该行点击「上传 / 选择 ONNX」：
   - 若本地有文件，选「从本地上传 .onnx 文件」并选择 `road_defect_v2.3.1.onnx` → 后端写入 MinIO `graduate-video/models/1/road_defect_v2.3.1.onnx`；
   - 若数据库/MinIO 中已有 `.onnx` 对象（例如 `weights/rdd2022.onnx` 已放入 MinIO），选「从 MinIO 已有对象中选择」并在下拉框直接选中 → 后端调用 `POST /api/models/1/bind` 绑定，无需重复上传。
   两种方式都会回写 `models.object_key` 与审计日志。
4. 点击「灰度切换 / 启用」，此时该版本成为唯一启用的模型；需要删除或换版本时先点「停用」（`POST /api/models/<id>/deactivate`），因为启用中的模型禁止删除。

等价 API 示例（ID 请换成你实际得到的数字，注意三步注释）：

```bash
curl -sS -c /tmp/rdi.cookie -X POST http://127.0.0.1:8080/api/login \
  -H 'Content-Type: application/json' -d '{"username":"admin","password":"admin123456"}'

# 1) 仅写 MySQL 元数据（不上传文件），file 必须为 .onnx，返回 item.id
curl -sS -b /tmp/rdi.cookie -X POST http://127.0.0.1:8080/api/models \
  -H 'Content-Type: application/json' \
  -d '{"name":"RoadDefect-YOLO","version":"v2.3.1","file":"road_defect_v2.3.1.onnx"}'

# 2) 从本地磁盘上传 .onnx 文件到 MinIO，并回写 object_key
curl -sS -b /tmp/rdi.cookie -X POST http://127.0.0.1:8080/api/models/1/upload \
  -F 'file=@/path/to/road_defect_v2.3.1.onnx'

# 3) 更新 MySQL enabled 并广播热重载
curl -sS -b /tmp/rdi.cookie -X POST http://127.0.0.1:8080/api/models/1/activate \
  -H 'Content-Type: application/json' -d '{}'

# 若 MinIO 已有 .onnx，可跳过第 2 步，直接列出并选择绑定：
curl -sS -b /tmp/rdi.cookie http://127.0.0.1:8080/api/models/objects
curl -sS -b /tmp/rdi.cookie -X POST http://127.0.0.1:8080/api/models/1/bind \
  -H 'Content-Type: application/json' -d '{"object_key":"models/1/rdd2022.onnx"}'

# 停用（删除前必须先停用）
curl -sS -b /tmp/rdi.cookie -X POST http://127.0.0.1:8080/api/models/1/deactivate \
  -H 'Content-Type: application/json' -d '{}'
```

**方式 B（可选，手工把 ONNX 放进 MinIO）**：适合模型文件已在服务器或需要脚本批量部署。先按上面第 2 步登记模型拿到 ID（假设是 `1`），再用 `bin/mc` 上传到**同一路径**：

```bash
curl -fsS http://127.0.0.1:9000/minio/health/ready && echo " MinIO OK"
bin/mc cp /path/to/road_defect_v2.3.1.onnx \
  local-minio/graduate-video/models/1/road_defect_v2.3.1.onnx
bin/mc ls  local-minio/graduate-video/models/1/      # 确认对象存在
```

后端已支持默认路径回退：只要对象位于 `models/<id>/<file>`，直接调用 `POST /api/models/1/activate` 即可启用并启动任务，无需再调 `/upload`；若希望数据库显式记录 `object_key`，可再调用一次 `/upload`。`local-minio` 是本机 `bin/mc` 已配置好的别名（指向 `http://127.0.0.1:9000`，凭据见 `infra/.env`）。

MinIO 注意事项：

- 文件名建议带版本号与输入尺寸（如 `road_defect_v2.3.1_640.onnx`），上传前后可用 `sha256sum` 校验，避免误传旧模型。
- MinIO 无需开放公网读权限，后端通过 SDK 内部读取；Access Key / Secret Key 只在 `infra/.env` 中配置。
- 删除模型版本时后端会自动删除对应 MinIO 对象；启用中的模型不允许删除。
- 若修改了 `MINIO_BUCKET`，需同步 `infra/.env` 并重启后端；桶不存在时 `scripts/init-db.py` 会自动创建。

#### 步骤 2：本地配置要修改什么（配置文件的确切路径）

项目根目录固定为 `/home/yf/mnt/data/graduate/graduate_project`，涉及两个配置文件：

| 用途 | 确切路径 | 模板 |
|---|---|---|
| **应用与算法配置**（YOLO / VLM / 前后端端口） | `/home/yf/mnt/data/graduate/graduate_project/.env` | `.env.example` |
| **数据库与中间件凭据**（MySQL / Redis / MinIO） | `/home/yf/mnt/data/graduate/graduate_project/infra/.env` | `infra/.env.example` |

> 如果打开根目录 `.env` 找不到 `YOLO_*` 等变量：执行过一次 `scripts/start-all.sh start` 后，脚本会自动把 `.env.example` 中所有应用/算法配置项**补齐**到 `.env`（不覆盖你已填写的值）；也可以手动把下面整段追加到 `.env`。这些变量在 `backend/config.py` 中都有内置默认值，留空也能运行，只有需要改动时才填实际值。

可直接粘贴到根目录 `.env` 的算法配置片段：

```text
# ONNX 粗筛推理（仅 .onnx）
YOLO_WEIGHTS_DIR=storage/models
YOLO_IMGSZ=640
YOLO_INFER_BATCH_SIZE=1
YOLO_COARSE_THRESHOLD=0.35
YOLO_UNAVAILABLE_FAIL=true
# CUDA_VISIBLE_DEVICES=""   # 取消注释可强制 ONNX Runtime 使用 CPU
MAX_UPLOAD_MB=200
# VLM 精细判断（OpenAI 兼容接口，留空则降级为 YOLO 粗筛）
VLM_API_BASE_URL=
VLM_API_KEY=
VLM_MODEL=
```

| 变量 | 所在文件 | 默认 | 修改建议 |
|---|---|---:|---|
| `YOLO_WEIGHTS_DIR` | 根目录 `.env` | `storage/models` | Worker 从 MinIO 下载 ONNX 的本地缓存目录；需对运行用户可写 |
| `YOLO_IMGSZ` | 根目录 `.env` | `640` | **必须与 ONNX 导出 `imgsz` 一致**；显存不足时在导出与配置中同时改为 `320`/`416` |
| `YOLO_INFER_BATCH_SIZE` | 根目录 `.env` | `1` | 批量大小；低显存保持 `1` |
| `YOLO_COARSE_THRESHOLD` | 根目录 `.env` | `0.35` | 默认粗筛阈值，实际以任务字段 `yolo_threshold` 为准 |
| `YOLO_UNAVAILABLE_FAIL` | 根目录 `.env` | `true` | ONNX 加载失败时任务标记 `failed`；设 `false` 降级为空候选 |
| `CUDA_VISIBLE_DEVICES` | 根目录 `.env` | 未设置 | ONNX Runtime 执行提供程序由 Ultralytics 自动选择（有 CUDA 用 GPU，否则 CPU）；设为 `""` 可强制 CPU |
| `MAX_UPLOAD_MB` | 根目录 `.env` | `200` | 单文件上传上限（含 `.onnx` 模型） |
| `VLM_API_BASE_URL` / `VLM_API_KEY` / `VLM_MODEL` | 根目录 `.env` | 空 | 精细判断端点（本机为 DashScope 兼容模式 + `qwen3-vl-plus`）；留空时自动降级为 YOLO 粗筛（见 5.2） |
| `ASSISTANT_MODEL` | 根目录 `.env` | 空（同 `VLM_MODEL`） | 巡检助手问答模型；与 VLM 共用 `VLM_API_BASE_URL`/`VLM_API_KEY`，模型异常回退模板回答，日志 `engine=llm\|template` |
| `MINIO_ENDPOINT` / `MINIO_BUCKET` / `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | **`infra/.env`** | 见 `infra/.env.example` | MinIO 连接与桶名，由后端内部读取，不在根目录 `.env` 修改 |

查看后端实际生效的配置（确认改对了文件）：

```bash
cd /home/yf/mnt/data/graduate/graduate_project
conda run -n yolomaster python -c "
from backend.config import config
print('imgsz=', config.yolo_imgsz, 'weights_dir=', config.weights_dir,
      'minio=', config.minio_endpoint, '/', config.minio_bucket,
      'vlm=', bool(config.vlm_api_base_url and config.vlm_api_key))
"
```

修改 `.env` 后重启后端与 Worker 使配置生效：

```bash
scripts/start-all.sh restart     # 或 scripts/start-backend.sh stop && scripts/start-backend.sh start
```

#### 步骤 3：注册模型并启用

按步骤 1 的三步顺序执行即可（①「+ 新建模型版本」写 MySQL → ②「上传 ONNX」把本地文件写入 MinIO → ③「灰度切换」启用），等价 `curl` 命令见步骤 1 中的 API 示例；若用 `bin/mc` 手工放入 MinIO，见步骤 1 的方式 B。

#### 步骤 4：自检并启动检测任务

1. 单帧自检：确认 `YOLO("road_defect_v2.3.1.onnx").predict(...)` 可输出 `names` 与候选框；自定义模块模型导出要点见 `report/比较通用性的解决建议.md`。
2. 查看 `GET /api/health`，确认「YOLO 粗筛引擎」的 `active_model_version` 为上一步启用的版本，Worker 心跳在线。
3. 在「检测数据管理」上传图片/视频，在「巡检检测任务」创建任务并启动；页面通过 SSE 展示 7 个阶段进度。未配置 VLM 时缺陷会标记「未精细判断」，属于预期的降级行为。

#### 步骤 5：自定义 Ultralytics 模型的导出注意

系统仅加载 ONNX，不加载自定义 Python 模块；因此在算法训练侧完成自定义模块后，必须导出为标准 ONNX 并保证输出张量与类别元数据正确。导出失败处理、`names` 元数据、opset 与常见报错见 [`report/比较通用性的解决建议.md`](./report/比较通用性的解决建议.md)。

### 5.2 VLM 精细判断部署（OpenAI 兼容接口）

后端**默认按 OpenAI Chat Completions 协议调用 VLM**，代码位于 `backend/pipeline.py:_vlm_judge()`：

- 请求：`POST {VLM_API_BASE_URL}/chat/completions`，`Authorization: Bearer <VLM_API_KEY>`，`model=<VLM_MODEL>`。
- `VLM_API_BASE_URL` **只需填到 `/v1` 一级**，后端自动拼接 `/chat/completions`；模型必须支持图像输入（多模态 `image_url`）。
- 图片转换：OpenCV BGR 帧按任务 `mode` 裁剪候选区（`yolo_crop_vlm`）或取全帧（`yolo_full_vlm`/`temporal_vlm`）→ JPEG(q=85) → Base64 → `data:image/jpeg;base64,...`。
- 提示词：系统提示词拼装 `vlm_prompt`（可在页面「缺陷类别与模型」编辑）、类别字典、严重度枚举与任务开启 RAG 时检索到的最多 12 条规范规则。
- 期望输出：响应 `choices[0].message.content` 中的 JSON 对象，字段 `defect_type`（类别编码）、`severity`（`critical/major/minor` 或中文严重/较重/轻微）、`basis`（判定依据）、`confidence`（0~1）。
- 降级：未配置、超时、HTTP 错误、JSON 非法或队列长度超过 `VLM_QUEUE_DELAY_THRESHOLD` 时返回 `None`，保留 YOLO 粗筛结果并标记「未精细判断」（`degraded=True`）。

配置示例（选其一，示例不含真实密钥）：

| 部署方式 | `VLM_API_BASE_URL` | `VLM_MODEL` | `VLM_API_KEY` |
|---|---|---|---|
| OpenAI 官方 | `https://api.openai.com/v1` | `gpt-4o` / `gpt-4.1-mini` | 控制台 API Key |
| 云端兼容服务 | 服务商 `/v1` 基地址 | 服务商模型名 | 服务商 API Key |
| 本地 vLLM（视觉模型） | `http://127.0.0.1:8000/v1` | 加载的模型 ID | 任意非空占位串 |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | `qwen2.5vl:7b` 等视觉模型 | `ollama` |

```text
VLM_API_BASE_URL=http://127.0.0.1:8000/v1
VLM_API_KEY=replace-with-your-key
VLM_MODEL=Qwen/Qwen2.5-VL-7B-Instruct
VLM_TIMEOUT_SECONDS=20
VLM_QUEUE_DELAY_THRESHOLD=15
```

自检端点兼容性：

```bash
curl -sS "$VLM_API_BASE_URL/chat/completions" \
  -H "Authorization: Bearer $VLM_API_KEY" -H "Content-Type: application/json" \
  -d "{\"model\":\"$VLM_MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"回复 OK\"}],\"max_tokens\":16}"
```

> 本机 GTX 1050 Ti 显存约 2GB，不建议本机加载大参数 VLM；推荐云端端点或独立高显存节点部署 vLLM/Ollama。

### 5.3 替换为非 Ultralytics / 私有协议算法

对外 REST/SSE 与前端契约保持不变，只需调整后端适配层：

- 独立 YOLO 服务：改 `pipeline._yolo_predictor()`、`routes/tasks.py:_weight_ready()`、`routes/system.py:health()`、`routes/models.py:upload()/activate()`，让适配器返回约定的 `Pred.boxes` / `Pred.names` 结构。
- 自定义 Ultralytics 模块：先在训练侧导出为 ONNX 再接入（系统仅接受 `.onnx`）；导出通用方案见 `report/比较通用性的解决建议.md`。
- 非 OpenAI 兼容 VLM：改 `pipeline._vlm_judge()` 的请求构造与响应解析，统一返回 `{"defect_type","severity","basis","confidence"}` 或 `None`。

逐行调整点、格式转换总表与部署场景清单见 `report/算法接口说明.md`。

---

## 6. 前端：启动与配置

### 6.1 配置开关（根目录 `.env`）

| 变量 | 默认 | 说明 |
|---|---:|---|
| `BACKEND_API_BASE_URL` | 空 | **核心开关**：空=演示模式；`http://127.0.0.1:8081`=转发全部 `/api/*` 到真实后端 |
| `FLASK_HOST` / `FLASK_PORT` | `0.0.0.0` / `8080` | 前端监听地址与端口 |
| `FLASK_DEBUG` | `false` | 开发调试开关 |
| `API_TIMEOUT_SECONDS` | `5` | 前端请求超时；SSE 长连接后端代理放宽 |
| `PROBE_TIMEOUT_SECONDS` | `1` | 演示态基础服务探测超时 |

前端 `app.py` 的 `proxy_real_backend()` 在配置 `BACKEND_API_BASE_URL` 后先于演示路由拦截全部 `/api/*`，透传 HTTP 方法、查询参数、multipart 文件、`Cookie` / `Set-Cookie` 与 SSE 流；使用独立 `requests.Session(trust_env=False)` 避免环境 `HTTP_PROXY` 干扰本机回环通信。

### 6.2 启动

```bash
conda activate yolomaster
python app.py
```

浏览器访问 `http://127.0.0.1:8080`（或 `http://localhost:8080`），使用统一初始账号 `admin` / `admin123456` 登录（如需修改见 3.5 节）。若本机 8080 被旧进程占用，可用 `FLASK_PORT=8090 python app.py` 临时启动。

静态资源（Bootstrap 5.3.3、Bootstrap Icons 1.11.3）已本地化在 `static/vendor/`，运行时无需 CDN 或前端构建步骤；升级依赖时修改 `package.json` 后执行 `npm install && npm run sync-vendor`。

---

## 7. 一键启动（推荐）

`scripts/start-all.sh` 串联全部环节：检查 Conda 环境与依赖 → 准备 `infra/.env` 与 `.env`（自动写入 `BACKEND_API_BASE_URL` 与随机会话密钥）→ 启动并检查 MySQL/Redis/MediaMTX/MinIO → 初始化 15 张业务表与账号 → 启动后端 API 与 Worker → 启动前端并逐个做就绪探测。

```bash
cd /home/yf/mnt/data/graduate/graduate_project
conda activate yolomaster

scripts/start-all.sh start       # 一键启动全链路，并在终端实时显示请求追踪与 Worker 日志
scripts/start-all.sh start --force      # 启动前清理 8080/8081 上残留的旧进程
scripts/start-all.sh start --foreground # 关闭终端/Ctrl+C 时自动停止应用服务并释放端口
scripts/start-all.sh logs [web|api|worker] # 重新连接终端实时日志（Ctrl+C 仅退出跟踪）
scripts/start-all.sh status      # 查看各服务、Worker 心跳、后端版本、GPU/CUDA 诊断与端口占用
scripts/start-all.sh restart     # 重启应用服务
scripts/start-all.sh stop        # 停止前端/后端/Worker，保留数据库与中间件
scripts/start-all.sh stop --infra# 同时停止 MySQL/Redis/MediaMTX/MinIO（保留数据卷）
scripts/start-all.sh cleanup-ports      # 清理 8080/8081 上非本脚本管理的残留进程
```

常用覆盖方式：`FLASK_PORT=8090 scripts/start-all.sh start`（前端端口冲突时）、`scripts/start-all.sh start --no-follow`（不占用终端跟踪日志）、`PYTHON=/path/to/python scripts/start-all.sh start`（非 Conda 环境）。

### 端口管理与热插拔

| 端口 | 归属 | 启动 / 释放命令 |
|---|---|---|
| 8080 | 前端 Flask | `start-web` / `stop-web` / `restart-web` |
| 8081 | 后端 Flask API | `start-api` / `stop-api` / `restart-api` |
| （无端口） | Redis 队列 Worker | `start-worker` / `stop-worker` / `restart-worker` |
| 3306 / 6379 | MySQL / Redis | `infra/start-infra.sh`；`stop --infra` 停止（数据卷保留） |
| 9000 / 9001 | MinIO API / Console | `infra/start-minio.sh`；`stop --infra` 停止（数据保留） |
| 8554 / 8888 / 8889 / 9997 | MediaMTX | `infra/start-infra.sh`；`stop --infra` 停止 |

- **代码变更自动重启**：启动脚本对 `backend/**/*.py` 与前端 `app.py`/`config.py`/`demo_data.py`/`static/js`/`templates` 计算指纹并保存在 `infra/*.hash`；下次执行 `scripts/start-all.sh start` 时若发现代码变化，会自动重启对应组件，避免旧版 Worker/后端继续占用端口或按旧规则校验（这正是上一次 Redis 超时堆栈反复出现的原因）。
- **热插拔**：可单独 `restart-worker`（不动 API/前端）、`restart-api`、`restart-web`；`logs worker` 只看 Worker 日志。
- **端口释放说明**：关闭浏览器网页只会断开浏览连接，不会关闭服务器进程；要让 8080/8081 释放，请按 `Ctrl+C` 退出 `--foreground` 模式，或执行 `scripts/start-all.sh stop` / `stop-web` / `stop-api`；残留旧进程可用 `cleanup-ports` 或 `start --force` 清理。

### 日志文件说明（算法运行日志在哪）

所有日志均在 `/home/yf/mnt/data/graduate/graduate_project/logs/` 下，PID 与代码指纹在 `infra/*.pid`、`infra/*.hash`、`infra/frontend.target`：

| 日志文件 | 记录内容 | 排查用途 |
|---|---|---|
| `logs/api-trace.log` | **全链路请求追踪**：`[WEB]` 前端收到的页面指令（方法、路径、参数、JSON 请求体、上传文件名与字节数、响应状态/耗时），`[API]` 后端实际处理（含登录用户、耗时），以及 4xx/5xx 错误响应正文 | 确认「前端到底发了什么、后端是否收到、返回了什么」；例如任务是否真的调用了 `POST /api/tasks/<id>/action {"action":"start"}` |
| `logs/backend-worker.log` | **算法运行主日志**：Worker 启动、Redis 队列消费（`开始处理任务 #id`）、YOLO ONNX 模型加载路径与 ONNX Runtime 执行提供程序、7 个阶段进度、缺陷落库结果、推理异常堆栈、Redis 连接/超时告警 | **算法任务成功/失败、卡在「等待调度」、ONNX 加载报错、类别映射异常都看这里** |
| `logs/backend-api.log` | 后端 Flask API 的 Werkzeug 访问日志与 `[API]` 追踪行、未处理异常堆栈、MinIO 桶初始化等启动信息 | 排查 API 启动失败、鉴权/参数错误、后端内部异常 |
| `logs/frontend.log` | 前端 Flask 的启动信息、页面请求访问日志、`[WEB]` 追踪行与代理转发异常 | 排查前端启动、静态资源、代理 502 等 |
| `logs/infra-start.log` | `infra/start-infra.sh` 启动 MySQL/Redis/MediaMTX/MinIO 容器的输出 | 排查基础服务启动失败 |

典型追踪片段：

```text
[10:12:03.120] [WEB] → POST /api/tasks/1/action  [目标: http://127.0.0.1:8081]
[10:12:03.120] [WEB]   请求体: {"action": "start"}
[10:12:03.125] [API] → POST /api/tasks/1/action
[10:12:03.140] [API] ← POST /api/tasks/1/action -> 200 (15ms, user=admin)
[10:12:03.146] [WEB] ← POST /api/tasks/1/action -> 200 (26ms)
```

算法任务排错常用命令：

```bash
tail -f logs/backend-worker.log                       # 实时看算法执行与失败堆栈
grep 'POST /api/tasks/.*/action' logs/api-trace.log    # 确认是否点击了「启动」
scripts/start-all.sh status                           # 看 Worker 心跳、队列长度、后端版本
```

此外，任务的最终失败原因会写入 MySQL `tasks.error` 字段（前端「巡检检测任务」进度弹窗可见），阶段进度经 SSE `/api/stream/tasks/<id>` 推送。任务若卡在「等待调度」，先看 `logs/backend-worker.log` 与 `scripts/start-all.sh status` 中的 Worker 心跳。

首次启动前可在根目录 `.env` 中填写 `INIT_ADMIN_PASSWORD`、`VLM_API_BASE_URL`、`VLM_API_KEY`、`VLM_MODEL`；默认账号密码见 3.5 节，算法接入见第 5 章与 `report/算法接口说明.md`。

<details>
<summary>手动分步启动（等价命令）</summary>

```bash
# 1. 首次部署：准备环境变量（已存在则跳过，勿覆盖已填写的密钥）
cp infra/.env.example infra/.env && chmod 600 infra/.env
cp .env.example .env && chmod 600 .env
# 编辑 .env：设置 BACKEND_API_BASE_URL=http://127.0.0.1:8081、APP_SECRET_KEY、
#           INIT_ADMIN_PASSWORD 及 VLM_API_BASE_URL/VLM_API_KEY/VLM_MODEL

# 2. 启动数据库与中间件（MySQL / Redis / MediaMTX / MinIO）
infra/start-infra.sh

# 3. 初始化 15 张业务表与基础账号（仅首次或表结构变更后）
python scripts/init-db.py

# 4. 启动真实后端 API 与 Worker
scripts/start-backend.sh start

# 5. 启动前端（8080）
python app.py
```

</details>

---

## 8. 验证命令

```bash
# 后端真实链路（MySQL + Redis + MinIO + 鉴权 + 上传解析 + 推理管线 + 复核 + RAG + 报告 + SSE）
python tests/backend_smoke_test.py

# 前端演示态（清空 BACKEND_API_BASE_URL 时；16 页面 / 25 静态资源 / 23 API / 4 SSE）
python tests/smoke_test.py

# 前端 JS 语法检查
npm run check:js
```

---

## 9. 常见问题排查

| 现象 | 排查方向 |
|---|---|
| 前端仍显示「演示模式」、`meta.source="demo"` | 根目录 `.env` 中 `BACKEND_API_BASE_URL` 未设置或为空；修改后需重启 `python app.py` |
| 登录报「用户名或密码错误」 | 使用统一初始账号 `admin` / `admin123456`（或 `.env` 中 `INIT_*_PASSWORD`、首次初始化打印的随机密码）；可通过「用户与权限」页或 `PUT /api/users/<id>/password` 重置 |
| 登录报 502「后端服务不可达（http://127.0.0.1:xxxx）」 | 前端代理目标与后端实际端口不一致：执行 `scripts/start-all.sh start --force` 清理残留进程并对齐 `BACKEND_API_BASE_URL`；脚本会记录 `infra/frontend.target`，若目标变化会自动重启前端 |
| 上传模型报「仅支持上传 YOLO .pt 权重文件」或「模型权重必须为 .pt 文件」 | 运行的仍是旧版进程：前端演示模式请设置 `BACKEND_API_BASE_URL` 并重启前端；后端 8081 被旧进程占用请停止旧进程并重启后端，用 `GET /api/version` 确认 `"inference": "onnx_only"` |
| 上传模型报「仅支持 ONNX 模型文件」 | 系统只允许 `.onnx` 推理，请先在训练侧导出 ONNX（见 5.1 步骤 0） |
| 删除模型报「请先停用该模型再删除」 | 启用中的模型不可删除，先点列表行「停用」（`POST /api/models/<id>/deactivate`）再删除 |
| 任务启动报「ONNX 模型文件未上传」 | 未调用 `POST /api/models/<id>/upload` 上传 `.onnx`，或 MinIO `models/<id>/` 对象不存在 |
| 缺陷全部标记「未精细判断」 | `VLM_API_BASE_URL`/`VLM_API_KEY` 为空、模型不支持 `image_url`、调用超时或队列长度超过 `VLM_QUEUE_DELAY_THRESHOLD` |
| 预测类别全部落到同一类 | 权重 `names` 与 `categories.code/name` 不一致，需调整类别字典或 `backend/pipeline.py:_map_class()` |
| PDF 报告生成失败 | 系统缺少 `libreoffice`；可安装 LibreOffice 或改用 Excel/JSON 导出 |
| 8080 端口被占用 | 停止旧前端进程，或 `FLASK_PORT=8090 python app.py` |
| 任务卡在「等待调度」 | Redis 队列有任务但 Worker 未消费；运行 `scripts/start-all.sh status` 看 Worker 心跳，查看 `logs/backend-worker.log`，确认 `scripts/start-backend.sh start` 成功且 8081 无旧后端占用 |
| 任务失败并提示 `InvalidProtobuf ... is not a loadable ONNX model` | 启用了占位/损坏的 `.onnx`（如冒烟测试产生的 `smoke.onnx`）。后端现在在上传、绑定、启用时均用 `onnx.checker` 校验并拒绝损坏文件；恢复方法：在「缺陷类别与模型」启用真实的 `rdd2022.onnx`，然后对失败任务点「重试」（重试已跳过重复缺陷，不会触发唯一索引冲突） |
| 网页「运行监控」检测不到 CUDA | `/api/health` 现在同时探测 `torch.cuda` 与 `nvidia-smi` 并给出原因（`gpu.reason` / `gpu.hint`）。若 `nvidia-smi` 报「couldn't communicate with the NVIDIA driver」，说明当前服务进程命名空间无法访问 NVIDIA 驱动（例如容器/沙箱未挂载 `/dev/nvidia*`），需在宿主机或 GPU 容器中运行服务；PyTorch 编译 CUDA 版本与驱动不匹配时同样会回退 CPU。CPU 回退不影响 ONNX 推理，只是速度较慢 |
| 显存不足 | 在导出与 `.env` 中同步降低 `YOLO_IMGSZ`、降低 `YOLO_INFER_BATCH_SIZE`，设 `CUDA_VISIBLE_DEVICES=""` 强制 CPU；VLM 改用云端/独立节点 |

---

## 10. 文档索引

| 文档 | 内容 |
|---|---|
| [新需求文档](./report/新需求文档.md) | 业务目标、角色、功能需求与验收标准 |
| [前端架构说明](./report/前端架构说明.md) | 前端文件结构、页面与代码分布、组件约定、给下一个 AI 的提示 |
| [后端架构说明](./report/后端架构说明.md) | 后端文件结构、ORM 模型、Redis/MinIO 约定、代码分布与排错提示 |
| [算法接口说明](./report/算法接口说明.md) | YOLO / VLM 部署接口、OpenAI 兼容协议、格式转换与需要调整的接口清单 |
| [比较通用性的解决建议](./report/比较通用性的解决建议.md) | 自定义 Ultralytics 模型（含自定义模块）导出 ONNX 的通用方案、参数与排查 |
| [技术文档](./report/技术文档.md) | 系统技术栈、总体架构、API/SSE 契约、已落地业务链路 |
| [前端说明文档](./report/前端说明文档.md) | UI 规范、组件与交互设计 |
| [本机环境说明](./report/本机环境说明.md) | 本机实测硬件、端口、软件包与环境变量模板 |
| [数据库环境配置](./report/数据库环境配置.md) | MySQL / Redis / MinIO 连接参数、备份与恢复 |
| [环境依赖文档](./report/环境依赖文档.md) | 历史依赖清单与环境基线（仅作参考） |
