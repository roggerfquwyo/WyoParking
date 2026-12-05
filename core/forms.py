from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from .models import User
class RegistrationForm(forms.Form):
    email = forms.EmailField()
    organization_name = forms.CharField(max_length=180)
    organization_description = forms.CharField(widget=forms.Textarea(attrs={'rows':4}), help_text='Briefly describe your organization and the parking lots you want to monitor.')
    password = forms.CharField(label='Choose a password', widget=forms.PasswordInput, help_text='Choose a password now. You can sign in after the super administrator approves your organization.')
    password_confirm = forms.CharField(label='Confirm password', widget=forms.PasswordInput)
    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        if User.objects.filter(email=email).exists(): raise forms.ValidationError('An account with this email already exists.')
        return email
    def clean_password(self):
        password = self.cleaned_data['password']
        validate_password(password)
        return password
    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        confirm = cleaned.get('password_confirm')
        if password and confirm and password != confirm:
            self.add_error('password_confirm', 'The passwords do not match.')
        return cleaned
    def save(self):
        email=self.cleaned_data['email']
        # No password until approval; the pending account cannot log in.
        user=User.objects.create_user(username=email, email=email, password=self.cleaned_data['password'], organization_name=self.cleaned_data['organization_name'], organization_description=self.cleaned_data['organization_description'], registration_status='pending', is_active=False)
        return user
class EmailLoginForm(AuthenticationForm):
    username = forms.EmailField(label='Email')
    password = forms.CharField(widget=forms.PasswordInput)

    def clean_username(self):
        # Email addresses are case-insensitive for login in this application.
        return self.cleaned_data['username'].strip().lower()
