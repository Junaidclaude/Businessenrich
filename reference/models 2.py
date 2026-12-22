"""GMB COLLECTOR (2026-12-09): the work list and results of the desktop collectors.

People run the GMB Collector app on their own computers. Each copy takes
keyword x location tasks from here, searches Google Maps on that computer and
sends the listings back (docs/gmb-collector/PROPOSAL.md).

The existing tables stay what the staff pages read: email_extractor.Location
(where to search) and email_extractor.GmbScrapingData (one row per website
domain, which the email finder, Apollo and the Businesses page work from).
These models point at them; nothing in email_extractor points back here.
"""
from django.conf import settings
from django.db import models
from django.db.models import F, Q, Value
from django.db.models.functions import Coalesce, Lower
from django.utils import timezone

from email_extractor.models import Priority

from .social import PLATFORMS as SOCIAL_PLATFORMS

# Sites that host many businesses. A listing whose website is on one of these
# keeps its link but gets no website row of its own (see results.py).
SHARED_DOMAINS = (
    # Social and link pages
    'facebook.com', 'fb.com', 'fb.me', 'instagram.com', 'linktr.ee', 'linkedin.com',
    'twitter.com', 'x.com', 'youtube.com', 'youtu.be', 'tiktok.com', 'pinterest.com',
    'wa.me', 'whatsapp.com', 'bit.ly', 'g.page', 'goo.gl',
    # Directories and marketplaces
    'yelp.com', 'yelp.com.au', 'yellowpages.com.au', 'truelocal.com.au', 'hotfrog.com.au',
    'localsearch.com.au', 'oneflare.com.au', 'hipages.com.au', 'serviceseeking.com.au',
    'airtasker.com', 'womo.com.au', 'gumtree.com.au', 'tripadvisor.com', 'tripadvisor.com.au',
    'realestate.com.au', 'domain.com.au',
    # Booking pages and health directories
    'hotdoc.com.au', 'healthengine.com.au', 'healthshare.com.au', 'psychologytoday.com',
    'healthdirect.gov.au', 'calendly.com', 'fresha.com', 'mindbodyonline.com', 'gettimely.com',
    'squareup.com', 'opentable.com', 'opentable.com.au', 'quandoo.com.au', 'booking.com',
    # Food delivery
    'ubereats.com', 'doordash.com', 'menulog.com.au',
)


def default_shared_domains():
    return list(SHARED_DOMAINS)


# KEYWORD GROUPS (2026-12-16): keywords sit in a tree of groups kept in the Keyword table itself
# (Keyword.parent). What a record is comes from its type's code (KeywordType): only KEYWORD
# records are searched, every other type is a group. Code goes by the code, never by the display
# name. A group sits only inside a group of an earlier type (a smaller position), so the types
# are the levels: for now INDUSTRY and KEYWORD only (Industry > keyword); adding a type adds a
# level without any other change.
KEYWORD = 'KEYWORD'
MAX_DEPTH = 12          # levels from the top to the deepest keyword; a guard, not a design limit


class KeywordType(models.Model):
    """What a Keyword record is: KEYWORD (searched on Google Maps) or a group type such as
    INDUSTRY. The code never changes once made; the name may be edited."""
    code = models.CharField(max_length=32, primary_key=True)
    name = models.CharField(max_length=64)
    # The level: outermost first. A group goes only inside a group of a smaller position.
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ('position', 'code')

    def __str__(self):
        return self.name

    @property
    def is_group(self):
        return self.code != KEYWORD


class KeywordQuerySet(models.QuerySet):
    def searchable(self):
        """The records searched on Google Maps (tasks, claims, the system scrape)."""
        return self.filter(kind_id=KEYWORD)

    def groups(self):
        return self.exclude(kind_id=KEYWORD)


