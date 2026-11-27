# 标准库
import os, re, difflib, json
from datetime import datetime
from contextlib import asynccontextmanager
from typing import Optional

# 读取 .env 里的敏感配置
from dotenv import load_dotenv
load_dotenv()

# 第三方
from fastapi import FastAPI, Depends, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, Text, Integer, Float, DateTime, func, select, delete, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from openai import AsyncOpenAI, AuthenticationError, RateLimitError, APIError, APITimeoutError

ASYNC_ENGINE = os.getenv("DATABASE_URL")
async_engine = create_async_engine(ASYNC_ENGINE, pool_size=10, max_overflow=20)
AsyncSessionLocal = async_sessionmaker(bind=async_engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    create_time: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), comment="创建时间")
    update_time: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")


class Word(Base):
    __tablename__ = "word"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    word: Mapped[str] = mapped_column(String(64), unique=True)
    phonetic: Mapped[Optional[str]] = mapped_column(String(50))


class DictBase(DeclarativeBase):
    pass


class Dict(DictBase):
    __tablename__ = "dict"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    word: Mapped[str] = mapped_column(String(50), index=True)
    phonetic: Mapped[Optional[str]] = mapped_column(String(50))
    translation: Mapped[str] = mapped_column(Text, index=True)
    definition: Mapped[str] = mapped_column(Text)
    frq: Mapped[Optional[float]] = mapped_column(Float)


class WordCreate(BaseModel):
    # 与 word.word VARCHAR(64) 对齐：超长插入在 MySQL 严格模式会抛 1406，提前用 422 拦截
    word: str = Field(min_length=1, max_length=64)


class WordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    word: str
    phonetic: Optional[str] = None


class DictOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    word: Optional[str] = None
    phonetic: Optional[str] = None
    translation: Optional[str] = None
    definition: Optional[str] = None


class Input(BaseModel):
    text: str


class SingleWordRequest(BaseModel):
    word: str


class BatchDeleteRequest(BaseModel):
    ids: list[int]


class AILookUpRequest(BaseModel):
    query: str                                  # 用户的描述、词根、部分字母、大意等
    count: int = Field(default=5, ge=1, le=20)  # 返回建议的单词数量，越界直接 422


# ==================== 缓存层 ====================

# 只缓存词频最高的前 N 条，N 可随时调整
DICT_CACHE_LIMIT = 30000

# key = word.lower()，value = Dict ORM 对象
DICT_CACHE: dict[str, "Dict"] = {}

# dict 表是否可用：新克隆尚未导入词库时置为 False，启动不中断，词典接口降级返回空
DICT_TABLE_READY = True

# 单词本列表缓存（写操作提交后置空失效）
# 版本号用于防止并发读把提交前的旧快照回填进缓存
_words_cache: Optional[list[WordOut]] = None
_words_cache_version: int = 0


def _frq_sort_value(row) -> float:
    """公共词频排序值：None / 0 视为无效，统一排最后；数值越小代表越高频。"""
    frq = getattr(row, "frq", None)
    try:
        frq = float(frq)
    except (TypeError, ValueError):
        return float("inf")
    return frq if frq > 0 else float("inf")


def normalize_word(value: str) -> str:
    """统一单词比较口径：去空白 + casefold，与 MySQL 大小写不敏感排序规则对齐。"""
    return (value or "").strip().casefold()


def dialect_name(db: AsyncSession) -> str:
    """取当前会话的数据库方言，用于 MySQL 专属索引分支与 SQLite 测试分支。"""
    try:
        return db.get_bind().dialect.name
    except Exception:
        return ""


def sort_dict_rows(rows) -> list:
    """
    公共排序规则（内存结果与数据库结果共用，保证顺序一致）：
    1. 不带空格的单词优先
    2. 按词频升序（数值越小越高频）
    3. 词长短的优先，最后按字母序保证稳定
    """
    return sorted(
        rows,
        key=lambda r: (
            " " in (getattr(r, "word", "") or ""),
            _frq_sort_value(r),
            len(getattr(r, "word", "") or ""),
            (getattr(r, "word", "") or "").lower(),
        ),
    )


