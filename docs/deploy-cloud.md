# 部署 Job Tracker 到云端（Neon + Cloud Run + Vercel）

```
浏览器 ──HTTPS──▶ Vercel（Next.js：Google 登录 + /api/v1 鉴权代理）
                        │  X-API-Token（服务端注入，浏览器拿不到）
                        ▼
                Cloud Run（FastAPI）──▶ Gemini / Tavily / Gmail API（只读）
                        │
                        ▼
                Neon（Postgres + pgvector）

Cloud Scheduler ──每 30 分钟──▶ POST /api/v1/gmail/sync（带 X-API-Token）
GitHub Actions ──main 有 backend 改动──▶ CI → 构建镜像 → 迁移 Job → 部署 Cloud Run
```

安全模型：
- 前端：只有 `ALLOWED_EMAILS` 里的 Google 账号能登录（`src/proxy.ts` 做页面跳转，`app/api/v1/[...path]/route.ts` 做真正的校验）。
- 后端：设置了 `API_TOKEN` 后，所有 `/api/v1` 路由都要求 `X-API-Token`，`/docs` 和 `/openapi.json` 关闭；只有 `/health` 公开。
- 本地开发不受影响：不设 `GOOGLE_CLIENT_ID` 和 `API_TOKEN` 就和以前一样直接用。

下面的命令假设：

```bash
PROJECT_ID=你的-gcp-项目-id
REGION=australia-southeast2          # 墨尔本
REPO=JunweiXue1223/mail-dashboard
```

## 1. 数据库：Neon

1. 在 neon.tech 建项目，区域选 **AWS Asia Pacific (Sydney)**。
2. 复制 **直连（不是 pooled，host 里没有 `-pooler`）** 的连接串，改成 asyncpg 格式：
   - Neon 给的：`postgresql://USER:PASS@ep-xxx.ap-southeast-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require`
   - 填进去的：`postgresql+asyncpg://USER:PASS@ep-xxx.ap-southeast-2.aws.neon.tech/neondb?ssl=require`
   - 原因：pooled 连接走 PgBouncer 事务模式，asyncpg 的 prepared statements 会报错；asyncpg 不认识 `sslmode` / `channel_binding` 参数。
3. pgvector 扩展由迁移 `0001` 自动 `CREATE EXTENSION`，不用手动开。

## 2. GCP 一次性设置

```bash
gcloud config set project $PROJECT_ID
gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com cloudscheduler.googleapis.com \
  iamcredentials.googleapis.com sts.googleapis.com

# 镜像仓库
gcloud artifacts repositories create jobtracker --repository-format=docker --location=$REGION

# 运行时身份：只能读 secret
gcloud iam service-accounts create jobtracker-api
RUNTIME_SA=jobtracker-api@$PROJECT_ID.iam.gserviceaccount.com
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member=serviceAccount:$RUNTIME_SA --role=roles/secretmanager.secretAccessor

# 部署身份：给 GitHub Actions 用
gcloud iam service-accounts create github-deployer
DEPLOY_SA=github-deployer@$PROJECT_ID.iam.gserviceaccount.com
for role in roles/run.admin roles/artifactregistry.writer; do
  gcloud projects add-iam-policy-binding $PROJECT_ID --member=serviceAccount:$DEPLOY_SA --role=$role
done
gcloud iam service-accounts add-iam-policy-binding $RUNTIME_SA \
  --member=serviceAccount:$DEPLOY_SA --role=roles/iam.serviceAccountUser
```

### Workload Identity Federation（GitHub 不存任何 GCP 密钥）

```bash
PROJECT_NUMBER=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
gcloud iam workload-identity-pools create github --location=global
gcloud iam workload-identity-pools providers create-oidc github-repo \
  --location=global --workload-identity-pool=github \
  --issuer-uri=https://token.actions.githubusercontent.com \
  --attribute-mapping=google.subject=assertion.sub,attribute.repository=assertion.repository \
  --attribute-condition="assertion.repository=='$REPO'"
gcloud iam service-accounts add-iam-policy-binding $DEPLOY_SA \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/attribute.repository/$REPO"
```

## 3. Secrets（Secret Manager）

```bash
put() { printf '%s' "$2" | gcloud secrets create "$1" --data-file=-; }
put database-url  'postgresql+asyncpg://...?ssl=require'
put gemini-api-key '...'
put api-token     "$(openssl rand -hex 32)"     # 记下来，Vercel 和 Scheduler 要用
put ingest-token  "$(openssl rand -hex 32)"
put tavily-api-key '...'                         # 可选；用的话 GitHub 变量 USE_TAVILY=true

# Gmail：先在本机登录生成 token（只读 scope），再上传两个文件
cd backend && .venv/bin/python -m app.cli gmail-auth && cd ..
gcloud secrets create gmail-credentials --data-file=data/credentials.json
gcloud secrets create gmail-token       --data-file=data/token.json
```

Cloud Run 把两个 Gmail 文件以只读方式挂到 `/secrets/...`。刷新后的 access token 只保存在内存里（`services/gmail.py` 的 `_save_refreshed`），refresh token 一直在 secret 里，所以没关系。

