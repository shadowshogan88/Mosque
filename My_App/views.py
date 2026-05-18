import re
from functools import wraps
from html import escape
from pathlib import Path
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.http import Http404, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_POST

from My_App.forms import AccountLoginForm, AccountRegistrationForm
from My_App.models import (
    BlogPost,
    ContactMessage,
    Donation,
    Event,
    MediaFile,
    Page,
    PrayerTime,
    Section,
    SiteSetting,
    UserNotification,
)
from My_App.services.importer import import_all_templates, template_path
from My_App.services.prayer_api import get_daily_prayer_times
from My_App.services.renderer import render_public_html


def home(request):
    return _render_template_page(request, "index.html")


def public_template_page(request, template_path):
    template_file = Path(template_path).name
    if template_file != template_path or not template_file.endswith(".html"):
        raise Http404("Page not found")
    return _render_template_page(request, template_file)


def _render_template_page(request, template_file):
    if not template_path(template_file).exists():
        raise Http404("Page not found")
    page, rendered_html = render_public_html(template_file)
    if page and not page.is_published:
        raise Http404("Page not found")
    rendered_html = _wire_contact_form(rendered_html, request)
    rendered_html = _wire_account_menu(rendered_html, request)
    return render(request, "public/template_page.html", {"page": page, "rendered_html": rendered_html})


class AccountLoginView(LoginView):
    authentication_form = AccountLoginForm
    template_name = "registration/login.html"
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        if not form.cleaned_data.get("remember_me"):
            self.request.session.set_expiry(0)
        return response

    def get_success_url(self):
        redirect_url = self.get_redirect_url()
        if redirect_url:
            return redirect_url
        if self.request.user.is_staff:
            return reverse("admin_dashboard")
        return reverse("user_dashboard")


def register(request):
    if request.user.is_authenticated:
        return redirect("admin_dashboard" if request.user.is_staff else "user_dashboard")
    form = AccountRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        auth_login(request, user)
        messages.success(request, "Account created successfully.")
        return redirect("user_dashboard")
    return render(request, "registration/register.html", {"form": form})


@login_required
@require_POST
def account_logout(request):
    auth_logout(request)
    messages.success(request, "Logged out successfully.")
    return redirect("home")


def admin_required(view_func):
    @wraps(view_func)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            messages.error(request, "You do not have access to the admin dashboard.")
            return redirect("user_dashboard")
        return view_func(request, *args, **kwargs)

    return wrapper


@admin_required
def admin_dashboard(request):
    cards = [
        ("Website CMS", Section.objects.count(), reverse("cms_sections")),
        ("Media Manager", MediaFile.objects.count(), _admin_url(MediaFile)),
        ("Prayer Management", PrayerTime.objects.count(), _admin_url(PrayerTime)),
        ("Event Management", Event.objects.count(), _admin_url(Event)),
        ("Donation Management", Donation.objects.count(), _admin_url(Donation)),
        ("Blog Management", BlogPost.objects.count(), _admin_url(BlogPost)),
        ("User Management", None, "/admin/auth/user/"),
        ("Contact Messages", ContactMessage.objects.filter(is_read=False).count(), _admin_url(ContactMessage)),
        ("SEO Settings", Page.objects.count(), _admin_url(Page)),
        ("Theme Settings", SiteSetting.objects.filter(group="theme").count(), _admin_url(SiteSetting)),
    ]
    return render(request, "dashboard/index.html", {"cards": cards})


@admin_required
def cms_sections(request):
    pages = Page.objects.prefetch_related("sections").order_by("slug")
    return render(request, "dashboard/cms_sections.html", {"pages": pages})


@admin_required
@require_POST
def import_templates(request):
    imported = import_all_templates(force=request.POST.get("force") == "1")
    messages.success(request, f"Imported {len(imported)} template page(s).")
    return redirect("cms_sections")


@login_required
def user_dashboard(request):
    donations = Donation.objects.filter(user=request.user)[:10]
    events = Event.objects.filter(is_published=True)[:6]
    notifications = UserNotification.objects.filter(user=request.user)[:10]
    return render(
        request,
        "account/dashboard.html",
        {
            "donations": donations,
            "events": events,
            "notifications": notifications,
        },
    )


@login_required
def account_profile(request):
    return render(request, "account/profile.html")


@login_required
def account_donations(request):
    donations = Donation.objects.filter(user=request.user)
    return render(request, "account/donations.html", {"donations": donations})


@login_required
def account_notifications(request):
    notifications = UserNotification.objects.filter(user=request.user)
    return render(request, "account/notifications.html", {"notifications": notifications})


@login_required
def account_events(request):
    events = Event.objects.filter(is_published=True)
    return render(request, "account/events.html", {"events": events})


@login_required
def account_settings(request):
    return render(request, "account/settings.html")


@require_POST
def contact_submit(request):
    ContactMessage.objects.create(
        name=(request.POST.get("name") or request.POST.get("Complete Name") or "Website visitor").strip(),
        email=(request.POST.get("email") or request.POST.get("Email Address") or "").strip(),
        phone=(request.POST.get("phone") or request.POST.get("Phone No") or "").strip(),
        subject=request.POST.get("subject", "").strip(),
        message=request.POST.get("message", "").strip() or "No message body provided.",
    )
    messages.success(request, "Message sent.")
    return redirect(request.POST.get("next") or "home")


def prayer_times_api(request):
    data = get_daily_prayer_times(
        lat=request.GET.get("lat"),
        lon=request.GET.get("lon"),
        method=request.GET.get("method"),
        school=request.GET.get("school"),
    )
    return JsonResponse(data)