class Keyword(models.Model):
    """What to search Google Maps for, or a group of them (kind, parent).

    Keywords are stored in lower case (normalise()); group names keep their case."""
    text = models.CharField(max_length=255)
    kind = models.ForeignKey(KeywordType, on_delete=models.PROTECT, default=KEYWORD, db_default=KEYWORD,
                             related_name='+')
    # The group this record sits in; none = the top level. A keyword never holds other records.
    parent = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='children')
    priority = models.PositiveSmallIntegerField(choices=Priority.choices, default=Priority.NORMAL)
    # Paused keywords keep their tasks but are never handed out. Tasks are made only for
    # active keywords (an imported list starts paused); resuming makes the missing ones.
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    objects = KeywordQuerySet.as_manager()

    class Meta:
        constraints = [
            # A search term once among the keywords; a group name once among its siblings.
            models.UniqueConstraint(Lower('text'), condition=Q(kind=KEYWORD), name='gmb_keyword_text_ci_uniq'),
            models.UniqueConstraint(Lower('text'), Coalesce('parent', Value(0)), condition=~Q(kind=KEYWORD),
                                    name='gmb_keyword_group_ci_uniq'),
            models.CheckConstraint(condition=~Q(parent=F('id')), name='gmb_keyword_not_own_parent'),
        ]

    def __str__(self):
        return self.text

    @property
    def is_group(self):
        return self.kind_id != KEYWORD

    @staticmethod
    def normalise(text):
        """'  Mental   Health ' -> 'mental health' (the old scraper stored queries lower case)."""
        return ' '.join(str(text or '').split()).lower()

    @staticmethod
    def normalise_name(text):
        """A group's name: spaces tidied, case kept ('Maintenance and Repair')."""
        return ' '.join(str(text or '').split())

    @classmethod
    def clean_text(cls, text, kind):
        return cls.normalise(text) if kind == KEYWORD else cls.normalise_name(text)


class Collector(models.Model):
    """One installed copy of the GMB Collector app, signed in with its own key."""

    class State(models.TextChoices):
        IDLE = 'idle', 'Idle'
        COLLECTING = 'collecting', 'Collecting'
        RESTING = 'resting', 'Resting'
        BLOCKED = 'blocked', 'Blocked by Google'
        PAUSED = 'paused', 'Paused'

    name = models.CharField(max_length=100)
    # The key is shown once when it is made; only its SHA-256 is kept (keys.py).
    key_prefix = models.CharField(max_length=16)
    key_hash = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    # Staff can pause one machine: it finishes its search and takes no more.
    paused = models.BooleanField(default=False)

    # Reported by the machine (heartbeats).
    last_seen_at = models.DateTimeField(null=True, blank=True)
    app_version = models.CharField(max_length=32, blank=True, default='')
    machine_info = models.JSONField(default=dict, blank=True)
    public_ip = models.GenericIPAddressField(null=True, blank=True)
    state = models.CharField(max_length=12, choices=State.choices, default=State.IDLE)
    status_text = models.CharField(max_length=255, blank=True, default='')
    # Set when Google showed this machine its captcha page; no tasks until then.
    blocked_until = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.name


