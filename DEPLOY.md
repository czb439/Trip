# GitHub + Vercel + Neon 部署清单

## 1. 上传 `trip`

推荐新建一个空的 GitHub 仓库，把本 `trip` 文件夹里面的全部内容上传到仓库根目录。上传完成后，仓库首页应当直接看到：

```text
app.py
backend/
data/
frontend/
requirements.txt
vercel.json
```

不要上传以下本地运行数据：

```text
data/travel.db
runtime/
backend/venv/
uploads/ 中的个人照片
.env 或 .env.local
```

如果 GitHub 仓库根目录外面还有一层 `trip/`，在 Vercel 导入项目时把 **Root Directory** 设置为 `trip`。

## 2. 导入 Vercel

1. 登录 Vercel，选择 **Add New → Project**。
2. 选择刚才的 GitHub 仓库并点击 **Import**。
3. 如果 GitHub 根目录直接是 `app.py`，Root Directory 保持默认；如果代码在 `trip/` 子目录，Root Directory 选择 `trip`。
4. 不需要填写 Build Command 或 Output Directory。
5. 先点击 **Deploy**。此时因为还没有数据库，部署可能暂时提示缺少 `DATABASE_URL`，继续完成下一步即可。

## 3. 创建 Neon 云数据库

1. 打开当前 Vercel 项目。
2. 进入 **Marketplace**，搜索并安装 **Neon**。
3. 没有 Neon 账户就选择创建新账户；已有账户可以选择连接现有账户。
4. 创建数据库并连接到当前 Vercel 项目。
5. 在 **Settings → Environment Variables** 中确认已经出现：

```text
DATABASE_URL
```

建议至少勾选 **Production**。如果 Preview 和 Production 连接了不同的 Neon 分支，两种网址里的数据也会不同；不同设备同步时应使用同一个 Production 网址。

不需要手工建表或导入 `travel.db`。应用第一次成功启动时会自动创建表，并初始化 34 个省级单位、354 个城市和 1973 个景区。

云数据库中的主要表：

| 表 | 保存内容 |
|---|---|
| `users` | 账户、昵称和密码哈希 |
| `city_visits` | 每个账户的城市打卡和备注 |
| `spot_visits` | 每个账户的景点打卡 |
| `restaurants` | 每个账户的餐厅记录 |
| `photos` | 照片归属和 Blob 地址 |
| `provinces`、`cities`、`scenic_spots` | 所有账户共享的基础资料 |

密码只保存加盐哈希，不保存明文。每条个人数据都带有 `user_id`，因此不同账户之间互不影响。

## 4. 创建照片存储

1. 打开 Vercel 项目的 **Storage**。
2. 选择 **Create Database → Blob**。
3. Access 选择 **Private**。
4. 创建后连接到当前项目和需要的环境。
5. 在环境变量中确认已经出现：

```text
BLOB_READ_WRITE_TOKEN
```

照片原文件保存在 Vercel Blob；Neon 的 `photos` 表只保存归属关系、说明和存储地址。

## 5. 配置账户密钥

在自己电脑上生成随机密钥：

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

进入 Vercel 项目的 **Settings → Environment Variables**，添加：

```text
APP_SECRET=生成的随机字符串
REGISTRATION_ENABLED=true
```

`APP_SECRET` 至少 32 个字符，不要上传 GitHub。

- 如果希望任何人都可以注册，保持 `REGISTRATION_ENABLED=true`。
- 如果只给固定人员使用，先创建所需账户，再改成 `false` 并重新部署。

## 6. 重新部署并检查

环境变量配置完成后，在 **Deployments** 中对最新版本执行 **Redeploy**。

打开：

```text
https://你的域名/api/health
```

正常的线上结果应包含：

```json
{
  "status": "ok",
  "database": "postgresql",
  "storage": "vercel-blob"
}
```

然后注册一个账户并保存一条打卡。在另一台设备打开同一个 Production 网址，使用同一账户登录并刷新，就会读取 Neon 中的同一份数据；使用另一个账户登录则仍是独立的空白数据。

## 7. 日常修改代码

以后修改网页或后端代码，只需提交并推送到同一个 GitHub 仓库。Vercel 会重新部署代码，但不会清空 Neon 和 Blob。用户在网站中新增或修改旅行记录，只会更新 Neon/Blob，不会修改 GitHub 文件。
