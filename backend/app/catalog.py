"""Apps people know by name, and the domains each one uses.

Several Meta and Google domains are shared by more than one app (fbcdn.net, for
example), so they are left out: blocking Instagram must not break Facebook.
"""
APPS: dict[str, tuple[str, list[str]]] = {
    "whatsapp.net": ("WhatsApp", ["whatsapp.net", "whatsapp.com", "wa.me"]),
    "youtube.com": ("YouTube", ["youtube.com", "googlevideo.com", "ytimg.com", "youtu.be",
                                "youtubei.googleapis.com", "youtube-nocookie.com"]),
    "instagram.com": ("Instagram", ["instagram.com", "cdninstagram.com"]),
    "facebook.com": ("Facebook", ["facebook.com", "fb.com", "messenger.com"]),
    "x.com": ("X (Twitter)", ["x.com", "twitter.com", "twimg.com", "t.co"]),
    "google.com": ("Google", ["google.com", "google.co.in"]),
    "office.com": ("Microsoft 365", ["office.com", "office365.com", "outlook.com", "sharepoint.com",
                                     "microsoftonline.com"]),
    "linkedin.com": ("LinkedIn", ["linkedin.com", "licdn.com"]),
    "netflix.com": ("Netflix", ["netflix.com", "nflxvideo.net", "nflximg.net", "nflxext.com"]),
    "zoom.us": ("Zoom", ["zoom.us", "zoom.com"]),
    "telegram.org": ("Telegram", ["telegram.org", "t.me", "telegram.me"]),
    "teams.microsoft.com": ("Microsoft Teams", ["teams.microsoft.com", "teams.live.com",
                                                "skype.com", "teams.cloud.microsoft"]),
}
OTHER = "other"
DNS_ONLY = "Site names and blocking. Data on each site is not measured"  # status text when only lookups are seen
_BY_DOMAIN = {d: key for key, (_, ds) in APPS.items() for d in ds}
_SECOND = {"co", "com", "net", "org", "gov", "ac", "edu", "nic", "res"}


def site_of(host: str) -> str:
    """The app a host belongs to, or its registered domain."""
    parts = host.lower().rstrip(".").split(".")
    for i in range(len(parts)):
        if key := _BY_DOMAIN.get(".".join(parts[i:])):
            return key
    n = 3 if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in _SECOND else 2
    return ".".join(parts[-n:])


def name_of(site: str) -> str:
    return APPS[site][0] if site in APPS else ("Other traffic" if site == OTHER else site)


def domains_of(site: str) -> list[str]:
    return APPS[site][1] if site in APPS else [site]


def is_blocked(host: str, blocked: set[str]) -> bool:
    """`blocked` holds domains, already expanded with domains_of()."""
    parts = host.lower().rstrip(".").split(".")
    return any(".".join(parts[i:]) in blocked for i in range(len(parts)))