class Task(models.Model):
    """One keyword searched at one location: a row of the coverage list.

    Waiting -> Collecting (a machine holds it, with a claim token and a lease
    it keeps renewing) -> Done, or back to Waiting / on to Failed. Waiting
    tasks next to a Done search of the same keyword become Covered (work.py).
    """

    class Status(models.TextChoices):
        WAITING = 'waiting', 'Waiting'
        COLLECTING = 'collecting', 'Collecting'
        DONE = 'done', 'Done'
        COVERED = 'covered', 'Covered'
        FAILED = 'failed', 'Failed'

    # No index of its own: the unique (keyword, location) index serves it. A
    # keyword's tasks number one per location, and each index costs every insert.
    keyword = models.ForeignKey(Keyword, on_delete=models.CASCADE, related_name='tasks',
                                db_index=False)
    location = models.ForeignKey('email_extractor.Location', on_delete=models.CASCADE,
                                 related_name='gmb_tasks')
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.WAITING)
    # Staff asked for this one to be searched even though a search nearby covers it.
    forced = models.BooleanField(default=False)

    # The machine collecting it now, or the one that last did. Indexed by
    # (collector, status) below.
    collector = models.ForeignKey(Collector, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='tasks', db_index=False)
    # New at every claim; every later call about the task must quote it, so a
    # machine that lost the task (its lease ran out and another took it over)
    # can no longer change it.
    claim_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    # What the search returned.
    listings = models.PositiveIntegerField(null=True, blank=True)
    places_new = models.PositiveIntegerField(null=True, blank=True)
    websites_new = models.PositiveIntegerField(null=True, blank=True)
    # Google's list was full (it stops at about 120): there were more businesses
    # than it showed, so this search covers a smaller area.
    full_list = models.BooleanField(default=False)
    cover_km = models.FloatField(null=True, blank=True)

    # For Covered tasks: the Done search that covers it, and how far away it is.
    covered_by = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='covering')
    covered_km = models.FloatField(null=True, blank=True)

    error_kind = models.CharField(max_length=20, blank=True, default='')
    last_error = models.TextField(blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['keyword', 'location'], name='gmb_task_keyword_location_uniq'),
        ]
        indexes = [
            models.Index(fields=['keyword', 'status'], name='gmb_task_keyword_status'),
            models.Index(fields=['status', 'lease_until'], name='gmb_task_status_lease'),
            models.Index(fields=['collector', 'status'], name='gmb_task_collector_status'),
            # Only the tasks still to do: a claim walks locations in queue order
            # and looks up each one's open tasks here, so finished work costs
            # it nothing. The condition must match work.OPEN_SQL.
            models.Index(fields=['location', 'keyword'], name='gmb_task_open',
                         condition=models.Q(status__in=['waiting', 'collecting'])),
            # Each machine's numbers since a time (the Collectors page). Only
            # finished searches are in it, so making tasks costs it nothing.
            models.Index(fields=['finished_at'], name='gmb_task_finished',
                         condition=models.Q(finished_at__isnull=False)),
        ]

    def __str__(self):
        return f'{self.keyword_id} @ {self.location_id} ({self.status})'


class PriorityLocation(models.Model):
    """KEYWORD PRIORITY LOCATIONS (2026-12-14), asked for: a location on one keyword's own priority
    list. Collectors take a keyword's listed locations before its other locations (work.claim_next:
    keyword priority still comes first, then the lists, then location priority and the queue), so
    two keywords can each have their own set of places to search first. Other keywords are not
    affected."""
    # No index of its own: the unique (keyword, location) index serves it.
    keyword = models.ForeignKey(Keyword, on_delete=models.CASCADE, related_name='priority_locations',
                                db_index=False)
    location = models.ForeignKey('email_extractor.Location', on_delete=models.CASCADE,
                                 related_name='gmb_priority_for')
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                 null=True, blank=True, related_name='+')
    added_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['keyword', 'location'], name='gmb_priority_location_uniq'),
        ]

    def __str__(self):
        return f'{self.keyword_id} first at {self.location_id}'


