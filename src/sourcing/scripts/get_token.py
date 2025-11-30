import requests

API_KEY = "0f4623d0-685b-466f-8623-d0685b666f36"
SIREN = "552100554"  # ex: Danone

url = f"https://api.insee.fr/api-sirene/3.11/siren/{SIREN}"
headers = {"X-INSEE-Api-Key-Integration": API_KEY}

r = requests.get(url, headers=headers)
print("Status:", r.status_code)
print(r.json())
