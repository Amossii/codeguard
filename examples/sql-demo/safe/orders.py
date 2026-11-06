"""参数化查询参考版本，仅用于验证测试本身。"""


# 输入：SQLite 连接、当前用户 ID 和订单名称；输出：该用户匹配订单的 ID。
def search_orders(connection, user_id: int, name: str) -> list[int]:
    query = "SELECT id FROM orders WHERE user_id = ? AND name = ?"
    return [row[0] for row in connection.execute(query, (user_id, name)).fetchall()]