def _wire_contact_form(rendered_html, request):
    token = get_token(request)

    def replace_form(match):
        tag = match.group(0)
        if "action=" not in tag:
            tag = tag[:-1] + f' action="{reverse("contact_submit")}">'
        hidden = (
            f'<input type="hidden" name="csrfmiddlewaretoken" value="{token}">'
            f'<input type="hidden" name="next" value="{escape(request.path, quote=True)}">'
        )
        return tag + hidden

    rendered_html = re.sub(
        r"<form\b(?=[^>]*id=[\"']contact-form[\"'])(?=[^>]*method=[\"']post[\"'])[^>]*>",
        replace_form,
        rendered_html,
        count=1,
        flags=re.IGNORECASE,
    )
    return re.sub(
        r"<textarea\b(?![^>]*\bname=)([^>]*)></textarea>",
        r'<textarea name="message"\1></textarea>',
        rendered_html,
        count=1,
        flags=re.IGNORECASE,
    )


def _wire_account_menu(rendered_html, request):
    if "data-account-menu-placeholder" not in rendered_html and "header-search-button search-box-outer" not in rendered_html:
        return rendered_html

    account_html = _account_menu_html(request)
    if "data-account-menu-placeholder" in rendered_html:
        rendered_html = rendered_html.replace('<div data-account-menu-placeholder></div>', account_html, 1)
    else:
        rendered_html = re.sub(
            r'<div class="header-search-button search-box-outer">\s*<a href="javascript:void\(0\)" class="search-btn">.*?</a>\s*</div>',
            account_html,
            rendered_html,
            count=1,
            flags=re.IGNORECASE | re.DOTALL,
        )
    if "account-menu-style" in rendered_html:
        return rendered_html
    return rendered_html.replace("</head>", f"{_account_menu_style()}\n</head>", 1)


def _account_menu_html(request):
    icon = (
        '<svg height="22" viewBox="0 0 24 24" width="22" aria-hidden="true" fill="none" '
        'xmlns="http://www.w3.org/2000/svg">'
        '<path d="M20 21a8 8 0 0 0-16 0" stroke="currentColor" stroke-width="1.9" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M12 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10Z" stroke="currentColor" '
        'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    )
    next_query = urlencode({"next": request.get_full_path()})
    login_url = f"{reverse('login')}?{next_query}"
    if not request.user.is_authenticated:
        return (
            '<div class="header-account">'
            f'<a href="{login_url}" class="account-trigger" aria-label="Login">{icon}</a>'
            "</div>"
        )

    user = request.user
    display_name = escape(user.get_full_name() or user.get_username())
    csrf = get_token(request)
    if user.is_staff:
        items = [
            ("Admin Dashboard", reverse("admin_dashboard")),
            ("Website CMS", reverse("cms_sections")),
            ("Users", "/admin/auth/user/"),
            ("Settings", _admin_url(SiteSetting)),
        ]
    else:
        items = [
            ("Dashboard", reverse("user_dashboard")),
            ("Profile", reverse("account_profile")),
            ("Donations", reverse("account_donations")),
        ]
    links = "".join(f'<a href="{url}">{escape(label)}</a>' for label, url in items)
    return (
        '<div class="header-account">'
        f'<button type="button" class="account-trigger account-trigger-button" aria-label="Account menu">'
        f'{icon}</button>'
        '<div class="account-dropdown">'
        f'<div class="account-dropdown-user">{display_name}</div>'
        f"{links}"
        f'<form method="post" action="{reverse("account_logout")}">'
        f'<input type="hidden" name="csrfmiddlewaretoken" value="{csrf}">'
        '<button type="submit">Logout</button>'
        "</form>"
        "</div>"
        "</div>"
    )


def _account_menu_style():
    return """
<style id="account-menu-style">
.header-account{position:relative;margin-left:40px;padding-left:20px;border-left:1px solid #fff;display:flex;align-items:center}.account-trigger{background:transparent;border:0;display:inline-flex!important;align-items:center!important;justify-content:center!important;padding:0!important;line-height:1!important;color:#fff!important;transition:color .2s ease,opacity .2s ease;text-decoration:none}.account-trigger:hover,.account-trigger:focus{color:#fbc50b!important;outline:none}.account-trigger svg{display:block;width:22px;height:22px;fill:none!important;flex:0 0 auto}.account-trigger svg path{fill:none!important}.account-trigger-button{cursor:pointer}.account-dropdown{position:absolute;right:0;top:calc(100% + 14px);min-width:210px;background:#fff;border:1px solid rgba(11,43,38,.12);border-radius:8px;box-shadow:0 18px 45px rgba(15,23,42,.16);padding:10px;opacity:0;visibility:hidden;transform:translateY(8px);transition:opacity .18s ease,transform .18s ease,visibility .18s ease;z-index:50}.header-account:hover .account-dropdown,.header-account:focus-within .account-dropdown{opacity:1;visibility:visible;transform:translateY(0)}.account-dropdown-user{font-weight:800;color:#0b2b26;padding:9px 10px;border-bottom:1px solid #eef0f2;margin-bottom:6px}.account-dropdown a,.account-dropdown button{display:block;width:100%;padding:10px;border:0;background:transparent;color:#17212b;text-align:left;text-decoration:none;font-weight:700;border-radius:6px}.account-dropdown a:hover,.account-dropdown button:hover{background:#f6f7f8;color:#0b2b26}.account-dropdown form{margin:0}header.two .header-account{border-color:#e1e0e0}header.two .account-trigger{color:#000!important}@media(max-width:991px){.header-account{margin-left:22px;padding-left:16px}.account-dropdown{right:auto;left:0}}
</style>"""


def _admin_url(model):
    try:
        return reverse(f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist")
    except NoReverseMatch:
        return "/admin/"
