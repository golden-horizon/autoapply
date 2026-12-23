"""Australian direct-employer boards, discovered from public employer job URLs.

This is a curated seed list, not a guarantee that each employer has a vacancy.
Tokens are taken from observed Greenhouse/Ashby job links, not guessed.
Existing user-configured boards always win. No profile data is transmitted.
"""
from config.settings import DirectBoard

AU_EXPANSION = (
    ("greenhouse", "vercel", "Vercel"),
    ("greenhouse", "vgw-australia", "VGW Australia"),
    ("greenhouse", "bugcrowd", "Bugcrowd"),
    ("greenhouse", "cultureamp", "Culture Amp"),
    ("greenhouse", "sqc", "Silicon Quantum Computing"),
    ("greenhouse", "appian", "Appian"),
    ("greenhouse", "zscaler", "Zscaler"),
    ("greenhouse", "learnupon", "LearnUpon"),
    ("greenhouse", "axon", "Axon"),
    ("greenhouse", "anaplan", "Anaplan"),
    ("ashby", "dovetail", "Dovetail"),
    ("ashby", "hercules", "Hercules"),
    ("ashby", "airwallex", "Airwallex"),
    ("ashby", "openai", "OpenAI"),
    ("ashby", "maincode", "Maincode"),
    ("ashby", "lorikeet", "Lorikeet"),
    ("ashby", "neara", "Neara"),
    ("ashby", "options-it", "Options Technology"),
    ("ashby", "Sitemate", "Sitemate"),
    ("ashby", "nash", "Nash"),
    ("ashby", "Supabase", "Supabase"),
    ("ashby", "xero", "Xero"),
    ("ashby", "upguard", "UpGuard"),
    ("ashby", "Checkbox-AI", "Checkbox"),
)

def active_boards(criteria, configured_only=False):
    out = list(criteria.direct_boards)
    if configured_only or not getattr(criteria, "strict_au_filter", False):
        return out
    seen = {(board.platform, board.token.casefold()) for board in out}
    for platform, token, company in AU_EXPANSION:
        key = (platform, token.casefold())
        if key not in seen:
            out.append(DirectBoard(platform=platform, token=token, company=company))
            seen.add(key)
    return out
