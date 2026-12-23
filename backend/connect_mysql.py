import os
import mysql.connector
from mysql.connector import Error
import pandas as pd


MYSQL_CONFIG = {
    "host": os.environ.get("MYSQL_HOST", "localhost"),
    "user": os.environ.get("MYSQL_USER", "ten_user"),
    "password": os.environ.get("MYSQL_PASSWORD", "mat_khau_cua_ban"),
    "database": os.environ.get("MYSQL_DATABASE", "ten_db"),
}
DEFAULT_TABLE = os.environ.get("MYSQL_TABLE", "x_project")


def get_mysql_connection(config=None):
    """Tạo kết nối MySQL từ biến môi trường hoặc MYSQL_CONFIG."""
    cfg = {**MYSQL_CONFIG, **(config or {})}
    return mysql.connector.connect(**cfg)


def fetch_raw_progress_df(table=DEFAULT_TABLE, limit=None, config=None):
    """Lấy dữ liệu thô (sid, d1, d2, d3, progress) sắp xếp tăng dần theo sid."""
    conn = None
    cursor = None
    try:
        conn = get_mysql_connection(config=config)
        cursor = conn.cursor(dictionary=True)
        sql = f"SELECT sid, d1, d2, d3, progress FROM `{table}` ORDER BY sid ASC"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        cursor.execute(sql)
        rows = cursor.fetchall()
        if not rows:
            return pd.DataFrame(columns=["sid", "d1", "d2", "d3", "progress"])
        df = pd.DataFrame(rows)
        df["sid"] = pd.to_numeric(df["sid"])
        return df.sort_values("sid").reset_index(drop=True)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None and conn.is_connected():
            conn.close()


if __name__ == "__main__":
    conn = None
    cursor = None
    try:
        conn = get_mysql_connection()
        if conn.is_connected():
            print("Kết nối MySQL thành công!")
            cursor = conn.cursor(dictionary=True)
            cursor.execute(f"SELECT * FROM `{DEFAULT_TABLE}` LIMIT 5;")
            row = cursor.fetchone()
            print("Dữ liệu từ x_project:", row)
    except Error as e:
        print("Lỗi kết nối:", e)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None and conn.is_connected():
            conn.close()
            print("Đã đóng kết nối.")

