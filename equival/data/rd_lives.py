"""How many years R&D keeps paying off, by industry: Damodaran's lookup table of amortizable lives.

From the "R& D converter" sheet of his valuation spreadsheet (fcffsimpleginzu.xlsx, January 2026): "Over how
many years do you want to amortize R&D expenses ... If in doubt, use the lookup table below". His table uses
older industry names; each of EquiVal's industries is matched to the row it descends from, given in the
comment. An industry with no counterpart in his table gets no life, and its R&D stays an expense.
"""

RD_LIFE: dict[str, int] = {
    "Advertising": 2,
    "Aerospace/Defense": 10,
    "Air Transport": 10,
    "Apparel": 3,
    "Auto & Truck": 10,
    "Auto Parts": 5,  # Auto Parts (OEM)
    "Beverage (Alcoholic)": 3,
    "Beverage (Soft)": 3,  # Beverage (Soft Drink)
    "Building Materials": 5,
    "Business & Consumer Services": 3,  # Industrial Services
    "Cable TV": 10,
    "Chemical (Basic)": 10,
    "Chemical (Diversified)": 10,
    "Chemical (Specialty)": 10,
    "Coal & Related Energy": 5,  # Coal/Alternate Energy
    "Computer Services": 3,  # Computer Software & Svcs
    "Computers/Peripherals": 5,  # Computer & Peripherals
    "Construction Supplies": 10,  # Cement & Aggregates
    "Diversified": 5,  # Diversified Co.
    "Drugs (Biotechnology)": 10,  # Drug
    "Drugs (Pharmaceutical)": 10,  # Drug
    "Education": 3,  # Educational Services
    "Electrical Equipment": 10,
    "Electronics (Consumer & Office)": 5,  # Electronics
    "Electronics (General)": 5,  # Electronics
    "Entertainment": 3,
    "Environmental & Waste Services": 5,  # Environmental
    "Food Processing": 3,
    "Food Wholesalers": 3,
    "Furn/Home Furnishings": 3,  # Furn./Home Furnishings
    "Healthcare Products": 5,  # Medical Supplies
    "Healthcare Support Services": 3,  # Medical Services
    "Heathcare Information and Technology": 3,  # Healthcare Info Systems
    "Homebuilding": 5,
    "Hotel/Gaming": 3,
    "Household Products": 3,
    "Information Services": 3,  # Computer Software & Svcs
    "Machinery": 10,
    "Metals & Mining": 5,  # Metals & Mining (Div.)
    "Office Equipment & Services": 5,  # Office Equip & Supplies
    "Oil/Gas (Integrated)": 5,  # Petroleum (Integrated)
    "Oil/Gas (Production and Exploration)": 5,  # Petroleum (Producing)
    "Oil/Gas Distribution": 10,  # Natural Gas (Distrib.)
    "Oilfield Svcs/Equip.": 5,  # Oilfield Services/Equip.
    "Packaging & Container": 5,
    "Paper/Forest Products": 10,  # Paper & Forest Products
    "Power": 10,  # Electric Utility
    "Precious Metals": 5,  # Gold/Silver Mining
    "Publishing & Newspapers": 3,  # Publishing, Newspaper
    "Recreation": 5,
    "Restaurant/Dining": 2,  # Restaurant
    "Retail (Building Supply)": 2,  # Retail Building Supply
    "Retail (General)": 2,  # Retail Store
    "Retail (Special Lines)": 2,
    "Retail (Grocery and Food)": 2,  # Grocery
    "Rubber& Tires": 5,  # Tire & Rubber
    "Semiconductor": 5,
    "Semiconductor Equip": 5,  # Semiconductor Cap Equip
    "Shipbuilding & Marine": 10,  # Maritime
    "Shoe": 3,
    "Software (Entertainment)": 3,  # Computer Software & Svcs
    "Software (Internet)": 3,  # Internet
    "Software (System & Application)": 3,  # Computer Software & Svcs
    "Steel": 5,  # Steel (General)
    "Telecom (Wireless)": 5,  # Telecom. Services
    "Telecom. Equipment": 10,
    "Telecom. Services": 5,
    "Tobacco": 5,
    "Transportation (Railroads)": 5,  # Railroad
    "Trucking": 5,  # Trucking/Transp. Leasing
    "Utility (General)": 10,  # Electric Utility
    "Utility (Water)": 10,  # Water Utility
}
