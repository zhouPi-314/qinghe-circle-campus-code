<div align="center">

# 青禾流转

### Qinghe Circle Campus

**让闲置继续流动，让资源遇见下一位需要的人。**

[![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/Flask-3-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-18-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.x-D71F00)](https://www.sqlalchemy.org/)
[![Version](https://img.shields.io/badge/version-v1.1.0-0969DA)](https://github.com/zhouPi-314/qinghe-circle-campus-code/releases/tag/v1.1.0)
[![License](https://img.shields.io/badge/license-MIT-3DA639)](LICENSE)
[![Online](https://img.shields.io/badge/status-online-2EA44F)](https://qinghecircle.dpdns.org)

[**官方网站**](https://qinghecircle.dpdns.org) ·
[**GitHub**](https://github.com/zhouPi-314/qinghe-circle-campus-code) ·
[**问题反馈**](https://github.com/zhouPi-314/qinghe-circle-campus-code/issues) ·
[**许可证**](LICENSE)

`Flask` · `PostgreSQL` · `SQLAlchemy` · `校园循环` · `实物公益` · `课程项目`

</div>

面向高校的校园物品循环平台，覆盖共享借还、二手交易、免费赠送、绿色回收、公益实物捐赠和站点核验。项目使用 Flask 服务端渲染与 PostgreSQL，强调多高校隔离、业务状态约束、权限边界和隐私保护。

> 本项目用于课程设计与工程实践展示，不承诺生产级 SLA，不接收真实公益资金。出售流程中的支付仅为教学模拟。

## 项目背景

教材、文具、宿舍用品、体育用品和小型电子设备在学期更替、搬寝和毕业时仍有较高使用价值。群聊与公告栏可以传递信息，却难以同时解决状态混乱、责任不清、跨校数据隔离和公益物资去向不可核查等问题。

青禾流转将零散的信息发布整理为可搜索、可确认、可追踪的流转过程：个人只参与所属学校内的业务，管理人员按平台、学校和站点范围分工，公益场景只处理实物需求、募集记录、核验与脱敏回执。

## 功能结构

| 模块 | 主要能力 |
|---|---|
| 身份与准入 | 学生名单核验、学院专业目录、验证码、短信 Provider、四类身份与高校/校区隔离 |
| 物品与媒体 | 发布、搜索、筛选、编辑、上下架、图片上传和内容审核 |
| 四类流转 | 借用、出售模拟支付、免费赠送、绿色回收、一次性交接码与逾期处理 |
| 定向私聊 | 已接受流转的双方文字沟通、已读、拉黑、举报和发送限速 |
| 公益与回执 | 实物需求、捐赠、募集进度、站点核验和脱敏回执 |
| 管理与治理 | 平台、校级和站点管理员，内容审核、争议处理、审计与安全运维 |

同一物品同一时间只允许一个进行中的流转业务。权限、状态迁移和事务规则集中在 service 层，页面与路由不直接决定关键业务结果。

## 技术与架构

- Python 3.13、Flask 3、Jinja2、SQLAlchemy 2、PostgreSQL 18。
- pytest 与 Ruff 分别负责自动化测试和静态检查。
- Pillow 处理头像与图片，boto3 对接 Cloudflare R2。
- 公网服务采用 Vercel、Neon PostgreSQL 与 Cloudflare。

代码保持 `route → service → model/database` 的依赖方向：

```text
app/routes/       请求解析、页面与响应
app/services/     权限、状态规则与事务边界
app/models/       数据模型与持久化映射
app/core/         隐私、验证码、存储、短信和监控等公共能力
```

## 本地运行

运行环境只需 Python 3.13 和 PostgreSQL 18。以 `.env.example` 创建 `.env.local`，配置 `SECRET_KEY`、`DATABASE_URL` 和短信 Provider，然后执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\init_database.py
.\.venv\Scripts\python.exe -m flask --app "app:create_app()" run --port 5063
```

测试与静态检查：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests tools
```

集成测试需要可创建临时数据库的 PostgreSQL 账号；真实短信、R2 和公网部署均应使用独立的受控配置。密钥、真实学生名单与个人信息不得提交到仓库。

## 安全与隐私

- 密码只保存慢哈希；手机号保存 HMAC 哈希和后四位。
- 生产 Cookie 启用 `Secure`、`HttpOnly` 和 `SameSite=Lax`。
- 公开页面过滤手机号、身份证号和邮箱；上传头像时移除 EXIF/GPS。
- 学生名单只使用虚构演示数据，真实名单保存在受控环境。
- 第三方短信、数据库和对象存储服务可能产生费用，应按当前价格、配额与隐私条款评估。

## 当前范围

项目不包含真实支付、公开募捐、公益资金、物流、地图、邮件验证码、实名认证、WebSocket 实时推送或推荐算法。私聊采用受限双方的文字消息；公益板块只处理实物。当前验证不能替代生产级压力测试、安全审计或真实公益合规审查。

## 目录

```text
app/                 路由、服务、模型、模板与静态资源
data/                高校和课程目录种子
sql/                 完整数据库结构与添加式迁移
tests/               单元测试与 PostgreSQL 集成测试
tools/               初始化、管理员、目录和合成数据工具
requirements.txt     Python 依赖
pyproject.toml       pytest 与 Ruff 配置
LICENSE              MIT 许可证
```

## License

Copyright (c) 2026 zhouPi-314. Original source code is licensed under the MIT License. See `LICENSE`.
