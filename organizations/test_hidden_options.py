"""Options hidden for every organization (organizations.hidden_options)."""
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from approvals.models import ApprovalRule

from . import hidden_options
from .test_app import ApiTestCase


FOCUSED = override_settings(HIDDEN_OPTIONS=list(hidden_options.DEFAULT_HIDDEN))


class HiddenListTests(SimpleTestCase):
    @FOCUSED
    def test_the_focused_menu_hides_everything_but_teams_and_approval_rules(self):
        self.assertEqual(len(hidden_options.OPTIONS), 33)
        self.assertEqual(set(hidden_options.OPTIONS) - set(hidden_options.hidden()),
                         {'settings.teams', 'settings.approval_rules'})

    def test_every_option_with_api_paths_is_an_option(self):
        self.assertLessEqual(set(hidden_options.API_PATHS), set(hidden_options.OPTIONS))

    def test_no_option_that_others_depend_on_can_be_hidden(self):
        self.assertFalse(set(hidden_options.OPTIONS) & set(hidden_options.NEVER_HIDDEN))

    @override_settings(HIDDEN_OPTIONS=['production.mrp', 'sales.orders', 'no.such.option'])
    def test_the_system_check_refuses_needed_and_unknown_keys(self):
        ids = sorted(e.id for e in hidden_options.check_hidden_options(None))
        self.assertEqual(ids, ['options.E001', 'options.E002'])
        self.assertEqual(hidden_options.hidden(), ['production.mrp'])

    @FOCUSED
    def test_the_default_list_passes_the_check(self):
        self.assertEqual(hidden_options.check_hidden_options(None), [])


class MeHiddenTests(ApiTestCase):
    @FOCUSED
    def test_me_lists_the_hidden_options_for_every_organization(self):
        active = self.api('get', '/me').json()['active']
        self.assertEqual(active['hidden'], sorted(hidden_options.DEFAULT_HIDDEN))

    @override_settings(HIDDEN_OPTIONS=['production.mrp'])
    def test_the_list_follows_the_setting(self):
        self.assertEqual(self.api('get', '/me').json()['active']['hidden'], ['production.mrp'])

    @FOCUSED
    def test_a_hidden_option_with_shared_endpoints_is_display_only(self):
        self.assertIn('approvals', self.api('get', '/me').json()['active']['hidden'])
        self.assertEqual(self.api('get', '/approvals/inbox').status_code, 200)

    @FOCUSED
    def test_a_hidden_options_api_answers_not_available(self):
        response = self.api('get', '/goods-receipts')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['hidden_option'], 'purchase.receipts')
        self.assertIn("isn't available", response.json()['detail'])
        self.assertEqual(self.api('get', '/qc/lots').status_code, 404)
        self.assertEqual(self.api('get', '/teams').status_code, 200)  # Teams stays visible
        self.assertEqual(self.api('get', '/purchase-bills').status_code, 200)
        self.assertEqual(self.api('get', '/tds/sections').status_code, 200)  # shared with Partners

    def test_shown_options_answer_as_before(self):
        self.assertEqual(self.api('get', '/goods-receipts').status_code, 200)


class CheckHiddenOptionsCommandTests(ApiTestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command('check_hidden_options', *args, stdout=out)
        return out.getvalue()

    @FOCUSED
    def test_reports_nothing_when_nothing_is_open(self):
        self.assertIn("No open work in the 31 options checked.", self.run_command())

    @override_settings(HIDDEN_OPTIONS=['settings.approval_rules'])
    def test_names_the_organization_and_what_is_open(self):
        ApprovalRule.objects.create(company=self.company, document_type='po', name="POs over 1 lakh", min_amount=100000)
        out = self.run_command()
        self.assertIn("Settings → Approvals (approval rules): Vaigai", out)
        self.assertIn("has 1 active approval rules", out)
        with self.assertRaises(CommandError):
            self.run_command('--fail')

    @override_settings(HIDDEN_OPTIONS=['production.mrp'])
    def test_checks_only_the_configured_list_unless_asked_for_all(self):
        ApprovalRule.objects.create(company=self.company, document_type='po', name="All POs")
        self.assertIn("No open work in the 1 options checked.", self.run_command())
        self.assertIn("active approval rules", self.run_command('--all'))
