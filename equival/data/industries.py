"""Map Yahoo Finance industries onto Damodaran's industry groups.

Yahoo uses Morningstar's classification; Damodaran uses his own 94 groups. The table below
covers the common cases by hand. Anything else falls back to the closest name, then to the
total market without financials. The match is always shown next to the betas and margins it
produced, and the user can pick another group.
"""

from __future__ import annotations

import difflib

YAHOO_TO_DAMODARAN = {
    "Consumer Electronics": "Computers/Peripherals",  # where Damodaran files Apple
    "Software—Infrastructure": "Software (System & Application)",
    "Software - Infrastructure": "Software (System & Application)",
    "Software—Application": "Software (System & Application)",
    "Software - Application": "Software (System & Application)",
    "Internet Content & Information": "Software (Internet)",
    "Internet Retail": "Retail (Distributors)",
    "Electronic Gaming & Multimedia": "Software (Entertainment)",
    "Semiconductors": "Semiconductor",
    "Semiconductor Equipment & Materials": "Semiconductor Equip",
    "Computer Hardware": "Computers/Peripherals",
    "Communication Equipment": "Telecom. Equipment",
    "Information Technology Services": "Computer Services",
    "Scientific & Technical Instruments": "Electronics (General)",
    "Electronic Components": "Electronics (General)",
    "Telecom Services": "Telecom. Services",
    "Entertainment": "Entertainment",
    "Broadcasting": "Broadcasting",
    "Advertising Agencies": "Advertising",
    "Publishing": "Publishing & Newspapers",
    "Auto Manufacturers": "Auto & Truck",
    "Auto Parts": "Auto Parts",
    "Luxury Goods": "Apparel",
    "Apparel Manufacturing": "Apparel",
    "Apparel Retail": "Retail (Special Lines)",
    "Footwear & Accessories": "Shoe",
    "Specialty Retail": "Retail (Special Lines)",
    "Discount Stores": "Retail (General)",
    "Department Stores": "Retail (General)",
    "Grocery Stores": "Retail (Grocery and Food)",
    "Home Improvement Retail": "Retail (Building Supply)",
    "Restaurants": "Restaurant/Dining",
    "Lodging": "Hotel/Gaming",
    "Resorts & Casinos": "Hotel/Gaming",
    "Gambling": "Hotel/Gaming",
    "Travel Services": "Hotel/Gaming",
    "Leisure": "Recreation",
    "Beverages—Non-Alcoholic": "Beverage (Soft)",
    "Beverages - Non-Alcoholic": "Beverage (Soft)",
    "Beverages—Wineries & Distilleries": "Beverage (Alcoholic)",
    "Beverages - Wineries & Distilleries": "Beverage (Alcoholic)",
    "Beverages—Brewers": "Beverage (Alcoholic)",
    "Beverages - Brewers": "Beverage (Alcoholic)",
    "Packaged Foods": "Food Processing",
    "Confectioners": "Food Processing",
    "Food Distribution": "Food Wholesalers",
    "Farm Products": "Farming/Agriculture",
    "Household & Personal Products": "Household Products",
    "Tobacco": "Tobacco",
    "Drug Manufacturers—General": "Drugs (Pharmaceutical)",
    "Drug Manufacturers - General": "Drugs (Pharmaceutical)",
    "Drug Manufacturers—Specialty & Generic": "Drugs (Pharmaceutical)",
    "Drug Manufacturers - Specialty & Generic": "Drugs (Pharmaceutical)",
    "Biotechnology": "Drugs (Biotechnology)",
    "Medical Devices": "Healthcare Products",
    "Medical Instruments & Supplies": "Healthcare Products",
    "Diagnostics & Research": "Healthcare Products",
    "Healthcare Plans": "Healthcare Support Services",
    "Medical Care Facilities": "Hospitals/Healthcare Facilities",
    "Health Information Services": "Heathcare Information and Technology",
    "Aerospace & Defense": "Aerospace/Defense",
    "Airlines": "Air Transport",
    "Railroads": "Transportation (Railroads)",
    "Trucking": "Trucking",
    "Integrated Freight & Logistics": "Transportation",
    "Marine Shipping": "Shipbuilding & Marine",
    "Specialty Industrial Machinery": "Machinery",
    "Farm & Heavy Construction Machinery": "Machinery",
    "Industrial Distribution": "Retail (Distributors)",
    "Electrical Equipment & Parts": "Electrical Equipment",
    "Engineering & Construction": "Engineering/Construction",
    "Building Products & Equipment": "Building Materials",
    "Building Materials": "Building Materials",
    "Residential Construction": "Homebuilding",
    "Conglomerates": "Diversified",
    "Specialty Business Services": "Business & Consumer Services",
    "Consulting Services": "Business & Consumer Services",
    "Staffing & Employment Services": "Business & Consumer Services",
    "Waste Management": "Environmental & Waste Services",
    "Security & Protection Services": "Business & Consumer Services",
    "Education & Training Services": "Education",
    "Packaging & Containers": "Packaging & Container",
    "Chemicals": "Chemical (Basic)",
    "Specialty Chemicals": "Chemical (Specialty)",
    "Agricultural Inputs": "Chemical (Diversified)",
    "Steel": "Steel",
    "Gold": "Precious Metals",
    "Silver": "Precious Metals",
    "Other Industrial Metals & Mining": "Metals & Mining",
    "Copper": "Metals & Mining",
    "Aluminum": "Metals & Mining",
    "Paper & Paper Products": "Paper/Forest Products",
    "Lumber & Wood Production": "Paper/Forest Products",
    "Oil & Gas Integrated": "Oil/Gas (Integrated)",
    "Oil & Gas E&P": "Oil/Gas (Production and Exploration)",
    "Oil & Gas Midstream": "Oil/Gas Distribution",
    "Oil & Gas Equipment & Services": "Oilfield Svcs/Equip.",
    "Oil & Gas Refining & Marketing": "Oil/Gas (Integrated)",
    "Thermal Coal": "Coal & Related Energy",
    "Solar": "Green & Renewable Energy",
    "Utilities—Regulated Electric": "Utility (General)",
    "Utilities - Regulated Electric": "Utility (General)",
    "Utilities—Diversified": "Utility (General)",
    "Utilities - Diversified": "Utility (General)",
    "Utilities—Renewable": "Green & Renewable Energy",
    "Utilities - Renewable": "Green & Renewable Energy",
    "Utilities—Regulated Water": "Utility (Water)",
    "Utilities - Regulated Water": "Utility (Water)",
    "Utilities—Independent Power Producers": "Power",
    "Utilities - Independent Power Producers": "Power",
    "Banks—Diversified": "Bank (Money Center)",
    "Banks - Diversified": "Bank (Money Center)",
    "Banks—Regional": "Banks (Regional)",
    "Banks - Regional": "Banks (Regional)",
    "Asset Management": "Investments & Asset Management",
    "Capital Markets": "Brokerage & Investment Banking",
    "Financial Data & Stock Exchanges": "Brokerage & Investment Banking",
    "Financial Conglomerates": "Financial Svcs. (Non-bank & Insurance)",
    "Mortgage Finance": "Financial Svcs. (Non-bank & Insurance)",
    "Credit Services": "Financial Svcs. (Non-bank & Insurance)",
    "Insurance—Life": "Insurance (Life)",
    "Insurance - Life": "Insurance (Life)",
    "Insurance—Property & Casualty": "Insurance (Prop/Cas.)",
    "Insurance - Property & Casualty": "Insurance (Prop/Cas.)",
    "Insurance—Diversified": "Insurance (General)",
    "Insurance - Diversified": "Insurance (General)",
    "Insurance—Reinsurance": "Reinsurance",
    "Insurance - Reinsurance": "Reinsurance",
    "REIT—Retail": "Retail (REITs)",
    "REIT - Retail": "Retail (REITs)",
    "Real Estate Services": "Real Estate (Operations & Services)",
    "Real Estate—Development": "Real Estate (Development)",
    "Real Estate - Development": "Real Estate (Development)",
}

