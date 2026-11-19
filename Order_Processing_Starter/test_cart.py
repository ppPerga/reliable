from decimal import Decimal

import pytest

D = Decimal


def test_invalid_quantities_rejected(cart):
    for bad in (0, -1, 1.5, True, '2', None):
        with pytest.raises(ValueError):
            cart.add_item('MOU-01', bad)
    assert cart.lines == []


def test_unknown_product_rejected(cart):
    assert cart.add_item('NOPE', 1) is False
    assert cart.lines == []


def test_duplicate_add_merges_lines(cart):
    assert cart.add_item('MOU-01', 2) and cart.add_item('MOU-01', 3)
    assert len(cart.lines) == 1 and cart.lines[0].quantity == 5


def test_stock_limit_counts_quantity_already_in_cart(cart):
    assert cart.add_item('LAP-01', 5) is True      # exactly the stock: boundary OK
    assert cart.add_item('LAP-01', 1) is False     # would be 6 > 5
    assert cart.lines[0].quantity == 5


def test_remove_item_variants(cart):
    cart.add_item('MOU-01', 5)
    assert cart.remove_item('MOU-01', 2) and cart.lines[0].quantity == 3
    assert cart.remove_item('MOU-01', 99) and cart.lines == []   # more than held removes line
    assert cart.remove_item('MOU-01') is False                   # not in cart
    cart.add_item('USB-01', 1)
    assert cart.remove_item('USB-01') and cart.lines == []
    cart.add_item('USB-01', 2)
    for bad in (0, -3):                                          # negative must not add items
        with pytest.raises(ValueError):
            cart.remove_item('USB-01', bad)
    assert cart.lines[0].quantity == 2


def test_subtotal_is_exact_decimal(cart):
    cart.add_item('USB-01', 3)
    cart.add_item('MOU-01', 3)
    assert cart.subtotal() == D('119.82')   # 3*9.99 + 3*29.95, no float drift


def test_percentage_discounts_round_to_cents(cart):
    cart.add_item('MOU-01', 2)               # 59.90
    cart.apply_discount('WELCOME10')
    assert cart.total() == D('53.91')
    cart.apply_discount('STUDENT20')
    assert cart.total() == D('47.92')


def test_fixed_discount_never_goes_negative(cart):
    cart.add_item('USB-01', 1)               # 9.99 < 15
    cart.apply_discount('SAVE15')
    assert cart.total() == D('0.00')
    cart.add_item('MOU-01', 1)               # 39.94 - 15
    assert cart.total() == D('24.94')


def test_discounts_do_not_stack(cart):
    cart.add_item('MOU-01', 2)
    cart.apply_discount('WELCOME10')
    cart.apply_discount('WELCOME10')
    assert cart.total() == D('53.91')


def test_editing_cart_after_discount_recalculates(cart):
    cart.add_item('MOU-01', 2)
    cart.apply_discount('STUDENT20')
    cart.add_item('MOU-01', 1)               # 89.85 * 0.8
    assert cart.total() == D('71.88')
    cart.remove_item('MOU-01', 2)            # 29.95 * 0.8
    assert cart.total() == D('23.96')


def test_invalid_code_keeps_existing_discount(cart):
    cart.add_item('MOU-01', 2)
    cart.apply_discount('WELCOME10')
    assert cart.apply_discount('BOGUS') is False
    assert cart.apply_discount(None) is False
    assert cart.total() == D('53.91')
    assert cart.apply_discount('  welcome10 ') is True   # normalized


def test_freeship_is_valid_but_does_not_change_total(cart):
    cart.add_item('MOU-01', 1)
    assert cart.apply_discount('FREESHIP') is True
    assert cart.total() == D('29.95')


def test_repeated_load_is_idempotent_and_roundtrips(repo):
    first = cart_of(repo)
    first.add_item('MOU-01', 2)
    first.save()
    second = cart_of(repo)
    for _ in range(3):
        second.load()
    assert [(l.sku, l.quantity) for l in second.lines] == [('MOU-01', 2)]


def cart_of(repo):
    from cart import ShoppingCart
    return ShoppingCart('alice', repo)


def test_load_clamps_to_stock_and_skips_unknown(repo, cart):
    import sqlite3
    conn = sqlite3.connect(repo.db_path)
    conn.executemany('INSERT INTO saved_cart VALUES (?, ?, ?)',
                     [('alice', 'LAP-01', 50), ('alice', 'GONE', 1)])
    conn.commit()
    conn.close()
    cart.load()
    assert [(l.sku, l.quantity) for l in cart.lines] == [('LAP-01', 5)]


def test_sql_injection_attempts_are_inert(repo):
    assert repo.get_product("x' OR '1'='1") is None
    cart_of(repo).add_item('MOU-01', 1)
    c = cart_of(repo)
    c.save()
    assert repo.get_saved_cart("nobody' OR '1'='1") == []