def invalidate_words_cache() -> None:
    """单词本写操作提交后，让列表缓存失效并递增版本。"""
    global _words_cache, _words_cache_version
    _words_cache = None
    _words_cache_version += 1


async def warm_up_cache():
    """启动时只把词频最高的前 DICT_CACHE_LIMIT 条加载进内存。

    frq 数值越小代表越高频；0 与 NULL 视为无效词频，不参与预热。
    dict 表缺失（新克隆尚未导入词库）时不阻断启动，仅降级词典接口。
    """
    global DICT_CACHE, DICT_TABLE_READY
    try:
        async with AsyncSessionLocal() as sess:
            stmt = (
                select(Dict)
                .where(Dict.frq.isnot(None))
                .where(Dict.frq > 0)
                .order_by(Dict.frq.asc())
                .limit(DICT_CACHE_LIMIT)
            )
            rows = (await sess.execute(stmt)).scalars().all()
    except SQLAlchemyError as exc:
        DICT_CACHE.clear()
        DICT_TABLE_READY = False
        print(
            "[WARN] dict 表不可用，词典查询将返回空结果；"
            f"请先运行 python import_dict.py 导入词库。原因：{exc}"
        )
        return

    DICT_CACHE.clear()
    for row in rows:
        if row.word:
            DICT_CACHE[row.word.lower()] = row
    DICT_TABLE_READY = True
    print(f"[cache] dict 表已加载 {len(DICT_CACHE)} 条高频记录（上限 {DICT_CACHE_LIMIT}）")


def cache_search_en(q_lower: str) -> list:
    """内存前缀查词"""
    return [row for word_lower, row in DICT_CACHE.items() if word_lower.startswith(q_lower)]


def cache_search_zh(q: str) -> list:
    """内存中文释义包含查词"""
    return [row for row in DICT_CACHE.values() if row.translation and q in row.translation]


async def create_table():
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


# ==================== AI 服务层（与 Web 层解耦）====================

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

llm_client: Optional[AsyncOpenAI] = None


class LLMServiceError(Exception):
    """大模型服务层通用异常"""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


def init_llm_client() -> None:
    """服务启动时初始化 AI 客户端"""
    global llm_client
    if not DEEPSEEK_API_KEY:
        print("[WARN] 未配置 DEEPSEEK_API_KEY，AI 智能查词不可用")
        return

    llm_client = AsyncOpenAI(
        api_key=DEEPSEEK_API_KEY,
        base_url=DEEPSEEK_BASE_URL,
        timeout=15,
    )
    print("[INFO] DeepSeek AI 客户端初始化完成")


async def call_llm(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.3,
    max_tokens: int = 500,
    require_json: bool = False,
) -> str:
    """通用大模型调用模板（异步非阻塞）"""
    if llm_client is None:
        raise LLMServiceError("AI 服务未初始化，请检查 API Key 配置")

    request_kwargs = {
        "model": DEEPSEEK_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if require_json:
        request_kwargs["response_format"] = {"type": "json_object"}

    try:
        response = await llm_client.chat.completions.create(**request_kwargs)
        return response.choices[0].message.content.strip()
    except AuthenticationError:
        raise LLMServiceError("AI 服务认证失败，请检查 API Key 是否正确")
    except RateLimitError:
        raise LLMServiceError("AI 服务限流，请稍后再试")
    except APITimeoutError:
        raise LLMServiceError("AI 服务请求超时，请稍后重试")
    except APIError as e:
        raise LLMServiceError(f"AI 服务接口错误: {e}")
    except Exception as e:
        raise LLMServiceError(f"AI 服务调用异常: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await create_table()
    await warm_up_cache()
    init_llm_client()
    yield


from fastapi_cdn_host import patch_docs

app = FastAPI(
    lifespan=lifespan,
    swagger_ui_parameters={"favicon": False},
)
patch_docs(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5500"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def no_cache_static(request, call_next):
    """所有响应禁缓存：文件一变浏览器立即拿到新版，避免旧缓存坑"""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response

# 挂载前端静态文件目录
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "frontend")
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/")
async def splash():
    """启动页 — 显示 logo，1.2 秒后自动跳 /home"""
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))


@app.get("/home")
async def home_page():
    """主页面"""
    return FileResponse(os.path.join(FRONTEND_DIR, "home.html"))