FALLBACK = "Total Market (without financials)"
FINANCIALS = {
    "Bank (Money Center)", "Banks (Regional)", "Brokerage & Investment Banking",
    "Financial Svcs. (Non-bank & Insurance)", "Insurance (General)", "Insurance (Life)",
    "Insurance (Prop/Cas.)", "Investments & Asset Management", "Reinsurance",
}  # fmt: skip


def match(yahoo_industry: str, available: list[str], sector: str = "") -> tuple[str, str]:
    """Damodaran group for a Yahoo industry, with how it was matched."""
    if yahoo_industry in YAHOO_TO_DAMODARAN and YAHOO_TO_DAMODARAN[yahoo_industry] in available:
        return YAHOO_TO_DAMODARAN[yahoo_industry], "mapped by hand"
    if yahoo_industry.startswith("REIT"):
        return "R.E.I.T.", "mapped by hand"
    close = difflib.get_close_matches(yahoo_industry, available, n=1, cutoff=0.6)
    if close:
        return close[0], "closest name"
    if sector == "Financial Services" and "Financial Svcs. (Non-bank & Insurance)" in available:
        # A financial firm must not fall into the market average without financials.
        return "Financial Svcs. (Non-bank & Insurance)", "Yahoo sector, Financial Services"
    return FALLBACK, "no match, market average"


# Damodaran publishes his multiples for the US, Europe and the world; a company is benchmarked
# against its home region.
EUROPE = frozenset({
    "Austria", "Belgium", "Bulgaria", "Croatia", "Cyprus", "Czech Republic", "Denmark", "Estonia",
    "Finland", "France", "Germany", "Greece", "Hungary", "Iceland", "Ireland", "Italy", "Latvia",
    "Liechtenstein", "Lithuania", "Luxembourg", "Malta", "Monaco", "Netherlands", "Norway",
    "Poland", "Portugal", "Romania", "Slovakia", "Slovenia", "Spain", "Sweden", "Switzerland",
    "United Kingdom", "Jersey", "Guernsey", "Isle of Man",
})  # fmt: skip


def region(country: str) -> str:
    if country == "United States":
        return "US"
    return "Europe" if country in EUROPE else "Global"
