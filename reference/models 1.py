from django.db import models
# from django.contrib.postgres.fields import JSONField
from django.contrib.postgres.fields import ArrayField
from django.utils import timezone

# Create your models here.


class Priority(models.IntegerChoices):
    """GMB COLLECTOR (2026-12-09): order of work for keywords and locations (gmb_collector)."""
    LOW = 1, 'Low'
    NORMAL = 2, 'Normal'
    HIGH = 3, 'High'


class GmbScrapingData(models.Model):
    business_name = models.CharField(max_length=255, blank=True, null=True)
    domain = models.CharField(max_length=255, unique=True)
    phone = models.CharField(max_length=255, blank=True, null=True)
    rating = models.CharField(max_length=255, blank=True, null=True)
    rating_number = models.CharField(max_length=255, blank=True, null=True)
    search_query = models.CharField(max_length=255, blank=True, null=True)
    country = models.CharField(max_length=255, blank=True, null=True)
    state = models.CharField(max_length=255, blank=True, null=True)
    city = models.CharField(max_length=255, blank=True, null=True)
    pincode = models.CharField(max_length=255, blank=True, null=True)
    search_input = models.CharField(max_length=255, blank=True, null=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    emails = ArrayField(models.CharField(max_length=100), blank=True, null=True)
    email_checking_status = models.CharField(max_length=255, blank=True, null=True)
    email_find_at = models.DateTimeField(blank=True, null=True)
    apollo_status = models.CharField(max_length=255, blank=True, null=True)
    # GMB COLLECTOR (2026-12-09): the page an email was found on, and until when
    # a collector machine holds the website while it looks for emails (one
    # machine per website at a time).
    email_source_url = models.TextField(blank=True, null=True)
    email_lease_until = models.DateTimeField(blank=True, null=True)
    # ORGANISATION TYPE (2026-12-15, `maps_scraper_full 3.py`): what kind of organisation runs the
    # website (gmb_collector.models.ORG_TYPES), as a collector decided it while looking for emails
    # (the site's text, name, category, domain), with how sure (high/medium/low; staff = set by
    # hand, never overwritten) and why; and the ABN the site shows. db_default: rows are inserted
    # with plain SQL.
    org_type = models.CharField(max_length=16, blank=True, default='', db_default='')
    org_type_confidence = models.CharField(max_length=8, blank=True, default='', db_default='')
    org_type_evidence = models.CharField(max_length=500, blank=True, default='', db_default='')
    abn = models.CharField(max_length=20, blank=True, default='', db_default='')
    # UPDATE RECORDS (2026-12-16): when anything about the business was last saved (found, emails
    # checked, read again by a collector's update, edited by staff), and whether its website
    # answered the last time a collector updated it: live, down, or '' (not looked at yet), with
    # the HTTP status and the address it ended up at (another site = it moved).
    updated_at = models.DateTimeField(blank=True, null=True)
    website_status = models.CharField(max_length=8, blank=True, default='', db_default='')
    website_http_status = models.PositiveSmallIntegerField(blank=True, null=True)
    website_final_url = models.TextField(blank=True, default='', db_default='')
    website_checked_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        indexes = [
            # GMB COLLECTOR (2026-12-10): the websites nobody has checked for
            # emails yet, newest first -- what collectors (gmb_collector/emails.py)
            # and the server's finder take next. Checked sites drop out of it.
            models.Index(fields=['-uploaded_at', '-id'], name='email_extr_gmb_unchecked',
                         condition=models.Q(email_checking_status__isnull=True)),
        ]

    def __str__(self):
        return self.domain


class Location(models.Model):
    country = models.CharField(max_length=255)
    state = models.CharField(max_length=255)
    city = models.CharField(max_length=255)
    pincode = models.CharField(max_length=255)
    # The area a city sits in (GeoNames admin_name2: a council, county or
    # district). Optional, shown and searched only; not part of the unique key.
    district = models.CharField(max_length=255, blank=True, default='', db_default='')
    # Centre point the Google Maps scraper (GMB_SCRAPER_MODE=maps) searches
    # around. Optional: the legacy scraper only uses city and pincode.
    latitude = models.FloatField(blank=True, null=True)
    longitude = models.FloatField(blank=True, null=True)
    # GMB COLLECTOR (2026-12-09): collectors take High locations first; a whole
    # state or country is set by setting all its locations. db_default, so rows
    # inserted by code that predates the column still get Normal.
    priority = models.PositiveSmallIntegerField(
        choices=Priority.choices, default=Priority.NORMAL, db_default=Priority.NORMAL)

    class Meta:
        constraints = [
            # One row per place: uploads skip rows already stored, and the
            # collectors' tasks (one per keyword x location) stay unique.
            models.UniqueConstraint(fields=['country', 'state', 'city', 'pincode'],
                                    name='email_extr_location_uniq'),
        ]
        indexes = [
            models.Index(fields=['country', 'state'], name='email_extr_loc_country_state'),
            # The collectors' nearby-search checks filter on a box of coordinates.
            models.Index(fields=['latitude', 'longitude'], name='email_extr_loc_lat_lng'),
            # The order collectors take locations in (gmb_collector/work.py
            # _candidates): reading it from an index lets a claim stop at the
            # first open tasks instead of sorting all of them.
            models.Index(fields=['-priority', 'state', 'pincode', 'city'], name='email_extr_loc_queue'),
        ]

    def __str__(self):
        return self.city

class TaskTracker(models.Model):
    task_token = models.CharField(max_length=128, blank=True, null=True)
    task_id = models.CharField(max_length=128, blank=True, null=True)
    task_status = models.CharField(max_length=128, blank=True, null=True)
    task_start_time = models.DateTimeField(default=timezone.now)
    task_args = models.JSONField(blank=True, null=True)
    task_real_time = ArrayField(models.CharField(max_length=100), blank=True, null=True)
    task_total_count = models.IntegerField(default=0, blank=True, null=True)
    task_done_count = models.IntegerField(default=0, blank=True, null=True)
    task_end_time = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return self.task_id


class Organization(models.Model):
    id = models.CharField(max_length=50, primary_key=True)
    name = models.CharField(max_length=200, blank=True, null=True)
    website_url = models.URLField(blank=True, null=True)
    blog_url = models.URLField(blank=True, null=True)
    angellist_url = models.URLField(blank=True, null=True)
    linkedin_url = models.URLField(blank=True, null=True)
    twitter_url = models.URLField(blank=True, null=True)
    facebook_url = models.URLField(blank=True, null=True)
    primary_phone = models.JSONField(blank=True, null=True)
    languages = ArrayField(models.CharField(max_length=50), blank=True, null=True)
    alexa_ranking = models.PositiveIntegerField(blank=True, null=True)
    phone = models.CharField(max_length=20, blank=True, null=True)
    linkedin_uid = models.CharField(max_length=50, blank=True, null=True)
    founded_year = models.PositiveIntegerField(blank=True, null=True)
    publicly_traded_symbol = models.CharField(max_length=20, blank=True, null=True)
    publicly_traded_exchange = models.CharField(max_length=20, blank=True, null=True)
    logo_url = models.URLField(blank=True, null=True)
    crunchbase_url = models.URLField(blank=True, null=True)
    primary_domain = models.CharField(max_length=100, blank=True, null=True, unique=True)
    sanitized_phone = models.CharField(max_length=20, blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return self.name


class People(models.Model):
    id = models.CharField(max_length=50, primary_key=True)
    first_name = models.CharField(max_length=50, blank=True, null=True)
    last_name = models.CharField(max_length=50, blank=True, null=True)
    name = models.CharField(max_length=100, blank=True, null=True)
    linkedin_url = models.URLField(blank=True, null=True)
    title = models.CharField(max_length=200, blank=True, null=True)
    email_status = models.CharField(max_length=20, blank=True, null=True)
    photo_url = models.URLField(blank=True, null=True)
    twitter_url = models.URLField(blank=True, null=True)
    github_url = models.URLField(blank=True, null=True)
    facebook_url = models.URLField(blank=True, null=True)
    extrapolated_email_confidence = models.CharField(
        max_length=20, blank=True, null=True)
    headline = models.CharField(max_length=200, blank=True, null=True)
    email = models.EmailField(blank=True, null=True, unique=True)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)
    gmb_scraping_data = models.ForeignKey(
        GmbScrapingData, on_delete=models.SET_NULL, blank=True, null=True)
    state = models.CharField(max_length=50, blank=True, null=True)
    city = models.CharField(max_length=50, blank=True, null=True)
    country = models.CharField(max_length=50, blank=True, null=True)
    phone_numbers = models.JSONField(blank=True, null=True)
    intent_strength = models.CharField(max_length=20, blank=True, null=True)
    show_intent = models.BooleanField(default=False)
    revealed_for_current_team = models.BooleanField(default=False)
    departments = ArrayField(models.CharField(max_length=50), blank=True, null=True)
    subdepartments = ArrayField(models.CharField(max_length=50), blank=True, null=True)
    functions = ArrayField(models.CharField(max_length=50), blank=True, null=True)
    seniority = models.CharField(max_length=50, blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return self.name
