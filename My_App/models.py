from django.conf import settings
from django.db import models
from django.urls import reverse


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SiteSetting(TimeStampedModel):
    key = models.SlugField(max_length=120, unique=True)
    group = models.CharField(max_length=60, default="general")
    label = models.CharField(max_length=160)
    value = models.TextField(blank=True)
    is_public = models.BooleanField(default=True)

    class Meta:
        ordering = ["group", "key"]

    def __str__(self):
        return self.label or self.key

    @classmethod
    def get_value(cls, key, default=""):
        setting = cls.objects.filter(key=key, is_public=True).first()
        return setting.value if setting and setting.value else default


class MediaFile(TimeStampedModel):
    title = models.CharField(max_length=180)
    file = models.FileField(upload_to="cms/%Y/%m/", blank=True)
    template_path = models.CharField(
        max_length=255,
        blank=True,
        help_text="Original template asset path, for example assets/img/logo.png.",
    )
    alt_text = models.CharField(max_length=180, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return self.title

    @property
    def url(self):
        if self.file:
            return self.file.url
        if self.template_path:
            return self.template_path
        return ""


class Page(TimeStampedModel):
    slug = models.SlugField(max_length=120, unique=True)
    title = models.CharField(max_length=180)
    template_file = models.CharField(max_length=180, default="index.html")
    meta_title = models.CharField(max_length=180, blank=True)
    meta_description = models.TextField(blank=True)
    is_published = models.BooleanField(default=True)

    class Meta:
        ordering = ["slug"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        if self.slug == "home":
            return reverse("home")
        return reverse("public_template_page", kwargs={"template_path": self.template_file})


class Section(TimeStampedModel):
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="sections")
    key = models.SlugField(max_length=140)
    name = models.CharField(max_length=180)
    tag_name = models.CharField(max_length=30, default="section")
    source_id = models.CharField(max_length=120, blank=True)
    source_class = models.CharField(max_length=255, blank=True)
    source_index = models.PositiveIntegerField(default=0)
    position = models.PositiveIntegerField(default=0)
    is_visible = models.BooleanField(default=True)
    style = models.JSONField(default=dict, blank=True)
    demo_content = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["page", "position", "source_index"]
        constraints = [
            models.UniqueConstraint(fields=["page", "key"], name="unique_section_key_per_page")
        ]
        indexes = [
            models.Index(fields=["page", "position"]),
            models.Index(fields=["page", "key"]),
        ]

    def __str__(self):
        return f"{self.page}: {self.name}"


class SectionItem(TimeStampedModel):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    BUTTON = "button"
    LINK = "link"
    IMAGE = "image"
    BACKGROUND_IMAGE = "background_image"
    TEXT = "text"

    ITEM_TYPES = [
        (HEADING, "Heading"),
        (PARAGRAPH, "Paragraph"),
        (BUTTON, "Button"),
        (LINK, "Link"),
        (IMAGE, "Image"),
        (BACKGROUND_IMAGE, "Background image"),
        (TEXT, "Text"),
    ]

    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="items")
    key = models.SlugField(max_length=140)
    item_type = models.CharField(max_length=30, choices=ITEM_TYPES, default=TEXT)
    label = models.CharField(max_length=180)
    selector = models.CharField(max_length=255, blank=True)
    demo_content = models.TextField(blank=True)
    content = models.TextField(
        blank=True,
        help_text="Admin override. Leave empty to use imported template demo content.",
    )
    demo_url = models.CharField(max_length=255, blank=True)
    url = models.CharField(max_length=255, blank=True)
    media = models.ForeignKey(MediaFile, null=True, blank=True, on_delete=models.SET_NULL)
    metadata = models.JSONField(default=dict, blank=True)
    position = models.PositiveIntegerField(default=0)
    is_visible = models.BooleanField(default=True)

    class Meta:
        ordering = ["section", "position"]
        constraints = [
            models.UniqueConstraint(fields=["section", "key"], name="unique_item_key_per_section")
        ]
        indexes = [
            models.Index(fields=["section", "position"]),
            models.Index(fields=["item_type"]),
        ]

    def __str__(self):
        return f"{self.section.key}: {self.label}"

    @property
    def effective_content(self):
        if self.media_id and self.media:
            return self.media.url
        return self.content or self.demo_content

    @property
    def effective_url(self):
        return self.url or self.demo_url


class PrayerTime(TimeStampedModel):
    name = models.CharField(max_length=80)
    time = models.TimeField()
    iqamah_time = models.TimeField(null=True, blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "time"]

    def __str__(self):
        return self.name


class Event(TimeStampedModel):
    title = models.CharField(max_length=180)
    slug = models.SlugField(max_length=180, unique=True)
    description = models.TextField(blank=True)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField(null=True, blank=True)
    image = models.ForeignKey(MediaFile, null=True, blank=True, on_delete=models.SET_NULL)
    is_published = models.BooleanField(default=True)

    class Meta:
        ordering = ["start_at"]

    def __str__(self):
        return self.title


class BlogPost(TimeStampedModel):
    title = models.CharField(max_length=180)
    slug = models.SlugField(max_length=180, unique=True)
    excerpt = models.TextField(blank=True)
    body = models.TextField(blank=True)
    image = models.ForeignKey(MediaFile, null=True, blank=True, on_delete=models.SET_NULL)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    is_published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-published_at", "-created_at"]

    def __str__(self):
        return self.title


class Donation(TimeStampedModel):
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"

    STATUSES = [
        (PENDING, "Pending"),
        (PAID, "Paid"),
        (FAILED, "Failed"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    donor_name = models.CharField(max_length=180, blank=True)
    email = models.EmailField(blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=10, default="USD")
    status = models.CharField(max_length=20, choices=STATUSES, default=PENDING)
    transaction_id = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.amount} {self.currency}"


class ContactMessage(TimeStampedModel):
    name = models.CharField(max_length=180)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=60, blank=True)
    subject = models.CharField(max_length=180, blank=True)
    message = models.TextField()
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.subject or self.name


class UserNotification(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=180)
    message = models.TextField(blank=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title
