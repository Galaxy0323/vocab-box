import os
import sqlite3
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

chunksize = 20000
offset = 0

load_dotenv()
# .env 里是异步驱动 aiomysql 的地址，pandas 的 to_sql 走同步连接，这里换成 PyMySQL
DATABASE_URL = os.getenv("DATABASE_URL", "").replace("+aiomysql", "+pymysql")
if not DATABASE_URL:
    raise SystemExit("未读取到 DATABASE_URL，请检查项目根目录下的 .env")

STARDICT_DB = "data/stardict.db"
if not os.path.isfile(STARDICT_DB):
    raise SystemExit(
        "未找到词库文件 data/stardict.db。data/ 目录已被 .gitignore 忽略，"
        "请自行准备含 stardict 表的词库并放到项目根目录的 data/ 下，"
        "然后在项目根目录运行本脚本。"
    )

src = sqlite3.connect(STARDICT_DB)
dst = create_engine(DATABASE_URL)

# 防止重复执行把 340 万行再追加一遍；已有数据时只补索引
with dst.connect() as conn:
    try:
        existing = conn.execute(text("SELECT COUNT(*) FROM dict")).scalar() or 0
    except Exception:
        existing = 0

if existing:
    print(f"dict 表已有 {existing} 条数据，跳过导入；如需重导请先执行 TRUNCATE TABLE dict")
else:
    while True:
        df = pd.read_sql(f"SELECT * FROM stardict LIMIT {chunksize} OFFSET {offset}",src)
        if df.empty:
            break
        df.to_sql("dict",dst,if_exists = "append",index = False,chunksize = 5000)
        offset += len(df)
        print(f"已写入{offset}条")
    print("写入完成")

src.close()

# 词库索引：缺失时查词会退化为全表扫描（fuzzy 十几秒、中文 LIKE 数秒）
# 已存在的索引会在 1061 duplicate key name 时跳过，可重复执行本脚本
INDEX_DDL = [
    ("ix_dict_frq", "CREATE INDEX ix_dict_frq ON dict (frq)"),
    ("ix_dict_word", "CREATE INDEX ix_dict_word ON dict (word(50))"),
    (
        "ix_dict_soundex_frq",
        "CREATE INDEX ix_dict_soundex_frq ON dict "
        "((CAST(LEFT(SOUNDEX(word), 4) AS CHAR(4))), frq)",
    ),
    (
        "ft_dict_translation",
        "ALTER TABLE dict ADD FULLTEXT INDEX ft_dict_translation (translation) "
        "WITH PARSER ngram",
    ),
]
for name, ddl in INDEX_DDL:
    try:
        with dst.begin() as conn:
            conn.execute(text(ddl))
        print(f"[index] 已创建 {name}")
    except Exception as exc:  # 1061 = 索引已存在；其他错误仅告警，不阻断导入
        if "1061" in str(exc):
            print(f"[index] {name} 已存在，跳过")
        else:
            print(f"[index] {name} 创建失败（词典查询可能变慢）：{exc}")

print("全部完成")