## 4. GitHub 变量，然后第一次部署

Repo → Settings → Secrets and variables → Actions → **Variables**（这些都不是密钥）：

```bash
gh variable set GCP_PROJECT_ID   -b "$PROJECT_ID"
gh variable set GCP_REGION       -b "$REGION"
gh variable set GCP_AR_REPO      -b jobtracker
gh variable set GCP_RUNTIME_SA   -b "$RUNTIME_SA"
gh variable set GCP_DEPLOY_SA    -b "$DEPLOY_SA"
gh variable set GCP_WIF_PROVIDER -b "projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/providers/github-repo"
gh variable set DEFAULT_USER_EMAIL -b junweixue1223@gmail.com
gh variable set USE_TAVILY -b true   # 没建 tavily-api-key 就设 false
```

然后在 Actions 里手动运行 **Deploy backend**（或 push 一次 backend 改动）。流程：
1. 跑完整 CI（后端 pytest + ruff，前端 lint/typecheck/build）；
2. 构建镜像推到 Artifact Registry；
3. 用 Cloud Run Job 跑一次 `alembic upgrade head`（服务本身启动时不再迁移，避免多实例抢跑）；
4. 部署服务，最后一行输出服务 URL（`https://jobtracker-api-xxxx.a.run.app`）。

验证：

```bash
API=https://jobtracker-api-xxxx.a.run.app
curl $API/health                                      # 200
curl -i $API/api/v1/jobs                              # 401
curl -H "X-API-Token: <api-token>" $API/api/v1/jobs   # 200
```

关键参数（都写在 workflow 里）：
- `--no-cpu-throttling`：ingest、重试、Gmail 同步都是返回 202 之后的后台任务，CPU 被限流就会卡住。
- `--max-instances 1`：Gmail 同步锁是进程内的。
- `--min-instances 0`：没人用时不收费；第一次请求有几秒冷启动。
- `--timeout 300`：面试准备是同步生成的。

## 5. 定时同步：Cloud Scheduler

```bash
gcloud scheduler jobs create http jobtracker-gmail-sync \
  --location=australia-southeast1 \
  --schedule="*/30 * * * *" --time-zone="Australia/Melbourne" \
  --uri="$API/api/v1/gmail/sync" --http-method=POST \
  --headers="X-API-Token=<api-token>"
```

（如果 `australia-southeast2` 支持 Cloud Scheduler 也可以用它；任务在哪个区域不影响调用 Cloud Run。）
同步用 History API 游标，每次只拉新邮件。返回 409 表示上一次还在跑，或者 Gmail 授权过期。

## 6. 前端：Vercel

1. 在 Google Cloud Console → APIs & Services → Credentials，新建一个 **Web application** 类型的 OAuth client（和 Gmail 用的桌面 client 分开）：
   - Authorized redirect URIs：`https://<你的域名>/api/auth/callback`，本地测试再加 `http://localhost:3000/api/auth/callback`
   - 登录只要 `openid email`，不涉及 Gmail 权限。
2. Vercel → Add New Project → 选这个 repo，**Root Directory 填 `frontend`**。
3. Environment Variables（Production）：

   | 变量 | 值 |
   |---|---|
   | `BACKEND_URL` | Cloud Run URL（构建时也会用到，改了要重新部署） |
   | `API_TOKEN` | 和 secret `api-token` 相同 |
   | `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | 上面新建的 Web client |
   | `ALLOWED_EMAILS` | `junweixue1223@gmail.com` |
   | `SESSION_SECRET` | `openssl rand -base64 32` |
   | `APP_URL` | `https://<你的域名>`（和 redirect URI 一致） |

4. `frontend/vercel.json` 把函数放在 `syd1`（悉尼），离 Cloud Run 和 Neon 都近。
5. API 代理路由设了 `maxDuration = 300`。如果你的 Vercel 套餐上限更低，构建时会提示；那就把面试准备改成异步，或者把前端也放到 Cloud Run。
6. 之后 push 到 main，Vercel 会自动部署前端。

## 7. 日常维护

- **Gmail 授权过期（OAuth 应用在 Testing 模式下约 7 天）**：同步会返回 409，提示需要重新登录。在本机重新授权，然后上传新版本：
  ```bash
  cd backend && .venv/bin/python -m app.cli gmail-auth && cd ..
  gcloud secrets versions add gmail-token --data-file=data/token.json
  # 改一个 label 来新建 revision，让新实例读取最新的 secret
  gcloud run services update jobtracker-api --region $REGION --update-labels=token-rotated=$(date +%s)
  ```
- **更换 API token**：给 `api-token` 加新版本，再同步更新 Vercel 的 `API_TOKEN` 和 Scheduler 的 header，然后重新部署两边。
- **日志**：Cloud Run → Logs（每个 pipeline 阶段的错误也写在 `email_logs.error` 里）。
- **费用**：Neon 免费额度、Cloud Run 按用量计费（`--no-cpu-throttling` 在实例存活期间按实例时间计费，`min-instances 0` 时空闲不收费）、Scheduler 前 3 个任务免费、Vercel Hobby 免费。Gemini 按你原来的额度。
