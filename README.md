# 青禾流转 / Qinghe Circle Campus

面向高校的校园物品循环平台，使用 Flask 服务端渲染与 PostgreSQL，覆盖共享借还、二手交易、免费赠送、绿色回收、公益实物捐赠、站点核验和脱敏回执。

项目地址：<https://qinghecircle.dpdns.org>

## 主要功能

- 高校与校区隔离、学生名单核验、图形验证码和短信 Provider。
- 学生、公益管理员、校级管理员、平台管理员四类身份的权限边界。
- 物品发布、搜索、编辑、上下架和图片上传。
- 借用、出售模拟支付、赠送、回收四类状态机与一次性交接码。
- 已接受流转双方的受限文字私聊、已读、拉黑、举报和发送限速。
- 公益项目、实物捐赠、募集进度、站点核验和脱敏回执。
- 内容审核、争议处理、审计日志、运维与安全页面。
- 学院专业目录、全名展示和可移除 EXIF/GPS 的头像处理。

当前不包含真实支付、公开募捐、公益资金、物流、地图和推荐算法。出售支付只是教学模拟；公益板块只处理实物。

## 技术栈

- Python 3.13
- Flask 3、Jinja2、SQLAlchemy 2、Flask-SQLAlchemy
- PostgreSQL 18、psycopg 3
- pytest、Ruff
- Pillow、boto3（Cloudflare R2）
- Vercel、Neon、Cloudflare（可选部署）

代码保持 `route → service → model/database` 方向：路由解析请求，service 执行权限、状态和事务规则，model 负责持久化映射。

## 本地运行

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env.local
```

编辑 `.env.local`，至少配置 `SECRET_KEY` 和 `DATABASE_URL`。本地短信可使用 `SMS_PROVIDER=mock`；生产环境必须使用 `aliyun_pnvs`，并关闭 Flask debug。

创建空数据库后执行：

```powershell
.\.venv\Scripts\python.exe tools\init_database.py
.\.venv\Scripts\python.exe tools\create_platform_admin.py
```

根目录的 `sql/schema.sql` 是完整结构来源。已有数据库升级时，按文件名顺序回放 `sql/migrations/` 中尚未执行的迁移。

启动：

```powershell
.\.venv\Scripts\python.exe -m flask --app "app:create_app()" run --port 5063
```

打开 <http://127.0.0.1:5063>。

## 合成演示数据

生成不含真实手机号和真实人员的课程演示清单：

```powershell
.\.venv\Scripts\python.exe tools\prepare_school_demo_manifest.py `
  --output "$env:TEMP\qinghe-demo.local.json"
```

清单包含随机密码，已被 `.gitignore` 的 `*.local.json` 排除，不得提交。先做只读预检：

```powershell
.\.venv\Scripts\python.exe tools\rebuild_school_demo.py `
  --manifest "$env:TEMP\qinghe-demo.local.json"
```

确认目标数据库后，才可使用脚本说明中的固定确认词执行写入。

## 测试

集成测试需要可创建临时数据库的 PostgreSQL 账号。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests tools
```

## 数据与安全

- 密码只保存慢哈希；手机号保存 HMAC 哈希和后四位。
- 生产 Cookie 使用 `Secure`、`HttpOnly`、`SameSite=Lax`。
- 公开页面过滤手机号、身份证号和邮箱；图片隐私仍需人工核验。
- `.env.local`、数据库连接串、R2/阿里云密钥、验证码和 Cookie 不得提交。
- 学生名单 CSV、账号密码、聊天记录和真实个人信息只保存在受控本地环境。
- 第三方部署、短信和对象存储均可能产生费用；使用前应核对服务商当前价格、配额、隐私条款和到期时间。

## 目录

```text
app/                 应用代码、模型、服务、路由、模板和静态资源
data/                高校及课程目录种子
sql/                 完整结构和添加式迁移
tests/               单元与 PostgreSQL 集成测试
tools/               初始化、账号、目录和合成数据工具
requirements.txt     Python 依赖
pyproject.toml       pytest 与 Ruff 配置
LICENSE              MIT 许可证
```

## License

Copyright (c) 2026 zhouPi-314. Original source code is licensed under the MIT License. See `LICENSE`.
