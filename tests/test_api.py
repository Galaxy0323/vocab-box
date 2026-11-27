"""接口层测试：FastAPI + httpx AsyncClient

测试策略：
- 用 aiosqlite 内存库替代 MySQL，通过 dependency_overrides 覆盖 get_database
- ASGITransport 不触发 lifespan，因此不会执行 warm_up_cache 访问真实数据库
- 每个用例独立全新数据库 + 清空全局缓存，互不污染
"""
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession, create_async_engine

import main
from main import app, get_database, Base, DictBase, Dict


def _soundex(s):
    """Python 实现的 soundex，注册给 SQLite（其无内置 soundex 函数），
    使 fuzzy 正常路径在测试库中可执行。规则与 MySQL SOUNDEX 对齐。"""
    if not s:
        return ""
    s = s.upper()
    codes = {
        "B": "1", "F": "1", "P": "1", "V": "1",
        "C": "2", "G": "2", "J": "2", "K": "2", "Q": "2", "S": "2", "X": "2", "Z": "2",
        "D": "3", "T": "3", "L": "4", "M": "5", "N": "5", "R": "6",
    }
    first, prev = s[0], codes.get(s[0], "")
    digits = []
    for ch in s[1:]:
        d = codes.get(ch, "")
        if d and d != prev:
            digits.append(d)
        if ch not in "HW":  # H/W 不阻断相邻同码合并
            prev = d
    return (first + "".join(digits) + "000")[:4]


@pytest.fixture
async def client(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def _register_soundex(dbapi_conn, _):
        dbapi_conn.create_function("soundex", 1, _soundex)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(DictBase.metadata.create_all)
    Session = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_database():
        async with Session() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_database] = override_get_database
    main.DICT_CACHE.clear()
    main.DICT_TABLE_READY = True
    main._words_cache = None
    main._words_cache_version = 0
    # 显式隔离 LLM 全局状态，不依赖"没人初始化过"的隐式假设；monkeypatch 自动还原
    monkeypatch.setattr(main, "llm_client", None)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            c.session_factory = Session  # 供用例直接造数
            yield c
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


async def seed_dict(client, word="apple", frq=100.0):
    """直接往 dict 测试表插一条数据"""
    async with client.session_factory() as s:
        s.add(Dict(word=word, phonetic="ˈæpl",
                   translation="n. 苹果", definition="a fruit", frq=frq))
        await s.commit()


# ==================== 单词本 ====================

async def test_create_word(client):
    r = await client.post("/api/words", json={"word": "apple"})
    assert r.status_code == 201
    assert r.json()["word"] == "apple"
    assert r.json()["id"] > 0


async def test_create_word_empty_rejected(client):
    r = await client.post("/api/words", json={"word": "   "})
    assert r.status_code == 422


async def test_create_word_duplicate_conflict(client):
    await client.post("/api/words", json={"word": "apple"})
    r = await client.post("/api/words", json={"word": "apple"})
    assert r.status_code == 409


async def test_list_words_reflects_writes(client):
    """写操作后列表缓存必须失效，读到最新数据"""
    assert (await client.get("/api/words")).json() == []

    await client.post("/api/words", json={"word": "apple"})
    words = (await client.get("/api/words")).json()
    assert [w["word"] for w in words] == ["apple"]


async def test_check_word_saved(client):
    r = (await client.get("/api/words/check", params={"word": "apple"})).json()
    assert r["saved"] is False and r["id"] is None

    created = (await client.post("/api/words", json={"word": "apple"})).json()
    r = (await client.get("/api/words/check", params={"word": "apple"})).json()
    assert r["saved"] is True and r["id"] == created["id"]


async def test_check_word_saved_case_insensitive(client):
    """缓存分支也要与 MySQL 大小写不敏感规则一致：存 Apple 查 apple 应命中"""
    created = (await client.post("/api/words", json={"word": "Apple"})).json()
    await client.get("/api/words")  # 填充列表缓存，确保走缓存分支
    for q in ("apple", "APPLE"):
        r = (await client.get("/api/words/check", params={"word": q})).json()
        assert r["saved"] is True and r["id"] == created["id"]


