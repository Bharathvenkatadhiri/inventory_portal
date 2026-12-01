from typing import Any
from django import forms
from django.contrib.auth.forms import UserCreationForm
#from django.contrib.auth.models import User
from django.conf import settings
from django import forms
from django.apps import apps
from plans import erp

model_str = settings.AUTH_USER_MODEL
app_label, model_name = model_str.split('.')
User = apps.get_model(app_label, model_name)

class UserRegistrationForm(UserCreationForm):
    """Sign-up step one: the person, not the company. There's no buyer or
    supplier choice: an organization is set up once (OrganizationSetupForm)
    and buying or selling are sides it switches on. No username either;
    people sign in with their email (accounts.otp.complete_registration
    picks a unique username behind the scenes)."""
    phone = forms.CharField(max_length=15, required=False)

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email', 'phone', 'password1', 'password2']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['first_name'].required = True
        self.fields['last_name'].required = True
        self.fields['email'].required = True
        # The page lists the rules itself (_password_rules.html).
        self.fields['password1'].help_text = ''
        self.fields['password2'].help_text = ''

    def clean_phone(self):
        phone = ''.join(ch for ch in self.cleaned_data.get('phone', '') if ch.isdigit() or ch == '+')
        digits = phone.lstrip('+')
        if phone and not (10 <= len(digits) <= 13):
            raise forms.ValidationError("Enter a valid mobile number, e.g. 98765 43210.")
        return phone

    def _post_clean(self):
        # Django checks strength against the confirmation field; report it
        # under the password itself, and leave the confirmation field to say
        # only whether the two match. Every AUTH_PASSWORD_VALIDATORS rule
        # applies (length, common, similar to name/email, all-numeric, and
        # core.validators.StrongPasswordValidator).
        forms.ModelForm._post_clean(self)
        self.validate_password_for_user(self.instance, password_field_name='password1')

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = 'member'
        user.username = (user.email or '')[:150]
        if commit:
            user.save()
        return user


class OrganizationSetupForm(forms.Form):
    """Sign-up step three, beside the GSTIN check: which sides the
    organization uses and the plan it starts on (plans.erp)."""
    buying_enabled = forms.BooleanField(required=False, initial=True)
    selling_enabled = forms.BooleanField(required=False, initial=True)
    plan = forms.ChoiceField(choices=erp.PLAN_CHOICES, initial=erp.DEFAULT_PLAN, widget=forms.RadioSelect)

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get('buying_enabled') and not cleaned.get('selling_enabled'):
            raise forms.ValidationError("Switch on buying, selling or both.")
        return cleaned


class TeamJoinForm(forms.Form):
    """Accepting an invitation to an organization as someone new to MakeSetu:
    their name and a password (organizations.views)."""
    first_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'class': 'field-input'}))
    last_name = forms.CharField(max_length=150, required=False, widget=forms.TextInput(attrs={'class': 'field-input'}))
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput(attrs={'class': 'field-input', 'autocomplete': 'new-password'}))
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput(attrs={'class': 'field-input', 'autocomplete': 'new-password'}))

    def __init__(self, *args, email='', **kwargs):
        self.email = email
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        password1, password2 = cleaned.get('password1'), cleaned.get('password2')
        if password1 and password2 and password1 != password2:
            self.add_error('password2', "The two passwords don't match.")
        elif password1:
            from django.contrib.auth import password_validation
            candidate = User(email=self.email, first_name=cleaned.get('first_name', ''), last_name=cleaned.get('last_name', ''))
            try:
                password_validation.validate_password(password1, candidate)
            except forms.ValidationError as exc:
                self.add_error('password1', exc)
        return cleaned
