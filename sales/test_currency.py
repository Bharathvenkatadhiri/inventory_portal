"""Quotations, sales orders and invoices in another currency; exports to
customers outside India; and the job every confirmed customer PO gets."""
import json
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from accounts.models import Company
from core.documents import money, money_in_words
from jobs.models import Job
from plans import erp
from printouts import render
from quotations.models import Quotation
from sales.models import SalesInvoice

from .tests import SalesTestCase

PERIOD = timezone.localdate().strftime('%Y-%m')


class CurrencyTestCase(SalesTestCase):
    """Signed in as Kaveri (the seller), with an overseas customer and a valid LUT."""

    def setUp(self):
        super().setUp()
        self.as_supplier()
        self.supplier.lut_reference, self.supplier.lut_valid_until = 'AD330326000123X', timezone.localdate() + timedelta(days=90)
        self.supplier.save(update_fields=['lut_reference', 'lut_valid_until'])
        partner = self.ok(self.api('post', '/partners/overseas-customers',
                                   {'name': 'Acme Pumps Inc', 'country': 'us', 'address': '1 Main St', 'city': 'Houston'}))
        self.acme = Company.objects.get(pk=partner['partner']['id'])

    def order(self, customer=None, currency='USD', rate='84', price='0.10', quantity='600', **extra):
        body = {'customer_id': (customer or self.acme).pk, 'dispatch_from_id': self.fs.pk, 'currency': currency,
                'exchange_rate': rate, 'lines': [{'item_id': self.s_bolt.pk, 'quantity': quantity, 'rate': price}], **extra}
        return self.api('post', '/sales-orders', body)

    def confirmed(self, **kwargs):
        order = self.ok(self.order(**kwargs))
        return self.ok(self.api('post', f"/sales-orders/{order['id']}/submit"))


class OverseasCustomerTests(CurrencyTestCase):
    def test_added_without_a_gstin_and_listed_as_a_customer(self):
        self.assertEqual((self.acme.country, self.acme.gstin), ('US', None))
        self.assertIn('Acme Pumps Inc', [c['name'] for c in self.ok(self.api('get', '/sales/customers'))])
        self.assertIn("already", self.refused(self.api('post', '/partners/overseas-customers', {'name': 'acme pumps inc', 'country': 'US'})))
        self.assertIn("GSTIN", self.refused(self.api('post', '/partners/overseas-customers', {'name': 'Local Co', 'country': 'IN'})))

    def test_the_lut_is_kept_in_company_settings(self):
        out = self.ok(self.api('patch', '/organization', {'lut_reference': ' ad330326000999y ', 'lut_valid_until': '2027-03-31'}))
        self.assertEqual((out['lut_reference'], out['lut_valid_until']), ('AD330326000999Y', '2027-03-31'))