async def test_create_word_rejects_too_long_word(client):
    """超过 VARCHAR(64) 的单词应在 Pydantic 层返回 422，而不是等到 MySQL 抛 1406"""
    r = await client.post("/api/words", json={"word": "a" * 65})
    assert r.status_code == 422


async def test_delete_word(client):
    created = (await client.post("/api/words", json={"word": "apple"})).json()

    r = await client.delete(f"/api/words/{created['id']}")
    assert r.status_code == 200 and r.json()["deleted"] == 1

    r = await client.delete(f"/api/words/{created['id']}")
    assert r.status_code == 404


async def test_batch_delete_words(client):
    ids = [
        (await client.post("/api/words", json={"word": w})).json()["id"]
        for w in ("a", "b", "c")
    ]
    r = await client.request("DELETE", "/api/words", json={"ids": ids[:2]})
    assert r.json()["deleted"] == 2

    remaining = (await client.get("/api/words")).json()
    assert [w["word"] for w in remaining] == ["c"]


# ==================== 词典查询 ====================

async def test_dictionary_exact_hit(client):
    await seed_dict(client)
    r = await client.get("/api/dictionary/exact", params={"word": "apple"})
    data = r.json()
    assert len(data) == 1
    assert data[0]["word"] == "apple"


async def test_dictionary_exact_miss_returns_empty(client):
    r = await client.get("/api/dictionary/exact", params={"word": "nosuchword"})
    assert r.json() == []


async def test_dictionary_fuzzy_short_query_returns_empty(client):
    """短输入直接返回空，不触发 soundex 计算"""
    r = await client.get("/api/dictionary/fuzzy", params={"q": "ab"})
    assert r.json() == []


async def test_dictionary_fuzzy_corrects_misspelling(client):
    """fuzzy 正常路径：soundex 候选 + difflib 排序，'apol' 应纠错出 'apple'"""
    await seed_dict(client, word="apple")
    r = await client.get("/api/dictionary/fuzzy", params={"q": "apol"})
    assert r.status_code == 200
    assert "apple" in [d["word"] for d in r.json()]


async def test_dictionary_fuzzy_ignores_zero_and_null_frequency(client):
    """frq=0 / NULL 视为无效词频，不能当作高频候选参与纠错"""
    await seed_dict(client, word="apple", frq=10.0)
    await seed_dict(client, word="aple", frq=0.0)
    await seed_dict(client, word="appel", frq=None)
    words = [
        d["word"]
        for d in (await client.get("/api/dictionary/fuzzy", params={"q": "apol"})).json()
    ]
    assert "apple" in words
    assert "aple" not in words and "appel" not in words


async def test_warm_up_tolerates_missing_dict_table(monkeypatch):
    """dict 表缺失（新克隆未导入词库）时启动不崩，仅降级词典接口"""
    from sqlalchemy.exc import OperationalError

    class BrokenSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def execute(self, *args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("no such table: dict"))

    monkeypatch.setattr(main, "AsyncSessionLocal", lambda: BrokenSession())
    main.DICT_CACHE.update({"stale": object()})
    main.DICT_TABLE_READY = True
    try:
        await main.warm_up_cache()
        assert main.DICT_TABLE_READY is False
        assert main.DICT_CACHE == {}
    finally:
        main.DICT_TABLE_READY = True
        main.DICT_CACHE.clear()


async def test_dictionary_en_prefix(client):
    """英文前缀查词：缓存为空时回表，命中 frq>0 的词"""
    await seed_dict(client, word="apple")
    r = await client.get("/api/dictionary/en", params={"q": "app"})
    assert r.status_code == 200
    assert "apple" in [d["word"] for d in r.json()]


async def test_dictionary_zh_contains(client):
    """中文查词：translation 包含匹配"""
    await seed_dict(client, word="apple")  # translation="n. 苹果"
    r = await client.get("/api/dictionary/zh", params={"q": "苹果"})
    assert r.status_code == 200
    assert "apple" in [d["word"] for d in r.json()]


