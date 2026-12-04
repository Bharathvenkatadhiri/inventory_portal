"""Small helpers every document uses: the Indian financial year, rupee
amounts in words, and Indian-grouped money for PDFs."""
from decimal import Decimal

CENT = Decimal('0.01')


def financial_year(when):
    """Indian financial year label: April 2026 - March 2027 -> "2627"."""
    start = when.year if when.month >= 4 else when.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


_ONES = ['', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve',
         'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen']
_TENS = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety']


def _words_below_1000(n):
    words = []
    if n >= 100:
        words += [_ONES[n // 100], 'Hundred']
        n %= 100
    if n >= 20:
        words.append(_TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else ''))
    elif n:
        words.append(_ONES[n])
    return words


def amount_in_words(amount):
    """Decimal('118000.50') -> "Rupees One Lakh Eighteen Thousand and Fifty Paise Only"."""
    amount = Decimal(amount).quantize(CENT)
    whole, fraction = int(amount), int((amount - int(amount)) * 100)
    words = []
    for size, label in ((10**7, 'Crore'), (10**5, 'Lakh'), (1000, 'Thousand')):
        if whole >= size:
            words += _words_below_1000(whole // size) + [label]
            whole %= size
    words += _words_below_1000(whole)
    text = f"Rupees {' '.join(words) or 'Zero'}"
    if fraction:
        text += f" and {' '.join(_words_below_1000(fraction))} Paise"
    return text + ' Only'


def indian_money(value):
    """12345678.5 -> "1,23,45,678.50" (Indian grouping; PDFs' built-in fonts have no rupee glyph)."""
    whole, cents = f"{Decimal(value):.2f}".split('.')
    sign = '-' if whole.startswith('-') else ''
    whole = whole.lstrip('-')
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = ','.join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        whole = f"{head},{tail}"
    return f"{sign}{whole}.{cents}"


# Currencies other than rupees (sales.currency): their name in words, the
# hundredth's name, and how amounts are written.
_FOREIGN_WORDS = {
    'USD': ('US Dollars', 'Cents'),
    'EUR': ('Euros', 'Cents'),
    'GBP': ('Pounds Sterling', 'Pence'),
    'AED': ('UAE Dirhams', 'Fils'),
}


def money(value, currency='INR'):
    """Rupees in Indian grouping; other currencies as 1,234,567.50."""
    if currency == 'INR':
        return indian_money(value)
    return f"{Decimal(value):,.2f}"


def money_in_words(amount, currency='INR'):
    """amount_in_words for rupees; "US Dollars One Million Two Hundred Thousand and Fifty Cents Only" for others."""
    if currency not in _FOREIGN_WORDS:
        return amount_in_words(amount)
    name, hundredth = _FOREIGN_WORDS[currency]
    amount = Decimal(amount).quantize(CENT)
    whole, fraction = int(amount), int((amount - int(amount)) * 100)
    words = []
    for size, label in ((10**9, 'Billion'), (10**6, 'Million'), (1000, 'Thousand')):
        if whole >= size:
            words += _words_below_1000(whole // size) + [label]
            whole %= size
    words += _words_below_1000(whole)
    text = f"{name} {' '.join(words) or 'Zero'}"
    if fraction:
        text += f" and {' '.join(_words_below_1000(fraction))} {hundredth}"
    return text + ' Only'