@app.get("/vocab")
async def vocab_page():
    """单词本页面"""
    return FileResponse(os.path.join(FRONTEND_DIR, "vocab.html"))

    
@app.get("/wash")
async def wash_page():
    """单词清洗页面"""
    return FileResponse(os.path.join(FRONTEND_DIR, "wash.html"))


@app.get("/favicon.ico")
async def favicon():
    """浏览器默认探测，返回空响应即可（无 404 噪声）"""
    return Response(status_code=204)


async def get_database():
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ==================== 单词本 /api/words ====================

@app.post("/api/words", response_model=WordOut, status_code=201)
async def create_word(new_word: WordCreate, db: AsyncSession = Depends(get_database)):
    """新增收藏单词"""
    word = Word(word=new_word.word.strip())
    if not word.word:
        raise HTTPException(status_code=422, detail="单词不能为空")

    db.add(word)
    try:
        await db.flush()
        await db.refresh(word)
        # 提交必须早于缓存失效，否则并发读会把未提交的旧快照回填进缓存
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="该单词已收藏")

    invalidate_words_cache()
    return word


@app.get("/api/words", response_model=list[WordOut])
async def list_words(db: AsyncSession = Depends(get_database)):
    """获取所有收藏单词（优先读缓存）"""
    global _words_cache
    if _words_cache is not None:
        return _words_cache

    # 记录查库开始时的版本，若期间发生写操作则放弃回填，避免旧快照长期驻留
    version = _words_cache_version
    # create_time 只精确到秒，同秒写入时用 id 倒序保证新词在前、顺序稳定
    res = await db.execute(
        select(Word).order_by(Word.create_time.desc(), Word.id.desc())
    )
    fresh = [WordOut.model_validate(row) for row in res.scalars().all()]
    if version == _words_cache_version:
        _words_cache = fresh
    return fresh


@app.get("/api/words/check")
async def check_word_saved(word: str, db: AsyncSession = Depends(get_database)):
    """检查单词是否已收藏（优先读缓存）"""
    word = word.strip()
    if not word:
        return {"word": word, "saved": False, "id": None}

    word_key = normalize_word(word)
    if _words_cache is not None:
        hit = next((w for w in _words_cache if normalize_word(w.word) == word_key), None)
        return {"word": word, "saved": hit is not None, "id": hit.id if hit else None}

    row = (
        await db.execute(select(Word).where(Word.word == word).limit(1))
    ).scalar_one_or_none()
    return {"word": word, "saved": row is not None, "id": row.id if row else None}


@app.delete("/api/words/{word_id}")
async def delete_word(word_id: int, db: AsyncSession = Depends(get_database)):
    """删除单个单词"""
    row = await db.get(Word, word_id)
    if row is None:
        raise HTTPException(status_code=404, detail="单词表中无该单词")

    await db.delete(row)
    await db.commit()
    invalidate_words_cache()
    return {"msg": f"已删除 {row.word}", "deleted": 1}


@app.delete("/api/words")
async def batch_delete_words(req: BatchDeleteRequest, db: AsyncSession = Depends(get_database)):
    """批量删除（body 传 ids）"""
    if not req.ids:
        return {"msg": "没有要删除的单词", "deleted": 0}

    result = await db.execute(delete(Word).where(Word.id.in_(req.ids)))
    await db.commit()
    invalidate_words_cache()
    return {"msg": f"已删除 {result.rowcount} 个单词", "deleted": result.rowcount}


# ==================== 词典查询 /api/dictionary ====================

@app.get("/api/dictionary/en", response_model=list[DictOut])
async def dictionary_en(q: str, db: AsyncSession = Depends(get_database)):
    """英文前缀查词：先查内存缓存，不足 10 条再查表补齐"""
    q = q.strip()
    if not q:
        return []
    if not DICT_TABLE_READY:
        return []
    q_lower = q.lower()

    # 1. 优先内存缓存
    mem_results = sort_dict_rows(cache_search_en(q_lower))[:10]
    if len(mem_results) >= 10:
        return mem_results

    # 2. 缓存不足，查表补齐（排除缓存里已有的词）
    seen_words = {(row.word or "").lower() for row in mem_results}
    stmt = (
        select(Dict)
        .where(Dict.word.startswith(q_lower))
        .where(Dict.frq.isnot(None))
        .where(Dict.frq > 0)
        .order_by(Dict.frq.asc())
        .limit(10 - len(mem_results))
    )
    if seen_words:
        stmt = stmt.where(~func.lower(Dict.word).in_(seen_words))

    db_results = (await db.execute(stmt)).scalars().all()

    # 3. 合并后复用同一套排序规则
    return sort_dict_rows(mem_results + list(db_results))[:10]


