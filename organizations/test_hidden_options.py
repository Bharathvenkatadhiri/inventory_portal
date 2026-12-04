"""Options hidden for every organization (organizations.hidden_options)."""
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from approvals.models import ApprovalRule

from . import hidden_options
from .test_app import ApiTestCase


class HiddenListTests(SimpleTestCase):
    def test_all_twenty_options_are_hidden_by_default(self):
        self.assertEqual(len(hidden_options.OPTIONS), 20)
        self.assertEqual(hidden_options.hidden(), sorted(hidden_options.OPTIONS))

    def test_no_option_that_others_depend_on_can_be_hidden(self):
        self.assertFalse(set(hidden_options.OPTIONS) & set(hidden_options.NEVER_HIDDEN))

    @override_settings(HIDDEN_OPTIONS=['production.mrp', 'sales.orders', 'no.such.option'])
    def test_the_system_check_refuses_needed_and_unknown_keys(self):
        ids = sorted(e.id for e in hidden_options.check_hidden_options(None))
        self.assertEqual(ids, ['options.E001', 'options.E002'])
        self.assertEqual(hidden_options.hidden(), ['production.mrp'])

    def test_the_default_list_passes_the_check(self):
        self.assertEqual(hidden_options.check_hidden_options(None), [])


class MeHiddenTests(ApiTestCase):
    def test_me_lists_the_hidden_options_for_every_organization(self):
        active = self.api('get', '/me').json()['active']
        self.assertEqual(active['hidden'], sorted(hidden_options.OPTIONS))

    @override_settings(HIDDEN_OPTIONS=['production.mrp'])
    def test_the_list_follows_the_setting(self):
        self.assertEqual(self.api('get', '/me').json()['active']['hidden'], ['production.mrp'])

    def test_hiding_is_display_only_the_api_still_answers(self):
        self.assertIn('settings.teams', self.api('get', '/me').json()['active']['hidden'])
        self.assertEqual(self.api('get', '/teams').status_code, 200)


class CheckHiddenOptionsCommandTests(ApiTestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command('check_hidden_options', *args, stdout=out)
        return out.getvalue()

    def test_reports_nothing_when_nothing_is_open(self):
        self.assertIn("No open work in the 20 options checked.", self.run_command())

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
