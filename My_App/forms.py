from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm, UsernameField


class AccountLoginForm(AuthenticationForm):
    username = UsernameField(
        label="Email or username",
        widget=forms.TextInput(
            attrs={"class": "form-control", "autocomplete": "username", "placeholder": "Email or username"}
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": "current-password", "placeholder": "Password"}
        ),
    )
    remember_me = forms.BooleanField(required=False, initial=True, label="Remember me")

    def clean(self):
        username = self.cleaned_data.get("username")
        if username and "@" in username:
            user_model = get_user_model()
            user = user_model.objects.filter(email__iexact=username).first()
            if user:
                self.cleaned_data["username"] = user.get_username()
        return super().clean()


class AccountRegistrationForm(UserCreationForm):
    first_name = forms.CharField(
        label="Full name",
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Full name"}),
    )
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "Email address"}),
    )

    class Meta:
        model = get_user_model()
        fields = ("username", "first_name", "email", "password1", "password2")
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control", "placeholder": "Username"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].widget.attrs.update({"class": "form-control", "placeholder": "Password"})
        self.fields["password2"].widget.attrs.update({"class": "form-control", "placeholder": "Confirm password"})

