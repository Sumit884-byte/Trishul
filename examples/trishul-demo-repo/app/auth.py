def can_view_order(user: dict, order: dict) -> bool:
    return bool(user.get("authenticated") and user.get("id") == order.get("user_id"))