class Place(models.Model):
    """One Google Maps listing, with or without a website. Stored once, whoever finds it."""
    # Google's id for the listing, from its link (the 0x...:0x... part).
    place_key = models.CharField(max_length=255, unique=True)
    name = models.CharField(max_length=255, blank=True, default='')
    phone = models.CharField(max_length=64, blank=True, default='')
    category = models.CharField(max_length=255, blank=True, default='')
    address = models.CharField(max_length=500, blank=True, default='')
    rating = models.FloatField(null=True, blank=True)
    reviews = models.PositiveIntegerField(null=True, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    maps_url = models.TextField(blank=True, default='')
    website_url = models.TextField(blank=True, default='')
    domain = models.CharField(max_length=255, blank=True, default='', db_index=True)
    # The website row for its domain. None without a website, or when the
    # domain is a shared one (CollectorSettings.shared_domains).
    website = models.ForeignKey('email_extractor.GmbScrapingData', on_delete=models.SET_NULL,
                                null=True, blank=True, related_name='gmb_places')
    first_task = models.ForeignKey(Task, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='first_places')
    first_found_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    # FULL DETAILS (2026-12-15), asked for with `maps_scraper_full 2.py`: what only the business's own
    # Maps page shows, read when a collector opens it (CollectorSettings.open_detail_pages). The page's
    # category and address then replace the shorter ones on the list card. db_default, because
    # results.py writes places with plain SQL.
    price_level = models.CharField(max_length=64, blank=True, default='', db_default='')
    # One line per day, Monday first: "Monday: 9 am-5 pm | Tuesday: ...".
    hours = models.TextField(blank=True, default='', db_default='')
    # The About tab, one line per heading: "Accessibility: Wheelchair-accessible entrance; ...".
    about = models.TextField(blank=True, default='', db_default='')
    plus_code = models.CharField(max_length=128, blank=True, default='', db_default='')
    # '' = only the list card was read; ok = the page gave its category and address; partial = the
    # page opened but showed less; failed = the page did not open (tried again by the next search).
    details_status = models.CharField(max_length=10, blank=True, default='', db_default='')
    details_at = models.DateTimeField(null=True, blank=True)
    # CLICK EACH CARD (2026-12-15, `maps_scraper_full 3.py`): the full address's suburb, state and
    # postcode (worked out here from an Australian address; empty when it is not one), and
    # "Permanently closed" / "Temporarily closed" ('' when open), from the business panel.
    suburb = models.CharField(max_length=255, blank=True, default='', db_default='')
    address_state = models.CharField(max_length=16, blank=True, default='', db_default='')
    address_postcode = models.CharField(max_length=16, blank=True, default='', db_default='')
    business_status = models.CharField(max_length=32, blank=True, default='', db_default='')
    # The collector's guess at the organisation from the listing alone (name, category, website
    # domain): ORG_TYPES. The website's own check (GmbScrapingData.org_type) reads its text too.
    org_type = models.CharField(max_length=16, blank=True, default='', db_default='')
    org_type_confidence = models.CharField(max_length=8, blank=True, default='', db_default='')
    org_type_evidence = models.CharField(max_length=500, blank=True, default='', db_default='')

    def __str__(self):
        return self.name or self.place_key


# What kind of organisation a business is (the collector app's orgtype.py), and how sure it is.
ORG_TYPES = ('nonprofit', 'government', 'private', 'individual', 'education', 'unknown')
ORG_CONFIDENCES = ('high', 'medium', 'low', 'staff')


class PlaceKeyword(models.Model):
    """A keyword whose search found the place (every keyword, not only the first)."""
    place = models.ForeignKey(Place, on_delete=models.CASCADE, related_name='keyword_links')
    keyword = models.ForeignKey(Keyword, on_delete=models.CASCADE, related_name='place_links')
    task = models.ForeignKey(Task, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='place_links')
    distance_km = models.FloatField(null=True, blank=True)
    position = models.PositiveIntegerField(null=True, blank=True)
    found_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['place', 'keyword'], name='gmb_place_keyword_uniq'),
        ]


