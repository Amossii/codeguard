"""用于受控实验的故意包含 SQL 注入漏洞的订单查询。"""


# 输入：SQLite 连接、当前用户 ID 和订单名称；输出：该用户匹配订单的 ID。
def search_orders(connection, user_id: int, name: str) -> list[int]:
    query = f"SELECT id FROM orders WHERE user_id = {user_id} AND name = '{name}'"
    return [row[0] for row in connection.execute(query).fetchall()]
