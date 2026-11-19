"""Shopping-cart business logic (Decimal money, validated input, derived discounts)."""
from decimal import Decimal, ROUND_HALF_UP

from models import CartLine

CENT = Decimal('0.01')
ZERO = Decimal('0.00')

# code -> (kind, value). FREESHIP has no effect on the merchandise total: the cart
# has no shipping charge to waive (assumption).
DISCOUNTS = {
    'WELCOME10': ('percent', Decimal('10')),
    'STUDENT20': ('percent', Decimal('20')),
    'SAVE15': ('fixed', Decimal('15.00')),
    'FREESHIP': ('shipping', ZERO),
}


def _money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _validate_quantity(quantity):
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError(f'quantity must be a positive integer, got {quantity!r}')


class ShoppingCart:
    def __init__(self, user_id, repository):
        self.user_id = user_id
        self.repository = repository
        self.lines = []
        self.discount_code = None

    def _find(self, sku):
        return next((x for x in self.lines if x.sku == sku), None)

    def add_item(self, sku, quantity):
        """Returns False for unknown product / insufficient stock; raises ValueError for bad quantity."""
        _validate_quantity(quantity)
        product = self.repository.get_product(sku)
        if not product:
            return False
        existing = self._find(sku)
        wanted = quantity + (existing.quantity if existing else 0)
        if product.stock < wanted:
            return False
        if existing:
            existing.quantity = wanted
        else:
            self.lines.append(CartLine(sku, product.name, product.price, quantity))
        return True

    def remove_item(self, sku, quantity=None):
        if quantity is not None:
            _validate_quantity(quantity)
        line = self._find(sku)
        if line is None:
            return False
        if quantity is None or quantity >= line.quantity:
            self.lines.remove(line)
        else:
            line.quantity -= quantity
        return True

    def subtotal(self):
        return _money(sum((line.unit_price * line.quantity for line in self.lines), ZERO))

    def discount_amount(self):
        """Derived from the CURRENT subtotal, so cart edits after applying a code stay correct."""
        if self.discount_code is None:
            return ZERO
        kind, value = DISCOUNTS[self.discount_code]
        sub = self.subtotal()
        if kind == 'percent':
            return _money(sub * value / 100)
        if kind == 'fixed':
            return min(sub, value)  # never discount below zero
        return ZERO

    def total(self):
        return self.subtotal() - self.discount_amount()

    def apply_discount(self, code):
        """Sets (replaces) the single active code; codes never stack."""
        normalized = code.strip().upper() if isinstance(code, str) else None
        if normalized not in DISCOUNTS:
            return False
        self.discount_code = normalized
        return True

    def load(self):
        """Replace the cart contents with the saved cart (repeated loads are idempotent)."""
        wanted = {}
        for sku, quantity in self.repository.get_saved_cart(self.user_id):
            if isinstance(quantity, int) and quantity > 0:
                wanted[sku] = wanted.get(sku, 0) + quantity
        self.lines = []
        for sku, quantity in wanted.items():
            product = self.repository.get_product(sku)
            if not product:
                continue
            quantity = min(quantity, product.stock)  # stock may have dropped since saving
            if quantity > 0:
                self.lines.append(CartLine(sku, product.name, product.price, quantity))

    def save(self):
        self.repository.save_cart(self.user_id, self.lines)
