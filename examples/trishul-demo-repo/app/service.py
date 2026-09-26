from .auth import can_view_order
from .orders import find_user_orders, validate_quantity


def get_visible_orders(user: dict, orders: list[dict]) -> list[dict]:
    return [order for order in find_user_orders(user["id"], orders) if can_view_order(user, order)]


def create_order(user: dict, quantity: int) -> dict:
    if not validate_quantity(quantity):
        raise ValueError("quantity must be between 1 and 100")
    return {"user_id": user["id"], "quantity": quantity}
