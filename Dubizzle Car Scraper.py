import requests
from bs4 import BeautifulSoup
import csv
from urllib.parse import quote
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Optional
import tkinter as tk
from tkinter import filedialog, messagebox
import threading
import os

# Use a browser-like User-Agent to reduce the chance of being blocked
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0 Safari/537.36"
    )
}

BASE_URL = "https://www.dubizzle.com.eg"
SEARCH_PATH = "/en/ads/q-{query}/"
REQUEST_TIMEOUT = 15
MAX_WORKERS = 12  # between 10–20 as requested


def fetch_search_page(session: requests.Session, url: str) -> Optional[BeautifulSoup]:
    """Fetch a search results page and return a BeautifulSoup object or None on error."""
    try:
        resp = session.get(url, headers=DEFAULT_HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        resp.encoding = "utf-8"
        return BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return None


def extract_products_from_search_page(soup: BeautifulSoup) -> List[Dict]:
    """Extract basic product info (without detail-page fields) from a search results soup."""
    products_details: List[Dict] = []
    products_list = soup.find_all("article", class_="_68441e28")

    for product in products_list:
        name_tag = product.find("h2", class_="_941ffa5e")
        price_tag = product.find("span", class_="_1f2a2b47")
        location_tag = product.find("span", class_="_77000f35")
        km_tag = product.find("span", class_="_18b01e88")
        year_tag = product.find("span", attrs={"aria-label": "Year"})
        link_tag = product.find("a", href=True)

        name = name_tag.get_text(strip=True) if name_tag else "N/A"
        price = price_tag.get_text(strip=True) if price_tag else "N/A"
        location = location_tag.get_text(strip=True) if location_tag else "N/A"
        km = km_tag.get_text(strip=True) if km_tag else "N/A"
        year = year_tag.get_text(strip=True) if year_tag else "N/A"
        link = BASE_URL + link_tag["href"] if link_tag else "N/A"

        products_details.append(
            {
                "name": name,
                "price": price,
                "location": location,
                "km": km,
                "year": year,
                "link": link,
            }
        )

    return products_details


def fetch_product_details(session: requests.Session, product_url: str) -> Dict:
    """Fetch a single product detail page and extract all detail fields.

    Returns a dict with all detail keys filled (possibly with 'N/A').
    """
    # Defaults
    details = {
        "condition": "N/A",
        "fuel_type": "N/A",
        "transmission": "N/A",
        "creation_date": "N/A",
        "brand": "N/A",
        "model": "N/A",
        "payment": "N/A",
        "body_type": "N/A",
        "color": "N/A",
        "description": "N/A",
    }

    if product_url == "N/A":
        return details

    try:
        resp = session.get(product_url, headers=DEFAULT_HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        resp.encoding = "utf-8"
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return details

    # Condition / Fuel / Transmission from generic spans
    spans = soup.find_all("span")
    for i in range(len(spans)):
        label = spans[i].get_text(strip=True)
        if not label:
            continue

        if label == "Condition" and i + 1 < len(spans):
            details["condition"] = spans[i + 1].get_text(strip=True)
        elif label == "Fuel Type" and i + 1 < len(spans):
            details["fuel_type"] = spans[i + 1].get_text(strip=True)
        elif label == "Transmission Type" and i + 1 < len(spans):
            details["transmission"] = spans[i + 1].get_text(strip=True)

    # Creation date
    creation_tag = soup.find("span", attrs={"aria-label": "Creation date"})
    if creation_tag:
        details["creation_date"] = creation_tag.get_text(strip=True)

    # Details block (brand, model, payment, body type, color)
    details_div = soup.find("div", attrs={"aria-label": "Details"})
    if details_div:
        detail_spans = details_div.find_all("span")
        for i in range(len(detail_spans)):
            label = detail_spans[i].get_text(strip=True)
            if not label:
                continue

            if label == "Brand" and i + 1 < len(detail_spans):
                details["brand"] = detail_spans[i + 1].get_text(strip=True)
            elif label == "Model" and i + 1 < len(detail_spans):
                details["model"] = detail_spans[i + 1].get_text(strip=True)
            elif label == "Payment Options" and i + 1 < len(detail_spans):
                details["payment"] = detail_spans[i + 1].get_text(strip=True)
            elif label == "Body Type" and i + 1 < len(detail_spans):
                details["body_type"] = detail_spans[i + 1].get_text(strip=True)
            elif label == "Color" and i + 1 < len(detail_spans):
                details["color"] = detail_spans[i + 1].get_text(strip=True)

    # Description
    desc_div = soup.find("div", attrs={"aria-label": "Description"})
    if desc_div:
        details["description"] = desc_div.get_text(strip=True)

    return details


def save_to_csv(products, filename="products.csv"):
    """Save product list to CSV with all required fields."""
    fieldnames = [
        "name",
        "price",
        "location",
        "km",
        "year",
        "link",
        "condition",
        "fuel_type",
        "transmission",
        "creation_date",
        "brand",
        "model",
        "payment",
        "body_type",
        "color",
        "description",
    ]

    with open(filename, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(products)


def scrape_products(product_name, pages_spec, progress_callback=None):
    """Scrape multiple search pages and all product details in parallel.

    pages_spec can be an int (number of pages) or the string 'all'.
    """
    encoded = quote(product_name.strip())
    base_url = BASE_URL + SEARCH_PATH.format(query=encoded)

    all_products = []

    with requests.Session() as session:
        # 1) Fetch and parse all search result pages
        if isinstance(pages_spec, str) and pages_spec.lower() == "all":
            page = 1
            while True:
                msg = f"Loading search pages... page {page} (all)"
                if progress_callback:
                    progress_callback(msg)
                else:
                    print(msg)
                url = f"{base_url}?page={page}"
                soup = fetch_search_page(session, url)
                if soup is None:
                    break

                page_products = extract_products_from_search_page(soup)
                if not page_products:
                    break

                all_products.extend(page_products)
                page += 1
        else:
            pages = int(pages_spec)
            for page in range(1, pages + 1):
                percent = int(page / pages * 100)
                percent = min(100, max(0, percent))
                msg = f"Loading search pages... {percent}% (page {page}/{pages})"
                if progress_callback:
                    progress_callback(msg)
                else:
                    print(msg)

                url = f"{base_url}?page={page}"
                soup = fetch_search_page(session, url)
                if soup is None:
                    break

                page_products = extract_products_from_search_page(soup)
                if not page_products:
                    break

                all_products.extend(page_products)

        if not all_products:
            if progress_callback:
                progress_callback("No products found in search pages.")
            else:
                print("No products found in search pages.")
            return []

        # 2) Fetch detail pages in parallel
        msg = f"Fetching details for {len(all_products)} products..."
        if progress_callback:
            progress_callback(msg)
        else:
            print(msg)
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {
                executor.submit(fetch_product_details, session, p["link"]): idx
                for idx, p in enumerate(all_products)
            }

            completed = 0
            total = len(futures)
            for future in as_completed(futures):
                idx = futures[future]
                detail_data = future.result()
                all_products[idx].update(detail_data)

                completed += 1
                percent = int(completed / total * 100)
                percent = min(100, max(0, percent))
                msg = f"Loading details... {percent}%"
                if progress_callback:
                    progress_callback(msg)
                else:
                    print(msg, end="\r", flush=True)

        if progress_callback:
            progress_callback("Loading details... 100%")
        else:
            print("\nLoading details... 100%")

    return all_products


def run_gui():
    """Launch a Tkinter GUI for configuring and running the scraper."""
    root = tk.Tk()
    root.title("Dubizzle Car Scraper")
    root.geometry("600x260")
    root.resizable(False, False)

    # --- Inputs ---
    tk.Label(root, text="Product name (can be Arabic):").grid(
        row=0, column=0, sticky="w", padx=10, pady=(10, 0)
    )
    entry_name = tk.Entry(root, width=45)
    entry_name.grid(row=0, column=1, columnspan=2, padx=10, pady=(10, 0), sticky="w")

    tk.Label(root, text="Pages ('all' or number):").grid(
        row=1, column=0, sticky="w", padx=10, pady=5
    )
    entry_pages = tk.Entry(root, width=10)
    entry_pages.insert(0, "1")
    entry_pages.grid(row=1, column=1, sticky="w", padx=10, pady=5)

    tk.Label(root, text="Save CSV as:").grid(
        row=2, column=0, sticky="w", padx=10, pady=5
    )
    entry_path = tk.Entry(root, width=45)
    default_path = os.path.abspath("products.csv")
    entry_path.insert(0, default_path)
    entry_path.grid(row=2, column=1, padx=10, pady=5, sticky="w")

    def browse_path():
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            initialfile="products.csv",
        )
        if path:
            entry_path.delete(0, tk.END)
            entry_path.insert(0, path)

    btn_browse = tk.Button(root, text="Browse…", command=browse_path)
    btn_browse.grid(row=2, column=2, padx=5, pady=5, sticky="w")

    # --- Status / progress ---
    status_var = tk.StringVar(value="Ready.")
    status_label = tk.Label(root, textvariable=status_var, anchor="w", fg="blue")
    status_label.grid(row=3, column=0, columnspan=3, sticky="we", padx=10, pady=(10, 0))

    progress_var = tk.StringVar(value="")
    progress_label = tk.Label(root, textvariable=progress_var, anchor="w")
    progress_label.grid(row=4, column=0, columnspan=3, sticky="we", padx=10, pady=5)

    # --- Controls ---
    def set_controls_enabled(enabled: bool):
        state = tk.NORMAL if enabled else tk.DISABLED
        entry_name.config(state=state)
        entry_pages.config(state=state)
        entry_path.config(state=state)
        btn_browse.config(state=state)
        btn_run.config(state=state)

    def run_scraper_background():
        product_name = entry_name.get().strip()
        pages_text = entry_pages.get().strip()
        csv_path = entry_path.get().strip()

        if not product_name:
            messagebox.showerror("Error", "Please enter a product name.")
            return

        if not csv_path:
            messagebox.showerror("Error", "Please select a CSV file path.")
            return

        def worker():
            set_controls_enabled(False)
            status_var.set("Scraping started...")
            progress_var.set("Preparing requests...")

            def gui_progress_update(message: str):
                # Ensure updates happen on the Tkinter main thread
                def _update():
                    progress_var.set(message)
                root.after(0, _update)

            try:
                pages_spec = pages_text if pages_text.lower() == "all" else int(pages_text)
                products = scrape_products(product_name, pages_spec, progress_callback=gui_progress_update)
                if not products:
                    status_var.set("No products found.")
                    set_controls_enabled(True)
                    return

                save_to_csv(products, csv_path)
                status_var.set(f"Done. Saved {len(products)} products.")
                progress_var.set(f"Saved to: {csv_path}")
                messagebox.showinfo(
                    "Completed", f"Saved {len(products)} products to:\n{csv_path}"
                )
            except Exception as e:
                status_var.set("Error while scraping.")
                messagebox.showerror("Error", str(e))
            finally:
                set_controls_enabled(True)

        threading.Thread(target=worker, daemon=True).start()

    btn_run = tk.Button(root, text="Run Scraper", command=run_scraper_background)
    btn_run.grid(row=5, column=0, columnspan=3, pady=15)

    root.mainloop()


if __name__ == "__main__":
    run_gui()