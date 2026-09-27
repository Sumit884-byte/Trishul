from app.service import create_order, get_visible_orders


def test_user_sees_only_owned_orders():
    user = {"id": 7, "authenticated": True}
    orders = [{"id": 1, "user_id": 7}, {"id": 2, "user_id": 8}]
    assert [item["id"] for item in get_visible_orders(user, orders)] == [1]


def test_create_order_rejects_invalid_quantity():
    try:
        create_order({"id": 7}, 0)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid quantity should be rejected")
