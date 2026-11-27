# Word Notes 单词本

> 340 万词库 + 三级降级查词：把「只记得大概」变成「查得到、存得下」。

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.142.2-009688?logo=fastapi&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.1.1-D71F00)
![MySQL](https://img.shields.io/badge/MySQL-8.0-4479A1?logo=mysql&logoColor=white)
![pytest](https://img.shields.io/badge/pytest-9.2.0-0A9EDC?logo=pytest&logoColor=white)
[![CI](https://github.com/Galaxy0323/vocab-box/actions/workflows/ci.yml/badge.svg)](https://github.com/Galaxy0323/vocab-box/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

[项目展示页（GitHub Pages）](https://galaxy0323.github.io/vocab-box/) · [GitHub 仓库](https://github.com/Galaxy0323/vocab-box)

![Word Notes 首页实时查词联想](docs/screenshots/01-home-suggest.webp)

> 输入 `app` 实时返回 10 条候选，来自启动预热的 3 万条高频词内存缓存。

一个单用户的英文查词与生词管理工具：英文支持前缀联想、发音纠错，中文支持释义检索与语义召回，查到即可收藏，并支持批量管理与长文本提词。后端 FastAPI + SQLAlchemy 异步 + MySQL，前端 5 个页面用原生 HTML/CSS/JS，零构建工具。

## 快速体验

```bat
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements-dev.txt
venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
```

> 启动前需先完成两件事：在 `.env` 配置 `DATABASE_URL`、用 `import_dict.py` 导入词库。完整步骤见「运行指南」。

## 目录结构

```
word_notes/
├── main.py              # 后端全部逻辑：路由、两级缓存、AI 服务层、ORM 模型
├── import_dict.py       # SQLite 词库 → MySQL 分批迁移
├── tests/                # 24 个接口用例（aiosqlite 内存库，不依赖真实 MySQL）
├── frontend/             # 5 个页面 + 6 个 JS + 6 个 CSS，原生实现
├── requirements.txt      # 运行依赖（版本锁定）
├── requirements-dev.txt  # 运行依赖 + 测试与迁移依赖
├── start.bat             # Windows 一键启动（清端口、轮询就绪、开浏览器）
└── data/                 # 词库源文件（.gitignore 忽略，需自备）
```

## 功能特性

| 能力 | 说明 |
| --- | --- |
| 英文查词 | 输入过程做前缀联想，回车后走 soundex 发音纠错与字符串相似度排序 |
| 中文查词 | 按中文释义检索，中文描述先交给大模型做语义召回，失败再回退本地词库 |
| AI 智能查词 | 一次返回多个候选词与推荐理由，音标释义由本地词库批量补全 |
| 单词本 | 新增收藏、重复校验、列表、按 id 删除、批量删除、已收藏检查 |
| 文本清洗 | 从英文文章中提取单词并去重保序，保留 `it's`、`well-known` 这类含撇号或连字符的词 |
| 单词详情 | 展示单词、音标与释义，详情页按来源页返回 |

## 界面预览

![功能演示](docs/screenshots/word-notes-demo.gif)

> 五个界面的轮播演示，全部为本地服务真实运行状态截图。

<details>
<summary>展开查看四张分界面截图</summary>

| 中文释义查词 | 单词本 |
| --- | --- |
| ![中文联想](docs/screenshots/02-home-chinese.webp) | ![单词本](docs/screenshots/03-vocab.webp) |

| 单词详情 | 文本清洗 |
| --- | --- |
| ![详情页](docs/screenshots/04-detail.webp) | ![清洗结果](docs/screenshots/05-wash.webp) |

</details>

## 查词链路

```mermaid
flowchart TD
    IN[用户输入] --> LANG{输入语言}
    LANG -->|英文，输入中| EN["GET /api/dictionary/en"]
    EN --> EN1["内存前缀缓存<br/>3 万高频词"]
    EN1 -->|命中不足 10 条| EN2["MySQL 前缀回表"]
    EN1 -->|已满 10 条| EN3["统一排序取前 10"]
    EN2 --> EN3

    LANG -->|英文，回车| FZ["GET /api/dictionary/fuzzy"]
    FZ --> FZ1["SOUNDEX 函数索引取候选（frq>0）"]
    FZ1 --> FZ2["difflib 相似度排序"]
    FZ2 -->|有结果| FZ3["展示纠错候选"]
    FZ2 -->|无结果| AI["POST /api/dictionary/ai"]
    AI --> FZ3

    LANG -->|中文，输入中| ZH["GET /api/dictionary/zh"]
    ZH --> ZH1["内存释义包含匹配"]
    ZH1 -->|命中不足 10 条| ZH2["MySQL 释义回表"]
    ZH1 --> ZH3["统一排序取前 10"]
    ZH2 --> ZH3

    LANG -->|中文，回车| AI2["POST /api/dictionary/ai"]
    AI2 -->|有结果| AI3["展示候选<br/>本地词库补全音标释义"]
    AI2 -->|不可用或为空| ZH
```

三级降级的设计意图：

1. **内存热词前缀**：启动时按词频把 3 万条高频词载入内存，覆盖日常输入的绝大多数前缀，避免每敲一个字母就查 340 万行。
2. **SQL 回表 + 发音纠错**：内存不足 10 条时回表补齐；回车无结果时走 `LEFT(SOUNDEX(word), 4)` 函数索引取候选（排除 `frq` 为 0 或 NULL 的无效词频），再用 `difflib` 按相似度排序。
3. **大模型语义兜底**：只有前两级都无结果才调用 DeepSeek，把最贵的一步放在链路末尾。

单词详情页先请求 `/api/dictionary/exact` 精确匹配，未命中再转 `/api/dictionary/fuzzy`。

## 运行指南

### 环境要求

- Python 3.13
- MySQL 8.0（本地默认 `127.0.0.1:3306`）
- Windows 可直接用 `start.bat`；Linux/macOS 把 `venv\Scripts\` 换成 `venv/bin/`

### 1. 安装依赖

`start.bat` 依赖项目内的 `venv` 路径，建议直接建在项目根目录。

```bat
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` 通过 `-r requirements.txt` 带入全部运行依赖，另外补上测试与迁移所需包。只装 `requirements.txt` 时，迁移脚本和测试用例都无法执行。

### 2. 建库并配置 `.env`

`create_all` 只创建业务表 `word`，词库表 `dict` 由迁移脚本写入。先手工创建 `DATABASE_URL` 指向的空库，库名按自己的 `.env` 填写。

```sql
CREATE DATABASE words CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

在项目根目录新建 `.env`，该文件已被 `.gitignore:5` 忽略，请勿提交。

```dotenv
DATABASE_URL=mysql+aiomysql://<用户>:<密码>@127.0.0.1:3306/<库名>
DEEPSEEK_API_KEY=<可选>
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
```

| 键 | 必填 | 说明 | 来源 |
| --- | --- | --- | --- |
| `DATABASE_URL` | 是 | MySQL 异步连接串，无默认值，缺失时应用启动即失败 | `main.py:23-24` |
| `DEEPSEEK_API_KEY` | 否 | 未配置时 AI 查词接口返回 501，前端回退本地词库 | `main.py:207`，`main.py:577` |
| `DEEPSEEK_BASE_URL` | 否 | 默认 `https://api.deepseek.com` | `main.py:208` |
| `DEEPSEEK_MODEL` | 否 | 默认 `deepseek-chat` | `main.py:209` |

密码含特殊字符时要做 URL 编码。`import_dict.py` 读同一个变量并把驱动前缀换成 `+pymysql`，因此只需维护一份连接串。

### 3. 准备并导入词库

把含 `stardict` 表的 SQLite 词库放到 `data/stardict.db`。`data/` 已被 `.gitignore:6` 忽略，仓库内不包含该数据文件，需自备。文件缺失时脚本会给出明确提示并退出，不会误建空库。

```
venv\Scripts\python.exe import_dict.py
```

脚本按每批读 20000 行、写 5000 行分块迁移，源库约 812 MiB、340 万行，全量导入耗时较长。脚本会先检查 `dict` 是否已有数据，有则跳过导入（避免重复追加）；需要重导时先执行 `TRUNCATE TABLE dict`。导入完成后脚本会补建 4 个索引（`frq`、`word` 前缀、`SOUNDEX` 函数索引、`translation` 的 ngram 全文索引），本机建索引约 5–6 分钟；已存在的索引会跳过。已有词库但缺少索引时，可手动执行：

```sql
ALTER TABLE dict ADD INDEX ix_dict_soundex_frq ((CAST(LEFT(SOUNDEX(word), 4) AS CHAR(4))), frq);
ALTER TABLE dict ADD FULLTEXT INDEX ft_dict_translation (translation) WITH PARSER ngram;
```

缺少这两个索引时功能仍可用，但 fuzzy 要十几秒、中文回表要数秒。

### 4. 启动

Windows 下直接运行 `start.bat`，脚本会清理占用 8000 端口的旧进程、拉起服务并打开浏览器。手动启动执行：

```
venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
```

启动期依次执行建表、预热词典缓存、初始化 LLM 客户端（`main.py:276`）。`dict` 表缺失（尚未导入词库）时服务仍会启动，只是词典查询返回空列表，并在日志打印导入提示。随后访问：

| 地址 | 用途 |
| --- | --- |
| `http://127.0.0.1:8000/` | 应用入口 |
| `http://127.0.0.1:8000/docs` | Swagger 交互文档 |

## 技术栈

| 层 | 版本与依赖 | 来源 |
| --- | --- | --- |
| 语言 | Python 3.13 | 运行环境 |
| Web 框架 | FastAPI 0.142.2，uvicorn 0.54.0 | `requirements.txt` |
| 数据校验 | Pydantic 2.13.5 | `requirements.txt` |
| ORM 与异步驱动 | SQLAlchemy 2.1.1，aiomysql 0.3.2，greenlet 3.5.6 | `requirements.txt` |
| 同步迁移驱动 | PyMySQL 1.2.3，pandas 3.0.6 | `requirements.txt`，`requirements-dev.txt` |
| 配置 | python-dotenv 1.2.4 | `requirements.txt` |
| 智能查词 | openai 3.54.0，走 DeepSeek 兼容协议 | `requirements.txt` |
| 文档 CDN 修复 | fastapi-cdn-host 0.10.0 | `requirements.txt`，`main.py:283-289` |
| 前端 | 原生 HTML、CSS、JavaScript，5 个页面，零构建工具 | `frontend/` |
| 测试 | pytest 9.2.0，pytest-asyncio 1.5.0，httpx 0.28.1，aiosqlite 0.22.1 | `requirements-dev.txt` |

## 接口清单

| 方法 | 路径 | 用途 | 来源 |
| --- | --- | --- | --- |
| GET | `/`、`/home`、`/vocab`、`/wash` | 页面路由 | `main.py:312-334` |
| GET | `/favicon.ico` | 空响应，避免 404 噪声 | `main.py:336` |
| POST | `/api/words` | 新增收藏，201 / 422 / 409 | `main.py:354` |
| GET | `/api/words` | 收藏列表，缓存优先 | `main.py:375` |
| GET | `/api/words/check` | 检查是否已收藏 | `main.py:394` |
| DELETE | `/api/words/{word_id}` | 删除单个 | `main.py:412` |
| DELETE | `/api/words` | 批量删除，body 传 ids | `main.py:425` |
| GET | `/api/dictionary/en` | 英文前缀查词 | `main.py:439` |
| GET | `/api/dictionary/zh` | 中文释义查词 | `main.py:473` |
| GET | `/api/dictionary/exact` | 精确查词 | `main.py:522` |
| GET | `/api/dictionary/fuzzy` | 拼写纠错 | `main.py:539` |
| POST | `/api/dictionary/ai` | AI 智能查词，200 / 501 / 502 | `main.py:577` |
| POST | `/api/tools/clean-text` | 文本提取去重 | `main.py:679` |

合计 11 个业务接口，另有 4 个页面路由、1 个 favicon 探测与 1 个 `/static` 挂载（`main.py:309`）。

## 测试

```
venv\Scripts\python.exe -m pytest -q
```

共 24 个接口用例，本机约 5 秒跑完。测试用 `aiosqlite` 内存库替换 MySQL，通过 `app.dependency_overrides[get_database]` 覆盖会话工厂；`ASGITransport` 直接挂载 app，不触发 lifespan，因此不访问真实数据库、不执行缓存预热。每个用例独立建库，并清空 `DICT_CACHE`、`_words_cache` 与版本号，同时用 `monkeypatch` 隔离 LLM 客户端状态（`tests/test_api.py`，`pytest.ini`）。新增覆盖：`Apple`/`apple` 大小写不一致的收藏检查、`frq=0`/NULL 不参与纠错候选、`dict` 表缺失时预热不抛异常。

SQLite 没有内置 `soundex`，测试库注册了一份与 MySQL 规则对齐的 Python 实现，使 fuzzy 正常路径可被真实覆盖，并新增 `apol` 到 `apple` 的纠错用例（`tests/test_api.py:17-19`，`tests/test_api.py:44-45`）。

## 实现要点

1. **热词缓存加三级降级查词**。针对 340 万行词库上「每敲一个字母就查一次库」的延迟问题，启动时按词频把 3 万条高频词预热进内存，输入过程走内存前缀匹配；回车后依次降级到 soundex 发音纠错、difflib 相似度排序，仍无结果才调 DeepSeek 语义兜底。用可控内存换取热词查询的响应速度，同时把最贵的大模型调用放在链路最后。

2. **中英查询路径分离**。英文走前缀联想与拼写纠错，中文按释义匹配本地词库，中文描述则先交给大模型做语义召回、失败再回退词库。两条路径各司其职，避免用一套匹配规则硬套两种语言，也让 AI 只负责它擅长的语义召回。

3. **统一排序规则与词频优先**。抽出公共四级排序函数，内存命中与数据库补齐共用同一套规则，结果拼接后顺序不跳动。词频字段同时用于预热筛选、回表结果排序与 soundex 候选集裁剪，高频词优先展示，提高首屏结果的相关性。

4. **单词本缓存一致性**。写操作原本在事务提交之前就置空缓存，并发读可能查到提交前的旧数据并把旧列表回填，造成缓存长期变脏。改为先提交再失效，并加版本号做乐观校验：读请求记录版本，回填前比对，版本变化就放弃回填。修复后新增 4 条顺序契约用例，并在真实 aiomysql 驱动上验证了写入、列表可见、删除的完整链路。

5. **大模型服务层解耦与防御性解析**。把 SDK 的认证、限流、超时、接口、兜底五类异常统一收敛为自定义异常，再映射成 HTTP 502；即使指定了 `response_format=json_object`，返回仍做标准 JSON、顶层数组、正则提取三级解析，并对数组元素做类型守卫。`count` 参数用 `Field(ge=1, le=20)` 约束，越界返回 422。

6. **零外部依赖的接口测试**。24 个用例用内存库加依赖覆盖做到不碰真实 MySQL、不触发 lifespan，覆盖写入校验、唯一约束冲突、缓存失效、批量删除、词典主力接口与 AI 未配置降级。主动补齐了 SQLite 与 MySQL 的 soundex 方言差异，让 fuzzy 正常路径真正被覆盖，而不是被短输入短路绕开。

7. **按故障模式反推前端防御**。150ms 防抖配合 `AbortController` 取消在途请求，解决慢响应覆盖新结果的竞态；所有插入 `innerHTML` 的数据经过转义；长按 500ms 进入管理模式并用标记吞掉随后的 click；清洗页用 sessionStorage 做状态恢复，容量超限有两档降级；重复收藏改判 `err.status === 409`，不再依赖后端文案。

8. **基于数据的自我审查与治理**。词性字段先从 `response_model` 过滤字段的契约层定位问题，补上后查全表发现 98% 以上为空或统计串，于是从 ORM、输出模型、前端渲染、CSS 到测试种子数据一次性移除。同期完成凭据审计、开发依赖拆分、启动脚本编码修复，把「能跑」推进到「可复现、可交接」。

## 技术难点与解决过程

### 一、缓存失效早于事务提交

现象是写操作后偶发「刚加的词刷新没了」。排查发现 `get_database` 是 yield 型依赖，`commit()` 发生在路由返回之后，而三处写接口在路由内部就调用了 `invalidate_words_cache()`。窗口在于：写请求 A 失效缓存后尚未提交，读请求 B 查库看不到 A 的数据，把旧列表回填缓存，A 再提交，缓存长期缺少新词。

只把失效挪到提交之后仍有残留窗口，因为 B 可能已经开始查库。最终做法是两步同时做：三处写接口提前 `await db.commit()`，再失效；`list_words` 用版本号做乐观校验，版本变化就只返回本次查询结果、不写缓存。审核阶段实测确认提前提交后 teardown 的二次 commit 幂等，`expire_on_commit=False` 保证提交后返回对象属性可读。修复由 4 条回归用例固化，并在真实 MySQL 驱动上跑通全链路。

### 二、Windows 启动脚本中文乱码

`start.bat` 是 GBK 编码的中文注释配 `chcp 65001`，控制台显示乱码。第一反应是把文件转成 UTF-8 无 BOM，本机实测发现 `chcp 65001` 下 cmd 会吞掉中文行的首字节，把 `echo 正在启动服务` 当成非法命令执行。改为保持 GBK 字节不动，只把控制台代码页换回 `chcp 936`。32 行里仅 1 行变化，中文行字节与 CRLF 行尾全部保持，改动面缩到一个 ASCII 字节。

### 三、迁移脚本连不上库与凭据盲区

`DATABASE_URL` 收进 `.env` 后，迁移脚本用 `create_engine` 能构造引擎，`connect()` 却抛 `MissingGreenlet`。原因是 `.env` 里是 `+aiomysql` 异步连接串，而 pandas 的 `to_sql` 走同步连接。改为读取后替换成 `+pymysql`，并补上 `load_dotenv()` 与空值守卫。

同期做凭据审计时发现，连接串形如 `协议://<用户>:<口令>@<主机>` 时并不包含 `password` 字样，按关键字搜索必然漏掉。结论是审计要按 `://[^:]+:[^@]+@` 模式扫描并查历史；若历史中确有明文，修复要同时做「改读环境变量」「重建历史」「轮换口令」三件事。本项目已把连接串收进 `.env`，且 `.env` 自首次提交起就在 `.gitignore` 中，当前提交历史不含明文凭据。

### 四、从契约 bug 到字段治理

`DictOut` 未声明 `pos` 时，`response_model` 会过滤掉该字段，前端的词性标签恒拿不到值。补上字段并实测接口透出后，进一步查全表数据分布：`pos` 的有效值只有约 1.5%，格式是 `v:11/n:89` 这类词性占比统计串，直接展示对用户没有信息量，且 `translation` 里通常已含词性。于是做了第二次判断，按五处同步移除，回归用例同步更新。修复与删除是两次独立判断，前者验证契约机制，后者做数据治理。

### 五、测试库与生产库的方言差异

`fuzzy` 依赖 MySQL 的 `SOUNDEX` 函数，而 SQLite 没有内置实现，原有唯一涉及 fuzzy 的用例传 `q="ab"` 在长度判断处短路，恰好绕开了这条路径。解决办法是给测试库注册一份与 MySQL 规则对齐的 Python `soundex`，并新增 `apol` 到 `apple` 的真实纠错用例，让正常路径进入覆盖范围。

## 量化成果

以下数字均可由命令或源码复现，不是估算值。

| 指标 | 数值 | 获取方式 |
| --- | --- | --- |
| 词库总行数 | 3,402,564 | `SELECT COUNT(*) FROM stardict`（只读查询源库） |
| `frq > 0` 行数 | 42,231，约 1.24% | 同上 |
| `definition` 为空 | 3,225,488，约 94.8% | 同上 |
| 源词库体积 | 811.9 MiB | 文件属性 |
| 预热缓存上限 | 30,000 条 | `main.py:94` |
| 联想结果上限 | 10 条，不足 10 条才回表补齐 | `main.py:439-470` |
| soundex 候选与返回 | 取 200 条候选，相似度排序后取前 10 | `main.py:539-575` |
| fuzzy 查询耗时（本机） | 约 0.01–0.05 秒（命中函数索引，13 条候选） | `EXPLAIN` + 计时 |
| 中文查词耗时（本机） | 2 字以上约 0.1 秒（ngram 全文索引）；单字约 4–5 秒（回退 LIKE） | 同上 |
| 业务接口 | 11 个，另 4 页面路由、1 favicon、1 静态挂载 | `main.py` 路由定义 |
| 前端文件 | 5 个 HTML、6 个 JS、6 个 CSS、4 张图片 | `frontend/` |
| 接口测试用例 | 24 个全部通过，本机约 5 秒 | `pytest -q` |
| 连接池 | `pool_size=10`，`max_overflow=20` | `main.py:24` |
| LLM 调用参数 | 超时 15 秒，`temperature=0.3`，`max_tokens=500` | `main.py:232`，`main.py:240-241` |
| 前端防抖与长按 | 150ms 防抖，500ms 长按 | `home.js:3`，`vocab.js:47` |
| 迁移分批 | 每批读 20000 行、写 5000 行 | `import_dict.py:7`，`import_dict.py:31` |
| 服务端口 | 8000 | `start.bat:11` |

## 已知限制

| 限制 | 说明与来源 |
| --- | --- |
| 缓存为进程内全局 | 多 worker 部署时各进程缓存独立，写操作只失效所在进程，版本号方案仅保证单进程内一致（`main.py:96-100`） |
| 词典缓存启动一次性加载 | 运行期不更新，词库变更后需重启（`main.py:156`） |
| 无数据库迁移工具 | 启动靠 `create_all` 建表，且只建 `Base.metadata` 的 `word` 表，`dict` 表必须先跑迁移脚本（`main.py:200`） |
| 无用户鉴权 | 定位为单用户工具，未做账号体系 |
| CORS 仅放行一个来源 | `http://127.0.0.1:5500`，页面实际由 8000 同源托管，该配置对主路径不生效（`main.py:293`） |
| 中文单字查询仍走 LIKE | 2 字以上走 ngram 全文索引（`main.py:492`）；单字和 SQLite 测试库回退 `LIKE '%q%'`，本机单字约 4–5 秒 |
| 全文索引分词粒度 | InnoDB `ngram_token_size=2`，1 个汉字无法命中全文索引，因此保留单字 LIKE 兜底 |
| 纠错在 Python 层同步计算 | soundex 候选的 `SequenceMatcher` 相似度排序占用事件循环（`main.py:572`） |
| fuzzy 依赖 MySQL 方言 | 生产 MySQL 走 `LEFT(SOUNDEX(word),4)` 函数索引；测试库需注册自定义 soundex（`main.py:539-575`，`tests/test_api.py:17`） |
| 词库数据不入库 | `data/` 被忽略，clone 后需自备 `stardict.db`；未导入时服务可启动，但词典接口返回空（`main.py:156-187`） |
| 脚本与依赖的平台约束 | `start.bat` 仅适用于 Windows 且依赖项目内 `venv` 路径；仅装 `requirements.txt` 无法运行测试与迁移脚本 |

## 个人贡献

本项目的需求定义、架构分层、数据库模型、11 个业务接口、缓存策略、三级查词降级链、大模型服务层、5 个前端页面与交互逻辑、迁移脚本、启动脚本以及 24 个接口测试用例，全部由本人独立设计与实现。上面「技术难点与解决过程」五节记录的排查、方案取舍与验证，也由本人完成。

需要与外部资料区分开的边界如下。以下属于公开依赖、第三方数据源或通用技术资料，不属于本人产出的代码，也不是由他人代写的实现：

| 类别 | 内容 |
| --- | --- |
| 第三方数据源 | 开源 stardict SQLite 词库，提供 340 万行词条与词频字段 |
| 外部服务 | DeepSeek API，通过 OpenAI SDK 兼容协议调用 |
| 框架与库 | FastAPI、SQLAlchemy、Pydantic、pandas、pytest、httpx、aiosqlite、fastapi-cdn-host 等，及其官方文档 |
| 平台能力与标准库 | MySQL `SOUNDEX`、Python `difflib`、正则与 `sessionStorage` 等浏览器与语言内置能力 |
| 通用理论 | Zipf 词频分布、读穿缓存与乐观并发控制、HTTP 状态码语义等公开工程知识 |

换句话说，代码与工程决策是独立完成的，外部部分只提供数据、运行时依赖与公开知识。

## 后续可改进方向

从上述限制自然延伸出四件事：用 Redis 或缓存版本号服务替换进程内全局缓存，支撑多 worker；用 Alembic 管理表结构；把单字中文查询也纳入索引方案（当前回退 LIKE）；按 `routers / services / models` 拆分单文件后端，并按需补上用户鉴权。这些目前只做方案层面的设计，未进入代码。
