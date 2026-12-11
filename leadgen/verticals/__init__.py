"""
Built-in verticals. Importing this package registers them all.
Add a new use case by dropping a module here that calls leadgen.register(...).
"""

from . import (
    auto_services,  # noqa: F401  (registers "auto_services")
    beauty,  # noqa: F401  (registers "beauty")
    booking_gap,  # noqa: F401  (registers "booking_gap")
    directory_only,  # noqa: F401  (registers "directory_only")
    ecommerce_ready,  # noqa: F401  (registers "ecommerce_ready")
    email_security,  # noqa: F401  (registers "email_security")
    fitness_wellness,  # noqa: F401  (registers "fitness_wellness")
    healthcare_web,  # noqa: F401  (registers "healthcare_web")
    home_services,  # noqa: F401  (registers "home_services")
    new_business,  # noqa: F401  (registers "new_business")
    no_ssl,  # noqa: F401  (registers "no_ssl")
    outdated_site,  # noqa: F401  (registers "outdated_site")
    pet_services,  # noqa: F401  (registers "pet_services")
    professional_services,  # noqa: F401  (registers "professional_services")
    restaurant_menu_gap,  # noqa: F401  (registers "restaurant_menu_gap")
    restaurants,  # noqa: F401  (registers "restaurants")
    seo_audit,  # noqa: F401  (registers "seo_audit")
    social_media_mgmt,  # noqa: F401  (registers "social_media_mgmt")
    social_only,  # noqa: F401  (registers "social_only")
    web_design,  # noqa: F401  (registers "web_design")
)
