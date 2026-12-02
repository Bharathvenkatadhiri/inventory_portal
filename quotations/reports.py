"""Marketplace reports (the plan's marketplace_reports feature, Growth and Pro).

- Buyer (Purchase → RFQ report): RFQs sent and put on the marketplace, quotes
  received, what was awarded and to whom, and the savings against the
  average quote on each awarded line.
- Supplier (Sales → Quote report): marketplace RFQs opened, quotes sent, how
  many won, the value won, and on lines lost, how far above the winning rate
  our rate was.

Both cover RFQs dated in the period; amounts are before GST.
"""
from collections import defaultdict
from decimal import Decimal

from .models import Rfq, RfqDelivery, RfqLine, RfqQuoteLine, RfqSupplier

ZERO = Decimal('0')
S = RfqSupplier.Status


def _money(value):
    return value.quantize(Decimal('0.01'))


def buyer_report(company, start, end):
    rfqs = list(Rfq.objects.filter(company=company, rfq_date__range=(start, end)).exclude(status=Rfq.Status.DRAFT)
                .prefetch_related('lines', 'suppliers__supplier'))
    invites = [i for r in rfqs for i in r.suppliers.all()]
    quoted = [i for i in invites if i.status in (S.QUOTED, S.AWARDED, S.NOT_AWARDED, S.REJECTED)]
    quotes = defaultdict(list)  # line id -> [(invite, rate)]
    for q in RfqQuoteLine.objects.filter(invite__in=quoted).select_related('invite'):
        quotes[q.line_id].append((q.invite, q.rate))

    awarded_value = savings = ZERO
    by_supplier = {}
    for rfq in rfqs:
        for line in rfq.lines.all():
            if not line.awarded_to_id:
                continue
            offers = quotes.get(line.pk, [])
            won = next((rate for invite, rate in offers if invite.pk == line.awarded_to_id), None)
            if won is None:
                continue
            value = line.quantity * won
            awarded_value += value
            if len(offers) > 1:
                average = sum(rate for _i, rate in offers) / len(offers)
                savings += (average - won) * line.quantity
            invite = next(i for i, _r in offers if i.pk == line.awarded_to_id)
            row = by_supplier.setdefault(invite.supplier_id, {
                'supplier': invite.supplier.name or invite.supplier.legal_name, 'via_marketplace': invite.via_marketplace,
                'lines_won': 0, 'value': ZERO})
            row['lines_won'] += 1
            row['value'] += value
    suppliers = sorted(by_supplier.values(), key=lambda r: -r['value'])
    return {
        'rfqs_sent': len(rfqs),
        'rfqs_on_marketplace': sum(1 for r in rfqs if r.published_at),
        'rfqs_awarded': sum(1 for r in rfqs if r.status == Rfq.Status.AWARDED),
        'quotes_received': len(quoted),
        'marketplace_quotes': sum(1 for i in quoted if i.via_marketplace),
        'average_quotes_per_rfq': round(len(quoted) / len(rfqs), 1) if rfqs else 0,
        'awarded_value': _money(awarded_value),
        'savings_vs_average': _money(savings),
        'new_suppliers_from_marketplace': sum(1 for r in suppliers if r['via_marketplace']),
        'suppliers': [{**r, 'value': _money(r['value'])} for r in suppliers],
    }


def supplier_report(company, start, end):
    opened = RfqDelivery.objects.filter(company=company, rfq__rfq_date__range=(start, end))
    invites = list(RfqSupplier.objects.filter(supplier=company, rfq__rfq_date__range=(start, end))
                   .exclude(rfq__status=Rfq.Status.DRAFT).select_related('rfq'))
    sent = [i for i in invites if i.status in (S.QUOTED, S.AWARDED, S.NOT_AWARDED, S.REJECTED)]
    won = [i for i in sent if i.status == S.AWARDED]
    lost = [i for i in sent if i.status in (S.NOT_AWARDED, S.REJECTED)]
    ours = {(q.invite_id, q.line_id): q.rate for q in RfqQuoteLine.objects.filter(invite__in=sent)}
    # The awarded lines of those RFQs, and the rate that won each.
    lines = {line.pk: line for line in RfqLine.objects.filter(rfq__in=[i.rfq for i in sent]).exclude(awarded_to=None)}
    winning = {q.line_id: q.rate for q in RfqQuoteLine.objects.filter(line__in=list(lines.values()))
               if q.invite_id == lines[q.line_id].awarded_to_id}
    value_won = ZERO
    gaps = []
    for invite in sent:
        for (invite_id, line_id), rate in ours.items():
            if invite_id != invite.pk or line_id not in lines:
                continue
            line = lines[line_id]
            if line.awarded_to_id == invite.pk:
                value_won += line.quantity * rate
            elif line_id in winning and winning[line_id] > 0:
                gaps.append((rate - winning[line_id]) / winning[line_id] * 100)
    decided = len(won) + len(lost)
    return {
        'rfqs_opened': opened.count(),
        'quotes_sent': len(sent),
        'marketplace_quotes': sum(1 for i in sent if i.via_marketplace),
        'won': len(won), 'lost': len(lost), 'waiting': len(sent) - decided,
        'win_rate': round(100 * len(won) / decided) if decided else None,
        'value_won': _money(value_won),
        'lines_lost_on_price': len(gaps),
        'average_price_gap_percent': round(sum(gaps) / len(gaps), 1) if gaps else None,
    }
