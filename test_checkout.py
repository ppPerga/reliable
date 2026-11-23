import sqlite3
from decimal import Decimal

from cart import ShoppingCart
from payments import FakePaymentGateway


def stock(repo, sku):
    return repo.get_product(sku).stock


class ExplodingGateway:
    def __init__(self):
        self.calls = 0

    def charge(self, amount, token):
        self.calls += 1
        raise RuntimeError('network down')


def test_empty_cart_does_not_charge_or_create_order(service, cart, gateway, repo):
    result = service.checkout(cart, 'tok', 'req-1')
    assert result.status == 'empty' and result.order_id is None
    assert gateway.calls == [] and repo.list_orders('alice') == []


def test_successful_checkout(service, cart, gateway, repo):
    cart.add_item('MOU-01', 2)
    cart.apply_discount('WELCOME10')
    cart.save()
    result = service.checkout(cart, 'tok', 'req-1')
    assert result.status == 'paid' and result.total == Decimal('53.91')
    assert gateway.calls == [(Decimal('53.91'), 'tok')]   # discounted amount charged
    assert stock(repo, 'MOU-01') == 18
    assert cart.lines == [] and cart.discount_code is None
    assert repo.get_saved_cart('alice') == []
    assert repo.list_orders('alice')[0][2:] == (Decimal('53.91'), 'paid')


def test_declined_payment_restores_stock_and_keeps_cart(repo, cart):
    from checkout import CheckoutService
    cart.add_item('LAP-01', 2)
    gw = FakePaymentGateway(should_approve=False)
    result = CheckoutService(repo, gw).checkout(cart, 'tok', 'req-1')
    assert result.status == 'declined'
    assert stock(repo, 'LAP-01') == 5                    # not lost
    assert [(l.sku, l.quantity) for l in cart.lines] == [('LAP-01', 2)]


def test_unexpected_payment_error_restores_stock(repo, cart):
    from checkout import CheckoutService
    gw = ExplodingGateway()
    cart.add_item('USB-01', 4)
    result = CheckoutService(repo, gw).checkout(cart, 'tok', 'req-1')
    assert result.status == 'payment_error'
    assert stock(repo, 'USB-01') == 50 and len(cart.lines) == 1


def test_repeated_request_id_charges_and_decrements_once(service, cart, gateway, repo):
    cart.add_item('MOU-01', 2)
    first = service.checkout(cart, 'tok', 'req-1')
    again = service.checkout(cart, 'tok', 'req-1')   # cart now empty, same request id
    assert again.order_id == first.order_id and again.status == 'paid'
    assert len(gateway.calls) == 1
    assert stock(repo, 'MOU-01') == 18
    assert len(repo.list_orders('alice')) == 1


def test_stock_drop_before_checkout_is_all_or_nothing(service, cart, gateway, repo):
    cart.add_item('MOU-01', 2)
    cart.add_item('LAP-01', 5)
    conn = sqlite3.connect(repo.db_path)       # someone else buys laptops meanwhile
    conn.execute("UPDATE products SET stock = 3 WHERE sku = 'LAP-01'")
    conn.commit()
    conn.close()
    result = service.checkout(cart, 'tok', 'req-1')
    assert result.status == 'out_of_stock'
    assert gateway.calls == []
    assert stock(repo, 'MOU-01') == 20 and stock(repo, 'LAP-01') == 3   # nothing half-taken
    assert len(cart.lines) == 2


def test_missing_request_id_or_token_rejected(service, cart, gateway):
    cart.add_item('MOU-01', 1)
    assert service.checkout(cart, 'tok', None).status == 'invalid_request'
    assert service.checkout(cart, 'tok', '').status == 'invalid_request'
    assert service.checkout(cart, '', 'req-1').status == 'invalid_request'
    assert gateway.calls == []


def test_request_id_of_another_user_is_not_leaked(service, repo, cart):
    cart.add_item('MOU-01', 1)
    service.checkout(cart, 'tok', 'req-1')
    mallory = ShoppingCart('mallory', repo)
    mallory.add_item('USB-01', 1)
    result = service.checkout(mallory, 'tok', 'req-1')
    assert result.status == 'invalid_request' and result.order_id is None


def test_list_orders_only_returns_own_orders(service, repo, cart):
    cart.add_item('MOU-01', 1)
    service.checkout(cart, 'tok', 'req-a')
    bob = ShoppingCart('bob', repo)
    bob.add_item('USB-01', 1)
    service.checkout(bob, 'tok', 'req-b')
    assert [o[1] for o in repo.list_orders('alice')] == ['alice']
    assert [o[1] for o in repo.list_orders('bob')] == ['bob']


def test_payment_token_is_never_printed(service, cart, capsys):
    cart.add_item('MOU-01', 1)
    service.checkout(cart, 'SECRET-TOKEN-123', 'req-1')
    out = capsys.readouterr()
    assert 'SECRET-TOKEN-123' not in out.out + out.err


def test_cannot_oversell_stock_across_two_carts(service, repo, cart):
    other = ShoppingCart('bob', repo)
    cart.add_item('LAP-01', 4)
    other.add_item('LAP-01', 4)               # both pass the add-time check
    assert service.checkout(cart, 'tok', 'req-1').status == 'paid'
    assert service.checkout(other, 'tok', 'req-2').status == 'out_of_stock'
    assert stock(repo, 'LAP-01') == 1