@app.get("/api/dictionary/zh", response_model=list[DictOut])
async def dictionary_zh(q: str, db: AsyncSession = Depends(get_database)):
    """中文查词：先查内存缓存，不足 10 条再查表补齐"""
    q = q.strip()
    if not q:
        return []
    if not DICT_TABLE_READY:
        return []

    # 1. 优先内存缓存
    mem_results = sort_dict_rows(cache_search_zh(q))[:10]
    if len(mem_results) >= 10:
        return mem_results

    # 2. 缓存不足，查表补齐
    # MySQL 且查询词不少于 2 字时走 ngram 全文索引，避免 LIKE '%q%' 前缀通配全表扫描；
    # 单字查询和 SQLite（测试库）仍回退到 contains，保证行为一致。
    if dialect_name(db) == "mysql" and len(q) >= 2:
        hit_condition = text(
            "MATCH(dict.translation) AGAINST(:ft_query IN BOOLEAN MODE)"
        ).bindparams(ft_query=q)
    else:
        hit_condition = Dict.translation.contains(q)

    seen_words = {row.word for row in mem_results if row.word}
    stmt = (
        select(Dict)
        .where(hit_condition)
        .where(Dict.frq.isnot(None))
        .where(Dict.frq > 0)
        .order_by(Dict.frq.asc())
        .limit(10 - len(mem_results))
    )
    if seen_words:
        stmt = stmt.where(~Dict.word.in_(seen_words))

    db_results = (await db.execute(stmt)).scalars().all()

    # 3. 合并去重 + 公共排序
    merged, seen = [], set()
    for row in mem_results + list(db_results):
        key = (row.word or "").lower()
        if key and key not in seen:
            seen.add(key)
            merged.append(row)

    return sort_dict_rows(merged)[:10]


@app.get("/api/dictionary/exact", response_model=list[DictOut])
async def dictionary_exact(word: str, db: AsyncSession = Depends(get_database)):
    """精确查词：先查缓存，未命中再查表"""
    word = word.strip()
    if not word:
        return []
    if not DICT_TABLE_READY:
        return []

    cached = DICT_CACHE.get(word.lower())
    if cached is not None:
        return [cached]

    res = await db.execute(select(Dict).where(Dict.word == word).limit(1))
    return res.scalars().all()


@app.get("/api/dictionary/fuzzy", response_model=list[DictOut])
async def dictionary_fuzzy(q: str, db: AsyncSession = Depends(get_database)):
    """模糊纠错：只在前缀查词无结果时调用，soundex 候选 + difflib 相似度排序"""
    q = q.strip().lower()
    # 短输入直接返回空，避免无意义的相似度计算
    if not q or len(q) < 3:
        return []
    if not DICT_TABLE_READY:
        return []

    # 发音匹配候选：frq 数值越小越高频；0 / NULL 视为无效词频，先排除再按词频升序取候选
    # MySQL 走 ix_dict_soundex_frq 函数索引；SQLite 测试库没有该索引，用等价 soundex 比较
    if dialect_name(db) == "mysql":
        soundex_match = text(
            "CAST(LEFT(SOUNDEX(dict.word), 4) AS CHAR(4)) = "
            "CAST(LEFT(SOUNDEX(:sq), 4) AS CHAR(4))"
        ).bindparams(sq=q)
    else:
        soundex_match = func.soundex(Dict.word) == func.soundex(q)

    res = await db.execute(
        select(Dict)
        .where(soundex_match)
        .where(Dict.frq.isnot(None))
        .where(Dict.frq > 0)
        .order_by(Dict.frq.asc())
        .limit(200)
    )
    candidates = res.scalars().all()

    # 按字符串相似度排序，取前 10 个
    return sorted(
        candidates,
        key=lambda d: difflib.SequenceMatcher(None, q, (d.word or "").lower()).ratio(),
        reverse=True,
    )[:10]


