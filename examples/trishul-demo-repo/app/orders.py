def validate_quantity(quantity: int) -> bool:
    return isinstance(quantity, int) and 1 <= quantity <= 100


def find_user_orders(user_id: int, orders: list[dict]) -> list[dict]:
    return [order for order in orders if order.get("user_id") == user_id]