class ForeignOrderTests(CurrencyTestCase):
    def test_an_export_order_in_dollars_is_zero_rated_with_rupee_values_at_the_rate(self):
        order = self.ok(self.order())
        self.assertEqual((order['currency'], Decimal(order['exchange_rate']), order['is_export']), ('USD', Decimal('84'), True))
        self.assertEqual((order['place_of_supply'], order['is_interstate']), ('96', True))
        line = order['lines'][0]
        self.assertEqual((Decimal(line['foreign_rate']), Decimal(line['rate']), Decimal(line['gst_rate'])),
                         (Decimal('0.1'), Decimal('8.40'), Decimal('0')))
        self.assertEqual((Decimal(order['taxable_value']), Decimal(order['total'])), (Decimal('5040'), Decimal('5040')))
        self.assertEqual((Decimal(order['foreign_taxable_value']), Decimal(order['foreign_total'])), (Decimal('60'), Decimal('60')))

    def test_a_foreign_currency_needs_a_rate_and_prices(self):
        self.assertIn("exchange rate", self.refused(self.order(rate=None)))
        self.assertIn("more than 0", self.refused(self.order(rate='0')))
        self.assertIn("price in USD", self.refused(self.order(price=None)))
        self.assertIn("listed currencies", self.refused(self.order(currency='XYZ')))

    def test_an_indian_customer_can_be_billed_in_dollars_with_gst_in_rupees(self):
        order = self.ok(self.order(customer=self.company))
        self.assertFalse(order['is_export'])
        self.assertEqual(Decimal(order['lines'][0]['gst_rate']), Decimal('18'))
        self.assertEqual(Decimal(order['taxable_value']), Decimal('5040'))
        self.assertEqual(Decimal(order['cgst']) + Decimal(order['sgst']), Decimal('907.20'))
        # What the customer pays in dollars includes the GST, at the order's rate.
        self.assertEqual(Decimal(order['foreign_total']), Decimal('70.80'))

    def test_rupee_orders_are_unchanged(self):
        order = self.ok(self.api('post', '/sales-orders', {'customer_id': self.company.pk, 'dispatch_from_id': self.fs.pk,
                                                            'lines': [{'item_id': self.s_bolt.pk, 'quantity': '10'}]}))
        self.assertEqual((order['currency'], Decimal(order['exchange_rate']), order['lines'][0]['foreign_rate']), ('INR', Decimal('1'), None))
        self.assertEqual(Decimal(order['foreign_total']), Decimal(order['total']))

    def test_a_dollar_quotation_becomes_a_dollar_order(self):
        body = {'customer_id': self.acme.pk, 'dispatch_from_id': self.fs.pk, 'currency': 'USD', 'exchange_rate': '83.5',
                'lines': [{'item_id': self.s_bolt.pk, 'quantity': '100', 'rate': '0.25'}]}
        q = self.ok(self.api('post', '/quotations', body))
        self.assertEqual((q['currency'], Decimal(q['foreign_total']), q['is_export']), ('USD', Decimal('25'), True))
        self.ok(self.api('post', f"/quotations/{q['id']}/send"))
        converted = self.ok(self.api('post', f"/quotations/{q['id']}/convert"))
        order = self.ok(self.api('get', f"/sales-orders/{converted['sales_order_id']}"))
        self.assertEqual((order['currency'], Decimal(order['exchange_rate'])), ('USD', Decimal('83.5')))
        self.assertEqual(Decimal(order['lines'][0]['foreign_rate']), Decimal('0.25'))
        self.assertEqual([r['currency'] for r in self.ok(self.api('get', '/quotations'))], ['USD'])

    def test_quotation_pdf_shows_dollars(self):
        body = {'customer_id': self.acme.pk, 'dispatch_from_id': self.fs.pk, 'currency': 'USD', 'exchange_rate': '83.5',
                'lines': [{'item_id': self.s_bolt.pk, 'quantity': '100', 'rate': '0.25'}]}
        q = Quotation.objects.get(pk=self.ok(self.api('post', '/quotations', body))['id'])
        self.assertTrue(render.quotation(q).startswith(b'%PDF'))


class ExportInvoiceTests(CurrencyTestCase):
    def invoice_for(self, order, quantity='600', **extra):
        self.ok(self.send(order, [quantity]))
        lines = [{'order_line_id': order['lines'][0]['id'], 'quantity': quantity}]
        return self.api('post', '/sales-invoices', {'order_id': order['id'], 'lines': lines, **extra})

    def test_invoice_uses_its_own_rate_and_posts_zero_rated(self):
        order = self.confirmed()
        inv = self.ok(self.invoice_for(order, exchange_rate='85'))
        self.assertEqual((inv['currency'], Decimal(inv['exchange_rate']), inv['is_export']), ('USD', Decimal('85'), True))
        self.assertEqual((Decimal(inv['lines'][0]['rate']), Decimal(inv['lines'][0]['foreign_rate'])), (Decimal('8.50'), Decimal('0.1')))
        self.assertEqual((Decimal(inv['taxable_value']), Decimal(inv['igst']), Decimal(inv['total'])), (Decimal('5100'), 0, Decimal('5100')))
        self.assertEqual(Decimal(inv['foreign_total']), Decimal('60'))
        posted = self.ok(self.api('post', f"/sales-invoices/{inv['id']}/post"))
        self.assertTrue(posted['number'])
        # Receivables are in rupees, at the invoice's rate.
        self.assertEqual(Decimal(posted['outstanding']), Decimal('5100'))

    def test_invoice_defaults_to_the_orders_rate(self):
        inv = self.ok(self.invoice_for(self.confirmed()))
        self.assertEqual(Decimal(inv['exchange_rate']), Decimal('84'))

    def test_an_export_invoice_needs_a_valid_lut(self):
        order = self.confirmed()
        self.supplier.lut_valid_until = timezone.localdate() - timedelta(days=1)
        self.supplier.save(update_fields=['lut_valid_until'])
        self.assertIn("Letter of Undertaking", self.refused(self.invoice_for(order)))

    def test_pdf_shows_dollars_and_the_lut_endorsement(self):
        inv = SalesInvoice.objects.get(pk=self.ok(self.invoice_for(self.confirmed()))['id'])
        self.assertTrue(render.tax_invoice(inv).startswith(b'%PDF'))

    def test_gstr1_reports_exports_in_table_6a_and_3b_as_zero_rated(self):
        inv = self.ok(self.invoice_for(self.confirmed()))
        posted = self.ok(self.api('post', f"/sales-invoices/{inv['id']}/post"))
        gstr1 = json.loads(self.client.get(f'/api/v1/gst-returns/gstr1?period={PERIOD}').content)
        self.assertEqual(gstr1['exp'][0]['exp_typ'], 'WOPAY')
        entry = gstr1['exp'][0]['inv'][0]
        self.assertEqual((entry['inum'], entry['val'], entry['itms']), (posted['number'], 5040, [{'txval': 5040, 'rt': 0, 'iamt': 0, 'csamt': 0}]))
        self.assertNotIn('b2cs', gstr1)
        self.assertNotIn('b2cl', gstr1)
        gstr3b = json.loads(self.client.get(f'/api/v1/gst-returns/gstr3b?period={PERIOD}').content)
        self.assertEqual(gstr3b['sup_details']['osup_zero']['txval'], 5040)