@app.post("/api/dictionary/ai")
async def dictionary_ai(req: AILookUpRequest, db: AsyncSession = Depends(get_database)):
    """
    调用 DeepSeek 大模型智能查词。
    支持中文描述、残缺拼写、场景大意，返回最可能的英文单词。
    需要在 .env 里配置 DEEPSEEK_API_KEY。
    """
    if llm_client is None:
        raise HTTPException(status_code=501, detail="未配置 DEEPSEEK_API_KEY，请在 .env 中添加")

    system_prompt = f"""你是专业英语词汇助手，只负责匹配英文单词，不回答其他问题。

【任务】
用户会输入中文释义、残缺拼写、场景描述或单词大意，请返回最匹配的英文单词，按匹配度从高到低排序，最多返回 {req.count} 个。

【输出规则】
1.  严格返回纯 JSON，不要 markdown、不要代码块、不要解释说明、不要多余文字
2.  固定结构：{{"words": [{{"word": "单词", "reason": "简短匹配理由"}}]}}
3.  reason 控制在20字以内，简洁说明匹配原因
4.  完全无法匹配时，返回 {{"words": []}}

【示例】
输入：苹果 水果
输出：{{"words": [{{"word": "apple", "reason": "对应水果苹果的标准英文"}}]}}
"""

    try:
        raw_content = await call_llm(
            system_prompt=system_prompt,
            user_prompt=req.query,
            require_json=True,
        )
    except LLMServiceError as e:
        raise HTTPException(status_code=502, detail=e.message)

    # 多级容错解析：标准 JSON → 直接数组 → 正则兜底
    word_list = []
    try:
        data = json.loads(raw_content)
        if isinstance(data, dict):
            word_list = data.get("words", [])
        elif isinstance(data, list):
            word_list = data
    except json.JSONDecodeError:
        pass

    # words 字段可能是字符串等其他类型，非列表直接按空处理，避免切片报错
    if not isinstance(word_list, list):
        word_list = []

    if not word_list:
        matched = re.findall(r'"?word"?\s*[:=]\s*"([a-zA-Z][a-zA-Z-]*)"', raw_content)
        word_list = [{"word": w, "reason": "格式异常，智能提取"} for w in matched]

    word_list = word_list[:req.count]
    if not word_list:
        raise HTTPException(status_code=502, detail="AI 未返回有效单词")

    # LLM 可能返回纯字符串数组等非预期结构，元素类型不符时跳过，避免 AttributeError 触发 500
    words = [
        str(item.get("word", "")).strip()
        for item in word_list
        if isinstance(item, dict) and item.get("word")
    ]

    # 补全释义：缓存优先，未命中一次性批量查表
    dict_map = {}
    misses = []
    for w in words:
        row = DICT_CACHE.get(w.lower())
        if row is not None:
            dict_map[w.lower()] = row
        else:
            misses.append(w)

    if misses:
        stmt = select(Dict).where(func.lower(Dict.word).in_([w.lower() for w in misses]))
        for row in (await db.execute(stmt)).scalars().all():
            dict_map.setdefault((row.word or "").lower(), row)

    enriched = []
    for item in word_list:
        if not isinstance(item, dict):
            continue
        w = str(item.get("word", "")).strip()
        if not w:
            continue
        row = dict_map.get(w.lower())
        enriched.append({
            "word": w,
            "reason": item.get("reason", ""),
            "phonetic": row.phonetic if row else None,
            "translation": row.translation if row else None,
            "definition": row.definition if row else None,
            "in_dict": row is not None,
        })

    return enriched


# ==================== 工具 /api/tools ====================

@app.post("/api/tools/clean-text")
async def clean_text(payload: Input):
    """文本清洗：提取去重后的英文单词（不做词库校验）"""
    raw = re.findall(r"[A-Za-z]+(?:['-][A-Za-z]+)*", payload.text)

    seen = set()
    words = []
    for w in raw:
        word = w.lower()
        if word not in seen:
            seen.add(word)
            words.append(word)

    return {"total": len(words), "words": words}