class RefreshJob(models.Model):
    """UPDATE RECORDS (2026-12-16): businesses already saved, picked in a collector app (by date found
    or updated, keyword or industry, place, category, email or website state ...) to be read again:
    their Google listing (full address, hours, phone, website, rating, open or closed) and their
    website (up or down, emails, organisation type). Collectors work through its items a few at a
    time, each held for a while (RefreshItem.lease_until), as they do search tasks (refresh.py)."""

    class State(models.TextChoices):
        OPEN = 'open', 'Open'
        DONE = 'done', 'Done'
        CANCELLED = 'cancelled', 'Cancelled'

    label = models.CharField(max_length=255, blank=True, default='')       # what was picked, for people
    filters = models.JSONField(default=dict, blank=True)
    read_listing = models.BooleanField(default=True)
    check_website = models.BooleanField(default=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.OPEN, db_index=True)
    created_by = models.ForeignKey(Collector, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    total = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.label or f'Update {self.pk}'


class RefreshItem(models.Model):
    """One business of a RefreshJob."""

    class State(models.TextChoices):
        WAITING = 'waiting', 'Waiting'
        WORKING = 'working', 'Working'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    job = models.ForeignKey(RefreshJob, on_delete=models.CASCADE, related_name='items')
    website = models.ForeignKey('email_extractor.GmbScrapingData', on_delete=models.CASCADE, related_name='+')
    state = models.CharField(max_length=10, choices=State.choices, default=State.WAITING)
    collector = models.ForeignKey(Collector, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    lease_until = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    finished_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True, default='')      # what changed, or why it failed

    class Meta:
        constraints = [models.UniqueConstraint(fields=['job', 'website'], name='gmb_refresh_item_uniq')]
        indexes = [models.Index(fields=['job', 'state'], name='gmb_refresh_item_state')]


class SocialProfile(models.Model):
    """SOCIAL PROFILES (2026-12-21, collector app 1.8.0): the social-media profiles a business's website
    links to (Facebook, Instagram, LinkedIn, X, YouTube, TikTok ... social.PLATFORMS), found by the
    collectors in the pages they read for emails. One row per profile per business: the platform and
    the profile's handle there (social.profile: lower case, so one profile written several ways is one
    row), its canonical address, the page that linked to it, when it was first and last seen. Searched
    by platform (+ handle), by business, and by address."""
    business = models.ForeignKey('email_extractor.GmbScrapingData', on_delete=models.CASCADE,
                                 related_name='social_profiles')
    platform = models.CharField(max_length=16, choices=list(SOCIAL_PLATFORMS.items()))
    handle = models.CharField(max_length=255)
    url = models.CharField(max_length=500)
    source_url = models.TextField(blank=True, default='', db_default='')
    found_at = models.DateTimeField(default=timezone.now)
    seen_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['business', 'platform', 'handle'],
                                               name='gmb_social_profile_uniq')]
        indexes = [models.Index(fields=['platform', 'handle'], name='gmb_social_platform_handle'),
                   models.Index(fields=['url'], name='gmb_social_url')]

    def __str__(self):
        return self.url


class CollectorSettings(models.Model):
    """One row (pk=1): the rules every collector follows. Defaults are the script's."""
    zoom = models.PositiveSmallIntegerField(default=12)
    # A Done search covers Waiting tasks of its keyword within this distance...
    cover_km = models.FloatField(default=15)
    # ...or only this far when Google's list was full (at least full_list_at listings).
    full_list_cover_km = models.FloatField(default=3)
    full_list_at = models.PositiveIntegerField(default=100)
    max_listings = models.PositiveIntegerField(default=300)
    open_page_if_missing = models.BooleanField(default=False)
    # FULL DETAILS (2026-12-15): open the page of every business a search finds that the app does not
    # hold the details of yet, for its hours, About tab, price, plus code and full category. About
    # 4-8 seconds a business. Collector app 1.1.0 and later.
    open_detail_pages = models.BooleanField(default=True)
    batch_min = models.PositiveSmallIntegerField(default=10)
    batch_max = models.PositiveSmallIntegerField(default=12)
    rest_minutes = models.PositiveSmallIntegerField(default=8)
    emails_enabled = models.BooleanField(default=True)
    email_workers = models.PositiveSmallIntegerField(default=9)
    # Pages read after the homepage: contact, about, team, privacy, the sitemap's... (8 since 2026-12-17,
    # `maps_scraper_full 5.py`).
    email_extra_pages = models.PositiveSmallIntegerField(default=8)
    lease_seconds = models.PositiveIntegerField(default=180)
    heartbeat_seconds = models.PositiveIntegerField(default=30)
    max_attempts = models.PositiveSmallIntegerField(default=3)
    blocked_rest_minutes = models.PositiveIntegerField(default=30)
    shared_domains = models.JSONField(default=default_shared_domains, blank=True)
    min_app_version = models.CharField(max_length=32, blank=True, default='')
    latest_app_version = models.CharField(max_length=32, blank=True, default='')
    download_url = models.URLField(blank=True, default='')
    # Every machine finishes its search and takes no more.
    all_paused = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = 'collector settings'

    def __str__(self):
        return 'GMB collector settings'

    @classmethod
    def load(cls):
        obj = cls.objects.filter(pk=1).first()
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
        return obj
