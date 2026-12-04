"""Machine maintenance through /api/v1: plans coming due, breakdowns,
completing jobs with spares, and MTTR/MTBF."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from inventory.models import StockEntry
from organizations.tests import add_member
from plans import erp
from production.tests import ProductionTestCase

from .models import MaintenanceJob, MaintenancePlan

TODAY = timezone.localdate()


class MaintenanceTestCase(ProductionTestCase):
    """Pro. CNC-1 makes gear shafts; 0.5 machine hours a shaft (see the BOM routing)."""
    plan = erp.PRO

    def setUp(self):
        super().setUp()
        self.cnc = self.ok(self.api('post', '/machines', {'code': 'CNC-1', 'name': 'CNC lathe', 'hour_rate': '400'}))
        self.bom = self.ok(self.api('put', f"/boms/{self.bom['id']}", self.bom_body(machine_id=self.cnc['id'], machine_hours='0.5')))
        self.operator = add_member(self.company, 'op@vaigai.example', 'machine_operator')

    def new_plan(self, **extra):
        return self.ok(self.api('post', '/maintenance/plans', {'machine_id': self.cnc['id'], 'name': 'Spindle service',
                                                              'interval_days': 30, 'interval_hours': '10',
                                                              'checklist': 'Check oil level\nClean coolant filter', **extra}))


class PlanTests(MaintenanceTestCase):
    def test_due_by_days_or_running_hours(self):
        plan = self.new_plan()
        self.assertEqual((plan['state'], plan['days_left'], Decimal(plan['hours_left'])), ('ok', 30, Decimal('10')))
        self.ok(self.record(18))  # 9 machine hours: within the last 10%
        plan = self.ok(self.api('get', '/maintenance/plans'))[0]
        self.assertEqual((plan['state'], Decimal(plan['hours_left'])), ('due_soon', Decimal('1')))
        self.ok(self.record(4))  # 11 hours: overdue by hours
        self.assertEqual(self.ok(self.api('get', '/maintenance/plans'))[0]['state'], 'overdue')
        by_days = self.new_plan(name='Monthly check', interval_hours=None, last_done_on=(TODAY - timedelta(days=31)).isoformat())
        self.assertEqual((by_days['state'], by_days['days_left']), ('overdue', -1))
        self.assertIn("how often", self.refused(self.api('post', '/maintenance/plans', {'machine_id': self.cnc['id'], 'name': 'x'})))

    def test_preventive_job_resets_the_plan(self):
        plan = self.new_plan(last_done_on=(TODAY - timedelta(days=40)).isoformat())
        job = self.ok(self.api('post', f"/maintenance/plans/{plan['id']}/job"))
        self.assertEqual([c['check'] for c in job['checklist_results']], ['Check oil level', 'Clean coolant filter'])
        self.assertIn("already an open job", self.refused(self.api('post', f"/maintenance/plans/{plan['id']}/job")))
        MaintenanceJob.objects.filter(pk=job['id']).update(reported_at=timezone.now() - timedelta(hours=3))  # opened earlier today
        start = timezone.now() - timedelta(hours=2)
        self.ok(self.api('post', f"/maintenance/jobs/{job['id']}/start", {'started_at': start.isoformat(), 'technician': 'Ravi'}))
        body = {'action_taken': 'Serviced spindle', 'checklist_results': [{'check': 'Check oil level', 'ok': True}, {'check': 'Clean coolant filter', 'ok': None}]}
        self.assertIn("every check", self.refused(self.api('post', f"/maintenance/jobs/{job['id']}/complete", body)))
        body['checklist_results'][1]['ok'] = True
        job = self.ok(self.api('post', f"/maintenance/jobs/{job['id']}/complete", {**body, 'labour_cost': '500',
                                                                                  'spares': [{'item_id': self.oil.pk, 'warehouse_id': self.main.pk, 'quantity': '2'}]}))
        self.assertEqual((job['status'], Decimal(job['spares_cost']), Decimal(job['total_cost'])), ('done', Decimal('400'), Decimal('900')))
        self.assertAlmostEqual(float(job['downtime_hours']), 2, places=1)
        self.assertEqual(self.stock(self.oil), Decimal('8'))  # 2 L of the 10 out, at ₹200
        self.assertEqual(StockEntry.objects.get(kind='maintenance').reference, job['number'])
        plan = self.ok(self.api('get', '/maintenance/plans'))[0]
        self.assertEqual((plan['last_done_on'], plan['state']), (TODAY.isoformat(), 'ok'))


class BreakdownTests(MaintenanceTestCase):
    def test_operator_reports_manager_fixes_and_the_figures(self):
        self.ok(self.record(20))  # 10 running hours
        self.login(self.operator.user)
        job = self.ok(self.api('post', '/maintenance/breakdowns', {'machine_id': self.cnc['id'], 'problem': 'Spindle noise, stopped',
                                                                   'reported_at': (timezone.now() - timedelta(hours=3)).isoformat()}))
        self.assertIn("already has a breakdown", self.refused(self.api('post', '/maintenance/breakdowns', {'machine_id': self.cnc['id'], 'problem': 'x'})))
        self.assertEqual(self.api('post', f"/maintenance/jobs/{job['id']}/complete", {'action_taken': 'x'}).status_code, 403)
        [machine] = self.ok(self.api('get', '/maintenance/machines'))
        self.assertTrue(machine['down'])
        self.login(self.admin.user)
        self.assertIn("caused", self.refused(self.api('post', f"/maintenance/jobs/{job['id']}/complete", {'action_taken': 'Replaced bearing'})))
        job = self.ok(self.api('post', f"/maintenance/jobs/{job['id']}/complete", {'action_taken': 'Replaced bearing', 'cause': 'Bearing worn',
                                                                                  'other_cost': '1500'}))
        self.assertAlmostEqual(float(job['downtime_hours']), 3, places=1)  # from when it was reported
        [machine] = self.ok(self.api('get', '/maintenance/machines'))
        self.assertEqual((machine['down'], machine['breakdowns'], Decimal(machine['running_hours'])), (False, 1, Decimal('10')))
        self.assertAlmostEqual(float(machine['mttr_hours']), 3, places=1)
        self.assertEqual(Decimal(machine['mtbf_hours']), Decimal('10'))

    def test_cancel_and_pro_only(self):
        job = self.ok(self.api('post', '/maintenance/breakdowns', {'machine_id': self.cnc['id'], 'problem': 'Alarm'}))
        self.assertIn("Say why", self.refused(self.api('post', f"/maintenance/jobs/{job['id']}/cancel", {'reason': ''})))
        self.ok(self.api('post', f"/maintenance/jobs/{job['id']}/cancel", {'reason': 'False alarm'}))
        self.assertEqual(MaintenanceJob.objects.get(pk=job['id']).status, 'cancelled')
        self.company.erp_plan = erp.GROWTH
        self.company.save(update_fields=['erp_plan'])
        self.assertEqual(self.api('get', '/maintenance/plans').status_code, 403)
        self.assertFalse(MaintenancePlan.objects.exists())
