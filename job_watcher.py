import json
import os
import re
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

NTFY_TOPIC = os.environ["NTFY_TOPIC"].strip()
SEEN_FILE = "seen_jobs.json"
MAX_ALERTS_PER_RUN = 15

URLS_TO_CHECK = [
    # 1. Optioncarriere.dz
    "https://www.optioncarriere.dz/emploi-informatique/Oran",
    "https://www.optioncarriere.dz/emploi-reseau/Oran",
    "https://www.optioncarriere.dz/emploi-technicien-informatique/Oran",
    "https://www.optioncarriere.dz/emploi/Wilaya-d'Oran",
    # 2. Emploitic.com
    "https://emploitic.com/offres-d-emploi/q-informatique-l-oran-algerie",
    "https://emploitic.com/offres-d-emploi/q-reseau-l-oran-algerie",
    "https://emploitic.com/offres-d-emploi/q-support-l-oran-algerie",
    "https://emploitic.com/offres-d-emploi/l-oran-algerie",
    # 3. Ouedkniss Emploi (Oran)
    "https://www.ouedkniss.com/oran_emploi_offres-r?lang=fr",
    # 4. EmploiPartner (Region 31 = Oran)
    "https://www.emploipartner.com/fr/jobs/search?region=31",
    # 5. Tanqeeb Algeria (IT Jobs)
    "https://algerie.tanqeeb.com/s/jobs/IT-jobs",
]

RELEVANT_KEYWORDS = [
    "reseau", "réseau", "réseaux", "network", "system", "système", "sysadmin",
    "support", "helpdesk", "it", "informatique", "technicien", "maintenance",
    "noc", "administrateur", "admin", "linux", "windows", "cisco", "telecom",
    "télécom", "infrastructure", "parc", "securite", "sécurité", "cyber",
    "cloud", "devops", "python", "developpeur", "développeur", "data",
    "ia", "ai", "vision", "ingénieur informatique", "ingenieur informatique",
]

BLOCK_PHRASES = [
    "senior", "lead", "manager", "directeur", "responsable",
    "chef de projet", "architect", "architecte", "consultant senior",
    "commercial", "vendeur", "vendeuse", "prevendeur", "pré-vente",
    "comptable", "chauffeur", "femme de ménage", "caissier", "caissière",
    "1 an", "2 ans", "3 ans", "4 ans", "5 ans", "6 ans", "7 ans",
    "8 ans", "10 ans", "ans d'expérience", "années d'expérience",
    "expérimenté", "experimente", "confirmé", "confirme",
]

def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()

def save_seen(seen_set):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(seen_set)), f, indent=2)

def clean_header(text: str) -> str:
    return text.encode("latin-1", "ignore").decode("latin-1").strip()

def is_good_fit(title: str, context_text: str = "", require_oran_mention: bool = False) -> bool:
    t = title.lower()
    full = f"{title} {context_text}".lower()

    if require_oran_mention and "oran" not in full and "es-senia" not in full and "es senia" not in full and "bir el djir" not in full and "arzew" not in full:
        return False

    if any(bad in t for bad in BLOCK_PHRASES):
        return False

    # Use word-boundary matching so short tokens like "it" or "ia" don't match inside unrelated words
    for kw in RELEVANT_KEYWORDS:
        if len(kw) <= 3:
            if re.search(rf"\b{re.escape(kw)}\b", t):
                return True
        else:
            if kw in t:
                return True
    return False

def send_phone_notification(title: str, source: str, link: str):
    safe_title = clean_header(f"Oran IT ({source}): {title[:70]}") or f"Oran IT ({source})"
    r = requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=f"{title}\nSource: {source}\nTap to view & apply.".encode("utf-8"),
        headers={
            "Title": safe_title,
            "Priority": "high",
            "Tags": "briefcase",
            "Click": link,
        },
        timeout=15,
    )
    r.raise_for_status()
    print(f"[SENT] [{source}] {title}")

def scrape_jobs():
    seen = load_seen()
    kept = 0
    sent = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        for url in URLS_TO_CHECK:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=35000)
                page.wait_for_timeout(4000)
                soup = BeautifulSoup(page.content(), "html.parser")
                candidates = []

                # 1. Optioncarriere.dz
                if "optioncarriere.dz" in url:
                    for job in soup.select("article.job"):
                        a_tag = job.select_one("header h2 a") or job.select_one("h2 a") or job.select_one("a")
                        if not a_tag:
                            continue
                        title = a_tag.get_text(strip=True)
                        href = a_tag.get("href", "")
                        if not title or not href:
                            continue
                        link = href if href.startswith("http") else f"https://www.optioncarriere.dz{href}"
                        company_tag = job.select_one("p.company") or job.select_one(".company")
                        company = company_tag.get_text(strip=True) if company_tag else "Optioncarriere"
                        candidates.append((title, f"Optioncarriere - {company}", link, "", False))

                # 2. Emploitic.com
                elif "emploitic.com" in url:
                    for a_tag in soup.select("a[href*='/offres-d-emploi/']"):
                        title = a_tag.get_text(" ", strip=True)
                        href = a_tag.get("href", "")
                        if len(title) < 6 or "/q-" in href or "/l-" in href:
                            continue
                        link = href if href.startswith("http") else f"https://emploitic.com{href}"
                        candidates.append((title, "Emploitic", link, "", False))

                # 3. Ouedkniss Emploi
                elif "ouedkniss.com" in url:
                    for a_tag in soup.select("a[href*='emploi']"):
                        title = a_tag.get_text(" ", strip=True)
                        href = a_tag.get("href", "")
                        if len(title) < 8 or not href or "emploi_offres" in href:
                            continue
                        link = href if href.startswith("http") else f"https://www.ouedkniss.com{href}"
                        candidates.append((title, "Ouedkniss", link, "", False))

                # 4. EmploiPartner
                elif "emploipartner.com" in url:
                    for a_tag in soup.select("a[href*='/fr/jobs/']"):
                        title = a_tag.get_text(" ", strip=True)
                        href = a_tag.get("href", "")
                        if len(title) < 6 or "/search" in href:
                            continue
                        link = href if href.startswith("http") else f"https://www.emploipartner.com{href}"
                        candidates.append((title, "EmploiPartner", link, "", False))

                # 5. Tanqeeb Algeria
                elif "tanqeeb.com" in url:
                    for a_tag in soup.select("a[href*='/jobs/']"):
                        title = a_tag.get_text(" ", strip=True)
                        href = a_tag.get("href", "")
                        if len(title) < 6 or "/s/jobs" in href:
                            continue
                        parent_text = a_tag.parent.get_text(" ", strip=True) if a_tag.parent else ""
                        link = href if href.startswith("http") else f"https://algerie.tanqeeb.com{href}"
                        candidates.append((title, "Tanqeeb", link, parent_text, True))

                print(f"[INFO] {url} -> {len(candidates)} raw links")

                for title, source, link, ctx, req_oran in candidates:
                    if not is_good_fit(title, ctx, req_oran):
                        continue
                    kept += 1
                    if link not in seen:
                        seen.add(link)
                        if sent < MAX_ALERTS_PER_RUN:
                            send_phone_notification(title, source, link)
                            sent += 1

            except Exception as e:
                print(f"[WARN] {url} -> {e}")

        browser.close()

    save_seen(seen)
    print(f"[SUMMARY] Good fits found: {kept}, New sent: {sent}")

if __name__ == "__main__":
    scrape_jobs()
