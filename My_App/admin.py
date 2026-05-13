from django.contrib import admin

from My_App.models import (
    BlogPost,
    ContactMessage,
    Donation,
    Event,
    MediaFile,
    Page,
    PrayerTime,
    Section,
    SectionItem,
    SiteSetting,
    UserNotification,
)


admin.site.site_header = "Mosque Management Admin"
admin.site.site_title = "Mosque CMS"
admin.site.index_title = "Dashboard"


@admin.register(SiteSetting)
class SiteSettingAdmin(admin.ModelAdmin):
    list_display = ("key", "group", "label", "is_public", "updated_at")
    list_filter = ("group", "is_public")
    search_fields = ("key", "label", "value")


@admin.register(MediaFile)
class MediaFileAdmin(admin.ModelAdmin):
    list_display = ("title", "template_path", "is_active", "updated_at")
    list_filter = ("is_active",)
    search_fields = ("title", "template_path", "alt_text")


class SectionItemInline(admin.TabularInline):
    model = SectionItem
    extra = 0
    fields = (
        "position",
        "item_type",
        "label",
        "content",
        "url",
        "media",
        "is_visible",
    )
    readonly_fields = ()


class SectionInline(admin.TabularInline):
    model = Section
    extra = 0
    fields = ("position", "key", "name", "tag_name", "is_visible")
    readonly_fields = ("key", "tag_name")


@admin.register(Page)
class PageAdmin(admin.ModelAdmin):
    list_display = ("title", "slug", "template_file", "is_published", "updated_at")
    list_filter = ("is_published",)
    search_fields = ("title", "slug", "template_file", "meta_title")
    prepopulated_fields = {"slug": ("title",)}
    inlines = [SectionInline]


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ("name", "key", "page", "position", "is_visible", "updated_at")
    list_filter = ("page", "tag_name", "is_visible")
    search_fields = ("name", "key", "source_id", "source_class")
    inlines = [SectionItemInline]


@admin.register(SectionItem)
class SectionItemAdmin(admin.ModelAdmin):
    list_display = ("label", "item_type", "section", "position", "is_visible", "updated_at")
    list_filter = ("item_type", "is_visible", "section__page")
    search_fields = ("label", "content", "demo_content", "url", "demo_url")


@admin.register(PrayerTime)
class PrayerTimeAdmin(admin.ModelAdmin):
    list_display = ("name", "time", "iqamah_time", "display_order", "is_active")
    list_filter = ("is_active",)
    ordering = ("display_order", "time")


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("title", "start_at", "end_at", "is_published")
    list_filter = ("is_published", "start_at")
    search_fields = ("title", "description")
    prepopulated_fields = {"slug": ("title",)}


@admin.register(BlogPost)
class BlogPostAdmin(admin.ModelAdmin):
    list_display = ("title", "author", "is_published", "published_at")
    list_filter = ("is_published", "published_at")
    search_fields = ("title", "excerpt", "body")
    prepopulated_fields = {"slug": ("title",)}


@admin.register(Donation)
class DonationAdmin(admin.ModelAdmin):
    list_display = ("donor_name", "email", "amount", "currency", "status", "created_at")
    list_filter = ("status", "currency")
    search_fields = ("donor_name", "email", "transaction_id")


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "subject", "is_read", "created_at")
    list_filter = ("is_read", "created_at")
    search_fields = ("name", "email", "phone", "subject", "message")


@admin.register(UserNotification)
class UserNotificationAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "is_read", "created_at")
    list_filter = ("is_read", "created_at")
    search_fields = ("title", "message", "user__username")
