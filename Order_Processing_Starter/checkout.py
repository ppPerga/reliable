"""Checkout coordinator: idempotent, stock-safe, no sensitive logging."""
import logging
from decimal import Decimal

from models import OrderResult

log = logging.getLogger(__name__)
ZERO = Decimal('0.00')


class CheckoutService:
    def __init__(self, repository, payment_gateway):
        self.repository = repository
        self.payment_gateway = payment_gateway

    def checkout(self, cart, payment_token, request_id):
        if not request_id or not cart.user_id or not payment_token:
            return OrderResult(None, 'invalid_request', ZERO)

        # Idempotency: a repeated request_id returns the stored result, never charges again.
        existing = self.repository.get_order_by_request_id(request_id)
        if existing is not None:
            return self._replay(existing, cart.user_id)
        if not cart.lines:
            return OrderResult(None, 'empty', ZERO)

        amount = cart.total()
        # Claim the request_id first (UNIQUE index) so concurrent duplicates cannot both proceed.
        order_id = self.repository.create_order(cart.user_id, amount, 'pending', request_id)
        if order_id is None:
            return self._replay(self.repository.get_order_by_request_id(request_id), cart.user_id)

        items = [(line.sku, line.quantity) for line in cart.lines]
        if not self.repository.reserve_stock(items):  # all-or-nothing
            self.repository.update_order_status(order_id, 'out_of_stock')
            return OrderResult(order_id, 'out_of_stock', amount)

        try:
            response = self.payment_gateway.charge(amount, payment_token)
            status = 'paid' if bool(response['approved']) else 'declined'
        except Exception:
            log.error('Payment error for order %s', order_id, exc_info=True)
            status = 'payment_error'

        if status != 'paid':
            self.repository.release_stock(items)  # give reserved stock back
        self.repository.update_order_status(order_id, status)

        if status == 'paid':  # keep the cart on failure so the user can retry
            cart.lines.clear()
            cart.discount_code = None
            cart.save()
        return OrderResult(order_id, status, amount)

    @staticmethod
    def _replay(order, user_id):
        order_id, owner, amount, status = order
        if owner != user_id:  # don't leak another user's order
            return OrderResult(None, 'invalid_request', ZERO)
        return OrderResult(order_id, status, amount)
