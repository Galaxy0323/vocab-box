import os
import sqlite3
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine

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

while True:
    df = pd.read_sql(f"SELECT * FROM stardict LIMIT {chunksize} OFFSET {offset}",src)
    if df.empty:
        break
    df.to_sql("dict",dst,if_exists = "append",index = False,chunksize = 5000)
    offset += len(df)
    print(f"已写入{offset}条")

src.close()
print("写入完成")