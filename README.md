# PIXEL TRAVEL · 旅行足迹

一个支持多账户的旅行打卡网站。前端和 FastAPI 后端保存在同一个仓库；本地开发使用 SQLite 和本地图片目录，部署到 Vercel 后自动使用 Neon PostgreSQL 和 Vercel Blob。

准备上线时可直接按照 [DEPLOY.md](DEPLOY.md) 完成 GitHub、Vercel、Neon 和 Blob 配置。

## 功能

- 中国 34 个省级单位、354 个城市及 1973 个 3A–5A 景区
- 城市和景区打卡、城市备注、搜索及旅行进度
- 餐厅记录、评分、分类和照片
- 邮箱密码注册登录，邮箱不区分大小写，密码区分大小写，HttpOnly Cookie 会话
- 每个账户的打卡、备注、餐厅和照片互相隔离
- 本地 SQLite / 云端 PostgreSQL 双环境
- 本地图片目录 / Vercel Blob 双环境

## Windows 本地启动

双击 `start.bat`，或运行：

```powershell
.\start.bat
```

脚本会创建虚拟环境、安装依赖、初始化数据库并打开 <http://localhost:8000>。关闭时双击 `stop.bat`。

准备上传 GitHub 前，如果要清空本地账户和旅行记录，可先运行：

```powershell
.\backend\venv\Scripts\python.exe scripts\reset_for_deploy.py
```

脚本保留省、市、景区基础资料，清空账户、打卡、备注、餐厅和照片，并把清理前的数据库及本地图片备份到 `runtime/backups/`。该目录不会上传 GitHub。

## macOS / Linux 本地启动

```bash
chmod +x start.sh
./start.sh
```

## Vercel 部署

### 1. 上传代码

将整个 `travel-tracker` 目录上传到一个 GitHub 仓库。前端和后端不需要拆成两个仓库。

在 Vercel 中导入该仓库，项目 Root Directory 使用仓库根目录。仓库中的 `app.py` 是 Vercel FastAPI 入口。

### 2. 创建并连接 Neon

在 Vercel Dashboard 中打开 `Integrations`，安装 Neon 并把数据库连接到当前项目。连接成功后，项目会获得：

```text
DATABASE_URL
```

第一次启动线上应用时，会自动创建数据表，并向 Neon 初始化 34 个省级单位、354 个城市和 1973 个景区。`data/travel.db` 不会上传，也不会被线上应用读取。

### 3. 创建并连接 Vercel Blob

在项目的 Storage 页面创建一个 **Private Blob** Store，并连接 Production 和 Preview 环境。项目会获得：

```text
BLOB_READ_WRITE_TOKEN
```

线上上传的照片保存在 Blob，数据库只保存照片归属和存储地址。

### 4. 配置登录密钥

本地生成随机密钥：

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

把输出添加到 Vercel 项目的 `Settings → Environment Variables`：

```text
APP_SECRET=刚才生成的随机字符串
REGISTRATION_ENABLED=true
```

`APP_SECRET` 至少 32 个字符，不要提交到 GitHub。添加环境变量后重新部署。

### 5. 创建账户并关闭开放注册

打开线上网站注册账户。创建完需要的账户后，可将环境变量改为：

```text
REGISTRATION_ENABLED=false
```

重新部署后，已有账户仍能登录，但陌生人不能继续注册。即使关闭注册，数据库完全没有用户时仍允许创建第一个管理员账户，避免把自己锁在外面。

## 云端数据是怎样保存的

这份部署前版本不迁移本地个人数据。线上数据库第一次初始化后，所有账户共享相同的省、市和景区目录，但每个新账户的城市打卡、景点打卡、备注、餐厅和照片都从空白状态开始。

用户在网页中点击保存时，流程如下：

```text
浏览器 → /api 接口 → FastAPI 后端 → Neon PostgreSQL
                              └→ 照片原文件写入 Vercel Blob
```

- 个人数据记录都带有当前登录账户的 `user_id`，因此不同账户互不影响。
- 同一账户在另一台电脑登录并刷新页面，会读取 Neon 中同一份数据。
- 保存不会修改 GitHub 仓库，也不会重新上传 `travel.db`，更不会触发 Vercel 重新部署。
- 邮箱登录不区分大小写，例如 `User@Example.com` 与 `user@example.com` 是同一账户；密码仍区分大小写。

部署完成后访问 `/api/health`，应看到数据库为 `postgresql`；连接 Private Blob 后，存储应为 `vercel-blob`。如果显示 `sqlite`，说明线上没有正确连接 `DATABASE_URL`。

## 数据保存位置

| 内容 | 本地开发 | Vercel 线上 |
|---|---|---|
| 用户、打卡、备注、餐厅、照片元数据 | `data/travel.db` | Neon PostgreSQL |
| 照片原文件 | `uploads/` | Vercel Blob |
| 前后端代码 | 当前目录 | GitHub / Vercel Deployment |
| 密钥与数据库地址 | 本机环境变量 | Vercel Environment Variables |

本地 SQLite 只用于本机开发；线上 Neon 才是不同设备之间同步数据的云数据库。

## 环境变量

| 变量 | 是否必需 | 用途 |
|---|---|---|
| `DATABASE_URL` | Vercel 必需 | Neon PostgreSQL 连接地址；未设置时使用本地 SQLite |
| `APP_SECRET` | Vercel 必需 | 签名登录 Cookie，至少 32 字符 |
| `BLOB_READ_WRITE_TOKEN` | 线上照片必需 | Vercel Blob 读写凭证 |
| `REGISTRATION_ENABLED` | 可选 | 是否允许第二个及后续账户注册，默认 `true` |
| `SESSION_MAX_AGE_DAYS` | 可选 | 登录有效天数，默认 `30` |
| `TRAVEL_TRACKER_DB_PATH` | 本地可选 | SQLite 文件位置，默认 `data/travel.db` |
| `TRAVEL_TRACKER_UPLOAD_DIR` | 本地可选 | 本地照片目录，默认 `uploads/` |
| `TRAVEL_TRACKER_MAX_UPLOAD_MB` | 可选 | 本地默认 10 MB，Vercel 默认 4 MB |
| `TRAVEL_TRACKER_CORS_ORIGINS` | 可选 | 前后端不同域名时额外允许的来源 |

## 项目结构

```text
trip/
├─ app.py             Vercel FastAPI 入口
├─ backend/           API、认证、数据模型和双环境存储
├─ data/              城市/景区种子数据及本地 SQLite
├─ frontend/          单页前端、地图数据和本地 D3
├─ scripts/           本地服务与部署前数据清理工具
├─ uploads/           本地照片目录
├─ requirements.txt   Python 依赖
├─ vercel.json        Vercel 配置
├─ start.bat          Windows 一键启动
├─ stop.bat           Windows 一键关闭
└─ Dockerfile         容器镜像
```

## 验证

```powershell
.\backend\venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试覆盖邮箱大小写处理、密码大小写、登录退出、接口鉴权、账户数据隔离、打卡、餐厅校验和照片上传删除。

## 第三方资源

- 地图渲染使用 [D3.js 7.8.5](https://d3js.org/)（BSD-3-Clause）。
- 中国省级边界数据缓存自 [DataV GeoAtlas](https://datav.aliyun.com/portal/school/atlas/area_selector)。
