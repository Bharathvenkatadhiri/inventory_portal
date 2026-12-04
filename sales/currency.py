"""Currencies on quotations, sales orders and invoices, and exports.

The books stay in rupees. A document in another currency keeps the prices
the customer agreed (`foreign_rate` on each line) and an exchange rate
(rupees for one unit of the currency). Every rupee field — the line's rate,
taxable value and GST, the document's totals — is worked out from them, so
GST, GSTR-1, receivables, job margins and reports keep reading rupees as
they always have.

An invoice takes its order's currency and prices but its own exchange rate:
GST is worked out at the rate on the invoice date.

A customer outside India (Company.country) makes the supply an export:
zero-rated under the company's Letter of Undertaking (LUT), so no GST, with
place of supply 96 (other countries). Exporting with IGST paid isn't
handled yet: an export invoice needs a valid LUT.
"""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import models

INR = 'INR'
CURRENCIES = {
    'INR': 'Indian rupee',
    'USD': 'US dollar',
    'EUR': 'Euro',
    'GBP': 'British pound',
    'AED': 'UAE dirham',
}
INDIA = 'IN'
OTHER_COUNTRIES = '96'  # GST place-of-supply code for supplies outside India
CENT = Decimal('0.01')
RATE_PLACES = Decimal('0.0001')
FOREIGN_RATE = dict(max_digits=14, decimal_places=4, null=True, blank=True)


class CurrencyError(ValueError):
    """The currency, exchange rate or a foreign price isn't usable; the message says why."""


class DocumentCurrency(models.Model):
    """Currency fields shared by quotations, sales orders and invoices."""
    currency = models.CharField(max_length=3, default=INR, choices=list(CURRENCIES.items()))
    # Rupees for one unit of `currency`; 1 for rupees.
    exchange_rate = models.DecimalField(max_digits=12, decimal_places=4, default=1)
    # The customer is outside India: zero-rated under LUT, no GST.
    is_export = models.BooleanField(default=False)
    # What the customer pays, in `currency` (the rupee figures for rupee documents); kept by finish().
    foreign_taxable_value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    foreign_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        abstract = True


def is_overseas(company):
    return (getattr(company, 'country', '') or INDIA) != INDIA


def _decimal(value, what):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise CurrencyError(f"Enter a number for {what}.")


def read(data, default_currency=INR, default_rate=None):
    """(currency, exchange rate) from request data, checked."""
    currency = (data.get('currency') or default_currency or INR).upper()
    if currency not in CURRENCIES:
        raise CurrencyError("Choose one of the listed currencies.")
    if currency == INR:
        return INR, Decimal('1')
    given = data.get('exchange_rate')
    if given in (None, ''):
        given = default_rate
    if given in (None, ''):
        raise CurrencyError(f"Enter the exchange rate: rupees for 1 {currency}.")
    rate = _decimal(given, 'the exchange rate').quantize(RATE_PLACES, rounding=ROUND_HALF_UP)
    if rate <= 0:
        raise CurrencyError("The exchange rate must be more than 0.")
    return currency, rate


def apply(document, customer, currency, rate):
    """Sets the currency fields, and for an export the place of supply."""
    document.currency, document.exchange_rate = currency, rate
    document.is_export = is_overseas(customer)
    if document.is_export:
        document.place_of_supply, document.is_interstate = OTHER_COUNTRIES, True


def take_foreign_prices(document, lines, rows):
    """After the lines were read from `rows`: in a foreign currency, the rate
    each row gave is the foreign price. It must be given (the item's own
    price is in rupees)."""
    for position, (line, row) in enumerate(zip(lines, rows), start=1):
        if document.currency == INR:
            line.foreign_rate = None
            continue
        if row.get('rate') in (None, ''):
            raise CurrencyError(f"Line {position}: enter the price in {document.currency}.")
        line.foreign_rate = _decimal(row['rate'], 'the price').quantize(RATE_PLACES, rounding=ROUND_HALF_UP)


def to_rupees(document, lines):
    """Rupee rates from the foreign prices at the document's exchange rate,
    and no GST on an export. Call before apply_totals."""
    for line in lines:
        if document.currency != INR:
            line.rate = (line.foreign_rate * document.exchange_rate).quantize(CENT, rounding=ROUND_HALF_UP)
        if document.is_export:
            line.gst_rate = Decimal('0')


def finish(document, lines):
    """Keeps the foreign totals. Call after apply_totals."""
    document.foreign_taxable_value, document.foreign_total = foreign_amounts(document, lines)


def foreign_amounts(document, lines):
    """What the customer pays, in the document's currency: (taxable, total).
    For rupee documents, the rupee figures."""
    if document.currency == INR:
        return document.taxable_value, document.total
    taxable = sum(((line.quantity * (line.foreign_rate or 0)).quantize(CENT, rounding=ROUND_HALF_UP) for line in lines),
                  Decimal('0'))
    tax = document.total - document.taxable_value - document.round_off
    total = taxable + (tax / document.exchange_rate).quantize(CENT, rounding=ROUND_HALF_UP)
    return taxable, total


def lut_needed(company, document, on):
    """An export invoice needs a valid LUT: exporting with IGST paid isn't handled."""
    if document.is_export and not company.has_valid_lut(on):
        raise CurrencyError("Invoices to customers outside India are zero-rated under your Letter of Undertaking. "
                            "Add your LUT ARN and its validity in Settings → Company first.")
