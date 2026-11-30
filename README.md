# Job Tracker

从 Gmail（只读）拉取求职邮件，用 Gemini 判断每封邮件属于哪个公司、哪个职位、到了哪个阶段，自动更新看板；进入面试阶段时，根据你的简历生成面试准备（行为题 STAR 大纲 + 技术题）。

```
Gmail API (只读) → 解析/清洗 → ROUTE 分类 → EXTRACT 抽取公司/职位/状态 → UPDATE_JOB 更新看板 → PREP 面试准备
                                                                                    ↑ 简历 + 公司搜索
```

- `backend/`：FastAPI + Postgres/pgvector，API 文档在 <http://localhost:8000/docs>
- `frontend/`：Next.js 16 看板界面，<http://localhost:3000>
- 部署（Neon + Cloud Run + Vercel）见 [docs/deploy-cloud.md](docs/deploy-cloud.md)

## 快速开始

```bash
# 1. 数据库
docker compose up -d db

# 2. 后端（Python 3.11+）
cd backend
python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env                       # 填入 GEMINI_API_KEY；留空则使用离线 mock
.venv/bin/alembic upgrade head
.venv/bin/python -m app.cli gmail-auth     # 首次登录 Gmail（打开浏览器，只读权限）
.venv/bin/uvicorn app.main:app --reload --port 8000

# 3. 前端（另开一个终端）
cd frontend
cp .env.example .env.local                 # 本地开发可以不填 GOOGLE_CLIENT_ID
npm install && npm run dev
```

也可以用 `docker compose up --build` 一次启动数据库和后端（注意改代码后需要重新 `--build`）。不要同时运行 Docker 版和本机版后端，它们都会占用 8000 端口。

## Google Cloud 设置（只需一次）

1. 打开 <https://console.cloud.google.com/>，新建一个项目
2. **APIs & Services → Library**，搜索 **Gmail API** → Enable
3. **APIs & Services → OAuth consent screen**（新版界面叫 *Google Auth Platform*）：
   - User type 选 **External**，填应用名和你的邮箱
   - Scopes 可以不填（代码里只申请 `gmail.readonly`）
   - **Test users / Audience** 里把你自己的 Gmail 地址加进去
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**
   - Application type 选 **Desktop app**
   - 下载 JSON，重命名为 `credentials.json`，放到仓库根目录的 `data/` 下

> 应用处于 *Testing* 状态时，登录凭据大约 7 天过期。页面提示 "Gmail sign-in expired" 时，
> 运行 `cd backend && .venv/bin/python -m app.cli gmail-auth` 重新登录即可。

## 常用命令

```bash
cd backend
.venv/bin/pytest                                         # 离线测试（不调用任何 API）
.venv/bin/python -m app.cli gmail-sync                   # 命令行同步（首次之后为增量）
.venv/bin/python -m app.cli gmail-sync --full --days 30  # 忽略游标，按时间窗口重新拉取

cd frontend
npm run lint && npm run typecheck && npm run build
npm run gen:api                                          # 后端 API 改动后重新生成类型
```

## 隐私与安全

- Gmail 权限只有 **`gmail.readonly`**，程序无法发送、删除或修改邮件
- `data/`（OAuth 凭据、token）和 `.env` 已在 `.gitignore` 中，**不要提交**
- 邮件和搜索结果视为不可信输入：prompt 要求模型忽略其中的任何“指令”
- 面试准备中的行为题必须引用简历原文，编造的数字会被替换为 `[your figure]`
- 部署到公网时必须设置 `API_TOKEN`，前端通过 Google 登录 + `ALLOWED_EMAILS` 限制访问
- **Gemini 免费额度的数据可能被用于改进 Google 产品**，处理私人邮件建议使用付费额度

## License

[MIT](LICENSE)
