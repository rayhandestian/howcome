from cart import Cart


def test_one_tea():
    cart = Cart()
    cart.add("tea")
    assert cart.total() == 3.20


def test_two_mugs():
    cart = Cart()
    cart.add("mug", 2)
    assert cart.total() == 17.00