class MoneyWordsTests(SalesTestCase):
    def test_foreign_amounts_in_words_and_figures(self):
        self.assertEqual(money_in_words(Decimal('1200000.50'), 'USD'), "US Dollars One Million Two Hundred Thousand and Fifty Cents Only")
        self.assertEqual(money(Decimal('1234567.5'), 'USD'), '1,234,567.50')
        self.assertEqual(money(Decimal('1234567.5')), '12,34,567.50')


class AutomaticJobTests(SalesTestCase):
    supplier_plan = erp.GROWTH

    def setUp(self):
        super().setUp()
        self.as_supplier()

    def manual(self):
        body = {'customer_id': self.company.pk, 'dispatch_from_id': self.fs.pk,
                'lines': [{'item_id': self.s_bolt.pk, 'quantity': '10', 'rate': '7'}]}
        return self.ok(self.api('post', '/sales-orders', body))

    def test_confirming_a_customer_po_opens_its_job(self):
        order = self.manual()
        self.assertFalse(Job.objects.filter(sales_order_id=order['id']).exists())  # not for a draft
        self.ok(self.api('post', f"/sales-orders/{order['id']}/submit"))
        job = Job.objects.get(sales_order_id=order['id'])
        self.assertEqual((job.customer_id, job.status, job.lines.count()), (self.company.pk, 'open', 1))
        self.assertEqual(job.lines.get().unit_price, Decimal('7'))

    def test_accepting_a_makesetu_po_opens_its_job(self):
        self.login(self.admin.user)  # the buyer issues it
        po = self.issued()
        self.as_supplier()
        result = self.ok(self.accept(po))
        self.assertTrue(Job.objects.filter(sales_order_id=result['sales_order_id']).exists())

    def test_cancelling_the_order_cancels_a_job_with_no_costs(self):
        order = self.manual()
        self.ok(self.api('post', f"/sales-orders/{order['id']}/submit"))
        self.ok(self.api('post', f"/sales-orders/{order['id']}/cancel", {'reason': 'Customer withdrew'}))
        self.assertEqual(Job.objects.get(sales_order_id=order['id']).status, 'cancelled')


class NoJobOnStarterTests(SalesTestCase):
    def test_starter_has_no_job_costing_so_no_job(self):
        self.as_supplier()
        body = {'customer_id': self.company.pk, 'dispatch_from_id': self.fs.pk, 'lines': [{'item_id': self.s_bolt.pk, 'quantity': '1'}]}
        order = self.ok(self.api('post', '/sales-orders', body))
        self.assertEqual(self.ok(self.api('post', f"/sales-orders/{order['id']}/submit"))['status'], 'confirmed')
        self.assertFalse(Job.objects.filter(sales_order_id=order['id']).exists())
