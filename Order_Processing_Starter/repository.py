"""SQLite persistence: parameterized queries, closed connections, atomic stock updates."""
import sqlite3
from contextlib import contextmanager
from decimal import Decimal

from models import Product

CENT = Decimal('0.01')


class _OutOfStock(Exception):
    pass


def _to_money(value):
    return Decimal(str(value)).quantize(CENT)


class StoreRepository:
    def __init__(self, db_path='shop.db'):
        self.db_path = db_path

    def connect(self):
        return sqlite3.connect(self.db_path, timeout=2)

    @contextmanager
    def _tx(self):
        """One transaction: commit on success, roll back on error, always close."""
        conn = self.connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def get_product(self, sku):
        with self._tx() as conn:
            row = conn.execute('SELECT sku, name, price, stock FROM products WHERE sku = ?',
                               (sku,)).fetchone()
        return Product(row[0], row[1], _to_money(row[2]), row[3]) if row else None

    def get_saved_cart(self, user_id):
        with self._tx() as conn:
            return conn.execute('SELECT sku, quantity FROM saved_cart WHERE user_id = ?',
                                (user_id,)).fetchall()

    def save_cart(self, user_id, lines):
        with self._tx() as conn:
            conn.execute('DELETE FROM saved_cart WHERE user_id = ?', (user_id,))
            for line in lines:
                conn.execute('INSERT INTO saved_cart VALUES (?, ?, ?)',
                             (user_id, line.sku, line.quantity))

    def reserve_stock(self, items):
        """Atomically take stock for all (sku, qty) pairs, or for none of them."""
        try:
            with self._tx() as conn:
                for sku, qty in items:
                    cur = conn.execute(
                        'UPDATE products SET stock = stock - ? WHERE sku = ? AND stock >= ?',
                        (qty, sku, qty))
                    if cur.rowcount != 1:
                        raise _OutOfStock(sku)
        except _OutOfStock:
            return False
        return True

    def release_stock(self, items):
        with self._tx() as conn:
            for sku, qty in items:
                conn.execute('UPDATE products SET stock = stock + ? WHERE sku = ?', (qty, sku))

    def create_order(self, user_id, amount, status, request_id):
        """Insert an order. Returns None if request_id is already used (duplicate request)."""
        try:
            with self._tx() as conn:
                cur = conn.execute(
                    'INSERT INTO orders(user_id, amount, status, request_id) VALUES (?, ?, ?, ?)',
                    (user_id, float(amount), status, request_id))
                return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def update_order_status(self, order_id, status):
        with self._tx() as conn:
            conn.execute('UPDATE orders SET status = ? WHERE id = ?', (status, order_id))

    def get_order_by_request_id(self, request_id):
        with self._tx() as conn:
            row = conn.execute('SELECT id, user_id, amount, status FROM orders WHERE request_id = ?',
                               (request_id,)).fetchone()
        return (row[0], row[1], _to_money(row[2]), row[3]) if row else None

    def list_orders(self, user_id):
        with self._tx() as conn:
            rows = conn.execute('SELECT id, user_id, amount, status FROM orders '
                                'WHERE user_id = ? ORDER BY id DESC', (user_id,)).fetchall()
        return [(r[0], r[1], _to_money(r[2]), r[3]) for r in rows]