async def test_ai_count_out_of_range_rejected(client):
    """count 有 Field 范围约束，越界由参数校验层直接 422"""
    r = await client.post("/api/dictionary/ai", json={"query": "苹果", "count": 0})
    assert r.status_code == 422


async def test_dictionary_ai_unavailable_without_key(client):
    """测试环境不跑 lifespan，llm_client 为 None，应明确返回 501"""
    r = await client.post("/api/dictionary/ai", json={"query": "苹果", "count": 3})
    assert r.status_code == 501


# ==================== 工具 ====================

async def test_clean_text_extracts_unique_words(client):
    r = await client.post("/api/tools/clean-text",
                          json={"text": "Apple, banana! APPLE it's well-known 123"})
    data = r.json()
    assert data["words"] == ["apple", "banana", "it's", "well-known"]
    assert data["total"] == 4


# ==================== 缓存顺序契约 ====================

async def test_create_commit_precedes_invalidation(client, monkeypatch):
    """写操作必须先提交再失效；teardown 的二次 commit 属于预期的幂等行为"""
    events = []
    orig_commit = AsyncSession.commit
    orig_invalidate = main.invalidate_words_cache

    async def spy_commit(self, *args, **kwargs):
        events.append("commit")
        return await orig_commit(self, *args, **kwargs)

    def spy_invalidate():
        events.append("invalidate")
        return orig_invalidate()

    monkeypatch.setattr(AsyncSession, "commit", spy_commit)
    monkeypatch.setattr(main, "invalidate_words_cache", spy_invalidate)

    r = await client.post("/api/words", json={"word": "apple"})
    assert r.status_code == 201
    assert events[:2] == ["commit", "invalidate"]
    assert events.count("commit") == 2
    assert main._words_cache is None


async def test_list_words_skips_backfill_when_version_changed(client, monkeypatch):
    """查库拿到旧快照后若发生写操作，旧值不得回填进缓存"""
    await client.post("/api/words", json={"word": "apple"})
    assert main._words_cache is None

    fired = False
    orig_execute = AsyncSession.execute

    async def spy_execute(self, stmt, *args, **kwargs):
        nonlocal fired
        res = await orig_execute(self, stmt, *args, **kwargs)
        if not fired:
            fired = True
            main.invalidate_words_cache()
        return res

    monkeypatch.setattr(AsyncSession, "execute", spy_execute)

    r = await client.get("/api/words")
    assert r.status_code == 200
    assert [w["word"] for w in r.json()] == ["apple"]
    assert main._words_cache is None


async def test_words_cache_reflects_each_write(client):
    """三类写操作后列表都立即反映最新数据，用集合避开秒级时间戳排序"""
    assert (await client.get("/api/words")).json() == []

    a = (await client.post("/api/words", json={"word": "a"})).json()
    assert {w["word"] for w in (await client.get("/api/words")).json()} == {"a"}

    b = (await client.post("/api/words", json={"word": "b"})).json()
    assert {w["word"] for w in (await client.get("/api/words")).json()} == {"a", "b"}

    await client.delete(f"/api/words/{b['id']}")
    assert {w["word"] for w in (await client.get("/api/words")).json()} == {"a"}

    await client.request("DELETE", "/api/words", json={"ids": [a["id"]]})
    assert (await client.get("/api/words")).json() == []


async def test_invalidate_bumps_version_per_write(client):
    """每次成功写递增版本，409 冲突路径不递增"""
    v0 = main._words_cache_version
    await client.post("/api/words", json={"word": "apple"})
    assert main._words_cache_version == v0 + 1

    created = (await client.get("/api/words")).json()[0]
    await client.delete(f"/api/words/{created['id']}")
    assert main._words_cache_version == v0 + 2

    await client.post("/api/words", json={"word": "apple"})
    v1 = main._words_cache_version
    r = await client.post("/api/words", json={"word": "apple"})
    assert r.status_code == 409
    assert main._words_cache_version == v1
