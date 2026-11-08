# Mail Dashboard

从 Gmail 拉取邮件，用 LLM（Gemini）分类为 **Job tracker / House rent / Personal info / Ads / Other**，
在 Streamlit 里筛选查看，并可以用一个只读的问答 agent 向自己的邮箱提问。

```
Gmail API (只读) → 预处理(去HTML/遮蔽长数字) → 规则预判 / Gemini 分类+字段提取 → SQLite → Streamlit
                                                                              └→ 问答 Agent（只读工具）
```

## 快速开始

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # 填入 GEMINI_API_KEY
```

1. 按下面的 **Google Cloud 设置** 拿到 `credentials.json`，放到 `data/credentials.json`
2. 确认分类模型：`python -m mail.llm --list-models`，把最新的 Flash 型号写进 `.env` 的 `CLASSIFY_MODEL`
3. 首次同步（会打开浏览器让你登录 Google 并授权只读权限）：
   ```bash
   python -m mail.sync --days 30 --max 200
   ```
4. 启动界面：
   ```bash
   streamlit run app.py
   ```

## Google Cloud 设置（只需一次）

1. 打开 <https://console.cloud.google.com/>，新建一个项目（例如 `mail-dashboard`）
2. **APIs & Services → Library**，搜索 **Gmail API** → Enable
3. **APIs & Services → OAuth consent screen**（新版界面叫 *Google Auth Platform*）：
   - User type 选 **External**，填应用名和你的邮箱
   - Scopes 可以不填（代码里只申请 `gmail.readonly`）
   - **Test users / Audience** 里把你自己的 Gmail 地址加进去
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**
   - Application type 选 **Desktop app**
   - 下载 JSON，重命名为 `credentials.json`，放到 `data/` 目录下

> 应用处于 *Testing* 状态时，Google 签发的登录凭据大约 7 天过期。
> 到期后删除 `data/token.json` 重新运行同步即可重新登录。

## 项目结构

| 文件 | 作用 |
|---|---|
| `categories.yaml` | 类别定义。新增类别只改这里 |
| `mail/gmail_client.py` | OAuth 登录、拉取与解析邮件 |
| `mail/preprocess.py` | HTML 转文本、遮蔽 6 位以上数字（验证码/卡号）、规则预判（Gmail Promotions → Ads） |
| `mail/llm.py` | LLM 抽象层（目前是 Gemini）。换模型只动这里和 `agent.py` |
| `mail/classifier.py` | Pydantic schema + 分类 prompt，结构化输出 |
| `mail/db.py` | SQLite：`emails` 与 `classifications` 两张表 |
| `mail/sync.py` | 命令行：拉取 + 分类 |
| `mail/agent.py` | 问答 agent：工具定义 + 手写的 agent 循环 |
| `app.py` | Streamlit：Dashboard 页 + Ask your inbox 页 |

## 隐私与安全

- Gmail 权限只有 **`gmail.readonly`**，程序无法发送、删除或修改邮件
- `data/`（凭据、token、数据库）和 `.env` 已在 `.gitignore` 中，**不要提交**
- 发给模型前会截断正文并遮蔽长数字串
- 问答 agent 只有本地只读工具；`personal` 类邮件只向 agent 暴露标题和摘要，不暴露正文
- 邮件内容视为不可信输入：系统提示要求模型忽略邮件里的任何“指令”
- **Gemini 免费额度的数据可能被用于改进 Google 产品**，处理私人邮件建议使用付费额度，并自行确认最新条款

## 常用命令

```bash
python -m mail.sync --classify-only     # 只重新分类未分类的邮件
pytest                                  # 运行离线测试（不调用任何 API）
```

## Roadmap

- [x] MVP：同步、分类、Dashboard 筛选、手动纠正类别
- [x] 问答 agent（只读）
- [ ] Job tracker：按公司/职位归并成申请记录 + 看板视图（归并 agent）
- [ ] 增量同步（Gmail History API）+ 定时运行
- [ ] 每日简报
