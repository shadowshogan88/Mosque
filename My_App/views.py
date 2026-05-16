import re
from html import escape
from pathlib import Path

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_POST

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
    return render(request, "public/template_page.html", {"page": page, "rendered_html": rendered_html})


@staff_member_required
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


@staff_member_required
def cms_sections(request):
    pages = Page.objects.prefetch_related("sections").order_by("slug")
    return render(request, "dashboard/cms_sections.html", {"pages": pages})


@staff_member_required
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


def _admin_url(model):
    try:
        return reverse(f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist")
    except NoReverseMatch:
        return "/admin/"
